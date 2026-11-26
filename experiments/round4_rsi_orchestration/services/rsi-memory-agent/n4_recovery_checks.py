"""AST checks attached to activated, evidence-backed Memory rules."""

import re

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from bird_dev2024_n1_compare import reference_condition
from bird_dev2024_n1_score import resolve_column


def conditions(node):
    if isinstance(node, (exp.And, exp.Or)):
        yield from conditions(node.this)
        yield from conditions(node.expression)
    elif isinstance(node, exp.Paren):
        yield from conditions(node.this)
    elif not isinstance(node, exp.Not):
        yield node


def constrained_values(node, column, scope, catalog):
    if isinstance(node, (exp.And, exp.Or)):
        left, right = (constrained_values(child, column, scope, catalog)
                       for child in (node.this, node.expression))
        if isinstance(node, exp.Or):
            return left | right if left is not None and right is not None else None
        if left is None or right is None:
            return left if right is None else right
        return left & right
    if isinstance(node, exp.Paren):
        return constrained_values(node.this, column, scope, catalog)
    result = reference_condition(node, False, scope, catalog)
    if not result:
        return None
    name, operator, values, _ = result
    if name == column and operator in {"eq", "in", "like"} and values:
        if operator != "like" or all("%" not in value and "_" not in value for value in values):
            return set(values)
    return None


class ScopeView:
    def __init__(self, scope, catalog):
        self.scope, self.catalog = scope, catalog
        query = scope.expression
        self.tables = {item.name.casefold() for _, item in scope.selected_sources.values()
                       if isinstance(item, exp.Table)}
        self.clauses = [query.args[field].this for field in ("where", "having") if query.args.get(field)]
        self.outer_join = any(join.side in {"LEFT", "RIGHT", "FULL"} for join in query.args.get("joins") or [])
        self.clauses += [join.args["on"] for join in query.args.get("joins") or []
                         if join.args.get("on") and join.side not in {"LEFT", "RIGHT", "FULL"}]
        self.conditions = [node for clause in self.clauses for node in conditions(clause)]

    def resolve(self, column):
        return resolve_column(column, self.scope, self.catalog)

    def has_values(self, column, expected):
        restrictions = [values for clause in self.clauses
                        if (values := constrained_values(clause, column, self.scope, self.catalog)) is not None]
        return bool(restrictions) and set.intersection(*restrictions) == set(expected)

    def aggregates(self, cls):
        return list(self.scope.find_all(cls))


def is_same_input(view, other):
    return not view.outer_join and any(item is other.scope for _, item in view.scope.selected_sources.values())


def inherited_values(view, views, column, expected, depth=0):
    if view.has_values(column, expected):
        return True
    return depth < 4 and any(
        is_same_input(view, source) and inherited_values(source, views, column, expected, depth + 1)
        for source in views if source is not view
    )


def event_count_scoped(view, views, event):
    if inherited_values(view, views, "races.name", [event]):
        return True
    for node in view.conditions:
        if not isinstance(node, exp.In) or view.resolve(node.this) != "results.raceid":
            continue
        query = node.args.get("query")
        if query is None:
            continue
        for other in views:
            projection = query.this.selects
            if (other.scope.expression is query.this and len(projection) == 1
                    and other.resolve(projection[0].unalias()) == "races.raceid"
                    and inherited_values(other, views, "races.name", [event])):
                return True
    return False


def customer_grain(view):
    group = view.scope.expression.args.get("group")
    candidates = ("yearmonth.customerid", "customers.customerid")
    if group and any(view.resolve(column) in candidates for column in group.expressions):
        return True
    return any(isinstance(total.parent, exp.Window) and any(
        view.resolve(column) in candidates for column in total.parent.args.get("partition_by", [])
    ) for total in view.aggregates(exp.Sum))


def annual_findings(views, rule):
    reasons = []
    sums = [view for view in views if any(
        "yearmonth.consumption" in {view.resolve(col) for col in term.this.find_all(exp.Column)}
        for term in view.aggregates(exp.Sum)
    )]
    if not sums:
        reasons.append("Aggregate the monthly Consumption rows with SUM before comparing annual amounts.")
    elif not rule["compare_years"] and not any(customer_grain(view) for view in sums):
        reasons.append("Aggregate at customer grain before comparing or ranking annual amounts.")
    if any(ref == "yearmonth.date" and op == "eq" and len(values) == 1
           and re.fullmatch(r"20\d{2}", values[0]) and node.this.key == "column"
           for view in views for node in view.conditions
           for item in [reference_condition(node, False, view.scope, view.catalog)] if item
           for ref, op, values, _ in [item]):
        reasons.append("Date stores YYYYMM. A bare year equals no monthly Date values; use a year prefix or bounds.")
    return reasons


def validate_memory(sql, catalog, rules):
    if not rules:
        return []
    query = qualify(sqlglot.parse_one(sql, read="sqlite"), dialect="sqlite", schema=catalog,
                    expand_stars=False, validate_qualify_columns=False, allow_partial_qualification=True,
                    quote_identifiers=False, identify=False)
    views = [ScopeView(scope, catalog) for scope in traverse_scope(query)]
    findings = []

    def flag(rule, reason, severity="hard"):
        findings.append({"code": rule["id"], "severity": severity, "detail": reason})

    for rule in rules:
        kind = rule["kind"]
        if kind == "literal":
            name = f"{rule['table']}.{rule['column']}".casefold()
            old = rule.get("refuted_binding")
            if old:
                old_name = f"{old['table']}.{old['column']}".casefold()
                if any(view.has_values(old_name, [old["value"]]) for view in views):
                    flag(rule, f"{old_name}={old['value']!r} had zero matches; use the verified binding.")
            if not any(view.has_values(name, rule["values"]) for view in views):
                flag(rule, f"Apply the verified predicate on {name} with {rule['values']!r}.")
        elif kind == "event_count":
            for view in views:
                if "results" in view.tables and view.aggregates(exp.Count) and not event_count_scoped(
                    view, views, rule["event"]
                ):
                    flag(rule, "The SELECT counting results must itself be restricted to the named Grand Prix.")
                    break
        elif kind == "filtered_max":
            for view in views:
                if any(view.resolve(node.this) == "player_attributes.balance" for node in view.aggregates(exp.Max)):
                    if not inherited_values(view, views, "player_attributes.potential", [rule["potential"]]):
                        flag(rule, "Restrict the input to MAX(balance) to the requested potential.")
                        break
        elif kind == "annual_customer":
            for reason in annual_findings(views, rule):
                flag(rule, reason)
        elif kind == "molecule_count":
            for view in views:
                if not {"atom", "molecule"} <= view.tables or view.scope.expression.args.get("group"):
                    continue
                if any(not isinstance(node.this, exp.Distinct) for node in view.aggregates(exp.Count)):
                    flag(rule, "Counting rows after an atom JOIN can repeat molecules; count at molecule grain.")
                    break
    return findings
