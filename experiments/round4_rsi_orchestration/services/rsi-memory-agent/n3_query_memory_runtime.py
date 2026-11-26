"""Read-only BM25 SQLite FTS5 N3 query-memory runtime (contract n3.v2)."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from n2_binding_probe import quote_identifier
from n3_query_memory_store import (
    DEFAULT_DB_VERSION,
    DEFAULT_RUNTIME_DB,
    NORMALIZER_DICT_VERSION,
    TOKENIZER_VERSION,
    normalize_tokens,
    validate_release_id,
)
from sqlite_scoring import run_readonly


CONTRACT_VERSION = "n3.v2"
MAX_QUERY_TERMS = 24
DEFAULT_TOP_K = 5
DEFAULT_MAX_INJECTED = 3
DEFAULT_TOKEN_BUDGET = 1800

EXPLICIT_FORMULA_RE = re.compile(
    r"(?:sum|count|total)\s*\([^)]+\)\s*/\s*(?:cast\s*\(\s*)?(?:sum|count|total)\s*\([^)]+\)",
    re.I,
)
YEAR_TOKEN_RE = re.compile(r"\b20\d{2}\b")
ISO_DAY_RE = re.compile(r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b")

DETERMINISTIC_CASE_LOOKUP_COLUMNS = {
    "california_schools": {("frpm", "Charter Funding Type"), ("schools", "StatusType")},
    "formula_1": {("races", "name")},
    "european_football_2": {("League", "name")},
}


def build_safe_fts_match(question, evidence_text="", n1_plan=None, *, max_terms=MAX_QUERY_TERMS):
    """Build a parameterized, injection-safe FTS5 MATCH query string.

    Uses normalized question + evidence_text + N1 table names only.
    Never filters by N1 columns so wrong N1 column bindings cannot prune valid rebind candidates.
    """
    parts = [question or "", evidence_text or ""]
    if isinstance(n1_plan, dict):
        for item in n1_plan.get("tables") or []:
            if isinstance(item, dict) and isinstance(item.get("table"), str):
                parts.append(item["table"])
    tokens = normalize_tokens(" ".join(parts))
    unique = list(dict.fromkeys(tokens))[:max_terms]
    if not unique:
        return ""
    return " OR ".join(f'"{token}"' for token in unique)


def _same_column_case_lookup(db_path, table, column, literal_value):
    col = quote_identifier(column)
    expr = f"CAST({col} AS TEXT)"
    result = run_readonly(
        db_path,
        f"SELECT DISTINCT {expr} COLLATE BINARY FROM {quote_identifier(table)} "
        f"WHERE LOWER({expr}) COLLATE BINARY = ? LIMIT 5",
        tables={table},
        columns={table: {column}},
        parameters=(literal_value.lower(),),
        timeout=2,
        row_limit=5,
    )
    return [row[0] for row in result["rows"]] if result["status"] == "ok" else []


def _check_yearmonth_layout(db_path):
    result = run_readonly(
        db_path,
        "SELECT COUNT(Date), SUM(CASE WHEN length(Date)=6 "
        "AND CAST(substr(Date,5,2) AS INTEGER) BETWEEN 1 AND 12 THEN 1 ELSE 0 END) FROM yearmonth",
        tables={"yearmonth"},
        columns={"yearmonth": {"Date"}},
        timeout=3,
        row_limit=1,
    )
    return result["status"] == "ok" and bool(result["rows"]) and 0 < result["rows"][0][0] == result["rows"][0][1]


def extract_authoritative_facts(db_id, n2_packet, *, db_path=None, db_version=DEFAULT_DB_VERSION):
    """Build the shared authoritative_facts channel from N2 evidence + same-column deterministic lookup.

    Shared identically across both arms; deterministic facts NEVER count as experience retrieval gain.
    """
    facts = []
    allowed_case_cols = DETERMINISTIC_CASE_LOOKUP_COLUMNS.get(db_id, set())

    for item in (n2_packet or {}).get("filters", []):
        binding = item.get("binding") or {}
        if binding.get("alternative"):
            continue
        table = binding.get("table", "")
        column = binding.get("column", "")
        binding_id = item.get("id")

        for chk in item.get("value_checks", []):
            if chk.get("status") == "verified_alias" and chk.get("stored_value") is not None:
                facts.append({
                    "fact_id": f"N2_VERIFIED_ALIAS:{binding_id}",
                    "channel": "authoritative_fact",
                    "counts_as_memory_gain": False,
                    "source": "n2_probe",
                    "binding_id": binding_id,
                    "table": table,
                    "column": column,
                    "proposed_value": chk.get("proposed"),
                    "stored_value": chk.get("stored_value"),
                    "db_version": db_version,
                })
            elif (
                chk.get("status") == "no_match"
                and chk.get("exact_count") == 0
                and binding.get("operator") == "eq"
                and db_path is not None
                and (table, column) in allowed_case_cols
                and isinstance(chk.get("proposed"), str)
                and 0 < len(chk["proposed"]) < 100
            ):
                stored = _same_column_case_lookup(db_path, table, column, chk["proposed"])
                if len(stored) == 1 and stored[0].casefold() == chk["proposed"].casefold():
                    facts.append({
                        "fact_id": f"DET_CASE_VARIANT_UNIQUE:{binding_id}",
                        "channel": "authoritative_fact",
                        "counts_as_memory_gain": False,
                        "source": "deterministic_same_column_lookup",
                        "binding_id": binding_id,
                        "table": table,
                        "column": column,
                        "proposed_value": chk["proposed"],
                        "stored_value": stored[0],
                        "db_version": db_version,
                        "guidance": f"Use verified stored value {stored[0]!r} for {table}.{column}.",
                    })

        date_probe = item.get("date_probe")
        if date_probe and date_probe.get("status") == "day_format_supported":
            facts.append({
                "fact_id": f"N2_CALENDAR_DAY:{binding_id}",
                "channel": "authoritative_fact",
                "counts_as_memory_gain": False,
                "source": "n2_probe",
                "binding_id": binding_id,
                "table": table,
                "column": column,
                "operator": binding.get("operator"),
                "canonical_days": date_probe.get("canonical_days", []),
                "db_version": db_version,
            })

        missing_probe = item.get("missing_value_probe")
        if missing_probe and missing_probe.get("status") == "observed":
            facts.append({
                "fact_id": f"N2_MISSING_VALUE_OBS:{binding_id}",
                "channel": "authoritative_fact",
                "counts_as_memory_gain": False,
                "source": "n2_probe",
                "binding_id": binding_id,
                "table": table,
                "column": column,
                "sql_null": missing_probe.get("sql_null"),
                "stored_variants": missing_probe.get("stored_variants", []),
                "db_version": db_version,
            })

    return facts


def _pending_overlaps_rule(n2_packet, binding_columns):
    """Check whether any N2 pending item targets one of the rule's dependent columns/tables."""
    if not binding_columns:
        return []
    dep_cols = {c.casefold() for c in binding_columns}
    dep_tables = {c.casefold().split(".", 1)[0] for c in binding_columns if "." in c}
    hits = []
    for item in (n2_packet or {}).get("pending", []):
        target = str(item.get("target", "")).casefold()
        if any(col in target for col in dep_cols) or any(
            re.search(rf"(?<!\w){re.escape(tbl)}(?!\w)", target) for tbl in dep_tables
        ):
            hits.append(item)
    return hits


