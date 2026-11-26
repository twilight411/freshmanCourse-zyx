"""Generate one direct GPT-6 Luna SQL per BIRD Dev question and score it."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from functools import partial
import getpass
import json
from pathlib import Path
from threading import Event

from bird_dev2024_ceiling import TIMEOUT, score_question
from bird_dev2024_direct_control import PROMPT, direct
from bird_dev2024_luna_legacy import MODEL, SETTINGS, URL, BUDGETS_ALL, generate, provider_failure
from bird_dev2024_n0_full import write_json
from bird_dev2024_n1_experiment import DEV, input_schema, load_questions
from bird_dev2024_n2_replay import snapshot, sqlite_hash
from bird_dev2024_thinking_all import read_direct
from bird_dev2024_workflow_ex import sha256


WORKFLOW = Path(__file__).with_name("generated") / "bird_dev2024_gpt6_luna_n1_n6_1534.ex.json"
WORKFLOW_TRACE = WORKFLOW.with_name(WORKFLOW.name.replace(".ex.json", ".trace.json"))
PILOT = ("D24-0000", "D24-0366", "D24-0868")


def baseline(questions):
    workflow = json.loads(WORKFLOW.read_bytes())
    trace = json.loads(WORKFLOW_TRACE.read_bytes())
    if (trace["cases"].keys() != questions.keys() or workflow["cases"].keys() != questions.keys()
            or workflow["experiment"]["settings"] != SETTINGS):
        raise ValueError("The saved workflow uses a different cohort or model settings")
    dbs = {db: snapshot(db) for db in {q["db_id"] for q in questions.values()}}
    recorded_dbs = set()
    for case in trace["cases"].values():
        digest = case["M1"].get("N2", {}).get("snapshot_sha256")
        if digest is not None:
            db = case["db_id"]
            if digest != dbs[db][1]:
                raise ValueError(f"The saved workflow used a different SQLite snapshot for {db}")
            recorded_dbs.add(db)
    if recorded_dbs != dbs.keys():
        raise ValueError("The saved workflow does not record all evaluation snapshots")
    return workflow, dbs


def generate_cases(ids, key, questions, schemas, ready, journal, stop, workers):
    ids = [case_id for case_id in ids if case_id not in ready or provider_failure(ready[case_id])]
    if not ids:
        return
    request = partial(generate, stop, grounding=None)
    print(f"Generating {len(ids)} pending direct candidates with {workers} workers", flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        tasks = {pool.submit(direct, key, questions[cid], schemas[questions[cid]["db_id"]], generate=request): cid
                 for cid in ids}
        for done, task in enumerate(as_completed(tasks), 1):
            cid = tasks[task]
            result = task.result()
            ready[cid] = {"case_id": cid, **result}
            print(json.dumps(ready[cid], ensure_ascii=False, allow_nan=False), file=journal, flush=True)
            if done % 25 == 0 or done == len(tasks):
                print(f"Generated {done}/{len(tasks)} pending cases", flush=True)
            if stop.is_set():
                for pending in tasks:
                    pending.cancel()
                raise ValueError("OpenAI did not accept the model request. Inspect the generation journal.")


def score(answers, questions, workflow, identity, output, workers):
    score_journal = output.with_suffix(".events.jsonl")
    rows = read_direct(score_journal, identity)
    if rows.keys() - questions.keys():
        raise ValueError("Score journal contains unknown question IDs")

    def inputs():
        for cid, q in questions.items():
            if cid not in rows:
                attempt = answers[cid]
                sqls = {"direct": attempt["sql"]} if attempt["status"] == "done" else {}
                yield cid, q["db_id"], q["difficulty"], q["SQL"], sqls, {}, False

    with score_journal.open("a", encoding="utf-8") as stream, ProcessPoolExecutor(max_workers=workers) as pool:
        if stream.tell() == 0:
            print(json.dumps(identity, ensure_ascii=False), file=stream, flush=True)
        for cid, result in pool.map(score_question, inputs()):
            candidate = result["candidates"].get("direct", {})
            row = {"case_id": cid, **result, "sql": answers[cid].get("sql"), "ex": candidate.get("ex", 0),
                   "workflow_ex": workflow["cases"][cid]["ex"], "generation_status": answers[cid]["status"],
                   "generation_reason": answers[cid].get("reason")}
            rows[cid] = row
            print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
            if len(rows) % 50 == 0 or len(rows) == len(questions):
                print(f"Scored {len(rows)}/{len(questions)}", flush=True)

    summary, paired, by_db, by_difficulty = Counter(), Counter(), {}, {}
    for row in rows.values():
        candidate = row["candidates"].get("direct", {})
        error = candidate.get("execution_error")
        summary.update(questions=1, ex=row["ex"], workflow_ex=row["workflow_ex"], has_sql=int(bool(candidate)),
                       gold_errors=int(bool(row["gold_error"])), timeouts=int(error in {"SQLITE_INTERRUPT", "DEADLINE_EXCEEDED"}))
        if error:
            summary[f"execution_error:{error}"] += 1
        paired[f"{row['workflow_ex']}->{row['ex']}"] += 1
        for field, groups in (("db_id", by_db), ("difficulty", by_difficulty)):
            groups.setdefault(row[field], Counter()).update(questions=1, ex=row["ex"], workflow_ex=row["workflow_ex"])
    write_json(output, {"model": MODEL, "experiment": identity, "metric": "BIRD SQLite exact set EX",
                        "timeout_seconds": TIMEOUT, "summary": summary, "transitions_workflow_to_direct": paired,
                        "by_db": by_db, "by_difficulty": by_difficulty,
                        "cases": {cid: rows[cid] for cid in questions}})
    print(json.dumps({"summary": summary, "transitions_workflow_to_direct": paired}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stem", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=56, choices=range(1, 65))
    parser.add_argument("--score-workers", type=int, default=6, choices=range(1, 13))
    args = parser.parse_args()
    journal, report = (args.stem.with_suffix(suffix) for suffix in (".trace.events.jsonl", ".ex.json"))
    if report.exists():
        parser.error("This experiment is already scored")
    questions = load_questions()
    workflow, dbs = baseline(questions)
    schemas = {db: input_schema(db) for db in dbs}
    identity = {"model": MODEL, "endpoint": URL, "settings": SETTINGS, "mode": "direct",
                "dataset_sha256": sha256(DEV), "prompt": PROMPT, "generation_budgets": list(BUDGETS_ALL),
                "workflow_score_sha256": sha256(WORKFLOW)}
    ready = read_direct(journal, identity)
    if ready.keys() - questions.keys():
        parser.error("The generation journal contains unknown question IDs")
    if ready.keys() != questions.keys() or any(provider_failure(row) for row in ready.values()):
        key = getpass.getpass("OpenAI credential: ").strip()
        if not key:
            parser.error("API credential required")
        stop = Event()
        with journal.open("a", encoding="utf-8") as stream:
            if stream.tell() == 0:
                print(json.dumps(identity, ensure_ascii=False), file=stream, flush=True)
            generate_cases(PILOT, key, questions, schemas, ready, stream, stop, 3)
            if not any(ready.get(cid, {}).get("status") == "done" for cid in PILOT):
                parser.error("The pilot has no valid SQL. Inspect the generation journal before scaling.")
            for concurrency in (args.workers, 20, 8, 3):
                generate_cases(questions, key, questions, schemas, ready, stream, stop, min(args.workers, concurrency))
    if ready.keys() != questions.keys() or any(provider_failure(row) for row in ready.values()):
        parser.error("Resume to finish API-interrupted cases before scoring")
    if any(sqlite_hash(path) != digest for path, digest, _, _ in dbs.values()):
        parser.error("A database snapshot changed during generation")
    score(ready, questions, workflow, identity, report, args.score_workers)


if __name__ == "__main__":
    main()
