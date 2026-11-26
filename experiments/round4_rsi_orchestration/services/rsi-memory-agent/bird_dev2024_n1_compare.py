"""Compare artifacts from the two N1-only Dev 2024 runs without generating SQL."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from bird_dev2024_n1_experiment import AUDIT, load_questions
from bird_dev2024_n1_score import exact_catalog, gold_bindings, parse_candidate, read_events, resolve_column


CORE = ("tables", "columns", "join_edges")
DIMENSIONS = (*CORE, "filter_columns", "filter_values", "filter_conditions")
ROLES = {"select", "filter", "join", "group", "order", "metric"}
SIMPLE_OPERATORS = {
    exp.EQ: "eq", exp.NEQ: "neq", exp.GT: "gt", exp.GTE: "gte", exp.LT: "lt",
    exp.LTE: "lte", exp.Like: "like", exp.Is: "is", exp.Between: "between", exp.In: "in",
}
NEGATE = {
    "eq": "neq", "neq": "eq", "gt": "lte", "gte": "lt", "lt": "gte", "lte": "gt",
    "like": "not_like", "in": "not_in", "between": "not_between", "is_null": "is_not_null",
}
REVERSE = {"eq": "eq", "neq": "neq", "gt": "lt", "gte": "lte", "lt": "gt", "lte": "gte"}
OPERATORS = {
    *REVERSE, *NEGATE, *NEGATE.values(), "contains", "unknown",
} - {"is"}


def empty():
    return {key: set() for key in DIMENSIONS}


def condition(out, ref, operator, values, right=""):
    out["filter_columns"].add(ref)
    if right:
        out["filter_columns"].add(right)
    if operator == "contains" and len(values) == 1:
        operator = "like"
        value = values[0]
        values = [value if value.startswith("%") and value.endswith("%") else f"%{value}%"]
    if operator in {"in", "not_in"}:
        values = sorted(set(values))
    elif operator in {"eq", "neq"} and right and ref > right:
        ref, right = right, ref
    out["filter_values"].update((ref, value) for value in values)
    if values or right or operator in {"is_null", "is_not_null"}:
        out["filter_conditions"].add((ref, operator, tuple(values), right))


def flat_predicates(node, negated=False):
    if isinstance(node, (exp.And, exp.Or)):
        yield from flat_predicates(node.this, negated)
        yield from flat_predicates(node.expression, negated)
    elif isinstance(node, exp.Paren):
        yield from flat_predicates(node.this, negated)
    elif isinstance(node, exp.Not):
        yield from flat_predicates(node.this, not negated)
    else:
        yield node, negated


def literal(node):
    if isinstance(node, exp.Literal):
        return str(node.this)
    if isinstance(node, exp.Boolean):
        return str(node.this).lower()
    if isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal):
        return "-" + str(node.this.this)
    return None


def underlying(node, scope, catalog):
    if node is None or node.find(exp.Subquery, exp.Select):
        return None
    columns = {
        name for column in node.find_all(exp.Column)
        if (name := resolve_column(column, scope, catalog))
    }
    return next(iter(columns)) if len(columns) == 1 else None


def reference_condition(node, negated, scope, catalog):
    operator = SIMPLE_OPERATORS.get(type(node))
    if not operator:
        return None
    ref = underlying(node.this, scope, catalog)
    other, right, values = node.expression, "", []
    if operator == "between":
        values = [literal(node.args["low"]), literal(node.args["high"])]
    elif operator == "in":
        if node.args.get("query"):
            return None
        values = [literal(value) for value in node.expressions]
    elif operator == "is":
        if not isinstance(other, exp.Null):
            return None
        operator = "is_null"
    else:
        value = literal(other)
        if value is not None:
            values = [value]
        elif ref:
            right = underlying(other, scope, catalog)
        elif operator in REVERSE:
            ref = underlying(other, scope, catalog)
            values = [literal(node.this)]
            operator = REVERSE[operator]
    operator = NEGATE.get(operator) if negated else operator
    if not ref or not operator or None in values or not (values or right or operator in {"is_null", "is_not_null"}):
        return None
    return ref, operator, values, right


def reference(sql, catalog):
    out = empty()
    old = gold_bindings(sql, catalog)
    for name in CORE:
        out[name] = old[name]
    tree = qualify(sqlglot.parse_one(sql, read="sqlite"), dialect="sqlite", schema=catalog,
                   expand_stars=False, validate_qualify_columns=False,
                   allow_partial_qualification=True, quote_identifiers=False, identify=False)
    skipped = Counter()
    for scope in traverse_scope(tree):
        query = scope.expression
        filters = [query.args[key].this for key in ("where", "having", "qualify") if query.args.get(key)]
        filters += [branch.this for branch in scope.find_all(exp.If)]
        ons = [join.args["on"] for join in query.args.get("joins") or [] if join.args.get("on")]
        for expr in (*filters, *ons):
            for node, negated in flat_predicates(expr):
                if isinstance(node, exp.EQ) and isinstance(node.this, exp.Column) and isinstance(node.expression, exp.Column):
                    left, right = node.this, node.expression
                    if left.table and right.table and left.table != right.table and not negated:
                        a = resolve_column(left, scope, catalog)
                        b = resolve_column(right, scope, catalog)
                        if a and b:
                            out["join_edges"].add(tuple(sorted((a, b))))
                            continue
                item = reference_condition(node, negated, scope, catalog)
                if item:
                    condition(out, *item)
                else:
                    skipped[type(node).__name__] += 1
    return out, skipped


def parse_previous(content, raw_catalog):
    plan_all, preferred, issues, plan = parse_candidate(content, raw_catalog, normalize_shapes=True)
    current, primary = empty(), empty()
    for name in CORE:
        current[name], primary[name] = plan_all[name], preferred[name]
    if plan:
        filters = plan.get("filters")
        joins = plan.get("joins")
        for row in filters if isinstance(filters, list) else []:
            if (not isinstance(row, list) or len(row) != 4 or not isinstance(row[0], list)
                    or len(row[0]) != 2 or not all(isinstance(x, str) for x in row[0])
                    or not isinstance(row[1], str) or row[1] not in OPERATORS
                    or not isinstance(row[2], list) or not all(isinstance(x, str) for x in row[2])):
                continue
            ref = ".".join(row[0]).casefold()
            for out in (current, primary):
                condition(out, ref, row[1], row[2])
        for row in joins if isinstance(joins, list) else []:
            if not isinstance(row, list) or len(row) != 4 or not isinstance(row[0], list):
                continue
            pairs = row[0]
            if len(pairs) == 2 and all(
                isinstance(x, list) and len(x) == 2 and all(isinstance(s, str) for s in x)
                for x in pairs
            ):
                pairs = [pairs]
            for pair in pairs:
                if (not isinstance(pair, list) or len(pair) != 2
                        or not all(isinstance(x, list) and len(x) == 2
                                   and all(isinstance(s, str) for s in x) for x in pair)):
                    continue
                refs = tuple(sorted(".".join(x).casefold() for x in pair))
                current["join_edges"].add(refs)
                if row[1] == "preferred":
                    primary["join_edges"].add(refs)
    raw_issues = parse_candidate(content, raw_catalog)[2] if plan else issues
    return current, primary, raw_issues


N0_BINDING_BASES = {"explicit_request", "evidence_hint", "schema_bridge", "alternative_interp"}


def parse_new(content, catalog, *, allow_n0_trace=False, valid_req_ids=None, valid_interp_ids=None):
    current, primary, issues = empty(), empty(), Counter()
    try:
        def unique_object(pairs):
            result = dict(pairs)
            if len(result) != len(pairs):
                issues["duplicate_json_key"] += 1
            return result

        plan = json.loads(content, object_pairs_hook=unique_object)
    except json.JSONDecodeError:
        issues["invalid_json"] += 1
        return current, primary, issues
    n0_trace_keys = {"req_ids", "interp_id", "binding_basis"} if allow_n0_trace else set()
    fields = {
        "tables": ({"table"}, {"alternative"} | ({"interp_id", "binding_basis"} if allow_n0_trace else set())),
        "columns": ({"table", "column", "roles"}, {"alternative"} | n0_trace_keys),
        "filters": ({"table", "column", "operator", "values"}, {"alternative", "right_table", "right_column"} | n0_trace_keys),
        "joins": ({"edge_id", "left_table", "left_column", "right_table", "right_column"},
                  {"alternative", "left_role", "right_role"} | n0_trace_keys),
        "pending": ({"kind", "target"}, n0_trace_keys),
    }
    if not isinstance(plan, dict):
        issues["root_shape"] += 1
        return current, primary, issues
    if plan.keys() != fields.keys():
        issues["root_shape"] += 1

    def check_ref(table, column=None):
        if table not in catalog:
            issues["unknown_or_nonexact_table"] += 1
        elif column is not None and column not in catalog[table]:
            issues["unknown_or_nonexact_column"] += 1
        return table.casefold() if column is None else f"{table.casefold()}.{column.casefold()}"

    non_str_keys = {"alternative", "roles", "values"} | ({"req_ids"} if allow_n0_trace else set())
    for field, (required, optional) in fields.items():
        if not isinstance(plan.get(field), list):
            issues[f"{field}_shape"] += 1
            continue
        for item in plan[field]:
            if (not isinstance(item, dict) or not required <= item.keys() or item.keys() - required - optional
                    or any(not isinstance(value, str) or not value for key, value in item.items()
                           if key not in non_str_keys)
                    or not isinstance(item.get("alternative", False), bool)):
                issues[f"{field}_item_shape"] += 1
                continue
            if allow_n0_trace:
                if "req_ids" in item:
                    req_ids = item["req_ids"]
                    if not isinstance(req_ids, list) or not req_ids or not all(isinstance(r, str) and r for r in req_ids):
                        issues["n0_trace_shape"] += 1
                        continue
                    if valid_req_ids is not None and any(r not in valid_req_ids for r in req_ids):
                        issues["unknown_n0_req_id"] += 1
                if "interp_id" in item and valid_interp_ids is not None and item["interp_id"] not in valid_interp_ids:
                    issues["unknown_n0_interp_id"] += 1
                if "binding_basis" in item and item["binding_basis"] not in N0_BINDING_BASES:
                    issues["n0_binding_basis"] += 1
            targets = (current,) if item.get("alternative") else (current, primary)
            if field == "tables":
                ref = check_ref(item["table"])
                for target in targets:
                    target["tables"].add(ref)
            elif field in {"columns", "filters"}:
                ref = check_ref(item["table"], item["column"])
                if field == "columns":
                    roles = item["roles"]
                    if (not isinstance(roles, list) or not roles
                            or not all(isinstance(role, str) and role in ROLES for role in roles)):
                        issues["column_roles"] += 1
                else:
                    values = item["values"]
                    if (item["operator"] not in OPERATORS or not isinstance(values, list)
                            or not all(isinstance(value, str) for value in values)
                            or ("right_table" in item) != ("right_column" in item)):
                        issues["filter_item_shape"] += 1
                        continue
                    right = check_ref(item["right_table"], item["right_column"]) if "right_table" in item else ""
                    for target in targets:
                        condition(target, ref, item["operator"], values, right)
                        if right:
                            target["columns"].add(right)
                            target["tables"].add(item["right_table"].casefold())
                for target in targets:
                    target["columns"].add(ref)
                    target["tables"].add(item["table"].casefold())
            elif field == "joins":
                left = check_ref(item["left_table"], item["left_column"])
                right = check_ref(item["right_table"], item["right_column"])
                for target in targets:
                    target["join_edges"].add(tuple(sorted((left, right))))
                    target["columns"].update((left, right))
                    target["tables"].update((item["left_table"].casefold(), item["right_table"].casefold()))
            elif item["kind"] not in {"missing_match", "ambiguous_binding", "evidence_conflict", "value_check", "join_check"}:
                issues["pending_kind"] += 1
    return current, primary, issues


def serialize(bindings):
    return {name: sorted(items) for name, items in bindings.items()}


def metrics(predictions, references, ids):
    report = {dim: Counter() for dim in DIMENSIONS}
    for case_id in ids:
        expected, actual = references[case_id], predictions[case_id]
        for dim, counts in report.items():
            gold, linked = expected[dim], actual[dim]
            counts.update({"reference": len(gold), "predicted": len(linked), "matched": len(gold & linked),
                           "reference_cases": bool(gold), "complete_cases": bool(gold and gold <= linked),
                           "exact_cases": bool(gold and gold == linked)})
    return {dimension: dict(counts) for dimension, counts in report.items()}


def transitions(before, after, references):
    changes = {name: Counter() for name in DIMENSIONS}
    for case_id, expected in references.items():
        old, new = before[case_id], after[case_id]
        for name, gold in expected.items():
            if not gold:
                continue
            old_complete, new_complete = gold <= old[name], gold <= new[name]
            if new_complete != old_complete:
                changes[name]["gained" if new_complete else "lost"] += 1
    return {name: dict(counts) for name, counts in changes.items()}


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--output", type=Path, required=True)
    opts = args.parse_args()
    questions = load_questions()
    files = {version: AUDIT / f"bird_dev2024_n1_schema_{version}.events.jsonl" for version in ("v2", "v3")}
    all_ids = sorted(questions)
    historical = json.loads((AUDIT / "bird_dev_sqlite_error_replay_v1_1.json").read_text(encoding="utf-8"))["cases"]
    historical_ids = [case_id for case_id in all_ids if historical.get(case_id, {}).get("M1", {}).get("N1", {}).get("status") == "done"]
    catalogs = {name: exact_catalog(name) for name in {q["db_id"] for q in questions.values()}}
    references, skipped, cases = {}, Counter(), {}
    for case_id, question in questions.items():
        catalog = catalogs[question["db_id"]]
        lower = {table.casefold(): {name.casefold(): typ for name, typ in cols.items()} for table, cols in catalog.items()}
        references[case_id], omitted = reference(question["SQL"], lower)
        skipped.update(omitted)
        cases[case_id] = {"db_id": question["db_id"], "reference": serialize(references[case_id])}
    comparison = {
        "question_count": len(all_ids), "reference_unscored_predicate_shapes": dict(skipped), "arms": {},
        "historical_error_subset_count": len(historical_ids), "cases": cases,
    }
    parsable, predictions = {}, {}
    for version, file in files.items():
        identity, dispatched, outcomes = read_events(file)
        if dispatched != set(all_ids) or outcomes.keys() != questions.keys():
            raise ValueError(f"{version} journal does not cover the full review set")
        prompt = AUDIT / f"N1-Schema-Linking-{version}.prompt.txt"
        if hashlib.sha256(prompt.read_bytes()).hexdigest() != identity["prompt_sha256"]:
            raise ValueError(f"{version} prompt has changed")
        parser = parse_previous if version == "v2" else parse_new
        all_preds, primary_preds = {}, {}
        parsable[version] = set()
        counts, finish, tokens = Counter(), Counter(), []
        for case_id, event in outcomes.items():
            status = event["status"]
            counts[status] += 1
            issues = Counter()
            if status == "response":
                finish[str(event.get("finish_reason"))] += 1
                usage = (event.get("usage") or {}).get("completion_tokens")
                if isinstance(usage, int):
                    tokens.append(usage)
                all_preds[case_id], primary_preds[case_id], issues = parser(
                    event["content"], catalogs[questions[case_id]["db_id"]],
                )
                counts["contract_ok"] += not issues
                counts.update(issues.keys())
                if "invalid_json" not in issues:
                    parsable[version].add(case_id)
            else:
                all_preds[case_id], primary_preds[case_id] = empty(), empty()
            cases[case_id][version] = {
                "status": status, "issues": dict(issues),
                "primary": serialize(primary_preds[case_id]), "all": serialize(all_preds[case_id]),
            }
        tokens.sort()
        comparison["arms"][version] = {
            "run_identity": identity, "counts": dict(counts), "finish_reasons": dict(finish),
            "completion_tokens": {"p50": tokens[len(tokens)//2] if tokens else None,
                                  "p95": tokens[(95*len(tokens)+99)//100-1] if tokens else None,
                                  "max": tokens[-1] if tokens else None},
            "all": metrics(all_preds, references, all_ids),
            "primary": metrics(primary_preds, references, all_ids),
            "historical_error_subset": metrics(primary_preds, references, historical_ids),
        }
        predictions[version] = primary_preds
    both_parseable = sorted(parsable["v2"] & parsable["v3"])
    comparison["both_parseable"] = {
        "count": len(both_parseable),
        **{version: metrics(pred, references, both_parseable) for version, pred in predictions.items()},
    }
    comparison["primary_complete_case_changes"] = transitions(predictions["v2"], predictions["v3"], references)
    opts.output.write_text(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Compared {len(all_ids)} paired N1 outputs ({len(both_parseable)} parseable in both versions).")


if __name__ == "__main__":
    main()
