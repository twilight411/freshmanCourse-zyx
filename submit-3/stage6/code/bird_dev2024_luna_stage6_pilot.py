"""Run a scoped Luna pilot with one shared initial SQL and an optional repair pass."""

import argparse
import getpass
import hashlib
import os
from pathlib import Path

from bird_dev2024_luna_legacy import ARM, BUDGETS_ALL, TIMEOUT, provider_failure, run_workflow
from bird_dev2024_luna_n3_off import LunaN3Off, inputs, read
from bird_dev2024_n3_off_all import verify


AUDIT = Path(__file__).resolve().parents[2] / "audit" / "n3-query-memory"
MANIFEST = AUDIT / "stage6_holdout_manifest.json"


def load_pilot(manifest_path=MANIFEST):
    manifest = read(manifest_path)
    audit_ids = read(AUDIT / "stage6_replay_53.json")["cases"].keys()
    identity, questions, baseline, _, frozen = inputs()
    ids = manifest["cases"].keys()
    if ids & audit_ids or not ids <= questions.keys() or not 10 <= len(ids) <= 60:
        raise ValueError("Pilot selection is not a disjoint, scoped holdout")
    # Both online and adjudication stages get their own copy; only adjudication sees Gold.
    online = {cid: {key: questions[cid][key] for key in ("question", "evidence", "db_id")} for cid in ids}
    identity = {**identity, "pilot": "stage6-verified-repair-v1", "pilot_case_ids": list(ids),
                "rules_authored_on": "stage6_replay_53", "shared_draft": True}
    if "frozen_expanded_memory" in manifest:
        rules = Path(__file__).with_name("stage6_verified_memory.py")
        fingerprint = hashlib.sha256(rules.read_bytes()).hexdigest()
        tuning_ids = read(MANIFEST)["cases"].keys()
        prior_audit = read(AUDIT / "luna-experiment-export" / "workflow_regression_audit.json").keys()
        if (manifest["frozen_expanded_memory"] != fingerprint or ids & (tuning_ids | prior_audit)
                or not set(manifest["counterexamples"]) <= ids):
            raise ValueError("Frozen memory or confirmation-cohort provenance changed")
        identity.update(pilot="stage6-expanded-confirmation-v1", frozen_expanded_memory=fingerprint,
                        confirmation_manifest=hashlib.sha256(manifest_path.read_bytes()).hexdigest())
    return manifest, identity, online, {cid: baseline[cid] for cid in ids}, {cid: frozen[cid] for cid in ids}, questions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--expanded-memory", action="store_true", help="Enable the scoped post-pilot repair extensions")
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 17))
    args = parser.parse_args()
    manifest, identity, online, baseline, frozen, questions = load_pilot(args.manifest)
    if args.report:
        from stage6_verified_memory import compare
        compare(manifest, identity, online, baseline, questions, args.trace, args.report, args.workers,
                expanded=args.expanded_memory or "frozen_expanded_memory" in identity)
        return
    key = (os.environ.pop("OPENAI_API_KEY", None) or getpass.getpass("OpenAI credential: ")).strip()
    if not key:
        parser.error("API credential required")
    batch = LunaN3Off(key, args.trace, online, identity, cached=frozen)
    resumed = batch.retry_failed_requests()
    if resumed:
        print(f"Retrying {resumed} interrupted drafts", flush=True)
    run_workflow(batch, args.workers, stage_timeout_ms=2 * len(BUDGETS_ALL) * 3 * TIMEOUT * 1000 + 45000)
    cases = batch.state["cases"]
    if batch.stop.is_set() or any(provider_failure(case[ARM].get("N4", {})) for case in cases.values()):
        parser.error("Provider interrupted the pilot; resume this trace")
    verify(cases, baseline)
    print(f"Saved {len(cases)} shared drafts", flush=True)


if __name__ == "__main__":
    main()
