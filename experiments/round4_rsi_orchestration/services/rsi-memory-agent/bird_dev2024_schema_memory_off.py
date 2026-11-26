"""Disable N1 Schema Memory while rerunning the affected full Dev 2024 workflows."""

import argparse
from collections import Counter
import getpass
from pathlib import Path

from bird_dev2024_n1_experiment import AUDIT, DEV, load_questions
from bird_dev2024_n2_replay import sqlite_hash
from bird_dev2024_n3_off_control import load
from bird_dev2024_thinking_all import BUDGETS_ALL, TIMEOUT, DevReplay
from bird_dev2024_thinking_control import THINKING, run_workflow
from bird_dev2024_workflow_ex import sha256


BASE_WORKFLOW = AUDIT / "bird_dev2024_thinking_full_workflow_1534.json"
BASE_SCORE = AUDIT / "bird_dev2024_thinking_1534_ex_final.json"
SCHEMA_MEMORY = AUDIT / "N1-Schema-Linking-v3.memory.json"


class SchemaMemoryOff(DevReplay):
    def __init__(self, key, output, questions, cached, identity):
        super().__init__(key, output, questions, cached, identity)
        self.schema_memory = {}


def transport_repair(source, identity, covered):
    document = load(source)
    if document["experiment"] != identity:
        raise ValueError("The repair source belongs to another experiment")
    cases = document["cases"]
    repairs = {}
    for case_id, case in cases.items():
        for stage in ("N1", "N4"):
            chain = case["M1"]
            if case_id in covered and chain[stage].get("error") == "Internal stage error: IncompleteRead":
                stop = ("N1", "N2", "N3", "N4").index(stage)
                case["M1"] = {name: chain[name] for name in ("N1", "N2", "N3")[:stop]}
                repairs[case_id] = stage
                break
    if not repairs:
        raise ValueError("No interrupted provider responses to repair")
    return cases, repairs


def experiment_inputs():
    baseline, memory, questions = load(BASE_WORKFLOW), load(SCHEMA_MEMORY), load_questions()
    cases = baseline["cases"]
    score = load(BASE_SCORE)
    if (len(questions) != 1534 or questions.keys() != cases.keys() or questions.keys() != score["cases"].keys()
            or score["workflow_sha256"] != sha256(BASE_WORKFLOW) or baseline["thinking_settings"] != THINKING
            or baseline["experiment"]["generation_budgets"] != list(BUDGETS_ALL)
            or baseline["experiment"]["dataset_sha256"] != sha256(DEV) or baseline["reflection"]):
        raise ValueError("Baseline, model settings and dataset do not agree")
    covered = {i for i, question in questions.items() if memory.get(question["db_id"])}
    counts = Counter(questions[i]["db_id"] for i in covered)
    identity = {"version": 1, "dataset_sha256": sha256(DEV), "questions": len(questions),
                "settings": THINKING, "generation_budgets": list(BUDGETS_ALL), "reflection": False,
                "n1_schema_memory": False, "baseline_workflow_sha256": score["workflow_sha256"],
                "baseline_schema_memory_sha256": sha256(SCHEMA_MEMORY), "rerun_by_db": dict(sorted(counts.items())),
                "reused_case_count": len(questions) - len(covered)}
    return identity, cases, score, questions, covered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", type=Path, required=True)
    parser.add_argument("--repair-from", type=Path)
    parser.add_argument("--workers", type=int, default=40, choices=range(1, 65))
    args = parser.parse_args()
    identity, baseline, _, questions, covered = experiment_inputs()
    unchanged = {i: case for i, case in baseline.items() if i not in covered}
    cached, repaired = unchanged, {}
    if args.repair_from:
        cached, repaired = transport_repair(args.repair_from, identity, covered)
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key required")
    batch = SchemaMemoryOff(key, args.workflow, questions, cached, identity)
    if batch.state["memory_sha256"] != load(BASE_WORKFLOW)["memory_sha256"]:
        raise ValueError("N3 recovery Memory changed")
    run_workflow(batch, args.workers, stage_timeout_ms=2 * len(BUDGETS_ALL) * TIMEOUT * 1000 + 45000)
    if any(sqlite_hash(path) != digest for path, digest, _, _ in batch.snapshots.values()):
        raise ValueError("Database snapshot changed")
    cases = batch.state["cases"]
    if (any(case["M1"].get("N6", {}).get("status") not in {"done", "skipped", "failed"} for case in cases.values())
            or any(cases[i] != case for i, case in unchanged.items())):
        raise ValueError("The ablation is incomplete or reused cases were modified")
    if args.repair_from:
        batch.state.update(transport_repaired_stages=repaired, interrupted_trace_sha256=sha256(args.repair_from))
        batch.save()
        print(f"Workflow finished: resumed {len(repaired)} interrupted cases", flush=True)
    else:
        print(f"Workflow finished: {len(covered)} rerun and {len(cached)} reused", flush=True)


if __name__ == "__main__":
    main()
