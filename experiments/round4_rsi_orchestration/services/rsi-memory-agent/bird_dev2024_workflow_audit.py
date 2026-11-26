"""Summarize value-discovery evidence and its use in generated SQL, without EX."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from bird_dev2024_n1_compare import flat_predicates, reference_condition
from bird_dev2024_n1_score import load_catalog
from n2_value_discovery import iso_day


def unwrap_constant_date(value):
    if (isinstance(value, exp.Date) and isinstance(value.this, exp.Literal)
            and not any(arg for name, arg in value.args.items() if name != "this")):
        return value.this
    return value


def parsed_filters(sql, catalog):
    if not sql:
        return {}, []
    tree = qualify(sqlglot.parse_one(sql, read="sqlite"), dialect="sqlite", schema=catalog,
                   expand_stars=False, validate_qualify_columns=False, allow_partial_qualification=True,
                   identify=False, quote_identifiers=False)
    found, null_equality = defaultdict(list), []
    for scope in traverse_scope(tree):
        sources = [scope.expression.args[name].this for name in ("where", "having", "qualify")
                   if scope.expression.args.get(name)]
        sources.extend(branch.this for branch in scope.find_all(exp.If))
        sources.extend(join.args["on"] for join in scope.expression.args.get("joins") or [] if join.args.get("on"))
        for source in sources:
            for condition, negated in flat_predicates(source):
                if isinstance(condition, (exp.EQ, exp.NEQ)) and (
                    isinstance(condition.this, exp.Null) or isinstance(condition.expression, exp.Null)
                ):
                    null_equality.append(condition.sql(dialect="sqlite"))
                comparable = condition
                if isinstance(condition, (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE)):
                    lhs = unwrap_constant_date(condition.this)
                    rhs = unwrap_constant_date(condition.expression)
                    if lhs is not condition.this or rhs is not condition.expression:
                        comparable = condition.copy()
                        comparable.set("this", lhs.copy())
                        comparable.set("expression", rhs.copy())
                binding = reference_condition(comparable, negated, scope, catalog)
                if not binding:
                    continue
                column, operator, literals, right = binding
                lhs = condition.this
                found[column].append({"operator": operator, "literals": literals, "right": right,
                                      "column_form": lhs.key, "sql": condition.sql(dialect="sqlite")})
    return found, null_equality


def date_use(evidence, predicates, expected_operator):
    if not predicates:
        return "binding_absent_in_supported_ast"
    days = evidence["canonical_days"]
    stored = evidence.get("raw_representations_on_bound_days", {})
    day_functions = {"date", "datestrtodate", "timetostr", "substring"}
    for pred in predicates:
        if pred["operator"] != expected_operator or not set(days) <= {iso_day(value) for value in pred["literals"]}:
            continue
        if pred["column_form"] in day_functions:
            return "day_expression_with_matching_boundary"
        if (pred["operator"] == "eq" and stored.get("status") == "ok" and not stored.get("truncated")
                and len(stored.get("values", [])) == 1 and pred["literals"] == stored["values"]):
            return "exact_observed_stored_form"
        if pred["column_form"] == "column" and not evidence.get("noncanonical"):
            return "canonical_raw_column_boundary"
        return "raw_or_other_date_expression"
    return "different_value_or_expression"


def summarize(workflow):
    cases = workflow["cases"]
    catalogs = {db_id: load_catalog(db_id) for db_id in {case["db_id"] for case in cases.values()}}
    stages = {f"N{i}": Counter() for i in range(1, 7)}
    failures, date_counts, null_counts, event_counts, aliases, distinct = (Counter() for _ in range(6))
    examples, affected = {}, defaultdict(set)
    for case_id, case in cases.items():
        chain = case["M1"]
        if re.search(r"\b(?:premier league|grand prix)\b", case["question"], re.I):
            affected["event_mentions_in_question"].add(case_id)
        for stage, counts in stages.items():
            record = chain.get(stage, {})
            counts[record.get("status", "missing")] += 1
            if record.get("status") == "failed":
                failures[f"{stage}:{record.get('error')}"] += 1
        if chain.get("N3", {}).get("status") == "done" and any(
            rule["rule_id"] == "G13_AVG_NONNULL_DENOMINATOR" for rule in chain["N3"]["active_rules"]
        ):
            null_counts["ordinary_average_guidance_cases"] += 1
        sql = chain.get("N4", {}).get("sql") if chain.get("N4", {}).get("status") == "done" else None
        try:
            predicates, wrong_null = parsed_filters(sql, catalogs[case["db_id"]])
        except (sqlglot.errors.SqlglotError, ValueError):
            predicates, wrong_null = {}, []
        if wrong_null:
            null_counts["native_null_equality_in_sql"] += 1
        relevant = []
        for item in chain.get("N2", {}).get("filters", []):
            binding = item["proposed"]
            reference = f"{binding['table']}.{binding['column']}".casefold()
            usage = predicates.get(reference, [])
            details = {"binding_id": item["binding_id"], "binding": binding}
            date = item.get("date_probe")
            if date:
                affected["date"].add(case_id)
                date_counts["bindings"] += 1
                date_counts[date["status"]] += 1
                if date.get("noncanonical"):
                    date_counts["with_noncanonical_storage"] += 1
                if "raw_representations_on_bound_days" in date:
                    distinct["date"] += 1
                if date["status"] == "day_format_supported":
                    classification = date_use(date, usage, binding["operator"]) if sql else "no_n4_sql"
                    date_counts[f"SQL:{classification}"] += 1
                    details["date_sql_use"] = classification
                details["date"] = date
            missing = item.get("missing_value_probe")
            if missing:
                affected["null"].add(case_id)
                null_counts["bindings"] += 1
                null_counts[f"probe:{missing['status']}"] += 1
                if missing.get("stored_variants") is not None:
                    distinct["missing_text"] += 1
                    null_counts["with_text_markers"] += 1
                if missing.get("text_null_case_variants"):
                    null_counts["with_text_null_case_variants"] += 1
                if missing.get("sql_null"):
                    null_counts["with_native_sql_null"] += 1
                if binding["operator"] in {"is_null", "is_not_null"}:
                    classification = "no_n4_sql" if not sql else (
                        "same_native_null_operator" if any(
                            pred["operator"] == binding["operator"] and pred["column_form"] == "column"
                            for pred in usage
                        ) else "different_or_unrecognized_null_predicate"
                    )
                    null_counts["SQL:" + classification] += 1
                    details["null_sql_use"] = classification
                details["missing"] = missing
            is_event = reference in {"league.name", "races.name"}
            values = item.get("values", [])
            if is_event:
                affected["event"].add(case_id)
                event_counts["bindings"] += 1
                if not values:
                    event_counts["no_literal_probe"] += 1
                    details["event_probe_status"] = item["status"]
            for row in values:
                if is_event:
                    event_counts[row["status"]] += 1
                if row.get("distinct_probe") is not None:
                    distinct["names"] += 1
                if row.get("reason") == "LEAGUE_COUNTRY_AMBIGUOUS":
                    distinct["league"] += 1
                if row["status"] == "verified_alias":
                    affected["aliases"].add(case_id)
                    aliases[row["reason"]] += 1
                    carried = any(row["stored_value"] in pred["literals"] for pred in usage)
                    aliases["SQL:stored_value_seen" if carried else "SQL:stored_value_not_seen"] += 1
                if is_event or row.get("distinct_probe") is not None or row["status"] == "verified_alias":
                    details.setdefault("values", []).append(row)
            if len(details) > 2:
                details["model_predicates"] = usage
                relevant.append(details)
        if relevant or wrong_null:
            examples[case_id] = {"bindings": relevant, "null_equality": wrong_null,
                                 "n6": chain.get("N6", {}).get("outcome"), "sql": sql}
    return {
        "question_count": len(cases), "stages": stages, "failed_stage_errors": failures,
        "distinct_probes": distinct, "date": date_counts, "null": null_counts,
        "event_name_values": event_counts, "verified_aliases": aliases,
        "explicit_event_mentions_without_bound_name_probe": sorted(affected["event_mentions_in_question"] - affected["event"]),
        "affected_case_counts": {label: len(ids) for label, ids in affected.items()},
        "cases_with_value_evidence": examples,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("trace", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    summary = summarize(json.loads(args.trace.read_text(encoding="utf-8")))
    args.output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "cases_with_value_evidence"},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
