"""Local BIRD Dev wrong-question replay and progress callback."""

import argparse
from contextlib import closing
import getpass
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import threading
from time import monotonic

from demo_server import Demo, DemoError
from memory_checks import check_selected_memory, probe_g04_join_path
from n3_memory import select_n3_memory
from sqlite_scoring import rows_match, run_readonly


ROOT = Path(__file__).resolve().parents[3]
AUDIT = ROOT / "RSI" / "audit"
DB_ROOT = ROOT / "data" / "bird-dev" / "dev_databases"
MODEL = "deepseek-flash"
STAGES = ("N1", "N2", "N3", "N4", "N5", "N6")
ARMS = ("B1", "M1")
REVIEWED_REFERENCES = {
    "0161": "SELECT AVG(t.Amount*t.Price) FROM transactions_1k t "
            "JOIN customers c ON c.CustomerID=t.CustomerID WHERE c.Currency='EUR'",
    "0092": "SELECT AVG(s.weight_kg) FROM superhero s JOIN gender g ON s.gender_id=g.id "
            "WHERE g.gender='Female' AND s.weight_kg>0",
}


def questions():
    with (AUDIT / "gold_pred_audit.jsonl").open(encoding="utf-8") as source:
        for line in source:
            question = json.loads(line)
            if (
                question["benchmark"] == "BIRD"
                and question["dataset"] in {"Dev 2024 / SQLite", "修订 Dev 2025 / SQLite"}
                and question["pred_status"] == "确认有误"
            ):
                yield question


def checked_reference(question):
    book = question.get("audit_book_id") or question["book_id"]
    if question.get("reference_kind") == "unscored":
        return "unscored", None
    if book in REVIEWED_REFERENCES:
        return "audited", REVIEWED_REFERENCES[book]
    if question.get("reference_kind") in ("official", "archive") or question.get("scoreable"):
        return question.get("reference_kind", "official"), question["gold_reference"]["sql"]
    return "unscored", None


