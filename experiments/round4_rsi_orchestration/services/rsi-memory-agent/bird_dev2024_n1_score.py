"""Compare explicit N1 bindings to published Gold ASTs, offline only."""

from collections import Counter
from contextlib import closing
import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope

from bird_dev2024_n1_experiment import AUDIT, DB_ROOT, load_questions


DIMENSIONS = ("tables", "columns", "join_edges", "equality_literals")


def new_bindings():
    return {name: set() for name in DIMENSIONS}


def load_catalog(db_id):
    return {
        table.casefold(): {column.casefold(): kind for column, kind in columns.items()}
        for table, columns in exact_catalog(db_id).items()
    }


def exact_catalog(db_id):
    file = DB_ROOT / db_id / (db_id + ".sqlite")
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
        tables = [r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )]
        return {
            table: {row[1]: row[2] or "UNKNOWN" for row in db.execute(
                "SELECT * FROM pragma_table_info(?)", (table,)
            )}
            for table in tables
        }


def canonical_ref(table, column, catalog):
    table, column = table.casefold(), column.casefold()
    if column in catalog.get(table, {}):
        return f"{table}.{column}"
    return None


def edge(a, b):
    if a and b and a.partition(".")[0] != b.partition(".")[0]:
        return tuple(sorted((a, b)))
    return None


def resolve_column(column, scope, catalog, depth=0):
    if not isinstance(column, exp.Column) or scope is None or depth > 10:
        return None
    name, alias = column.name.casefold(), column.table.casefold()
    sources = {key.casefold(): value for key, (_node, value) in scope.selected_sources.items()}
    if alias:
        source = sources.get(alias)
    else:
        matches = [s for s in sources.values() if isinstance(s, exp.Table) and name in catalog.get(s.name.casefold(), {})]
        source = matches[0] if len(matches) == 1 else None
    if isinstance(source, exp.Table):
        return canonical_ref(source.name, name, catalog)
    if isinstance(source, Scope):
        projections = [p.unalias() for p in source.expression.selects if p.alias_or_name.casefold() == name]
        if len(projections) == 1:
            return resolve_column(projections[0], source, catalog, depth + 1)
        return None
    if alias:
        return resolve_column(column, scope.parent, catalog, depth + 1)
    return None


def gold_bindings(sql, catalog):
    tree = sqlglot.parse_one(sql, read="sqlite")
    tree = qualify(tree, dialect="sqlite", schema=catalog, expand_stars=False,
                   validate_qualify_columns=False, allow_partial_qualification=True,
                   quote_identifiers=False, identify=False)
    scopes = traverse_scope(tree)
    out = new_bindings()
    for scope in scopes:
        tables = (source for _, source in scope.selected_sources.values() if isinstance(source, exp.Table))
        out["tables"].update(t.name.casefold() for t in tables if t.name.casefold() in catalog)
        for col in scope.columns:
            bound = resolve_column(col, scope, catalog)
            if bound:
                out["columns"].add(bound)
        for comparison in scope.find_all(exp.EQ):
            lhs, rhs = comparison.this, comparison.expression
            a, b = resolve_column(lhs, scope, catalog), resolve_column(rhs, scope, catalog)
            pair = edge(a, b)
            if pair:
                out["join_edges"].add(pair)
            for name, value in ((a, rhs), (b, lhs)):
                if name and isinstance(value, exp.Literal):
                    out["equality_literals"].add((name, str(value.this)))
    return out


