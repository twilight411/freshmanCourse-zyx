"""Exercise the new RSI stages for the audited multi-metric NULL example."""

import argparse
import getpass
import hashlib
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
from threading import RLock, Thread

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers

from bird_dev2024_n1_experiment import AUDIT, DEV, MODEL, call_once, input_schema, load_questions
from bird_dev2024_n1_score import read_events
from bird_dev2024_n2_replay import replay, snapshot, sqlite_hash
from bird_dev_batch import Batch, handler_for
from n2_binding_probe import probe_plan
from n3_memory import select_n3_memory
from sqlite_scoring import run_readonly


CASE = "D24-0604"
SOURCE = "users"
ENTITY = "Id"
DETAIL = "posts"
OWNER = "OwnerUserId"
MEASURES = ("UpVotes", "Age")
MINIMUM = 10
RULE_ID = "G13_AVG_NONNULL_DENOMINATOR"
FACT = "null_measure_on_verified_population"
WORKFLOW_VERSION = "rsi.dev2024.null-workflow-smoke.v1"
GUIDANCE = (
    "Average each measure independently with AVG. Keep the same qualifying users for both measures. "
    "Do not globally exclude users whose Age is missing. The question specifies ordinary averages."
)


def shape(sql):
    statements = sqlglot.parse(sql, read="sqlite")
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise ValueError("Expected a single SQLite SELECT")
    query = normalize_identifiers(statements[0], dialect="sqlite")
    for identifier in query.find_all(exp.Identifier):
        identifier.set("quoted", False)
    query.set("expressions", [item.unalias() for item in query.expressions])
    return query


def population_predicate(threshold):
    return f'"{ENTITY}" IN (SELECT "{OWNER}" FROM "{DETAIL}" GROUP BY "{OWNER}" HAVING COUNT(*) > {threshold})'


def candidate_query():
    outputs = ", ".join(f'AVG("{column}")' for column in MEASURES)
    return f'SELECT {outputs} FROM "{SOURCE}" WHERE {population_predicate(MINIMUM)}'


