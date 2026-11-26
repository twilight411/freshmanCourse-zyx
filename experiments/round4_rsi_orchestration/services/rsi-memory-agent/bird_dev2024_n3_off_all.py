"""Rerun every Dev 2024 N4 with frozen N1/N2 inputs and empty N3 guidance."""

import argparse
import getpass
from pathlib import Path

from bird_dev2024_n1_experiment import AUDIT, DEV, load_questions
from bird_dev2024_n2_replay import sqlite_hash
from bird_dev2024_n3_off_control import load
from bird_dev2024_thinking_all import BUDGETS_ALL, TIMEOUT, DevReplay
from bird_dev2024_thinking_control import THINKING, run_workflow
from bird_dev2024_workflow_ex import sha256


BASE_WORKFLOW = AUDIT / "bird_dev2024_schema_memory_off_workflow_1534_repaired.json"
BASE_SCORE = AUDIT / "bird_dev2024_schema_memory_off_1534_ex_final.json"
DIRECT_SCORE = AUDIT / "bird_dev2024_thinking_1534_ex_verified.json"


class N3Off(DevReplay):
    def _n1(self, q, record):
        raise ValueError("Frozen N1 is missing")

    def _n2(self, q, record):
        raise ValueError("Frozen N2 is missing")

    def _n3(self, q, record):
        return {"active_rules": [], "activated_recovery_rules": [], "unresolved": record["N2"]["notices"],
                "memory_enabled": False}


def inputs():
    workflow, baseline, direct = (load(path) for path in (BASE_WORKFLOW, BASE_SCORE, DIRECT_SCORE))
    questions = load_questions()
    cases = workflow["cases"]
    if (len(questions) != 1534 or any(questions.keys() != item.keys() for item in (
            cases, baseline["cases"], direct["cases"],
        )) or baseline["ablation_sha256"] != sha256(BASE_WORKFLOW)
            or workflow["experiment"] != baseline["experiment"]
            or workflow["experiment"]["n1_schema_memory"] or workflow["reflection"]
            or any(experiment["dataset_sha256"] != sha256(DEV) or experiment["settings"] != THINKING
                   or experiment["generation_budgets"] != list(BUDGETS_ALL)
                   for experiment in (workflow["experiment"], direct["experiment"]))):
        raise ValueError("The full-cohort baseline artifacts do not match this experiment")
    for i, q in questions.items():
        if (cases[i]["db_id"] != q["db_id"] or cases[i]["question"] != q["question"]
                or cases[i]["M1"]["N6"]["status"] not in {"done", "skipped", "failed"}):
            raise ValueError(f"Baseline question changed or did not finish: {i}")
    identity = {"version": 1, "dataset_sha256": sha256(DEV), "questions": len(questions),
                "settings": THINKING, "generation_budgets": list(BUDGETS_ALL), "reflection": False,
                "n1_schema_memory": False, "n3_memory": False, "n4_ast_guard": True,
                "baseline_workflow_sha256": baseline["ablation_sha256"], "baseline_score_sha256": sha256(BASE_SCORE),
                "direct_score_sha256": sha256(DIRECT_SCORE)}
    return identity, questions, cases, baseline["cases"], direct["cases"]


def verify(cases, parent):
    for i, item in cases.items():
        result, source = item["M1"], parent[i]["M1"]
        if (any(result[stage] != source[stage] for stage in ("N1", "N2"))
                or result["N6"]["status"] not in {"done", "skipped", "failed"}):
            raise ValueError(f"A frozen input changed or workflow did not finish: {i}")
        n3 = result["N3"]
        if n3["status"] == "done" and (n3["active_rules"] or n3["activated_recovery_rules"]
                                       or n3["unresolved"] != result["N2"]["notices"]):
            raise ValueError(f"N3 guidance or N2 evidence changed unexpectedly: {i}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=48, choices=range(1, 65))
    args = parser.parse_args()
    identity, questions, cases, _, _ = inputs()
    frozen = {i: {**item, "M1": {stage: item["M1"][stage] for stage in ("N1", "N2")}}
              for i, item in cases.items()}
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key required")
    batch = N3Off(key, args.workflow, questions, frozen, identity)
    run_workflow(batch, args.workers, stage_timeout_ms=2 * len(BUDGETS_ALL) * TIMEOUT * 1000 + 45000)
    if any(sqlite_hash(path) != digest for path, digest, _, _ in batch.snapshots.values()):
        raise ValueError("Database snapshot changed")
    verify(batch.state["cases"], cases)
    print(f"N3-off workflow finished for {len(cases)} cases", flush=True)


if __name__ == "__main__":
    main()
