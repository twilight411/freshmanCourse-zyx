"""Checked handoff from frozen N2 evidence to the SQL generation stage."""

import json
import re

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from bird_dev2024_n1_compare import reference
from bird_dev2024_n1_score import resolve_column
from bird_dev2024_workflow_audit import date_use, parsed_filters
from n0_intent_guard import inspect_n0_alignment


def evidence_packet(n1, n2):
    filters = []
    for item in n2["filters"]:
        status = item["status"]
        checks = []
        for row in item.get("values", []):
            checked = {"proposed": row["proposed_value"], "status": row["status"]}
            for field in ("exact_count", "stored_value", "reason", "country", "question_quote", "canonical_hint"):
                if field in row:
                    checked[field] = row[field]
            if row.get("candidates"):
                checked["search_candidates"] = row["candidates"]
            if row.get("distinct_probe", {}).get("truncated"):
                checked["search_truncated"] = True
            checks.append(checked)
        entry = {"id": item["binding_id"], "binding": item["proposed"], "status": status,
                 "value_checks": checks}
        for key in ("reason", "date_probe", "missing_value_probe"):
            if key in item:
                entry[key] = item[key]
        filters.append(entry)
    joins = [
        {"id": item["binding_id"], "keys": item["proposed"], "status": item["status"],
         "declared_key": item.get("declared_key"), "physical_status": item.get("physical_status"),
         "semantic_status": item.get("semantic_status", "unverified")}
        for item in n2["joins"]
    ]
    return {"filters": filters, "joins": joins, "pending": n1["pending"], "notices": n2["notices"]}


