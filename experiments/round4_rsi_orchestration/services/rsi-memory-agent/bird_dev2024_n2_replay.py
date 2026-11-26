"""Run only the N2 binding probes against frozen Dev 2024 N1 records."""

import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from bird_dev2024_n1_compare import parse_new
from bird_dev2024_n1_experiment import AUDIT, DB_ROOT, DEV, input_schema, load_questions, schema_keys
from bird_dev2024_n1_score import exact_catalog, read_events
from n2_binding_probe import probe_plan


def replay(event, question, catalog, run_probe):
    if event.get("status") != "response":
        return {"status": "blocked", "reason": "N1_NO_RESPONSE"}
    if event.get("finish_reason") != "stop":
        return {"status": "blocked", "reason": "N1_INCOMPLETE"}
    content = event["content"]
    _, _, issues = parse_new(content, catalog)
    if issues:
        return {"status": "blocked", "reason": "N1_CONTRACT_INVALID", "issues": dict(issues)}
    out = run_probe(json.loads(content), question["question"])
    out["n1_sha256"] = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return out


@lru_cache(maxsize=None)
def snapshot(db_id):
    path = DB_ROOT / db_id / f"{db_id}.sqlite"
    catalog = exact_catalog(db_id)
    return path, sqlite_hash(path), catalog, schema_keys(db_id, catalog)


def sqlite_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n1-journal", type=Path, default=AUDIT / "bird_dev2024_n1_schema_v3.events.jsonl")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", action="append", help="Repeat to select particular Dev 2024 IDs.")
    args = parser.parse_args()
    identity, attempted, outcomes = read_events(args.n1_journal)
    if identity["dataset_sha256"] != hashlib.sha256(DEV.read_bytes()).hexdigest():
        parser.error("The N1 journal uses a different dataset.")
    prompt = AUDIT / "N1-Schema-Linking-v3.prompt.txt"
    if identity["prompt_sha256"] != hashlib.sha256(prompt.read_bytes()).hexdigest():
        parser.error("The journal is not from the supported N1 v3 prompt.")
    questions = load_questions()
    schemas = {db_id: input_schema(db_id) for db_id in {row["db_id"] for row in questions.values()}}
    schema_bytes = json.dumps(schemas, sort_keys=True).encode()
    if hashlib.sha256(schema_bytes).hexdigest() != identity["input_schema_sha256"]:
        parser.error("The current SQLite schema projection differs from the frozen N1 input.")
    case_ids = sorted(attempted) if args.case is None else list(dict.fromkeys(args.case))
    if set(case_ids) - questions.keys():
        parser.error("An unknown Dev 2024 question ID was requested.")
    if args.output.exists():
        parser.error("The output already exists. Use a new path.")
    results = {}
    used_snapshots = {}
    for case_id in case_ids:
        question = questions[case_id]
        db_id = question["db_id"]
        path, fingerprint, catalog, keys = snapshot(db_id)
        used_snapshots[path] = fingerprint
        result = replay(outcomes.get(case_id, {}), question, catalog, lambda plan, text: probe_plan(
            path, db_id=db_id, catalog=catalog, keys=keys, plan=plan, question=text,
        ))
        results[case_id] = {"db_id": db_id, "snapshot_sha256": fingerprint, **result}
    for path, fingerprint in used_snapshots.items():
        if sqlite_hash(path) != fingerprint:
            parser.error(f"The SQLite snapshot changed during N2 replay: {path.name}")
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump({"format": "rsi.n2.binding-replay.v1", "n1_run": identity, "cases": results},
                  stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(f"Recorded {len(results)} N2 results.")


if __name__ == "__main__":
    main()
