"""Offline acceptance tests for the single-candidate N0 intent pipeline.

Covers:
1. Fake/ungrounded quotes (downgraded, never trigger hard blocks via model self-report).
2. Parallel output request protection (no false hard-limit when question also asks for city).
3. Same-arity wrong column detection (e.g. (location, lat) vs (lat, lng), status vs format).
4. Explicit SUM/COUNT formula denominator check + unrelated AVG() still passing.
5. Unsupported AST shapes degrading to 'review' instead of hard rejection.
6. N0 degradation (incomplete response / invalid JSON continues to N1 with deterministic constraints).
7. Multi-interpretation preservation & pending ambiguities (no global shared default, no non-empty adjudication).
8. N1 backward-compatible parsing (strict v3 unchanged vs allow_n0_trace=True) & N4 ignoring ungrounded N1 select columns.
9. Control arm no_n0 never calls N0; with_n0 freshly re-probes SQLite with per-(case_id, arm) isolation.
10. D24-0440-like verified target binding diagnostic (without changing existing rebind guardrails).
11. Callback route stage whitelist (old batch rejects N0, N0 batch allows N0 and rejects unknown stages).
12. End-to-end Node @horsecoder/flow execution over n0_experiment_graph.json with mocked model responses.
"""

from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import tempfile
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from bird_dev_batch import handler_for
from bird_dev2024_n1_compare import parse_new
from n0_experiment_replay import (
    N0_GRAPH_PATH,
    PairedN0ExperimentReplay,
    build_n0_scored_report,
    detect_verified_target_binding_diagnostics,
    run_n0_paired_flow,
)
from n0_intent_guard import (
    N0_CONTRACT_VERSION,
    extract_deterministic_constraints,
    inspect_n0_alignment,
    validate_n0_intent,
)
from n3_query_memory_store import DEFAULT_RULES_PATH, publish_release
from n4_binding_guard import inspect_candidate


F1_CATALOG = {
    "races": {"raceId": "INTEGER", "circuitId": "INTEGER", "name": "TEXT", "year": "INTEGER"},
    "circuits": {"circuitId": "INTEGER", "name": "TEXT", "location": "TEXT", "lat": "REAL", "lng": "REAL"},
}

CG_CATALOG = {
    "cards": {"id": "INTEGER", "uuid": "TEXT", "name": "TEXT"},
    "legalities": {"id": "INTEGER", "uuid": "TEXT", "format": "TEXT", "status": "TEXT"},
    "foreign_data": {"id": "INTEGER", "uuid": "TEXT", "name": "TEXT", "language": "TEXT"},
}

EF_CATALOG = {
    "Player": {"id": "INTEGER", "player_api_id": "INTEGER", "height": "REAL", "weight": "REAL"},
    "Player_Attributes": {"id": "INTEGER", "player_api_id": "INTEGER", "date": "TEXT", "overall_rating": "INTEGER"},
}


def _make_n0_json(question, evidence, *, outputs=None, formulas=None, filters=None, interps=None, pending=None, working_id="interp_1"):
    return json.dumps({
        "contract_version": N0_CONTRACT_VERSION,
        "raw_question": question,
        "raw_evidence": evidence,
        "row_grain": {
            "req_id": "g1",
            "entity": "answer_row",
            "cardinality": "multi_row",
            "distinct_policy": "unspecified",
            "group_by_concepts": [],
            "evidence_spans": [{"source": "question", "quote": question}],
            "confidence": "high",
        },
        "output_count_policy": "exact",
        "explicit_outputs": outputs or [],
        "filter_scopes": filters or [],
        "explicit_formulas": formulas or [],
        "interpretations": interps or [{
            "interp_id": "interp_1",
            "summary": "Primary working hypothesis",
            "overrides": [],
            "supporting_spans": [{"source": "question", "quote": question}],
            "verifiability": "explicit_text",
        }],
        "working_interpretation_id": working_id,
        "pending_ambiguities": pending or [],
    }, ensure_ascii=False)