def _find_zero_hit_for_column(n2_packet, table_col):
    target = table_col.casefold()
    matched = []
    for item in (n2_packet or {}).get("filters", []):
        binding = item.get("binding") or {}
        if binding.get("alternative"):
            continue
        ref = f"{binding.get('table', '')}.{binding.get('column', '')}".casefold()
        if ref != target:
            continue
        for chk in item.get("value_checks", []):
            if chk.get("status") == "no_match" and chk.get("exact_count") == 0:
                matched.append({
                    "binding_id": item.get("id"),
                    "column": ref,
                    "proposed": chk.get("proposed"),
                    "status": chk.get("status"),
                })
    return matched


def _verify_candidate(candidate, question, evidence_text, n2_packet, *, db_path=None):
    """Verify whether a recalled BM25 candidate is applicable, pending, or skipped."""
    deps = candidate["evidence_deps"]
    full_text = f"{question or ''}\n{evidence_text or ''}"
    matched_evidence = []

    for pattern in deps.get("excludes_question_any") or []:
        if re.search(pattern, full_text, re.I):
            return "skipped", "EXCLUDED_BY_EXCEPTION", [f"excluded_pattern:{pattern}"]

    req_any = deps.get("requires_question_any") or []
    if req_any:
        hit_pat = next((p for p in req_any if re.search(p, full_text, re.I)), None)
        if not hit_pat:
            return "skipped", "QUESTION_SCOPE_MISMATCH", ["required_question_cue_missing"]
        matched_evidence.append(f"question_cue:{hit_pat}")

    req_sec = deps.get("requires_secondary_any") or []
    if req_sec:
        hit_sec = next((p for p in req_sec if re.search(p, full_text, re.I)), None)
        if not hit_sec:
            return "skipped", "QUESTION_SCOPE_MISMATCH", ["secondary_question_cue_missing"]
        matched_evidence.append(f"secondary_cue:{hit_sec}")

    if deps.get("requires_year_token"):
        without_days = ISO_DAY_RE.sub("", question or "")
        years = sorted(set(YEAR_TOKEN_RE.findall(without_days)))
        if not years:
            return "skipped", "QUESTION_SCOPE_MISMATCH", ["missing_year_token"]
        matched_evidence.append(f"years:{','.join(years)}")

    if deps.get("requires_cross_column_rebind"):
        src_col = deps.get("source_binding_column", "")
        zero_hits = _find_zero_hit_for_column(n2_packet, src_col) if src_col else []
        if zero_hits:
            matched_evidence.append(f"n2_zero_hit:{src_col}")
        return (
            "pending",
            "PENDING_CROSS_COLUMN_UNVERIFIED",
            matched_evidence + [f"cross_column_target_unverified:{deps.get('target_binding_column', '')}"],
        )

    overlapping_pending = _pending_overlaps_rule(n2_packet, deps.get("binding_columns") or [])
    if overlapping_pending:
        blocking = [
            p for p in overlapping_pending
            if p.get("kind") in {"ambiguous_binding", "evidence_conflict"}
        ]
        if blocking:
            return "pending", "PENDING_EVIDENCE_DEPENDENCY", [f"n2_pending:{blocking[0].get('target')}"]
        matched_evidence.append(f"n2_nonblocking_pending_seen:{len(overlapping_pending)}")

    if deps.get("requires_yearmonth_layout"):
        if db_path is not None:
            if not _check_yearmonth_layout(db_path):
                return "pending", "PENDING_YEARMONTH_LAYOUT_UNVERIFIED", ["yearmonth_layout_check_failed"]
            matched_evidence.append("db_verified:yearmonth_yyyymm")
        else:
            matched_evidence.append("yearmonth_layout_assumed_offline")

    return "applicable", "APPLICABLE_EVIDENCE_VERIFIED", matched_evidence