class Smoke(Batch):
    def __init__(self, key, output):
        self.key = key
        self.output = output
        self.journal = None
        self.lock = RLock()
        self.arms = ("M1",)
        row = load_questions()[CASE]
        self.questions = {CASE: {name: row[name] for name in ("db_id", "question", "evidence")}}
        del row
        identity, _, outcomes = read_events(AUDIT / "bird_dev2024_n1_schema_v3.events.jsonl")
        prompt = AUDIT / "N1-Schema-Linking-v3.prompt.txt"
        if (identity["dataset_sha256"] != hashlib.sha256(DEV.read_bytes()).hexdigest()
                or identity["prompt_sha256"] != hashlib.sha256(prompt.read_bytes()).hexdigest()):
            raise ValueError("The frozen N1 input was changed.")
        self.event = outcomes[CASE]
        db_id = self.questions[CASE]["db_id"]
        self.path, self.fingerprint, self.catalog, self.keys = snapshot(db_id)
        self.schema = input_schema(db_id)
        self.state = {
            "model": MODEL, "bundle_version": WORKFLOW_VERSION,
            "engine": "@horsecoder/flow 1.0.3", "arms": self.arms,
            "benchmark_scoring": False,
            "cases": {CASE: {"book_id": CASE, "db_id": db_id, "question": self.questions[CASE]["question"],
                             "B1": {}, "M1": {}}},
        }
        self.save()

    def _n1(self, q, record):
        checked = replay(self.event, q, self.catalog, lambda _plan, _text: {"status": "done"})
        if checked["status"] == "blocked":
            raise ValueError(checked["reason"])
        return {"plan": json.loads(self.event["content"]), "source": "frozen_n1_v3",
                "n1_sha256": checked["n1_sha256"]}

    def _n2(self, q, record):
        plan = record["N1"]["plan"]
        evidence = probe_plan(self.path, db_id=q["db_id"], catalog=self.catalog, keys=self.keys,
                              plan=plan, question=q["question"])
        expected_edge = {(DETAIL, OWNER), (SOURCE, ENTITY)}
        edge = next((join for join in evidence["joins"]
                     if join["status"] == "overlap_observed" and join["declared_key"] == "declared_single"
                     and len(join["proposed"]) == 1
                     and {(item[side + "_table"], item[side + "_column"])
                          for item in join["proposed"] for side in ("left", "right")} == expected_edge), None)
        mapped_metrics = {(col["table"], col["column"]) for col in plan["columns"] if "metric" in col["roles"]}
        if not edge or any((SOURCE, col) not in mapped_metrics for col in MEASURES):
            raise ValueError("The frozen N1 does not support the human-specified population and measures.")
        measure_counts = ", ".join(f'COUNT("{col}")' for col in MEASURES)
        profile = run_readonly(
            self.path,
            f'SELECT COUNT(*), {measure_counts} FROM "{SOURCE}" WHERE {population_predicate("?")}',
            tables={SOURCE, DETAIL}, columns={SOURCE: {ENTITY, *MEASURES}, DETAIL: {OWNER}},
            parameters=(MINIMUM,), row_limit=1,
        )
        if profile["status"] != "ok":
            raise ValueError("Population probe failed: " + profile["code"])
        total, *nonnull = profile["rows"][0]
        return {**evidence, "snapshot_sha256": self.fingerprint,
                "population": {"definition_source": "human_smoke_case_intent", "size": total,
                               "parent_key": f"{SOURCE}.{ENTITY}", "detail_edge": edge["binding_id"],
                               "detail_count_operator": "gt", "detail_count": MINIMUM,
                               "non_null": dict(zip(MEASURES, nonnull))}}

    def _n3(self, q, record):
        population = record["N2"]["population"]
        if record["N2"]["snapshot_sha256"] != self.fingerprint:
            raise ValueError("N2 evidence is from a different database snapshot.")
        missing = [measure for measure in MEASURES if population["non_null"][measure] < population["size"]]
        bundle = {"bundle_version": WORKFLOW_VERSION, "dialect": "sqlite", "rules": [{
            "rule_id": RULE_ID, "operation": "ordinary_average", "category": "Analytical & Structural",
            "scope": {}, "required_plan": {"aggregation": "ordinary_average"},
            "required_evidence": [FACT], "exceptions": [], "guidance": GUIDANCE,
            "verification": "Check each AVG and prohibit a query-wide NULL filter.",
        }]}
        decisions = [{"decision_id": f"avg:{col}", "column": f"{SOURCE}.{col}",
                      "operation": "ordinary_average", "aggregation": "ordinary_average"} for col in MEASURES]
        facts = [{"decision_id": f"avg:{col}", "fact": FACT, "status": "verified",
                  "evidence_id": f"N2:population:nonnull:{col}"} for col in missing]
        result = select_n3_memory(bundle, dialect="sqlite", db_id=q["db_id"],
                                  snapshot_sha256=self.fingerprint, decisions=decisions, evidence=facts)
        result["bindings"] = decisions
        result["evidence"] = facts
        return result

    def _n4(self, q, record):
        if RULE_ID not in {entry["rule_id"] for entry in record["N3"]["active_rules"]}:
            raise ValueError("The intended NULL rule was not activated for this smoke case.")
        if sqlite_hash(self.path) != self.fingerprint:
            raise ValueError("The SQLite snapshot changed after probing.")
        prompt = (
            "Generate one SQLite SELECT for the question. Output only an object containing one string sql. "
            "For this audited workflow, use the unaliased users table as the outer row source, and two AVG "
            "expressions over the named measures in request order. Restrict users using an IN subquery on the "
            "bound post owner column: group by owner and apply HAVING COUNT(*) > the supplied threshold. "
            "Project only the owner in that subquery. Use unqualified identifiers and no table aliases. "
            "The only outer condition is the IN predicate. Output aliases for the two computed columns are allowed. "
            "For any conflicting note about a denominator, follow the explicit ordinary-average intent and rules."
        )
        model_result = call_once(self.key, prompt, q, self.schema, {
            "binding": record["N1"]["plan"],
            "population": {"ordinary_average_measures": list(MEASURES), "detail_count_minimum_exclusive": MINIMUM},
            "memory": [item["guidance"] for item in record["N3"]["active_rules"]],
        })
        if model_result["status"] != "response" or model_result.get("finish_reason") != "stop":
            raise ValueError("N4 did not return one complete response: " + model_result["status"])
        content = model_result["content"]
        try:
            answer = json.loads(content)
            if not isinstance(answer, dict) or set(answer) != {"sql"} or not isinstance(answer["sql"], str):
                raise ValueError("N4 output contract failed")
            sql = answer["sql"]
            matches = shape(sql) == shape(candidate_query())
        except (sqlglot.errors.SqlglotError, ValueError) as error:
            return {"status": "failed", "error": str(error), "raw_output": content}
        if not matches:
            return {"status": "failed", "error": "SQL does not match the approved smoke-case AST shape.", "sql": sql}
        return {"sql": sql, "checks": ["independent_averages", "population_preserved", "no_global_null_filter"],
                "usage": model_result.get("usage")}

    def _n5(self, q, record):
        result = run_readonly(self.path, record["N4"]["sql"], tables={SOURCE, DETAIL},
                              columns={SOURCE: {ENTITY, *MEASURES}, DETAIL: {OWNER}}, row_limit=1)
        if result["status"] != "ok":
            return {**result, "status": "failed", "error": result["code"]}
        return {**result, "status": "done"}

    def _n6(self, q, record):
        return {"outcome": "delivered", "sql": record["N4"]["sql"], "result": record["N5"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output path.")
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key is required.")
    batch = Smoke(key, args.output)
    driver = Path(__file__).with_name("bird_dev_flow.cjs").resolve()
    with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(batch)) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            env = {**os.environ, "RSI_BATCH_PORT": str(server.server_port), "RSI_BATCH_WORKERS": "1"}
            subprocess.run(["node", str(driver)], env=env, check=True)
        finally:
            server.shutdown()
            worker.join()
    stages = batch.state["cases"][CASE]["M1"]
    print(" ".join(f"{name}={item['status']}" for name, item in stages.items()))
    if stages.get("N6", {}).get("outcome") != "delivered":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
