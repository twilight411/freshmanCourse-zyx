import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from bird_dev2024_n1_experiment import DB_ROOT, schema_keys
from bird_dev2024_n1_score import exact_catalog
from bird_dev2024_n2_replay import replay
from n2_binding_probe import parse_advisory, probe_plan


class N2BindingProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_id = "european_football_2"
        cls.catalog = exact_catalog(cls.db_id)
        cls.path = DB_ROOT / cls.db_id / f"{cls.db_id}.sqlite"
        cls.keys = schema_keys(cls.db_id, cls.catalog)

    def league(self, question, proposed="Premier League"):
        result = probe_plan(
            self.path, db_id=self.db_id, catalog=self.catalog, keys=self.keys, question=question,
            plan={"filters": [{"table": "League", "column": "name", "operator": "eq", "values": [proposed]}],
                  "joins": [], "pending": []},
        )
        return result["filters"][0]["values"][0]

    def test_registered_aliases_have_one_verified_catalog_match(self):
        for question in ("How many matches in the English Premier League?", "英超有多少场比赛？"):
            with self.subTest(question=question):
                result = self.league(question)
                self.assertEqual(result["status"], "verified_alias")
                self.assertEqual(result["stored_value"], "England Premier League")

    def test_naked_and_coordinated_roles_are_ambiguous(self):
        for question in ("How many matches in the Premier League?", "Compare English and Scottish Premier League."):
            with self.subTest(question=question):
                result = self.league(question, "England Premier League")
                self.assertEqual(result["reason"], "LEAGUE_COUNTRY_AMBIGUOUS")
                self.assertEqual({x["country"] for x in result["candidates"]}, {"England", "Scotland"})
                self.assertNotIn("stored_value", result)

    def test_literal_match_for_wrong_country_does_not_pass(self):
        result = self.league("Matches in the Scotland Premier League", "England Premier League")
        self.assertEqual(result["exact_count"], 1)
        self.assertEqual(result["reason"], "N1_LEAGUE_CONFLICT")
        self.assertNotIn("stored_value", result)

    def test_exact_miss_and_positive_observation_are_not_verification(self):
        self.assertEqual(self.league("Matches in Imaginary League", "Imaginary League")["status"], "no_match")
        self.assertEqual(self.league("List matches", "England Premier League")["status"], "present_in_column")

    def test_unsuitable_n1_stops_before_probe(self):
        def unexpected(*_):
            self.fail("N2 must block before probing")

        for event, reason in (
            ({}, "N1_NO_RESPONSE"),
            ({"status": "response", "finish_reason": "length", "content": "{"}, "N1_INCOMPLETE"),
            ({"status": "response", "finish_reason": "stop", "content": "{"}, "N1_CONTRACT_INVALID"),
        ):
            with self.subTest(event=event):
                self.assertEqual(replay(event, {}, self.catalog, unexpected)["reason"], reason)

    def test_composite_join_is_probed_as_a_group(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "two-keys.sqlite"
            conn = sqlite3.connect(path)
            try:
                conn.executescript(
                    "CREATE TABLE parent(a,b, PRIMARY KEY (a,b));"
                    "CREATE TABLE child(x,y, FOREIGN KEY(x,y) REFERENCES parent(a,b));"
                    "INSERT INTO parent VALUES(1,10),(1,20),(2,30);"
                    "INSERT INTO child VALUES(1,10),(1,10),(1,30),(2,30),(NULL,30);"
                )
            finally:
                conn.close()
            keys = {"child": {"foreign_keys": [{"from_columns": ["x", "y"], "to_table": "parent",
                                                 "to_columns": ["a", "b"]}]}}
            catalog = {"child": {"x", "y"}, "parent": {"a", "b"}}
            edge = {"edge_id": "j1", "left_table": "child", "right_table": "parent"}
            plan = {"joins": [{**edge, "left_column": "x", "right_column": "a"},
                              {**edge, "left_column": "y", "right_column": "b"}],
                    "filters": [], "pending": []}
            joint = probe_plan(path, db_id="fixture", catalog=catalog, keys=keys, plan=plan, question="")["joins"][0]
            self.assertEqual(joint["left_matched_rows"], 3)
            self.assertEqual(joint["observed_cardinality"], "n-1")
            self.assertEqual(joint["declared_key"], "declared_composite")
            self.assertEqual(joint["semantic_status"], "unverified")
            plan["joins"].pop()
            partial = probe_plan(path, db_id="fixture", catalog=catalog, keys=keys, plan=plan, question="")["joins"][0]
            self.assertEqual(partial["declared_key"], "partial_declared_composite")
            self.assertEqual(partial["status"], "needs_review")

    def test_match_country_is_not_player_nationality(self):
        plan = {"filters": [], "pending": [],
                "joins": [{"edge_id": "j1", "left_table": "Match", "left_column": "country_id",
                           "right_table": "Country", "right_column": "id"}]}
        result = probe_plan(self.path, db_id=self.db_id, catalog=self.catalog, keys=self.keys, plan=plan,
                            question="State the name of players who came from Belgium.")
        self.assertEqual(result["joins"][0]["semantic_status"], "unverified")
        self.assertIn("PLAYER_NATIONALITY_UNSUPPORTED_BY_MATCH_COUNTRY", result["notices"])

    def test_advisory_contract_rejects_repairs_and_untrusted_ids(self):
        binding_id = "filter:0"
        proposed = {"binding_id": binding_id, "action": "suggest_candidate",
                    "candidate_id": "f0_c0", "question_quote": "English Premier League"}
        args = {"binding_id": binding_id, "allowed_candidates": {"f0_c0"},
                "question": "How many matches in the English Premier League?"}
        self.assertEqual(parse_advisory(json.dumps(proposed), **args), proposed)
        bad = [
            "```json\n" + json.dumps(proposed) + "\n```",
            json.dumps({**proposed, "candidate_id": "England Premier League"}),
            json.dumps({**proposed, "question_quote": "England Premier League"}),
            json.dumps({**proposed, "verified": True}),
            json.dumps({**proposed, "action": "suggest_rebind", "candidate_id": None}),
            '{"binding_id":"filter:0","binding_id":"filter:0","action":"leave_pending","candidate_id":null,"question_quote":null}',
        ]
        for text in bad:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_advisory(text, **args)


if __name__ == "__main__":
    unittest.main()
