"""Executable checks for the narrow SQLite contracts in the N3 Memory bundle."""

import hashlib
import json

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import Scope, build_scope

from sqlite_scoring import run_readonly


_G04_PATHS = ("parent", "measure", "other", "combined")


def g04_join_path_id(paths, parameters=()):
    return hashlib.sha256(
        json.dumps(
            [[paths[name].strip().removesuffix(";") for name in _G04_PATHS], list(parameters)],
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()


def probe_g04_join_path(db_path, *, tables, decision_id, paths, parameters=()):
    """Check the exact planned joins, including optional rows and filters.

    The trusted N2 planner supplies read-only SQL for parent, measured branch,
    other branch, and combined path. All four project parent_key. The measured
    and combined paths also project the original non-null measure_key, such as
    trans_id. A probe result is valid only for the returned join_path_id.
    """
    parent, measure, other, combined = [paths[name].strip().removesuffix(";") for name in _G04_PATHS]
    join_path_id = g04_join_path_id(paths, parameters)

    def query_counts(sql, query_parameters):
        result = run_readonly(
            db_path, sql, tables=tables, row_limit=1, parameters=query_parameters,
        )
        if result["status"] != "ok":
            raise ValueError(f"G04 join-path probe failed: {result['code']}")
        return result["rows"][0]

    def aggregate(path, statement):
        return query_counts(f"WITH planned_rows AS ({path}) {statement}", parameters)

    parents, unique_parents = aggregate(
        parent, "SELECT COUNT(*), COUNT(DISTINCT parent_key) FROM planned_rows",
    )
    many_statement = (
        "SELECT COALESCE(MAX(n),0) FROM "
        "(SELECT COUNT(*) AS n FROM planned_rows WHERE parent_key IS NOT NULL GROUP BY parent_key)"
    )
    measure_max = aggregate(measure, many_statement)[0]
    other_max = aggregate(other, many_statement)[0]
    metric_statement = "SELECT COUNT(measure_key), COUNT(DISTINCT measure_key) FROM planned_rows"
    measure_rows, measure_keys = aggregate(measure, metric_statement)
    joined_rows, joined_keys = aggregate(combined, metric_statement)
    keys_differ = query_counts(
        f"""WITH b AS ({measure}), j AS ({combined})
        SELECT EXISTS(
            SELECT parent_key, measure_key FROM b WHERE measure_key IS NOT NULL
            EXCEPT SELECT parent_key, measure_key FROM j WHERE measure_key IS NOT NULL
        ) OR EXISTS(
            SELECT parent_key, measure_key FROM j WHERE measure_key IS NOT NULL
            EXCEPT SELECT parent_key, measure_key FROM b WHERE measure_key IS NOT NULL
        )""",
        tuple(parameters) * 2,
    )[0]

    facts = {
        "shared_parent_join_key_verified": parents == unique_parents and parents > 0,
        "two_or_more_independent_one_to_many_edges_verified": measure_max > 1 and other_max > 1,
        "join_fanout_at_measure_grain_verified": (
            not keys_differ and measure_rows == measure_keys == joined_keys and joined_rows > measure_rows
        ),
    }
    return {
        "join_path_id": join_path_id,
        "counts": {
            "parent_rows": parents, "unique_parent_keys": unique_parents,
            "measure_max_per_parent": measure_max, "other_max_per_parent": other_max,
            "measure_rows": measure_rows, "unique_measure_keys": measure_keys,
            "combined_measure_rows": joined_rows, "combined_unique_measure_keys": joined_keys,
            "same_parent_measure_keys": not keys_differ,
        },
        "evidence": [
            {
                "decision_id": decision_id, "fact": fact, "join_path_id": join_path_id,
                "status": "verified" if passed else "refuted",
                "evidence_id": f"g04:{join_path_id}:{fact}",
            }
            for fact, passed in facts.items()
        ],
    }


def check_selected_memory(sql, selection):
    """Return N4 findings for the executable contracts activated at N3."""
    findings = []
    for rule in selection["active_rules"]:
        for check in rule.get("checks", []):
            if check != "debit_average_at_transaction_grain":
                raise ValueError(f"Unknown Memory check: {check}")
            status, code = _check_transaction_average(sql)
            findings.append({
                "rule_id": rule["rule_id"], "decision_id": rule["decision_id"],
                "check": check, "status": status, "code": code,
            })
    return findings


def _check_transaction_average(sql):
    try:
        statements = sqlglot.parse(sql, read="sqlite")
        scope = build_scope(statements[0]) if len(statements) == 1 else None
    except sqlglot.errors.SqlglotError:
        return "blocked", "SQL_PARSE_ERROR"
    if scope is None or not isinstance(scope.expression, exp.Select):
        return "unverified", "TRANSACTION_AVERAGE_LINEAGE_UNVERIFIED"
    if scope.expression.args.get("group") is not None:
        if _grouped_solely_by_customer(scope):
            return "blocked", "AVERAGE_OUTPUT_GROUPED_BY_CUSTOMER"
        return "unverified", "TRANSACTION_AVERAGE_LINEAGE_UNVERIFIED"

    averages = [
        node for projection in scope.expression.selects
        for node in projection.find_all(exp.Avg)
        if node.find_ancestor(exp.Select, exp.Window) is scope.expression
    ]
    if len(averages) != 1:
        return "unverified", "TRANSACTION_AVERAGE_LINEAGE_UNVERIFIED"

    expression = averages[0].this
    while isinstance(expression, exp.Paren):
        expression = expression.this
    while isinstance(expression, exp.Column):
        source = _source_for_column(scope, expression)
        if not isinstance(source, Scope):
            break
        if len(scope.selected_sources) != 1 or not isinstance(source.expression, exp.Select):
            return "unverified", "TRANSACTION_AVERAGE_LINEAGE_UNVERIFIED"
        candidates = [
            projection.unalias() for projection in source.expression.selects
            if projection.alias_or_name.casefold() == expression.name.casefold()
        ]
        if len(candidates) != 1:
            return "unverified", "TRANSACTION_AVERAGE_LINEAGE_UNVERIFIED"
        if source.expression.args.get("group") is not None:
            if _grouped_solely_by_customer(source):
                return "blocked", "AVERAGE_INPUT_GROUPED_BY_CUSTOMER"
            return "unverified", "TRANSACTION_AVERAGE_LINEAGE_UNVERIFIED"
        if any(source.expression.args.get(key) is not None for key in ("distinct", "limit", "offset")):
            return "unverified", "TRANSACTION_AVERAGE_LINEAGE_UNVERIFIED"
        expression = candidates[0]
        while isinstance(expression, exp.Paren):
            expression = expression.this
        scope = source

    if isinstance(expression, exp.Mul):
        operands = [expression.this, expression.expression]
        if all(isinstance(operand, exp.Column) for operand in operands):
            columns = {operand.name.casefold() for operand in operands}
            sources = [_source_for_column(scope, operand) for operand in operands]
            if columns == {"amount", "price"} and sources[0] is sources[1] and all(
                isinstance(table, exp.Table) and table.name.casefold() == "transactions_1k"
                for table in sources
            ) and _keeps_transaction_rows(scope):
                return "ok", "AVERAGE_OF_TRANSACTION_AMOUNT"
    if isinstance(expression, exp.Column) and expression.name.casefold() == "price":
        source = _source_for_column(scope, expression)
        if isinstance(source, exp.Table) and source.name.casefold() == "transactions_1k":
            return "blocked", "AVERAGE_OF_UNIT_PRICE"
    return "unverified", "TRANSACTION_AVERAGE_LINEAGE_UNVERIFIED"


def _grouped_solely_by_customer(scope):
    keys = scope.expression.args["group"].expressions
    return len(keys) == 1 and isinstance(keys[0], exp.Column) and keys[0].name.casefold() == "customerid"


def _keeps_transaction_rows(scope):
    sources = {
        source.name.casefold(): alias.casefold()
        for alias, (_, source) in scope.selected_sources.items() if isinstance(source, exp.Table)
    }
    if len(sources) != len(scope.selected_sources):
        return False
    if sources.keys() == {"transactions_1k"}:
        return True
    joins = scope.expression.args.get("joins") or []
    if sources.keys() != {"customers", "transactions_1k"} or len(joins) != 1:
        return False
    join = joins[0]
    using = join.args.get("using") or []
    if using:
        return [key.name.casefold() for key in using] == ["customerid"]
    on = join.args.get("on")
    if not isinstance(on, exp.EQ):
        return False
    keys = (on.this, on.expression)
    return all(
        isinstance(key, exp.Column) and key.name.casefold() == "customerid" for key in keys
    ) and {key.table.casefold() for key in keys} == set(sources.values())


def _source_for_column(scope, column):
    sources = scope.selected_sources
    if column.table:
        return next(
            (source for name, (_, source) in sources.items() if name.casefold() == column.table.casefold()),
            None,
        )
    if len(sources) == 1:
        return next(iter(sources.values()))[1]
    # The sample schema gives Amount and Price to transactions_1k only.
    physical = [source for _, source in sources.values()]
    if all(isinstance(source, exp.Table) for source in physical) and {
        source.name.casefold() for source in physical
    } <= {"transactions_1k", "customers"}:
        candidates = [source for source in physical if source.name.casefold() == "transactions_1k"]
        if len(candidates) == 1 and column.name.casefold() in {"amount", "price"}:
            return candidates[0]
    return None
