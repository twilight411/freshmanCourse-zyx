"""Paired single-candidate N0 experiment replay: no_n0 vs with_n0 (both re-running N1/N2 fresh)."""

import argparse
from collections import Counter
from contextlib import closing
import getpass
import hashlib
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
from bird_dev2024_n1_compare import parse_new
from bird_dev2024_n1_experiment import AUDIT, MODEL, input_schema, load_questions
from bird_dev2024_n2_replay import snapshot, sqlite_hash
from bird_dev2024_thinking_all import BUDGETS_ALL, generate
from bird_dev2024_thinking_all_ex import points
from bird_dev2024_thinking_control import THINKING
from n0_intent_guard import extract_deterministic_constraints, validate_n0_intent
from n2_binding_probe import probe_plan
from n3_query_memory_ast import evaluate_sql_evidence
from n3_query_memory_replay import (
    COHORT_10,
    HISTORICAL_DIRECT_TRACE,
    SHARED_N4_PROMPT,
    _load_historical_direct,
    _preview_rows,
    normalize_bm25_advisory_guidance,
)
from n3_query_memory_runtime import extract_authoritative_facts, retrieve_n3_memory
from n3_query_memory_store import (
    DEFAULT_AUDIT_DB,
    DEFAULT_AUDIT_REFS_PATH,
    DEFAULT_DB_VERSION,
    DEFAULT_RULES_PATH,
    publish_release,
    utc_now,
    validate_release_id,
)
from n4_binding_guard import evidence_packet, inspect_candidate, parse_model_sql
from sqlite_scoring import run_readonly


ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RELEASE_ID = "n3-qm-shadow-2026-r3"
DEFAULT_TRACE_PATH = Path(__file__).resolve().parent / "generated" / "n0_experiment_10case_trace.json"
DEFAULT_RUNTIME_DB = DEFAULT_TRACE_PATH.parent / "n3_query_memory_r3_runtime.sqlite"
DEFAULT_PLATFORM_REPORT = (
    ROOT / "RSI" / "rsi-data-platform" / "public" / "query-memory-lab" / "n0-report.json"
)
N0_GRAPH_PATH = ROOT / "RSI" / "rsi-data-platform" / "src" / "flows" / "n0_experiment_graph.json"
N0_PROMPT_PATH = AUDIT / "N0-Intent-Extraction-v1.prompt.txt"
N1_PROMPT_PATH = AUDIT / "N1-Schema-Linking-v3.prompt.txt"

ARMS = ("no_n0", "with_n0")
STAGES = ("N0", "N1", "N2", "N3", "N4", "N5", "N6")
BUNDLE_VERSION = "rsi.n0-intent-experiment.dev-replay.v1"

# Minimal N1 addendum appended ONLY when N0 intent is supplied; N1 core prompt body remains identical.
N1_N0_ADDENDUM = (
    "\n\nWhen n0_intent is provided, keep the exact 5 top-level arrays "
    "(tables, columns, filters, joins, pending) with no extra top-level keys. "
    "Per-array optional trace rules: "
    "(1) tables items use ONLY table and optional boolean alternative—never add req_ids, interp_id, or binding_basis to tables. "
    "(2) columns, filters, and joins keep their original fields and optional boolean alternative, and may optionally add "
    "non-empty req_ids (list of strings), a single string interp_id, and binding_basis "
    "(explicit_request, evidence_hint, schema_bridge, or alternative_interp). "
    "(3) pending items use kind and a short string target, plus optional req_ids, interp_id, and binding_basis only; "
    "never add alternative, ambiguity_id, amb_id, competing_interp_ids, description, or other undeclared keys, "
    "and never copy whole N0 objects into pending. "
    "Copy every req_ids value and interp_id verbatim from n0_intent (never invent IDs or emit an empty req_ids array). "
    "Bind every explicit N0 requirement and continue to map all outputs and filters explicitly stated in question—"
    "do not omit explicit question requirements even if n0_intent missed them; treat question_evidence as a hint to "
    "interpret question and put conflicts or uncertainties in pending as above—while keeping roles "
    "distinct: assign select only to explicitly requested outputs, not filter-only, join-only, or extra context columns. "
    "For unresolved N0 ambiguities, keep them in pending with a short target describing the unconfirmed scope "
    "(including known table.column when helpful) linked via req_ids; full N0 alternatives remain preserved upstream, "
    "so do not turn a competing interpretation into a confirmed filter or constraint. "
    "Fictional valid trace illustration (example IDs are illustrative only; copy real IDs only from n0_intent): "
    '{"tables":[{"table":"Items"}],'
    '"columns":[{"table":"Items","column":"title","roles":["select"],"req_ids":["out_1"],"interp_id":"interp_1","binding_basis":"explicit_request"},'
    '{"table":"Items","column":"region","roles":["filter"],"req_ids":["flt_1"],"binding_basis":"explicit_request"}],'
    '"filters":[{"table":"Items","column":"region","operator":"eq","values":["North"],"req_ids":["flt_1"],"binding_basis":"explicit_request"}],'
    '"joins":[],'
    '"pending":[{"kind":"ambiguous_binding","target":"scope of Items.region across branches","req_ids":["flt_1"],"interp_id":"interp_1","binding_basis":"alternative_interp"}]}'
)

