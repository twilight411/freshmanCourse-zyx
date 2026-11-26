"""Offline unit tests for RSI N3 query memory (FTS5 isolation, gating, AST, parity, attribution)."""

import json
from pathlib import Path
import sqlite3
import tempfile
from threading import RLock
import unittest
from unittest.mock import patch

from n3_query_memory_ast import (
    check_dcs_annual_customer_threshold,
    evaluate_sql_evidence,
)
from n3_query_memory_replay import (
    PairedQueryMemoryReplay,
    build_n4_request,
    normalize_bm25_advisory_guidance,
    normalize_legacy_advisory_guidance,
)
from n3_query_memory_runtime import build_safe_fts_match, retrieve_n3_memory
from n3_query_memory_store import (
    DEFAULT_AUDIT_REFS_PATH,
    DEFAULT_RULES_PATH,
    FORBIDDEN_RUNTIME_KEYS,
    fts_table_name_for,
    publish_release,
    revoke_release,
    update_rule_status_and_republish,
)


DCS_CATALOG = {
    "customers": {"CustomerID": "INTEGER", "Segment": "TEXT", "Currency": "TEXT"},
    "yearmonth": {"CustomerID": "INTEGER", "Date": "TEXT", "Consumption": "REAL"},
}
DCS_QUESTION = "How many customers in KAM had a consumption of less than 30,000 for the year 2012?"

F1_CATALOG = {
    "races": {"raceId": "INTEGER", "circuitId": "INTEGER", "name": "TEXT", "year": "INTEGER"},
    "circuits": {"circuitId": "INTEGER", "name": "TEXT", "location": "TEXT", "lat": "REAL", "lng": "REAL"},
}


