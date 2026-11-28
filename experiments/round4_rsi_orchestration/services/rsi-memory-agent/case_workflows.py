"""Run the curated Spider, BIRD, and BEAVER acceptance cases against local databases."""

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import monotonic

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from sqlite_scoring import DEFAULT_FUNCTIONS, run_readonly


CASE_ROOT = Path(__file__).resolve().parents[2] / "cases"
CASE_COUNTS = {"spider": 3, "bird": 36, "beaver": 10}
CASE_PATH = re.compile(r"/(spider|bird|beaver)/case([1-9][0-9]?)")
CHAIN = ["start", "N1", "N2", "N3", "N4", "N5", "N6", "end"]
EDGES = [{"source": left, "target": right} for left, right in zip(CHAIN, CHAIN[1:])]
SQL_ROLES = ("baseline", "adjusted", "reference")
ROW_LIMIT = 5000
TIMEOUT = 18


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    with NamedTemporaryFile(
        mode="w", dir=path.parent, encoding="utf-8", suffix=".tmp", delete=False
    ) as handle:
        temporary = Path(handle.name)
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def query_tables(sql, dialect, allowed):
    statements = sqlglot.parse(sql, read=dialect)
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        raise ValueError("Expected one read-only query")
    tree = statements[0]
    if tree.find(exp.DML, exp.DDL, exp.Into, exp.Lock):
        raise ValueError("Query contains a write or lock")
    tables = set()
    for scope in traverse_scope(tree):
        for source in scope.sources.values():
            if not isinstance(source, exp.Table):
                continue
            if source.catalog or source.db:
                raise ValueError("Queries must use the configured database")
            tables.add(source.name.casefold())
    if not tables or not tables <= allowed:
        raise ValueError("Query uses tables outside the case")
    return sorted(tables)


def match_case(path):
    route = CASE_PATH.fullmatch(path)
    return route if route and int(route[2]) <= CASE_COUNTS[route[1]] else None


def case_index():
    return [
        {
            "dataset": frontend["dataset"],
            "number": frontend["number"],
            "case_id": frontend["case_id"],
            "title": frontend["adjustment"]["title"],
        }
        for dataset, count in CASE_COUNTS.items()
        for number in range(1, count + 1)
        for frontend in [read_json(CASE_ROOT / dataset / f"case{number}" / "frontend.json")]
    ]


def mysql_answers(config, case):
    import mysql.connector

    password = os.environ.get("RSI_CASE_MYSQL_PASSWORD")
    if password is None and config.mysql_password_file:
        for line in config.mysql_password_file.read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("=")
            if key in {"RSI_CASE_MYSQL_PASSWORD", "BIRD_MYSQL_ROOT_PASSWORD"}:
                password = value.strip().strip('"').strip("'")
                break
    if not password:
        raise ValueError("Set RSI_CASE_MYSQL_PASSWORD or supply --mysql-password-file")
    if case["database"] not in {"dw", "neutron", "nova"}:
        raise ValueError("Unknown BEAVER database")
    with closing(mysql.connector.connect(
        host="127.0.0.1", port=config.mysql_port, user=config.mysql_user, password=password,
        database=case["database"], connection_timeout=5, read_timeout=TIMEOUT + 5,
    )) as connection:
        with closing(connection.cursor()) as cursor:
            cursor.execute(f"SET SESSION MAX_EXECUTION_TIME={TIMEOUT * 1000}")
        connection.start_transaction(readonly=True)
        result = {}
        for role in SQL_ROLES:
            with closing(connection.cursor(buffered=True)) as cursor:
                try:
                    started = monotonic()
                    cursor.execute(case["sql"][role])
                    rows = cursor.fetchmany(ROW_LIMIT + 1)
                    result[role] = (
                        {"status": "ok", "columns": list(cursor.column_names), "rows": rows}
                        if len(rows) <= ROW_LIMIT
                        else {"status": "blocked", "code": "ROW_LIMIT_EXCEEDED"}
                    )
                    result[role]["elapsed_ms"] = round((monotonic() - started) * 1000)
                except mysql.connector.Error as error:
                    result[role] = {"status": "failed", "code": error.errno, "message": error.msg}
        connection.rollback()
        return result


def sqlite_answers(config, case):
    name = case["database"]
    if case["dataset"] == "spider":
        if config.spider_db_root is None:
            raise ValueError("Supply --spider-db-root to run Spider cases")
        db = config.spider_db_root / f"{name}.sqlite"
    else:
        db = config.bird_db_root / name / f"{name}.sqlite"
    if not db.is_file():
        raise FileNotFoundError(f'Missing {case["dataset"]} SQLite database for {name}')
    answers = {}
    for role in SQL_ROLES:
        start = monotonic()
        answers[role] = run_readonly(
            db, case["sql"][role], tables=case["tables"],
            functions=DEFAULT_FUNCTIONS | {"max", "min", "cast", "lower", "upper"},
            row_limit=ROW_LIMIT, timeout=TIMEOUT,
            allow_recursive=case["dataset"] == "spider",
        )
        answers[role]["elapsed_ms"] = round((monotonic() - start) * 1000)
    return answers