class TestN0GuardAndConstraints(unittest.TestCase):
    def test_invalid_nonstring_policy_falls_back_to_confirmed_evidence(self):
        question = 'What is the rule of playing card "Benalish Knight"?'
        evidence = 'rule of playing card refers to format'
        invalid = json.loads(_make_n0_json(question, evidence))
        invalid["output_count_policy"] = []
        checked = validate_n0_intent(json.dumps(invalid), question, evidence, CG_CATALOG)
        self.assertFalse(checked["ok"])
        self.assertEqual(checked["deterministic_constraints"]["locked_output_columns"], ["format"])

    def test_evidence_defines_filter_qualifier_without_locking_outputs(self):
        question = "List the race name for races with circuit key 5."
        evidence = "circuit key refers to circuitId"
        constraints = extract_deterministic_constraints(question, evidence, F1_CATALOG)
        self.assertEqual(constraints["output_mappings"], [])

    def test_auxiliary_join_filter_and_ranking_mappings_are_excluded(self):
        generic_catalog = {
            "items": {"item_id": "INTEGER", "title": "TEXT", "owner_id": "INTEGER", "rating_metric": "REAL", "tier": "TEXT", "venue": "TEXT"},
            "accounts": {"account_id": "INTEGER", "display_name": "TEXT", "region": "TEXT"},
        }
        cases = [
            # Filter inside relative clause ("that have ...")
            ("What are the item IDs that have the same tier 'gold'?", "tier refers to tier", "SELECT item_id FROM items WHERE tier = 'gold'"),
            # JOIN key in possessor phrase ("of the owner")
            ("What is the region of the owner of item 5?", "owner refers to owner_id", "SELECT a.region FROM items i JOIN accounts a ON i.owner_id = a.account_id WHERE i.item_id = 5"),
            # JOIN key in relative clause ("of the account who last edited")
            ("What is the display name of the account who last edited item 5?", "last edited refers to owner_id", "SELECT a.display_name FROM items i JOIN accounts a ON i.owner_id = a.account_id WHERE i.item_id = 5"),
            # Filter inside nested relative "which" clause
            ("Which titles which the tier is gold?", "tier refers to tier", "SELECT title FROM items WHERE tier = 'gold'"),
            # Ranking metric after predicate verb ("has the strongest ...")
            ("Which item has the strongest rating metric?", "rating metric refers to rating_metric", "SELECT title FROM items ORDER BY rating_metric DESC LIMIT 1"),
            # Modifier/filter after "of" and participle ("located at")
            ("What is the title of the item located at hall A?", "located at refers to venue", "SELECT title FROM items WHERE venue = 'hall A'"),
            # Possessor modifier ("owner's region")
            ("What is the owner's region?", "owner refers to owner_id", "SELECT a.region FROM items i JOIN accounts a ON i.owner_id = a.account_id"),
        ]
        for question, evidence, sql in cases:
            det = extract_deterministic_constraints(question, evidence, generic_catalog)
            self.assertEqual(det["output_mappings"], [], msg=f"Auxiliary phrase leaked into output_mappings: {question}")
            self.assertEqual(det["locked_output_columns"], [], msg=f"Unexpected hard lock: {question}")
            self.assertEqual(inspect_n0_alignment(sql, ["col"], det, generic_catalog), [])

    def test_same_field_locks_when_genuinely_requested_as_output(self):
        generic_catalog = {
            "items": {"item_id": "INTEGER", "title": "TEXT", "tier": "TEXT"},
        }
        question = "What is the tier of item 5?"
        evidence = "tier refers to tier"
        det = extract_deterministic_constraints(question, evidence, generic_catalog)
        self.assertEqual(det["locked_output_columns"], ["tier"])
        self.assertEqual(inspect_n0_alignment("SELECT tier FROM items WHERE item_id = 5", ["tier"], det, generic_catalog), [])
        bad = inspect_n0_alignment("SELECT title FROM items WHERE item_id = 5", ["title"], det, generic_catalog)
        self.assertTrue(any(f["code"] == "N0_OUTPUT_COLUMN_MISMATCH" and f["severity"] == "hard" for f in bad))

    def test_quoted_punctuation_and_partial_multi_output_do_not_overlock(self):
        generic_catalog = {
            "accounts": {"account_id": "INTEGER", "display_name": "TEXT", "score": "INTEGER", "website": "TEXT"},
            "records": {"record_id": "INTEGER", "diagnosis": "TEXT", "age": "INTEGER", "format": "TEXT"},
        }
        # Quoted '?' must not split sentence; "and how much is the score" prevents locking to 1 column
        q_quote = "Which account asked 'How do I reset?' and how much is the score?"
        e_quote = "account refers to display_name"
        det_quote = extract_deterministic_constraints(q_quote, e_quote, generic_catalog)
        self.assertIsNone(det_quote["combined_output_lock"])
        self.assertEqual(det_quote["locked_output_columns"], [])
        findings_q = inspect_n0_alignment(
            "SELECT display_name, score FROM accounts", ["display_name", "score"], det_quote, generic_catalog,
        )
        self.assertFalse(any(f["severity"] == "hard" for f in findings_q))

        # Second request head later in sentence ("... and find the formats")
        q_and_find = "List the names of all items in the group created in 2020 and find the formats."
        e_and_find = "names of all items in the group refers to display_name"
        det_find = extract_deterministic_constraints(q_and_find, e_and_find, generic_catalog)
        self.assertEqual(det_find["locked_output_columns"], [])

        # Two sentences sharing the same entity word ("patient's") requesting 3 total outputs
        q_two_sent = "What is the patient's diagnosis? Also list the patient's ID and age."
        e_two_sent = "patient's diagnosis refers to diagnosis"
        det_two = extract_deterministic_constraints(q_two_sent, e_two_sent, generic_catalog)
        self.assertIsNone(det_two["combined_output_lock"])
        self.assertEqual(det_two["locked_output_columns"], [])
        findings_two = inspect_n0_alignment(
            "SELECT diagnosis, record_id, age FROM records",
            ["diagnosis", "record_id", "age"],
            det_two,
            generic_catalog,
        )
        self.assertFalse(any(f["severity"] == "hard" for f in findings_two))

    def test_ordered_multiple_confirmed_mappings_cover_entire_output(self):
        generic_catalog = {
            "places": {"place_id": "INTEGER", "city": "TEXT", "lat": "REAL", "lng": "REAL"},
        }
        question = "Give the city and coordinates."
        evidence = "city refers to city; coordinates refers to (lat, lng)"
        det = extract_deterministic_constraints(question, evidence, generic_catalog)
        self.assertIsNotNone(det["combined_output_lock"])
        self.assertEqual(det["combined_output_lock"]["expected_columns"], ["city", "lat", "lng"])
        self.assertEqual(
            inspect_n0_alignment("SELECT city, lat, lng FROM places", ["city", "lat", "lng"], det, generic_catalog),
            [],
        )
        too_few = inspect_n0_alignment("SELECT lat, lng FROM places", ["lat", "lng"], det, generic_catalog)
        self.assertTrue(any(f["code"] == "N0_MISSING_OUTPUT_COLUMN" and f["severity"] == "hard" for f in too_few))
        extra = inspect_n0_alignment("SELECT place_id, city, lat, lng FROM places", ["place_id", "city", "lat", "lng"], det, generic_catalog)
        self.assertTrue(any(f["code"] == "N0_EXTRA_OUTPUT_COLUMN" and f["severity"] == "hard" for f in extra))

    def test_incomplete_noun_phrase_bare_comma_and_or_alternative_do_not_lock(self):
        generic_catalog = {
            "teams": {"id": "INTEGER", "name": "TEXT", "age": "INTEGER", "city": "TEXT"},
        }
        # Prefix of larger noun phrase ("team" inside "team name") must not lock id
        det_prefix = extract_deterministic_constraints("Give the team name.", "team means id", generic_catalog)
        self.assertEqual(det_prefix["output_mappings"], [])
        self.assertEqual(det_prefix["locked_output_columns"], [])
        self.assertEqual(inspect_n0_alignment("SELECT name FROM teams", ["name"], det_prefix, generic_catalog), [])

        # Bare comma second item ("Give team name, age.") must not lock width 1
        det_comma = extract_deterministic_constraints("Give team name, age.", "team name refers to name", generic_catalog)
        self.assertIsNone(det_comma["combined_output_lock"])
        self.assertEqual(det_comma["locked_output_columns"], [])
        self.assertFalse(any(
            f["severity"] == "hard"
            for f in inspect_n0_alignment("SELECT name, age FROM teams", ["name", "age"], det_comma, generic_catalog)
        ))

        # Uncovered "or" alternative ("Give the team name or city.") must not lock width 1
        det_or = extract_deterministic_constraints("Give the team name or city.", "team name refers to name", generic_catalog)
        self.assertIsNone(det_or["combined_output_lock"])
        self.assertEqual(det_or["locked_output_columns"], [])
        self.assertFalse(any(
            f["severity"] == "hard"
            for f in inspect_n0_alignment("SELECT name, city FROM teams", ["name", "city"], det_or, generic_catalog)
        ))

        # Qualifier after complete noun phrase still locks validly
        det_qual = extract_deterministic_constraints(
            "Give the location coordinates for the race.",
            "location coordinates refers to (lat, lng)",
            F1_CATALOG,
        )
        self.assertEqual(det_qual["locked_output_columns"], ["lat", "lng"])

    def test_uncovered_sentences_prevent_an_exact_output_lock(self):
        generic_catalog = {
            "teams": {"id": "INTEGER", "name": "TEXT", "city": "TEXT", "year": "INTEGER"},
        }
        fail_closed_questions = [
            "What city hosts the event? Give the team name.",
            "Give the team name. What city hosts the event?",
            "When was the event held? Give the team name.",
            "Give the team name. Where is the event held?",
            "Where was the event held? Give the team name.",
            "Give the team name. Also calculate the averages.",
        ]
        for question in fail_closed_questions:
            det = extract_deterministic_constraints(question, "team name refers to name", generic_catalog)
            self.assertIsNone(det["combined_output_lock"], msg=f"Should fail closed: {question}")
            self.assertEqual(det["locked_output_columns"], [], msg=f"Should not hard-lock width: {question}")
            findings = inspect_n0_alignment("SELECT city, name FROM teams", ["city", "name"], det, generic_catalog)
            self.assertFalse(any(f["severity"] == "hard" for f in findings), msg=f"Unexpected hard block: {question}")

    def test_formula_checks_only_one_named_output_using_the_same_measure(self):
        question = "What are the normalized rating and the regular average rating?"
        evidence = "normalized rating = SUM(overall_rating)/COUNT(id)"
        constraints = extract_deterministic_constraints(question, evidence, EF_CATALOG)
        sql = (
            "SELECT 1.0 * SUM(overall_rating) / COUNT(id) AS normalized_rating, "
            "AVG(overall_rating) AS regular_average_rating FROM Player_Attributes"
        )
        findings = inspect_n0_alignment(sql, ["normalized rating", "regular average rating"], constraints, EF_CATALOG)
        self.assertEqual(findings, [])

    def test_formula_with_arithmetic_outside_ratio_requires_review(self):
        constraints = extract_deterministic_constraints(
            "What is the normalized rating?", "normalized rating = SUM(overall_rating)/COUNT(id)", EF_CATALOG,
        )
        sql = "SELECT 1.0 * SUM(overall_rating) / COUNT(id) + 1 FROM Player_Attributes"
        findings = inspect_n0_alignment(sql, ["normalized rating"], constraints, EF_CATALOG)
        self.assertEqual([(f["code"], f["severity"]) for f in findings], [("N0_FORMULA_AST_UNSUPPORTED", "review")])

    def test_fake_quote_downgraded_and_never_hard_blocks(self):
        question = "List the names of all circuits."
        evidence = ""
        fake_n0 = _make_n0_json(
            question,
            evidence,
            outputs=[{
                "req_id": "out_1",
                "order_index": 0,
                "label": "name",
                "concept": "circuit name",
                "required": True,
                "forbid_extra_context": True,
                "evidence_spans": [{"source": "evidence", "quote": "fabricated quote not in text"}],
                "confidence": "high",
            }],
        )
        res = validate_n0_intent(fake_n0, question, evidence, F1_CATALOG)
        self.assertTrue(res["ok"])
        self.assertEqual(res["intent"]["explicit_outputs"][0]["confidence"], "low")
        self.assertFalse(res["intent"]["explicit_outputs"][0]["spans_grounded"])
        self.assertTrue(any(d["code"] == "UNGROUNDED_SPAN" for d in res["diagnostics"]))
        # Model self-report alone produces NO hard deterministic constraints
        self.assertEqual(res["deterministic_constraints"]["output_mappings"], [])
        findings = inspect_n0_alignment(
            "SELECT name, location FROM circuits",
            ["name", "location"],
            res["deterministic_constraints"],
            F1_CATALOG,
        )
        self.assertEqual(findings, [])

    def test_parallel_output_request_does_not_false_hard_limit(self):
        question = "Where is Malaysian Grand Prix held? Give the city and location coordinates."
        evidence = "location coordinates refers to (lat, lng); Malaysian Grand Prix refers to races.name = 'Malaysian Grand Prix'"
        det = extract_deterministic_constraints(question, evidence, F1_CATALOG)
        self.assertEqual(len(det["output_mappings"]), 1)
        self.assertFalse(det["output_mappings"][0]["exact_count_locked"])
        self.assertTrue(det["output_mappings"][0]["parallel_request_detected"])
        sql = (
            "SELECT DISTINCT c.location, c.lat, c.lng "
            "FROM races r JOIN circuits c ON r.circuitId = c.circuitId "
            "WHERE r.name = 'Malaysian Grand Prix'"
        )
        findings = inspect_n0_alignment(sql, ["location", "lat", "lng"], det, F1_CATALOG)
        self.assertFalse(any(f["severity"] == "hard" for f in findings))

    def test_extra_output_and_same_arity_wrong_column_hard_blocked(self):
        question = "Where is Malaysian Grand Prix held? Give the location coordinates."
        evidence = "location coordinates refers to (lat, lng); Malaysian Grand Prix refers to races.name = 'Malaysian Grand Prix'"
        det = extract_deterministic_constraints(question, evidence, F1_CATALOG)
        self.assertTrue(det["output_mappings"][0]["exact_count_locked"])

        # 3 columns instead of 2 -> hard N0_EXTRA_OUTPUT_COLUMN
        extra_sql = (
            "SELECT DISTINCT c.location, c.lat, c.lng "
            "FROM races r JOIN circuits c ON r.circuitId = c.circuitId "
            "WHERE r.name = 'Malaysian Grand Prix'"
        )
        extra_findings = inspect_n0_alignment(extra_sql, ["location", "lat", "lng"], det, F1_CATALOG)
        self.assertTrue(any(f["code"] == "N0_EXTRA_OUTPUT_COLUMN" and f["severity"] == "hard" for f in extra_findings))

        # Same arity (2 columns) but wrong column (location, lat) instead of (lat, lng) -> hard N0_OUTPUT_COLUMN_MISMATCH
        swapped_sql = (
            "SELECT DISTINCT c.location, c.lat "
            "FROM races r JOIN circuits c ON r.circuitId = c.circuitId "
            "WHERE r.name = 'Malaysian Grand Prix'"
        )
        swap_findings = inspect_n0_alignment(swapped_sql, ["location", "lat"], det, F1_CATALOG)
        self.assertTrue(any(f["code"] == "N0_OUTPUT_COLUMN_MISMATCH" and f["severity"] == "hard" for f in swap_findings))

        # Correct 2 columns (lat, lng) passes cleanly
        good_sql = (
            "SELECT DISTINCT c.lat, c.lng "
            "FROM races r JOIN circuits c ON r.circuitId = c.circuitId "
            "WHERE r.name = 'Malaysian Grand Prix'"
        )
        good_findings = inspect_n0_alignment(good_sql, ["lat", "lng"], det, F1_CATALOG)
        self.assertEqual(good_findings, [])

    def test_n4_does_not_force_back_unrequested_n1_select_column(self):
        question = 'What is the rule of playing card "Benalish Knight"?'
        evidence = "Benalish Knight' is the name of card; rule of playing card refers to format;"
        det = extract_deterministic_constraints(question, evidence, CG_CATALOG)
        n1_with_extra_select = {
            "tables": [{"table": "cards"}, {"table": "legalities"}],
            "columns": [
                {"table": "cards", "column": "name", "roles": ["filter"]},
                {"table": "legalities", "column": "format", "roles": ["select"]},
                {"table": "legalities", "column": "status", "roles": ["select"]},
            ],
            "filters": [{"table": "cards", "column": "name", "operator": "eq", "values": ["Benalish Knight"]}],
            "joins": [{"edge_id": "j1", "left_table": "cards", "left_column": "uuid", "right_table": "legalities", "right_column": "uuid"}],
            "pending": [],
        }
        packet = {"filters": [], "joins": [], "pending": [], "notices": []}
        lower_cat = {t.casefold(): {c.casefold(): k for c, k in cols.items()} for t, cols in CG_CATALOG.items()}
        sql = "SELECT DISTINCT l.format FROM cards c JOIN legalities l ON c.uuid = l.uuid WHERE c.name = 'Benalish Knight'"
        findings = inspect_candidate(sql, ["format"], question, n1_with_extra_select, packet, lower_cat, {}, n0_constraints=det)
        # Removing unrequested legalities.status must NOT trigger N1_OUTPUT_BINDING_CHANGED
        self.assertFalse(any(f["code"] == "N1_OUTPUT_BINDING_CHANGED" for f in findings))
        # Same arity wrong column (status instead of format) must be hard-blocked
        wrong_sql = "SELECT DISTINCT l.status FROM cards c JOIN legalities l ON c.uuid = l.uuid WHERE c.name = 'Benalish Knight'"
        wrong_findings = inspect_candidate(wrong_sql, ["status"], question, n1_with_extra_select, packet, lower_cat, {}, n0_constraints=det)
        self.assertTrue(any(f["code"] == "N0_OUTPUT_COLUMN_MISMATCH" and f["severity"] == "hard" for f in wrong_findings))

    def test_explicit_formula_wrong_denominator_and_unrelated_avg_allowed(self):
        question = "From 2010 to 2015, what was the average overall rating of players who are higher than 170?"
        evidence = (
            "from 2010 to 2015 refers to strftime('%Y', date) >= '2010' AND <= '2015'; "
            "average overall rating = SUM(t2.overall_rating)/ COUNT(t2.id); "
            "higher than 170 refers to Player.height > 170;"
        )
        det = extract_deterministic_constraints(question, evidence, EF_CATALOG)
        self.assertEqual(len(det["formula_constraints"]), 1)

        # AVG override -> hard
        avg_sql = (
            "SELECT AVG(pa.overall_rating) AS average_overall_rating "
            "FROM Player p JOIN Player_Attributes pa ON p.player_api_id = pa.player_api_id "
            "WHERE p.height > 170"
        )
        avg_findings = inspect_n0_alignment(avg_sql, ["average_overall_rating"], det, EF_CATALOG)
        self.assertTrue(any(f["code"] == "N0_EXPLICIT_FORMULA_AVG_OVERRIDE" and f["severity"] == "hard" for f in avg_findings))

        # Wrong denominator COUNT(overall_rating) instead of COUNT(id) -> hard
        wrong_den_sql = (
            "SELECT CAST(SUM(pa.overall_rating) AS REAL) / COUNT(pa.overall_rating) AS average_overall_rating "
            "FROM Player p JOIN Player_Attributes pa ON p.player_api_id = pa.player_api_id "
            "WHERE p.height > 170"
        )
        den_findings = inspect_n0_alignment(wrong_den_sql, ["average_overall_rating"], det, EF_CATALOG)
        self.assertTrue(any(f["code"] == "N0_EXPLICIT_FORMULA_DENOMINATOR_MISMATCH" and f["severity"] == "hard" for f in den_findings))

        # Correct formula + another unrelated output using legitimate AVG(p.weight) -> passes!
        mixed_sql = (
            "SELECT CAST(SUM(pa.overall_rating) AS REAL) / COUNT(pa.id) AS average_overall_rating, "
            "AVG(p.weight) AS avg_weight "
            "FROM Player p JOIN Player_Attributes pa ON p.player_api_id = pa.player_api_id "
            "WHERE p.height > 170"
        )
        mixed_findings = inspect_n0_alignment(mixed_sql, ["average_overall_rating", "avg_weight"], det, EF_CATALOG)
        self.assertFalse(any(f["severity"] == "hard" for f in mixed_findings))

        # Unsupported CTE indirection degrades to review, not hard block
        cte_sql = (
            "WITH agg AS (SELECT CAST(SUM(pa.overall_rating) AS REAL) / COUNT(pa.id) AS val "
            "FROM Player p JOIN Player_Attributes pa ON p.player_api_id = pa.player_api_id) "
            "SELECT val FROM agg"
        )
        cte_findings = inspect_n0_alignment(cte_sql, ["val"], det, EF_CATALOG)
        self.assertFalse(any(f["severity"] == "hard" for f in cte_findings))
        self.assertTrue(any(f["code"] == "N0_FORMULA_AST_UNSUPPORTED" and f["severity"] == "review" for f in cte_findings))

    def test_n1_parse_new_backward_compatibility(self):
        plan_with_trace = json.dumps({
            "tables": [{"table": "races"}],
            "columns": [{"table": "races", "column": "name", "roles": ["filter"], "req_ids": ["flt_1"], "binding_basis": "explicit_request"}],
            "filters": [{"table": "races", "column": "name", "operator": "eq", "values": ["Malaysian Grand Prix"], "req_ids": ["flt_1"]}],
            "joins": [],
            "pending": [],
        })
        # Strict legacy mode rejects extra N0 trace keys
        _, _, legacy_issues = parse_new(plan_with_trace, F1_CATALOG)
        self.assertTrue(legacy_issues)
        # N0 compat mode accepts valid trace keys
        _, _, compat_issues = parse_new(plan_with_trace, F1_CATALOG, allow_n0_trace=True, valid_req_ids={"flt_1"})
        self.assertEqual(dict(compat_issues), {})

    def test_multi_interpretation_preserved_without_forging_resolution(self):
        question = "What is the ratio of merged Unified School District schools in Orange County to merged Elementary School District schools?"
        evidence = "Elementary School District refers to DOC = 52; Unified School District refers to DOC = 54."
        raw = _make_n0_json(
            question,
            evidence,
            filters=[{
                "req_id": "flt_county", "concept": "county", "scope_ambiguous": True,
                "evidence_spans": [{"source": "question", "quote": "in Orange County"}],
                "confidence": "medium",
            }],
            interps=[
                {
                    "interp_id": "interp_1",
                    "summary": "Orange County applies to both numerator and denominator",
                    "overrides": [{"req_id": "flt_county", "scope_target": "both_branches"}],
                    "supporting_spans": [{"source": "question", "quote": "in Orange County"}],
                    "verifiability": "ambiguous_semantics",
                },
                {
                    "interp_id": "interp_2",
                    "summary": "Orange County applies only to numerator",
                    "overrides": [{"req_id": "flt_county", "scope_target": "numerator"}],
                    "supporting_spans": [{"source": "question", "quote": "Unified School District schools in Orange County"}],
                    "verifiability": "ambiguous_semantics",
                },
            ],
            pending=[{
                "amb_id": "amb_1",
                "kind": "scope_ambiguity",
                "target_req_ids": ["flt_county"],
                "competing_interp_ids": ["interp_1", "interp_2"],
                "reason": "Qualifier 'in Orange County' scope across branches is not disambiguated by text.",
                "resolution_policy": "hold_pending",
            }],
            working_id="interp_1",
        )
        res = validate_n0_intent(raw, question, evidence, {"schools": {"County": "TEXT", "StatusType": "TEXT", "DOC": "TEXT"}})
        self.assertTrue(res["ok"])
        self.assertEqual(res["intent"]["working_interpretation_id"], "interp_1")
        self.assertEqual(res["intent"]["alternative_interpretation_ids"], ["interp_2"])
        self.assertEqual(len(res["intent"]["interpretations"]), 2)
        self.assertEqual(res["intent"]["pending_ambiguities"][0]["resolution_policy"], "hold_pending")

    def test_verified_target_binding_diagnostic_d24_0440_pattern(self):
        n2_packet = {
            "filters": [{
                "id": "filter:0",
                "binding": {"table": "foreign_data", "column": "name", "operator": "eq", "values": ["A Pedra Fellwar"]},
                "status": "observed",
                "value_checks": [{"proposed": "A Pedra Fellwar", "status": "present_in_column", "exact_count": 1}],
            }],
            "joins": [],
            "pending": [],
            "notices": [],
        }
        n3_record = {
            "decisions": [{
                "entry_id": "exp-cg-localized-card-title-rebind",
                "decision": "pending",
                "reason_code": "PENDING_CROSS_COLUMN_UNVERIFIED",
                "verifiable_target": {
                    "target_kind": "cross_column_rebind",
                    "source_column": "cards.name",
                    "target_column": "foreign_data.name",
                },
            }],
        }
        diags = detect_verified_target_binding_diagnostics(n2_packet, n3_record)
        self.assertEqual(len(diags), 1)
        self.assertEqual(diags[0]["kind"], "verified_target_binding_preserved")
        self.assertFalse(diags[0]["counts_as_n0_or_bm25_fix"])


