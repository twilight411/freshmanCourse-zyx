"""Reexecute the frozen Luna/DAIL disagreement cohort and optional audit probes."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import closing
from itertools import islice
import json
from pathlib import Path
import sqlite3
import sys
from time import monotonic


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SERVICE = ROOT / "RSI" / "services" / "rsi-memory-agent"
sys.path.insert(0, str(SERVICE))
from bird_dev2024_ceiling import DB_ROOT, TIMEOUT, read_only
from bird_dev2024_n1_experiment import load_questions


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=repr) + "\n", encoding="utf-8")
    temporary.replace(path)


def cohort():
    generated = SERVICE / "generated"
    on = read(generated / "bird_dev2024_gpt6_luna_n1_n6_1534.ex.json")["cases"]
    paired = read(generated / "bird_dev2024_gpt6_luna_n3_off_1534.ex.json")["cases"]
    dail = read(ROOT / "DAIL-SQL" / ".runtime" / "bird-luna" / "results.json")["cases"]
    questions = load_questions()
    if not questions.keys() == on.keys() == paired.keys() == dail.keys():
        raise ValueError("Archived IDs do not agree")
    chosen = {}
    for cid, q in sorted(questions.items()):
        old, pair, competitor = on[cid], paired[cid], dail[cid]
        score = competitor["score"]
        if not (old["ex"] == pair["on_ex"] and old["sql"] == pair["on_sql"]
                and old["db_id"] == pair["db_id"] == score["db_id"] == q["db_id"]):
            raise ValueError(f"Archived evidence does not agree for {cid}")
        if old["ex"] or pair["off_ex"] or not (score["initial_ex"] and score["final_ex"]):
            continue
        candidate = old["candidates"].get("M1", {})
        if (not old["sql"] or old["gold_error"] or candidate.get("execution_error")
                or old["gold_seconds"] + candidate["seconds"] >= TIMEOUT):
            continue
        chosen[cid] = {
            "db_id": q["db_id"], "difficulty": q["difficulty"], "question": q["question"], "evidence": q["evidence"],
            "sql": {"gold": q["SQL"], "rsi_off": pair["off_sql"], "rsi_on": old["sql"],
                    "dail_initial": competitor["initial"]["sql"], "dail_final": competitor["final"]["sql"]},
            "archive_ex": {"rsi_off": 0, "rsi_on": 0, "dail_initial": 1, "dail_final": 1},
            "n3_rules": pair["on_rule_ids"] + pair["on_scoped_rule_ids"],
        }
    if len(chosen) != 53:
        raise ValueError(f"Expected 53 frozen cases, found {len(chosen)}")
    return chosen


def run_query(connection, sql):
    if not sql:
        return None, None, {"error": "NO_CANDIDATE_SQL"}
    start = monotonic()
    connection.set_progress_handler(lambda: int(monotonic() - start >= TIMEOUT), 1000)
    try:
        cursor = connection.execute(sql)
        columns = [field[0] for field in cursor.description]
        counter = Counter(cursor)
        seconds = monotonic() - start
        if seconds >= TIMEOUT:
            return None, seconds, {"error": "DEADLINE_EXCEEDED", "seconds": round(seconds, 6)}
        return counter, seconds, {"error": None, "seconds": round(seconds, 6), "columns": columns,
                                  "rows": counter.total(), "distinct_rows": len(counter),
                                  "sample": records(counter)}
    except sqlite3.Error as error:
        seconds = monotonic() - start
        return None, seconds, {"error": getattr(error, "sqlite_errorname", "SQLITE_ERROR"),
                               "detail": str(error), "seconds": round(seconds, 6)}
    finally:
        connection.set_progress_handler(None, 0)


def records(counter, limit=5):
    return [{"row": row, "count": count} for row, count in islice(counter.items(), limit)]


def replay(job):
    cid, case, custom = job
    db_id = case["db_id"]
    path = DB_ROOT / db_id / (db_id + ".sqlite")
    queries = custom or [{"id": label, "sql": sql} for label, sql in case["sql"].items()]
    if custom and any(query.get("compare_gold") for query in custom):
        queries = [{"id": "gold", "sql": case["sql"]["gold"], "purpose": "Frozen Gold for probe comparison"}, *custom]
    result, gold, gold_seconds = {}, None, None
    for query in queries:
        # Each method gets an independent read-only connection on the same SQLite file.
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            read_only(db)
            counter, seconds, detail = run_query(db, query["sql"])
        label = query["id"]
        if custom:
            detail.update(sql=query["sql"], purpose=query["purpose"])
        if label == "gold":
            gold, gold_seconds = counter, seconds
        elif not custom or query.get("compare_gold"):
            matched = counter is not None and gold is not None
            detail["sets_match"] = matched and counter.keys() == gold.keys()
            detail["bags_match"] = matched and counter == gold
            detail["ex"] = int(detail["sets_match"] and seconds + gold_seconds < TIMEOUT)
            if matched:
                only_candidate = counter.keys() - gold.keys()
                only_gold = gold.keys() - counter.keys()
                changed_multiplicity = [row for row in gold.keys() & counter.keys() if gold[row] != counter[row]]
                detail.update(only_candidate=len(only_candidate), only_gold=len(only_gold),
                              only_candidate_sample=records({row: counter[row] for row in sorted(only_candidate, key=repr)[:5]}),
                              only_gold_sample=records({row: gold[row] for row in sorted(only_gold, key=repr)[:5]}),
                              changed_multiplicity=len(changed_multiplicity), multiplicity_sample=[
                                  {"row": row, "gold_count": gold[row], "candidate_count": counter[row]}
                                  for row in sorted(changed_multiplicity, key=repr)[:5]
                              ])
        result[label] = detail
    return cid, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--probes", type=Path)
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    cases = cohort()
    probes = read(args.probes) if args.probes else None
    if probes is not None and not probes.keys() <= cases.keys():
        raise ValueError("Probe inputs must belong to the frozen 53-case cohort")
    selected = cases if probes is None else {cid: cases[cid] for cid in probes}
    output = {"sqlite": sqlite3.sqlite_version, "per_query_timeout_seconds": TIMEOUT,
              "mode": "saved_sql" if probes is None else "diagnostic_probes", "cases": {}}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        tasks = [pool.submit(replay, (cid, case, probes[cid] if probes is not None else None))
                 for cid, case in selected.items()]
        for task in as_completed(tasks):
            cid, results = task.result()
            output["cases"][cid] = {**cases[cid], "results": results}
            if len(output["cases"]) % 10 == 0 or len(output["cases"]) == len(selected):
                print(f"Completed {len(output['cases'])}/{len(selected)} cases", flush=True)
    output["cases"] = dict(sorted(output["cases"].items()))
    write(args.output, output)


if __name__ == "__main__":
    main()
