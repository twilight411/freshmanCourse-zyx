"""Bounded probes for date formats, alternate names, and missing-value spellings."""

from datetime import date
import re


DATE_LITERAL = re.compile(r"((?:19|20)\d{2})[-/](\d{1,2})[-/](\d{1,2})(?:[ T]00:00:00(?:\.0+)?)?$")
DATE_COLUMN = re.compile(r"date|birthday|\bdob\b|birth", re.IGNORECASE)
MISSING_TOKEN = re.compile(r"^(?:null|\\n|unknown|n/a)$", re.IGNORECASE)
NAME_COLUMN = re.compile(r"(?:^|_)name$|name$", re.IGNORECASE)
DATE_OPERATORS = {"eq", "neq", "in", "not_in", "gt", "gte", "lt", "lte", "between", "not_between"}
CANDIDATE_LIMIT = 12


def iso_day(value):
    match = DATE_LITERAL.fullmatch(value)
    if not match:
        return None
    try:
        return date(*(int(part) for part in match.groups())).isoformat()
    except ValueError:
        return None


def distinct_text(query, table_sql, column_sql, predicate, parameters):
    value = f"CAST({column_sql} AS TEXT) COLLATE BINARY"
    result = query(
        f"SELECT DISTINCT {value} FROM {table_sql} WHERE {predicate} ORDER BY 1 LIMIT ?",
        (*parameters, CANDIDATE_LIMIT + 1), row_limit=CANDIDATE_LIMIT + 1,
    )
    rows = result.get("rows", [])
    return {"values": [r[0] for r in rows[:CANDIDATE_LIMIT]], "truncated": len(rows) > CANDIDATE_LIMIT,
            "status": result.get("code", result["status"])}


def date_observation(query, table_sql, column_sql, column, operator, values, question):
    if operator not in DATE_OPERATORS or not values or not DATE_COLUMN.search(column):
        return None
    days = [iso_day(value) for value in values]
    if not any(days):
        return None
    if not all(days) or len(days) > 12 or (operator in {"between", "not_between"} and len(days) != 2):
        return {"status": "needs_review", "reason": "DATE_LITERAL_AMBIGUOUS"}
    stats = query(
        f"""SELECT COUNT({column_sql}),
        SUM(CASE WHEN {column_sql} IS NOT NULL AND DATE({column_sql}) IS NULL THEN 1 ELSE 0 END),
        SUM(CASE WHEN {column_sql} IS NOT NULL AND
            CAST({column_sql} AS TEXT) <> DATE({column_sql}) THEN 1 ELSE 0 END)
        FROM {table_sql}"""
    )
    if stats["status"] != "ok":
        return {"status": "needs_review", "reason": "DATE_PROFILE_INCOMPLETE",
                "probe_status": stats.get("code", stats["status"]), "canonical_days": days}
    nonnull, unparsed, noncanonical = (x or 0 for x in stats["rows"][0])
    variants = distinct_text(query, table_sql, column_sql,
                             f"DATE({column_sql}) IN ({','.join('?' for _ in days)})", days)
    has_time_intent = re.search(r"\b\d{1,2}:\d{2}|\b(?:timestamp|time of day|hour|second|minute)\b", question, re.I)
    usable = nonnull and unparsed == 0 and not has_time_intent
    return {
        "status": "day_format_supported" if usable else "needs_review",
        "reason": "SQLITE_DATE_PROFILE" if usable else "DATE_STORAGE_OR_TIME_SCOPE_UNRESOLVED",
        "canonical_days": days, "non_null": nonnull, "unparsed": unparsed, "noncanonical": noncanonical,
        "raw_representations_on_bound_days": variants,
    }


def missing_observation(query, table_sql, column_sql):
    text = f"CAST({column_sql} AS TEXT)"
    result = query(
        f"""SELECT COUNT(*), COUNT({column_sql}),
        SUM(CASE WHEN LOWER({text})='null' THEN 1 ELSE 0 END),
        SUM(CASE WHEN LOWER({text})=? THEN 1 ELSE 0 END),
        SUM(CASE WHEN {text}='' THEN 1 ELSE 0 END)
        FROM {table_sql}""",
        ("\\n",),
    )
    if result["status"] != "ok":
        return {"status": "needs_review", "reason": "NULL_PROFILE_INCOMPLETE",
                "probe_status": result.get("code", result["status"])}
    total, nonnull, text_null, backslash_n, empty = (x or 0 for x in result["rows"][0])
    variants = None
    if text_null or backslash_n or empty:
        variants = distinct_text(query, table_sql, column_sql,
                                 f"LOWER({text}) IN ('null', ?) OR {text}=''", ("\\n",))
    return {"status": "observed", "sql_null": total - nonnull, "non_null": nonnull,
            "text_null_case_variants": text_null, "backslash_n_case_variants": backslash_n,
            "empty_text": empty, "stored_variants": variants}


def name_candidates(query, table_sql, column_sql, value):
    if not 3 <= len(value) <= 100:
        return None
    search = re.sub(r"\s+(?i:GP)$", " Grand Prix", value)
    text = f"CAST({column_sql} AS TEXT)"
    result = distinct_text(query, table_sql, column_sql, f"instr(LOWER({text}), LOWER(?)) > 0", (search,))
    return {**result, "search": search}


def audited_event_alias(*, db_id, table, column, question, proposed, candidates):
    if (db_id, table, column) != ("formula_1", "races", "name"):
        return None
    if not re.fullmatch(r"[A-Za-z][A-Za-z -]{1,55}\s+GP", proposed, re.I):
        return None
    if not re.search(rf"(?<!\w){re.escape(proposed)}(?!\w)", question, re.I):
        return None
    if candidates["status"] != "ok" or candidates["truncated"] or len(candidates["values"]) != 1:
        return None
    canonical = candidates["values"][0]
    return canonical if canonical.casefold() == candidates["search"].casefold() else None
