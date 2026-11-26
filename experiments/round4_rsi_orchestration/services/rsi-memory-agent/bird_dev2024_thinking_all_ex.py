"""Score all 1534 paired outputs and retest proven equivalent SQLite rewrites."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import sqlglot

from bird_dev2024_ceiling import DB_ROOT, TIMEOUT, execute, read_only
from bird_dev2024_n1_experiment import DEV, load_questions
from bird_dev2024_n2_replay import snapshot
from bird_dev2024_n3_off_control import load
from bird_dev2024_thinking_all import LENGTH_SCORE, read_direct
from bird_dev2024_workflow_ex import sha256
from sqlite_performance_rewrite import plan_details, rewrite_correlated_exists, rewrite_scan_order


DEADLINES = {"SQLITE_INTERRUPT", "DEADLINE_EXCEEDED"}
ARMS = ("direct", "workflow")


def points(rows, reference, gold_seconds, seconds):
    return int(rows is not None and rows == reference and seconds + gold_seconds < TIMEOUT)


def score_candidate(connection, path, sql, reference, gold_seconds):
    rows, error, seconds = execute(connection, sql, TIMEOUT)
    before = {"ex": points(rows, reference, gold_seconds, seconds), "execution_error": error,
              "seconds": round(seconds, 4)}
    if error not in DEADLINES:
        return {"before": before, "after": before}
    return retry_equivalent(connection, path, sql, reference, gold_seconds, before)


def retry_equivalent(connection, path, sql, reference, gold_seconds, before):
    try:
        plan = plan_details(connection, sql)
        with closing(sqlite3.connect(path, uri=True, timeout=2)) as metadata:
            metadata.execute("PRAGMA query_only=ON")
            rewritten = rewrite_correlated_exists(connection, metadata, sql, plan)
        if not rewritten:
            rewritten = rewrite_scan_order(connection, sql, plan)
        original_plan = [row[-1] for row in plan]
    except (sqlite3.Error, sqlglot.errors.SqlglotError) as exc:
        return {"before": before, "after": before, "rewrite_error": str(exc)[:240]}
    if not rewritten:
        return {"before": before, "after": before, "original_plan": original_plan}
    rows, error, seconds = execute(connection, rewritten["sql"], TIMEOUT)
    after = {"ex": points(rows, reference, gold_seconds, seconds), "execution_error": error,
             "seconds": round(seconds, 4)}
    return {"before": before, "after": after, "original_plan": original_plan, "rewrite": rewritten}


def evaluate(row):
    case_id, q, candidates, failed, gold_pending = row
    db_id = q["db_id"]
    path = (DB_ROOT / db_id / f"{db_id}.sqlite").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(path, uri=True, timeout=2)) as connection:
        read_only(connection)
        reference, gold_error, gold_seconds = execute(connection, q["SQL"], TIMEOUT)
        results = {arm: score_candidate(connection, path, sql, reference, gold_seconds)
                   for arm, sql in candidates.items()}
    return case_id, {"db_id": db_id, "difficulty": q["difficulty"], "gold_error": gold_error,
                     "gold_seconds": round(gold_seconds, 4), "gold_pending_from_115_audit": gold_pending,
                     "results": results, "generation_failures": failed}


def recheck_timeouts(case_id, q, candidates, prior):
    db_id = q["db_id"]
    path = (DB_ROOT / db_id / f"{db_id}.sqlite").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(path, uri=True, timeout=2)) as connection:
        read_only(connection)
        reference, gold_error, gold_seconds = execute(connection, q["SQL"], TIMEOUT)
        if gold_error != prior["gold_error"]:
            return case_id, {**prior, "recheck_gold_execution_changed": True}
        for arm, sql in candidates.items():
            old = prior["results"][arm]
            new = retry_equivalent(connection, path, sql, reference, gold_seconds, old["before"])
            if "rewrite" in new:
                prior["results"][arm] = new
    return case_id, prior


def generation_failure(node, stage):
    logs = node.get("attempts", [])
    last = logs[-1] if logs else node
    retries = last.get("generation_attempts", [])
    end = retries[-1] if retries else last
    return {"stage": stage, "error": node.get("error", node.get("reason", node["status"])),
            "finish_reason": end.get("finish_reason"), "model_status": end.get("model_status", end.get("status")),
            "http_status": end.get("http_status")}


def prepare(workflow, direct, questions, reused):
    dbs = {db_id: snapshot(db_id)[1] for db_id in {q["db_id"] for q in questions.values()}}
    for case_id, q in questions.items():
        case = workflow[case_id]
        chain = case["M1"]
        if (case["db_id"] != q["db_id"] or case["question"] != q["question"]
                or chain["N6"]["status"] not in {"done", "skipped", "failed"}):
            raise ValueError(f"Unexpected question or unfinished workflow for {case_id}")
        upstream = chain["N2"]
        if upstream["status"] == "done" and upstream["snapshot_sha256"] != dbs[q["db_id"]]:
            raise ValueError(f"Database snapshot changed for {case_id}")
        accepted, failed = {}, {}
        for arm, candidate in (("direct", direct[case_id]), ("workflow", chain["N4"])):
            if candidate["status"] == "done":
                accepted[arm] = candidate["sql"]
            elif arm == "direct":
                failed[arm] = generation_failure(candidate, "direct")
            else:
                stage = next((node for node in ("N1", "N2", "N3", "N4") if chain[node]["status"] == "failed"), "N4")
                failed[arm] = generation_failure(chain[stage], stage)
        pending = reused.get(case_id, {}).get("gold_pending_reason")
        yield case_id, q, accepted, failed, pending


def summarize(rows):
    tables, pairs, failures = {}, {}, Counter()
    for row in rows.values():
        axes = ["all", f"db:{row['db_id']}", f"difficulty:{row['difficulty']}"]
        if not row["gold_pending_from_115_audit"]:
            axes.append("excluding_13_known_gold_pending")
        for arm, failure in row["generation_failures"].items():
            failures[f"{arm}:{failure['stage']}:{failure['finish_reason'] or failure['error']}"] += 1
        for axis in axes:
            tally = tables.setdefault(axis, Counter())
            pair = pairs.setdefault(axis, Counter())
            tally.update(n=1, gold_error=int(bool(row["gold_error"])))
            for phase in ("before", "after"):
                scores = {}
                for arm in ARMS:
                    result = row["results"].get(arm, {})
                    candidate = result.get(phase, {})
                    scores[arm] = candidate.get("ex", 0)
                    tally[f"{arm}:{phase}:ex"] += scores[arm]
                    tally[f"{arm}:{phase}:timeout"] += candidate.get("execution_error") in DEADLINES
                    tally[f"{arm}:{phase}:other_execution_error"] += bool(candidate.get("execution_error")) and candidate["execution_error"] not in DEADLINES
                pair[f"{phase}:{scores['direct']}-{scores['workflow']}"] += 1
            for arm in ARMS:
                result = row["results"].get(arm, {})
                tally[f"{arm}:generated_sql"] += bool(result)
                tally[f"{arm}:rewrites"] += "rewrite" in result
    return tables, pairs, failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", type=Path, required=True)
    parser.add_argument("--direct", type=Path, required=True)
    parser.add_argument("--score", type=Path, required=True)
    parser.add_argument("--retry-timeouts-from", type=Path)
    parser.add_argument("--workers", type=int, default=6, choices=range(1, 13))
    args = parser.parse_args()
    if args.score.exists():
        parser.error("Choose a new score path")
    questions, workflow = load_questions(), load(args.workflow)
    identity = workflow["experiment"]
    direct = read_direct(args.direct, identity)
    if (identity["dataset_sha256"] != sha256(DEV) or workflow["reflection"] or len(questions) != 1534
            or questions.keys() != workflow["cases"].keys() or questions.keys() != direct.keys()):
        raise ValueError("The generation artifacts do not cover the same full cohort")
    rows = {}
    workflow_hash, direct_hash = sha256(args.workflow), sha256(args.direct)
    if args.retry_timeouts_from:
        initial = load(args.retry_timeouts_from)
        rows = initial["cases"]
        if (rows.keys() != questions.keys() or initial["workflow_sha256"] != workflow_hash
                or initial["direct_sha256"] != direct_hash or initial["timeout_seconds"] != TIMEOUT):
            raise ValueError("The prior report is unrelated to this paired experiment")
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = []
        for task in prepare(workflow["cases"], direct, questions, load(LENGTH_SCORE)["cases"]):
            if not args.retry_timeouts_from:
                jobs.append(pool.submit(evaluate, task))
                continue
            case_id, q, sqls, *_ = task
            prior = rows[case_id]
            unresolved = {arm: sql for arm, sql in sqls.items()
                          if prior["results"][arm]["after"]["execution_error"] in DEADLINES}
            if unresolved:
                jobs.append(pool.submit(recheck_timeouts, case_id, q, unresolved, prior))
        with args.score.with_suffix(".events.jsonl").open("a", encoding="utf-8") as journal:
            for count, job in enumerate(as_completed(jobs), 1):
                case_id, rows[case_id] = job.result()
                print(json.dumps({"case_id": case_id, **rows[case_id]}, ensure_ascii=False), file=journal, flush=True)
                if count % 100 == 0 or count == len(jobs):
                    print(f"Scored {count}/{len(jobs)} paired cases", flush=True)
    tables, pairs, failures = summarize(rows)
    report = {"experiment": identity, "metric": "BIRD SQLite exact set EX", "timeout_seconds": TIMEOUT,
              "workflow_sha256": workflow_hash, "direct_sha256": direct_hash,
              "summary": tables, "pairs": pairs, "generation_failures": failures, "cases": dict(sorted(rows.items()))}
    if args.retry_timeouts_from:
        report["initial_report_sha256"] = sha256(args.retry_timeouts_from)
    with args.score.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({"all": tables["all"], "pairs": pairs["all"], "generation_failures": failures}, indent=2))


if __name__ == "__main__":
    main()