N4_N0_ADDENDUM = (
    " Treat n0_verified_constraints as explicit question/evidence requirements verified against the raw text; "
    "honor them over N1 draft bindings or generic advisory defaults. "
    "Treat n0_intent as structured intent and working hypothesis, preserving unresolved ambiguities."
)


def detect_verified_target_binding_diagnostics(n2_packet, n3_record):
    """Record diagnostic facts when N3 holds a cross-column rebind pending while N2 already verified the target."""
    diagnostics = []
    filters = (n2_packet or {}).get("filters", [])
    for dec in (n3_record or {}).get("decisions", []):
        target = dec.get("verifiable_target") or {}
        if target.get("target_kind") != "cross_column_rebind" or dec.get("decision") != "pending":
            continue
        target_col = str(target.get("target_column") or "").casefold()
        if not target_col:
            continue
        for flt in filters:
            binding = flt.get("binding") or {}
            if binding.get("alternative"):
                continue
            ref = f"{binding.get('table', '')}.{binding.get('column', '')}".casefold()
            if ref != target_col:
                continue
            if flt.get("status") in {"observed", "value_verified"} and any(
                (vc.get("exact_count") or 0) > 0 for vc in flt.get("value_checks", [])
            ):
                diagnostics.append({
                    "kind": "verified_target_binding_preserved",
                    "entry_id": dec.get("entry_id"),
                    "target_column": target_col,
                    "n2_status": flt.get("status"),
                    "counts_as_n0_or_bm25_fix": False,
                })
                break
    return diagnostics


def build_n0_n4_request(q, schema, n1_plan, n2_packet, n3_record, *, n0_record=None):
    """Build N4 request with strictly separated channels: N0 constraints, N2 facts, N3 advisory."""
    grounding = {
        "n1_proposed_bindings": n1_plan,
        "n2_binding_evidence": n2_packet,
        "n3_authoritative_facts": n3_record.get("authoritative_facts", []),
        "n3_advisory_guidance": n3_record.get("normalized_advisory_guidance", []),
    }
    prompt = SHARED_N4_PROMPT
    if n0_record is not None:
        prompt = SHARED_N4_PROMPT + N4_N0_ADDENDUM
        grounding["n0_intent"] = n0_record.get("intent")
        grounding["n0_verified_constraints"] = n0_record.get("deterministic_constraints", {})
    return {
        "prompt": prompt,
        "question": q,
        "schema": schema,
        "grounding": grounding,
    }