class Batch:
    def __init__(self, key, output, manifest=None, paired_from=None):
        self.llm = Demo(key, MODEL)
        self.output = output
        self.arms = ("M1",) if manifest and not paired_from else ARMS
        self.journal = output.with_suffix(".events.jsonl") if manifest else None
        if manifest:
            with manifest.open(encoding="utf-8") as stream:
                self.questions = {q["book_id"]: q for line in stream if (q := json.loads(line))}
        else:
            self.questions = {q["book_id"]: q for q in questions()}
        source = {}
        self.pair_source = None
        if paired_from:
            if not manifest or paired_from.resolve() == output.resolve():
                raise ValueError("Pairing requires the original manifest and a separate output file.")
            source_bytes = paired_from.read_bytes()
            frozen = json.loads(source_bytes)
            if frozen["model"] != MODEL or frozen["bundle_version"] != self.llm.bundle["bundle_version"]:
                raise ValueError("The frozen run uses a different model or Memory bundle.")
            self.pair_source = hashlib.sha256(source_bytes).hexdigest()
            source = {
                book: case["M1"] for book, case in frozen["cases"].items()
                if case["M1"].get("N3", {}).get("active_rules")
            }
            if not source or any(
                book not in self.questions or record.get("N6", {}).get("status") not in {"done", "failed", "skipped"}
                for book, record in source.items()
            ):
                raise ValueError("Pairing requires finished Memory runs with known question IDs.")
            self.questions = {book: self.questions[book] for book in source}
        self.lock = threading.RLock()
        self.db_metadata = {}
        if output.exists():
            self.state = json.loads(output.read_text(encoding="utf-8"))
            if (
                self.state["model"] != MODEL
                or self.state["bundle_version"] != self.llm.bundle["bundle_version"]
                or set(self.state["cases"]) != set(self.questions)
                or self.state.get("pair_source_sha256") != self.pair_source
            ):
                raise ValueError("Replay file uses a different question set, model, or bundle.")
            if self.journal and self.journal.exists():
                with self.journal.open(encoding="utf-8") as journal:
                    for line in journal:
                        event = json.loads(line)
                        self.state["cases"][event["book"]][event["arm"]][event["stage"]] = event["value"]
            # An interrupted model request may already have been billed.
            for case in self.state["cases"].values():
                for arm in ARMS:
                    for stage, entry in case[arm].items():
                        if entry["status"] == "running":
                            case[arm][stage] = {"status": "failed", "error": "Interrupted run, outcome unknown."}
                            self.save(case["book_id"], arm, stage)
            self.save()
        else:
            self.state = {
                "model": MODEL, "bundle_version": self.llm.bundle["bundle_version"],
                "arms": self.arms,
                "engine": "@horsecoder/flow 1.0.3", "cases": {
                    book: {
                        "book_id": book, "question_id": q["question_id"], "dataset": q["dataset"],
                        "db_id": q["db_id"], "question": q["question"],
                        "question_status": q["question_status"], "gold_status": q["gold_status"],
                        "error_runs": q.get("error_runs", []),
                        "reference_kind": checked_reference(q)[0], "B1": {}, "M1": {},
                    }
                    for book, q in self.questions.items()
                },
            }
            if self.pair_source:
                self.state["pair_source_sha256"] = self.pair_source
                for book, record in source.items():
                    case = self.state["cases"][book]
                    case["M1"] = record
                    case["B1"] = {stage: record[stage] for stage in ("N1", "N2")}
            self.save()

    def save(self, book=None, arm=None, stage=None):
        if self.journal and book:
            with self.journal.open("a", encoding="utf-8") as stream:
                event = {"book": book, "arm": arm, "stage": stage, "value": self.state["cases"][book][arm][stage]}
                stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
            return
        temp = self.output.with_suffix(".tmp")
        temp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        temp.replace(self.output)

    def metadata(self, q):
        db_id = q["db_id"]
        with self.lock:
            if db_id in self.db_metadata:
                return self.db_metadata[db_id]
            path = DB_ROOT / db_id / (db_id + ".sqlite")
            with path.open("rb") as stream:
                fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                tables = [
                    name for (name,) in db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                    )
                ]
                schema = {
                    name: [
                        f"{column} {kind}" + (" PK" if pk else "")
                        for _, column, kind, _, _, pk in db.execute(
                            "SELECT * FROM pragma_table_info(?)", (name,)
                        )
                    ]
                    for name in tables
                }
            self.db_metadata[db_id] = (path, fingerprint, tables, schema)
            return self.db_metadata[db_id]

    def shared_input(self, q):
        _, _, _, schema = self.metadata(q)
        return {
            "question": q["question"], "question_evidence": q["supplied_question_evidence"],
            "schema": schema,
        }

    def execute(self, book, arm, stage):
        q = self.questions[book]
        with self.lock:
            record = self.state["cases"][book][arm]
            previous = record.get(stage)
            if previous:
                return previous
            baseline = self.state["cases"][book]["B1"]
            if self.arms == ARMS and arm == "M1" and stage in ("N1", "N2"):
                record[stage] = baseline[stage]
                self.save(book, arm, stage)
                return record[stage]
            if any(value["status"] in ("failed", "skipped") for value in record.values()):
                record[stage] = {"status": "skipped"}
                self.save(book, arm, stage)
                return record[stage]
            # With no active rule the N4 request is identical. Reuse its SQL
            # and downstream result instead of attributing sampling noise to N3.
            if self.arms == ARMS and arm == "M1" and stage in ("N4", "N5", "N6") and not record["N3"]["active_rules"]:
                record[stage] = {**baseline[stage], "reused_from": "B1"}
                self.save(book, arm, stage)
                return record[stage]
            record[stage] = {"status": "running"}
            self.save(book, arm, stage)

        start = monotonic()
        try:
            result = getattr(self, f"_{stage.lower()}")(q, record)
            result.setdefault("status", "done")
        except (DemoError, ValueError, sqlite3.DatabaseError) as error:
            result = {"status": "failed", "error": str(error)[:350]}
        except Exception as error:
            result = {"status": "failed", "error": f"Internal stage error: {type(error).__name__}"}
        result["elapsed_ms"] = round((monotonic() - start) * 1000)
        with self.lock:
            record[stage] = result
            self.save(book, arm, stage)
        return result

    def _n1(self, q, record):
        output = self.llm.llm(
            "Plan a SQLite query. Return JSON with summary and decisions array, no final SQL. Record output columns, "
            "entity and measure grain in summary. Use these decision formats only when applicable: "
            "operation transaction_amount, column transactions_1k.Price, measure total_transaction_amount or unit_price, "
            "aggregate avg/sum/filter and input_grain transaction/customer; operation division, result_kind "
            "fractional_ratio, integer_basis count if both inputs are counts or loan_amount for integer loan sums; "
            "operation frpm_value with exact table.column, requested_unit percent_0_100, role comparison or projection; "
            "operation multi_detail_aggregation with output_grain parent, measure_scope independent_children when summing "
            "independent child facts. For that operation optionally supply object paths with parent, measure, other, "
            "combined, each a single SQLite SELECT reproducing the exact intended joins and WHERE. "
            "Each projects parent_key, measure and combined additionally project original unique measure_key. "
            "Use exact identifiers. Do not fabricate decisions. Return JSON only.",
            self.shared_input(q),
        )
        if not isinstance(output.get("decisions"), list):
            raise ValueError("The planner omitted decisions.")
        decisions = []
        for index, item in enumerate(output["decisions"][:8]):
            if isinstance(item, dict) and isinstance(item.get("operation"), str):
                decisions.append({**item, "decision_id": f"d{index}"})
        return {"plan": {"summary": output.get("summary"), "decisions": decisions}}

    def _n2(self, q, record):
        path, fingerprint, tables, _ = self.metadata(q)
        evidence, notes, probes = [], [], []
        for d in record["N1"]["plan"]["decisions"]:
            operation = d["operation"]
            fact = None
            if q["db_id"] == "debit_card_specializing" and operation == "transaction_amount":
                dictionary = path.parent / "database_description" / "transactions_1k.csv"
                if d.get("column") == "transactions_1k.Price" and "total price = Amount x Price" in dictionary.read_text(encoding="utf-8-sig"):
                    fact = "transaction_price_and_quantity_binding_verified"
                    notes.append("The data dictionary verifies Amount and Price on the same transaction row.")
            elif operation == "frpm_value" and q["db_id"] == "california_schools":
                allowed = {
                    "frpm.Percent (%) Eligible FRPM (K-12)": "FRPM Count (K-12)",
                    "frpm.Percent (%) Eligible Free (K-12)": "Free Meal Count (K-12)",
                }
                column = d.get("column")
                if column in allowed:
                    storage = column.removeprefix("frpm.")
                    query = f'''SELECT count(*),sum(abs("{storage}"-"{allowed[column]}"/CAST("Enrollment (K-12)" AS REAL))<0.000001)
                               FROM frpm WHERE "Enrollment (K-12)">0 AND "{storage}" IS NOT NULL'''
                    observed = run_readonly(path, query, tables=tables)
                    if observed["status"] == "ok":
                        count, match = observed["rows"][0]
                        if count and match and match / count > .98:
                            fact = "bound_frpm_column_stores_fraction_verified"
                            notes.append(f"{match}/{count} rows match the same-grade count divided by enrollment.")
            elif operation == "division" and d.get("integer_basis") == "count":
                observed = run_readonly(path, "SELECT typeof(count(*))", tables=tables)
                if observed.get("rows") == [["integer"]]:
                    fact = "integer_operands_at_division_verified"
            elif operation == "division" and q["db_id"] == "financial" and d.get("integer_basis") == "loan_amount":
                observed = run_readonly(path, "SELECT count(*) FROM loan WHERE typeof(amount)!='integer'", tables=tables)
                if observed.get("rows") == [[0]]:
                    fact = "integer_operands_at_division_verified"
            elif operation == "multi_detail_aggregation" and isinstance(d.get("paths"), dict):
                if all(isinstance(d["paths"].get(key), str) for key in ("parent", "measure", "other", "combined")):
                    try:
                        probe = probe_g04_join_path(path, tables=tables, decision_id=d["decision_id"], paths=d["paths"])
                        evidence.extend(probe["evidence"])
                        probes.append({"decision_id": d["decision_id"], **probe, "evidence": []})
                        notes.append(f"Planned join-path counts: {probe['counts']}.")
                    except ValueError as error:
                        notes.append(str(error))
            if fact:
                evidence.append({
                    "decision_id": d["decision_id"], "fact": fact, "status": "verified",
                    "evidence_id": f"N2:{d['decision_id']}:{fact}",
                })
        return {"observations": list(dict.fromkeys(notes)), "evidence": evidence, "join_probes": probes, "snapshot": fingerprint}

    def _n3(self, q, record):
        bindings = {p["decision_id"]: p["join_path_id"] for p in record["N2"]["join_probes"]}
        decisions = [
            {**d, "join_path_id": bindings.get(d["decision_id"])} for d in record["N1"]["plan"]["decisions"]
        ]
        return select_n3_memory(
            self.llm.bundle, dialect="sqlite", db_id=q["db_id"], snapshot_sha256=record["N2"]["snapshot"],
            decisions=decisions, evidence=record["N2"]["evidence"],
            enabled=record is self.state["cases"][q["book_id"]]["M1"],
        )

    def _n4(self, q, record):
        if self.pair_source and self.metadata(q)[1] != record["N2"]["snapshot"]:
            raise ValueError("Database snapshot differs from the frozen Memory run.")
        plan = record["N1"]["plan"]
        answer = self.llm.llm(
            "Return only a JSON object with a single sql string, one SQLite read-only query. Match the exact request, "
            "columns in requested order, grouping grain and cardinality. Preserve missing values when appropriate. "
            "Use quoted identifiers for names containing spaces. Use actual SQLite functions. "
            "If a verified memory applies, honor it without changing other question requirements.",
            {
                **self.shared_input(q), "plan": plan, "observations": record["N2"]["observations"],
                "memory": [rule["guidance"] for rule in record["N3"]["active_rules"]],
            },
        )
        sql = answer.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            raise ValueError("The generator omitted SQL.")
        findings = check_selected_memory(sql, record["N3"])
        issues = [finding for finding in findings if finding["status"] != "ok"]
        return {
            "sql": sql, "checks": findings, "status": "failed" if issues else "done",
            **({"error": "; ".join(f["code"] for f in issues)} if issues else {}),
        }

    def _n5(self, q, record):
        path, _, tables, _ = self.metadata(q)
        result = run_readonly(path, record["N4"]["sql"], tables=tables, timeout=8, row_limit=400)
        if result["status"] != "ok":
            return {**result, "status": "failed", "execution_status": result["status"], "error": result["code"]}
        return {**result, "status": "done"}

    def _n6(self, q, record):
        reference_kind, sql = checked_reference(q)
        if sql is None:
            return {"outcome": "unscored", "correct": None}
        path, _, tables, _ = self.metadata(q)
        reference = run_readonly(path, sql, tables=tables, timeout=8, row_limit=400)
        if reference["status"] != "ok":
            return {"outcome": "reference_" + reference["status"], "correct": None, "reference": reference}
        actual = record["N5"]
        ordered = (q.get("audit_book_id") or q["book_id"]) in {"0039", "0041"} or "order by" in sql.lower()
        correct = len(actual["columns"]) == len(reference["columns"]) and rows_match(
            actual["rows"], reference["rows"], ordered=ordered,
        )
        return {"outcome": "correct" if correct else "mismatch", "correct": correct, "reference": reference}

    def progress(self):
        with self.lock:
            rows = []
            for case in self.state["cases"].values():
                row = {k: v for k, v in case.items() if k not in ARMS}
                for arm in self.arms:
                    chain = case[arm]
                    row[arm] = {
                        "stages": {s: p["status"] for s, p in chain.items()},
                        "outcome": chain.get("N6", {}).get("outcome"),
                        "correct": chain.get("N6", {}).get("correct"),
                        "rules": [r["rule_id"] for r in chain.get("N3", {}).get("active_rules", [])],
                        "error": next((p.get("error") for p in chain.values() if p["status"] == "failed"), None),
                        "reused": chain.get("N4", {}).get("reused_from") == "B1",
                    }
                rows.append(row)
            return {**{k: v for k, v in self.state.items() if k != "cases"}, "cases": rows}


