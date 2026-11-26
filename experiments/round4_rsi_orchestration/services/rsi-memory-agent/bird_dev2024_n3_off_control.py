"""Replay the same 115 questions with frozen N1/N2 and N3 Memory disabled."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import getpass
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
from threading import Thread

from bird_dev_batch import handler_for
from bird_dev2024_ceiling import TIMEOUT, score_question
from bird_dev2024_direct_control import WORKFLOW, EARLIER_SCORE
from bird_dev2024_n1_experiment import AUDIT, SETTINGS, load_questions
from bird_dev2024_n2_replay import sqlite_hash
from bird_dev2024_regression_replay import GuardedReplay
from bird_dev2024_workflow_ex import sha256


VERSION = "rsi.dev2024.n3-memory-off-control.v1"
DIRECT_TRACE = AUDIT / "bird_dev2024_direct_no_memory_115.events.jsonl"
DIRECT_EX = AUDIT / "bird_dev2024_direct_vs_scoped_115_ex.json"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def frozen_inputs():
    workflow, report, direct_scores = (load(path) for path in (WORKFLOW, EARLIER_SCORE, DIRECT_EX))
    cases, earlier = workflow["cases"], report["cases"]
    with DIRECT_TRACE.open(encoding="utf-8") as stream:
        identity = json.loads(next(stream))
        direct_answers = {record["case_id"]: record for line in stream if (record := json.loads(line))}
    if (len(cases) != 115 or cases.keys() != earlier.keys() or cases.keys() != direct_answers.keys()
            or cases.keys() != direct_scores["cases"].keys() or sha256(WORKFLOW) != report["trace_sha256"]
            or identity["workflow_sha256"] != report["trace_sha256"] or identity["settings"] != SETTINGS
            or direct_scores["direct_trace_sha256"] != sha256(DIRECT_TRACE)):
        raise ValueError("Frozen comparison traces do not match.")
    return cases, earlier, direct_answers, direct_scores["cases"]


class MemoryOff(GuardedReplay):
    def __init__(self, key, path, cases):
        self.with_memory = cases
        super().__init__(key, path, set(cases))
        self.arms = ("B1",)
        self.state.update(arms=self.arms, bundle_version=VERSION, cohort="same 115 cases",
                          memory_off_at="N3", frozen_parent_sha256=sha256(WORKFLOW))
        self.save()

    def _n1(self, q, record):
        source = self.with_memory[self.case_id(q)]["M1"]["N1"]
        if source["status"] != "done":
            raise ValueError("The shared N1 record is unavailable.")
        return dict(source)

    def _n2(self, q, record):
        source = self.with_memory[self.case_id(q)]["M1"]["N2"]
        _, fingerprint, _, _ = self.snapshots[q["db_id"]]
        if (source["status"] != "done" or source["n1_sha256"] != record["N1"]["n1_sha256"]
                or source["snapshot_sha256"] != fingerprint):
            raise ValueError("The shared N2 record does not belong to this case and snapshot.")
        return dict(source)

    def _n3(self, q, record):
        return {"active_rules": [], "activated_recovery_rules": [], "unresolved": record["N2"]["notices"],
                "memory_enabled": False}


def aggregate(arms, earlier, direct_answers, prior_paired, workers):
    questions = load_questions()
    results, counts, matched, rescored = {}, Counter(), Counter(), []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        tasks, metadata = [], {}
        for case_id, item in arms["cases"].items():
            without = item["B1"]
            with_memory = arms["parent"][case_id]["M1"]
            direct = direct_answers[case_id]
            pending = bool(earlier[case_id]["gold_pending_reason"])
            old_memory = with_memory["N3"]
            generic = bool(old_memory["active_rules"])
            scoped = bool(old_memory["activated_recovery_rules"])
            candidates = {}
            for name, node in (("direct", direct), ("n3_off", without["N4"]), ("n3_on", with_memory["N4"])):
                if node["status"] == "done":
                    candidates[name] = node["sql"]
            for stage in ("N1", "N2"):
                if ({k: v for k, v in without[stage].items() if k != "elapsed_ms"}
                        != {k: v for k, v in with_memory[stage].items() if k != "elapsed_ms"}):
                    raise ValueError(f"Upstream difference in {case_id} {stage}")
            q = questions[case_id]
            tasks.append(pool.submit(score_question, (case_id, q["db_id"], q["difficulty"], q["SQL"],
                                                       candidates, {}, False)))
            metadata[case_id] = (pending, generic, scoped, len(without["N4"].get("attempts", [])))
        for job in as_completed(tasks):
            case_id, result = job.result()
            scores = {arm: result["candidates"].get(arm, {}).get("ex", 0) for arm in ("direct", "n3_off", "n3_on")}
            pending, generic, scoped, attempts = metadata[case_id]
            strata = ["all", "n3_active_in_treatment" if generic or scoped else "n3_inactive_in_treatment"]
            if not pending:
                strata.append("without_gold_pending")
            if scoped:
                strata.append("scoped_rule_active_in_treatment")
            for label in strata:
                counts[f"{label}:n"] += 1
                counts.update({f"{label}:{arm}": value for arm, value in scores.items()})
                matched[f"{label}:off_{scores['n3_off']}_on_{scores['n3_on']}"] += 1
            counts["n3_off_model_calls"] += attempts
            counts["n3_off_accepted_sql"] += "n3_off" in result["candidates"]
            if scores["direct"] != prior_paired[case_id]["direct_ex"] or scores["n3_on"] != earlier[case_id]["ex"]:
                rescored.append(case_id)
            results[case_id] = {**result, "ex": scores, "gold_pending": pending,
                                "n3_guidance_active_in_treatment": generic, "scoped_rule_active_in_treatment": scoped}
    return {"summary": dict(counts), "paired_off_to_on": dict(matched), "stored_score_differences": sorted(rescored),
            "cases": dict(sorted(results.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--score", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6, choices=range(1, 13))
    args = parser.parse_args()
    if any(path.exists() for path in (args.output, args.score, args.output.with_suffix(".events.jsonl"))):
        parser.error("Choose new output paths.")
    cases, earlier, direct_answers, prior = frozen_inputs()
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key required.")
    batch = MemoryOff(key, args.output, cases)
    for case_id, row in batch.questions.items():
        row["book_id"] = case_id
    driver = Path(__file__).with_name("bird_dev_flow.cjs").resolve()
    with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(batch)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {**os.environ, "RSI_BATCH_PORT": str(server.server_port), "RSI_BATCH_WORKERS": str(args.workers)}
            subprocess.run(["node", str(driver)], env=env, check=True)
        finally:
            server.shutdown()
            thread.join()
    report = aggregate({"cases": batch.state["cases"], "parent": cases}, earlier, direct_answers, prior, args.workers)
    if any(sqlite_hash(path) != fingerprint for path, fingerprint, _, _ in batch.snapshots.values()):
        raise ValueError("Database snapshot changed during the comparison.")
    report.update(metric="BIRD SQLite exact set EX", timeout_seconds=TIMEOUT, version=VERSION,
                  n3_off_trace_sha256=sha256(args.output), with_memory_trace_sha256=sha256(WORKFLOW))
    with args.score.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({key: report[key] for key in ("summary", "paired_off_to_on", "stored_score_differences")}, indent=2))


if __name__ == "__main__":
    main()
