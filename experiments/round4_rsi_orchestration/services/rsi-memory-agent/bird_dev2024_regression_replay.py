"""Replay the paired Dev 2024 semantic regressions with the N4 binding guard."""

import argparse
import getpass
import json
import os
from http.server import ThreadingHTTPServer
from pathlib import Path
import subprocess
from threading import Thread

import sqlglot

from bird_dev_batch import handler_for
from bird_dev2024_n1_experiment import AUDIT, call_once
from bird_dev2024_n2_replay import sqlite_hash
from bird_dev2024_workflow_ex import sha256
from bird_dev2024_workflow_replay import Replay
from n4_binding_guard import evidence_packet, inspect_candidate, parse_model_sql
from n4_recovery_checks import validate_memory


VERSION = "rsi.dev2024.n4-binding-guard.v1"
SOURCE = AUDIT / "bird_dev2024_binding_workflow_v1.json"
SOURCE_EX = AUDIT / "bird_dev2024_binding_workflow_v1_ex.json"
HISTORY = AUDIT / "bird_dev2024_ex_ceiling.json"
N4_PROMPT = (
    'Generate a single read-only SQLite query. Return only one JSON object, e.g. '
    '{"sql":"SELECT COUNT(*) FROM example","outputs":["count"]}. '
    "Read the original question first. Identify precisely what must be returned, its grain, every explicit qualifier, "
    "and any grouping or ordering. outputs names only the answer fields, in question order, one per top-level SELECT "
    "expression. Keep ranking columns, keys, filter columns and intermediate metrics out of the output unless requested. "
    "Do not add convenient context columns. Use no top-level wildcard. "
    "N1 table/column roles are a draft. Keep each part only if it answers the correct business role in this question. "
    "For example an event's name and venue's name are separate fields; a name or numerical key that can match is not "
    "evidence for a different entity. Avoid joins that are not needed for the requested fields or predicates. "
    "Use exact table/column names and meaningful, complete JOIN key sets. "
    "Use N2 confirmed stored values for the corresponding binding, not the obsolete spelling. A zero exact match is "
    "counter-evidence for the proposed spelling/column, not proof that the requested entity has no rows. Review the "
    "original wording and trusted descriptions for a supported alternative; do not take an arbitrary search result. "
    "A pending candidate is not a verified fact. Use day-grain comparison for dates verified as timestamps if the "
    "question is calendar-day only. Handle SQL NULL with IS NULL or IS NOT NULL, distinct from any text marker. "
    "Do not omit a qualifier from the question merely because N1 omitted it. Use evidence to disambiguate the question. "
    "Use ordinary AVG per individual measure when applicable; preserve other measures' populations and explicit special denominators. "
    "Check the final query against question, N2 facts and request width before returning it. Emit exactly one JSON object."
)


def selected_cases():
    old = json.loads(HISTORY.read_text(encoding="utf-8"))["cases"]
    previous = json.loads(SOURCE_EX.read_text(encoding="utf-8"))
    if previous["workflow_trace_sha256"] != sha256(SOURCE):
        raise ValueError("The selected cohort score does not match the workflow trace")
    result = {
        case_id for case_id, row in previous["cases"].items()
        if row["historical_deepseek_ex"] == 1 and row["ex"] == 0
        and not row["gold_error"] and "workflow" in row["candidates"]
        and not row["candidates"]["workflow"]["execution_error"]
        and not old[case_id]["gold_error"]
        and not old[case_id]["candidates"]["deepseek"]["execution_error"]
    }
    if len(result) != 175:
        raise ValueError(f"Expected the frozen 175-case cohort, found {len(result)}")
    return result


