"""Evaluate one N1 reflection after N2, then re-probe any revised plan."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import getpass
import hashlib
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
from threading import Thread

from bird_dev_batch import handler_for
from bird_dev2024_ceiling import TIMEOUT, score_question
from bird_dev2024_direct_control import WORKFLOW
from bird_dev2024_n1_compare import parse_new
from bird_dev2024_n1_experiment import AUDIT, SETTINGS, call_once, load_questions
from bird_dev2024_n2_replay import sqlite_hash
from bird_dev2024_n3_off_control import frozen_inputs, load
from bird_dev2024_unrecovered_replay import ScopedReplay
from bird_dev2024_workflow_ex import sha256
from n2_binding_probe import probe_plan
from n4_binding_guard import evidence_packet


VERSION = "rsi.dev2024.n1-reflection-once.v1"
THREE_WAY = AUDIT / "bird_dev2024_three_way_115_ex.json"
N1_CONTRACT = AUDIT / "N1-Schema-Linking-v3.prompt.txt"
REVIEW = """
You are now making the one allowed N1 reflection after N2. Your input also contains
initial_n1 and n2_observations. Independently reread the original question first.
Compare the intended business entity, requirements and output slots with the draft.
Do not copy a binding simply because it was proposed earlier or because two fields join.
Use schema keys and database-specific field descriptions to validate the role.
Distinguish an identifier from a descriptive label, an event from its venue, and a participant's
attributes from an event location. Preserve all explicit filters and the intended population.
Mark select only for requested answer fields. A ranking/filter/join field is not an output
unless explicitly requested.

N2 physical observations are evidence with limited scope. Zero exact matches is a warning,
not proof the question has no result. Its exact literal observation uses binary text
comparison on the stored value, so a numeric spelling like 1 can differ from 1.0 despite
equivalent SQLite numeric equality. Join overlap confirms a key can match, not that it is
the right business relationship. Do not promote ambiguous candidates or invented literals.
Use a verified stored alias on the same binding when applicable, and remove a superseded
wrong binding rather than retaining both. Keep unresolved conflicts in pending.
Do not change correct bindings for cosmetic reasons.