def retrieve_n3_memory(
    *,
    runtime_db=DEFAULT_RUNTIME_DB,
    db_id,
    question,
    evidence_text="",
    n1_plan=None,
    n2_packet=None,
    precomputed_authoritative_facts=None,
    release_id_pin=None,
    allow_shadow=False,
    db_path=None,
    db_version=DEFAULT_DB_VERSION,
    top_k=DEFAULT_TOP_K,
    max_injected=DEFAULT_MAX_INJECTED,
    token_budget=DEFAULT_TOKEN_BUDGET,
):
    """Retrieve and verify BM25 FTS5 query memory candidates under contract n3.v2.

    - Strictly read-only against runtime_db (?mode=ro).
    - Never opens audit DB or accesses Gold.
    - Reuses precomputed_authoritative_facts when provided (including empty list []).
    - Always preserves authoritative_facts and N2 pending items even on miss or index failure.
    """
    if precomputed_authoritative_facts is not None:
        authoritative_facts = list(precomputed_authoritative_facts)
    else:
        authoritative_facts = extract_authoritative_facts(
            db_id, n2_packet, db_path=db_path, db_version=db_version,
        )
    n2_pending = list((n2_packet or {}).get("pending", []))
    explicit_formula_detected = bool(EXPLICIT_FORMULA_RE.search(evidence_text or ""))

    base_envelope = {
        "contract_version": CONTRACT_VERSION,
        "db_id": db_id,
        "db_version": db_version,
        "release_id": release_id_pin,
        "allow_shadow": allow_shadow,
        "tokenizer_version": TOKENIZER_VERSION,
        "normalizer_dict_version": NORMALIZER_DICT_VERSION,
        "explicit_formula_detected": explicit_formula_detected,
        "authoritative_facts": authoritative_facts,
        "advisory_guidance": [],
        "binding_overrides": [],
        "recalled_candidates": [],
        "decisions": [],
        "n2_pending": n2_pending,
        "n2_notices": list((n2_packet or {}).get("notices", [])),
        "reason_codes": [],
        "status_code": "OK",
    }

    if release_id_pin is not None:
        try:
            validate_release_id(release_id_pin)
        except ValueError as exc:
            base_envelope["status_code"] = "INDEX_UNAVAILABLE"
            base_envelope["reason_codes"] = ["INVALID_RELEASE_ID"]
            base_envelope["error_detail"] = str(exc)
            return base_envelope

    runtime_path = Path(runtime_db)
    if not runtime_path.is_file():
        base_envelope["status_code"] = "INDEX_UNAVAILABLE"
        base_envelope["reason_codes"] = ["INDEX_UNAVAILABLE"]
        base_envelope["error_detail"] = f"Runtime FTS5 database not found: {runtime_path.name}"
        return base_envelope

    match_query = build_safe_fts_match(question, evidence_text, n1_plan)
    base_envelope["fts_match_query"] = match_query
    if not match_query:
        base_envelope["status_code"] = "NO_CANDIDATE_MATCH"
        base_envelope["reason_codes"] = ["NO_CANDIDATE_MATCH", "EMPTY_QUERY_TERMS"]
        return base_envelope

    uri = runtime_path.resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
            conn.execute("PRAGMA query_only = ON")
            resolved_release = release_id_pin
            if not resolved_release:
                row = conn.execute(
                    "SELECT value FROM runtime_meta WHERE key = 'active_release_id'"
                ).fetchone()
                resolved_release = row[0] if row and row[0] else None

            if not resolved_release:
                base_envelope["status_code"] = "INDEX_UNAVAILABLE"
                base_envelope["reason_codes"] = ["INDEX_UNAVAILABLE", "NO_ACTIVE_RELEASE"]
                return base_envelope

            manifest = conn.execute(
                "SELECT release_id, channel, status, fts_table_name, authoring_version, db_version, "
                "tokenizer_version, normalizer_dict_version "
                "FROM release_manifest WHERE release_id = ?",
                (resolved_release,),
            ).fetchone()
            if not manifest:
                base_envelope["status_code"] = "INDEX_UNAVAILABLE"
                base_envelope["reason_codes"] = ["INDEX_UNAVAILABLE", "UNKNOWN_RELEASE_ID"]
                return base_envelope

            rel_id, channel, rel_status, fts_table, auth_ver, rel_db_ver, tok_ver, norm_ver = manifest
            base_envelope.update(
                release_id=rel_id,
                release_channel=channel,
                release_status=rel_status,
                authoring_version=auth_ver,
                db_version=rel_db_ver,
                tokenizer_version=tok_ver,
                normalizer_dict_version=norm_ver,
            )

            if rel_status == "revoked":
                base_envelope["status_code"] = "INDEX_UNAVAILABLE"
                base_envelope["reason_codes"] = ["RELEASE_REVOKED"]
                return base_envelope

            if channel == "shadow_only" and not allow_shadow:
                base_envelope["status_code"] = "INDEX_UNAVAILABLE"
                base_envelope["reason_codes"] = ["SHADOW_RELEASE_REJECTED_IN_PROD"]
                return base_envelope

            allowed_entry_statuses = ("published", "shadow_only") if allow_shadow else ("published",)
            placeholders = ",".join("?" for _ in allowed_entry_statuses)

            # Exact db_id gate BEFORE Top-K; BM25 ASC with deterministic tie-break
            sql = (
                f"SELECT e.entry_id, e.version, e.record_type, e.status, e.priority, "
                f"e.scope_level, e.db_id, e.db_version, e.failure_mode, e.correction, "
                f"e.applies_when_json, e.exceptions_json, e.evidence_deps_json, "
                f"e.verifiable_target_json, e.ast_guard_id, "
                f"bm25({fts_table}, 2.0, 1.5, 1.0, 1.0) AS bm25_score "
                f"FROM {fts_table} "
                f"JOIN release_entries AS e ON e.release_id = ? AND e.fts_rowid = {fts_table}.rowid "
                f"WHERE {fts_table} MATCH ? "
                f"AND e.status IN ({placeholders}) "
                f"AND ((e.scope_level = 'db' AND e.db_id = ?) OR e.scope_level = 'global') "
                f"ORDER BY bm25_score ASC, e.priority ASC, e.entry_id ASC "
                f"LIMIT ?"
            )
            params = (rel_id, match_query, *allowed_entry_statuses, db_id, int(top_k))
            rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError as exc:
        code = "FTS_QUERY_ERROR" if "fts5" in str(exc).lower() or "match" in str(exc).lower() else "INDEX_UNAVAILABLE"
        base_envelope["status_code"] = code
        base_envelope["reason_codes"] = [code]
        base_envelope["error_detail"] = str(exc)[:220]
        return base_envelope
    except sqlite3.DatabaseError as exc:
        base_envelope["status_code"] = "INDEX_UNAVAILABLE"
        base_envelope["reason_codes"] = ["INDEX_UNAVAILABLE"]
        base_envelope["error_detail"] = str(exc)[:220]
        return base_envelope

    if not rows:
        base_envelope["status_code"] = "NO_CANDIDATE_MATCH"
        base_envelope["reason_codes"] = ["NO_CANDIDATE_MATCH"]
        return base_envelope

    recalled = []
    decisions = []
    advisory = []
    used_chars = 0
    reason_codes = []

    for row in rows:
        candidate = {
            "entry_id": row[0],
            "version": row[1],
            "record_type": row[2],
            "status": row[3],
            "priority": row[4],
            "scope": {"level": row[5], "db_id": row[6], "db_version": row[7]},
            "failure_mode": row[8],
            "correction": row[9],
            "applies_when": json.loads(row[10]),
            "exceptions": json.loads(row[11]),
            "evidence_deps": json.loads(row[12]),
            "verifiable_target": json.loads(row[13]),
            "ast_guard_id": row[14],
            "bm25_score": round(float(row[15]), 6),
        }
        recalled.append({
            "entry_id": candidate["entry_id"],
            "version": candidate["version"],
            "status": candidate["status"],
            "scope": candidate["scope"],
            "bm25_score": candidate["bm25_score"],
            "priority": candidate["priority"],
            "ast_guard_id": candidate["ast_guard_id"],
        })

        decision, reason_code, matched_evidence = _verify_candidate(
            candidate, question, evidence_text, n2_packet, db_path=db_path,
        )

        if decision == "applicable":
            card_text = f"{candidate['failure_mode']} {candidate['correction']}"
            if len(advisory) >= max_injected or (used_chars + len(card_text) > token_budget and advisory):
                decision = "skipped"
                reason_code = "BUDGET_EXCEEDED"
            else:
                used_chars += len(card_text)
                advisory.append({
                    "entry_id": candidate["entry_id"],
                    "version": candidate["version"],
                    "release_id": rel_id,
                    "channel": "advisory_guidance",
                    "scope": candidate["scope"],
                    "failure_mode": candidate["failure_mode"],
                    "guidance_text": candidate["correction"],
                    "exceptions": candidate["exceptions"],
                    "verifiable_target": candidate["verifiable_target"],
                    "ast_guard_id": candidate["ast_guard_id"],
                    "bm25_score": candidate["bm25_score"],
                    "matched_evidence": matched_evidence,
                })

        decisions.append({
            "entry_id": candidate["entry_id"],
            "decision": decision,
            "reason_code": reason_code,
            "bm25_score": candidate["bm25_score"],
            "matched_evidence": matched_evidence,
            "verifiable_target": candidate["verifiable_target"],
            "ast_guard_id": candidate["ast_guard_id"],
        })
        if reason_code not in reason_codes:
            reason_codes.append(reason_code)

    if explicit_formula_detected and "EXPLICIT_FORMULA_DETECTED" not in reason_codes:
        reason_codes.append("EXPLICIT_FORMULA_DETECTED")

    if advisory:
        status_code = "OK_WITH_ADVISORY"
    elif any(d["decision"] == "pending" for d in decisions):
        status_code = "NEEDS_EVIDENCE_PARTIAL"
    else:
        status_code = "OK_NO_APPLICABLE_ADVISORY"

    base_envelope.update(
        recalled_candidates=recalled,
        decisions=decisions,
        advisory_guidance=advisory,
        reason_codes=reason_codes,
        status_code=status_code,
    )
    return base_envelope
