"""Score saved Dev 2024 workflow SQL using the existing SQLite EX evaluator."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path

from bird_dev2024_ceiling import AUDIT, DB_ROOT, DEV, TIMEOUT, score_question


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(trace):
    saved = trace["cases"]
    rows = json.loads(DEV.read_text(encoding="utf-8"))
    dataset = {f"D24-{int(row['question_id']):04d}": row for row in rows}
    if (len(dataset) != 1534 or saved.keys() != dataset.keys()
            or trace["frozen_n1"]["dataset_sha256"] != sha256(DEV)):
        raise ValueError("Workflow output does not match these Dev 2024 question IDs.")
    hashes = defaultdict(set)
    entries = []
    for case_id, row in dataset.items():
        case = saved[case_id]
        db_id = row["db_id"]
        if case["db_id"] != db_id or case["question"] != row["question"]:
            raise ValueError(f"{case_id} question or database differs.")
        n2 = case["M1"].get("N2", {})
        if n2.get("status") == "done":
            hashes[db_id].add(n2["snapshot_sha256"])
        n4 = case["M1"].get("N4", {})
        candidates = {"workflow": n4["sql"]} if n4.get("status") == "done" and n4.get("sql") else {}
        entries.append((case_id, db_id, row["difficulty"], row["SQL"], candidates, {}, False))
    for db_id in {row["db_id"] for row in rows}:
        path = DB_ROOT / db_id / f"{db_id}.sqlite"
        if hashes[db_id] != {sha256(path)}:
            raise ValueError(f"{db_id} does not match the recorded workflow snapshot.")
    return entries


def combine(scores, trace, historical):
    totals, by_difficulty, transitions, paired_rsi = Counter(), defaultdict(Counter), Counter(), Counter()
    for case_id, record in scores.items():
        chain = trace["cases"][case_id]["M1"]
        old = historical["cases"][case_id]["candidates"]
        new = record["candidates"].get("workflow", {})
        ex = new.get("ex", 0)
        old_ex = old["deepseek"]["ex"]
        delivered = chain.get("N6", {}).get("outcome") == "delivered"
        capped = chain.get("N5", {}).get("error") == "ROW_LIMIT_EXCEEDED"
        count = {
            "total": 1, "new_correct": ex, "historical_deepseek_correct": old_ex,
            "delivered_correct": ex if delivered else 0,
            "n4_sql_available": bool(new), "delivered": delivered,
            "gold_failed": bool(record["gold_error"]), "prediction_failed": bool(new.get("execution_error")),
            "workflow_row_capped": capped, "workflow_row_capped_but_ex_correct": ex if capped else 0,
        }
        totals.update(count)
        by_difficulty[record["difficulty"]].update(count)
        transitions[(("correct" if old_ex else "wrong") + "_to_" + ("correct" if ex else "wrong"))] += 1
        if "rsi_m1" in old:
            paired_rsi.update({"total": 1, "historical_rsi_m1_correct": old["rsi_m1"]["ex"], "new_correct": ex})
        record["ex"] = ex
        record["historical_deepseek_ex"] = old_ex
        record["historical_rsi_m1_ex"] = old["rsi_m1"]["ex"] if "rsi_m1" in old else None
        record["workflow_delivered"] = delivered
        record["workflow_execution_error"] = chain.get("N5", {}).get("error")
    return {"totals": totals, "by_difficulty": by_difficulty, "historical_deepseek_transitions": transitions,
            "historical_rsi_m1_available_subset": paired_rsi}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 13))
    args = parser.parse_args()
    trace = json.loads(args.trace.read_text(encoding="utf-8"))
    baseline = AUDIT / "bird_dev2024_ex_ceiling.json"
    historical = json.loads(baseline.read_text(encoding="utf-8"))
    entries = prepare(trace)
    if historical["sources"]["dev_sha256"] != sha256(DEV) or historical["cases"].keys() != trace["cases"].keys():
        raise ValueError("Historical baseline uses a different development set.")
    results = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = [pool.submit(score_question, entry) for entry in entries]
        for idx, job in enumerate(as_completed(jobs), 1):
            case_id, result = job.result()
            results[case_id] = result
            if idx % 250 == 0 or idx == len(entries):
                print(f"EX evaluated {idx}/{len(entries)}", flush=True)
    results = dict(sorted(results.items()))
    summary = combine(results, trace, historical)
    result = {
        "metric": "Exact SQLite row-set EX, published Gold, read-only, no row cap, paired time budget",
        "pair_timeout_seconds": TIMEOUT, "missing_sql_scores_zero": True,
        "workflow_trace_sha256": sha256(args.trace), "dataset_sha256": sha256(DEV),
        "historical_ex_sha256": sha256(baseline), "summary": summary, "cases": results,
    }
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