class GuardedReplay(Replay):
    generate = staticmethod(call_once)

    def __init__(self, key, output, cohort):
        self.previous = json.loads(SOURCE.read_text(encoding="utf-8"))["cases"]
        super().__init__(key, output, cohort)
        self.state.update(bundle_version=VERSION, source_workflow_sha256=sha256(SOURCE),
                          cohort="paired-executable historical 1 -> workflow-v1 0",
                          n4_max_attempts=2)
        self.save()

    def _n2(self, q, record):
        prior = self.previous[self.case_id(q)]["M1"]["N2"]
        _, fingerprint, _, _ = self.snapshots[q["db_id"]]
        if prior["n1_sha256"] != record["N1"]["n1_sha256"] or prior["snapshot_sha256"] != fingerprint:
            raise ValueError("Saved N2 evidence is tied to a different N1 or database")
        return {**prior, "source": "frozen_workflow_v1"}

    def _n4(self, q, record):
        n1 = record["N1"]["plan"]
        n2 = record["N2"]
        packet = evidence_packet(n1, n2)
        _, _, exact, keys = self.snapshots[q["db_id"]]
        catalog = {table.casefold(): {name.casefold(): kind for name, kind in cols.items()}
                   for table, cols in exact.items()}
        grounding = {
            "n1_proposed_bindings": n1, "n2_binding_evidence": packet,
            "n3_guidance": record["N3"]["active_rules"],
        }
        rules = record["N3"].get("activated_recovery_rules", [])
        prompt = N4_PROMPT
        if rules:
            grounding["evidence_backed_memory"] = rules
            prompt += (
                " Apply the evidence_backed_memory records as requirements tied to this question. "
                "They supersede the refuted N1 binding where recorded. Apply requirements in the SELECT "
                "scope that actually determines the answer. Do not add result columns to display intermediate values."
            )
        attempts = []
        for attempt in range(2):
            response = self.generate(self.key, prompt, q, self.schemas[q["db_id"]], grounding)
            result = {
                "attempt": attempt + 1, "model_status": response["status"],
                "finish_reason": response.get("finish_reason"), "usage": response.get("usage"),
            }
            for field in ("reported_model", "reasoning_content", "http_status", "generation_attempts"):
                if field in response and (field != "reported_model" or "reasoning_content" in response):
                    result[field] = response[field]
            attempts.append(result)
            if response["status"] != "response" or response.get("finish_reason") != "stop":
                return {"status": "failed", "error": "N4_RESPONSE_INCOMPLETE", "attempts": attempts}
            try:
                candidate = parse_model_sql(response["content"])
                result.update(candidate)
                findings = inspect_candidate(candidate["sql"], candidate["outputs"], q["question"],
                                             n1, packet, catalog, keys)
                if rules:
                    findings.extend(validate_memory(candidate["sql"], catalog, rules))
            except (ValueError, sqlglot.errors.SqlglotError) as error:
                result["raw_output"] = response["content"]
                findings = [{"code": "OUTPUT_OR_SQL_INVALID", "severity": "hard", "detail": str(error)[:220]}]
            result["findings"] = findings
            if not any(check["severity"] == "hard" for check in findings):
                return {"sql": candidate["sql"], "outputs": candidate["outputs"],
                        "findings": findings, "attempts": attempts}
            grounding = {**grounding, "previous_candidate": result.get("sql"), "ast_feedback": findings}
        return {"status": "failed", "error": "N4_AST_REJECTED", "attempts": attempts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 13))
    args = parser.parse_args()
    if args.output.exists() or args.output.with_suffix(".events.jsonl").exists():
        parser.error("Replay artifacts already exist.")
    cohort = selected_cases()
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key required.")
    batch = GuardedReplay(key, args.output, cohort)
    for case_id, row in batch.questions.items():
        row["book_id"] = case_id
    driver = Path(__file__).with_name("bird_dev_flow.cjs").resolve()
    with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(batch)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {**os.environ, "RSI_BATCH_PORT": str(server.server_port), "RSI_BATCH_WORKERS": str(args.workers)}
            subprocess.run(["node", str(driver)], env=env, check=True)
        finally:
            server.shutdown()
            thread.join()
    if any(sqlite_hash(path) != fingerprint for path, fingerprint, _, _ in batch.snapshots.values()):
        raise ValueError("Database snapshot changed while scoring the replay.")


if __name__ == "__main__":
    main()
