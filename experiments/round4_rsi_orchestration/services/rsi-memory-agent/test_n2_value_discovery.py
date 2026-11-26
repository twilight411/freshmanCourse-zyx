from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from n2_binding_probe import probe_plan


class ValueDiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "fixture.sqlite"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("CREATE TABLE races(name TEXT, race_date TEXT, marker TEXT);")
            db.executemany("INSERT INTO races VALUES (?,?,?)", [
                ("Australian Grand Prix", "2024-03-24 15:00:00", None),
                ("Australian Grand Prix", "2023-04-02 15:00:00", "NULL"),
                ("British Grand Prix", "2024-07-07 15:00:00", "null"),
                ("London Grand Prix", "2025-07-07 15:00:00", "Null"),
                ("Belgian Grand Prix", "2024-07-28 14:00:00", r"\N"),
                ("Bahrain Grand Prix", "2024-03-02 16:00:00", ""),
            ])

    def search(self, column, operator, values, question):
        plan = {"filters": [{"table": "races", "column": column, "operator": operator, "values": values}],
                "joins": [], "pending": []}
        return probe_plan(
            self.path, db_id="formula_1", catalog={"races": {"name", "race_date", "marker"}},
            keys={}, plan=plan, question=question,
        )["filters"][0]

    def test_sql_null_and_case_variants_are_separate(self):
        item = self.search("marker", "is_null", [], "Which races have a missing marker?")
        evidence = item["missing_value_probe"]
        self.assertEqual(item["matching_rows"], 1)
        self.assertEqual(evidence["text_null_case_variants"], 3)
        self.assertEqual(evidence["backslash_n_case_variants"], 1)
        self.assertEqual(set(evidence["stored_variants"]["values"]), {"NULL", "null", "Null", r"\N", ""})

    def test_calendar_day_and_stored_timestamp(self):
        item = self.search("race_date", "eq", ["2024/3/24"], "Which race ran on 2024/3/24?")
        profile = item["date_probe"]
        self.assertEqual(profile["status"], "day_format_supported")
        self.assertEqual(profile["canonical_days"], ["2024-03-24"])
        self.assertEqual(profile["raw_representations_on_bound_days"]["values"], ["2024-03-24 15:00:00"])
        self.assertEqual(item["values"][0]["exact_count"], 0)

    def test_mixed_unparseable_storage_stays_unresolved(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE races SET race_date='2024/3/24' WHERE name='British Grand Prix'")
        item = self.search("race_date", "eq", ["2024-03-24"], "What race ran on 2024-03-24?")
        self.assertEqual(item["date_probe"]["status"], "needs_review")
        self.assertEqual(item["date_probe"]["unparsed"], 1)

    def test_distinct_race_alias_ignores_repeated_seasons(self):
        item = self.search("name", "eq", ["Australian GP"], "Who won the Australian GP in 2024?")
        proposed = item["values"][0]
        self.assertEqual(proposed["status"], "verified_alias")
        self.assertEqual(proposed["stored_value"], "Australian Grand Prix")
        self.assertEqual(proposed["distinct_probe"]["values"], ["Australian Grand Prix"])

    def test_generic_search_does_not_choose_a_candidate(self):
        item = self.search("name", "eq", ["Grand Prix"], "Who won the Grand Prix?")
        proposed = item["values"][0]
        self.assertEqual(proposed["status"], "needs_review")
        self.assertGreater(len(proposed["candidates"]), 1)
        self.assertNotIn("stored_value", proposed)


if __name__ == "__main__":
    unittest.main()
