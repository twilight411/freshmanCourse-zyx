import unittest

from n4_binding_guard import evidence_packet, inspect_candidate, parse_model_sql


class BindingGuardTest(unittest.TestCase):
    schema = {"applicants": {"id": "INT", "name": "TEXT", "status": "TEXT", "opened": "TEXT"},
              "applications": {"owner_id": "INT", "editor_id": "INT"}}
    owner = {"edge_id": "j1", "left_table": "applications", "left_column": "owner_id",
             "right_table": "applicants", "right_column": "id"}
    schema_keys = {"applications": {"foreign_keys": [
        {"to_table": "applicants", "from_columns": ["owner_id"], "to_columns": ["id"]},
        {"to_table": "applicants", "from_columns": ["editor_id"], "to_columns": ["id"]},
    ]}}

    def inspect(self, sql, outputs=None, question="List the names", filters=(), joins=()):
        dag = {"columns": [{"table": "applicants", "column": "name", "roles": ["select"]}], "pending": []}
        packet = evidence_packet(dag, {"filters": filters, "joins": joins, "notices": []})
        return {item["code"]: item["severity"] for item in inspect_candidate(
            sql, outputs if outputs is not None else ["name"], question, dag, packet, self.schema, self.schema_keys,
        )}

    def test_projection_check_is_separate_from_filters(self):
        got = self.inspect("SELECT id FROM applicants WHERE name='Sam'")
        self.assertEqual(got["N1_OUTPUT_BINDING_CHANGED"], "review")
        got = self.inspect("SELECT COUNT(*), MIN(id) FROM applicants", ["count", "id"], "How many applicants?")
        self.assertEqual(got["COUNT_QUESTION_OUTPUT"], "hard")
        got = self.inspect("SELECT id, name FROM applicants")
        self.assertEqual(got["OUTPUT_ARITY"], "hard")

    def test_zero_hits_preserve_observation_and_confirmed_alias_blocks_old_literal(self):
        check = {"binding_id": "filter:0", "status": "no_match",
                 "proposed": {"table": "applicants", "column": "status", "operator": "eq", "values": ["Open "]},
                 "values": [{"proposed_value": "Open ", "status": "no_match", "exact_count": 0}]}
        query = "SELECT name FROM applicants WHERE status = 'Open '"
        self.assertEqual(self.inspect(query, filters=[check])["ZERO_HIT_LITERAL_REUSED"], "review")
        check["status"] = "value_verified"
        check["values"][0].update(status="verified_alias", stored_value="Open")
        self.assertEqual(self.inspect(query, filters=[check])["REFUTED_ALIAS_REUSED"], "hard")
        self.assertNotIn("REFUTED_ALIAS_REUSED",
                         self.inspect("SELECT name FROM applicants WHERE status = 'Open'", filters=[check]))
        self.assertEqual(self.inspect("SELECT name FROM applicants", filters=[check])["N2_FILTER_NOT_LOCATED"], "review")

    def test_clearly_absent_storage_form_detects_raw_date_equality(self):
        check = {
            "binding_id": "filter:0", "status": "no_match",
            "proposed": {"table": "applicants", "column": "opened", "operator": "eq", "values": ["2012-02-22"]},
            "values": [{"proposed_value": "2012-02-22", "status": "no_match", "exact_count": 0}],
            "date_probe": {"status": "day_format_supported", "canonical_days": ["2012-02-22"], "noncanonical": 1,
                           "raw_representations_on_bound_days": {"status": "ok", "values": ["2012-02-22 11:00:00"]}},
        }
        self.assertEqual(self.inspect("SELECT name FROM applicants WHERE opened='2012-02-22'",
                                      filters=[check])["RAW_DATE_MISSES_STORED_TIMESTAMP"], "hard")
        self.assertNotIn("RAW_DATE_MISSES_STORED_TIMESTAMP",
                         self.inspect("SELECT name FROM applicants WHERE DATE(opened)='2012-02-22'", filters=[check]))

    def test_join_aliases_normalize_and_alternate_fk_is_reviewable(self):
        check = {"binding_id": "join:j1", "proposed": [self.owner], "status": "overlap_observed",
                 "declared_key": "declared_single"}
        template = "SELECT p.name FROM applicants p JOIN applications a ON p.id=a.{}"
        self.assertNotIn("JOIN_KEY_CHANGED", self.inspect(template.format("owner_id"), joins=[check]))
        self.assertEqual(self.inspect(template.format("editor_id"), joins=[check])["JOIN_KEY_CHANGED"], "review")

    def test_sql_response_does_not_silently_accept_duplicate_or_extra_json(self):
        with self.assertRaises(ValueError):
            parse_model_sql('{"sql":"SELECT 1","outputs":["x"],"sql":"SELECT 2"}')
        with self.assertRaises(ValueError):
            parse_model_sql('{"sql":"SELECT 1","outputs":["x"]} {}')


if __name__ == "__main__":
    unittest.main()
