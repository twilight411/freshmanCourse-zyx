"""Paired 10-case offline dev replay: legacy N3 vs BM25 FTS5 shadow N3 via @horsecoder/flow."""

import argparse
from collections import Counter
from contextlib import closing
import getpass
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from threading import RLock, Thread
from time import monotonic

import sqlglot

from bird_dev_batch import handler_for
from bird_dev2024_ceiling import DB_ROOT, TIMEOUT, execute, read_only
from bird_dev2024_n1_experiment import AUDIT, MODEL, input_schema, load_questions
from bird_dev2024_n2_replay import snapshot, sqlite_hash
from bird_dev2024_regression_replay import N4_PROMPT
from bird_dev2024_thinking_all import BUDGETS_ALL, generate
from bird_dev2024_thinking_all_ex import points
from bird_dev2024_thinking_control import THINKING
from n3_query_memory_ast import evaluate_sql_evidence
from n3_query_memory_runtime import extract_authoritative_facts, retrieve_n3_memory
from n3_query_memory_store import (
    DEFAULT_AUDIT_DB,
    DEFAULT_AUDIT_REFS_PATH,
    DEFAULT_DB_VERSION,
    DEFAULT_RULES_PATH,
    DEFAULT_RUNTIME_DB,
    collect_post_run_review_events,
    publish_release,
    utc_now,
    validate_release_id,
)
from n4_binding_guard import evidence_packet, inspect_candidate, parse_model_sql
from n4_recovery_checks import validate_memory
from sqlite_scoring import run_readonly


ROOT = Path(__file__).resolve().parents[3]
BASELINE_TRACE = AUDIT / "bird_dev2024_schema_memory_off_workflow_1534_repaired.json"
HISTORICAL_DIRECT_TRACE = AUDIT / "bird_dev2024_thinking_direct_1534.events.jsonl"
DEFAULT_RELEASE_ID = "n3-qm-shadow-2026-r2"
DEFAULT_TRACE_PATH = Path(__file__).resolve().parent / "generated" / "n3_query_memory_10case_trace.json"
DEFAULT_PLATFORM_REPORT = (
    ROOT / "RSI" / "rsi-data-platform" / "public" / "query-memory-lab" / "report.json"
)

COHORT_10 = (
    "D24-0004",
    "D24-0333",
    "D24-0366",
    "D24-0440",
    "D24-0048",
    "D24-1475",
    "D24-0868",
    "D24-1068",
    "D24-0204",
    "D24-0708",
)
ARMS = ("legacy_n3", "bm25_n3")
STAGES = ("N1", "N2", "N3", "N4", "N5", "N6")
BUNDLE_VERSION = "rsi.n3-query-memory.dev-replay.v2"

# Single shared N4 prompt template used identically by BOTH legacy_n3 and bm25_n3.
SHARED_N4_PROMPT = N4_PROMPT + (
    " Treat n3_authoritative_facts as verified database facts. "
    "Treat n3_advisory_guidance as domain experience guidance: follow it when applicable to this question "
    "and ignore any entry whose exception matches this question. "
    "Do not add unrequested output columns."
)

# Deterministic N2 fact rules that already live in shared n3_authoritative_facts.
DETERMINISTIC_LEGACY_RULE_IDS = frozenset({
    "N2_STORED_ALIAS",
    "N2_CALENDAR_DAY",
    "N2_MISSING_VALUE_OBSERVATIONS",
    "N2_CASE_VARIANT_UNIQUE",
})


def normalize_legacy_advisory_guidance(legacy_n3):
    """Map legacy N3 experience records into the exact same advisory card schema as bm25_n3."""
    cards = []
    for item in legacy_n3.get("active_rules", []):
        rule_id = item.get("rule_id")
        if not rule_id or rule_id in DETERMINISTIC_LEGACY_RULE_IDS:
            continue
        cards.append({
            "entry_id": rule_id,
            "version": "legacy",
            "guidance": item.get("guidance") or json.dumps(item, ensure_ascii=False),
            "exceptions": [],
        })
    for item in legacy_n3.get("activated_recovery_rules", []):
        rule_id = item.get("id")
        if not rule_id or rule_id in DETERMINISTIC_LEGACY_RULE_IDS:
            continue
        cards.append({
            "entry_id": rule_id,
            "version": "legacy",
            "guidance": item.get("guidance") or "",
            "exceptions": [],
        })
    return cards


