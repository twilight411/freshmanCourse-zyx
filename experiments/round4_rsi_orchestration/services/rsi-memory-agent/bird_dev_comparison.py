"""Serve archived mistakes and read-only reference results for the dashboard."""

import argparse
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re

from bird_dev_batch import AUDIT, DB_ROOT, checked_reference
from sqlite_scoring import run_readonly


RESULT_PREVIEW = 10


def load_archive(path):
    source = path.read_text(encoding="utf-8-sig")
    start = re.search(r"(?m)^const RECORDS\s*=\s*", source)
    if start is None:
        raise ValueError("Archive does not contain a RECORDS JSON object")
    records, _ = json.JSONDecoder().raw_decode(source, start.end())
    return {
        (run, str(row["id"])): row
        for run, rows in records.items() if run.startswith(("full_sqlite_", "revised_sqlite_"))
        for row in rows
    }


def make_handler(manifest, archive, audited):
    @lru_cache(maxsize=128)
    def comparison(book):
        question = manifest[book]
        reference_kind, reference_sql = checked_reference(question)
        if reference_sql is None:
            reference_sql = question["gold_reference"]["sql"]
        db_id = question["db_id"]
        path = DB_ROOT / db_id / f"{db_id}.sqlite"
        # Allow only actual business tables seen in this question's snapshot.
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        reference = run_readonly(path, reference_sql, tables=tables, timeout=8, row_limit=2000)
        if reference["status"] == "ok":
            reference["row_count"] = len(reference["rows"])
            reference["rows"] = reference["rows"][:RESULT_PREVIEW]
        reference.update(sql=reference_sql, kind=reference_kind)

        local = audited.get(question.get("audit_book_id"))
        if local and local["pred_status"] == "确认有误":
            history = {
                "source": "本地 Gold–Pred 审计", "analysis": local["pred_evidence"],
                "sql": local["pred_sql"], "row_count": local["pred_replay_row_count"],
            }
            if history["sql"]:
                old = run_readonly(path, history["sql"], tables=tables, timeout=5, row_limit=2000)
                if old["status"] == "ok":
                    history["row_count"] = len(old["rows"])
                    history["rows"] = old["rows"][:RESULT_PREVIEW]
                    history["columns"] = old["columns"]
        else:
            runs = sorted(question.get("error_runs", []), key=lambda run: (not run.endswith("_deepseek"), run))
            run = next((run for run in runs if (run, str(question["question_id"])) in archive), None)
            row = archive.get((run, str(question["question_id"])))
            history = None if row is None else {
                "source": run, "analysis": row.get("diag"),
                "sql": row.get("psql"), "rows": row.get("ps", [])[:RESULT_PREVIEW],
                "row_count": row.get("pr"), "execution_error": row.get("err"),
            }
        return {"reference": reference, "history": history}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            parts = self.path.strip("/").split("/")
            if len(parts) != 2 or parts[0] != "cases" or parts[1] not in manifest:
                self.send_error(404)
                return
            try:
                data = json.dumps(comparison(parts[1]), ensure_ascii=False, allow_nan=False).encode("utf-8")
            except (OSError, ValueError):
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", required=True, type=Path)
    args = parser.parse_args()
    source = AUDIT / "bird_dev_sqlite_error_manifest.jsonl"
    manifest = {row["book_id"]: row for line in source.read_text(encoding="utf-8").splitlines() if (row := json.loads(line))}
    audited = {
        row["book_id"]: row for line in (AUDIT / "gold_pred_audit.jsonl").read_text(encoding="utf-8").splitlines()
        if (row := json.loads(line))
    }
    with ThreadingHTTPServer(("127.0.0.1", 8767), make_handler(manifest, load_archive(args.archive), audited)) as server:
        print("BIRD Dev comparison callback ready on 8767", flush=True)
        server.serve_forever()
