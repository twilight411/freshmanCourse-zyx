from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from n4_recovery_checks import validate_memory
from n4_recovery_memory import activate


class ScopedRecoveryTest(unittest.TestCase):
    schema = {
        "races": {"raceid": "INT", "name": "TEXT", "year": "INT", "circuitid": "INT"},
        "circuits": {"circuitid": "INT", "name": "TEXT"},
        "results": {"raceid": "INT", "driverid": "INT", "statusid": "INT"},
        "player_attributes": {"balance": "INT", "potential": "INT"},
        "yearmonth": {"customerid": "INT", "date": "TEXT", "consumption": "INT"},
        "molecule": {"molecule_id": "TEXT"}, "atom": {"molecule_id": "TEXT", "element": "TEXT"},
    }
    event_name = "Canadian Grand Prix"

    def check(self, query, *rules):
        return {item["code"] for item in validate_memory(query, self.schema, list(rules))}

    def test_verified_event_field_and_not_venue_or_incomplete_or(self):
        rule = {"id": "event", "kind": "literal", "table": "races", "column": "name", "values": [self.event_name]}
        self.assertIn("event", self.check("SELECT MIN(year) FROM races r JOIN circuits c USING(circuitid) "
                                          "WHERE c.name='Canadian Grand Prix'", rule))
        self.assertNotIn("event", self.check("SELECT MIN(year) FROM races WHERE name='Canadian Grand Prix'", rule))
        self.assertIn("event", self.check("SELECT MIN(year) FROM races WHERE name='Canadian Grand Prix' OR year=2019", rule))
        rule["refuted_binding"] = {"table": "circuits", "column": "name", "value": "Canadian Grand Prix Circuit"}
        self.assertIn("event", self.check("SELECT MIN(year) FROM races r JOIN circuits c USING(circuitid) "
                                          "WHERE r.name='Canadian Grand Prix' AND c.name='Canadian Grand Prix Circuit'", rule))

    def test_outer_count_is_not_limited_by_unrelated_driver_subquery(self):
        rule = {"id": "event_scope", "kind": "event_count", "event": self.event_name}
        self.assertIn("event_scope", self.check(
            "SELECT COUNT(*) FROM results WHERE driverid=(SELECT driverid FROM results JOIN races USING(raceid) "
            "WHERE name='Canadian Grand Prix' LIMIT 1)", rule))
        self.assertNotIn("event_scope", self.check(
            "SELECT COUNT(*) FROM results WHERE raceid IN "
            "(SELECT raceid FROM races WHERE name='Canadian Grand Prix')", rule))
        self.assertNotIn("event_scope", self.check(
            "WITH filtered AS (SELECT results.driverid FROM results JOIN races USING(raceid) "
            "WHERE name='Canadian Grand Prix') SELECT COUNT(*) FROM filtered", rule))

    def test_max_must_share_requested_filter(self):
        rule = {"id": "max", "kind": "filtered_max", "potential": "61"}
        self.assertIn("max", self.check(
            "SELECT balance FROM player_attributes WHERE potential=61 "
            "AND balance=(SELECT MAX(balance) FROM player_attributes)", rule))
        self.assertNotIn("max", self.check(
            "WITH pop AS (SELECT balance FROM player_attributes WHERE potential=61) SELECT MAX(balance) FROM pop", rule))

    def test_annual_measure_is_grouped_by_customer(self):
        rule = {"id": "annual", "kind": "annual_customer", "compare_years": False}
        self.assertIn("annual", self.check(
            "SELECT COUNT(DISTINCT customerid) FROM yearmonth WHERE Date='2012' AND consumption < 30000", rule))
        self.assertIn("annual", self.check("SELECT SUM(consumption) FROM yearmonth", rule))
        self.assertNotIn("annual", self.check(
            "SELECT count(*) FROM (SELECT customerid FROM yearmonth WHERE SUBSTR(Date,1,4)='2012' "
            "GROUP BY customerid HAVING SUM(consumption)<30000)", rule))

    def test_atom_join_can_repeat_molecules(self):
        rule = {"id": "molecule", "kind": "molecule_count"}
        self.assertIn("molecule", self.check("SELECT COUNT(*) FROM molecule JOIN atom USING(molecule_id)", rule))
        self.assertNotIn("molecule", self.check(
            "SELECT COUNT(DISTINCT molecule.molecule_id) FROM molecule JOIN atom USING(molecule_id)", rule))
        self.assertNotIn("molecule", self.check(
            "SELECT COUNT(*) FROM molecule m WHERE EXISTS(SELECT 1 FROM atom a WHERE a.molecule_id=m.molecule_id)", rule))

    def test_zero_hit_rebind_requires_unique_case_variant_on_allowed_column(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "values.sqlite"
            item = {"binding": {"table": "frpm", "column": "Charter Funding Type", "operator": "eq"},
                    "value_checks": [{"status": "no_match", "exact_count": 0, "proposed": "Directly Funded"}]}
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE frpm("Charter Funding Type" TEXT)')
                db.execute("INSERT INTO frpm VALUES('Directly funded')")
            result = activate(path, "snapshot", "california_schools", "Count schools", "", {"filters": [item]})
            self.assertEqual(result[0]["values"], ["Directly funded"])
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("INSERT INTO frpm VALUES('DIRECTLY FUNDED')")
            self.assertEqual(activate(path, "snapshot", "california_schools", "Count schools", "", {"filters": [item]}), [])


if __name__ == "__main__":
    unittest.main()