class TestN0PipelineAndNodeFlow(unittest.TestCase):
    def test_stage_whitelist_on_handler_for(self):
        class LegacyBatch:
            questions = {"D24-0868": {}}
            arms = ("M1",)
            def execute(self, book, arm, stage):
                return {"status": "done", "stage": stage}

        class N0Batch(LegacyBatch):
            stages = ("N0", "N1", "N2", "N3", "N4", "N5", "N6")

        with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(LegacyBatch())) as srv:
            t = Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(Request(f"http://127.0.0.1:{srv.server_port}/stage/D24-0868/M1/N0", method="POST"))
                self.assertEqual(ctx.exception.code, 404)
            finally:
                srv.shutdown()
                t.join()

        with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(N0Batch())) as srv:
            t = Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                with urlopen(Request(f"http://127.0.0.1:{srv.server_port}/stage/D24-0868/M1/N0", method="POST")) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(json.loads(resp.read())["stage"], "N0")
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(Request(f"http://127.0.0.1:{srv.server_port}/stage/D24-0868/M1/N9", method="POST"))
                self.assertEqual(ctx.exception.code, 404)
            finally:
                srv.shutdown()
                t.join()

    def test_degradation_isolation_and_real_sqlite_probe_with_mock_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            runtime_db = tmp_dir / "runtime.sqlite"
            publish_release(DEFAULT_RULES_PATH, runtime_db, "n3-qm-shadow-test", channel="shadow_only")

            call_log = []
            n4_with_n0_calls = {"D24-0868": 0}

            def mock_generate(key, prompt, question, schema, grounding=None):
                cid = question["book_id"]
                if schema is None:
                    call_log.append(("N0", cid))
                    if cid == "D24-0366":
                        # Trigger N0 degradation (invalid JSON)
                        return {"status": "response", "finish_reason": "stop", "content": "{not valid json"}
                    return {
                        "status": "response",
                        "finish_reason": "stop",
                        "content": _make_n0_json(
                            question["question"],
                            question["evidence"],
                            outputs=[
                                {"req_id": "out_1", "order_index": 0, "label": "lat", "concept": "lat", "required": True, "forbid_extra_context": True, "evidence_spans": [{"source": "evidence", "quote": "location coordinates refers to (lat, lng)"}], "confidence": "high"},
                                {"req_id": "out_2", "order_index": 1, "label": "lng", "concept": "lng", "required": True, "forbid_extra_context": True, "evidence_spans": [{"source": "evidence", "quote": "location coordinates refers to (lat, lng)"}], "confidence": "high"},
                            ],
                        ),
                    }
                if "schema_keys" in (grounding or {}):
                    arm_tag = "with_n0" if ("n0_intent" in grounding or "n0_verified_constraints" in grounding) else "no_n0"
                    call_log.append(("N1", cid, arm_tag))
                    if cid == "D24-0868":
                        # Deliberately give different N1 filter values per arm to verify isolated fresh N2 probing
                        val = "Malaysian Grand Prix" if arm_tag == "with_n0" else "Malaysia GP"
                        plan = {
                            "tables": [{"table": "races"}, {"table": "circuits"}],
                            "columns": [
                                {"table": "races", "column": "name", "roles": ["filter"]},
                                {"table": "circuits", "column": "lat", "roles": ["select"]},
                                {"table": "circuits", "column": "lng", "roles": ["select"]},
                            ],
                            "filters": [{"table": "races", "column": "name", "operator": "eq", "values": [val]}],
                            "joins": [{"edge_id": "j1", "left_table": "races", "left_column": "circuitId", "right_table": "circuits", "right_column": "circuitId"}],
                            "pending": [],
                        }
                    else:
                        plan = {
                            "tables": [{"table": "cards"}, {"table": "legalities"}],
                            "columns": [
                                {"table": "cards", "column": "name", "roles": ["filter"]},
                                {"table": "legalities", "column": "format", "roles": ["select"]},
                            ],
                            "filters": [{"table": "cards", "column": "name", "operator": "eq", "values": ["Benalish Knight"]}],
                            "joins": [{"edge_id": "j1", "left_table": "cards", "left_column": "uuid", "right_table": "legalities", "right_column": "uuid"}],
                            "pending": [],
                        }
                    return {"status": "response", "finish_reason": "stop", "content": json.dumps(plan)}

                # N4 mock
                has_n0 = "n0_verified_constraints" in (grounding or {})
                call_log.append(("N4", cid, "with_n0" if has_n0 else "no_n0"))
                if cid == "D24-0868":
                    if has_n0:
                        n4_with_n0_calls[cid] += 1
                        if n4_with_n0_calls[cid] == 1:
                            # Attempt 1: extra column -> should be rejected by N0 guard
                            return {
                                "status": "response",
                                "finish_reason": "stop",
                                "content": json.dumps({
                                    "sql": "SELECT DISTINCT c.location, c.lat, c.lng FROM races r JOIN circuits c ON r.circuitId = c.circuitId WHERE r.name = 'Malaysian Grand Prix'",
                                    "outputs": ["location", "lat", "lng"],
                                }),
                            }
                        # Attempt 2: fixed 2 columns
                        return {
                            "status": "response",
                            "finish_reason": "stop",
                            "content": json.dumps({
                                "sql": "SELECT DISTINCT c.lat, c.lng FROM races r JOIN circuits c ON r.circuitId = c.circuitId WHERE r.name = 'Malaysian Grand Prix'",
                                "outputs": ["lat", "lng"],
                            }),
                        }
                    return {
                        "status": "response",
                        "finish_reason": "stop",
                        "content": json.dumps({
                            "sql": "SELECT DISTINCT c.location, c.lat, c.lng FROM races r JOIN circuits c ON r.circuitId = c.circuitId WHERE r.name = 'Malaysian Grand Prix'",
                            "outputs": ["location", "lat", "lng"],
                        }),
                    }
                # D24-0366: even when N0 degraded, deterministic constraints still pass through!
                return {
                    "status": "response",
                    "finish_reason": "stop",
                    "content": json.dumps({
                        "sql": "SELECT DISTINCT l.format FROM cards c JOIN legalities l ON c.uuid = l.uuid WHERE c.name = 'Benalish Knight'",
                        "outputs": ["format"],
                    }),
                }

            trace_path = tmp_dir / "trace.json"
            batch = PairedN0ExperimentReplay(
                "mock-key",
                trace_path,
                cohort=("D24-0868", "D24-0366"),
                runtime_db=runtime_db,
                release_id="n3-qm-shadow-test",
                generate_fn=mock_generate,
            )

            # Run through real Node @horsecoder/flow if node is available, else direct stage loop
            if shutil.which("node") and N0_GRAPH_PATH.is_file():
                run_n0_paired_flow(batch, workers=1, stage_timeout_ms=60000)
            else:
                for cid in batch.cohort:
                    for arm in batch.arms:
                        for stage in batch.stages:
                            batch.execute(cid, arm, stage)

            # 1. Control arm no_n0 NEVER called N0
            self.assertEqual([c for c in call_log if c[0] == "N0"], [("N0", "D24-0868"), ("N0", "D24-0366")])
            self.assertEqual(batch.state["cases"]["D24-0868"]["no_n0"]["N0"]["status"], "not_applicable")

            # 2. Both arms ran fresh N2 probes and kept N2 packets isolated per (case_id, arm)
            n2_no = batch.state["cases"]["D24-0868"]["no_n0"]["N2"]
            n2_with = batch.state["cases"]["D24-0868"]["with_n0"]["N2"]
            self.assertEqual(n2_no["source"], "fresh_n2_probe")
            self.assertEqual(n2_with["source"], "fresh_n2_probe")
            self.assertNotEqual(n2_no["n1_sha256"], n2_with["n1_sha256"])
            self.assertEqual(n2_no["filters"][0]["proposed"]["values"], ["Malaysia GP"])
            self.assertEqual(n2_with["filters"][0]["proposed"]["values"], ["Malaysian Grand Prix"])

            # 3. D24-0868 with_n0 recorded both first_attempt_sql and repaired final_sql
            n4_with = batch.state["cases"]["D24-0868"]["with_n0"]["N4"]
            self.assertEqual(len(n4_with["attempts"]), 2)
            self.assertIn("c.location", n4_with["first_attempt_sql"])
            self.assertNotIn("c.location", n4_with["final_sql"])
            self.assertEqual(batch.state["cases"]["D24-0868"]["with_n0"]["N6"]["outcome"], "delivered")

            # 4. D24-0366 degraded N0 did NOT block pipeline, and deterministic constraints survived
            n0_deg = batch.state["cases"]["D24-0366"]["with_n0"]["N0"]
            self.assertTrue(n0_deg["degraded"])
            self.assertEqual(n0_deg["degraded_reason"], "N0_CONTRACT_INVALID")
            self.assertEqual(n0_deg["deterministic_constraints"]["locked_output_columns"], ["format"])
            self.assertEqual(batch.state["cases"]["D24-0366"]["with_n0"]["N6"]["outcome"], "delivered")

            batch.save()
            report = build_n0_scored_report(trace_path, historical_direct_path=None)
            example = report["cases"]["D24-0868"]["arms"]["with_n0"]
            self.assertEqual(example["first_attempt_ex"], 0)
            self.assertEqual(example["scoring"]["ex"], 1)
            self.assertEqual(example["execution"]["sample_rows"], [[2.76083, 101.738]])
            self.assertTrue(any(f["code"] == "N0_EXTRA_OUTPUT_COLUMN" for f in example["n4_attempt_findings"][0]))


if __name__ == "__main__":
    unittest.main()
