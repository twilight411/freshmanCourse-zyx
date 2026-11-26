"""Load the published Memory bundle and select rules for RSI N3.

The caller supplies trusted, frozen N1 decisions and N2 evidence for the same
run. Each decision has a unique decision_id and an operation, plus any fields
required by the matching rule. Column names use table.column without quoting.
Each evidence entry has decision_id, fact, evidence_id, and status. A fact
needs status "verified" and must not have status "refuted" on that decision.
Pass enabled=False for the B1 arm. This module does not execute probes or SQL.
"""

import json
from collections import defaultdict
from pathlib import Path
import re


DEFAULT_BUNDLE = (
    Path(__file__).resolve().parents[2] / "memory_registry" / "bird_sqlite_n3_v1_1.json"
)
_SCHEMA_VERSION = "rsi.n3.memory.v1"


def load_n3_memory(path=DEFAULT_BUNDLE):
    """Return a validated bundle. A damaged release fails at load time."""
    with Path(path).open(encoding="utf-8") as stream:
        bundle = json.load(stream)

    if not isinstance(bundle, dict) or bundle.get("schema_version") != _SCHEMA_VERSION:
        raise ValueError("Unsupported N3 Memory schema")
    if not bundle.get("bundle_version") or not bundle.get("dialect"):
        raise ValueError("N3 Memory requires a bundle version and dialect")
    if not isinstance(bundle.get("rules"), list) or not bundle["rules"]:
        raise ValueError("N3 Memory requires a nonempty list of rules")

    rule_ids = set()
    for rule in bundle["rules"]:
        for field in ("rule_id", "operation", "category", "guidance", "verification"):
            if not isinstance(rule.get(field), str) or not rule[field].strip():
                raise ValueError(f"N3 rule has an invalid {field}")
        rule_id = rule["rule_id"]
        if rule_id in rule_ids:
            raise ValueError(f"Duplicate N3 rule ID: {rule_id}")
        rule_ids.add(rule_id)

        scope = rule["scope"]
        if scope and (
            not scope.get("db_id")
            or not re.fullmatch(r"[0-9a-f]{64}", scope.get("snapshot_sha256", ""))
            or not scope.get("columns")
        ):
            raise ValueError(f"Local N3 rule lacks a database, snapshot, or columns: {rule_id}")
        if not rule.get("required_plan") or not rule.get("required_evidence"):
            raise ValueError(f"N3 rule lacks plan or evidence requirements: {rule_id}")
        if not rule.get("exceptions") or not rule.get("provenance"):
            raise ValueError(f"N3 rule lacks exceptions or provenance: {rule_id}")

    return bundle


def _matches(decision, conditions):
    for key, expected in conditions.items():
        if key not in decision:
            return False
        actual = decision[key]
        allowed = expected if isinstance(expected, list) else [expected]
        if not any(type(actual) is type(value) and actual == value for value in allowed):
            return False
    return True


def select_n3_memory(
    bundle,
    *,
    dialect,
    db_id,
    snapshot_sha256,
    decisions,
    evidence,
    enabled=True,
):
    """Return applicable rules and suppression reasons, with N2 evidence IDs."""
    result = {
        "bundle_version": bundle["bundle_version"],
        "active_rules": [],
        "suppressed_candidates": [],
    }
    if not enabled or dialect != bundle["dialect"]:
        return result

    observations = defaultdict(list)
    for item in evidence:
        fact_key = (item["decision_id"], item["fact"])
        observations[fact_key].append(item)

    decision_ids = set()
    for decision in decisions:
        decision_id = decision["decision_id"]
        if not decision_id or decision_id in decision_ids:
            raise ValueError("N1 decision IDs must be nonempty and unique in a run")
        decision_ids.add(decision_id)

        for rule in bundle["rules"]:
            if decision.get("operation") != rule["operation"]:
                continue
            scope = rule["scope"]
            if scope and (
                db_id != scope["db_id"] or decision.get("column") not in scope["columns"]
            ):
                continue

            entry = {"rule_id": rule["rule_id"], "decision_id": decision_id}
            exceptions = [
                exception["reason"]
                for exception in rule["exceptions"]
                if _matches(decision, exception["when"])
            ]
            binding = rule.get("evidence_binding_fields", [])
            evidence_ids = set()
            unmet_facts = []
            for fact in rule["required_evidence"]:
                match = [
                    item for item in observations[(decision_id, fact)]
                    if all(decision.get(field) and decision[field] == item.get(field) for field in binding)
                ]
                supported_by = {
                    item["evidence_id"] for item in match
                    if item["status"] == "verified" and item.get("evidence_id")
                }
                if not supported_by or any(item["status"] == "refuted" for item in match):
                    unmet_facts.append(fact)
                else:
                    evidence_ids.update(supported_by)
            if scope and snapshot_sha256 != scope["snapshot_sha256"]:
                entry["reason"] = "snapshot_mismatch"
            elif exceptions:
                entry.update(reason="exception", details=exceptions)
            elif not _matches(decision, rule["required_plan"]):
                entry["reason"] = "plan_requirements_unmet"
            elif unmet_facts:
                entry.update(reason="evidence_requirements_unmet", details=unmet_facts)
            else:
                result["active_rules"].append({
                    **entry,
                    "category": rule["category"],
                    "guidance": rule["guidance"],
                    "verification": rule["verification"],
                    "evidence_ids": sorted(evidence_ids),
                    "checks": [
                        contract["check"] for contract in rule.get("validation_contracts", [])
                        if _matches(decision, contract["when"])
                    ],
                })
                continue
            result["suppressed_candidates"].append(entry)

    return result
