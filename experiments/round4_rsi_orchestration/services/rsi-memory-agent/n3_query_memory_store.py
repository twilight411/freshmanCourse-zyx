"""Offline whitelist compiler, immutable per-release FTS5 publisher, and audit store."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3


ROOT = Path(__file__).resolve().parents[2]
REGISTRY_DIR = ROOT / "memory_registry"
DEFAULT_RULES_PATH = REGISTRY_DIR / "n3_query_memory_rules_v1.json"
DEFAULT_AUDIT_REFS_PATH = REGISTRY_DIR / "n3_query_memory_audit_refs_v1.json"
GENERATED_DIR = Path(__file__).resolve().parent / "generated"
DEFAULT_RUNTIME_DB = GENERATED_DIR / "n3_query_memory_runtime.sqlite"
DEFAULT_AUDIT_DB = GENERATED_DIR / "audit_isolated" / "n3_query_memory_audit.sqlite"

DEFAULT_DB_VERSION = "bird-dev-2024-sqlite-v1"
TOKENIZER_VERSION = "unicode61-v1"
NORMALIZER_DICT_VERSION = "norm-v1"

ALLOWED_STATUSES = frozenset({"published", "shadow_only", "quarantined", "suspended", "retired"})
INDEXABLE_SHADOW_STATUSES = frozenset({"published", "shadow_only"})
ALLOWED_RECORD_TYPES = frozenset({"experience", "db_fact", "pending_review"})
ALLOWED_SCOPE_LEVELS = frozenset({"db", "global"})

WHITELIST_RULE_KEYS = frozenset({
    "entry_id",
    "version",
    "record_type",
    "status",
    "priority",
    "scope",
    "failure_mode",
    "correction",
    "applies_when",
    "exceptions",
    "search_terms",
    "evidence_deps",
    "verifiable_target",
    "ast_guard_id",
})

FORBIDDEN_RUNTIME_KEYS = frozenset({
    "source_qid",
    "source_case_ids",
    "gold_sql",
    "gold_sql_ref",
    "question_family",
    "historical_question",
    "historical_question_ref",
    "historical_sql",
    "failed_sql",
    "failed_sql_summary",
    "corrected_sql",
    "corrected_sql_summary",
    "fixed_threshold",
    "offline_observation",
})

NORMALIZER_DICT_V1 = {
    "gp": "grand prix",
    "yr": "year",
    "yrs": "year",
    "yearly": "annual",
    "annually": "annual",
    "cust": "customer",
    "customers": "customer",
    "avg": "average",
    "pct": "percent",
    "coords": "coordinates",
    "coord": "coordinates",
    "lat": "latitude",
    "lng": "longitude",
    "trans": "translation",
    "translated": "translation",
    "yyyymm": "yearmonth",
}

STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "does", "for", "from",
    "had", "has", "have", "how", "in", "is", "it", "its", "many", "of", "on", "or",
    "please", "show", "give", "list", "that", "the", "their", "them", "these",
    "this", "to", "was", "were", "what", "which", "who", "with",
})

TOKEN_RE = re.compile(r"[a-z0-9_]+")
# Restricted readable release ID format: starts with lowercase letter, only a-z, 0-9, '-' or '_', 3..48 chars.
RELEASE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{2,47}$")


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_release_id(release_id):
    if not isinstance(release_id, str) or not RELEASE_ID_RE.fullmatch(release_id):
        raise ValueError(
            f"Invalid release_id {release_id!r}. Expected 3-48 chars matching ^[a-z][a-z0-9_-]{{2,47}}$."
        )
    return release_id


def fts_table_name_for(release_id):
    """Map a validated restricted-format release_id directly to a readable FTS5 table name."""
    validate_release_id(release_id)
    return f"entries_fts_{release_id.replace('-', '_')}"


def normalize_tokens(text):
    """Apply frozen norm-v1 lowercasing, punctuation cleaning, and synonym expansion."""
    raw_tokens = TOKEN_RE.findall((text or "").lower())
    out = []
    for token in raw_tokens:
        if len(token) < 2 or token in STOPWORDS:
            continue
        out.append(token)
        mapped = NORMALIZER_DICT_V1.get(token)
        if mapped:
            for part in TOKEN_RE.findall(mapped.lower()):
                if len(part) >= 2 and part not in STOPWORDS and part != token:
                    out.append(part)
    return out


def normalize_text(text):
    return " ".join(normalize_tokens(text))


def _scan_forbidden_keys(obj, path=""):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in FORBIDDEN_RUNTIME_KEYS:
                raise ValueError(f"Forbidden audit/Gold field {key!r} found at {path or 'root'}")
            _scan_forbidden_keys(value, f"{path}.{key}" if path else key)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _scan_forbidden_keys(item, f"{path}[{idx}]")


def validate_runtime_rule(rule, *, default_db_version=DEFAULT_DB_VERSION):
    if not isinstance(rule, dict):
        raise ValueError("Each rule must be a JSON object")
    _scan_forbidden_keys(rule)
    extra = set(rule) - WHITELIST_RULE_KEYS
    if extra:
        raise ValueError(f"Rule {rule.get('entry_id')!r} has non-whitelisted keys: {sorted(extra)}")
    required = {
        "entry_id", "version", "record_type", "status", "scope",
        "failure_mode", "correction", "applies_when", "exceptions",
    }
    missing = required - set(rule)
    if missing:
        raise ValueError(f"Rule {rule.get('entry_id')!r} missing required keys: {sorted(missing)}")
    if rule["record_type"] not in ALLOWED_RECORD_TYPES:
        raise ValueError(f"Invalid record_type: {rule['record_type']!r}")
    if rule["status"] not in ALLOWED_STATUSES:
        raise ValueError(f"Invalid status: {rule['status']!r}")
    scope = rule["scope"]
    if not isinstance(scope, dict) or scope.get("level") not in ALLOWED_SCOPE_LEVELS:
        raise ValueError(f"Invalid scope for {rule['entry_id']!r}")
    if scope["level"] == "db" and not scope.get("db_id"):
        raise ValueError(f"DB-scoped rule {rule['entry_id']!r} requires db_id")
    if scope["level"] == "global" and scope.get("db_id") is not None:
        raise ValueError(f"Global rule {rule['entry_id']!r} must have db_id=null")
    return {
        "entry_id": str(rule["entry_id"]),
        "version": str(rule["version"]),
        "record_type": str(rule["record_type"]),
        "status": str(rule["status"]),
        "priority": int(rule.get("priority", 100)),
        "scope": {
            "level": scope["level"],
            "db_id": scope.get("db_id"),
            "db_version": str(scope.get("db_version") or default_db_version),
        },
        "failure_mode": str(rule["failure_mode"]),
        "correction": str(rule["correction"]),
        "applies_when": [str(item) for item in rule["applies_when"]],
        "exceptions": [str(item) for item in rule["exceptions"]],
        "search_terms": [str(item) for item in rule.get("search_terms", [])],
        "evidence_deps": dict(rule.get("evidence_deps") or {}),
        "verifiable_target": dict(rule.get("verifiable_target") or {}),
        "ast_guard_id": rule.get("ast_guard_id"),
    }


def _init_runtime_schema(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS runtime_meta (
            key TEXT PRIMARY KEY,
            value TEXT
        );
        CREATE TABLE IF NOT EXISTS release_manifest (
            release_id TEXT PRIMARY KEY,
            channel TEXT NOT NULL,
            status TEXT NOT NULL,
            fts_table_name TEXT NOT NULL UNIQUE,
            authoring_version TEXT NOT NULL,
            db_version TEXT NOT NULL,
            tokenizer_version TEXT NOT NULL,
            normalizer_dict_version TEXT NOT NULL,
            entry_count INTEGER NOT NULL,
            indexed_entry_count INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            revoked_at TEXT,
            revoked_reason TEXT,
            notes TEXT
        );
        CREATE TABLE IF NOT EXISTS release_entries (
            release_id TEXT NOT NULL,
            fts_rowid INTEGER,
            entry_id TEXT NOT NULL,
            version TEXT NOT NULL,
            record_type TEXT NOT NULL,
            status TEXT NOT NULL,
            priority INTEGER NOT NULL,
            scope_level TEXT NOT NULL,
            db_id TEXT,
            db_version TEXT NOT NULL,
            failure_mode TEXT NOT NULL,
            correction TEXT NOT NULL,
            applies_when_json TEXT NOT NULL,
            exceptions_json TEXT NOT NULL,
            search_terms_json TEXT NOT NULL,
            evidence_deps_json TEXT NOT NULL,
            verifiable_target_json TEXT NOT NULL,
            ast_guard_id TEXT,
            PRIMARY KEY (release_id, entry_id),
            UNIQUE (release_id, fts_rowid)
        );
        CREATE INDEX IF NOT EXISTS idx_release_entries_scope
            ON release_entries (release_id, status, scope_level, db_id);
    """)


