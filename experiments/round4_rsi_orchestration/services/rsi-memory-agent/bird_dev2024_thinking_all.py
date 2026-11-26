"""Resume the paired DeepSeek Flash thinking evaluation on all of BIRD Dev 2024."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import getpass
import json
from pathlib import Path
from time import sleep

from bird_dev2024_direct_control import direct
from bird_dev2024_n1_experiment import AUDIT, DEV, call_once, load_questions
from bird_dev2024_n2_replay import sqlite_hash
from bird_dev2024_n3_off_control import load
from bird_dev2024_thinking_control import THINKING, FullThinkingReplay, run_workflow
from bird_dev2024_thinking_length_retry import BUDGETS, BASE_WORKFLOW, read_inputs
from bird_dev2024_workflow_ex import sha256


LENGTH_SCORE = AUDIT / "bird_dev2024_thinking_length_retry_115_ex.json"
LENGTH_WORKFLOW = LENGTH_SCORE.with_suffix(".workflow.json")
BUDGETS_ALL = (THINKING["max_tokens"], *BUDGETS)
TIMEOUT = 210


def generate(key, prompt, question, schema, grounding=None):
    attempts = []
    transient_failures = 0
    for budget in BUDGETS_ALL:
        while True:
            item = call_once(key, prompt, question, schema, grounding,
                             settings={**THINKING, "max_tokens": budget}, timeout=TIMEOUT)
            attempts.append({"max_tokens": budget, "status": item["status"],
                             "finish_reason": item.get("finish_reason"), "http_status": item.get("http_status"),
                             "usage": item.get("usage")})
            http = item.get("http_status")
            retryable = item["status"] == "transport_error" or http in (408, 429) or (http is not None and http >= 500)
            if not retryable or transient_failures == 2:
                break
            transient_failures += 1
            sleep(2 ** transient_failures)
        if item.get("finish_reason") != "length":
            break
    return {**item, "generation_attempts": attempts}


def inputs():
    _, _, original, direct_old = read_inputs()
    repaired, length_trace = load(LENGTH_SCORE), load(LENGTH_WORKFLOW)
    if (repaired["workflow_retry_sha256"] != sha256(LENGTH_WORKFLOW)
            or length_trace["previous_trace_sha256"] != sha256(BASE_WORKFLOW)
            or repaired["reflection"] or length_trace["reflection"]):
        raise ValueError("The completed 115-question cohort could not be verified")
    for case_id in repaired["direct_retry_ids"]:
        direct_old[case_id] = repaired["cases"][case_id]["direct_resume"]
    workflow = {**original, **length_trace["cases"]}
    if any(a["status"] != "done" for a in direct_old.values()) or any(
            case["M1"]["N4"]["status"] != "done" for case in workflow.values()):
        raise ValueError("The previous paired cohort still has missing SQL")
    return workflow, direct_old


class DevReplay(FullThinkingReplay):
    generate = staticmethod(generate)

    def __init__(self, key, output, questions, cached, identity):
        self.booting = True
        super().__init__(key, output, {case_id: {} for case_id in questions})
        self.booting = False
        self.state.update(experiment=identity)
        cases = self.state["cases"]
        if output.exists():
            checkpoint = load(output)
            if checkpoint.get("experiment") != identity or checkpoint["cases"].keys() != cases.keys():
                raise ValueError("The saved workflow belongs to a different experiment")
            self.state = checkpoint
            cases = self.state["cases"]
            if self.journal.exists():
                with self.journal.open(encoding="utf-8") as stream:
                    for line in stream:
                        event = json.loads(line)
                        cases[event["book"]][event["arm"]][event["stage"]] = event["value"]
        else:
            if self.journal.exists():
                raise ValueError("Workflow journal has no matching checkpoint")
            cases.update(cached)
        for case_id, case in cases.items():
            self.questions[case_id]["book_id"] = case_id
            for stage in list(case["M1"]):
                node = case["M1"][stage]
                if node["status"] == "running":
                    del case["M1"][stage]
                if stage == "N2" and node["status"] == "done" and node["snapshot_sha256"] != self.snapshots[case["db_id"]][1]:
                    raise ValueError(f"Database snapshot changed for {case_id}")
        self.save()

    def save(self, *args):
        if not self.booting:
            super().save(*args)


def read_direct(path, identity):
    if path.exists():
        with path.open(encoding="utf-8") as stream:
            if json.loads(next(stream)) != identity:
                raise ValueError("The saved direct results belong to a different experiment")
            return {row["case_id"]: row for line in stream if (row := json.loads(line))}
    return {}


def run_direct(batch, path, identity, cached, workers):
    ready = read_direct(path, identity)
    if not ready.keys() <= batch.questions.keys():
        raise ValueError("Direct results contain unknown case IDs")
    with path.open("a", encoding="utf-8") as journal, ThreadPoolExecutor(max_workers=workers) as pool:
        if journal.tell() == 0:
            print(json.dumps(identity, ensure_ascii=False), file=journal, flush=True)
        for case_id in cached.keys() - ready.keys():
            print(json.dumps({**cached[case_id], "case_id": case_id, "reused": True}, ensure_ascii=False),
                  file=journal, flush=True)
        pending = batch.questions.keys() - ready.keys() - cached.keys()
        print(f"Direct thinking requires {len(pending)} new cases", flush=True)
        jobs = {pool.submit(direct, batch.key, batch.questions[i], batch.schemas[batch.questions[i]["db_id"]],
                            generate=generate): i for i in sorted(pending)}
        for count, job in enumerate(as_completed(jobs), 1):
            print(json.dumps({"case_id": jobs[job], **job.result()}, ensure_ascii=False), file=journal, flush=True)
            if count % 25 == 0 or count == len(jobs):
                print(f"Direct thinking {count}/{len(jobs)} new cases", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", type=Path, required=True)
    parser.add_argument("--direct", type=Path, required=True)
    parser.add_argument("--workflow-workers", type=int, default=32, choices=range(1, 65))
    parser.add_argument("--direct-workers", type=int, default=20, choices=range(1, 65))
    args = parser.parse_args()
    cached_workflow, cached_direct = inputs()
    questions = load_questions()
    identity = {"version": 1, "dataset_sha256": sha256(DEV), "questions": len(questions),
                "settings": THINKING, "generation_budgets": list(BUDGETS_ALL), "reflection": False,
                "reused_case_count": len(cached_workflow), "cached_sha256": sha256(LENGTH_SCORE)}
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key required")
    batch = DevReplay(key, args.workflow, questions, cached_workflow, identity)
    with ThreadPoolExecutor(max_workers=1) as launcher:
        direct_run = launcher.submit(run_direct, batch, args.direct, identity, cached_direct, args.direct_workers)
        run_workflow(batch, args.workflow_workers, stage_timeout_ms=2 * len(BUDGETS_ALL) * TIMEOUT * 1000 + 45000)
        direct_run.result()
    if any(sqlite_hash(path) != digest for path, digest, _, _ in batch.snapshots.values()):
        raise ValueError("A SQLite snapshot changed during the comparison")
    ready = read_direct(args.direct, identity)
    if ready.keys() != questions.keys() or any(case["M1"].get("N6", {}).get("status") not in {"done", "skipped", "failed"}
                                              for case in batch.state["cases"].values()):
        raise ValueError("The paired generation is incomplete")
    print(f"Generation finished on both sides for all {len(questions)} cases", flush=True)


if __name__ == "__main__":
    main()
