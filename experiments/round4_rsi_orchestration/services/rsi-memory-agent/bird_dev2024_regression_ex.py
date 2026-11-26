"""Score the guarded 175-case replay after generation, using published BIRD Gold."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path

from bird_dev2024_ceiling import TIMEOUT, score_question
from bird_dev2024_n1_experiment import AUDIT, DEV, load_questions
from bird_dev2024_regression_replay import SOURCE, selected_cases
from bird_dev2024_workflow_ex import sha256


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 13))
    parser.add_argument("--remaining", action="store_true", help="Score the 115-case scoped Memory replay.")
    args = parser.parse_args()
    workflow = json.loads(args.trace.read_text(encoding="utf-8"))
    cases = workflow["cases"]
    gold_pending = {}
    cohort = selected_cases()
    previous_trace = None
    if args.remaining:
        from bird_dev2024_unrecovered_replay import EARLIER_TRACE, selected_cases as remaining_cases
        from n4_recovery_memory import REGISTRY

        cohort = remaining_cases()
        previous_trace = json.loads(EARLIER_TRACE.read_text(encoding="utf-8"))["cases"]
        if workflow["previous_replay_sha256"] != sha256(EARLIER_TRACE) or workflow["memory_sha256"] != sha256(REGISTRY):
            raise ValueError("Trace does not match the scoped replay or Memory registry.")
        gold_pending = json.loads((AUDIT / "bird_dev2024_unrecovered_gold_pending.json").read_text(encoding="utf-8"))["cases"]
        if set(gold_pending) - cohort:
            raise ValueError("A pending Gold ID falls outside the selected cohort.")
    if (cases.keys() != cohort or workflow["source_workflow_sha256"] != sha256(SOURCE)
            or workflow["frozen_n1"]["dataset_sha256"] != sha256(DEV)):
        raise ValueError("Trace does not match the frozen 175-case replay.")
    entries, stages, findings = [], {}, Counter()
    questions = load_questions()
    for key, case in cases.items():
        q = questions[key]
        if case["db_id"] != q["db_id"] or case["question"] != q["question"]:
            raise ValueError(f"Question mismatch for {key}")
        chain = case["M1"]
        n4 = chain["N4"]
        attempts = n4.get("attempts", [])
        candidates = {"accepted": n4["sql"]} if n4["status"] == "done" else {}
        draft = (attempts[0].get("sql") if attempts else None)
        if draft and draft != candidates.get("accepted"):
            candidates["first_draft"] = draft
        entries.append((key, q["db_id"], q["difficulty"], q["SQL"], candidates, {}, False))
        findings.update({
            (item["code"], item["severity"], "first"): 1 for item in (attempts[0].get("findings", []) if attempts else [])
        })
        findings.update({(item["code"], item["severity"], "accepted"): 1 for item in n4.get("findings", [])})
        stages[key] = {"n4": n4["status"], "n4_error": n4.get("error"), "n4_attempts": len(attempts),
                       "draft_same": bool(draft and draft == candidates.get("accepted")),
                       "delivered": chain["N6"].get("outcome") == "delivered",
                       "execution_error": chain["N5"].get("error")}
        if args.remaining:
            prior_attempts = previous_trace[key]["M1"]["N4"].get("attempts", [])
            stages[key].update(
                gold_pending_reason=gold_pending.get(key),
                memory_rules=n4.get("activated_recovery_rule_ids", []),
                previously_no_model_response=bool(prior_attempts and
                                                  prior_attempts[0]["model_status"] != "response"),
            )
    results, summary, memory_scores = {}, Counter(), {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = [pool.submit(score_question, entry) for entry in entries]
        for job in as_completed(jobs):
            case_id, record = job.result()
            status = stages[case_id]
            candidates = record["candidates"]
            accepted = candidates.get("accepted", {}).get("ex", 0)
            first = accepted if status["draft_same"] else candidates.get("first_draft", {}).get("ex", 0)
            delivered = accepted and status["delivered"]
            results[case_id] = {**record, **status, "ex": int(accepted), "first_attempt_ex": int(first)}
            summary.update({"total": 1, "recovered_ex": accepted, "delivered_ex": delivered,
                            "first_attempt_ex": first, "n4_accepted": status["n4"] == "done",
                            "revised_cases": status["n4_attempts"] == 2, "model_calls": status["n4_attempts"],
                            "revision_0_to_1": status["n4_attempts"] == 2 and not first and bool(accepted),
                            "revision_1_to_0": status["n4_attempts"] == 2 and bool(first) and not accepted,
                            "gold_failed": bool(record["gold_error"])})
            if args.remaining:
                pending = bool(status["gold_pending_reason"])
                activated = bool(status["memory_rules"])
                summary.update({
                    "gold_pending": pending, "gold_pending_official_matches": accepted if pending else 0,
                    "gold_not_pending": not pending, "recovered_gold_not_pending": accepted if not pending else 0,
                    "delivered_gold_not_pending": delivered if not pending else 0,
                    "memory_activated": activated, "recovered_with_memory_activated": accepted if activated else 0,
                    "recovered_previous_transport_failure": accepted if status["previously_no_model_response"] else 0,
                })
                for rule in set(status["memory_rules"]):
                    memory_scores.setdefault(rule, Counter()).update(
                        {"activated": 1, "official_ex": accepted, "ex_without_pending_gold": accepted if not pending else 0}
                    )
    result = {
        "cohort": ("115 cases unresolved after the first guarded replay" if args.remaining
                   else "175 previously correct-to-wrong pairs executable on both versions"),
        "saved_previous_workflow_ex": 0,
        "metric": "BIRD SQLite row-set EX", "pair_timeout_seconds": TIMEOUT,
        "trace_sha256": sha256(args.trace), "summary": summary,
        "finding_case_counts": {f"{stage}:{severity}:{code}": count
                                for (code, severity, stage), count in sorted(findings.items())},
        "cases": dict(sorted(results.items())),
    }
    if args.remaining:
        result.update(memory_scores=memory_scores, gold_pending_cases=gold_pending)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(json.dumps({k: v for k, v in result.items() if k in {"summary", "finding_case_counts", "memory_scores"}}, indent=2))


if __name__ == "__main__":
    main()