def legacy_bindings(plan, catalog):
    """Recover explicit references from existing text, without guessing its missing links."""
    out = new_bindings()
    content = json.dumps(plan, ensure_ascii=False)
    literals_text = content.replace('\\"', '"').replace('"', '').replace('`', '').replace('[', '').replace(']', '')
    cleaned = literals_text.casefold()
    for table, columns in catalog.items():
        names = []
        for column in sorted(columns, key=len, reverse=True):
            target = re.escape(f"{table}.{column}")
            if re.search(rf"(?<![\w.]){target}(?![\w])", cleaned):
                out["columns"].add(f"{table}.{column}")
                names.append(column)
        # Legacy summaries usually express these as prose, e.g. “from accounts”.
        if names or re.search(rf"\b(?:from|join|joining|table|to)\s+{re.escape(table)}\b|\b{re.escape(table)}\s+table\b", cleaned):
            out["tables"].add(table)
    summary = plan.get("summary")
    if isinstance(summary, dict):
        for column in summary.get("output_columns", []):
            if isinstance(column, str):
                hits = [f"{t}.{column.casefold()}" for t, cols in catalog.items() if column.casefold() in cols]
                if len(hits) == 1:
                    out["columns"].add(hits[0])
    for decision in plan.get("decisions", []):
        table, col = decision.get("table"), decision.get("column")
        if isinstance(table, str) and isinstance(col, str):
            ref = canonical_ref(table, col, catalog)
            if ref:
                out["columns"].add(ref)
    for bound in out["columns"]:
        out["tables"].add(bound.partition(".")[0])
        for value in re.findall(rf"(?<![\w.]){re.escape(bound)}\s*=\s*'([^']*)'", literals_text, re.IGNORECASE):
            out["equality_literals"].add((bound, value))
    for a in out["columns"]:
        for b in out["columns"]:
            pair = edge(a, b)
            if pair and re.search(rf"(?<![\w.]){re.escape(a)}\s*(?:=|to|→)\s*{re.escape(b)}(?![\w])", cleaned):
                out["join_edges"].add(pair)
    for match in re.finditer(r"\bjoin(?:ing)?\s+(\w+)\s+(?:to|with|and)\s+(\w+)\s+on\s+(\w+)\b", cleaned):
        left, right, key = match.groups()
        a, b = canonical_ref(left, key, catalog), canonical_ref(right, key, catalog)
        pair = edge(a, b)
        if pair:
            out["join_edges"].add(pair)
            out["columns"].update((a, b))
            out["tables"].update((left, right))
    return out


def metric(predictions, references):
    totals = {name: Counter() for name in DIMENSIONS}
    for case_id, pred in predictions.items():
        if case_id not in references:
            continue
        ref = references[case_id]
        for name in DIMENSIONS:
            totals[name].update({
                "predicted": len(pred[name]), "reference": len(ref[name]),
                "matched": len(pred[name] & ref[name]),
                "nonempty_pred_cases": bool(pred[name]), "reference_cases": bool(ref[name]),
                "all_reference_items_covered_cases": bool(ref[name]) and ref[name] <= pred[name],
            })
    return {name: dict(scores) for name, scores in totals.items()}


def baseline_and_reference():
    questions = load_questions()
    catalogs = {d: load_catalog(d) for d in {r["db_id"] for r in questions.values()}}
    references, errors = {}, {}
    for case_id, q in questions.items():
        try:
            references[case_id] = gold_bindings(q["SQL"], catalogs[q["db_id"]])
        except (sqlglot.errors.SqlglotError, ValueError):
            errors[case_id] = "Gold AST qualification failed"
    old_full = json.loads((AUDIT / "bird_dev_sqlite_error_replay_v1_1.json").read_text(encoding="utf-8"))["cases"]
    old = {
        case_id: legacy_bindings(case["M1"]["N1"]["plan"], catalogs[case["db_id"]])
        for case_id, case in old_full.items() if case_id in questions
    }
    return questions, catalogs, references, errors, old


FIELDS = {"tables", "columns", "filters", "joins", "grain", "pending"}
STATES = {"supported", "candidate"}
ROLES = {"select", "filter", "join", "group", "order", "metric"}
OPERATORS = {"eq", "neq", "gt", "gte", "lt", "lte", "between", "in", "contains",
             "is_null", "is_not_null", "unknown"}
METRICS = {"count", "count_distinct", "sum", "avg", "min", "max", "ratio", "difference", "other"}
PENDING = {"ambiguous_column", "missing_match", "evidence_conflict", "join_check",
           "value_check", "grain_check", "unit_check"}


def sequence(value, size):
    return isinstance(value, list) and len(value) == size


def member(value, choices):
    return isinstance(value, str) and value in choices


