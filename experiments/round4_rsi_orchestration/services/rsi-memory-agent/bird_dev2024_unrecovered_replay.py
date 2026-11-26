"""Replay the remaining 115 Dev 2024 cases with scoped Memory and AST checks."""

import argparse
import getpass
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
from threading import Thread

from bird_dev_batch import handler_for
from bird_dev2024_n1_experiment import AUDIT, load_questions
from bird_dev2024_n2_replay import snapshot, sqlite_hash
from bird_dev2024_regression_replay import GuardedReplay, selected_cases as earlier_cases
from bird_dev2024_workflow_ex import sha256
from n4_binding_guard import evidence_packet
from n4_recovery_checks import validate_memory
from n4_recovery_memory import REGISTRY, activate, registry


EARLIER_TRACE = AUDIT / "bird_dev2024_n4_guard_regression_175.json"
EARLIER_EX = AUDIT / "bird_dev2024_n4_guard_regression_175_ex.json"
VERSION = "rsi.dev2024.scoped-recovery-memory.v1.1"


def selected_cases():
    previous = json.loads(EARLIER_EX.read_text(encoding="utf-8"))
    if previous["trace_sha256"] != sha256(EARLIER_TRACE) or previous["cases"].keys() != earlier_cases():
        raise ValueError("Earlier scoped replay does not match the requested cohort.")
    selected = {case_id for case_id, row in previous["cases"].items() if not row["ex"]}
    if len(selected) != 115:
        raise ValueError(f"Expected 115 unrecovered cases, got {len(selected)}.")
    return selected


class ScopedReplay(GuardedReplay):
    def __init__(self, key, output, cohort):
        super().__init__(key, output, cohort)
        self.state.update(bundle_version=VERSION, cohort="115 unresolved after N4 guarded replay",
                          previous_replay_sha256=sha256(EARLIER_TRACE), memory_version=registry()["version"],
                          memory_sha256=sha256(REGISTRY))
        self.save()

    def _n3(self, q, record):
        result = super()._n3(q, record)
        path, fingerprint, _, _ = self.snapshots[q["db_id"]]
        packet = evidence_packet(record["N1"]["plan"], record["N2"])
        result["activated_recovery_rules"] = activate(
            path, fingerprint, q["db_id"], q["question"], q["evidence"] or "", packet,
        )
        return result

    def _n4(self, q, record):
        rules = record["N3"]["activated_recovery_rules"]
        return {**super()._n4(q, record), "activated_recovery_rule_ids": [rule["id"] for rule in rules]}


def recheck_replaced_bindings(trace):
    questions = load_questions()
    ids = set()
    for case_id, case in trace["cases"].items():
        chain = case["M1"]
        sql = chain["N4"].get("sql") if chain["N4"]["status"] == "done" else None
        if not sql:
            continue
        path, fingerprint, exact, _ = snapshot(case["db_id"])
        if chain["N2"]["snapshot_sha256"] != fingerprint:
            raise ValueError(f"Snapshot changed for {case_id}")
        packet = evidence_packet(chain["N1"]["plan"], chain["N2"])
        rules = activate(path, fingerprint, case["db_id"], case["question"], questions[case_id]["evidence"] or "", packet)
        replaced = [rule for rule in rules if rule.get("refuted_binding")]
        if not replaced:
            continue
        catalog = {table.casefold(): {column.casefold(): kind for column, kind in cols.items()}
                   for table, cols in exact.items()}
        if validate_memory(sql, catalog, replaced):
            ids.add(case_id)
    return ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 13))
    parser.add_argument("--recheck-from", type=Path)
    parser.add_argument("--combined-output", type=Path)
    args = parser.parse_args()
    if args.output.exists() or args.output.with_suffix(".events.jsonl").exists():
        parser.error("Replay artifacts already exist.")
    cohort = selected_cases()
    source = None
    if args.recheck_from:
        source = json.loads(args.recheck_from.read_text(encoding="utf-8"))
        if not args.combined_output or args.combined_output.exists():
            parser.error("Recheck requires a new combined output path.")
        if source["cases"].keys() != cohort or source["memory_sha256"] != sha256(REGISTRY):
            parser.error("Recheck source does not match the frozen cohort and registry.")
        cohort = recheck_replaced_bindings(source)
        print("Recheck case IDs:", ", ".join(sorted(cohort)), flush=True)
        if not cohort:
            parser.error("No scoped rebind violations were found.")
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key required.")
    batch = ScopedReplay(key, args.output, cohort)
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
        raise ValueError("Database snapshot changed during the replay.")
    if source:
        source["cases"].update(batch.state["cases"])
        source.update(bundle_version=VERSION, recheck_case_ids=sorted(cohort),
                      recheck_source_sha256=sha256(args.recheck_from), recheck_trace_sha256=sha256(args.output))
        with args.combined_output.open("x", encoding="utf-8") as stream:
            json.dump(source, stream, ensure_ascii=False, indent=2)
            stream.write("\n")


if __name__ == "__main__":
    main()
