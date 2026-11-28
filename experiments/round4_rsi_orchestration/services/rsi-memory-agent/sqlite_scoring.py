"""Execute and score SQLite queries with a table-scoped read-only policy."""

from contextlib import closing
import math
from pathlib import Path
import sqlite3
from time import monotonic

import sqlglot
from sqlglot import exp


DEFAULT_FUNCTIONS = frozenset("""
    count min max avg sum round coalesce nullif total abs lower upper trim replace
    substr substring date datetime strftime julianday length typeof rank dense_rank
    row_number ifnull if iif concat printf like instr group_concat
""".split())


def run_readonly(
    db_path,
    sql,
    *,
    tables,
    columns=None,
    functions=DEFAULT_FUNCTIONS,
    timeout=8,
    row_limit=400,
    parameters=(),
    allow_recursive=False,
):
    """Return a result or a structured rejection from a fresh connection."""
    try:
        statements = sqlglot.parse(sql, read="sqlite")
    except sqlglot.errors.ParseError as error:
        return {"status": "blocked", "code": "SQL_PARSE_ERROR", "message": str(error)}
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        return {"status": "blocked", "code": "NOT_SINGLE_READONLY_QUERY"}

    requested_tables = {table.casefold() for table in tables}
    permitted_columns = None if columns is None else {
        table.casefold(): {column.casefold() for column in names}
        for table, names in columns.items()
    }
    denied = None
    database = Path(db_path).resolve().as_uri() + "?mode=ro"
    deadline = monotonic() + timeout
    try:
        with closing(sqlite3.connect(database, uri=True, timeout=min(timeout, 2))) as db:
            db.execute("PRAGMA query_only = ON")
            actual_tables = {
                name.casefold() for (name,) in db.execute(
                    "SELECT name FROM main.sqlite_master WHERE type = 'table'"
                )
                if not name.casefold().startswith("sqlite_")
            }
            allowed_tables = requested_tables & actual_tables

            def authorizer(action, table, column, db_name, _source):
                nonlocal denied
                if action == sqlite3.SQLITE_SELECT or (allow_recursive and action == sqlite3.SQLITE_RECURSIVE):
                    return sqlite3.SQLITE_OK
                if action == sqlite3.SQLITE_FUNCTION and (column or "").casefold() in functions:
                    return sqlite3.SQLITE_OK
                if action == sqlite3.SQLITE_READ:
                    table_key = (table or "").casefold()
                    schema_name = db_name.casefold() if db_name is not None else None
                    # SQLite can report a table-only read with an empty column and
                    # no schema. Permit that event only for a known main table.
                    main_read = schema_name == "main" or (db_name is None and column == "")
                    column_allowed = (
                        column == "" or permitted_columns is None
                        or (column or "").casefold() in permitted_columns.get(table_key, set())
                    )
                    if main_read and table_key in allowed_tables and column_allowed:
                        return sqlite3.SQLITE_OK
                denied = {"action": action, "table": table, "column": column, "database": db_name}
                return sqlite3.SQLITE_DENY

            db.set_authorizer(authorizer)
            db.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
            cursor = db.execute(sql, parameters)
            rows = cursor.fetchmany(row_limit + 1)
            if len(rows) > row_limit:
                return {"status": "blocked", "code": "ROW_LIMIT_EXCEEDED"}
            return {
                "status": "ok",
                "columns": [column[0] for column in cursor.description],
                "rows": [list(row) for row in rows],
            }
    except sqlite3.DatabaseError as error:
        error_code = getattr(error, "sqlite_errorname", "SQLITE_ERROR")
        result = {"status": "failed", "code": error_code, "message": str(error)}
        if denied is not None:
            result.update(status="blocked", code="AUTHORIZATION_DENIED", authorization=denied)
        return result


def rows_match(predicted, reference, *, ordered=False):
    """Compare rows with duplicates preserved and tolerate float roundoff."""
    def compatible(left, right):
        if len(left) != len(right):
            return False
        for a, b in zip(left, right):
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                if not math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-7):
                    return False
            elif a != b:
                return False
        return True

    if len(predicted) != len(reference):
        return False
    if ordered:
        return all(compatible(a, b) for a, b in zip(predicted, reference))
    unmatched = list(reference)
    for row in predicted:
        match = next((index for index, other in enumerate(unmatched) if compatible(row, other)), None)
        if match is None:
            return False
        unmatched.pop(match)
    return True


def grade_sql_pair(db_path, prediction_sql, reference_sql, *, tables, ordered=False):
    """Record which side failed. Reference failures have no correctness verdict."""
    prediction = run_readonly(db_path, prediction_sql, tables=tables)
    reference = run_readonly(db_path, reference_sql, tables=tables)
    result = {"prediction": prediction, "reference": reference, "correct": None}
    if reference["status"] != "ok":
        return {**result, "status": f"reference_{reference['status']}"}
    if prediction["status"] != "ok":
        return {**result, "status": f"prediction_{prediction['status']}", "correct": False}

    correct = len(prediction["columns"]) == len(reference["columns"]) and rows_match(
        prediction["rows"], reference["rows"], ordered=ordered,
    )
    return {**result, "status": "correct" if correct else "mismatch", "correct": correct}