def normalize_bm25_advisory_guidance(bm25_n3):
    """Map BM25 N3 advisory_guidance into the exact same advisory card schema as legacy_n3."""
    return [
        {
            "entry_id": item["entry_id"],
            "version": item["version"],
            "guidance": item["guidance_text"],
            "exceptions": item.get("exceptions", []),
        }
        for item in bm25_n3.get("advisory_guidance", [])
    ]


def build_n4_request(q, schema, n1_plan, n2_packet, n3_record):
    """Construct the exact N4 request payload shared identically across both arms.

    Only grounding['n3_advisory_guidance'] varies between legacy_n3 and bm25_n3.
    """
    return {
        "prompt": SHARED_N4_PROMPT,
        "question": q,
        "schema": schema,
        "grounding": {
            "n1_proposed_bindings": n1_plan,
            "n2_binding_evidence": n2_packet,
            "n3_authoritative_facts": n3_record.get("authoritative_facts", []),
            "n3_advisory_guidance": n3_record.get("normalized_advisory_guidance", []),
        },
    }


class PairedQueryMemoryReplay:
    """Runs legacy_n3 vs bm25_n3 over identical frozen N1/N2, shared N4 prompt/facts/gate via @horsecoder/flow."""

    def __init__(
        self,
        key,
        output_path,
        *,
        baseline_path=BASELINE_TRACE,
        runtime_db=DEFAULT_RUNTIME_DB,
        release_id=DEFAULT_RELEASE_ID,
        db_version=DEFAULT_DB_VERSION,
        enable_legacy_ast_gate=False,
    ):
        validate_release_id(release_id)
        self.key = key
        self.output = Path(output_path)
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.journal = self.output.with_suffix(".events.jsonl")
        self.runtime_db = Path(runtime_db)
        self.release_id = release_id
        self.db_version = db_version
        self.enable_legacy_ast_gate = enable_legacy_ast_gate
        self.lock = RLock()
        self.arms = ARMS
        self._shared_n2_packets = {}
        self._shared_facts = {}

        all_questions = load_questions()
        self.questions = {
            cid: {
                "book_id": cid,
                "db_id": all_questions[cid]["db_id"],
                "question": all_questions[cid]["question"],
                "evidence": all_questions[cid].get("evidence") or "",
                "difficulty": all_questions[cid].get("difficulty"),
            }
            for cid in COHORT_10
        }

        baseline_data = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
        self.baseline_cases = {}
        for cid in COHORT_10:
            if cid not in baseline_data["cases"]:
                raise ValueError(f"Case {cid} missing from baseline trace {baseline_path}")
            self.baseline_cases[cid] = baseline_data["cases"][cid]["M1"]

        db_ids = sorted({row["db_id"] for row in self.questions.values()})
        self.schemas = {db_id: input_schema(db_id) for db_id in db_ids}
        self.snapshots = {db_id: snapshot(db_id) for db_id in db_ids}

        self.state = {
            "model": MODEL,
            "bundle_version": BUNDLE_VERSION,
            "engine": "@horsecoder/flow",
            "arms": list(self.arms),
            "cohort": list(COHORT_10),
            "release_id": release_id,
            "db_version": db_version,
            "baseline_source": Path(baseline_path).name,
            "thinking_settings": THINKING,
            "generation_budgets": list(BUDGETS_ALL),
            "n4_max_attempts": 2,
            "comparison_mode": (
                "legacy_arm_with_scoped_ast_gate" if enable_legacy_ast_gate else "shared_general_ast_gate"
            ),
            "legacy_scoped_ast_gate_enabled": enable_legacy_ast_gate,
            "reflection": False,
            "feedback_loop_enabled": False,
            "created_at": utc_now(),
            "cases": {
                cid: {
                    "book_id": cid,
                    "db_id": self.questions[cid]["db_id"],
                    "question": self.questions[cid]["question"],
                    "evidence": self.questions[cid]["evidence"],
                    "legacy_n3": {},
                    "bm25_n3": {},
                }
                for cid in COHORT_10
            },
        }
        self.save()

    def save(self, book=None, arm=None, stage=None):
        if book is not None:
            with self.journal.open("a", encoding="utf-8") as stream:
                event = {"book": book, "arm": arm, "stage": stage, "value": self.state["cases"][book][arm][stage]}
                stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
            return
        tmp = self.output.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        tmp.replace(self.output)

    def execute(self, book, arm, stage):
        q = self.questions[book]
        with self.lock:
            record = self.state["cases"][book][arm]
            if stage in record:
                return record[stage]
            if stage != "N1" and any(v.get("status") in ("failed", "skipped") for v in record.values()):
                reason = "UPSTREAM_STAGE_FAILED"
                if record.get("N1", {}).get("status") == "failed":
                    reason = "UPSTREAM_N1_FAILED"
                elif record.get("N4", {}).get("status") == "failed":
                    reason = "UPSTREAM_N4_FAILED"
                elif record.get("N5", {}).get("status") == "failed":
                    reason = "UPSTREAM_N5_FAILED"
                record[stage] = {"status": "skipped", "reason": reason}
                self.save(book, arm, stage)
                return record[stage]
            record[stage] = {"status": "running"}
            self.save(book, arm, stage)

        started = monotonic()
        try:
            result = getattr(self, f"_{stage.lower()}")(q, arm, record)
            result.setdefault("status", "done")
        except Exception as exc:
            result = {"status": "failed", "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        result["elapsed_ms"] = round((monotonic() - started) * 1000)
        with self.lock:
            record[stage] = result
            self.save(book, arm, stage)
        return result

    def _n1(self, q, arm, record):
        base_n1 = dict(self.baseline_cases[q["book_id"]]["N1"])
        return {**base_n1, "copied_verbatim_from_baseline": True}

    def _n2(self, q, arm, record):
        base_n2 = dict(self.baseline_cases[q["book_id"]]["N2"])
        # Existing internal consistency check against local SQLite & frozen N1.
        _, fingerprint, _, _ = self.snapshots[q["db_id"]]
        if base_n2.get("status") == "done":
            if base_n2.get("snapshot_sha256") != fingerprint:
                raise ValueError(f"Local SQLite database differs from frozen baseline N2 for {q['book_id']}")
            if base_n2.get("n1_sha256") != record["N1"].get("n1_sha256"):
                raise ValueError(f"Frozen N2 is not bound to frozen N1 for {q['book_id']}")
        return {**base_n2, "copied_verbatim_from_baseline": True}

    def _shared_packet_and_facts(self, q, record):
        """Compute N2 packet and deterministic authoritative_facts ONCE per case; cache even when empty."""
        case_id = q["book_id"]
        with self.lock:
            if case_id in self._shared_facts:
                return self._shared_n2_packets[case_id], self._shared_facts[case_id]
        path, _, _, _ = self.snapshots[q["db_id"]]
        packet = evidence_packet(record["N1"]["plan"], record["N2"])
        facts = extract_authoritative_facts(
            q["db_id"], packet, db_path=path, db_version=self.db_version,
        )
        with self.lock:
            if case_id not in self._shared_facts:
                self._shared_n2_packets[case_id] = packet
                self._shared_facts[case_id] = facts
            return self._shared_n2_packets[case_id], self._shared_facts[case_id]

    def _n3(self, q, arm, record):
        path, _, _, _ = self.snapshots[q["db_id"]]
        packet, shared_facts = self._shared_packet_and_facts(q, record)
        if arm == "legacy_n3":
            base_n3 = dict(self.baseline_cases[q["book_id"]]["N3"])
            return {
                **base_n3,
                "arm": "legacy_n3",
                "db_version": self.db_version,
                "copied_verbatim_from_baseline": True,
                "authoritative_facts": list(shared_facts),
                "normalized_advisory_guidance": normalize_legacy_advisory_guidance(base_n3),
                "legacy_scoped_ast_gate_active": (
                    self.enable_legacy_ast_gate and bool(base_n3.get("activated_recovery_rules"))
                ),
            }
        result = retrieve_n3_memory(
            runtime_db=self.runtime_db,
            db_id=q["db_id"],
            question=q["question"],
            evidence_text=q["evidence"],
            n1_plan=record["N1"]["plan"],
            n2_packet=packet,
            precomputed_authoritative_facts=shared_facts,
            release_id_pin=self.release_id,
            allow_shadow=True,
            db_path=path,
            db_version=self.db_version,
        )
        result["normalized_advisory_guidance"] = normalize_bm25_advisory_guidance(result)
        return result

    def _n4(self, q, arm, record):
        n1 = record["N1"]["plan"]
        n3 = record["N3"]  # Reused across N4 retry attempts; N3 is never re-queried
        packet, _ = self._shared_packet_and_facts(q, record)
        _, _, exact, keys = self.snapshots[q["db_id"]]
        catalog = {
            table.casefold(): {col.casefold(): kind for col, kind in cols.items()}
            for table, cols in exact.items()
        }

        # Identical prompt template, identical grounding keys, and identical cached deterministic facts for BOTH arms.
        # Only n3_advisory_guidance varies between legacy_n3 and bm25_n3.
        req = build_n4_request(q, self.schemas[q["db_id"]], n1, packet, n3)
        prompt = req["prompt"]
        grounding = req["grounding"]
        legacy_recovery_rules = (
            n3.get("activated_recovery_rules", [])
            if arm == "legacy_n3" and self.enable_legacy_ast_gate
            else []
        )

        attempts = []
        for attempt in range(2):
            response = generate(self.key, prompt, req["question"], req["schema"], grounding)
            entry = {
                "attempt": attempt + 1,
                "model_status": response["status"],
                "finish_reason": response.get("finish_reason"),
                "usage": response.get("usage"),
                "generation_attempts": response.get("generation_attempts"),
            }
            if "reported_model" in response:
                entry["reported_model"] = response["reported_model"]
            attempts.append(entry)
            if response["status"] != "response" or response.get("finish_reason") != "stop":
                return {"status": "failed", "error": "N4_RESPONSE_INCOMPLETE", "attempts": attempts}
            try:
                candidate = parse_model_sql(response["content"])
                entry.update(candidate)
                findings = inspect_candidate(
                    candidate["sql"], candidate["outputs"], q["question"], n1, packet, catalog, keys,
                )
                if legacy_recovery_rules:
                    findings.extend(validate_memory(candidate["sql"], catalog, legacy_recovery_rules))
            except (ValueError, sqlglot.errors.SqlglotError) as exc:
                entry["raw_output"] = response["content"]
                findings = [{"code": "OUTPUT_OR_SQL_INVALID", "severity": "hard", "detail": str(exc)[:220]}]
            entry["findings"] = findings
            if not any(chk["severity"] == "hard" for chk in findings):
                return {
                    "sql": candidate["sql"],
                    "outputs": candidate["outputs"],
                    "findings": findings,
                    "attempts": attempts,
                    "n3_reused_on_retry": len(attempts) > 1,
                    "legacy_scoped_ast_gate_applied": bool(legacy_recovery_rules),
                }
            grounding = {**grounding, "previous_candidate": entry.get("sql"), "ast_feedback": findings}

        return {
            "status": "failed",
            "error": "N4_AST_REJECTED",
            "attempts": attempts,
            "n3_reused_on_retry": len(attempts) > 1,
        }

    def _n5(self, q, arm, record):
        path, _, catalog, _ = self.snapshots[q["db_id"]]
        result = run_readonly(path, record["N4"]["sql"], tables=catalog, columns=catalog)
        if result["status"] != "ok":
            return {**result, "status": "failed", "execution_status": result["status"], "error": result["code"]}
        return {**result, "status": "done"}

    def _n6(self, q, arm, record):
        return {
            "outcome": "delivered",
            "row_count": len(record["N5"].get("rows", [])),
            "columns": record["N5"].get("columns", []),
        }

    def progress(self):
        with self.lock:
            rows = []
            for case in self.state["cases"].values():
                row = {"book_id": case["book_id"], "db_id": case["db_id"], "question": case["question"]}
                for arm in self.arms:
                    chain = case[arm]
                    row[arm] = {
                        "stages": {s: p["status"] for s, p in chain.items()},
                        "outcome": chain.get("N6", {}).get("outcome"),
                        "error": next((p.get("error") for p in chain.values() if p["status"] == "failed"), None),
                    }
                rows.append(row)
            return {
                "model": self.state["model"],
                "bundle_version": self.state["bundle_version"],
                "arms": list(self.arms),
                "cases": rows,
            }


def run_paired_flow(batch, workers, *, stage_timeout_ms=None):
    """Execute the fixed N1->N6 graph via @horsecoder/flow Node driver."""
    driver = Path(__file__).with_name("n3_query_memory_flow.cjs").resolve()
    with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(batch)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {
                **os.environ,
                "RSI_BATCH_PORT": str(server.server_port),
                "RSI_BATCH_WORKERS": str(workers),
            }
            if stage_timeout_ms is not None:
                env["RSI_BATCH_STAGE_TIMEOUT_MS"] = str(stage_timeout_ms)
            subprocess.run(["node", str(driver)], env=env, check=True)
        finally:
            server.shutdown()
            thread.join()


def _load_historical_direct(direct_path):
    if not direct_path or not Path(direct_path).is_file():
        return {}
    out = {}
    with Path(direct_path).open(encoding="utf-8") as stream:
        for idx, line in enumerate(stream):
            row = json.loads(line)
            if idx == 0 and "case_id" not in row:
                continue
            cid = row.get("case_id")
            if cid in COHORT_10:
                out[cid] = row
    return out


def _preview_rows(rows, limit=5):
    if rows is None:
        return None
    ordered = sorted(rows, key=lambda r: tuple("" if v is None else str(v) for v in r))
    return [list(r) for r in ordered[:limit]]


def build_scored_report(
    trace_path,
    *,
    historical_direct_path=HISTORICAL_DIRECT_TRACE,
    platform_report_path=None,
):
    """Score both arms on the exact BIRD SQLite set EX metric and assemble the full evidence chain."""
    trace = json.loads(Path(trace_path).read_text(encoding="utf-8"))
    questions = load_questions()
    historical_direct = _load_historical_direct(historical_direct_path)

    cases_report = {}
    summary = Counter()
    transitions = Counter()

    for cid in COHORT_10:
        q = questions[cid]
        db_id = q["db_id"]
        _, _, exact_catalog, _ = snapshot(db_id)
        case_trace = trace["cases"][cid]
        legacy_chain = case_trace["legacy_n3"]
        bm25_chain = case_trace["bm25_n3"]

        n1_node = legacy_chain.get("N1", {})
        n2_node = legacy_chain.get("N2", {})
        n1_failed = n1_node.get("status") != "done"

        # Local read-only SQLite EX scoring (Gold stays strictly in this local scoring step)
        uri = (DB_ROOT / db_id / f"{db_id}.sqlite").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
            read_only(conn)
            gold_rows, gold_error, gold_seconds = execute(conn, q["SQL"], TIMEOUT)

            arm_payloads = {}
            for arm_name, chain in (("legacy_n3", legacy_chain), ("bm25_n3", bm25_chain)):
                n4 = chain.get("N4", {})
                n5 = chain.get("N5", {})
                sql = n4.get("sql") if n4.get("status") == "done" else None
                if sql:
                    rows, exec_error, exec_seconds = execute(conn, sql, TIMEOUT)
                    ex = points(rows, gold_rows, gold_seconds, exec_seconds)
                    distinct_count = len(rows) if rows is not None else None
                    preview = _preview_rows(rows)
                else:
                    exec_error = n4.get("error") or n1_node.get("error") or "NO_SQL_GENERATED"
                    exec_seconds = 0.0
                    ex = 0
                    distinct_count = None
                    preview = None

                arm_payloads[arm_name] = {
                    "stages": {s: chain.get(s, {}).get("status", "missing") for s in STAGES},
                    "n3": chain.get("N3", {}),
                    "sql": sql,
                    "outputs": n4.get("outputs", []),
                    "n4_status": n4.get("status"),
                    "n4_error": n4.get("error"),
                    "n4_attempts": len(n4.get("attempts", [])),
                    "n4_findings": n4.get("findings", []),
                    "legacy_scoped_ast_gate_applied": bool(n4.get("legacy_scoped_ast_gate_applied")),
                    "execution": {
                        "n5_status": n5.get("status"),
                        "n5_error": n5.get("error"),
                        "error": exec_error,
                        "seconds": round(exec_seconds, 4),
                        "distinct_tuple_count": distinct_count,
                        "sample_rows": preview,
                    },
                    "scoring": {
                        "ex": ex,
                        "gold_error": gold_error,
                        "gold_seconds": round(gold_seconds, 4),
                        "gold_distinct_tuple_count": len(gold_rows) if gold_rows is not None else None,
                    },
                }

            hist_direct_info = None
            if cid in historical_direct and historical_direct[cid].get("status") == "done":
                d_sql = historical_direct[cid]["sql"]
                d_rows, d_err, d_sec = execute(conn, d_sql, TIMEOUT)
                hist_direct_info = {
                    "source": "historical_direct_1534_reference_only",
                    "sql": d_sql,
                    "ex": points(d_rows, gold_rows, gold_seconds, d_sec),
                    "execution_error": d_err,
                    "seconds": round(d_sec, 4),
                    "distinct_tuple_count": len(d_rows) if d_rows is not None else None,
                }

        applicable_rules = bm25_chain.get("N3", {}).get("advisory_guidance", [])
        ast_evidence = evaluate_sql_evidence(
            arm_payloads["bm25_n3"]["sql"],
            exact_catalog,
            applicable_rules,
            control_sql=arm_payloads["legacy_n3"]["sql"],
            question=q["question"],
            evidence_text=q.get("evidence") or "",
        )
        arm_payloads["bm25_n3"]["ast_evidence"] = ast_evidence

        attribution_notes = []
        if cid == "D24-0868":
            f1_check = next(
                (item for item in ast_evidence["per_rule"] if item.get("guard_id") == "f1_named_event_scope_v1"),
                None,
            )
            attribution_notes.append({
                "case_id": "D24-0868",
                "event_rule_conformant": f1_check.get("ast_conformant") if f1_check else None,
                "event_rule_decision_changed": f1_check.get("target_decision_changed") if f1_check else None,
                "output_column_diff": ast_evidence["output_projection_diff"],
                "explanation": (
                    "赛事名规则 (races.name) 仅约束事件绑定，不涵盖输出列选择；"
                    "顶层 SELECT 输出列变化已在 output_projection_diff 单独列明，不计入赛事规则收益。"
                ),
            })
        elif cid == "D24-1475":
            dcs_check = next(
                (item for item in ast_evidence["per_rule"] if item.get("guard_id") == "dcs_annual_customer_threshold_v2"),
                None,
            )
            attribution_notes.append({
                "case_id": "D24-1475",
                "annual_threshold_verdict": dcs_check.get("verdict") if dcs_check else None,
                "structural_conformant": dcs_check.get("structural_conformant") if dcs_check else None,
                "target_spec_match": dcs_check.get("target_spec_match") if dcs_check else None,
                "pattern_matched": (dcs_check or {}).get("details", {}).get("pattern_matched"),
                "target_decision_changed": dcs_check.get("target_decision_changed") if dcs_check else None,
            })

        l_ex = arm_payloads["legacy_n3"]["scoring"]["ex"]
        b_ex = arm_payloads["bm25_n3"]["scoring"]["ex"]
        summary["denominator"] += 1
        summary["n1_failed"] += int(n1_failed)
        summary["legacy_n3_ex"] += l_ex
        summary["bm25_n3_ex"] += b_ex
        summary["legacy_n3_has_sql"] += int(bool(arm_payloads["legacy_n3"]["sql"]))
        summary["bm25_n3_has_sql"] += int(bool(arm_payloads["bm25_n3"]["sql"]))
        summary["legacy_n3_delivered"] += int(legacy_chain.get("N6", {}).get("status") == "done")
        summary["bm25_n3_delivered"] += int(bm25_chain.get("N6", {}).get("status") == "done")
        summary["legacy_scoped_ast_gate_cases"] += int(arm_payloads["legacy_n3"]["legacy_scoped_ast_gate_applied"])
        summary["bm25_recalled_cases"] += int(bool(bm25_chain.get("N3", {}).get("recalled_candidates")))
        summary["bm25_applicable_cases"] += int(bool(applicable_rules))
        if hist_direct_info is not None:
            summary["historical_direct_ex"] += hist_direct_info["ex"]
            summary["historical_direct_available"] += 1
        transitions[f"{l_ex}_to_{b_ex}"] += 1

        cases_report[cid] = {
            "case_id": cid,
            "db_id": db_id,
            "db_version": trace.get("db_version", DEFAULT_DB_VERSION),
            "difficulty": q.get("difficulty"),
            "question": q["question"],
            "evidence_text": q.get("evidence") or "",
            "gold_reference": {
                "sql": q["SQL"],
                "sample_rows": _preview_rows(gold_rows),
                "distinct_tuple_count": len(gold_rows) if gold_rows is not None else None,
                "error": gold_error,
                "review_status": "pending" if cid == "D24-1068" else None,
            },
            "upstream": {
                "n1_status": n1_node.get("status"),
                "n1_error": n1_node.get("error") or n1_node.get("reason"),
                "n1_issues": n1_node.get("issues"),
                "n2_status": n2_node.get("status"),
                "n2_pending": (n1_node.get("plan") or {}).get("pending", []),
                "n2_notices": n2_node.get("notices", []),
            },
            "arms": arm_payloads,
            "attribution_notes": attribution_notes,
            "historical_direct_reference": hist_direct_info,
        }

    comparison_mode = trace.get("comparison_mode", "shared_general_ast_gate")
    comparison_scope_note = (
        "主配对模式：两组共用同一 N4 提示模板、同一确定性事实通道（不计入经验收益）、同一通用 AST 硬门禁与重试策略，"
        "仅替换同一格式下的 N3 经验内容。"
        if comparison_mode == "shared_general_ast_gate"
        else "启用旧规则专属 AST 门禁选项：旧 N3 臂额外执行旧规则专属 AST 硬门禁，已在各题 legacy_scoped_ast_gate_applied 单列标注。"
    )

    report = {
        "report_version": "n3.query-memory-lab.report.v2",
        "generated_at": utc_now(),
        "dev_replay_disclaimer": (
            "本批 10 题均来自 BIRD Dev 2024 开发集并已用于规则设计与归因分析，"
            "本次报告仅作离线开发回放与机制核验，严禁作为线上正式发布依据。"
        ),
        "comparison_scope_note": comparison_scope_note,
        "experiment": {
            "model": trace["model"],
            "bundle_version": trace["bundle_version"],
            "release_id": trace["release_id"],
            "db_version": trace.get("db_version", DEFAULT_DB_VERSION),
            "baseline_source": trace.get("baseline_source", BASELINE_TRACE.name),
            "comparison_mode": comparison_mode,
            "thinking_settings": trace["thinking_settings"],
            "generation_budgets": trace["generation_budgets"],
            "n4_max_attempts": trace["n4_max_attempts"],
            "legacy_scoped_ast_gate_enabled": bool(trace.get("legacy_scoped_ast_gate_enabled")),
            "metric": "BIRD SQLite exact set EX",
            "timeout_seconds": TIMEOUT,
            "cohort_size": len(COHORT_10),
        },
        "summary": dict(summary),
        "transitions_legacy_to_bm25": dict(transitions),
        "cases": cases_report,
    }
    report["post_run_review_events"] = collect_post_run_review_events(report)

    if platform_report_path:
        dest = Path(platform_report_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, default=DEFAULT_TRACE_PATH)
    parser.add_argument("--report", type=Path, default=DEFAULT_PLATFORM_REPORT)
    parser.add_argument("--runtime-db", type=Path, default=DEFAULT_RUNTIME_DB)
    parser.add_argument("--audit-db", type=Path, default=DEFAULT_AUDIT_DB)
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES_PATH)
    parser.add_argument("--audit-refs", type=Path, default=DEFAULT_AUDIT_REFS_PATH)
    parser.add_argument("--release-id", default=DEFAULT_RELEASE_ID)
    parser.add_argument("--db-version", default=DEFAULT_DB_VERSION)
    parser.add_argument("--baseline", type=Path, default=BASELINE_TRACE)
    parser.add_argument("--historical-direct", type=Path, default=HISTORICAL_DIRECT_TRACE)
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 17))
    parser.add_argument(
        "--enable-legacy-ast-gate",
        action="store_true",
        help="Optional ablation: also enforce legacy scoped AST gate on legacy_n3 arm (off by default).",
    )
    parser.add_argument("--build-shadow-release", action="store_true")
    parser.add_argument("--score-only", action="store_true")
    args = parser.parse_args()

    if args.build_shadow_release or (not args.score_only and not args.runtime_db.exists()):
        published = publish_release(
            args.rules,
            args.runtime_db,
            args.release_id,
            channel="shadow_only",
            audit_refs_path=args.audit_refs,
            audit_db=args.audit_db,
            notes="Offline shadow release for 10-case dev replay R2",
        )
        print("Published shadow release:", json.dumps(published, ensure_ascii=False))

    if not args.score_only:
        if args.trace.exists() or args.trace.with_suffix(".events.jsonl").exists():
            parser.error("Choose a new --trace path or remove existing trace artifacts.")
        key = os.environ.get("THINGO_API_KEY", "").strip() or getpass.getpass("Thingo API key: ").strip()
        if not key:
            parser.error("API key is required unless --score-only is set.")
        batch = PairedQueryMemoryReplay(
            key,
            args.trace,
            baseline_path=args.baseline,
            runtime_db=args.runtime_db,
            release_id=args.release_id,
            db_version=args.db_version,
            enable_legacy_ast_gate=args.enable_legacy_ast_gate,
        )
        run_paired_flow(batch, args.workers, stage_timeout_ms=600000)
        if any(sqlite_hash(path) != fp for path, fp, _, _ in batch.snapshots.values()):
            raise ValueError("A SQLite snapshot changed during paired replay.")

    report = build_scored_report(
        args.trace,
        historical_direct_path=args.historical_direct,
        platform_report_path=args.report,
    )
    print(json.dumps({
        "summary": report["summary"],
        "transitions_legacy_to_bm25": report["transitions_legacy_to_bm25"],
        "comparison_mode": report["experiment"]["comparison_mode"],
        "review_events": len(report["post_run_review_events"]),
        "report_path": str(args.report),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
