"""Run the RSI workflow with frozen N1 v3, current N2, and unscored delivery."""

import argparse
import getpass
import hashlib
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
from threading import RLock, Thread

import sqlglot
from sqlglot import exp

from bird_dev_batch import Batch, handler_for
from bird_dev2024_n1_experiment import AUDIT, DEV, MODEL, call_once, input_schema, load_questions
from bird_dev2024_n1_score import read_events
from bird_dev2024_n2_replay import replay, snapshot, sqlite_hash
from n2_binding_probe import probe_plan
from sqlite_scoring import run_readonly


VERSION = "rsi.dev2024.binding-replay.v1"
SQL_PROMPT = (
    "Return one raw JSON object with exactly one string field sql. Generate one SQLite read-only query "
    "for the original question. Preserve requested output columns, order, grain, populations, and operators. "
    "Use exact identifiers from the database schema. N1 is a proposal. N2 facts are observations, and name "
    "search results are candidates. Use a verified alias only for that binding. Do not select a value from "
    "an ambiguous list merely because it looks similar. A zero exact count may be legitimate. Treat SQL NULL "
    "and literal text such as 'NULL', 'null', an empty string and backslash-N as different unless a verified "
    "field-specific rule says otherwise. Preserve time-of-day restrictions. For a calendar-day predicate with "
    "a supported date profile, compare dates at day grain using canonical days and the appropriate operator. "
    "For an ordinary average use AVG of the individual measure. Do not apply one measure's missing-value "
    "filter globally to other metrics. Respect explicit custom denominators or missing-value definitions. "
    "Do not use country of a match as a player's nationality."
)


def memory_for(question, evidence):
    instructions = []
    for item in evidence["filters"]:
        binding = item["proposed"]
        if binding.get("alternative"):
            continue
        aliases = [value for value in item.get("values", []) if value["status"] == "verified_alias"]
        if aliases:
            instructions.append({"rule_id": "N2_STORED_ALIAS", "binding_id": item["binding_id"],
                                 "table": binding["table"], "column": binding["column"],
                                 "stored_values": [value["stored_value"] for value in aliases]})
        date = item.get("date_probe")
        if date and date["status"] == "day_format_supported":
            instructions.append({"rule_id": "N2_CALENDAR_DAY", "binding_id": item["binding_id"],
                                 "table": binding["table"], "column": binding["column"],
                                 "operator": binding["operator"], "days": date["canonical_days"]})
        missing = item.get("missing_value_probe")
        if missing and missing["status"] == "observed":
            instructions.append({"rule_id": "N2_MISSING_VALUE_OBSERVATIONS", "binding_id": item["binding_id"],
                                 "table": binding["table"], "column": binding["column"],
                                 "sql_null": missing["sql_null"], "null_text_forms": missing["stored_variants"],
                                 "proposed_operator": binding["operator"]})
    explicit = re.search(r"\b(?:weighted|including (?:missing|unknown)|treat .+ as zero|per capita)\b",
                         question, re.I)
    if re.search(r"\b(?:average|mean)\b", question, re.I) and not explicit:
        instructions.append({"rule_id": "G13_AVG_NONNULL_DENOMINATOR", "scope": "ordinary averages only",
                             "guidance": "Apply AVG per measure. Preserve the population for other metrics."})
    return instructions