def parse_model_sql(content):
    def unique_object(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError("Duplicate response field")
        return values

    item = json.loads(content, object_pairs_hook=unique_object)
    if (not isinstance(item, dict) or set(item) != {"sql", "outputs"}
            or not isinstance(item["sql"], str) or not item["sql"].strip()
            or not isinstance(item["outputs"], list) or not item["outputs"]
            or not all(isinstance(field, str) and field.strip() for field in item["outputs"])):
        raise ValueError("Expected sql and a nonempty outputs array")
    return item


def explicit_count_only(question):
    return bool(re.match(r"\s*how many\b", question, re.I)
                and question.count("?") <= 1
                and not re.search(r"\band\s+(?:what|which|give|list|how|show|provide)\b|\b(?:per|each|respectively)\b",
                                  question, re.I))


def ref(table, column):
    return f"{table}.{column}".casefold()


def key_pair(row):
    return tuple(sorted((ref(row["left_table"], row["left_column"]), ref(row["right_table"], row["right_column"]))))


def table_pair(edge):
    return tuple(sorted(term.rsplit(".", 1)[0] for term in edge))


def declared_pairs(keys):
    return {
        tuple(sorted((ref(table, source), ref(fk["to_table"], target))))
        for table, metadata in keys.items() for fk in metadata["foreign_keys"]
        for source, target in zip(fk["from_columns"], fk["to_columns"])
    }


def projected_columns(tree, catalog):
    qualified = qualify(tree.copy(), dialect="sqlite", schema=catalog, expand_stars=False,
                        validate_qualify_columns=False, allow_partial_qualification=True,
                        quote_identifiers=False, identify=False)
    scopes = traverse_scope(qualified)
    if not scopes:
        return set()
    scope = scopes[-1]
    return {column for item in scope.expression.selects for node in item.find_all(exp.Column)
            if (column := resolve_column(node, scope, catalog))}


def inspect_candidate(sql, outputs, question, n1, packet, catalog, keys, *, n0_constraints=None):
    statements = sqlglot.parse(sql, read="sqlite")
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        raise ValueError("Expected a single read-only query")
    tree = statements[0]
    findings = []

    def flag(code, severity, detail):
        findings.append({"code": code, "severity": severity, "detail": detail})

    selections = tree.selects
    if any(isinstance(item.unalias(), exp.Star) or (
        isinstance(item.unalias(), exp.Column) and item.unalias().is_star
    ) for item in selections):
        flag("OUTPUT_WILDCARD", "hard", "List only requested output columns, with no top-level wildcard.")
    if len(selections) != len(outputs):
        flag("OUTPUT_ARITY", "hard", f"SQL returns {len(selections)} columns but declared {len(outputs)} answer fields.")
    if explicit_count_only(question) and len(selections) != 1:
        flag("COUNT_QUESTION_OUTPUT", "hard", "This question asks for one count, only return the count column.")

    if n0_constraints:
        findings.extend(inspect_n0_alignment(sql, outputs, n0_constraints, catalog))

    predicates, null_equality = parsed_filters(sql, catalog)
    if null_equality:
        flag("NULL_EQUALITY", "hard", "Use IS NULL or IS NOT NULL for SQL NULL.")
    facts, _ = reference(sql, catalog)
    locked_cols = set((n0_constraints or {}).get("locked_output_columns") or [])
    selected_refs = {
        ref(col["table"], col["column"])
        for col in n1["columns"]
        if "select" in col["roles"]
        and not col.get("alternative")
        and (not locked_cols or col["column"].casefold() in locked_cols)
    }
    projected = projected_columns(tree, catalog)
    if selected_refs - projected:
        flag("N1_OUTPUT_BINDING_CHANGED", "review", sorted(selected_refs - projected))
    auxiliary_refs = {ref(col["table"], col["column"]) for col in n1["columns"]
                      if "select" not in col["roles"] and set(col["roles"]) <= {"filter", "join", "order"}}
    if projected & auxiliary_refs:
        flag("AUXILIARY_COLUMN_IN_OUTPUT", "review", sorted(projected & auxiliary_refs))

    for item in packet["filters"]:
        binding = item["binding"]
        if binding.get("alternative"):
            continue
        column = ref(binding["table"], binding["column"])
        observed = predicates.get(column, [])
        direct = [predicate for predicate in observed if predicate["column_form"] == "column"]
        for value in item["value_checks"]:
            if value["status"] == "verified_alias":
                if any(value["proposed"] in pred["literals"] and value["stored_value"] not in pred["literals"]
                       for pred in direct if pred["operator"] in {"eq", "in"}):
                    flag("REFUTED_ALIAS_REUSED", "hard", f"{column}: use verified {value['stored_value']!r}.")
                elif not any(value["stored_value"] in pred["literals"] for pred in observed):
                    flag("VERIFIED_ALIAS_NOT_LOCATED", "review", f"{column}: verified {value['stored_value']!r}.")
            elif value.get("exact_count") == 0 and any(
                pred["operator"] in {"eq", "in"} and value["proposed"] in pred["literals"] for pred in direct
            ):
                flag("ZERO_HIT_LITERAL_REUSED", "review", f"{column}: {value['proposed']!r} had zero exact matches.")
        if not observed and item["status"] in {"observed", "value_verified"}:
            flag("N2_FILTER_NOT_LOCATED", "review", f"{column}: verified physical evidence; re-check the question.")
        elif observed and item["status"] in {"observed", "value_verified"}:
            operator = binding["operator"]
            matching = [predicate for predicate in observed if predicate["operator"] == operator]
            if not matching and operator in {"eq", "in", "is_null", "is_not_null", "gt", "gte", "lt", "lte"}:
                flag("N2_FILTER_OPERATOR_CHANGED", "review", f"{column}: candidate operator was {operator}.")
            supported = {row["stored_value"] for row in item["value_checks"]
                         if row["status"] in {"exact_match", "present_in_column", "verified_alias"}
                         and row.get("stored_value") is not None}
            if supported and matching and item.get("date_probe") is None and not any(
                supported <= set(predicate["literals"]) for predicate in matching
            ):
                flag("N2_FILTER_VALUE_CHANGED", "review", f"{column}: observed spellings {sorted(supported)!r}.")
        date = item.get("date_probe", {})
        representation = date.get("raw_representations_on_bound_days", {})
        if (date.get("status") == "day_format_supported" and date.get("noncanonical")
                and binding["operator"] == "eq" and representation.get("status") == "ok"
                and not representation.get("truncated") and representation.get("values")):
            use = date_use(date, observed, "eq")
            if use == "raw_or_other_date_expression" and any(
                pred["operator"] == "eq" and pred["column_form"] == "column"
                and any(day in pred["literals"] and day not in representation["values"]
                        for day in date["canonical_days"]) for pred in direct
            ):
                flag("RAW_DATE_MISSES_STORED_TIMESTAMP", "hard",
                     f"{column}: raw day equality misses verified timestamps; compare at day grain.")

    expected = {}
    for item in packet["joins"]:
        for row in item["keys"]:
            if row.get("alternative") or item["declared_key"] not in {"declared_single", "declared_composite"}:
                continue
            edge = key_pair(row)
            expected.setdefault(table_pair(edge), set()).add(edge)
    declared = declared_pairs(keys)
    for edge in facts["join_edges"]:
        domain = table_pair(edge)
        if domain in expected and edge not in expected[domain]:
            flag("JOIN_KEY_CHANGED", "review", {"actual": edge, "actual_declared": edge in declared,
                                                "proposed_declared": sorted(expected[domain])})
    for item in packet["joins"]:
        if item["declared_key"] != "declared_composite" or any(row.get("alternative") for row in item["keys"]):
            continue
        group = {key_pair(row) for row in item["keys"]}
        if facts["join_edges"] & group and group - facts["join_edges"]:
            flag("COMPOSITE_JOIN_PARTIAL", "hard", sorted(group - facts["join_edges"]))
    for group in expected.values():
        if facts["join_edges"].isdisjoint(group):
            flag("N1_JOIN_NOT_LOCATED", "review", sorted(group))
    return findings
