"""Compare one direct SQL generation against the scoped 115-question workflow."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
import getpass
import json
from pathlib import Path

import sqlglot
from sqlglot import exp

from bird_dev2024_ceiling import TIMEOUT, score_question
from bird_dev2024_n1_experiment import AUDIT, MODEL, SETTINGS, input_schema, load_questions, call_once
from bird_dev2024_n2_replay import snapshot, sqlite_hash
from bird_dev2024_workflow_ex import sha256
from n4_binding_guard import parse_model_sql


WORKFLOW = AUDIT / "bird_dev2024_scoped_memory_115_final.json"
EARLIER_SCORE = AUDIT / "bird_dev2024_scoped_memory_115_final_ex.json"
PROMPT = (
    'Generate a single read-only SQLite query. Return only one JSON object, e.g. '
    '{"sql":"SELECT COUNT(*) FROM example","outputs":["count"]}. '
    "Use the question, supplied evidence and exact identifiers from the schema. "
    "Return exactly the answer fields requested, in question order, one per top-level SELECT expression. "
    "Preserve every explicit filter, result grain, grouping, ranking, and relevant population. "
    "Keep intermediate fields out of the result. Emit exactly one JSON object without Markdown or extra text."
)


def direct(key, case, schema, *, generate=call_once):
    result = generate(key, PROMPT, case, schema)
    if result["status"] != "response" or result.get("finish_reason") != "stop":
        return {**result, "status": "failed", "reason": "response_incomplete"}
    try:
        item = parse_model_sql(result["content"])
        parsed = sqlglot.parse(item["sql"], read="sqlite")
        if len(parsed) != 1 or not isinstance(parsed[0], exp.Query):
            raise ValueError("Expected one read-only query")
    except (ValueError, sqlglot.errors.SqlglotError) as error:
        return {**result, "status": "failed", "reason": str(error)[:220]}
    return {"status": "done", **item, "usage": result.get("usage"), "reported_model": result.get("reported_model"),
            **{name: result[name] for name in ("reasoning_content", "generation_attempts") if name in result}}


def score(cases, earlier, questions, direct_answers, workers):
    pairs, change_counts, tallies, fresh_delta = {}, Counter(), Counter(), []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = {}
        for case_id, case in cases.items():
            q = questions[case_id]
            chain = case["M1"]
            sqls = {}
            if direct_answers[case_id]["status"] == "done":
                sqls["direct"] = direct_answers[case_id]["sql"]
            if chain["N4"]["status"] == "done":
                sqls["workflow"] = chain["N4"]["sql"]
            entry = (case_id, case["db_id"], q["difficulty"], q["SQL"], sqls, {}, False)
            jobs[pool.submit(score_question, entry)] = case_id
        for job in as_completed(jobs):
            case_id, data = job.result()
            attempts = data["candidates"]
            a = attempts.get("direct", {}).get("ex", 0)
            c = attempts.get("workflow", {}).get("ex", 0)
            old_c = earlier[case_id]["ex"]
            pending = earlier[case_id]["gold_pending_reason"]
            pair_state = f"direct_{a}_workflow_{c}"
            change_counts[pair_state] += 1
            tallies.update({"all": 1, "direct": a, "workflow": c,
                            "direct_has_sql": "direct" in attempts, "workflow_has_sql": "workflow" in attempts})
            if not pending:
                tallies.update({"not_pending": 1, "direct_not_pending": a, "workflow_not_pending": c})
                change_counts[f"not_pending:{pair_state}"] += 1
            if old_c != c:
                fresh_delta.append(case_id)
            pairs[case_id] = {"direct_ex": a, "workflow_ex": c, "gold_pending": pending, **data}
    return {"summary": dict(tallies), "paired_transitions": dict(change_counts),
            "workflow_changed_on_rescoring": sorted(fresh_delta), "cases": dict(sorted(pairs.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--score", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6, choices=range(1, 13))
    args = parser.parse_args()
    if args.trace.exists() or args.score.exists():
        parser.error("Choose new output paths.")
    workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    earlier = json.loads(EARLIER_SCORE.read_text(encoding="utf-8"))
    cases, questions = workflow["cases"], load_questions()
    if earlier["trace_sha256"] != sha256(WORKFLOW) or len(cases) != 115 or cases.keys() != earlier["cases"].keys():
        raise ValueError("The workflow and published results do not identify the same 115 cases.")
    dbs = {case["db_id"]: snapshot(case["db_id"]) for case in cases.values()}
    schemas = {db: input_schema(db) for db in dbs}
    for case_id, case in cases.items():
        db = case["db_id"]
        if (case["question"] != questions[case_id]["question"] or db != questions[case_id]["db_id"]
                or case["M1"]["N2"]["snapshot_sha256"] != dbs[db][1]):
            raise ValueError(f"Case or snapshot mismatch for {case_id}")
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key required.")
    answered = {}
    with args.trace.open("x", encoding="utf-8") as journal, ThreadPoolExecutor(max_workers=args.workers) as pool:
        identity = {"model": MODEL, "settings": SETTINGS, "workflow_sha256": sha256(WORKFLOW),
                    "prompt": PROMPT, "cases": sorted(cases)}
        print(json.dumps(identity, ensure_ascii=False), file=journal, flush=True)
        jobs = {}
        for case_id, case in cases.items():
            q = {"question": questions[case_id]["question"], "evidence": questions[case_id].get("evidence", "")}
            jobs[pool.submit(direct, key, q, schemas[case["db_id"]])] = case_id
        for count, job in enumerate(as_completed(jobs), 1):
            case_id = jobs[job]
            answered[case_id] = job.result()
            print(json.dumps({"case_id": case_id, **answered[case_id]}, ensure_ascii=False), file=journal, flush=True)
            if count % 25 == 0 or count == len(jobs):
                print(f"Direct generations {count}/{len(jobs)}", flush=True)
    report = score(cases, earlier["cases"], questions, answered, args.workers)
    if any(sqlite_hash(path) != digest for path, digest, _, _ in dbs.values()):
        raise ValueError("Database snapshot changed during the comparison.")
    report.update(metric="BIRD SQLite exact set EX", timeout_seconds=TIMEOUT,
                  scope="115 selected prior regression cases", control=identity,
                  direct_trace_sha256=sha256(args.trace))
    with args.score.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({k: v for k, v in report.items() if k in {
        "summary", "paired_transitions", "workflow_changed_on_rescoring",
    }}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
