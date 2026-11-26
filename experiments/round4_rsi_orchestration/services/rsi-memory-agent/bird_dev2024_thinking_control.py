"""Compare direct and scoped-workflow SQL with thinking, keeping N1/N2 fixed."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from functools import partial
import getpass
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
from threading import Thread

from bird_dev_batch import handler_for
from bird_dev2024_ceiling import TIMEOUT, score_question
from bird_dev2024_direct_control import WORKFLOW, direct
from bird_dev2024_n1_experiment import AUDIT, SETTINGS, call_once, load_questions
from bird_dev2024_n2_replay import replay, sqlite_hash
from bird_dev2024_n3_off_control import frozen_inputs, load
from bird_dev2024_unrecovered_replay import ScopedReplay
from bird_dev2024_workflow_replay import Replay
from bird_dev2024_workflow_ex import sha256


THINKING = {**SETTINGS, "thinking": {"type": "enabled"}, "reasoning_effort": "high", "max_tokens": 8192}
GENERATE = partial(call_once, settings=THINKING, timeout=150, capture_reasoning=True)


class ThinkingReplay(ScopedReplay):
    generate = staticmethod(GENERATE)

    def __init__(self, key, path, parent):
        self.control = parent
        super().__init__(key, path, set(parent))
        self.state.update(thinking_settings=THINKING, reflection=False, frozen_parent_sha256=sha256(WORKFLOW))
        self.save()

    def _n1(self, q, record):
        return dict(self.control[self.case_id(q)]["M1"]["N1"])

    def _n2(self, q, record):
        node = self.control[self.case_id(q)]["M1"]["N2"]
        if (node["status"] != "done" or node["snapshot_sha256"] != self.snapshots[q["db_id"]][1]
                or node["n1_sha256"] != record["N1"]["n1_sha256"]):
            raise ValueError("N2 evidence is not bound to the initial N1 and database")
        return dict(node)

    def _n3(self, q, record):
        return dict(self.control[self.case_id(q)]["M1"]["N3"])


class FullThinkingReplay(ThinkingReplay):
    def __init__(self, key, path, parent):
        self.n1_prompt = (AUDIT / "N1-Schema-Linking-v3.prompt.txt").read_text(encoding="utf-8-sig").strip()
        self.schema_memory = load(AUDIT / "N1-Schema-Linking-v3.memory.json")
        super().__init__(key, path, parent)
        self.state.update(thinking_stages=["N1", "N4"])
        self.save()

    def _n1(self, q, record):
        db = q["db_id"]
        _, _, catalog, keys = self.snapshots[db]
        response = self.generate(self.key, self.n1_prompt, q, self.schemas[db], {
            "schema_keys": keys, "schema_memory": self.schema_memory.get(db, []),
        })
        result = replay(response, q, catalog, lambda plan, _: {"status": "done", "plan": plan})
        metadata = {key: value for key, value in response.items() if key not in ("status", "content")}
        if result["status"] == "blocked":
            return {**result, **metadata, "status": "failed", "error": result["reason"],
                    "model_status": response["status"]}
        return {**result, **metadata, "source": "initial_n1_thinking"}

    def _n2(self, q, record):
        return Replay._n2(self, q, record)

    def _n3(self, q, record):
        return ScopedReplay._n3(self, q, record)


def run_workflow(batch, workers, *, stage_timeout_ms=None):
    driver = Path(__file__).with_name("bird_dev_flow.cjs").resolve()
    with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(batch)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {**os.environ, "RSI_BATCH_PORT": str(server.server_port), "RSI_BATCH_WORKERS": str(workers)}
            if stage_timeout_ms is not None:
                env["RSI_BATCH_STAGE_TIMEOUT_MS"] = str(stage_timeout_ms)
            subprocess.run(["node", str(driver)], env=env, check=True)
        finally:
            server.shutdown()
            thread.join()


def run_direct(batch, path, workers):
    with path.open("x", encoding="utf-8") as journal, ThreadPoolExecutor(max_workers=workers) as pool:
        print(json.dumps({"thinking_settings": THINKING, "frozen_parent_sha256": sha256(WORKFLOW)}),
              file=journal, flush=True)
        jobs = {pool.submit(direct, batch.key, q, batch.schemas[q["db_id"]], generate=GENERATE): case_id
                for case_id, q in batch.questions.items()}
        for count, job in enumerate(as_completed(jobs), 1):
            print(json.dumps({"case_id": jobs[job], **job.result()}, ensure_ascii=False), file=journal, flush=True)
            if count % 10 == 0 or count == len(jobs):
                print(f"Direct thinking {count}/{len(jobs)}", flush=True)


def unchanged(before, after):
    return {key: value for key, value in before.items() if key != "elapsed_ms"} == {
        key: value for key, value in after.items() if key != "elapsed_ms"
    }


def verify_unchanged(before, after):
    for stage in ("N1", "N2", "N3"):
        if not unchanged(before[stage], after[stage]):
            raise ValueError(f"Unexpected {stage} difference between workflow variants")


def score(batch, old_workflow, old_direct, old_scores, prior_pairs, direct_path, workers):
    with direct_path.open(encoding="utf-8") as stream:
        identity = json.loads(next(stream))
        answers = {row["case_id"]: row for line in stream if (row := json.loads(line))}
    cases = batch["cases"]
    if (cases.keys() != answers.keys() or cases.keys() != old_workflow.keys()
            or identity != {"thinking_settings": THINKING, "frozen_parent_sha256": sha256(WORKFLOW)}
            or batch["thinking_settings"] != THINKING or batch["frozen_parent_sha256"] != sha256(WORKFLOW)):
        raise ValueError("Case membership or experiment identity changed")
    questions, rows, totals, transitions, mismatches = load_questions(), {}, Counter(), Counter(), []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = []
        for case_id, case in cases.items():
            q = questions[case_id]
            old = old_workflow[case_id]["M1"]
            new = case["M1"]
            verify_unchanged(old, new)
            nodes = {"direct_off": old_direct[case_id], "workflow_off": old["N4"],
                     "direct_on": answers[case_id], "workflow_on": new["N4"]}
            candidates = {name: node["sql"] for name, node in nodes.items() if node["status"] == "done"}
            args = (case_id, q["db_id"], q["difficulty"], q["SQL"], candidates, {}, False)
            jobs.append(pool.submit(score_question, args))
        for job in as_completed(jobs):
            case_id, row = job.result()
            names = ("direct_off", "workflow_off", "direct_on", "workflow_on")
            ex = {name: row["candidates"].get(name, {}).get("ex", 0) for name in names}
            if (ex["direct_off"] != prior_pairs[case_id]["direct_ex"]
                    or ex["workflow_off"] != old_scores[case_id]["ex"]):
                mismatches.append(case_id)
            pending = old_scores[case_id]["gold_pending_reason"]
            pairs = (("direct_off", "direct_on"), ("workflow_off", "workflow_on"),
                     ("direct_off", "workflow_off"), ("direct_on", "workflow_on"))
            for subset in ("all",) if pending else ("all", "without_gold_pending"):
                totals[f"{subset}:n"] += 1
                for name in names:
                    totals[f"{subset}:{name}:ex"] += ex[name]
                    totals[f"{subset}:{name}:has_sql"] += name in row["candidates"]
                for a, b in pairs:
                    transitions[f"{subset}:{a}_to_{b}:{ex[a]}_to_{ex[b]}"] += 1
            rows[case_id] = {**row, "ex": ex, "gold_pending_reason": pending}
    return {"summary": dict(totals), "transitions": dict(transitions), "baseline_score_differences": sorted(mismatches),
            "metric": "BIRD SQLite exact set EX", "timeout_seconds": TIMEOUT, "cases": dict(sorted(rows.items()))}


def score_full(batch, old_scores, workers):
    cases = batch["cases"]
    if (cases.keys() != old_scores.keys() or batch["thinking_stages"] != ["N1", "N4"]
            or batch["thinking_settings"] != THINKING or batch["frozen_parent_sha256"] != sha256(WORKFLOW)):
        raise ValueError("Case membership or experiment identity changed")
    questions, rows, totals = load_questions(), {}, Counter()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = []
        for case_id, case in cases.items():
            q = questions[case_id]
            node = case["M1"]["N4"]
            candidates = {"workflow_n1_n4_on": node["sql"]} if node["status"] == "done" else {}
            args = (case_id, q["db_id"], q["difficulty"], q["SQL"], candidates, {}, False)
            jobs.append(pool.submit(score_question, args))
        for job in as_completed(jobs):
            case_id, row = job.result()
            candidate = row["candidates"].get("workflow_n1_n4_on", {})
            pending = old_scores[case_id]["gold_pending_reason"]
            points = candidate.get("ex", 0)
            for subset in ("all",) if pending else ("all", "without_gold_pending"):
                totals.update({f"{subset}:n": 1, f"{subset}:ex": points, f"{subset}:has_sql": bool(candidate)})
            rows[case_id] = {**row, "ex": points, "gold_pending_reason": pending}
    return {"summary": dict(totals), "metric": "BIRD SQLite exact set EX", "timeout_seconds": TIMEOUT,
            "cases": dict(sorted(rows.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--direct", type=Path)
    parser.add_argument("--score", type=Path, required=True)
    parser.add_argument("--workflow-workers", type=int, default=8)
    parser.add_argument("--direct-workers", type=int, default=8)
    parser.add_argument("--score-only", action="store_true")
    parser.add_argument("--full-workflow", action="store_true")
    parser.add_argument("--repair-n3-from", type=Path)
    args = parser.parse_args()
    if args.full_workflow == bool(args.direct):
        parser.error("Choose --full-workflow or specify --direct.")
    paths = [args.output, args.output.with_suffix(".events.jsonl")]
    if args.direct and not args.repair_n3_from:
        paths.append(args.direct)
    if args.repair_n3_from:
        if args.score_only or args.full_workflow or not args.direct.is_file():
            parser.error("N3 repair needs a fixed-upstream workflow trace and the completed direct trace.")
        repaired_path = args.output.with_suffix(".n3-recheck.json")
        paths.extend((repaired_path, repaired_path.with_suffix(".events.jsonl")))
    if args.score.exists() or (not args.score_only and any(path.exists() for path in paths)):
        parser.error("Choose new output paths.")
    control, earlier, baseline, paired = frozen_inputs()
    if not args.score_only:
        key = getpass.getpass("Thingo API key: ").strip()
        if not key:
            parser.error("API key required.")
        runner = FullThinkingReplay if args.full_workflow else ThinkingReplay
        if args.repair_n3_from:
            original = load(args.repair_n3_from)
            if (original["cases"].keys() != control.keys() or original["thinking_settings"] != THINKING
                    or original["frozen_parent_sha256"] != sha256(WORKFLOW)):
                raise ValueError("The trace does not belong to the fixed-upstream experiment")
            repair_ids = sorted(case_id for case_id, case in control.items() if not unchanged(
                case["M1"]["N3"], original["cases"][case_id]["M1"]["N3"],
            ))
            if not repair_ids:
                raise ValueError("No N3 differences require new SQL")
            batch = runner(key, repaired_path, {case_id: control[case_id] for case_id in repair_ids})
        else:
            batch = runner(key, args.output, control)
        for case_id, row in batch.questions.items():
            row["book_id"] = case_id
        if args.full_workflow or args.repair_n3_from:
            run_workflow(batch, args.workflow_workers)
        else:
            with ThreadPoolExecutor(max_workers=1) as launcher:
                direct_run = launcher.submit(run_direct, batch, args.direct, args.direct_workers)
                run_workflow(batch, args.workflow_workers)
                direct_run.result()
        if any(sqlite_hash(path) != fingerprint for path, fingerprint, _, _ in batch.snapshots.values()):
            raise ValueError("Database snapshot changed during the comparison")
        if args.repair_n3_from:
            original["cases"].update(batch.state["cases"])
            original.update(n3_recheck_cases=repair_ids, original_trace_sha256=sha256(args.repair_n3_from),
                            n3_recheck_trace_sha256=sha256(repaired_path))
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(original, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
    if args.full_workflow:
        report = score_full(load(args.output), earlier, args.workflow_workers)
    else:
        report = score(load(args.output), control, baseline, earlier, paired, args.direct, args.workflow_workers)
        report.update(direct_sha256=sha256(args.direct))
    report.update(workflow_sha256=sha256(args.output), thinking_settings=THINKING)
    with args.score.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