class PairedN0ExperimentReplay:
    """Runs no_n0 vs with_n0 with fresh N1/N2 on both arms, isolated per (case_id, arm)."""

    def __init__(
        self,
        key,
        output_path,
        *,
        cohort=COHORT_10,
        runtime_db=DEFAULT_RUNTIME_DB,
        release_id=DEFAULT_RELEASE_ID,
        db_version=DEFAULT_DB_VERSION,
        generate_fn=generate,
    ):
        validate_release_id(release_id)
        self.key = key
        self.output = Path(output_path)
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.journal = self.output.with_suffix(".events.jsonl")
        self.runtime_db = Path(runtime_db)
        self.release_id = release_id
        self.db_version = db_version
        self.generate_fn = generate_fn
        self.lock = RLock()
        self.arms = ARMS
        self.stages = STAGES
        # Strictly isolated per (case_id, arm) so fresh N1/N2 runs never bleed across arms.
        self._n2_packets = {}
        self._facts = {}

        self.n0_prompt = N0_PROMPT_PATH.read_text(encoding="utf-8-sig").strip()
        self.n1_prompt = N1_PROMPT_PATH.read_text(encoding="utf-8-sig").strip()

        all_questions = load_questions()
        self.cohort = tuple(cohort)
        self.questions = {
            cid: {
                "book_id": cid,
                "db_id": all_questions[cid]["db_id"],
                "question": all_questions[cid]["question"],
                "evidence": all_questions[cid].get("evidence") or "",
                "difficulty": all_questions[cid].get("difficulty"),
            }
            for cid in self.cohort
        }

        db_ids = sorted({row["db_id"] for row in self.questions.values()})
        self.schemas = {db_id: input_schema(db_id) for db_id in db_ids}
        self.snapshots = {db_id: snapshot(db_id) for db_id in db_ids}

        self.state = {
            "model": MODEL,
            "bundle_version": BUNDLE_VERSION,
            "engine": "@horsecoder/flow",
            "arms": list(self.arms),
            "stages": list(self.stages),
            "cohort": list(self.cohort),
            "release_id": release_id,
            "db_version": db_version,
            "n0_prompt": N0_PROMPT_PATH.name,
            "n1_prompt": N1_PROMPT_PATH.name,
            "thinking_settings": THINKING,
            "generation_budgets": list(BUDGETS_ALL),
            "n4_max_attempts": 2,
            "fresh_n1_n2_both_arms": True,
            "reflection": False,
            "feedback_loop_enabled": False,
            "created_at": utc_now(),
            "cases": {
                cid: {
                    "book_id": cid,
                    "db_id": self.questions[cid]["db_id"],
                    "question": self.questions[cid]["question"],
                    "evidence": self.questions[cid]["evidence"],
                    "no_n0": {},
                    "with_n0": {},
                }
                for cid in self.cohort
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
            if stage != self.stages[0] and any(v.get("status") in ("failed", "skipped") for v in record.values()):
                reason = "UPSTREAM_STAGE_FAILED"
                for upstream in ("N0", "N1", "N2", "N3", "N4", "N5"):
                    if record.get(upstream, {}).get("status") == "failed":
                        reason = f"UPSTREAM_{upstream}_FAILED"
                        break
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

    def _n0(self, q, arm, record):
        if arm == "no_n0":
            # Control arm never calls N0; not_applicable does not trigger downstream skip.
            return {"status": "not_applicable", "reason": "CONTROL_ARM_WITHOUT_N0"}

        _, _, exact_catalog, _ = self.snapshots[q["db_id"]]
        det = extract_deterministic_constraints(q["question"], q["evidence"], exact_catalog)
        response = self.generate_fn(self.key, self.n0_prompt, q, None, None)
        meta = {
            "model_status": response.get("status"),
            "finish_reason": response.get("finish_reason"),
            "usage": response.get("usage"),
            "generation_attempts": response.get("generation_attempts"),
        }
        if response.get("status") != "response" or response.get("finish_reason") != "stop":
            # Degrade gracefully: keep original question + deterministic constraints, continue to N1.
            return {
                "status": "done",
                "degraded": True,
                "degraded_reason": "N0_RESPONSE_INCOMPLETE",
                "intent": None,
                "diagnostics": [{"code": "N0_DEGRADED", "reason": "N0_RESPONSE_INCOMPLETE"}],
                "deterministic_constraints": det,
                **meta,
            }

        checked = validate_n0_intent(response["content"], q["question"], q["evidence"], exact_catalog)
        if not checked["ok"]:
            return {
                "status": "done",
                "degraded": True,
                "degraded_reason": "N0_CONTRACT_INVALID",
                "issues": checked["issues"],
                "intent": None,
                "diagnostics": checked["diagnostics"] + [{"code": "N0_DEGRADED", "reason": "N0_CONTRACT_INVALID"}],
                "deterministic_constraints": checked["deterministic_constraints"],
                "raw_output": response["content"],
                **meta,
            }

        return {
            "status": "done",
            "degraded": False,
            "intent": checked["intent"],
            "diagnostics": checked["diagnostics"],
            "deterministic_constraints": checked["deterministic_constraints"],
            **meta,
        }

    def _n1(self, q, arm, record):
        db_id = q["db_id"]
        _, _, catalog, keys = self.snapshots[db_id]
        grounding = {"schema_keys": keys, "schema_memory": []}
        prompt = self.n1_prompt
        allow_n0_trace = False
        valid_req_ids = None
        valid_interp_ids = None

        if arm == "with_n0":
            n0_node = record.get("N0") or {}
            if n0_node.get("intent"):
                prompt = self.n1_prompt + N1_N0_ADDENDUM
                grounding["n0_intent"] = n0_node["intent"]
                allow_n0_trace = True
                valid_req_ids = set(n0_node["intent"].get("valid_req_ids") or [])
                valid_interp_ids = set(n0_node["intent"].get("valid_interp_ids") or [])
            if n0_node.get("deterministic_constraints"):
                grounding["n0_verified_constraints"] = n0_node["deterministic_constraints"]

        response = self.generate_fn(self.key, prompt, q, self.schemas[db_id], grounding)
        meta = {
            "model_status": response.get("status"),
            "finish_reason": response.get("finish_reason"),
            "usage": response.get("usage"),
            "generation_attempts": response.get("generation_attempts"),
        }
        if response.get("status") != "response":
            return {"status": "failed", "error": "N1_NO_RESPONSE", **meta}
        if response.get("finish_reason") != "stop":
            return {"status": "failed", "error": "N1_INCOMPLETE", **meta}

        content = response["content"]
        _, _, issues = parse_new(
            content,
            catalog,
            allow_n0_trace=allow_n0_trace,
            valid_req_ids=valid_req_ids,
            valid_interp_ids=valid_interp_ids,
        )
        if issues:
            return {
                "status": "failed",
                "error": "N1_CONTRACT_INVALID",
                "issues": dict(issues),
                "raw_output": content,
                **meta,
            }
        plan = json.loads(content)
        return {
            "status": "done",
            "plan": plan,
            "n1_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "source": "fresh_n1_with_n0" if arm == "with_n0" else "fresh_n1_no_n0",
            **meta,
        }

    def _n2(self, q, arm, record):
        path, fingerprint, catalog, keys = self.snapshots[q["db_id"]]
        result = probe_plan(
            path,
            db_id=q["db_id"],
            catalog=catalog,
            keys=keys,
            plan=record["N1"]["plan"],
            question=q["question"],
        )
        return {
            **result,
            "snapshot_sha256": fingerprint,
            "n1_sha256": record["N1"]["n1_sha256"],
            "source": "fresh_n2_probe",
        }

    def _arm_packet_and_facts(self, q, arm, record):
        """Compute N2 packet and deterministic authoritative_facts isolated per (case_id, arm)."""
        cache_key = (q["book_id"], arm)
        with self.lock:
            if cache_key in self._facts:
                return self._n2_packets[cache_key], self._facts[cache_key]
        path, _, _, _ = self.snapshots[q["db_id"]]
        packet = evidence_packet(record["N1"]["plan"], record["N2"])
        intent = record.get("N0", {}).get("intent") or {}
        grounded_filters = {f["req_id"] for f in intent.get("filter_scopes", []) if f.get("spans_grounded")}
        scope_requirements = {
            ref for item in intent.get("pending_ambiguities", []) if item.get("kind") == "scope_ambiguity"
            for ref in item["target_req_ids"] if ref in grounded_filters
        }
        confirmed_links = []
        for item in packet["filters"]:
            binding = item["binding"]
            linked = scope_requirements.intersection(binding.get("req_ids", []))
            if linked and not binding.get("alternative"):
                confirmed_links.append({
                    "kind": "ambiguous_binding",
                    "target": f"Filter scope pending for {binding['table']}.{binding['column']}",
                    "req_ids": sorted(linked),
                    "source": "N0",
                })
        packet["pending"] = [*packet["pending"], *confirmed_links]
        facts = extract_authoritative_facts(
            q["db_id"], packet, db_path=path, db_version=self.db_version,
        )
        with self.lock:
            if cache_key not in self._facts:
                self._n2_packets[cache_key] = packet
                self._facts[cache_key] = facts
            return self._n2_packets[cache_key], self._facts[cache_key]

    def _n3(self, q, arm, record):
        path, _, _, _ = self.snapshots[q["db_id"]]
        packet, facts = self._arm_packet_and_facts(q, arm, record)
        result = retrieve_n3_memory(
            runtime_db=self.runtime_db,
            db_id=q["db_id"],
            question=q["question"],
            evidence_text=q["evidence"],
            n1_plan=record["N1"]["plan"],
            n2_packet=packet,
            precomputed_authoritative_facts=facts,
            release_id_pin=self.release_id,
            allow_shadow=True,
            db_path=path,
            db_version=self.db_version,
        )
        result["normalized_advisory_guidance"] = normalize_bm25_advisory_guidance(result)
        result["verified_target_binding_diagnostics"] = detect_verified_target_binding_diagnostics(packet, result)
        return result

    def _n4(self, q, arm, record):
        n1 = record["N1"]["plan"]
        n3 = record["N3"]
        n0 = record.get("N0") if arm == "with_n0" else None
        n0_constraints = (n0 or {}).get("deterministic_constraints") if arm == "with_n0" else None
        packet, _ = self._arm_packet_and_facts(q, arm, record)
        _, _, exact, keys = self.snapshots[q["db_id"]]
        catalog = {
            table.casefold(): {col.casefold(): kind for col, kind in cols.items()}
            for table, cols in exact.items()
        }

        req = build_n0_n4_request(q, self.schemas[q["db_id"]], n1, packet, n3, n0_record=n0)
        prompt = req["prompt"]
        grounding = req["grounding"]

        attempts = []
        first_attempt_sql = None
        for attempt in range(2):
            response = self.generate_fn(self.key, prompt, req["question"], req["schema"], grounding)
            entry = {
                "attempt": attempt + 1,
                "model_status": response.get("status"),
                "finish_reason": response.get("finish_reason"),
                "usage": response.get("usage"),
                "generation_attempts": response.get("generation_attempts"),
            }
            if "reported_model" in response:
                entry["reported_model"] = response["reported_model"]
            attempts.append(entry)
            if response.get("status") != "response" or response.get("finish_reason") != "stop":
                return {
                    "status": "failed",
                    "error": "N4_RESPONSE_INCOMPLETE",
                    "first_attempt_sql": first_attempt_sql,
                    "attempts": attempts,
                }
            try:
                candidate = parse_model_sql(response["content"])
                entry.update(candidate)
                if attempt == 0:
                    first_attempt_sql = candidate["sql"]
                findings = inspect_candidate(
                    candidate["sql"],
                    candidate["outputs"],
                    q["question"],
                    n1,
                    packet,
                    catalog,
                    keys,
                    n0_constraints=n0_constraints,
                )
            except (ValueError, sqlglot.errors.SqlglotError) as exc:
                entry["raw_output"] = response["content"]
                findings = [{"code": "OUTPUT_OR_SQL_INVALID", "severity": "hard", "detail": str(exc)[:220]}]
            entry["findings"] = findings
            if not any(chk["severity"] == "hard" for chk in findings):
                return {
                    "sql": candidate["sql"],
                    "first_attempt_sql": first_attempt_sql,
                    "final_sql": candidate["sql"],
                    "outputs": candidate["outputs"],
                    "findings": findings,
                    "attempts": attempts,
                    "n3_reused_on_retry": len(attempts) > 1,
                }
            grounding = {**grounding, "previous_candidate": entry.get("sql"), "ast_feedback": findings}

        return {
            "status": "failed",
            "error": "N4_AST_REJECTED",
            "first_attempt_sql": first_attempt_sql,
            "final_sql": None,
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
            "first_attempt_sql": record["N4"].get("first_attempt_sql"),
            "final_sql": record["N4"].get("sql"),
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


def run_n0_paired_flow(batch, workers, *, stage_timeout_ms=None):
    """Execute the N0->N6 paired graph via @horsecoder/flow Node driver."""
    driver = Path(__file__).with_name("n3_query_memory_flow.cjs").resolve()
    with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(batch)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {
                **os.environ,
                "RSI_BATCH_PORT": str(server.server_port),
                "RSI_BATCH_WORKERS": str(workers),
                "RSI_FLOW_GRAPH_PATH": str(N0_GRAPH_PATH.resolve()),
            }
            if stage_timeout_ms is not None:
                env["RSI_BATCH_STAGE_TIMEOUT_MS"] = str(stage_timeout_ms)
            subprocess.run(["node", str(driver)], env=env, check=True)
        finally:
            server.shutdown()
            thread.join()


def build_n0_scored_report(
    trace_path,
    *,
    historical_direct_path=HISTORICAL_DIRECT_TRACE,
    platform_report_path=None,
):
    """Score no_n0 vs with_n0 on BIRD SQLite exact set EX (Gold accessed strictly here)."""
    trace = json.loads(Path(trace_path).read_text(encoding="utf-8"))
    questions = load_questions()
    cohort = trace.get("cohort", list(COHORT_10))
    historical_direct = _load_historical_direct(historical_direct_path)

    cases_report = {}
    summary = Counter()
    transitions = Counter()

    for cid in cohort:
        q = questions[cid]
        db_id = q["db_id"]
        _, _, exact_catalog, _ = snapshot(db_id)
        case_trace = trace["cases"][cid]

        uri = (DB_ROOT / db_id / f"{db_id}.sqlite").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
            read_only(conn)
            gold_rows, gold_error, gold_seconds = execute(conn, q["SQL"], TIMEOUT)

            arm_payloads = {}
            for arm_name in ARMS:
                chain = case_trace[arm_name]
                n0 = chain.get("N0", {})
                n1 = chain.get("N1", {})
                n2 = chain.get("N2", {})
                n3 = chain.get("N3", {})
                n4 = chain.get("N4", {})
                n5 = chain.get("N5", {})
                sql = n4.get("sql") if n4.get("status") == "done" else None
                first_sql = n4.get("first_attempt_sql")

                if sql:
                    rows, exec_error, exec_seconds = execute(conn, sql, TIMEOUT)
                    ex = points(rows, gold_rows, gold_seconds, exec_seconds)
                    distinct_count = len(rows) if rows is not None else None
                    preview = _preview_rows(rows)
                else:
                    exec_error = n4.get("error") or n1.get("error") or "NO_SQL_GENERATED"
                    exec_seconds = 0.0
                    ex = 0
                    distinct_count = None
                    preview = None

                first_ex = None
                if first_sql:
                    if first_sql == sql:
                        first_ex = ex
                    else:
                        f_rows, _, f_sec = execute(conn, first_sql, TIMEOUT)
                        first_ex = points(f_rows, gold_rows, gold_seconds, f_sec)

                arm_payloads[arm_name] = {
                    "stages": {s: chain.get(s, {}).get("status", "missing") for s in STAGES},
                    "n0": n0,
                    "n1_status": n1.get("status"),
                    "n1_error": n1.get("error"),
                    "n1_issues": n1.get("issues"),
                    "n1_output_bindings": [
                        item for item in (n1.get("plan") or {}).get("columns", []) if "select" in item["roles"]
                    ],
                    "n2_status": n2.get("status"),
                    "n2_pending": n3.get("n2_pending", (n1.get("plan") or {}).get("pending", [])),
                    "n3": n3,
                    "first_attempt_sql": first_sql,
                    "first_attempt_ex": first_ex,
                    "sql": sql,
                    "outputs": n4.get("outputs", []),
                    "n4_status": n4.get("status"),
                    "n4_error": n4.get("error"),
                    "n4_attempts": len(n4.get("attempts", [])),
                    "n4_findings": n4.get("findings", []),
                    "n4_attempt_findings": [entry.get("findings", []) for entry in n4.get("attempts", [])],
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

        applicable_rules = case_trace["with_n0"].get("N3", {}).get("advisory_guidance", [])
        arm_payloads["with_n0"]["ast_evidence"] = evaluate_sql_evidence(
            arm_payloads["with_n0"]["sql"],
            exact_catalog,
            applicable_rules,
            control_sql=arm_payloads["no_n0"]["sql"],
            question=q["question"],
            evidence_text=q.get("evidence") or "",
        )

        c_ex = arm_payloads["no_n0"]["scoring"]["ex"]
        t_ex = arm_payloads["with_n0"]["scoring"]["ex"]
        summary["denominator"] += 1
        summary["no_n0_ex"] += c_ex
        summary["with_n0_ex"] += t_ex
        summary["no_n0_has_sql"] += int(bool(arm_payloads["no_n0"]["sql"]))
        summary["with_n0_has_sql"] += int(bool(arm_payloads["with_n0"]["sql"]))
        summary["no_n0_delivered"] += int(case_trace["no_n0"].get("N6", {}).get("status") == "done")
        summary["with_n0_delivered"] += int(case_trace["with_n0"].get("N6", {}).get("status") == "done")
        summary["with_n0_degraded_cases"] += int(bool(case_trace["with_n0"].get("N0", {}).get("degraded")))
        summary["with_n0_multi_interp_cases"] += int(
            len(((case_trace["with_n0"].get("N0", {}).get("intent") or {}).get("interpretations") or [])) > 1
        )
        summary["with_n0_n4_retried_cases"] += int(arm_payloads["with_n0"]["n4_attempts"] > 1)
        transitions[f"{c_ex}_to_{t_ex}"] += 1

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
            },
            "arms": arm_payloads,
            "historical_direct_reference": hist_direct_info,
        }

    report = {
        "report_version": "n0.query-memory-lab.report.v1",
        "generated_at": utc_now(),
        "dev_replay_disclaimer": (
            "本批 10 题均来自 BIRD Dev 2024 开发集，用于单候选 N0 机制核验与离线对照回放，"
            "旧冻结回放仅作历史参照，严禁作为线上正式发布依据。"
        ),
        "comparison_scope_note": (
            "配对口径：no_n0 与 with_n0 均使用同一 N1 提示主体、DeepSeek Flash thinking、同一 SQLite 快照、"
            "同一 BM25 只读发布版本、同一 N4 重试上限与 N5 只读限制并现场重跑 N1/N2；唯一差异为实验臂新增 N0 意图传递与独立证据校验。"
        ),
        "experiment": {
            "model": trace["model"],
            "bundle_version": trace["bundle_version"],
            "release_id": trace["release_id"],
            "db_version": trace.get("db_version", DEFAULT_DB_VERSION),
            "fresh_n1_n2_both_arms": True,
            "thinking_settings": trace["thinking_settings"],
            "generation_budgets": trace["generation_budgets"],
            "n4_max_attempts": trace["n4_max_attempts"],
            "metric": "BIRD SQLite exact set EX",
            "timeout_seconds": TIMEOUT,
            "cohort_size": len(cohort),
        },
        "summary": dict(summary),
        "transitions_no_n0_to_with_n0": dict(transitions),
        "cases": cases_report,
    }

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
    parser.add_argument("--historical-direct", type=Path, default=HISTORICAL_DIRECT_TRACE)
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 17))
    parser.add_argument("--build-shadow-release", action="store_true")
    parser.add_argument("--score-only", action="store_true")
    args = parser.parse_args()

    if args.build_shadow_release:
        published = publish_release(
            args.rules,
            args.runtime_db,
            args.release_id,
            channel="shadow_only",
            audit_refs_path=args.audit_refs,
            audit_db=args.audit_db,
            notes="Offline shadow release for N0 paired dev replay",
        )
        print("Published shadow release:", json.dumps(published, ensure_ascii=False))

    if not args.score_only:
        if args.trace.exists() or args.trace.with_suffix(".events.jsonl").exists():
            parser.error("Choose a new --trace path or remove existing trace artifacts.")
        runtime_uri = args.runtime_db.resolve().as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(runtime_uri, uri=True, timeout=2)) as conn:
                release = conn.execute(
                    "SELECT channel, status, db_version FROM release_manifest WHERE release_id = ?",
                    (args.release_id,),
                ).fetchone()
        except sqlite3.Error as exc:
            parser.error(f"Cannot read the pinned BM25 release in {args.runtime_db}: {exc}")
        if release != ("shadow_only", "shadow_ready", args.db_version):
            parser.error(f"BM25 shadow release {args.release_id} is unavailable for {args.db_version}.")
        key = os.environ.get("THINGO_API_KEY", "").strip() or getpass.getpass("Thingo API key: ").strip()
        if not key:
            parser.error("API key is required unless --score-only is set.")
        batch = PairedN0ExperimentReplay(
            key,
            args.trace,
            runtime_db=args.runtime_db,
            release_id=args.release_id,
            db_version=args.db_version,
        )
        run_n0_paired_flow(batch, args.workers, stage_timeout_ms=600000)
        if any(sqlite_hash(path) != fp for path, fp, _, _ in batch.snapshots.values()):
            raise ValueError("A SQLite snapshot changed during paired N0 replay.")

    report = build_n0_scored_report(
        args.trace,
        historical_direct_path=args.historical_direct,
        platform_report_path=args.report,
    )
    print(json.dumps({
        "summary": report["summary"],
        "transitions_no_n0_to_with_n0": report["transitions_no_n0_to_with_n0"],
        "report_path": str(args.report),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