class TestFTS5IsolationAndGating(unittest.TestCase):
    def test_per_release_corpus_isolation_bm25_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            runtime_db = tmp_dir / "runtime.sqlite"
            r1_path = tmp_dir / "r1.json"
            r2_path = tmp_dir / "r2.json"

            base_rules = [
                {
                    "entry_id": "rule-a",
                    "version": "v1",
                    "record_type": "experience",
                    "status": "shadow_only",
                    "priority": 10,
                    "scope": {"level": "db", "db_id": "demo_db", "db_version": "bird-dev-2024-sqlite-v1"},
                    "failure_mode": "grain grain mismatch",
                    "correction": "aggregate at grain",
                    "applies_when": ["grain"],
                    "exceptions": [],
                    "search_terms": ["grain", "grain"],
                    "evidence_deps": {},
                    "verifiable_target": {},
                    "ast_guard_id": None,
                },
                {
                    "entry_id": "rule-b",
                    "version": "v1",
                    "record_type": "experience",
                    "status": "shadow_only",
                    "priority": 10,
                    "scope": {"level": "db", "db_id": "demo_db", "db_version": "bird-dev-2024-sqlite-v1"},
                    "failure_mode": "filter filter mismatch",
                    "correction": "fix filter",
                    "applies_when": ["filter"],
                    "exceptions": [],
                    "search_terms": ["filter", "filter"],
                    "evidence_deps": {},
                    "verifiable_target": {},
                    "ast_guard_id": None,
                },
            ]
            r1_path.write_text(json.dumps({"rules": base_rules}), encoding="utf-8")
            pub1 = publish_release(r1_path, runtime_db, "shadow-v1", channel="shadow_only")
            self.assertEqual(pub1["fts_table_name"], "entries_fts_shadow_v1")
            self.assertEqual(fts_table_name_for("shadow-v1"), "entries_fts_shadow_v1")

            before = retrieve_n3_memory(
                runtime_db=runtime_db,
                db_id="demo_db",
                question="grain filter",
                release_id_pin="shadow-v1",
                allow_shadow=True,
            )
            before_rank = [(c["entry_id"], c["bm25_score"]) for c in before["recalled_candidates"]]

            skew_rules = list(base_rules) + [
                {**base_rules[0], "entry_id": f"skew-{i:02d}"}
                for i in range(50)
            ]
            r2_path.write_text(json.dumps({"rules": skew_rules}), encoding="utf-8")
            publish_release(r2_path, runtime_db, "shadow-v2", channel="shadow_only")

            after = retrieve_n3_memory(
                runtime_db=runtime_db,
                db_id="demo_db",
                question="grain filter",
                release_id_pin="shadow-v1",
                allow_shadow=True,
            )
            after_rank = [(c["entry_id"], c["bm25_score"]) for c in after["recalled_candidates"]]
            self.assertEqual(before_rank, after_rank)

    def test_production_publish_rejected_and_duplicate_release_id_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime_db = Path(tmp) / "runtime.sqlite"
            # Formal production publishing must be explicitly rejected in offline shadow phase
            with self.assertRaises(ValueError):
                publish_release(DEFAULT_RULES_PATH, runtime_db, "prod-r1", channel="production")

            # Invalid release_id characters must be rejected
            with self.assertRaises(ValueError):
                publish_release(DEFAULT_RULES_PATH, runtime_db, "BAD/ID!", channel="shadow_only")

            # Valid shadow publish succeeds once; rebuilding the same release_id is forbidden
            publish_release(DEFAULT_RULES_PATH, runtime_db, "shadow-r1", channel="shadow_only")
            with self.assertRaises(ValueError):
                publish_release(DEFAULT_RULES_PATH, runtime_db, "shadow-r1", channel="shadow_only")

    def test_shadow_rejected_in_prod_and_audit_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            runtime_db = tmp_dir / "runtime.sqlite"
            audit_db = tmp_dir / "audit" / "audit.sqlite"
            publish_release(
                DEFAULT_RULES_PATH,
                runtime_db,
                "shadow-r1",
                channel="shadow_only",
                audit_refs_path=DEFAULT_AUDIT_REFS_PATH,
                audit_db=audit_db,
            )

            prod_res = retrieve_n3_memory(
                runtime_db=runtime_db,
                db_id="debit_card_specializing",
                question=DCS_QUESTION,
                release_id_pin="shadow-r1",
                allow_shadow=False,
            )
            self.assertEqual(prod_res["status_code"], "INDEX_UNAVAILABLE")
            self.assertIn("SHADOW_RELEASE_REJECTED_IN_PROD", prod_res["reason_codes"])

            conn = sqlite3.connect(str(runtime_db))
            cols = {row[1] for row in conn.execute("PRAGMA table_info(release_entries)")}
            manifest_cols = {row[1] for row in conn.execute("PRAGMA table_info(release_manifest)")}
            conn.close()
            self.assertTrue(cols.isdisjoint(FORBIDDEN_RUNTIME_KEYS))
            self.assertFalse(any("sha256" in c or "hash" in c for c in cols | manifest_cols))

            q_res = retrieve_n3_memory(
                runtime_db=runtime_db,
                db_id="european_football_2",
                question="From 2010 to 2015, what was the average overall rating?",
                evidence_text="average overall rating = SUM(t2.overall_rating)/ COUNT(t2.id)",
                release_id_pin="shadow-r1",
                allow_shadow=True,
            )
            recalled_ids = {c["entry_id"] for c in q_res["recalled_candidates"]}
            self.assertNotIn("pend-explicit-formula-over-avg", recalled_ids)

    def test_whitelist_rejects_forbidden_fields_and_suspend_revoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            runtime_db = tmp_dir / "runtime.sqlite"
            bad_rules = tmp_dir / "bad.json"
            bad_rules.write_text(json.dumps({
                "rules": [{
                    "entry_id": "bad-1",
                    "version": "v1",
                    "record_type": "experience",
                    "status": "shadow_only",
                    "scope": {"level": "db", "db_id": "demo"},
                    "failure_mode": "x",
                    "correction": "y",
                    "applies_when": [],
                    "exceptions": [],
                    "source_qid": "D24-1475",
                }]
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                publish_release(bad_rules, runtime_db, "bad-r1", channel="shadow_only")

            publish_release(DEFAULT_RULES_PATH, runtime_db, "shadow-r1", channel="shadow_only")
            rev = update_rule_status_and_republish(
                DEFAULT_RULES_PATH,
                tmp_dir / "rules_r2.json",
                runtime_db,
                "exp-dcs-annual-consumption-grain",
                "suspended",
                "shadow-r2",
                reason="Test suspension",
            )
            self.assertEqual(rev["release_id"], "shadow-r2")
            res_r2 = retrieve_n3_memory(
                runtime_db=runtime_db,
                db_id="debit_card_specializing",
                question=DCS_QUESTION,
                release_id_pin="shadow-r2",
                allow_shadow=True,
            )
            self.assertEqual(res_r2["advisory_guidance"], [])

            revoke_release(runtime_db, "shadow-r1", "Test revoke")
            res_revoked = retrieve_n3_memory(
                runtime_db=runtime_db,
                db_id="debit_card_specializing",
                question=DCS_QUESTION,
                release_id_pin="shadow-r1",
                allow_shadow=True,
            )
            self.assertIn("RELEASE_REVOKED", res_revoked["reason_codes"])

    def test_safe_fts_match_and_fallback_preserves_authoritative_facts(self):
        match = build_safe_fts_match('What is "foo" OR NOT * : ^ (bar)?')
        self.assertNotIn("*", match)
        self.assertNotIn("^", match)
        self.assertIn('"foo"', match)

        n2_packet = {
            "filters": [{
                "id": "f1",
                "binding": {"table": "frpm", "column": "Charter Funding Type", "operator": "eq"},
                "status": "value_verified",
                "value_checks": [{"proposed": "Directly Funded", "status": "verified_alias", "stored_value": "Directly funded"}],
            }],
            "joins": [],
            "pending": [{"kind": "value_check", "target": "unrelated_table.other_col"}],
            "notices": [],
        }
        res = retrieve_n3_memory(
            runtime_db=Path("nonexistent_runtime_db.sqlite"),
            db_id="california_schools",
            question="Please list direct charter-funded schools",
            n2_packet=n2_packet,
            release_id_pin="shadow-r1",
            allow_shadow=True,
        )
        self.assertEqual(res["status_code"], "INDEX_UNAVAILABLE")
        self.assertEqual(len(res["authoritative_facts"]), 1)
        self.assertEqual(res["authoritative_facts"][0]["stored_value"], "Directly funded")
        self.assertFalse(res["authoritative_facts"][0]["counts_as_memory_gain"])

    def test_unrelated_pending_does_not_block_and_cross_column_is_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime_db = Path(tmp) / "runtime.sqlite"
            publish_release(DEFAULT_RULES_PATH, runtime_db, "shadow-r1", channel="shadow_only")

            n2_unrelated_pending = {
                "filters": [],
                "joins": [],
                "pending": [{"kind": "ambiguous_binding", "target": "customers.Currency"}],
                "notices": [],
            }
            res = retrieve_n3_memory(
                runtime_db=runtime_db,
                db_id="debit_card_specializing",
                question=DCS_QUESTION,
                evidence_text="Year 2012 can be presented as Between 201201 And 201212",
                n2_packet=n2_unrelated_pending,
                release_id_pin="shadow-r1",
                allow_shadow=True,
            )
            self.assertEqual([r["entry_id"] for r in res["advisory_guidance"]], ["exp-dcs-annual-consumption-grain"])

            n2_card = {
                "filters": [{
                    "id": "f1",
                    "binding": {"table": "cards", "column": "name", "operator": "eq"},
                    "status": "no_match",
                    "value_checks": [{"proposed": "A Pedra Fellwar", "status": "no_match", "exact_count": 0}],
                }],
                "joins": [],
                "pending": [],
                "notices": [],
            }
            res_card = retrieve_n3_memory(
                runtime_db=runtime_db,
                db_id="card_games",
                question='Which foreign language used by "A Pedra Fellwar"?',
                n2_packet=n2_card,
                release_id_pin="shadow-r1",
                allow_shadow=True,
            )
            self.assertEqual(res_card["advisory_guidance"], [])
            self.assertTrue(
                any(d["reason_code"] == "PENDING_CROSS_COLUMN_UNVERIFIED" for d in res_card["decisions"])
            )

    def test_n4_advisory_schema_parity_between_arms(self):
        legacy_cards = normalize_legacy_advisory_guidance({
            "active_rules": [
                {"rule_id": "N2_CALENDAR_DAY", "table": "schools", "column": "OpenDate"},
                {"rule_id": "G13_AVG_NONNULL_DENOMINATOR", "guidance": "Use AVG per measure."},
            ],
            "activated_recovery_rules": [
                {"id": "N2_CASE_VARIANT_UNIQUE", "guidance": "Deterministic case fact."},
                {"id": "DEBIT_YEARLY_CUSTOMER_GRAIN", "guidance": "Sum per customer."},
            ],
        })
        bm25_cards = normalize_bm25_advisory_guidance({
            "advisory_guidance": [{
                "entry_id": "exp-dcs-annual-consumption-grain",
                "version": "v0.2.0",
                "guidance_text": "Sum per customer.",
                "exceptions": ["monthly threshold"],
            }],
        })
        # Deterministic N2 facts excluded from legacy advisory cards (passed via shared authoritative_facts)
        self.assertEqual([c["entry_id"] for c in legacy_cards], ["G13_AVG_NONNULL_DENOMINATOR", "DEBIT_YEARLY_CUSTOMER_GRAIN"])
        self.assertEqual(set(legacy_cards[0].keys()), set(bm25_cards[0].keys()))

    def test_inactive_entries_excluded_from_fts_and_keep_bm25_scores_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            runtime_db = tmp_dir / "runtime.sqlite"
            active_rules = [
                {
                    "entry_id": "rule-a",
                    "version": "v1",
                    "record_type": "experience",
                    "status": "shadow_only",
                    "priority": 10,
                    "scope": {"level": "db", "db_id": "demo_db", "db_version": "bird-dev-2024-sqlite-v1"},
                    "failure_mode": "grain grain mismatch",
                    "correction": "aggregate at grain",
                    "applies_when": ["grain"],
                    "exceptions": [],
                    "search_terms": ["grain", "grain"],
                    "evidence_deps": {},
                    "verifiable_target": {},
                    "ast_guard_id": None,
                },
                {
                    "entry_id": "rule-b",
                    "version": "v1",
                    "record_type": "experience",
                    "status": "shadow_only",
                    "priority": 10,
                    "scope": {"level": "db", "db_id": "demo_db", "db_version": "bird-dev-2024-sqlite-v1"},
                    "failure_mode": "filter filter mismatch",
                    "correction": "fix filter",
                    "applies_when": ["filter"],
                    "exceptions": [],
                    "search_terms": ["filter", "filter"],
                    "evidence_deps": {},
                    "verifiable_target": {},
                    "ast_guard_id": None,
                },
            ]
            clean_path = tmp_dir / "clean.json"
            clean_path.write_text(json.dumps({"rules": active_rules}), encoding="utf-8")
            pub_clean = publish_release(clean_path, runtime_db, "shadow-clean", channel="shadow_only")
            self.assertEqual(pub_clean["entry_count"], 2)
            self.assertEqual(pub_clean["indexed_entry_count"], 2)

            inactive_statuses = (["suspended"] * 30) + (["quarantined"] * 10) + (["retired"] * 10)
            mixed_rules = list(active_rules) + [
                {**active_rules[0], "entry_id": f"inactive-{i:02d}", "status": st}
                for i, st in enumerate(inactive_statuses)
            ]
            mixed_path = tmp_dir / "mixed.json"
            mixed_path.write_text(json.dumps({"rules": mixed_rules}), encoding="utf-8")
            pub_mixed = publish_release(mixed_path, runtime_db, "shadow-mixed", channel="shadow_only")
            self.assertEqual(pub_mixed["entry_count"], 52)
            self.assertEqual(pub_mixed["indexed_entry_count"], 2)

            # Management records retained (52 total, 50 with NULL fts_rowid); FTS table holds only 2 active rows
            conn = sqlite3.connect(str(runtime_db))
            total_mgmt = conn.execute(
                "SELECT COUNT(*) FROM release_entries WHERE release_id = 'shadow-mixed'"
            ).fetchone()[0]
            null_fts = conn.execute(
                "SELECT COUNT(*) FROM release_entries WHERE release_id = 'shadow-mixed' AND fts_rowid IS NULL"
            ).fetchone()[0]
            fts_rows = conn.execute("SELECT COUNT(*) FROM entries_fts_shadow_mixed").fetchone()[0]
            conn.close()
            self.assertEqual(total_mgmt, 52)
            self.assertEqual(null_fts, 50)
            self.assertEqual(fts_rows, 2)

            res_clean = retrieve_n3_memory(
                runtime_db=runtime_db,
                db_id="demo_db",
                question="grain filter",
                release_id_pin="shadow-clean",
                allow_shadow=True,
            )
            res_mixed = retrieve_n3_memory(
                runtime_db=runtime_db,
                db_id="demo_db",
                question="grain filter",
                release_id_pin="shadow-mixed",
                allow_shadow=True,
            )
            rank_clean = [(c["entry_id"], c["bm25_score"]) for c in res_clean["recalled_candidates"]]
            rank_mixed = [(c["entry_id"], c["bm25_score"]) for c in res_mixed["recalled_candidates"]]
            self.assertEqual(rank_clean, rank_mixed)

    def test_shared_facts_computed_once_including_empty_and_n4_request_parity(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime_db = Path(tmp) / "runtime.sqlite"
            publish_release(DEFAULT_RULES_PATH, runtime_db, "shadow-parity", channel="shadow_only")

            for fake_facts in (
                [{"fact_id": "DET_CASE_VARIANT_UNIQUE:f1", "stored_value": "Directly funded", "counts_as_memory_gain": False}],
                [],
            ):
                replay = PairedQueryMemoryReplay.__new__(PairedQueryMemoryReplay)
                replay.lock = RLock()
                replay.runtime_db = runtime_db
                replay.release_id = "shadow-parity"
                replay.db_version = "bird-dev-2024-sqlite-v1"
                replay.enable_legacy_ast_gate = False
                replay._shared_n2_packets = {}
                replay._shared_facts = {}
                replay.snapshots = {"debit_card_specializing": (None, "fp", DCS_CATALOG, {})}
                replay.schemas = {"debit_card_specializing": {"customers": ["CustomerID INTEGER"], "yearmonth": ["CustomerID INTEGER", "Date TEXT", "Consumption REAL"]}}
                replay.baseline_cases = {
                    "D24-1475": {
                        "N3": {
                            "active_rules": [],
                            "activated_recovery_rules": [
                                {"id": "DEBIT_YEARLY_CUSTOMER_GRAIN", "guidance": "Legacy annual guidance."},
                            ],
                        },
                    },
                }

                q = {
                    "book_id": "D24-1475",
                    "db_id": "debit_card_specializing",
                    "question": DCS_QUESTION,
                    "evidence": "Year 2012 can be presented as Between 201201 And 201212",
                }
                n1_plan = {"tables": [{"table": "customers"}, {"table": "yearmonth"}], "columns": [], "filters": [], "joins": [], "pending": []}
                n2_rec = {"status": "done", "filters": [], "joins": [], "notices": []}
                rec_legacy = {"N1": {"status": "done", "plan": n1_plan}, "N2": n2_rec}
                rec_bm25 = {"N1": {"status": "done", "plan": n1_plan}, "N2": n2_rec}

                with patch("n3_query_memory_replay.extract_authoritative_facts", return_value=fake_facts) as mock_facts, \
                     patch("n3_query_memory_runtime.extract_authoritative_facts", side_effect=AssertionError("BM25 must reuse cached facts")):
                    n3_legacy = replay._n3(q, "legacy_n3", rec_legacy)
                    n3_bm25 = replay._n3(q, "bm25_n3", rec_bm25)
                    # Computed strictly ONCE across both arms, even when fake_facts is []
                    self.assertEqual(mock_facts.call_count, 1)

                packet, _ = replay._shared_packet_and_facts(q, rec_legacy)
                req_legacy = build_n4_request(q, replay.schemas[q["db_id"]], n1_plan, packet, n3_legacy)
                req_bm25 = build_n4_request(q, replay.schemas[q["db_id"]], n1_plan, packet, n3_bm25)

                self.assertEqual(req_legacy["question"], req_bm25["question"])
                self.assertEqual(req_legacy["schema"], req_bm25["schema"])
                self.assertEqual(req_legacy["prompt"], req_bm25["prompt"])
                self.assertEqual(req_legacy["grounding"]["n1_proposed_bindings"], req_bm25["grounding"]["n1_proposed_bindings"])
                self.assertEqual(req_legacy["grounding"]["n2_binding_evidence"], req_bm25["grounding"]["n2_binding_evidence"])
                self.assertEqual(req_legacy["grounding"]["n3_authoritative_facts"], req_bm25["grounding"]["n3_authoritative_facts"])
                self.assertEqual(req_legacy["grounding"]["n3_authoritative_facts"], fake_facts)
                self.assertNotEqual(req_legacy["grounding"]["n3_advisory_guidance"], req_bm25["grounding"]["n3_advisory_guidance"])


class TestEnhancedASTVerifiers(unittest.TestCase):
    def test_d24_1475_having_and_cte_pass_with_matching_target(self):
        sql_having = (
            "SELECT COUNT(*) FROM (SELECT c.CustomerID FROM customers c "
            "JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date BETWEEN '201201' AND '201212' "
            "GROUP BY c.CustomerID HAVING SUM(y.Consumption) < 30000)"
        )
        res_having = check_dcs_annual_customer_threshold(sql_having, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_having["verdict"], "pass")
        self.assertTrue(res_having["structural_conformant"])
        self.assertTrue(res_having["target_spec_match"])
        self.assertTrue(res_having["ast_conformant"])
        self.assertEqual(res_having["pattern_matched"], "having_sum")

        sql_cte = (
            "WITH yearly AS (SELECT y.CustomerID, SUM(y.Consumption) AS total_c "
            "FROM customers c JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND SUBSTR(y.Date, 1, 4) = '2012' "
            "GROUP BY y.CustomerID) SELECT COUNT(*) FROM yearly WHERE total_c < 30000"
        )
        res_cte = check_dcs_annual_customer_threshold(sql_cte, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_cte["verdict"], "pass")
        self.assertTrue(res_cte["structural_conformant"])
        self.assertTrue(res_cte["target_spec_match"])
        self.assertTrue(res_cte["ast_conformant"])
        self.assertEqual(res_cte["pattern_matched"], "cte_or_derived_outer_where")

    def test_d24_1475_decorative_sum_with_misplaced_where_fails(self):
        sql_decorative = (
            "SELECT COUNT(*) FROM (SELECT c.CustomerID, SUM(y.Consumption) AS total_c "
            "FROM customers c JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date BETWEEN '201201' AND '201212' "
            "AND y.Consumption < 30000 GROUP BY c.CustomerID)"
        )
        res = check_dcs_annual_customer_threshold(sql_decorative, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res["verdict"], "fail")
        self.assertFalse(res["structural_conformant"])
        self.assertFalse(res["ast_conformant"])
        self.assertTrue(res["has_misplaced_monthly_where"])
        self.assertTrue(any(f["code"] == "MISPLACED_MONTHLY_CONSUMPTION_WHERE" for f in res["findings"]))

    def test_d24_1475_group_by_customer_and_date_fails(self):
        sql_monthly_group = (
            "SELECT COUNT(*) FROM (SELECT y.CustomerID FROM customers c "
            "JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date BETWEEN '201201' AND '201212' "
            "GROUP BY y.CustomerID, y.Date HAVING SUM(y.Consumption) < 30000)"
        )
        res = check_dcs_annual_customer_threshold(sql_monthly_group, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res["verdict"], "fail")
        self.assertFalse(res["structural_conformant"])
        self.assertTrue(res["has_finer_grain_group_by"])
        self.assertTrue(any(f["code"] == "FINER_THAN_CUSTOMER_GRAIN_GROUP_BY" for f in res["findings"]))

    def test_d24_1475_reversed_direction_and_wrong_year_fail(self):
        sql_reversed = (
            "SELECT COUNT(*) FROM (SELECT c.CustomerID FROM customers c "
            "JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date BETWEEN '201201' AND '201212' "
            "GROUP BY c.CustomerID HAVING SUM(y.Consumption) > 30000)"
        )
        res_rev = check_dcs_annual_customer_threshold(sql_reversed, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_rev["verdict"], "fail")
        self.assertTrue(res_rev["structural_conformant"])
        self.assertFalse(res_rev["target_spec_match"])
        self.assertTrue(any(f["code"] == "THRESHOLD_DIRECTION_MISMATCH" for f in res_rev["findings"]))

        sql_wrong_year = (
            "SELECT COUNT(*) FROM (SELECT c.CustomerID FROM customers c "
            "JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date BETWEEN '201301' AND '201312' "
            "GROUP BY c.CustomerID HAVING SUM(y.Consumption) < 30000)"
        )
        res_yr = check_dcs_annual_customer_threshold(sql_wrong_year, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_yr["verdict"], "fail")
        self.assertTrue(res_yr["structural_conformant"])
        self.assertFalse(res_yr["target_spec_match"])
        self.assertTrue(any(f["code"] == "YEAR_WINDOW_MISMATCH" for f in res_yr["findings"]))

    def test_d24_1475_insufficient_target_spec_returns_undecidable(self):
        sql_having = (
            "SELECT COUNT(*) FROM (SELECT c.CustomerID FROM customers c "
            "JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date BETWEEN '201201' AND '201212' "
            "GROUP BY c.CustomerID HAVING SUM(y.Consumption) < 30000)"
        )
        # Without target question context, structure passes but full adoption stays undecidable
        res = check_dcs_annual_customer_threshold(sql_having, DCS_CATALOG, question=None)
        self.assertTrue(res["structural_conformant"])
        self.assertIsNone(res["target_spec_match"])
        self.assertEqual(res["verdict"], "undecidable")
        self.assertIsNone(res["ast_conformant"])
        self.assertTrue(any(f["code"] == "TARGET_SPEC_INSUFFICIENT" for f in res["findings"]))

    def test_d24_1475_bare_year_fails_and_unsupported_is_undecidable(self):
        sql_bare_year = (
            "SELECT COUNT(*) FROM (SELECT y.CustomerID FROM yearmonth y "
            "WHERE y.Date = '2012' GROUP BY y.CustomerID HAVING SUM(y.Consumption) < 30000)"
        )
        res_bare = check_dcs_annual_customer_threshold(sql_bare_year, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_bare["verdict"], "fail")
        self.assertTrue(any(f["code"] == "BARE_YEAR_DATE_EQ" for f in res_bare["findings"]))

        sql_complex = (
            "SELECT SUM(y.Consumption) FROM yearmonth y "
            "WHERE y.Date BETWEEN '201201' AND '201212'"
        )
        res_undec = check_dcs_annual_customer_threshold(sql_complex, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_undec["verdict"], "undecidable")
        self.assertIsNone(res_undec["ast_conformant"])

    def test_d24_1475_single_month_and_partial_year_fail_and_unprovable_is_undecidable(self):
        sql_single_month = (
            "SELECT COUNT(*) FROM (SELECT c.CustomerID FROM customers c "
            "JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date = '201201' "
            "GROUP BY c.CustomerID HAVING SUM(y.Consumption) < 30000)"
        )
        res_m = check_dcs_annual_customer_threshold(sql_single_month, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_m["verdict"], "fail")
        self.assertFalse(res_m["structural_conformant"])
        self.assertEqual(res_m["year_window_status"], "incomplete_year")
        self.assertTrue(any(f["code"] == "INCOMPLETE_YEAR_WINDOW" for f in res_m["findings"]))

        sql_half_year = (
            "SELECT COUNT(*) FROM (SELECT c.CustomerID FROM customers c "
            "JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date BETWEEN '201201' AND '201206' "
            "GROUP BY c.CustomerID HAVING SUM(y.Consumption) < 30000)"
        )
        res_h = check_dcs_annual_customer_threshold(sql_half_year, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_h["verdict"], "fail")
        self.assertTrue(any(f["code"] == "INCOMPLETE_YEAR_WINDOW" for f in res_h["findings"]))

        sql_partial_in = (
            "SELECT COUNT(*) FROM (SELECT c.CustomerID FROM customers c "
            "JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date IN ('201201', '201202', '201203') "
            "GROUP BY c.CustomerID HAVING SUM(y.Consumption) < 30000)"
        )
        res_in = check_dcs_annual_customer_threshold(sql_partial_in, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_in["verdict"], "fail")
        self.assertTrue(any(f["code"] == "INCOMPLETE_YEAR_WINDOW" for f in res_in["findings"]))

        sql_unprovable_date = (
            "SELECT COUNT(*) FROM (SELECT c.CustomerID FROM customers c "
            "JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND CAST(y.Date AS INTEGER) % 10000 > 0 "
            "GROUP BY c.CustomerID HAVING SUM(y.Consumption) < 30000)"
        )
        res_u = check_dcs_annual_customer_threshold(sql_unprovable_date, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_u["verdict"], "undecidable")
        self.assertIsNone(res_u["ast_conformant"])
        self.assertEqual(res_u["year_window_status"], "undecidable")

    def test_d24_1475_cumulative_window_fails_while_full_partition_window_passes(self):
        sql_cumulative = (
            "WITH running AS ("
            "SELECT y.CustomerID, SUM(y.Consumption) OVER (PARTITION BY y.CustomerID ORDER BY y.Date) AS run_c "
            "FROM customers c JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date BETWEEN '201201' AND '201212'"
            ") SELECT COUNT(DISTINCT CustomerID) FROM running WHERE run_c < 30000"
        )
        res_cum = check_dcs_annual_customer_threshold(sql_cumulative, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_cum["verdict"], "fail")
        self.assertFalse(res_cum["structural_conformant"])
        self.assertTrue(res_cum["has_cumulative_window"])
        self.assertTrue(any(f["code"] == "CUMULATIVE_WINDOW_NOT_ANNUAL_TOTAL" for f in res_cum["findings"]))

        sql_full_partition = (
            "WITH yearly AS ("
            "SELECT y.CustomerID, SUM(y.Consumption) OVER (PARTITION BY y.CustomerID) AS total_c "
            "FROM customers c JOIN yearmonth y ON c.CustomerID = y.CustomerID "
            "WHERE c.Segment = 'KAM' AND y.Date BETWEEN '201201' AND '201212'"
            ") SELECT COUNT(DISTINCT CustomerID) FROM yearly WHERE total_c < 30000"
        )
        res_win = check_dcs_annual_customer_threshold(sql_full_partition, DCS_CATALOG, question=DCS_QUESTION)
        self.assertEqual(res_win["verdict"], "pass")
        self.assertTrue(res_win["ast_conformant"])
        self.assertEqual(res_win["pattern_matched"], "window_outer_where")

    def test_d24_0868_separates_event_conformance_from_output_column_diff(self):
        sql_on = (
            "SELECT DISTINCT circuits.lat, circuits.lng FROM races "
            "JOIN circuits ON races.circuitId = circuits.circuitId "
            "WHERE races.name = 'Malaysian Grand Prix'"
        )
        sql_off = (
            "SELECT DISTINCT circuits.location, circuits.lat, circuits.lng FROM races "
            "JOIN circuits ON races.circuitId = circuits.circuitId "
            "WHERE races.name = 'Malaysian Grand Prix'"
        )
        ev = evaluate_sql_evidence(
            sql_on,
            F1_CATALOG,
            [{"entry_id": "exp-f1-named-event-race-scope", "ast_guard_id": "f1_named_event_scope_v1"}],
            control_sql=sql_off,
        )
        rule_ev = ev["per_rule"][0]
        self.assertTrue(rule_ev["ast_conformant"])
        self.assertTrue(rule_ev["control_ast_conformant"])
        self.assertFalse(rule_ev["target_decision_changed"])
        self.assertTrue(ev["output_projection_diff"]["changed"])
        self.assertIn("circuits.location", ev["output_projection_diff"]["removed_in_bm25"])


if __name__ == "__main__":
    unittest.main()
