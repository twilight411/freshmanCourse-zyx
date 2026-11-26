"""Rewrite simple SQLite semijoins and anti-semijoins that cause repeated scans."""

from functools import reduce
import re

import sqlglot
from sqlglot import exp


SCALAR_PREDICATE_NODES = (exp.And, exp.Or, exp.Not, exp.Paren, exp.EQ, exp.NEQ, exp.GT, exp.GTE,
                          exp.LT, exp.LTE, exp.Is, exp.Like, exp.In, exp.Between, exp.Neg,
                          exp.Identifier, exp.Column, exp.Literal, exp.Null, exp.Boolean,
                          exp.Lower, exp.Upper, exp.Cast, exp.DataType, exp.TimeToStr, exp.TsOrDsToTimestamp,
                          exp.StrPosition, exp.DPipe)


def plan_details(connection, sql):
    return connection.execute("EXPLAIN QUERY PLAN " + sql).fetchall()


def conjuncts(expr):
    if isinstance(expr, exp.Paren):
        return conjuncts(expr.this)
    if isinstance(expr, exp.And):
        return [*conjuncts(expr.this), *conjuncts(expr.expression)]
    return [expr]


def disjuncts(expr):
    if isinstance(expr, exp.Paren):
        return disjuncts(expr.this)
    if isinstance(expr, exp.Or):
        return [*disjuncts(expr.this), *disjuncts(expr.expression)]
    return [expr]


def physical_table(table):
    if isinstance(table, exp.Table) and isinstance(table.this, exp.Identifier) and not (table.db or table.catalog):
        return table


def sources_for(select):
    source = select.args.get("from_")
    if not source:
        return []
    tables = [physical_table(item.this) for item in (source, *(select.args.get("joins") or []))]
    if all(tables) and len({table.alias_or_name.casefold() for table in tables}) == len(tables):
        return tables
    return []


def qualified(column, table):
    return isinstance(column, exp.Column) and not column.is_star and column.table.casefold() == table.alias_or_name.casefold()


def source_for(column, tables):
    return next((table for table in tables if qualified(column, table)), None)


def predicate_on(predicate, tables):
    return all(isinstance(node, SCALAR_PREDICATE_NODES)
               and (not isinstance(node, exp.Column) or source_for(node, tables) is not None) for node in predicate.walk())


def joins_are_local(select, tables):
    return all(predicate_on(on, tables)
               for join in select.args.get("joins") or [] if (on := join.args.get("on")) is not None)


def declared_type(connection, table, column):
    if table is None:
        return None
    row = connection.execute(
        "SELECT sql FROM sqlite_schema WHERE type='table' AND name=? COLLATE NOCASE", (table.name,),
    ).fetchone()
    if not row or not row[0] or re.search(r"\b(?:COLLATE|VIRTUAL)\b", row[0], flags=re.I):
        return None
    type_row = connection.execute(
        'SELECT type FROM pragma_table_info(?) WHERE name=? COLLATE NOCASE', (table.name, column.name),
    ).fetchone()
    return type_row[0].upper() if type_row else None


def key_affinity(connection, table, column):
    declared = declared_type(connection, table, column) or ""
    if "INT" in declared:
        return "integer"
    if any(token in declared for token in ("CHAR", "CLOB", "TEXT")):
        return "text"


def repeated_scan(plan, table):
    alias = table.alias_or_name.casefold()
    correlated_nodes = {node for node, _, _, detail in plan if detail.startswith("CORRELATED ")}
    return any(parent in correlated_nodes and str(detail).casefold().split()[:2] == ["scan", alias]
               for _, parent, _, detail in plan)


def exists_form(part):
    if isinstance(part, exp.Exists):
        return part, False
    if isinstance(part, exp.Not) and isinstance(part.this, exp.Exists):
        return part.this, True
    return None


def matching_keys(part, inside_sources, outside_sources):
    matches = []
    for equality in disjuncts(part):
        if not isinstance(equality, exp.EQ):
            return []
        left, right = equality.this, equality.expression
        if source_for(left, outside_sources) is not None:
            left, right = right, left
        if source_for(left, inside_sources) is None or source_for(right, outside_sources) is None:
            return []
        matches.append((left, right))
    return matches