def parse_candidate(content, catalog, normalize_shapes=False):
    parsed, supported, issues = new_bindings(), new_bindings(), Counter()
    fence = re.fullmatch(r"\s*```(?:json)?\s+(.*?)\s*```\s*", content, re.DOTALL | re.IGNORECASE)
    if fence:
        issues["markdown_wrapper"] += 1
        content = fence.group(1)
    try:
        def unique_object(pairs):
            result = dict(pairs)
            if len(result) != len(pairs):
                issues["duplicate_json_key"] += 1
            return result

        plan = json.loads(content, object_pairs_hook=unique_object)
    except (json.JSONDecodeError, RecursionError):
        issues["invalid_json"] += 1
        return parsed, supported, issues, None
    if not isinstance(plan, dict):
        issues["root_shape"] += 1
        return parsed, supported, issues, None
    if set(plan) != FIELDS:
        issues["root_shape"] += 1

    def rows(section, field):
        values = section.get(field)
        if not isinstance(values, list):
            issues[f"{field}_shape"] += 1
            return []
        return values

    def ref(value):
        if (normalize_shapes and sequence(value, 1) and sequence(value[0], 2)
                and all(isinstance(x, str) for x in value[0])):
            value = value[0]
        if not sequence(value, 2) or not all(isinstance(x, str) for x in value):
            issues["reference_shape"] += 1
            return None
        table, column = value
        if column not in catalog.get(table, {}):
            issues["unknown_or_nonexact_column"] += 1
        key = f"{table.casefold()}.{column.casefold()}"
        parsed["columns"].add(key)
        parsed["tables"].add(table.casefold())
        return key

    for row in rows(plan, "tables"):
        if not sequence(row, 2) or not isinstance(row[0], str) or not member(row[1], STATES):
            issues["table_item_shape"] += 1
            continue
        name, status = row
        if name not in catalog:
            issues["unknown_or_nonexact_table"] += 1
        key = name.casefold()
        parsed["tables"].add(key)
        if status == "supported":
            supported["tables"].add(key)

    for row in rows(plan, "columns"):
        if normalize_shapes and sequence(row, 3) and member(row[1], ROLES):
            row = [row[0], [row[1]], row[2]]
        if (not sequence(row, 3) or not isinstance(row[1], list) or not row[1]
                or not all(member(x, ROLES) for x in row[1]) or not member(row[2], STATES)):
            issues["column_item_shape"] += 1
            continue
        key = ref(row[0])
        if key and row[2] == "supported":
            supported["columns"].add(key)

    for row in rows(plan, "filters"):
        if (not sequence(row, 4) or not member(row[1], OPERATORS) or not isinstance(row[2], list)
                or not all(isinstance(x, str) for x in row[2]) or not member(row[3], {"question", "evidence", "both", "inferred"})):
            issues["filter_item_shape"] += 1
            continue
        key = ref(row[0])
        if key and row[1] == "eq":
            parsed["equality_literals"].update((key, value) for value in row[2])

    for row in rows(plan, "joins"):
        if (not sequence(row, 4) or not isinstance(row[0], list) or not row[0]
                or not member(row[1], {"preferred", "alternative"})
                or not member(row[2], {"unknown", "required", "keep_left", "keep_right"})
                or not member(row[3], {"schema", "evidence", "business"})):
            issues["join_item_shape"] += 1
            continue
        pairs = row[0]
        if normalize_shapes and sequence(pairs, 2) and all(
            sequence(pair, 2) and all(isinstance(x, str) for x in pair) for pair in pairs
        ):
            pairs = [pairs]
        for pair in pairs:
            if not sequence(pair, 2):
                issues["join_endpoint_shape"] += 1
                continue
            join = edge(ref(pair[0]), ref(pair[1]))
            if join:
                parsed["join_edges"].add(join)
                if row[1] == "preferred":
                    supported["join_edges"].add(join)

    grain = plan.get("grain")
    if (not isinstance(grain, dict) or set(grain) != {"row", "group", "metrics", "risk"}
            or not isinstance(grain["row"], str) or not member(grain["risk"], {"none", "fanout", "unknown"})):
        issues["grain_shape"] += 1
    else:
        for value in rows(grain, "group"):
            ref(value)
        for row in rows(grain, "metrics"):
            if not sequence(row, 2) or not member(row[0], METRICS) or not isinstance(row[1], list):
                issues["metric_item_shape"] += 1
                continue
            for value in row[1]:
                ref(value)
    for row in rows(plan, "pending"):
        if not sequence(row, 2) or not member(row[0], PENDING) or not isinstance(row[1], str):
            issues["pending_item_shape"] += 1
    return parsed, supported, issues, plan


def serializable(bindings):
    return {dimension: sorted(refs) for dimension, refs in bindings.items()}


def read_events(path):
    identity, dispatched, outcomes = None, set(), {}
    with path.open(encoding="utf-8") as stream:
        for index, line in enumerate(stream):
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                if line.endswith("\n"):
                    raise
                break
            if index == 0 and item["event"] == "run_identity":
                identity = item
            elif item["event"] == "dispatched" and item["case_id"] not in dispatched:
                dispatched.add(item["case_id"])
            elif item["event"] == "outcome" and item["case_id"] in dispatched and item["case_id"] not in outcomes:
                outcomes[item["case_id"]] = item
            else:
                raise ValueError("Unexpected, duplicated or out-of-order journal event")
    if not identity:
        raise ValueError("Missing run identity")
    return identity, dispatched, outcomes


def subset(values, keys):
    return {case_id: values[case_id] for case_id in keys}