class Replay(Batch):
    def __init__(self, key, output, case_ids=None):
        self.key, self.output = key, output
        self.journal = output.with_suffix(".events.jsonl")
        self.lock, self.arms = RLock(), ("M1",)
        self.questions = {
            case_id: {field: row[field] for field in ("db_id", "question", "evidence")}
            for case_id, row in load_questions().items() if case_ids is None or case_id in case_ids
        }
        if not self.questions or (case_ids and case_ids - self.questions.keys()):
            raise ValueError("Unknown Dev 2024 case ID")
        identity, attempted, self.frozen = read_events(AUDIT / "bird_dev2024_n1_schema_v3.events.jsonl")
        prompt = AUDIT / "N1-Schema-Linking-v3.prompt.txt"
        if (identity["dataset_sha256"] != hashlib.sha256(DEV.read_bytes()).hexdigest()
                or identity["prompt_sha256"] != hashlib.sha256(prompt.read_bytes()).hexdigest()
                or self.questions.keys() - attempted):
            raise ValueError("The frozen N1 journal does not match this run")
        db_ids = {row["db_id"] for row in self.questions.values()}
        schema_ids = {row["db_id"] for row in load_questions().values()}
        schemas = {db_id: input_schema(db_id) for db_id in schema_ids}
        if hashlib.sha256(json.dumps(schemas, sort_keys=True).encode()).hexdigest() != identity["input_schema_sha256"]:
            raise ValueError("Live SQLite schemas differ from the N1 input")
        self.schemas = {db_id: schemas[db_id] for db_id in db_ids}
        self.snapshots = {db_id: snapshot(db_id) for db_id in db_ids}
        self.state = {
            "model": MODEL, "bundle_version": VERSION, "engine": "@horsecoder/flow 1.0.3",
            "arms": self.arms, "benchmark_scoring": False, "frozen_n1": identity,
            "cases": {case_id: {"book_id": case_id, "db_id": row["db_id"], "question": row["question"],
                                "B1": {}, "M1": {}}
                      for case_id, row in self.questions.items()},
        }
        self.save()

    def case_id(self, q):
        return q["book_id"]

    def _n1(self, q, record):
        db_id = q["db_id"]
        _, _, catalog, _ = self.snapshots[db_id]
        event = self.frozen.get(self.case_id(q), {})
        check = replay(event, q, catalog, lambda plan, _text: {"status": "done", "plan": plan})
        if check["status"] == "blocked":
            return {**check, "status": "failed", "error": check["reason"]}
        return {**check, "source": "frozen_n1_v3"}

    def _n2(self, q, record):
        path, fingerprint, catalog, keys = self.snapshots[q["db_id"]]
        result = probe_plan(path, db_id=q["db_id"], catalog=catalog, keys=keys,
                            plan=record["N1"]["plan"], question=q["question"])
        return {**result, "snapshot_sha256": fingerprint, "n1_sha256": record["N1"]["n1_sha256"]}

    def _n3(self, q, record):
        n2 = record["N2"]
        if n2["n1_sha256"] != record["N1"]["n1_sha256"]:
            raise ValueError("N2 evidence is not bound to this N1")
        return {"active_rules": memory_for(q["question"], n2), "unresolved": n2["notices"]}

    def _n4(self, q, record):
        n2 = record["N2"]
        critical_reasons = {"LEAGUE_COUNTRY_AMBIGUOUS", "N1_LEAGUE_CONFLICT"}
        critical_pool = [item["binding_id"] for item in n2["filters"] if not item["proposed"].get("alternative")
                         and any(value.get("reason") in critical_reasons for value in item.get("values", []))]
        if critical_pool or record["N3"]["unresolved"]:
            return {"status": "failed", "error": "CRITICAL_BINDING_UNRESOLVED", "bindings": critical_pool}
        response = call_once(self.key, SQL_PROMPT, q, self.schemas[q["db_id"]], {
            "n1_bindings": record["N1"]["plan"], "n3_evidence_guidance": record["N3"]["active_rules"],
        })
        if response["status"] != "response" or response.get("finish_reason") != "stop":
            return {"status": "failed", "error": "N4_RESPONSE_INCOMPLETE", "model_status": response["status"],
                    "finish_reason": response.get("finish_reason"), "http_status": response.get("http_status")}
        try:
            item = json.loads(response["content"])
            if not isinstance(item, dict) or item.keys() != {"sql"} or not isinstance(item["sql"], str):
                raise ValueError("N4 contracts require one SQL field")
            statements = sqlglot.parse(item["sql"], read="sqlite")
            if len(statements) != 1 or not isinstance(statements[0], exp.Query):
                raise ValueError("Expected a single read-only query")
        except (ValueError, sqlglot.errors.SqlglotError) as error:
            return {"status": "failed", "error": str(error)[:250], "raw_output": response["content"]}
        return {"sql": item["sql"], "usage": response.get("usage")}

    def _n5(self, q, record):
        path, _, catalog, _ = self.snapshots[q["db_id"]]
        result = run_readonly(path, record["N4"]["sql"], tables=catalog, columns=catalog)
        if result["status"] != "ok":
            return {**result, "status": "failed", "execution_status": result["status"], "error": result["code"]}
        return {**result, "status": "done"}

    def _n6(self, q, record):
        return {"outcome": "delivered", "row_count": len(record["N5"]["rows"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 13))
    parser.add_argument("--case", action="append", help="Optional Dev 2024 case ID for a scoped pilot.")
    args = parser.parse_args()
    if args.output.exists() or args.output.with_suffix(".events.jsonl").exists():
        parser.error("This run path already exists.")
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key required.")
    batch = Replay(key, args.output, set(args.case) if args.case else None)
    for case_id, row in batch.questions.items():
        row["book_id"] = case_id
    driver = Path(__file__).with_name("bird_dev_flow.cjs").resolve()
    with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(batch)) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            env = {**os.environ, "RSI_BATCH_PORT": str(server.server_port), "RSI_BATCH_WORKERS": str(args.workers)}
            subprocess.run(["node", str(driver)], env=env, check=True)
        finally:
            server.shutdown()
            worker.join()
    if any(sqlite_hash(path) != digest for path, digest, _, _ in batch.snapshots.values()):
        raise ValueError("A SQLite snapshot changed during the replay")


if __name__ == "__main__":
    main()