If no binding needs to change, return exactly {"keep":true}. Otherwise return only the
complete five-array N1 v3 object specified above, with all still-applicable bindings.
No SQL, explanation, wrapper, duplicate keys or Markdown.
"""


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate reflection key")
    return result


def review_output(response, original, catalog):
    if response["status"] != "response" or response.get("finish_reason") != "stop":
        return "discarded", None, {"model_status": response["status"], "finish_reason": response.get("finish_reason")}
    try:
        parsed = json.loads(response["content"], object_pairs_hook=unique_object)
    except ValueError as error:
        return "discarded", None, {"error": str(error)}
    if isinstance(parsed, dict) and set(parsed) == {"keep"} and parsed["keep"] is True:
        return "kept", None, {}
    _, _, errors = parse_new(response["content"], catalog)
    if errors:
        return "discarded", None, {"contract_issues": dict(errors)}
    if parsed == original:
        return "kept", None, {}
    return "revised", parsed, {"sections_changed": [field for field in original if original[field] != parsed[field]]}


class Reflection(ScopedReplay):
    def __init__(self, key, output, cases):
        self.control = cases
        self.prompt = N1_CONTRACT.read_text(encoding="utf-8").strip() + "\n" + REVIEW
        self.schema_memory = load(AUDIT / "N1-Schema-Linking-v3.memory.json")
        super().__init__(key, output, set(cases))
        self.state.update(bundle_version=VERSION, reflection_at="after_N2_before_N3",
                          reflection_max_attempts=1, parent_trace_sha256=sha256(WORKFLOW),
                          reflection_prompt_sha256=hashlib.sha256(self.prompt.encode()).hexdigest(),
                          reflection_settings=SETTINGS)
        self.save()

    def _n1(self, q, record):
        node = self.control[self.case_id(q)]["M1"]["N1"]
        if node["status"] != "done":
            raise ValueError("Shared N1 is unavailable")
        return dict(node)

    def _n2(self, q, record):
        initial_n2 = self.control[self.case_id(q)]["M1"]["N2"]
        original = record["N1"]
        path, snapshot, catalog, keys = self.snapshots[q["db_id"]]
        if (initial_n2["status"] != "done" or initial_n2["snapshot_sha256"] != snapshot
                or initial_n2["n1_sha256"] != original["n1_sha256"]):
            raise ValueError("N2 evidence is not bound to the initial N1 and database")
        response = call_once(self.key, self.prompt, q, self.schemas[q["db_id"]], {
            "schema_keys": keys, "schema_memory": self.schema_memory.get(q["db_id"], []),
            "initial_n1": original["plan"], "n2_observations": evidence_packet(original["plan"], initial_n2),
        })
        status, revised, detail = review_output(response, original["plan"], catalog)
        review = {"status": status, "attempts": 1, "usage": response.get("usage"), **detail}
        if revised is None:
            if status == "discarded":
                review["raw_output"] = response.get("content")
            return {**initial_n2, "reflection": review}
        n1_hash = hashlib.sha256(json.dumps(revised, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        checked = probe_plan(path, db_id=q["db_id"], catalog=catalog, keys=keys,
                             plan=revised, question=q["question"])
        return {**checked, "n1_sha256": n1_hash, "snapshot_sha256": snapshot,
                "reflection": {**review, "revised_plan": revised, "rechecked_by_n2": True,
                               "old_n1_sha256": original["n1_sha256"]}}

    @staticmethod
    def effective(record):
        reflection = record["N2"]["reflection"]
        if reflection["status"] != "revised":
            return record
        return {**record, "N1": {**record["N1"], "plan": reflection["revised_plan"],
                                  "n1_sha256": record["N2"]["n1_sha256"]}}

    def _n3(self, q, record):
        return super()._n3(q, self.effective(record))

    def _n4(self, q, record):
        return super()._n4(q, self.effective(record))


def compare(cases, old, old_scores, three_way, workers):
    questions = load_questions()
    totals, details, changes = Counter(), {}, []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = []
        for case_id, case in cases.items():
            q = questions[case_id]
            before, after = old[case_id]["M1"], case["M1"]
            candidate = {}
            for key, node in (("original", before["N4"]), ("reflection", after["N4"])):
                if node["status"] == "done":
                    candidate[key] = node["sql"]
            jobs.append(pool.submit(score_question, (case_id, q["db_id"], q["difficulty"], q["SQL"],
                                                     candidate, {}, False)))
        for job in as_completed(jobs):
            case_id, row = job.result()
            scores = [row["candidates"].get(label, {}).get("ex", 0) for label in ("original", "reflection")]
            before, after = scores
            review = cases[case_id]["M1"]["N2"]["reflection"]
            pending = bool(old_scores[case_id]["gold_pending_reason"])
            axes = ["all", "reflection_" + review["status"]]
            if not pending:
                axes.append("without_pending")
            for axis in axes:
                totals.update({f"{axis}:total": 1, f"{axis}:original": before, f"{axis}:reflection": after})
                totals[f"{axis}:original_{before}_reflection_{after}"] += 1
            if old_scores[case_id]["ex"] != before:
                changes.append(case_id)
            baseline = three_way[case_id]["ex"]
            totals.update({"direct": baseline["direct"], "n3_off": baseline["n3_off"]})
            if not pending:
                totals.update({"direct_without_pending": baseline["direct"], "n3_off_without_pending": baseline["n3_off"]})
            details[case_id] = {**row, "before_ex": before, "after_ex": after, "gold_pending": pending,
                                "review": review["status"], "sections_changed": review.get("sections_changed", []),
                                "direct_ex": baseline["direct"], "n3_off_ex": baseline["n3_off"]}
    return {"summary": dict(totals), "original_score_changes_on_rescore": sorted(changes),
            "cases": dict(sorted(details.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--score", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6, choices=range(1, 13))
    args = parser.parse_args()
    if any(p.exists() for p in (args.output, args.score, args.output.with_suffix(".events.jsonl"))):
        parser.error("Choose new output paths")
    cases, scores, *_ = frozen_inputs()
    three_way = load(THREE_WAY)
    if three_way["cases"].keys() != cases.keys() or three_way["with_memory_trace_sha256"] != sha256(WORKFLOW):
        raise ValueError("The three-arm comparison is not for the frozen workflow")
    key = getpass.getpass("Thingo API key: ").strip()
    if not key:
        parser.error("API key required")
    batch = Reflection(key, args.output, cases)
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
    report = compare(batch.state["cases"], cases, scores, three_way["cases"], args.workers)
    if any(sqlite_hash(path) != fingerprint for path, fingerprint, _, _ in batch.snapshots.values()):
        raise ValueError("Database snapshot changed during replay")
    report.update(version=VERSION, metric="BIRD SQLite exact set EX", timeout_seconds=TIMEOUT,
                  workflow_sha256=sha256(args.output), control_sha256=sha256(WORKFLOW))
    with args.score.open("x", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(json.dumps({key: report[key] for key in ("summary", "original_score_changes_on_rescore")}, indent=2))


if __name__ == "__main__":
    main()