def membership(query, inner_key, outer_key, inside, negate):
    sub = query.copy()
    sub.set("expressions", [inner_key.copy()])
    terms = [part.copy() for part in inside]
    if negate:
        terms.append(exp.Not(this=exp.Is(this=inner_key.copy(), expression=exp.Null())))
    sub.set("where", exp.Where(this=reduce(exp.and_, terms)) if terms else None)
    return exp.In(this=outer_key.copy(), query=exp.Subquery(this=sub))


def preserves_limited_output(select, outputs, sources, metadata):
    limit = select.args.get("limit")
    if limit is None:
        return True
    order = select.args.get("order")
    if not order or not all(isinstance(output, exp.Column) for output in outputs):
        return False
    ordered = [item.this for item in order.expressions]
    if not all(isinstance(item, exp.Column) and declared_type(metadata, source_for(item, sources), item) is not None
               for item in ordered):
        return False
    order_keys = {(item.table.casefold(), item.name.casefold()) for item in ordered}
    return all((item.table.casefold(), item.name.casefold()) in order_keys for item in outputs)


def binary_case(case):
    if not isinstance(case, exp.Case) or case.args.get("this") is not None:
        return None
    branches = case.args.get("ifs", [])
    if (len(branches) == 1 and branches[0].args.get("true") == exp.Literal.number(1)
            and case.args.get("default") == exp.Literal.number(0)):
        return branches[0]


def aggregate_expression(node, is_sum):
    if is_sum(node) or isinstance(node, exp.Literal):
        return True
    if isinstance(node, exp.Count):
        return isinstance(node.this, (exp.Column, exp.Star))
    if isinstance(node, exp.Paren):
        return aggregate_expression(node.this, is_sum)
    if isinstance(node, (exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Nullif)):
        return aggregate_expression(node.this, is_sum) and aggregate_expression(node.expression, is_sum)
    return False


def binary_count_case(select):
    """A sole EXISTS in WHEN may become IN because false and NULL choose the same branch."""
    selected = []
    for branch in select.find_all(exp.If):
        case = branch.parent
        if exists_form(branch.this) and binary_case(case) is branch and isinstance(case.parent, exp.Sum):
            selected.append(branch)
    if len(selected) != 1 or len(select.expressions) != 1:
        return None
    branch = selected[0]

    if aggregate_expression(select.expressions[0].unalias(), lambda node: node is branch.parent.parent):
        return branch
    return None


def stable_output(outputs, sources):
    def row_expression(expr):
        return all(isinstance(node, (*SCALAR_PREDICATE_NODES, exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Nullif))
                   and (not isinstance(node, exp.Column) or not node.is_star) for node in expr.walk())

    def is_binary_sum(expr):
        branch = binary_case(expr.this) if isinstance(expr, exp.Sum) else None
        return branch is not None and predicate_on(branch.this, sources)

    return (all(row_expression(expr) for expr in outputs)
            or all(aggregate_expression(expr, is_binary_sum) for expr in outputs))


