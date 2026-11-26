"""Run a frozen N1 prompt once per published BIRD Dev 2024 question."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict
from contextlib import closing
from http.client import IncompleteRead
import getpass
import hashlib
import json
from pathlib import Path
import sqlite3
from threading import Lock
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from demo_server import NoRedirect, PROVIDER


ROOT = Path(__file__).resolve().parents[3]
AUDIT = ROOT / "RSI" / "audit"
DEV = ROOT / "data" / "bird-dev" / "dev.json"
DB_ROOT = DEV.parent / "dev_databases"
MODEL = "deepseek-flash"
SETTINGS = {"model": MODEL, "thinking": {"type": "disabled"}, "max_tokens": 1200, "temperature": 0}


def load_questions():
    rows = json.loads(DEV.read_text(encoding="utf-8"))
    questions = {f"D24-{int(row['question_id']):04d}": row for row in rows}
    if len(rows) != 1534 or len(questions) != len(rows):
        raise ValueError("Unexpected Dev 2024 release size or duplicate question IDs.")
    return questions


def input_schema(db_id):
    """Match the original N1 metadata projection, including table ordering."""
    path = DB_ROOT / db_id / (db_id + ".sqlite")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        tables = [row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )]
        return {
            table: [f"{column} {kind}" + (" PK" if pk else "") for _, column, kind, _, _, pk in db.execute(
                "SELECT * FROM pragma_table_info(?)", (table,)
            )]
            for table in tables
        }


def schema_keys(db_id, tables):
    path = DB_ROOT / db_id / (db_id + ".sqlite")
    canonical_tables = {name.casefold(): name for name in tables}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        result = {}
        for table in tables:
            primary = [row[0] for row in db.execute(
                "SELECT name FROM pragma_table_info(?) WHERE pk>0 ORDER BY pk", (table,)
            )]
            unique = []
            for index, in db.execute(
                "SELECT name FROM pragma_index_list(?) WHERE [unique]=1 AND partial=0 AND origin<>'pk' ORDER BY name",
                (table,),
            ):
                columns = [row[0] for row in db.execute(
                    "SELECT name FROM pragma_index_info(?) ORDER BY seqno", (index,)
                )]
                if columns and all(columns) and columns not in unique:
                    unique.append(columns)
            grouped = defaultdict(list)
            for entry in db.execute(
                'SELECT id, "table", "from", "to" FROM pragma_foreign_key_list(?) ORDER BY id, seq', (table,)
            ):
                grouped[entry[0]].append(entry[1:])
            foreign = []
            for pairs in grouped.values():
                target = canonical_tables.get(pairs[0][0].casefold())
                if target is None:
                    continue
                target_columns = [pair[2] for pair in pairs]
                if not all(target_columns):
                    target_columns = [row[0] for row in db.execute(
                        "SELECT name FROM pragma_table_info(?) WHERE pk>0 ORDER BY pk", (target,)
                    )]
                if len(target_columns) == len(pairs):
                    foreign.append({"from_columns": [pair[1] for pair in pairs],
                                    "to_table": target, "to_columns": target_columns})
            if primary or unique or foreign:
                result[table] = {"primary_key": primary, "unique_keys": unique, "foreign_keys": foreign}
        return result


def journal_state(path, identity):
    attempted, completed = set(), set()
    if not path.exists():
        return attempted, completed
    with path.open(encoding="utf-8") as stream:
        header = json.loads(next(stream))
        if header != identity:
            raise ValueError("The journal belongs to a different model, prompt, or dataset.")
        for line in stream:
            item = json.loads(line)
            destination = attempted if item["event"] == "dispatched" else completed
            if item["case_id"] in destination:
                raise ValueError("The journal has a duplicate event for a question.")
            destination.add(item["case_id"])
    if not completed <= attempted:
        raise ValueError("The journal has outcomes with no dispatch record.")
    return attempted, completed


def call_once(key, prompt, question, schema, grounding=None, *, settings=None,
              timeout=55, capture_reasoning=False):
    data = {
        "question": question["question"],
        "question_evidence": question.get("evidence") or "",
        "schema": schema,
    }
    if grounding is not None:
        data.update(grounding)
    body = {**(SETTINGS if settings is None else settings), "messages": [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
    ]}
    request = Request(
        PROVIDER, json.dumps(body).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            payload = json.load(response)
        choice = payload["choices"][0]
        message = choice["message"]
        content = message.get("content")
        reasoning = message.get("reasoning_content") if capture_reasoning else None
        if content is None and isinstance(reasoning, str):
            content = ""
        if not isinstance(content, str):
            raise ValueError("Nontext content")
        return {
            "status": "response", "content": content, "finish_reason": choice.get("finish_reason"),
            "reported_model": payload.get("model"), "usage": payload.get("usage"),
            **({"reasoning_content": reasoning or ""} if capture_reasoning else {}),
        }
    except HTTPError as error:
        return {"status": "http_error", "http_status": error.code}
    except (URLError, TimeoutError, IncompleteRead):
        return {"status": "transport_error"}
    except (ValueError, IndexError, KeyError, TypeError):
        return {"status": "invalid_provider_response"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompt", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--schema-memory", type=Path)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 17))
    args = parser.parse_args()
    prompt_bytes = args.prompt.read_bytes()
    prompt = prompt_bytes.decode("utf-8-sig").strip()
    if not prompt:
        parser.error("The frozen prompt is empty.")
    questions = load_questions()
    schemas = {db_id: input_schema(db_id) for db_id in {q["db_id"] for q in questions.values()}}
    identity = {
        "event": "run_identity", "settings": SETTINGS, "question_count": len(questions),
        "prompt_sha256": hashlib.sha256(prompt_bytes).hexdigest(),
        "dataset_sha256": hashlib.sha256(DEV.read_bytes()).hexdigest(),
        "input_schema_sha256": hashlib.sha256(json.dumps(schemas, sort_keys=True).encode()).hexdigest(),
    }
    contexts = {}
    if args.schema_memory:
        memory = json.loads(args.schema_memory.read_text(encoding="utf-8"))
        if memory.keys() - schemas.keys() or any(
            not isinstance(notes, list) or not all(isinstance(note, str) for note in notes)
            for notes in memory.values()
        ):
            raise ValueError("Invalid database IDs or entries in schema memory.")
        contexts = {
            db_id: {"schema_keys": schema_keys(db_id, schema), "schema_memory": memory.get(db_id, [])}
            for db_id, schema in schemas.items()
        }
        identity["grounding_sha256"] = hashlib.sha256(json.dumps(contexts, sort_keys=True).encode()).hexdigest()
    attempted, completed = journal_state(args.output, identity)
    if not attempted <= questions.keys():
        raise ValueError("Unknown question IDs in journal.")
    pending = sorted(questions.keys() - attempted)
    if not pending:
        print(f"Already dispatched {len(attempted)} questions; {len(completed)} outcomes saved.", flush=True)
        return
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("An API key is required.")
    write_lock = Lock()
    with args.output.open("a", encoding="utf-8") as stream:
        def write(event):
            with write_lock:
                stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
                stream.flush()

        if stream.tell() == 0:
            write(identity)

        def process(case_id):
            write({"event": "dispatched", "case_id": case_id})
            started = monotonic()
            question = questions[case_id]
            db_id = question["db_id"]
            outcome = call_once(key, prompt, question, schemas[db_id], contexts.get(db_id))
            write({"event": "outcome", "case_id": case_id, "elapsed_ms": round((monotonic() - started) * 1000), **outcome})
            return outcome["status"]

        print(f"N1 only: {len(pending)} to dispatch / {len(questions)}; {len(attempted) - len(completed)} previous outcomes unknown", flush=True)
        counts = {}
        with ThreadPoolExecutor(max_workers=args.workers) as workers:
            futures = [workers.submit(process, case_id) for case_id in pending]
            for count, future in enumerate(as_completed(futures), 1):
                status = future.result()
                counts[status] = counts.get(status, 0) + 1
                if count == 1 or count % 50 == 0 or count == len(pending):
                    print(f"{len(completed) + count} / {len(questions)} outcomes · {counts}", flush=True)


if __name__ == "__main__":
    main()
