"""Replay Dev 2024 SQLite candidates and measure selection headroom."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from time import monotonic


ROOT = Path(__file__).resolve().parents[3]
AUDIT = ROOT / "RSI" / "audit"
DEV = ROOT / "data" / "bird-dev" / "dev.json"
DB_ROOT = DEV.parent / "dev_databases"
M1_SOURCE = AUDIT / "bird_dev_sqlite_error_replay_v1_1.json"
PAIR_SOURCE = AUDIT / "bird_dev_memory_hit_ab_v1_1.json"
ARCHIVE_RUNS = {
    "deepseek": "full_sqlite_deepseek",
    "qwen": "full_sqlite_qwen",
    "qwen38": "full_sqlite_qwen38",
}
ORDER = tuple(ARCHIVE_RUNS)
TIMEOUT = 30


def inputs(archive_path):
    content = archive_path.read_text(encoding="utf-8-sig")
    marker = re.search(r"(?m)^const RECORDS\s*=\s*", content)
    if marker is None:
        raise ValueError("The supplied archive has no RECORDS data.")
    archive, _ = json.JSONDecoder().raw_decode(content, marker.end())
    questions = {int(row["question_id"]): row for row in json.loads(DEV.read_text(encoding="utf-8"))}
    histories = {name: {int(row["id"]): row for row in archive[run]} for name, run in ARCHIVE_RUNS.items()}
    if len(questions) != 1534 or any(set(rows) != set(questions) for rows in histories.values()):
        raise ValueError("Archive and Dev question IDs do not align.")
    memory = json.loads(M1_SOURCE.read_text(encoding="utf-8"))["cases"]
    pairs = json.loads(PAIR_SOURCE.read_text(encoding="utf-8"))["cases"]
    for idx, question in sorted(questions.items()):
        book = f"D24-{idx:04d}"
        db_id, text, gold = (question[k] for k in ("db_id", "question", "SQL"))
        candidates = {}
        historical = {}
        for name, rows in histories.items():
            row = rows[idx]
            if not (
                row["db"] == db_id
                and row["q"].split() == text.split()
                and row["gsql"].split() == gold.split()
                and row["psql"]
            ):
                raise ValueError(f"Archive differs from the published question or SQL at {book}/{name}.")
            candidates[name] = row["psql"]
            historical[name] = row["st"]
        m1 = memory.get(book, {}).get("M1", {})
        b1 = pairs.get(book, {}).get("B1", {})
        for label, trace in (("rsi_m1", m1), ("rsi_b1", b1)):
            sql = trace.get("N4", {}).get("sql")
            if sql:
                candidates[label] = sql
        yield book, db_id, question["difficulty"], gold, candidates, historical, bool(m1.get("N3", {}).get("active_rules"))


def execute(connection, sql, budget):
    if budget <= 0:
        return None, "DEADLINE_EXCEEDED", 0.0
    started = monotonic()
    connection.set_progress_handler(lambda: int(monotonic() - started >= budget), 1000)
    try:
        rows = set(connection.execute(sql).fetchall())
        elapsed = monotonic() - started
        if elapsed >= budget:
            return None, "DEADLINE_EXCEEDED", elapsed
        return rows, None, elapsed
    except sqlite3.Error as error:
        return None, getattr(error, "sqlite_errorname", "SQLITE_ERROR"), monotonic() - started
    finally:
        connection.set_progress_handler(None, 0)


def read_only(connection):
    connection.execute("PRAGMA query_only = ON")
    tables = {
        name.casefold() for (name,) in connection.execute(
            "SELECT name FROM main.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    functions = {
        name for name, builtin, *_ in connection.execute("PRAGMA function_list")
        if builtin and name != "load_extension"
    }

    def authorize(action, table, column, schema, _source):
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (column or "").casefold() in functions:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and (table or "").casefold() in tables:
            if schema == "main" or (schema is None and column == ""):
                return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    connection.set_authorizer(authorize)


def score_question(entry):
    book, db_id, difficulty, gold_sql, candidates, historical, memory_hit = entry
    path = DB_ROOT / db_id / (db_id + ".sqlite")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as connection:
        read_only(connection)
        reference, gold_error, gold_seconds = execute(connection, gold_sql, TIMEOUT)
        groups = []
        results = {}
        for name, sql in candidates.items():
            rows, error, seconds = execute(connection, sql, TIMEOUT)
            agreement = next((idx for idx, group in enumerate(groups) if rows == group), None)
            if rows is not None and agreement is None:
                agreement = len(groups)
                groups.append(rows)
            results[name] = {
                "execution_error": error,
                "result_group": agreement,
                "ex": int(rows is not None and rows == reference and seconds + gold_seconds < TIMEOUT),
                "seconds": round(seconds, 4),
            }
    return book, {
        "db_id": db_id, "difficulty": difficulty, "gold_error": gold_error,
        "gold_seconds": round(gold_seconds, 4), "archive_verdicts": historical,
        "memory_hit": memory_hit, "candidates": results,
    }


def select_candidate(candidates, order, *, consensus=False):
    valid = [name for name in order if name in candidates and candidates[name]["execution_error"] is None]
    if not valid:
        return None
    if not consensus:
        return valid[0]
    groups = Counter(candidates[name]["result_group"] for name in valid)
    return max(valid, key=lambda name: groups[candidates[name]["result_group"]])


def summarize(cases):
    total_correct = Counter()
    db_correct = {}
    for row in cases.values():
        db = db_correct.setdefault(row["db_id"], Counter())
        for name in ORDER:
            points = row["candidates"][name]["ex"]
            total_correct[name] += points
            db[name] += points
    heldout = {
        db: tuple(sorted(ORDER, key=lambda name: total_correct[name] - scores[name], reverse=True))
        for db, scores in db_correct.items()
    }
    totals = Counter()
    difficulty = {}
    diagnostics = Counter()
    for row in cases.values():
        candidates = row["candidates"]
        qwen_first = ("qwen", "deepseek", "qwen38")
        chosen = {
            "fallback_deepseek_first": select_candidate(candidates, ORDER),
            "fallback_heldout_db_priority": select_candidate(candidates, heldout[row["db_id"]]),
            "consensus_deepseek_tiebreak": select_candidate(candidates, ORDER, consensus=True),
            "consensus_qwen_tiebreak": select_candidate(candidates, qwen_first, consensus=True),
            "consensus_heldout_db_tiebreak": select_candidate(candidates, heldout[row["db_id"]], consensus=True),
        }
        row["chosen"] = chosen
        scored = {name: candidates[name]["ex"] for name in ORDER}
        scored.update({policy: (candidates[name]["ex"] if name else 0) for policy, name in chosen.items()})
        scored["oracle_archive"] = max(candidates[name]["ex"] for name in ORDER)
        scored["oracle_archive_and_rsi"] = max(result["ex"] for result in candidates.values())
        groups = tuple(candidates[name]["result_group"] for name in ORDER)
        diagnostics["need_third_candidate"] += int(groups[0] is None or groups[0] != groups[1])
        diagnostics["unanimous_wrong"] += int(groups == (0, 0, 0) and not scored["deepseek"])
        diagnostics["unanimous_correct"] += int(groups == (0, 0, 0) and scored["deepseek"])
        diagnostics["gold_execution_failures"] += int(row["gold_error"] is not None)
        diagnostics["rsi_m1_available"] += int("rsi_m1" in candidates)
        diagnostics["rsi_b1_available"] += int("rsi_b1" in candidates)
        diagnostics["rsi_memory_hits"] += int(row["memory_hit"])
        if scored["oracle_archive_and_rsi"] > scored["oracle_archive"] and row["memory_hit"]:
            diagnostics["rsi_extra_oracle_with_memory_hit"] += 1
        totals.update(scored)
        part = difficulty.setdefault(row["difficulty"], Counter())
        part.update(scored)
        part["total"] += 1
    return {
        "total": len(cases), "correct": dict(totals), "diagnostics": dict(diagnostics),
        "by_difficulty": difficulty, "heldout_priorities": heldout,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--output", type=Path, default=AUDIT / "bird_dev2024_ex_ceiling.json")
    args = parser.parse_args()
    entries = list(inputs(args.archive))
    cases = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(score_question, entry) for entry in entries]
        for completed in as_completed(futures):
            book, result = completed.result()
            cases[book] = result
            if len(cases) % 100 == 0:
                print(f"Scored {len(cases)} / {len(entries)}", flush=True)
    cases = dict(sorted(cases.items()))
    summary = summarize(cases)
    report = {
        "metric": "Exact SQLite row-set EX, local published Gold, read-only, 30s paired budget",
        "sources": {
            "dev_sha256": hashlib.sha256(DEV.read_bytes()).hexdigest(),
            "archive_sha256": hashlib.sha256(args.archive.read_bytes()).hexdigest(),
            "archive_runs": ARCHIVE_RUNS,
            "rsi_m1_sha256": hashlib.sha256(M1_SOURCE.read_bytes()).hexdigest(),
            "rsi_pair_sha256": hashlib.sha256(PAIR_SOURCE.read_bytes()).hexdigest(),
        },
        "summary": summary, "cases": cases,
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"total": summary["total"], "correct": summary["correct"]}), flush=True)


if __name__ == "__main__":
    main()
