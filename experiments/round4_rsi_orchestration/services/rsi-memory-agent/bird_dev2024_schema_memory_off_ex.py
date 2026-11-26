"""Score the paired N1 Schema Memory ablation on BIRD Dev 2024."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import lru_cache
import json
from pathlib import Path

import sqlglot

from bird_dev2024_ceiling import TIMEOUT
from bird_dev2024_n1_compare import empty, parse_new, reference
from bird_dev2024_n1_score import exact_catalog
from bird_dev2024_n2_replay import snapshot
from bird_dev2024_n3_off_control import load
from bird_dev2024_schema_memory_off import BASE_SCORE, BASE_WORKFLOW, experiment_inputs
from bird_dev2024_thinking_all_ex import DEADLINES, evaluate as score_sql, generation_failure
from bird_dev2024_workflow_ex import sha256


ARMS = ("memory_on", "memory_off")


def sql_inputs(chain):
    n4 = chain["N4"]
    if n4["status"] == "done":
        return n4["sql"], None
    stage = next((name for name in ("N1", "N2", "N3", "N4") if chain[name]["status"] == "failed"), "N4")
    return None, generation_failure(chain[stage], stage)


@lru_cache(maxsize=None)
def catalogs(db_id):
    catalog = exact_catalog(db_id)
    lower = {table.casefold(): {name.casefold(): kind for name, kind in columns.items()}
             for table, columns in catalog.items()}
    return catalog, lower


def binding_stats(q, plans):
    catalog, lower = catalogs(q["db_id"])
    try:
        gold, _ = reference(q["SQL"], lower)
    except sqlglot.errors.SqlglotError as error:
        return {"reference_error": str(error)[:180]}
    maps = {}
    for arm, plan in plans.items():
        if plan is None:
            maps[arm] = empty()
        else:
            _, maps[arm], errors = parse_new(json.dumps(plan, ensure_ascii=False), catalog)
            if errors:
                raise ValueError(f"Accepted N1 plan failed its contract: {errors}")
    fields = {}
    for dim, expected in gold.items():
        if expected:
            fields[dim] = {"reference": len(expected), **{arm: {
                "predicted": len(mapping[dim]), "matched": len(expected & mapping[dim]),
                "covered": expected <= mapping[dim],
            } for arm, mapping in maps.items()}}
    return {"changed_primary": maps["memory_on"] != maps["memory_off"], "fields": fields}


def evaluate(item):
    case_id, q, before, after, pending = item
    pairs = dict(zip(ARMS, (before, after)))
    candidates, failed = {}, {}
    for arm, chain in pairs.items():
        sql, error = sql_inputs(chain)
        if sql:
            candidates[arm] = sql
        else:
            failed[arm] = error
    same_sql = len(candidates) == 2 and len(set(candidates.values())) == 1
    if same_sql:
        candidates.pop("memory_off")
    _, result = score_sql((case_id, q, candidates, failed, pending))
    if same_sql:
        result["results"]["memory_off"] = result["results"]["memory_on"]
    result["rerun"] = True
    result["n1_gold_ast_overlap"] = binding_stats(q, {arm: chain["N1"].get("plan") for arm, chain in pairs.items()})
    result["n3_recovery_rule_ids"] = {arm: [rule["id"] for rule in chain["N3"].get("activated_recovery_rules", [])]
                                      for arm, chain in pairs.items()}
    return case_id, result


def reused_row(row):
    candidate = row["results"].get("workflow")
    result = {arm: candidate for arm in ARMS} if candidate else {}
    failure = row["generation_failures"].get("workflow")
    return {**row, "results": result, "generation_failures": {arm: failure for arm in ARMS} if failure else {}, "rerun": False}


def summarize(rows):
    groups, pairs = defaultdict(Counter), defaultdict(Counter)
    overlap = defaultdict(Counter)
    for row in rows.values():
        db = "db:" + row["db_id"]
        scopes = ["all", db, "schema_memory_covered" if row["rerun"] else "reused_uncovered"]
        if row["rerun"] and not row["gold_pending_from_115_audit"] and not row["gold_error"]:
            scopes.append("covered_without_known_gold_issues")
        for scope in scopes:
            count = groups[scope]
            count.update(n=1, gold_execution_failure=int(bool(row["gold_error"])))
            for phase in ("before", "after"):
                ex = []
                for arm in ARMS:
                    result = row["results"].get(arm, {}).get(phase, {})
                    score, execution_error = result.get("ex", 0), result.get("execution_error")
                    count[f"{arm}:{phase}:ex"] += score
                    count[f"{arm}:{phase}:timeout"] += execution_error in DEADLINES
                    ex.append(score)
                pairs[scope][f"{phase}:{ex[0]}-{ex[1]}"] += 1
            for arm in ARMS:
                count[f"{arm}:generated_sql"] += arm in row["results"]
                count[f"{arm}:rewritten"] += "rewrite" in row["results"].get(arm, {})
        for dim, fields in row.get("n1_gold_ast_overlap", {}).get("fields", {}).items():
            count = overlap[dim]
            count.update(reference=fields["reference"], cases=1)
            for arm in ARMS:
                count[f"{arm}:matched"] += fields[arm]["matched"]
                count[f"{arm}:predicted"] += fields[arm]["predicted"]
                count[f"{arm}:covered"] += fields[arm]["covered"]
    return groups, pairs, overlap


def prepare(active, baseline, archived, questions, covered):
    dbs = {q["db_id"]: snapshot(q["db_id"])[1] for q in questions.values()}
    rows, jobs = {}, []
    for i, q in questions.items():
        case = active[i]
        if case["question"] != q["question"] or case["db_id"] != q["db_id"]:
            raise ValueError(f"Dataset mismatch for {i}")
        for chain in (baseline[i]["M1"], case["M1"]):
            if chain["N6"]["status"] not in {"done", "failed", "skipped"}:
                raise ValueError(f"Workflow has not finished for {i}")
            if chain["N2"]["status"] == "done" and chain["N2"]["snapshot_sha256"] != dbs[q["db_id"]]:
                raise ValueError(f"A database snapshot changed for {i}")
        if i not in covered:
            if case != baseline[i]:
                raise ValueError(f"An uncovered case changed for {i}")
            rows[i] = reused_row(archived[i])
        else:
            jobs.append((i, q, baseline[i]["M1"], case["M1"], archived[i]["gold_pending_from_115_audit"]))
    return rows, jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", type=Path, required=True)
    parser.add_argument("--score", type=Path, required=True)
    parser.add_argument("--scored-from", type=Path)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 13))
    args = parser.parse_args()
    if args.score.exists():
        parser.error("Choose a new report path")
    identity, base, old, questions, covered = experiment_inputs()
    workflow = load(args.workflow)
    if workflow["experiment"] != identity or workflow["cases"].keys() != questions.keys():
        raise ValueError("The intervention trace does not match this experiment")
    rows, tasks = prepare(workflow["cases"], base, old["cases"], questions, covered)
    if args.scored_from:
        comparison = load(args.scored_from)
        repaired = workflow.get("transport_repaired_stages", {})
        if (not repaired or comparison["experiment"] != identity or comparison["cases"].keys() != questions.keys()
                or comparison["ablation_sha256"] != workflow.get("interrupted_trace_sha256")):
            raise ValueError("Prior scores do not belong to the source of this transport repair")
        reference_rechecks = sorted(i for i in covered if comparison["cases"][i]["gold_error"] is not None
                                    and old["cases"][i]["gold_error"] is None)
        rows.update(comparison["cases"])
        recheck_ids = repaired.keys() | set(reference_rechecks)
        tasks = [task for task in tasks if task[0] in recheck_ids]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = [pool.submit(evaluate, item) for item in tasks]
        with args.score.with_suffix(".events.jsonl").open("x", encoding="utf-8") as journal:
            for count, job in enumerate(as_completed(jobs), 1):
                case_id, rows[case_id] = job.result()
                print(json.dumps({"case_id": case_id, **rows[case_id]}, ensure_ascii=False), file=journal, flush=True)
                if count % 100 == 0 or count == len(jobs):
                    print(f"Scored {count}/{len(jobs)} affected pairs", flush=True)
    groups, pairs, overlap = summarize(rows)
    drift = [i for i, row in rows.items() if row["results"].get("memory_on", {}).get("before", {}).get("ex", 0)
             != old["cases"][i]["results"].get("workflow", {}).get("before", {}).get("ex", 0)]
    result = {"experiment": identity, "metric": "BIRD SQLite exact set EX", "timeout_seconds": TIMEOUT,
              "baseline_sha256": sha256(BASE_WORKFLOW), "baseline_score_sha256": sha256(BASE_SCORE),
              "ablation_sha256": sha256(args.workflow), "summary": groups, "pairs": pairs,
              "baseline_raw_ex_drift": sorted(drift), "n1_gold_ast_overlap": overlap, "cases": dict(sorted(rows.items()))}
    if args.scored_from:
        result.update(transport_repaired_stages=repaired, reference_rechecked_cases=reference_rechecks,
                      prior_score_sha256=sha256(args.scored_from))
    with args.score.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({"all": groups["all"], "covered": groups["schema_memory_covered"],
                      "pairs": pairs["schema_memory_covered"], "baseline_raw_ex_drift": drift}, indent=2))


if __name__ == "__main__":
    main()
