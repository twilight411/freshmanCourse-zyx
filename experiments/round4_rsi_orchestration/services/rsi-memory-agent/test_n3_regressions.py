"""Replay the three audited regressions without model or network calls."""

import hashlib
import json
from pathlib import Path
import unittest

from memory_checks import check_selected_memory, g04_join_path_id, probe_g04_join_path
from n3_memory import load_n3_memory, select_n3_memory
from sqlite_scoring import grade_sql_pair, run_readonly


ROOT = Path(__file__).resolve().parents[3]
AUDIT = ROOT / "RSI" / "audit"
DB_ROOT = ROOT / "data" / "bird-dev" / "dev_databases"
FINANCIAL_TABLES = {"district", "account", "trans", "disp", "card", "loan", "client"}
DEBIT_TABLES = {"transactions_1k", "customers"}


def database(name):
    return DB_ROOT / name / f"{name}.sqlite"


def case(book_id):
    with (AUDIT / "gold_pred_audit.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if row["book_id"] == book_id:
                return row
    raise LookupError(book_id)


def replay_case(book_id):
    records = json.loads((AUDIT / "bird_dev_memory_targeted_replay.json").read_text(encoding="utf-8"))
    return next(record for record in records["cases"] if record["book_id"] == book_id)


class BIRDMemoryRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = load_n3_memory()

    def test_0027_reference_authorization_and_mismatch(self):
        record = case("0027")
        path = database("financial")
        reference = record["gold_reference"]["sql"]
        query = replay_case("0027")["M1"]["N4"]["sql"]
        published = grade_sql_pair(path, query, reference, tables=FINANCIAL_TABLES)
        self.assertEqual(published["reference"]["status"], "ok", published)
        self.assertEqual(published["status"], "mismatch", published)

        audited = grade_sql_pair(path, query, record["pred_sql"], tables=FINANCIAL_TABLES)
        self.assertEqual(audited["status"], "mismatch", audited)
        self.assertAlmostEqual(audited["reference"]["rows"][0][7], 32.3389711241)
        self.assertEqual(audited["prediction"]["rows"][0][6], 477492)
        self.assertEqual(audited["reference"]["rows"][0][6], 3)

        count = "SELECT COUNT(*) FROM client"
        forbidden = "SELECT COUNT(*) FROM sqlite_master"
        self.assertEqual(run_readonly(path, count, tables={"client"})["status"], "ok")
        prediction_block = grade_sql_pair(path, forbidden, count, tables={"client"})
        self.assertEqual(prediction_block["status"], "prediction_blocked")
        self.assertIs(prediction_block["correct"], False)
        reference_block = grade_sql_pair(path, count, forbidden, tables={"client"})
        self.assertEqual(reference_block["status"], "reference_blocked")
        self.assertIsNone(reference_block["correct"])
        self.assertEqual(reference_block["reference"]["code"], "AUTHORIZATION_DENIED")

    def test_0161_transaction_average_and_customer_aggregation(self):
        path = database("debit_card_specializing")
        with path.open("rb") as stream:
            snapshot = hashlib.file_digest(stream, "sha256").hexdigest()
        selection = select_n3_memory(
            self.bundle, dialect="sqlite", db_id="debit_card_specializing", snapshot_sha256=snapshot,
            decisions=[{
                "decision_id": "eur_average", "operation": "transaction_amount",
                "column": "transactions_1k.Price", "measure": "total_transaction_amount",
                "aggregate": "avg", "input_grain": "transaction",
            }],
            evidence=[{
                "decision_id": "eur_average", "fact": "transaction_price_and_quantity_binding_verified",
                "status": "verified", "evidence_id": "transactions_1k:data_dictionary",
            }],
        )
        self.assertEqual(
            [rule["rule_id"] for rule in selection["active_rules"]],
            ["L_DEBIT_TRANSACTION_UNIT_PRICE"],
        )
        replayed = replay_case("0161")["M1"]["N4"]["sql"]
        finding = check_selected_memory(replayed, selection)[0]
        self.assertEqual(finding["status"], "blocked", finding)
        self.assertEqual(finding["code"], "AVERAGE_INPUT_GROUPED_BY_CUSTOMER")
        self.assertEqual(
            check_selected_memory(case("0161")["gold_reference"]["sql"], selection)[0]["code"],
            "AVERAGE_OF_UNIT_PRICE",
        )

        base = "FROM transactions_1k t JOIN customers c ON c.CustomerID=t.CustomerID WHERE c.Currency='EUR'"
        direct = f"SELECT AVG(t.Amount*t.Price) {base}"
        cte = f"WITH amounts AS (SELECT t.Amount*t.Price AS amount_paid {base}) SELECT AVG(amount_paid) FROM amounts"
        for sql in (direct, cte):
            self.assertEqual(check_selected_memory(sql, selection)[0]["status"], "ok")
        compared = grade_sql_pair(path, cte, direct, tables=DEBIT_TABLES)
        self.assertEqual(compared["status"], "correct")
        self.assertAlmostEqual(compared["prediction"]["rows"][0][0], 1009.3960606060606)

    def test_0027_g04_uses_actual_left_join_path(self):
        path = database("financial")
        base = "FROM account a JOIN district di ON a.district_id=di.district_id"
        trans = " JOIN trans t ON t.account_id=a.account_id"
        left_card = " LEFT JOIN disp d ON d.account_id=a.account_id LEFT JOIN card c ON c.disp_id=d.disp_id"
        inner_card = " JOIN disp d ON d.account_id=a.account_id JOIN card c ON c.disp_id=d.disp_id"
        predicate = " WHERE di.A2=?"
        parent = "SELECT a.account_id AS parent_key "
        measured = "SELECT a.account_id AS parent_key, t.trans_id AS measure_key "
        left = {
            "parent": parent + base + predicate,
            "measure": measured + base + trans + predicate,
            "other": parent + base + left_card + predicate,
            "combined": measured + base + trans + left_card + predicate,
        }
        inner = {
            **left, "other": parent + base + inner_card + predicate,
            "combined": measured + base + trans + inner_card + predicate,
        }
        inputs = {"tables": FINANCIAL_TABLES, "decision_id": "pisek_summary", "parameters": ("Pisek",)}
        left_probe = probe_g04_join_path(path, paths=left, **inputs)
        inner_probe = probe_g04_join_path(path, paths=inner, **inputs)
        self.assertEqual(left_probe["counts"]["measure_rows"], 9115)
        self.assertEqual(left_probe["counts"]["combined_measure_rows"], 10641)
        self.assertEqual(left_probe["counts"]["combined_unique_measure_keys"], 9115)
        self.assertEqual(left_probe["counts"]["other_max_per_parent"], 2)
        self.assertEqual(inner_probe["counts"]["other_max_per_parent"], 1)

        plan = {
            "decision_id": "pisek_summary", "operation": "multi_detail_aggregation",
            "output_grain": "parent", "measure_scope": "independent_children",
            "join_path_id": g04_join_path_id(left, ("Pisek",)),
        }
        self.assertEqual(plan["join_path_id"], left_probe["join_path_id"])

        def select(evidence):
            return select_n3_memory(
                self.bundle, dialect="sqlite", db_id="financial", snapshot_sha256=None,
                decisions=[plan], evidence=evidence,
            )

        self.assertEqual(
            [rule["rule_id"] for rule in select(left_probe["evidence"])["active_rules"]],
            ["G04_PRE_AGGREGATE_MULTI_1N"],
        )
        wrong_path = select(inner_probe["evidence"])
        self.assertEqual(wrong_path["active_rules"], [])
        self.assertEqual(wrong_path["suppressed_candidates"][0]["reason"], "evidence_requirements_unmet")


if __name__ == "__main__":
    unittest.main(verbosity=2)
