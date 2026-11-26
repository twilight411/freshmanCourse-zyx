"""Compare raw EX against the recorded N3-on and direct-thinking controls."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path

from bird_dev2024_ceiling import TIMEOUT
from bird_dev2024_n2_replay import snapshot
from bird_dev2024_n3_off_all import inputs, verify
from bird_dev2024_n3_off_control import load
from bird_dev2024_thinking_all_ex import DEADLINES, evaluate, generation_failure
from bird_dev2024_workflow_ex import sha256


ARMS = ("direct", "n3_on", "n3_off")


def score(item):
    book, question, before, after, baseline, direct = item
    n4 = after["N4"]
    candidates, failed = {}, {}
    if n4["status"] == "done":
        candidates["n3_off"] = n4["sql"]
    else:
        stage = next((name for name in ("N1", "N2", "N3", "N4") if after[name]["status"] == "failed"), "N4")
        failed["n3_off"] = generation_failure(after[stage], stage)
    pending = baseline["gold_pending_from_115_audit"]
    _, evaluated = evaluate((book, question, candidates, failed, pending))
    old_rules = before["N3"]
    active = [rule["rule_id"] for rule in old_rules.get("active_rules", [])]
    scoped = [rule["id"] for rule in old_rules.get("activated_recovery_rules", [])]
    prior = {"n3_on": baseline["results"].get("memory_off", {}).get("before"),
             "direct": direct["results"].get("direct", {}).get("before")}
    new = evaluated["results"].get("n3_off", {}).get("before")
    evaluated.update(ex={arm: (candidate or {}).get("ex", 0) for arm, candidate in {**prior, "n3_off": new}.items()},
                     raw_results={**prior, "n3_off": new}, n3_on_rules=active, n3_on_recovery_rules=scoped,
                     n3_off_n4_attempts=len(n4.get("attempts", [])),
                     recorded_control_gold_errors={"n3_on": baseline["gold_error"], "direct": direct["gold_error"]})
    return book, evaluated


def summarize(rows):
    totals, paired = defaultdict(Counter), defaultdict(Counter)
    for row in rows.values():
        active = bool(row["n3_on_rules"] or row["n3_on_recovery_rules"])
        scopes = ["all", "n3_rules_active" if active else "n3_rules_inactive", "db:" + row["db_id"]]
        if row["n3_on_recovery_rules"]:
            scopes.append("n3_recovery_rules_active")
        if not row["gold_pending_from_115_audit"]:
            scopes.append("excluding_13_known_gold_pending")
        for scope in scopes:
            count = totals[scope]
            comparison = paired[scope]
            count.update(n=1, gold_execution_failure=int(bool(row["gold_error"])))
            for arm in ARMS:
                entry = row["raw_results"][arm]
                count[f"{arm}:ex"] += row["ex"][arm]
                count[f"{arm}:generated_sql"] += entry is not None
                count[f"{arm}:timeout"] += entry is not None and entry["execution_error"] in DEADLINES
            for base in ("direct", "n3_on"):
                comparison[f"{base}_to_n3_off:{row['ex'][base]}-{row['ex']['n3_off']}"] += 1
    return totals, paired


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", type=Path, required=True)
    parser.add_argument("--score", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 13))
    args = parser.parse_args()
    if args.score.exists():
        parser.error("Choose a new score path")
    identity, questions, original, baseline, direct = inputs()
    workflow = load(args.workflow)
    cases = workflow["cases"]
    if workflow["experiment"] != identity or cases.keys() != questions.keys():
        raise ValueError("The workflow trace does not match this evaluation")
    verify(cases, original)
    for item in cases.values():
        n2 = item["M1"]["N2"]
        if n2["status"] == "done" and n2["snapshot_sha256"] != snapshot(item["db_id"])[1]:
            raise ValueError(f"Database snapshot changed for {item['db_id']}")
    jobs = {i: (i, q, original[i]["M1"], cases[i]["M1"], baseline[i], direct[i]) for i, q in questions.items()}
    rows = {}
    with args.score.with_suffix(".events.jsonl").open("x", encoding="utf-8") as journal:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(score, item) for item in jobs.values()]
            for count, future in enumerate(as_completed(futures), 1):
                i, rows[i] = future.result()
                print(json.dumps({"case_id": i, **rows[i]}, ensure_ascii=False), file=journal, flush=True)
                if count % 100 == 0 or count == len(futures):
                    print(f"Scored {count}/{len(futures)} pairs", flush=True)
        rechecks = sorted(i for i, row in rows.items() if row["gold_error"] and not row["recorded_control_gold_errors"]["n3_on"])
        for i in rechecks:
            _, rows[i] = score(jobs[i])
            print(json.dumps({"case_id": i, **rows[i]}, ensure_ascii=False), file=journal, flush=True)
    totals, pairs = summarize(rows)
    drift = sorted(i for i, row in rows.items() if any(error != row["gold_error"]
                                                       for error in row["recorded_control_gold_errors"].values()))
    summary = {"experiment": identity, "metric": "BIRD SQLite exact set EX", "timeout_seconds": TIMEOUT,
               "n3_off_trace_sha256": sha256(args.workflow), "summary": totals, "pairs": pairs,
               "gold_reference_serial_rechecks": rechecks, "gold_execution_status_differences": drift,
               "cases": dict(sorted(rows.items()))}
    with args.score.open("x", encoding="utf-8") as output:
        json.dump(summary, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(json.dumps({key: totals[key] for key in ("all", "n3_rules_active", "n3_rules_inactive")}, indent=2))
    print(json.dumps({key: pairs[key] for key in ("all", "n3_rules_active", "n3_rules_inactive")}, indent=2))


if __name__ == "__main__":
    main()