def _init_audit_schema(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS audit_releases (
            release_id TEXT PRIMARY KEY,
            channel TEXT NOT NULL,
            authoring_version TEXT NOT NULL,
            audit_bundle_version TEXT,
            db_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            notes TEXT
        );
        CREATE TABLE IF NOT EXISTS audit_provenance (
            release_id TEXT NOT NULL,
            entry_id TEXT NOT NULL,
            source_case_ids_json TEXT NOT NULL,
            question_family TEXT,
            historical_question_ref TEXT,
            failed_sql_summary TEXT,
            corrected_sql_summary TEXT,
            failure_reason TEXT,
            offline_observation TEXT,
            eval_exclusion_note TEXT,
            PRIMARY KEY (release_id, entry_id)
        );
        CREATE TABLE IF NOT EXISTS audit_routed_incidents (
            release_id TEXT NOT NULL,
            incident_id TEXT NOT NULL,
            source_case_ids_json TEXT NOT NULL,
            route_target TEXT NOT NULL,
            reason TEXT NOT NULL,
            PRIMARY KEY (release_id, incident_id)
        );
        CREATE TABLE IF NOT EXISTS post_run_review_queue (
            event_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            case_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            route_target TEXT NOT NULL,
            detail_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
    """)


def publish_release(
    rules_path,
    runtime_db,
    release_id,
    *,
    channel="shadow_only",
    audit_refs_path=None,
    audit_db=None,
    notes="",
):
    """Atomically compile whitelisted rules into an immutable per-release FTS5 table.

    This dev-replay phase strictly accepts only offline shadow_only releases and rejects
    production promotion and duplicate/rebuilt release IDs.
    """
    validate_release_id(release_id)
    if channel != "shadow_only":
        raise ValueError(
            f"Channel {channel!r} is rejected: only offline 'shadow_only' releases are permitted in dev replay."
        )

    rules_path = Path(rules_path)
    raw = json.loads(rules_path.read_text(encoding="utf-8"))
    authoring_version = raw.get("authoring_version", release_id) if isinstance(raw, dict) else release_id
    db_version = raw.get("db_version", DEFAULT_DB_VERSION) if isinstance(raw, dict) else DEFAULT_DB_VERSION
    raw_rules = raw["rules"] if isinstance(raw, dict) and "rules" in raw else raw
    compiled = [validate_runtime_rule(item, default_db_version=db_version) for item in raw_rules]

    seen_ids = set()
    for item in compiled:
        if item["entry_id"] in seen_ids:
            raise ValueError(f"Duplicate entry_id in release: {item['entry_id']!r}")
        seen_ids.add(item["entry_id"])

    fts_table = fts_table_name_for(release_id)
    now = utc_now()

    runtime_db = Path(runtime_db)
    runtime_db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(runtime_db), isolation_level=None)) as conn:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA foreign_keys=ON")
        _init_runtime_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            exists = conn.execute(
                "SELECT 1 FROM release_manifest WHERE release_id = ? OR fts_table_name = ?",
                (release_id, fts_table),
            ).fetchone()
            if exists:
                raise ValueError(
                    f"Release {release_id!r} (or table {fts_table!r}) already exists; rebuilding an existing release ID is forbidden."
                )

            conn.execute(
                f"CREATE VIRTUAL TABLE {fts_table} USING fts5("
                "search_terms_norm, failure_mode_norm, correction_norm, applies_when_norm, "
                "tokenize='unicode61')"
            )

            next_fts_rowid = 0
            for item in compiled:
                if item["status"] in INDEXABLE_SHADOW_STATUSES:
                    next_fts_rowid += 1
                    fts_rowid = next_fts_rowid
                    conn.execute(
                        f"INSERT INTO {fts_table} "
                        "(rowid, search_terms_norm, failure_mode_norm, correction_norm, applies_when_norm) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (
                            fts_rowid,
                            normalize_text(" ".join(item["search_terms"])),
                            normalize_text(item["failure_mode"]),
                            normalize_text(item["correction"]),
                            normalize_text(" ".join(item["applies_when"])),
                        ),
                    )
                else:
                    # Keep management record in release_entries, but NEVER index inactive
                    # (suspended/quarantined/retired) entries into FTS5 so BM25 IDF stays clean.
                    fts_rowid = None
                conn.execute(
                    """INSERT INTO release_entries (
                        release_id, fts_rowid, entry_id, version, record_type, status, priority,
                        scope_level, db_id, db_version, failure_mode, correction,
                        applies_when_json, exceptions_json, search_terms_json,
                        evidence_deps_json, verifiable_target_json, ast_guard_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        release_id,
                        fts_rowid,
                        item["entry_id"],
                        item["version"],
                        item["record_type"],
                        item["status"],
                        item["priority"],
                        item["scope"]["level"],
                        item["scope"]["db_id"],
                        item["scope"]["db_version"],
                        item["failure_mode"],
                        item["correction"],
                        json.dumps(item["applies_when"], ensure_ascii=False),
                        json.dumps(item["exceptions"], ensure_ascii=False),
                        json.dumps(item["search_terms"], ensure_ascii=False),
                        json.dumps(item["evidence_deps"], ensure_ascii=False),
                        json.dumps(item["verifiable_target"], ensure_ascii=False),
                        item["ast_guard_id"],
                    ),
                )

            conn.execute(
                """INSERT INTO release_manifest (
                    release_id, channel, status, fts_table_name, authoring_version, db_version,
                    tokenizer_version, normalizer_dict_version, entry_count, indexed_entry_count,
                    created_at, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    release_id,
                    "shadow_only",
                    "shadow_ready",
                    fts_table,
                    authoring_version,
                    db_version,
                    TOKENIZER_VERSION,
                    NORMALIZER_DICT_VERSION,
                    len(compiled),
                    next_fts_rowid,
                    now,
                    notes,
                ),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

    if audit_refs_path and audit_db:
        write_audit_db(
            audit_refs_path=Path(audit_refs_path),
            audit_db=Path(audit_db),
            release_id=release_id,
            channel="shadow_only",
            authoring_version=authoring_version,
            db_version=db_version,
            notes=notes,
        )

    return {
        "release_id": release_id,
        "channel": "shadow_only",
        "fts_table_name": fts_table,
        "authoring_version": authoring_version,
        "db_version": db_version,
        "entry_count": len(compiled),
        "indexed_entry_count": next_fts_rowid,
        "tokenizer_version": TOKENIZER_VERSION,
        "normalizer_dict_version": NORMALIZER_DICT_VERSION,
        "runtime_db": str(runtime_db),
        "audit_db": str(audit_db) if audit_db else None,
    }


def write_audit_db(
    *,
    audit_refs_path,
    audit_db,
    release_id,
    channel,
    authoring_version,
    db_version=DEFAULT_DB_VERSION,
    notes="",
):
    payload = json.loads(Path(audit_refs_path).read_text(encoding="utf-8"))
    audit_db = Path(audit_db)
    audit_db.parent.mkdir(parents=True, exist_ok=True)
    now = utc_now()
    with closing(sqlite3.connect(str(audit_db), isolation_level=None)) as conn:
        _init_audit_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                """INSERT INTO audit_releases (
                    release_id, channel, authoring_version, audit_bundle_version,
                    db_version, created_at, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    release_id,
                    channel,
                    authoring_version,
                    payload.get("audit_bundle_version"),
                    db_version,
                    now,
                    notes,
                ),
            )
            for rec in payload.get("records", []):
                conn.execute(
                    """INSERT INTO audit_provenance (
                        release_id, entry_id, source_case_ids_json, question_family,
                        historical_question_ref, failed_sql_summary, corrected_sql_summary,
                        failure_reason, offline_observation, eval_exclusion_note
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        release_id,
                        rec["entry_id"],
                        json.dumps(rec.get("source_case_ids", []), ensure_ascii=False),
                        rec.get("question_family"),
                        rec.get("historical_question_ref"),
                        rec.get("failed_sql_summary"),
                        rec.get("corrected_sql_summary"),
                        rec.get("failure_reason"),
                        rec.get("offline_observation"),
                        rec.get("eval_exclusion_note"),
                    ),
                )
            for inc in payload.get("routed_out_incidents", []):
                conn.execute(
                    """INSERT INTO audit_routed_incidents (
                        release_id, incident_id, source_case_ids_json, route_target, reason
                    ) VALUES (?, ?, ?, ?, ?)""",
                    (
                        release_id,
                        inc["incident_id"],
                        json.dumps(inc.get("source_case_ids", []), ensure_ascii=False),
                        inc["route_target"],
                        inc["reason"],
                    ),
                )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def update_rule_status_and_republish(
    rules_path,
    output_rules_path,
    runtime_db,
    entry_id,
    new_status,
    new_release_id,
    *,
    reason="",
    audit_refs_path=None,
    audit_db=None,
):
    """Suspend or retire a rule in an offline authoring revision and compile a new immutable shadow release."""
    if new_status not in {"suspended", "retired", "quarantined"}:
        raise ValueError(f"Status transition must be suspended/retired/quarantined, got {new_status!r}")
    data = json.loads(Path(rules_path).read_text(encoding="utf-8"))
    matched = False
    for rule in data["rules"]:
        if rule["entry_id"] == entry_id:
            rule["status"] = new_status
            matched = True
    if not matched:
        raise ValueError(f"Rule {entry_id!r} not found in {rules_path}")
    data["authoring_version"] = new_release_id
    Path(output_rules_path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return publish_release(
        output_rules_path,
        runtime_db,
        new_release_id,
        channel="shadow_only",
        audit_refs_path=audit_refs_path,
        audit_db=audit_db,
        notes=f"Rule {entry_id} -> {new_status}: {reason}",
    )


def revoke_release(runtime_db, release_id, reason):
    """Mark a release revoked and roll back active_release_id if it pointed there."""
    validate_release_id(release_id)
    now = utc_now()
    with closing(sqlite3.connect(str(runtime_db), isolation_level=None)) as conn:
        _init_runtime_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT channel, status FROM release_manifest WHERE release_id = ?", (release_id,)
            ).fetchone()
            if not row:
                raise ValueError(f"Unknown release_id: {release_id!r}")
            conn.execute(
                "UPDATE release_manifest SET status = 'revoked', revoked_at = ?, revoked_reason = ? "
                "WHERE release_id = ?",
                (now, reason, release_id),
            )
            active = conn.execute(
                "SELECT value FROM runtime_meta WHERE key = 'active_release_id'"
            ).fetchone()
            rolled_back_to = None
            if active and active[0] == release_id:
                fallback = conn.execute(
                    "SELECT release_id FROM release_manifest "
                    "WHERE channel = 'production' AND status = 'verified_stable' "
                    "ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
                rolled_back_to = fallback[0] if fallback else None
                conn.execute(
                    "INSERT INTO runtime_meta (key, value) VALUES ('active_release_id', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (rolled_back_to,),
                )
            conn.execute("COMMIT")
            return {"revoked_release_id": release_id, "rolled_back_to": rolled_back_to, "reason": reason}
        except Exception:
            conn.execute("ROLLBACK")
            raise


def collect_post_run_review_events(report):
    """Define which post-run events form offline pending review records (never auto-promoted)."""
    events = []
    for case_id, case in report.get("cases", {}).items():
        n1_status = case.get("upstream", {}).get("n1_status")
        if n1_status != "done":
            events.append({
                "case_id": case_id,
                "event_type": "N1_CONTRACT_FAILURE",
                "route_target": "N1_CONTRACT_PARSER",
                "detail": {"n1_error": case.get("upstream", {}).get("n1_error")},
            })
            continue
        bm25 = case.get("arms", {}).get("bm25_n3", {})
        legacy = case.get("arms", {}).get("legacy_n3", {})
        for dec in bm25.get("n3", {}).get("decisions", []):
            if dec.get("reason_code") == "PENDING_CROSS_COLUMN_UNVERIFIED":
                events.append({
                    "case_id": case_id,
                    "event_type": "PENDING_CROSS_COLUMN_UNVERIFIED",
                    "route_target": "N2_CROSS_COLUMN_PROBE_AUTHORING",
                    "detail": {"entry_id": dec.get("entry_id"), "matched_evidence": dec.get("matched_evidence")},
                })
        ast_ev = bm25.get("ast_evidence", {})
        for check in ast_ev.get("per_rule", []):
            if check.get("verdict") == "undecidable":
                events.append({
                    "case_id": case_id,
                    "event_type": "AST_UNDECIDABLE_CASE",
                    "route_target": "OFFLINE_AST_VERIFIER_REVIEW",
                    "detail": {"entry_id": check.get("entry_id"), "guard_id": check.get("guard_id")},
                })
        if ast_ev.get("output_projection_diff", {}).get("changed"):
            events.append({
                "case_id": case_id,
                "event_type": "OUTPUT_COLUMN_MISMATCH_OBSERVED",
                "route_target": "OUTPUT_PROJECTION_AUDIT",
                "detail": ast_ev["output_projection_diff"],
            })
        n5_err = bm25.get("execution", {}).get("error")
        if n5_err in {"SQLITE_INTERRUPT", "DEADLINE_EXCEEDED"}:
            events.append({
                "case_id": case_id,
                "event_type": "EXECUTION_TIMEOUT_OR_PLAN",
                "route_target": "N5_PERFORMANCE_REWRITE",
                "detail": {"execution_error": n5_err},
            })
        bm25_ex = bm25.get("scoring", {}).get("ex")
        legacy_ex = legacy.get("scoring", {}).get("ex")
        if bm25_ex is not None and legacy_ex is not None and bm25_ex < legacy_ex:
            applicable_rule_ids = [r["entry_id"] for r in bm25.get("n3", {}).get("advisory_guidance", [])]
            events.append({
                "case_id": case_id,
                "event_type": "PAIR_REGRESSION_OBSERVED",
                "route_target": "OFFLINE_RULE_REVIEW" if applicable_rule_ids else "PAIRED_SQL_FAILURE_REVIEW",
                "detail": {
                    "legacy_ex": legacy_ex,
                    "bm25_ex": bm25_ex,
                    "applicable_rule_ids": applicable_rule_ids,
                },
            })
    return events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pub = sub.add_parser("publish", help="Compile rules JSON into an immutable shadow FTS5 release.")
    p_pub.add_argument("--rules", type=Path, default=DEFAULT_RULES_PATH)
    p_pub.add_argument("--audit-refs", type=Path, default=DEFAULT_AUDIT_REFS_PATH)
    p_pub.add_argument("--runtime-db", type=Path, default=DEFAULT_RUNTIME_DB)
    p_pub.add_argument("--audit-db", type=Path, default=DEFAULT_AUDIT_DB)
    p_pub.add_argument("--release-id", required=True)
    p_pub.add_argument("--channel", default="shadow_only")
    p_pub.add_argument("--notes", default="")

    p_sus = sub.add_parser("suspend", help="Suspend/retire a rule and publish a new immutable shadow release.")
    p_sus.add_argument("--rules", type=Path, default=DEFAULT_RULES_PATH)
    p_sus.add_argument("--output-rules", type=Path, required=True)
    p_sus.add_argument("--runtime-db", type=Path, default=DEFAULT_RUNTIME_DB)
    p_sus.add_argument("--entry-id", required=True)
    p_sus.add_argument("--status", choices=("suspended", "retired", "quarantined"), default="suspended")
    p_sus.add_argument("--new-release-id", required=True)
    p_sus.add_argument("--reason", default="")

    p_rev = sub.add_parser("revoke", help="Revoke an existing release and roll back active pointer if needed.")
    p_rev.add_argument("--runtime-db", type=Path, default=DEFAULT_RUNTIME_DB)
    p_rev.add_argument("--release-id", required=True)
    p_rev.add_argument("--reason", required=True)

    args = parser.parse_args()
    if args.cmd == "publish":
        result = publish_release(
            args.rules, args.runtime_db, args.release_id,
            channel=args.channel, audit_refs_path=args.audit_refs, audit_db=args.audit_db, notes=args.notes,
        )
    elif args.cmd == "suspend":
        result = update_rule_status_and_republish(
            args.rules, args.output_rules, args.runtime_db, args.entry_id, args.status,
            args.new_release_id, reason=args.reason,
        )
    else:
        result = revoke_release(args.runtime_db, args.release_id, args.reason)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
