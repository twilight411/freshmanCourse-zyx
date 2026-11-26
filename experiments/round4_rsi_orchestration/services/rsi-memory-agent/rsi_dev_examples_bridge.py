"""Local, single-stage Python executor for the Java dev_examples BIRD pilot."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from time import monotonic

from bird_dev2024_ceiling import score_question
from bird_dev2024_n1_experiment import AUDIT, input_schema, load_questions
from bird_dev2024_n1_score import read_events
from bird_dev2024_n2_replay import snapshot, sqlite_hash
from bird_dev2024_n3_off_control import MemoryOff
from bird_dev2024_unrecovered_replay import ScopedReplay


CASES = ("D24-0440", "D24-1475")
STAGES = ("N1", "N2", "N3", "N4", "N5", "N6")
MODE = "archived_model_replay"
MAX_REQUEST = 512 * 1024


def read_cases(name):
    with (AUDIT / name).open(encoding="utf-8") as stream:
        cases = json.load(stream)["cases"]
    return {case: cases[case] for case in CASES}


class PilotNodes(ScopedReplay):
    def __init__(self, pilot, case, arm):
        self.frozen = pilot.frozen
        self.with_memory = pilot.with_memory
        self.snapshots = pilot.snapshots
        self.schemas = pilot.schemas
        self.key = None
        source = pilot.with_memory if arm == "M1" else pilot.without_memory
        self.attempts = iter(source[case][arm]["N4"]["attempts"])
        self.memory_enabled = arm == "M1"

    def _n1(self, q, record):
        live = super()._n1(q, record)
        saved = self.with_memory[self.case_id(q)]["M1"]["N1"]
        if live["status"] == "done" and (live["plan"] != saved["plan"]
                                        or live["n1_sha256"] != saved["n1_sha256"]):
            raise ValueError("N1 plan does not match the shared BIRD replay source.")
        return {**live, "question": q["question"], "db_id": q["db_id"]}

    def _n2(self, q, record):
        path, fingerprint, _, _ = self.snapshots[q["db_id"]]
        if sqlite_hash(path) != fingerprint:
            raise ValueError("The SQLite snapshot changed after startup.")
        result = MemoryOff._n2(self, q, record)
        return {**result, "source": "shared_frozen_bindings"}

    def _n3(self, q, record):
        if not self.memory_enabled:
            return MemoryOff._n3(self, q, record)
        return {**super()._n3(q, record), "memory_enabled": True}

    def generate(self, key, prompt, q, schema, grounding):
        saved = next(self.attempts, None)
        if saved is None:
            return {"status": "archive_exhausted"}
        result = {"status": saved["model_status"], "finish_reason": saved.get("finish_reason")}
        if result["status"] == "response":
            result["content"] = saved["raw_output"] if "raw_output" in saved else json.dumps(
                {"sql": saved["sql"], "outputs": saved["outputs"]})
        return result

    def _n4(self, q, record):
        return {**super()._n4(q, record), "responder_mode": MODE}

    def _n5(self, q, record):
        result = super()._n5(q, record)
        path, fingerprint, _, _ = self.snapshots[q["db_id"]]
        if sqlite_hash(path) != fingerprint:
            raise ValueError("The SQLite snapshot changed during execution.")
        return result

    def _n6(self, q, record):
        return {**super()._n6(q, record), "sql": record["N4"]["sql"]}


class Pilot:
    def __init__(self):
        questions = load_questions()
        self.questions = {case: {field: questions[case][field] for field in ("db_id", "question", "evidence")}
                          | {"book_id": case} for case in CASES}
        self.answers = {case: (questions[case]["difficulty"], questions[case]["SQL"]) for case in CASES}
        self.with_memory = read_cases("bird_dev2024_scoped_memory_115_final.json")
        self.without_memory = read_cases("bird_dev2024_n3_off_115.json")
        _, _, decoded = read_events(AUDIT / "bird_dev2024_n1_schema_v3.events.jsonl")
        self.frozen = {case: decoded[case] for case in CASES}
        databases = {row["db_id"] for row in self.questions.values()}
        self.schemas = {db: input_schema(db) for db in databases}
        self.snapshots = {db: snapshot(db) for db in databases}
        for case in CASES:
            for stage in ("N1", "N2"):
                on = self.with_memory[case]["M1"][stage]
                off = self.without_memory[case]["B1"][stage]
                if any(on.get(key) != off.get(key) for key in on.keys() | off.keys() if key != "elapsed_ms"):
                    raise ValueError(f"{case} has different {stage} inputs between arms.")

    def stage(self, case, arm, stage, prior):
        index = STAGES.index(stage)
        if not isinstance(prior, dict) or set(prior) != set(STAGES[:index]) or any(
                not isinstance(item, dict) or item.get("status") != "done" for item in prior.values()):
            raise ValueError("Earlier stages must be present and successful.")
        start = monotonic()
        nodes = PilotNodes(self, case, arm)
        result = getattr(nodes, f"_{stage.lower()}")(self.questions[case], prior)
        status = result.pop("status", "done")
        result.pop("elapsed_ms", None)
        return {"stage": stage, "status": status, "elapsedMs": round((monotonic() - start) * 1000),
                "details": result}

    def score(self, case, arm, sql):
        source = self.with_memory if arm == "M1" else self.without_memory
        if not isinstance(sql, str) or sql != source[case][arm]["N4"].get("sql"):
            raise ValueError("Score requests require the accepted replay candidate.")
        difficulty, gold_sql = self.answers[case]
        row = self.questions[case]
        _, result = score_question((case, row["db_id"], difficulty, gold_sql, {"pilot": sql}, {}, False))
        candidate = result["candidates"]["pilot"]
        return {"metric": "BIRD SQLite exact-set EX", "ex": None if result["gold_error"] else candidate["ex"],
                "goldError": result["gold_error"], "executionError": candidate["execution_error"],
                "seconds": candidate["seconds"]}


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, value):
        payload = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        prefix = "/internal/stages/"
        stage = self.path.removeprefix(prefix) if self.path.startswith(prefix) else None
        if stage not in STAGES and self.path != "/internal/benchmark/score":
            self.reply(404, {"error": "UNKNOWN_OPERATION"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_REQUEST:
                raise ValueError("Invalid request size.")
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict) or request.get("caseId") not in CASES or request.get("arm") not in ("B1", "M1"):
                raise ValueError("Unknown case or arm.")
            case, arm = request["caseId"], request["arm"]
            if stage in STAGES:
                value = self.server.pilot.stage(case, arm, stage, request.get("prior"))
                value["runId"] = request.get("runId")
            else:
                value = self.server.pilot.score(case, arm, request.get("sql"))
        except ValueError as error:
            self.reply(400, {"error": str(error)})
            return
        except Exception:
            logging.exception("Pilot node or score failed")
            self.reply(500, {"error": "PYTHON_EXECUTION_FAILED"})
            return
        if stage in STAGES:
            logging.info("%s %s %s %s %s", value["runId"], case, arm, stage, value["status"])
        self.reply(200, value)

    def do_GET(self):
        if self.path == "/internal/health":
            self.reply(200, {"ok": True, "mode": MODE})
        else:
            self.reply(404, {"error": "UNKNOWN_OPERATION"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8771)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    pilot = Pilot()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.pilot = pilot
        logging.info("BIRD pilot ready at 127.0.0.1:%s", args.port)
        server.serve_forever()


if __name__ == "__main__":
    main()