def rewrite_correlated_exists(connection, metadata, sql, original_plan):
    """Replace a WHERE conjunct without changing the outer rows. Guard NULL for anti-joins."""
    select = sqlglot.parse_one(sql, read="sqlite")
    outer_allowed = {"from_", "joins", "where", "expressions", "distinct", "limit", "order"}
    if not isinstance(select, exp.Select) or any(value for name, value in select.args.items() if name not in outer_allowed):
        return None
    where = select.args.get("where")
    sources = sources_for(select)
    if not sources or not joins_are_local(select, sources):
        return None
    outputs = [v.unalias() for v in select.expressions]
    if not preserves_limited_output(select, outputs, sources, metadata):
        return None
    parts = conjuncts(where.this) if where else []
    exists = [form for part in parts if (form := exists_form(part))]
    outside = [part for part in parts if not exists_form(part)]
    if len(exists) > 1 or not all(predicate_on(part, sources) for part in outside):
        return None
    when = None
    if exists:
        if not stable_output(outputs, sources):
            return None
        predicate, negate = exists[0]
    else:
        when = binary_count_case(select)
        if when is None:
            return None
        predicate, negate = exists_form(when.this)
    sub = predicate.this
    inner_allowed = {"from_", "joins", "where", "expressions"}
    if not isinstance(sub, exp.Select) or any(value for name, value in sub.args.items() if name not in inner_allowed):
        return None
    inner_sources = sources_for(sub)
    inner_where = sub.args.get("where")
    outer_aliases = {table.alias_or_name.casefold() for table in sources}
    if (not inner_sources or not inner_where or not joins_are_local(sub, inner_sources)
            or any(table.alias_or_name.casefold() in outer_aliases for table in inner_sources)
            or not all(isinstance(item, exp.Literal) for item in sub.expressions)
            or not any(repeated_scan(original_plan, table) for table in inner_sources)):
        return None
    inner_parts = conjuncts(inner_where.this)
    inside = [part for part in inner_parts if predicate_on(part, inner_sources)]
    correlated = [part for part in inner_parts if not predicate_on(part, inner_sources)]
    if len(correlated) != 1:
        return None
    keys = matching_keys(correlated[0], inner_sources, sources)
    if not keys or len({(right.name.casefold(), right.table.casefold()) for _, right in keys}) != 1:
        return None
    outer_key = keys[0][1]
    affinity = key_affinity(metadata, source_for(outer_key, sources), outer_key)
    if not affinity or any(key_affinity(metadata, source_for(key, inner_sources), key) != affinity for key, _ in keys):
        return None
    predicate = reduce(exp.or_, [membership(sub, inner_key, outer_key, inside, negate) for inner_key, _ in keys])
    if negate:
        predicate = exp.or_(exp.Is(this=outer_key.copy(), expression=exp.Null()), exp.not_(predicate))
    if when is not None:
        when.set("this", predicate)
    else:
        select.set("where", exp.Where(this=reduce(exp.and_, [*outside, predicate])))
    rewritten = select.sql(dialect="sqlite")
    plan = plan_details(connection, rewritten)
    if not any(detail.startswith("CORRELATED ") for *_, detail in plan):
        rule = "not_exists_to_null_safe_not_in" if negate else "exists_to_in"
        return {"sql": rewritten, "rule": rule, "plan": [row[-1] for row in plan]}


def rewrite_scan_order(connection, sql, original_plan):
    """Keep a deterministic non-equality inner join last when SQLite scans it first."""
    select = sqlglot.parse_one(sql, read="sqlite")
    allowed = {"from_", "joins", "where", "expressions", "distinct"}
    if not isinstance(select, exp.Select) or any(value for name, value in select.args.items() if name not in allowed):
        return None
    sources = sources_for(select)
    if len(sources) != 3 or not joins_are_local(select, sources):
        return None
    where = select.args.get("where")
    joins = select.args["joins"]
    if (not where or not predicate_on(where.this, sources)
            or not all(isinstance(item.unalias(), exp.Column) for item in select.expressions)
            or any(join.side or join.kind not in {"", "INNER"} or join.method for join in joins)
            or not isinstance(joins[0].args.get("on"), exp.EQ)):
        return None
    last_on = joins[-1].args.get("on")
    if last_on is None or not last_on.find(exp.StrPosition):
        return None
    alias = sources[-1].alias_or_name.casefold()

    def scans(plan):
        return [detail.casefold().split()[:2] for *_, detail in plan
                if detail.startswith(("SCAN ", "SEARCH "))]

    if scans(original_plan)[:1] != [["scan", alias]]:
        return None
    joins[-1].set("kind", "CROSS")
    rewritten = select.sql(dialect="sqlite")
    plan = plan_details(connection, rewritten)
    if scans(plan)[-1:] == [["scan", alias]]:
        return {"sql": rewritten, "rule": "keep_non_equality_inner_join_last", "plan": [row[-1] for row in plan]}
