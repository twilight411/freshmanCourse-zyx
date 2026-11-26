"""Resume only length-truncated DeepSeek Flash nodes and recompute paired EX."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import getpass
import json
from pathlib import Path

from bird_dev2024_ceiling import TIMEOUT, score_question
from bird_dev2024_direct_control import direct
from bird_dev2024_n1_experiment import AUDIT, call_once, input_schema, load_questions
from bird_dev2024_n2_replay import snapshot, sqlite_hash
from bird_dev2024_n3_off_control import load
from bird_dev2024_thinking_control import THINKING, FullThinkingReplay, run_workflow
from bird_dev2024_workflow_ex import sha256


BUDGETS = (16384, 32768)
REQUEST_TIMEOUT = 210
BASE_DIRECT = AUDIT / "bird_dev2024_thinking_direct_115.events.jsonl"
BASE_WORKFLOW = AUDIT / "bird_dev2024_thinking_full_workflow_115.json"
BASE_PAIRED = AUDIT / "bird_dev2024_thinking_115_ex.json"
BASE_FULL = AUDIT / "bird_dev2024_thinking_full_workflow_115_ex.json"


def generate(key, prompt, question, schema, grounding=None):
    attempts = []
    for budget in BUDGETS:
        result = call_once(key, prompt, question, schema, grounding,
                           settings={**THINKING, "max_tokens": budget}, timeout=REQUEST_TIMEOUT,
                           capture_reasoning=True)
        attempts.append({"max_tokens": budget, "status": result["status"],
                         "finish_reason": result.get("finish_reason"), "usage": result.get("usage")})
        if result.get("finish_reason") != "length":
            break
    return {**result, "generation_attempts": attempts}


class LengthRetry(FullThinkingReplay):
    generate = staticmethod(generate)

    def __init__(self, key, path, cases, stages):
        super().__init__(key, path, {case_id: cases[case_id] for case_id in stages})
        self.state.update(generation_budgets=list(BUDGETS), resumed_stages=stages,
                          previous_trace_sha256=sha256(BASE_WORKFLOW))
        for case_id, stage in stages.items():
            self.questions[case_id]["book_id"] = case_id
            if stage == "N4":
                original = cases[case_id]["M1"]
                if (any(original[name]["status"] != "done" for name in ("N1", "N2", "N3"))
                        or self.snapshots[cases[case_id]["db_id"]][1] != original["N2"]["snapshot_sha256"]):
                    raise ValueError(f"Cannot resume the frozen upstream stages for {case_id}")
                self.state["cases"][case_id]["M1"] = {name: original[name] for name in ("N1", "N2", "N3")}
        self.save()


def read_inputs():
    full, paired, workflow = (load(path) for path in (BASE_FULL, BASE_PAIRED, BASE_WORKFLOW))
    with BASE_DIRECT.open(encoding="utf-8") as stream:
        identity = json.loads(next(stream))
        answers = {row["case_id"]: row for line in stream if (row := json.loads(line))}
    cases = workflow["cases"]
    if (full["workflow_sha256"] != sha256(BASE_WORKFLOW) or paired["direct_sha256"] != sha256(BASE_DIRECT)
            or len(cases) != 115 or any(artifact.keys() != cases.keys() for artifact in (
                full["cases"], paired["cases"], answers,
            )) or identity["thinking_settings"] != THINKING or workflow["thinking_settings"] != THINKING
            or workflow["reflection"]):
        raise ValueError("The original EX results and generation traces do not agree")
    return full["cases"], paired["cases"], cases, answers


def status(node):
    return {key: node[key] for key in ("status", "finish_reason", "error", "generation_attempts", "sql") if key in node}


def summarize(full, paired, workflow_retry, direct_retry, questions, stages):
    counts, pairs, details = Counter(), Counter(), {}
    for case_id, row in paired.items():
        baseline = {"direct": row["ex"]["direct_on"], "workflow": full[case_id]["ex"]}
        previous = {"direct": row["candidates"].get("direct_on"),
                    "workflow": full[case_id]["candidates"].get("workflow_n1_n4_on")}
        final = dict(previous)
        new = {}
        if case_id in direct_retry:
            new["direct"] = direct_retry[case_id]
        if case_id in stages:
            new["workflow"] = workflow_retry[case_id]["M1"]["N4"]
        if new:
            q = questions[case_id]
            candidates = {arm: answer["sql"] for arm, answer in new.items() if answer["status"] == "done"}
            _, scored = score_question((case_id, q["db_id"], q["difficulty"], q["SQL"], candidates, {}, False))
            final.update({arm: scored["candidates"].get(arm) for arm in new})
        ex = {arm: (result or {}).get("ex", 0) for arm, result in final.items()}
        subsets = ["all"] if row["gold_pending_reason"] else ["all", "without_gold_pending"]
        if all(result is not None and result["execution_error"] is None for result in final.values()):
            subsets.append("both_executed")
        for subset in subsets:
            counts[subset, "n"] += 1
            for arm, points in ex.items():
                counts[subset, arm] += points
                counts[subset, arm + "_sql"] += final[arm] is not None
            pairs[subset, f"{ex['direct']}-{ex['workflow']}"] += 1
        info = {"ex_before": baseline, "ex_after": ex, "old_result": previous, "result": final,
                "gold_pending_reason": row["gold_pending_reason"]}
        if case_id in stages:
            case = workflow_retry[case_id]["M1"]
            stage = stages[case_id]
            info["workflow_resume"] = {"stage": stage, "resumed": status(case[stage]),
                                       "n4_attempts": [status(a) for a in case["N4"].get("attempts", [])]}
        if case_id in direct_retry:
            info["direct_resume"] = status(direct_retry[case_id])
        details[case_id] = info
    return {"summary": {f"{a}:{b}": n for (a, b), n in counts.items()},
            "pairs": {f"{a}:{b}": n for (a, b), n in pairs.items()}, "cases": details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.with_suffix(".workflow.json")
    if any(path.exists() for path in (args.output, output, output.with_suffix(".events.jsonl"))):
        parser.error("Choose a new output path")
    full, paired, cases, answers = read_inputs()
    questions = load_questions()
    direct_ids = [case_id for case_id, node in answers.items() if node.get("finish_reason") == "length"]
    stages = {}
    for case_id, case in cases.items():
        n1, n4 = case["M1"]["N1"], case["M1"]["N4"]
        if n1.get("finish_reason") == "length":
            stages[case_id] = "N1"
        elif any(attempt.get("finish_reason") == "length" for attempt in n4.get("attempts", [])):
            stages[case_id] = "N4"
    dbs = {case["db_id"]: snapshot(case["db_id"]) for case in cases.values()}
    for case in cases.values():
        upstream = case["M1"]["N2"]
        if upstream["status"] == "done" and dbs[case["db_id"]][1] != upstream["snapshot_sha256"]:
            raise ValueError("A benchmark snapshot differs from the baseline")
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key required")
    batch = LengthRetry(key, output, cases, stages)
    with ThreadPoolExecutor(max_workers=max(1, len(direct_ids))) as pool:
        jobs = {case_id: pool.submit(direct, key, questions[case_id], input_schema(cases[case_id]["db_id"]),
                                     generate=generate) for case_id in direct_ids}
        if stages:
            run_workflow(batch, min(8, len(stages)), stage_timeout_ms=4 * REQUEST_TIMEOUT * 1000 + 30000)
        retried = {case_id: job.result() for case_id, job in jobs.items()}
    report = summarize(full, paired, batch.state["cases"], retried, questions, stages)
    if any(sqlite_hash(path) != digest for path, digest, _, _ in dbs.values()):
        raise ValueError("A benchmark snapshot changed during the comparison")
    report.update(metric="BIRD SQLite exact set EX", timeout_seconds=TIMEOUT, reflection=False,
                  initial_settings=THINKING, retry_budgets=BUDGETS, direct_retry_ids=sorted(direct_ids),
                  workflow_retry_stages=dict(sorted(stages.items())), workflow_retry_sha256=sha256(output))
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({name: report[name] for name in ("summary", "pairs")}, indent=2))


if __name__ == "__main__":
    main()