def coverage_changes(old, new, references):
    counts = {dimension: Counter() for dimension in DIMENSIONS}
    for case_id, previous in old.items():
        for dimension, expected in references.get(case_id, {}).items():
            if not expected:
                continue
            was_covered = expected <= previous[dimension]
            now_covered = expected <= new[case_id][dimension]
            if was_covered != now_covered:
                counts[dimension]["gained" if now_covered else "lost"] += 1
    return {dimension: dict(counts[dimension]) for dimension in DIMENSIONS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-incomplete", action="store_true")
    args = parser.parse_args()
    identity, dispatched, outcomes = read_events(args.journal)
    questions, _, refs, gold_errors, old = baseline_and_reference()
    all_ids = sorted(questions)
    paired = sorted(old)
    if dispatched - questions.keys():
        raise ValueError("Unknown case in journal")
    if not args.allow_incomplete and outcomes.keys() != questions.keys():
        raise ValueError("Cannot finalize scoring before all questions have outcomes")
    catalogs = {db_id: exact_catalog(db_id) for db_id in {q["db_id"] for q in questions.values()}}
    cases, new, strict, strong = {}, {}, {}, {}
    statuses, finishes, models, diagnostics, issue_cases = Counter(), Counter(), Counter(), Counter(), Counter()
    tokens = []
    for case_id in all_ids:
        result = outcomes.get(case_id, {"status": "no_outcome"})
        status = result["status"]
        statuses[status] += 1
        issues, plan = Counter(), None
        if status == "response":
            catalog = catalogs[questions[case_id]["db_id"]]
            recognized, strong[case_id], issues, plan = parse_candidate(result["content"], catalog)
            strict[case_id] = recognized if plan is not None and not issues else new_bindings()
            new[case_id], strong[case_id], normalized_issues, _ = parse_candidate(
                result["content"], catalog, normalize_shapes=True,
            )
            finishes[str(result.get("finish_reason"))] += 1
            models[str(result.get("reported_model"))] += 1
            usage = (result.get("usage") or {}).get("completion_tokens")
            if isinstance(usage, int):
                tokens.append(usage)
        else:
            new[case_id], strict[case_id], strong[case_id] = new_bindings(), new_bindings(), new_bindings()
            normalized_issues = Counter()
            if status == "http_error":
                statuses[f"http_{result.get('http_status')}"] += 1
        diagnostics.update(issues)
        issue_cases.update(issues.keys())
        cases[case_id] = {
            "db_id": questions[case_id]["db_id"], "status": status,
            "finish_reason": result.get("finish_reason"),
            "contract_ok": plan is not None and not issues,
            "normalized_contract_ok": plan is not None and not normalized_issues,
            "diagnostics": dict(issues), "reference": serializable(refs.get(case_id, new_bindings())),
            "normalized_diagnostics": dict(normalized_issues),
            "previous": serializable(old[case_id]) if case_id in old else None,
            "new": serializable(new[case_id]), "supported_and_preferred": serializable(strong[case_id]),
        }
    tokens.sort()
    prompt_path = AUDIT / "N1-Schema-Linking-v2.prompt.txt"
    report = {
        "run_identity": identity,
        "frozen_prompt_file_matches": hashlib.sha256(prompt_path.read_bytes()).hexdigest() == identity["prompt_sha256"],
        "question_count": len(all_ids), "gold_ast_extracted": len(refs), "gold_errors": gold_errors,
        "dispatched_count": len(dispatched), "outcome_count": len(outcomes), "paired_count": len(paired),
        "status_counts": dict(statuses), "finish_reasons": dict(finishes), "reported_models": dict(models),
        "contract_ok": sum(case["contract_ok"] for case in cases.values()), "issue_counts": dict(diagnostics),
        "normalized_contract_ok": sum(case["normalized_contract_ok"] for case in cases.values()),
        "cases_with_issue": dict(issue_cases),
        "completion_tokens": {"count": len(tokens), "p50": tokens[len(tokens) // 2] if tokens else None,
                              "p95": tokens[(len(tokens) * 95 + 99) // 100 - 1] if tokens else None,
                              "max": tokens[-1] if tokens else None},
        "full_new": metric(new, refs),
        "paired_old": metric(old, refs), "paired_new": metric(subset(new, paired), refs),
        "full_strict_valid_only": metric(strict, refs),
        "paired_strict_valid_only": metric(subset(strict, paired), refs),
        "paired_coverage_changes": coverage_changes(old, new, refs),
        "full_supported_and_preferred": metric(strong, refs),
        "paired_supported_and_preferred": metric(subset(strong, paired), refs),
        "cases": cases,
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "cases"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