def normalized_rows(result, dataset):
    rows = result["rows"]
    if dataset == "beaver":
        # Match the local BEAVER audit: preserve SQL NULL and strip non-NULL values.
        return {tuple(str(cell).strip() if cell is not None else None for cell in row)
                for row in rows}
    return {tuple(row) for row in rows}


def matches(answer, gold, dataset):
    if gold["status"] != "ok":
        return None
    if answer["status"] != "ok":
        return False
    if dataset == "beaver" and not answer["rows"] and not gold["rows"]:
        return True
    return (len(answer["columns"]) == len(gold["columns"])
            and normalized_rows(answer, dataset) == normalized_rows(gold, dataset))


def public_value(value, dataset):
    if value is None or isinstance(value, (int, float)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    return "[文本省略]" if dataset == "beaver" else str(value)


def summarize(result, dataset):
    if result["status"] != "ok":
        return result
    rows = normalized_rows(result, dataset)
    digest = hashlib.sha256(json.dumps(
        sorted(json.dumps(row, default=str, ensure_ascii=False) for row in rows),
        ensure_ascii=False,
    ).encode("utf-8")).hexdigest()
    return {
        "status": "ok", "columns": result["columns"],
        "row_count": len(result["rows"]), "distinct_rows": len(rows),
        "row_set_sha256": digest, "elapsed_ms": result["elapsed_ms"],
        "sample": [[public_value(value, dataset) for value in row] for row in result["rows"][:5]],
    }


def execute(config, folder, edges):
    frontend_path, backend_path = (folder / name for name in ("frontend.json", "backend.json"))
    frontend, case = read_json(frontend_path), read_json(backend_path)
    for key in ("dataset", "number", "case_id", "database", "question", "adjustment"):
        if frontend[key] != case[key]:
            raise ValueError(f"Case files disagree on {key}")
    if edges != frontend["edges"] or edges != EDGES:
        raise ValueError("The workflow must match the reviewed N1–N6 route")
    if frontend["nodes"][3]["detail"] != case["sql"]["adjusted"]:
        raise ValueError("Displayed SQL differs from adjusted backend SQL")
    bindings = {
        role: query_tables(case["sql"][role], case["dialect"],
                           {table.casefold() for table in case["tables"]})
        for role in SQL_ROLES
    }
    dataset = case["dataset"]
    answers = mysql_answers(config, case) if dataset == "beaver" else sqlite_answers(config, case)
    summaries = {role: summarize(value, dataset) for role, value in answers.items()}
    ex = {role: matches(answers[role], answers["reference"], dataset)
          for role in ("baseline", "adjusted")}
    result = {
        "dataset": dataset, "number": case["number"], "case_id": case["case_id"],
        "time": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="milliseconds"),
        "database": case["database"], "dialect": case["dialect"],
        "execution": "fresh_local_sql_replay",
        "metric": {
            "spider": "Spider 2.0-Lite local SQLite exact-set replay",
            "bird": "BIRD SQLite exact-set EX",
            "beaver": "BEAVER local MySQL exact-set EX (NULL preserved)",
        }[dataset],
        "files_sha256": {p.name: hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                         for p in (frontend_path, backend_path)},
        "stages": {
            "N1": {"question": case["question"]},
            "N2": {"tables_by_query": bindings},
            "N3": case["adjustment"],
            "N4": {"status": "validated", "adjusted_sql": case["sql"]["adjusted"]},
            "N5": summaries,
            "N6": {"ex": ex, "verified": ex["adjusted"] is True},
        },
    }
    write_json(folder / "result.json", result)
    return result


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, value):
        payload = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/cases":
            self.reply(200, case_index())
            return
        route = match_case(self.path)
        if not route:
            self.reply(404, {"error": "Case not found"})
            return
        folder = CASE_ROOT / route[1] / f"case{route[2]}"
        result = folder / "result.json"
        self.reply(200, {"frontend": read_json(folder / "frontend.json"),
                         "result": read_json(result) if result.is_file() else None})

    def do_POST(self):
        route = match_case(self.path.removesuffix("/run"))
        if not route or not self.path.endswith("/run"):
            self.reply(404, {"error": "Case not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if self.headers.get_content_type() != "application/json" or not 0 < length <= 8192:
                raise ValueError("Expected a small JSON workflow request")
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict) or set(request) != {"edges"}:
                raise ValueError("Expected a workflow with edges")
            result = execute(self.server.config, CASE_ROOT / route[1] / f"case{route[2]}",
                             request["edges"])
        except (ValueError, FileNotFoundError, sqlglot.errors.ParseError) as error:
            self.reply(400, {"error": str(error)})
            return
        except Exception as error:
            self.log_error("%s", type(error).__name__)
            self.reply(500, {"error": f"Case backend error ({type(error).__name__})"})
            return
        self.reply(200, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bird-db-root", required=True, type=Path)
    parser.add_argument("--spider-db-root", type=Path, help="Folder containing Spider SQLite files")
    parser.add_argument("--mysql-password-file", type=Path)
    parser.add_argument("--mysql-port", type=int, default=33306)
    parser.add_argument("--mysql-user", default="root")
    parser.add_argument("--port", type=int, default=8790)
    config = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", config.port), Handler) as server:
        server.config = config
        print(f"Case workflow backend ready at http://127.0.0.1:{config.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