def handler_for(batch):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, value, status=200):
            payload = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            parts = self.path.strip("/").split("/")
            if parts == ["progress"]:
                return self.reply(batch.progress())
            if len(parts) == 2 and parts[0] == "cases" and parts[1] in batch.questions:
                with batch.lock:
                    return self.reply(batch.state["cases"][parts[1]])
            self.reply({"error": "Unknown endpoint"}, 404)

        def do_POST(self):
            parts = self.path.strip("/").split("/")
            if parts == ["finish"]:
                with batch.lock:
                    batch.save()
                return self.reply({"saved": True})
            if len(parts) == 4 and parts[0] == "stage":
                _, book, arm, stage = parts
                allowed_stages = getattr(batch, "stages", STAGES)
                if book in batch.questions and arm in batch.arms and stage in allowed_stages:
                    return self.reply(batch.execute(book, arm, stage))
            self.reply({"error": "Unknown stage"}, 404)

    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--paired-from", type=Path, help="Pair B1 with the finished M1 cases that activated Memory.")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key is required")
    batch = Batch(key, args.output, args.manifest, args.paired_from)
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(batch)) as server:
        print(f"Batch callback ready: {len(batch.questions)} cases, {batch.llm.bundle['bundle_version']}", flush=True)
        server.serve_forever()
