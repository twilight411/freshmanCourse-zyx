"""Enhanced AST verifiers and attribution helpers for RSI N3 query memory."""

import re

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from bird_dev2024_n1_compare import reference_condition
from bird_dev2024_n1_score import resolve_column


THRESHOLD_OPS = (exp.LT, exp.LTE, exp.GT, exp.GTE, exp.Between, exp.EQ, exp.NEQ)
OP_NAME = {
    exp.LT: "lt",
    exp.LTE: "lte",
    exp.GT: "gt",
    exp.GTE: "gte",
    exp.EQ: "eq",
    exp.NEQ: "neq",
}
REVERSE_OP = {"lt": "gt", "lte": "gte", "gt": "lt", "gte": "lte", "eq": "eq", "neq": "neq"}

CUSTOMER_KEY_REFS = frozenset({"yearmonth.customerid", "customers.customerid"})
YEAR_4_RE = re.compile(r"^20\d{2}$")
YYYYMM_RE = re.compile(r"^(20\d{2})(0[1-9]|1[0-2])$")
LIKE_FULL_YEAR_RE = re.compile(r"^(20\d{2})%$")
LIKE_MONTH_PREFIX_RE = re.compile(r"^(20\d{2})(0[1-9]|1[0-2])%?$")
ISO_DAY_RE = re.compile(r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b")
YEAR_TOKEN_RE = re.compile(r"\b(20\d{2})\b")

DIRECTION_PATTERNS = (
    ("lte", re.compile(r"\b(?:at most|no more than|less than or equal to|<=)\s*\$?([\d,]+(?:\.\d+)?)", re.I)),
    ("gte", re.compile(r"\b(?:at least|no less than|greater than or equal to|more than or equal to|>=)\s*\$?([\d,]+(?:\.\d+)?)", re.I)),
    ("lt", re.compile(r"\b(?:less than|under|below|fewer than|<)\s*\$?([\d,]+(?:\.\d+)?)", re.I)),
    ("gt", re.compile(r"\b(?:more than|greater than|over|above|exceed(?:s|ed|ing)?|>)\s*\$?([\d,]+(?:\.\d+)?)", re.I)),
)


def _lower_catalog(catalog):
    return {
        table.casefold(): {col.casefold(): kind for col, kind in cols.items()}
        for table, cols in catalog.items()
    }


def _qualify(sql, catalog):
    tree = sqlglot.parse_one(sql, read="sqlite")
    if not isinstance(tree, exp.Query):
        raise ValueError("Expected a single SELECT/CTE query")
    return qualify(
        tree,
        dialect="sqlite",
        schema=_lower_catalog(catalog),
        expand_stars=False,
        validate_qualify_columns=False,
        allow_partial_qualification=True,
        quote_identifiers=False,
        identify=False,
    )


def _iter_predicates(node):
    if node is None:
        return
    if isinstance(node, (exp.And, exp.Or)):
        yield from _iter_predicates(node.this)
        yield from _iter_predicates(node.expression)
    elif isinstance(node, exp.Paren):
        yield from _iter_predicates(node.this)
    elif isinstance(node, exp.Not):
        yield from _iter_predicates(node.this)
    else:
        yield node


def _contains_aggregate(node):
    return node.find(exp.AggFunc) is not None


def _is_sum_of_consumption(node, scope, catalog):
    if not isinstance(node, exp.Sum):
        return False
    cols = {resolve_column(col, scope, catalog) for col in node.find_all(exp.Column)}
    return "yearmonth.consumption" in cols


def _numeric_literal(node):
    if isinstance(node, exp.Paren):
        return _numeric_literal(node.this)
    if isinstance(node, exp.Neg):
        val = _numeric_literal(node.this)
        return -val if val is not None else None
    if isinstance(node, exp.Literal):
        try:
            return float(str(node.this).replace(",", ""))
        except ValueError:
            return None
    return None


def _extract_comparison(pred, matches_target):
    """Return (direction, numeric_threshold) when pred compares a target expression to a number."""
    op = OP_NAME.get(type(pred))
    if not op:
        return None, None
    left, right = pred.this, pred.expression
    if matches_target(left):
        return op, _numeric_literal(right)
    if matches_target(right):
        return REVERSE_OP[op], _numeric_literal(left)
    return None, None


def _customer_group_grain(scope, catalog):
    """Verify GROUP BY is strictly at customer grain (rejecting yearmonth.date or other monthly columns)."""
    group = scope.expression.args.get("group")
    if not group or not group.expressions:
        return False, False, []
    cols = []
    has_customer_key = False
    has_finer_grain = False
    for expr in group.expressions:
        resolved = [resolve_column(col, scope, catalog) for col in expr.find_all(exp.Column)]
        for ref in resolved:
            if not ref:
                continue
            cols.append(ref)
            if ref in CUSTOMER_KEY_REFS:
                has_customer_key = True
            elif ref.startswith("yearmonth."):
                has_finer_grain = True
    return (has_customer_key and not has_finer_grain), has_finer_grain, cols


def _is_full_partition_frame(spec):
    """Return True only if window frame explicitly spans UNBOUNDED PRECEDING .. UNBOUNDED FOLLOWING."""
    if spec is None:
        return False
    start = str(spec.args.get("start") or "").upper()
    start_side = str(spec.args.get("start_side") or "").upper()
    end = str(spec.args.get("end") or "").upper()
    end_side = str(spec.args.get("end_side") or "").upper()
    return start == "UNBOUNDED" and start_side == "PRECEDING" and end == "UNBOUNDED" and end_side == "FOLLOWING"


def _customer_window_sum(node, scope, catalog):
    """Return (is_valid_annual_window, has_finer_grain, is_cumulative_window) for window SUM(Consumption).

    Rejects running/cumulative windows such as SUM(Consumption) OVER (PARTITION BY CustomerID ORDER BY Date)
    unless the window frame explicitly covers UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING.
    """
    if not isinstance(node, exp.Window) or not _is_sum_of_consumption(node.this, scope, catalog):
        return False, False, False
    parts = node.args.get("partition_by") or []
    has_customer_key = False
    has_finer_grain = False
    for expr in parts:
        for col in expr.find_all(exp.Column):
            ref = resolve_column(col, scope, catalog)
            if ref in CUSTOMER_KEY_REFS:
                has_customer_key = True
            elif ref and ref.startswith("yearmonth."):
                has_finer_grain = True

    order = node.args.get("order")
    spec = node.args.get("spec")
    is_cumulative = False
    if order is not None and not _is_full_partition_frame(spec):
        is_cumulative = True
    elif spec is not None and not _is_full_partition_frame(spec):
        is_cumulative = True

    valid = has_customer_key and not has_finer_grain and not is_cumulative
    return valid, has_finer_grain, is_cumulative


def _upstream_scopes_of(target_scope):
    """Collect target_scope and all input scopes feeding into it (FROM/JOIN/CTE)."""
    out = []
    visited = set()
    stack = [target_scope]
    while stack:
        current = stack.pop()
        if id(current) in visited:
            continue
        visited.add(id(current))
        out.append(current)
        for _, source in current.selected_sources.values():
            if hasattr(source, "expression") and hasattr(source, "selected_sources"):
                stack.append(source)
    return out


def _is_year_prefix_substr(node, scope, catalog):
    """Return True if node is SUBSTR/SUBSTRING(yearmonth.Date, 1, 4) or LEFT(yearmonth.Date, 4)."""
    if isinstance(node, exp.Substring):
        cols = {resolve_column(col, scope, catalog) for col in node.this.find_all(exp.Column)}
        start = _numeric_literal(node.args.get("start"))
        length = _numeric_literal(node.args.get("length"))
        return "yearmonth.date" in cols and start == 1.0 and length == 4.0
    if isinstance(node, exp.Anonymous) and node.name.casefold() in {"substr", "substring"}:
        args = node.expressions
        if len(args) == 3:
            cols = {resolve_column(col, scope, catalog) for col in args[0].find_all(exp.Column)}
            return "yearmonth.date" in cols and _numeric_literal(args[1]) == 1.0 and _numeric_literal(args[2]) == 4.0
    if isinstance(node, exp.Anonymous) and node.name.casefold() == "left":
        args = node.expressions
        if len(args) == 2:
            cols = {resolve_column(col, scope, catalog) for col in args[0].find_all(exp.Column)}
            return "yearmonth.date" in cols and _numeric_literal(args[1]) == 4.0
    return False


def _yyyymm_int(val):
    m = YYYYMM_RE.fullmatch(str(val).strip())
    return int(m.group(1)) * 100 + int(m.group(2)) if m else None


def _analyze_year_window_on_scopes(scopes, catalog):
    """Strictly verify whether yearmonth.Date filters on the aggregated input cover full year(s).

    Returns dict with:
      status: 'full_year' | 'incomplete_year' | 'bare_year_eq' | 'missing' | 'undecidable'
      years: sorted list of 4-digit years covered (or referenced)
      findings: list of {code, detail}
    """
    bare_year_eq = False
    incomplete_findings = []
    undecidable_findings = []
    full_years = set()
    referenced_years = set()

    # Collect per-scope bounds (gte/gt/lte/lt on raw yearmonth.date) to evaluate combined range filters
    lower_bounds = []  # (op, yyyymm_int)
    upper_bounds = []  # (op, yyyymm_int)
    saw_any_date_pred = False

    for scope in scopes:
        query = scope.expression
        clauses = []
        if query.args.get("where"):
            clauses.append(query.args["where"].this)
        for join in query.args.get("joins") or []:
            if join.args.get("on"):
                clauses.append(join.args["on"])
        for clause in clauses:
            for pred in _iter_predicates(clause):
                cols = {resolve_column(col, scope, catalog) for col in pred.find_all(exp.Column)}
                if "yearmonth.date" not in cols:
                    continue
                saw_any_date_pred = True
                item = reference_condition(pred, False, scope, catalog)
                if not item:
                    undecidable_findings.append({
                        "code": "YEAR_WINDOW_UNDECIDABLE",
                        "detail": f"Cannot statically prove full-year coverage for predicate: {pred.sql(dialect='sqlite')}",
                    })
                    continue

                ref, op, values, _ = item
                if ref != "yearmonth.date":
                    continue

                # Case 1: SUBSTR/SUBSTRING(Date, 1, 4) = '2012'
                if op == "eq" and len(values) == 1 and YEAR_4_RE.fullmatch(values[0]):
                    if isinstance(pred.this, exp.Column) or isinstance(pred.expression, exp.Column):
                        bare_year_eq = True
                        referenced_years.add(values[0])
                        continue
                    if _is_year_prefix_substr(pred.this, scope, catalog) or _is_year_prefix_substr(
                        pred.expression, scope, catalog
                    ):
                        full_years.add(values[0])
                        referenced_years.add(values[0])
                        continue
                    undecidable_findings.append({
                        "code": "YEAR_WINDOW_UNDECIDABLE",
                        "detail": f"Unrecognized year expression on Date: {pred.sql(dialect='sqlite')}",
                    })
                    continue

                # Case 2: Raw Date = '201201' (single month!)
                if op == "eq" and len(values) == 1:
                    ym = YYYYMM_RE.fullmatch(values[0])
                    if ym:
                        referenced_years.add(ym.group(1))
                        incomplete_findings.append({
                            "code": "INCOMPLETE_YEAR_WINDOW",
                            "detail": f"Single-month predicate does not cover a full year: {pred.sql(dialect='sqlite')}",
                        })
                    else:
                        undecidable_findings.append({
                            "code": "YEAR_WINDOW_UNDECIDABLE",
                            "detail": f"Unrecognized Date equality literal: {pred.sql(dialect='sqlite')}",
                        })
                    continue

                # Case 3: Date BETWEEN low AND high
                if op == "between" and len(values) == 2:
                    lo, hi = _yyyymm_int(values[0]), _yyyymm_int(values[1])
                    if lo is not None and hi is not None:
                        lo_y, lo_m = divmod(lo, 100)
                        hi_y, hi_m = divmod(hi, 100)
                        referenced_years.update({str(lo_y), str(hi_y)})
                        if lo_m == 1 and hi_m == 12 and lo_y <= hi_y:
                            for y in range(lo_y, hi_y + 1):
                                full_years.add(str(y))
                        else:
                            incomplete_findings.append({
                                "code": "INCOMPLETE_YEAR_WINDOW",
                                "detail": f"BETWEEN range {values[0]}..{values[1]} does not cover full calendar year(s).",
                            })
                    else:
                        undecidable_findings.append({
                            "code": "YEAR_WINDOW_UNDECIDABLE",
                            "detail": f"Non-YYYYMM BETWEEN bounds on Date: {pred.sql(dialect='sqlite')}",
                        })
                    continue

                # Case 4: Date LIKE '2012%' vs '201201%'
                if op == "like" and len(values) == 1:
                    m_full = LIKE_FULL_YEAR_RE.fullmatch(values[0])
                    if m_full:
                        full_years.add(m_full.group(1))
                        referenced_years.add(m_full.group(1))
                        continue
                    m_part = LIKE_MONTH_PREFIX_RE.fullmatch(values[0])
                    if m_part:
                        referenced_years.add(m_part.group(1))
                        incomplete_findings.append({
                            "code": "INCOMPLETE_YEAR_WINDOW",
                            "detail": f"Month-level LIKE pattern does not cover full year: {pred.sql(dialect='sqlite')}",
                        })
                        continue
                    undecidable_findings.append({
                        "code": "YEAR_WINDOW_UNDECIDABLE",
                        "detail": f"Unrecognized LIKE pattern on Date: {pred.sql(dialect='sqlite')}",
                    })
                    continue

                # Case 5: Date IN (...)
                if op == "in" and values:
                    by_year = {}
                    bad_val = False
                    for v in values:
                        m = YYYYMM_RE.fullmatch(v)
                        if not m:
                            bad_val = True
                            break
                        by_year.setdefault(m.group(1), set()).add(int(m.group(2)))
                    if bad_val:
                        undecidable_findings.append({
                            "code": "YEAR_WINDOW_UNDECIDABLE",
                            "detail": f"Non-YYYYMM values in Date IN list: {pred.sql(dialect='sqlite')}",
                        })
                    else:
                        for y, months in by_year.items():
                            referenced_years.add(y)
                            if months == set(range(1, 13)):
                                full_years.add(y)
                            else:
                                incomplete_findings.append({
                                    "code": "INCOMPLETE_YEAR_WINDOW",
                                    "detail": f"Date IN list for year {y} covers only {len(months)}/12 months.",
                                })
                    continue

                # Case 6: Range bounds (>=, >, <=, <) collected and validated as a pair
                if op in {"gte", "gt"} and len(values) == 1:
                    ym = _yyyymm_int(values[0])
                    if ym is not None:
                        lower_bounds.append((op, ym))
                        referenced_years.add(str(ym // 100))
                    else:
                        undecidable_findings.append({
                            "code": "YEAR_WINDOW_UNDECIDABLE",
                            "detail": f"Non-YYYYMM lower bound on Date: {pred.sql(dialect='sqlite')}",
                        })
                    continue

                if op in {"lte", "lt"} and len(values) == 1:
                    ym = _yyyymm_int(values[0])
                    if ym is not None:
                        upper_bounds.append((op, ym))
                        referenced_years.add(str(ym // 100))
                    else:
                        undecidable_findings.append({
                            "code": "YEAR_WINDOW_UNDECIDABLE",
                            "detail": f"Non-YYYYMM upper bound on Date: {pred.sql(dialect='sqlite')}",
                        })
                    continue

                undecidable_findings.append({
                    "code": "YEAR_WINDOW_UNDECIDABLE",
                    "detail": f"Unsupported Date predicate shape: {pred.sql(dialect='sqlite')}",
                })

    # Evaluate combined lower & upper bounds on raw YYYYMM
    if lower_bounds or upper_bounds:
        if lower_bounds and upper_bounds:
            eff_lo = max(ym if op == "gte" else (ym + 1 if ym % 100 < 12 else (ym // 100 + 1) * 100 + 1)
                         for op, ym in lower_bounds)
            eff_hi = min(ym if op == "lte" else (ym - 1 if ym % 100 > 1 else (ym // 100 - 1) * 100 + 12)
                         for op, ym in upper_bounds)
            lo_y, lo_m = divmod(eff_lo, 100)
            hi_y, hi_m = divmod(eff_hi, 100)
            if lo_m == 1 and hi_m == 12 and lo_y <= hi_y:
                for y in range(lo_y, hi_y + 1):
                    full_years.add(str(y))
            else:
                incomplete_findings.append({
                    "code": "INCOMPLETE_YEAR_WINDOW",
                    "detail": f"Combined Date bounds ({eff_lo}..{eff_hi}) do not cover full calendar year(s).",
                })
        else:
            incomplete_findings.append({
                "code": "INCOMPLETE_YEAR_WINDOW",
                "detail": "One-sided Date bound does not define a bounded full-year window.",
            })

    if bare_year_eq:
        return {
            "status": "bare_year_eq",
            "years": sorted(referenced_years),
            "findings": [{
                "code": "BARE_YEAR_DATE_EQ",
                "detail": "yearmonth.Date stores YYYYMM; bare 4-digit year equality matches zero rows.",
            }],
        }
    if incomplete_findings:
        return {
            "status": "incomplete_year",
            "years": sorted(referenced_years),
            "findings": incomplete_findings,
        }
    if full_years:
        return {
            "status": "full_year",
            "years": sorted(full_years),
            "findings": [],
        }
    if undecidable_findings:
        return {
            "status": "undecidable",
            "years": sorted(referenced_years),
            "findings": undecidable_findings,
        }
    return {
        "status": "missing" if not saw_any_date_pred else "undecidable",
        "years": sorted(referenced_years),
        "findings": [],
    }


def _scope_reaches_root(target_scope, scopes):
    root = scopes[-1]
    if target_scope is root:
        return True
    visited = set()
    stack = [root]
    while stack:
        current = stack.pop()
        if id(current) in visited:
            continue
        visited.add(id(current))
        if current is target_scope:
            return True
        for _, source in current.selected_sources.values():
            if hasattr(source, "expression") and hasattr(source, "selected_sources"):
                stack.append(source)
        for sub in current.subquery_scopes:
            stack.append(sub)
        for cte in current.cte_scopes:
            stack.append(cte)
    return False


def _predicate_references_alias(pred, alias_name):
    target = alias_name.casefold()
    return any(col.name.casefold() == target for col in pred.find_all(exp.Column))


def extract_annual_threshold_target(question, evidence_text=""):
    """Extract target year window, comparison direction, and numeric threshold from question text."""
    if not question:
        return {"expected_years": [], "expected_direction": None, "expected_threshold": None}
    cleaned = ISO_DAY_RE.sub("", question)
    years = sorted(set(YEAR_TOKEN_RE.findall(cleaned)))
    direction = None
    threshold = None
    for op_name, pat in DIRECTION_PATTERNS:
        m = pat.search(question)
        if m:
            direction = op_name
            try:
                threshold = float(m.group(1).replace(",", ""))
            except ValueError:
                threshold = None
            break
    return {
        "expected_years": years,
        "expected_direction": direction,
        "expected_threshold": threshold,
    }


def check_dcs_annual_customer_threshold(sql, catalog, *, question=None, evidence_text=None):
    """Enhanced AST verifier for debit_card_specializing annual customer consumption threshold.

    Separates:
      1. structural_conformant: customer-only grain (rejecting GROUP BY CustomerID, Date and
         running cumulative OVER (... ORDER BY Date) windows), no misplaced monthly WHERE,
         full-year Date window on the aggregated input scope, aggregated threshold reaching root.
      2. target_spec_match: extracted question year window, threshold direction, and value.
      3. ast_conformant: True only when BOTH structural_conformant and target_spec_match pass;
         undecidable (None) when structure/year-window is statically unprovable or target evidence is insufficient.
    """
    low_cat = _lower_catalog(catalog)
    target_spec = extract_annual_threshold_target(question, evidence_text or "")
    try:
        tree = _qualify(sql, low_cat)
    except Exception as exc:
        return {
            "guard_id": "dcs_annual_customer_threshold_v2",
            "verdict": "fail",
            "structural_conformant": False,
            "target_spec_match": None,
            "ast_conformant": False,
            "pattern_matched": None,
            "target_spec": target_spec,
            "findings": [{"code": "SQL_PARSE_ERROR", "detail": str(exc)[:200]}],
        }

    scopes = list(traverse_scope(tree))
    findings = []
    misplaced_monthly_where = False
    finer_grain_group_by = False
    cumulative_window_detected = False

    # 1. Detect row-level WHERE / ON comparison directly on yearmonth.consumption
    for scope in scopes:
        query = scope.expression
        row_clauses = []
        if query.args.get("where"):
            row_clauses.append(query.args["where"].this)
        for join in query.args.get("joins") or []:
            if join.args.get("on"):
                row_clauses.append(join.args["on"])
        for clause in row_clauses:
            for pred in _iter_predicates(clause):
                if not isinstance(pred, THRESHOLD_OPS) or _contains_aggregate(pred):
                    continue
                cols = {resolve_column(col, scope, low_cat) for col in pred.find_all(exp.Column)}
                if "yearmonth.consumption" in cols:
                    misplaced_monthly_where = True
                    findings.append({
                        "code": "MISPLACED_MONTHLY_CONSUMPTION_WHERE",
                        "detail": f"Row-level monthly Consumption threshold in WHERE/ON: {pred.sql(dialect='sqlite')}",
                    })

    # 2. Inspect supported aggregated threshold patterns reaching the final result
    pattern_matched = None
    aggregated_scope = None
    has_any_sum = False
    has_customer_grain = False
    threshold_on_aggregated_sum = False
    reaches_final_result = False
    actual_direction = None
    actual_threshold = None

    exported_sum_aliases = {}  # id(scope) -> (scope, kind, set(alias_names))

    for scope in scopes:
        query = scope.expression
        sums_in_scope = [node for node in scope.find_all(exp.Sum) if _is_sum_of_consumption(node, scope, low_cat)]
        if sums_in_scope:
            has_any_sum = True

        cust_grouped, scope_finer_grain, group_cols = _customer_group_grain(scope, low_cat)
        if sums_in_scope and scope_finer_grain:
            finer_grain_group_by = True
            findings.append({
                "code": "FINER_THAN_CUSTOMER_GRAIN_GROUP_BY",
                "detail": f"GROUP BY includes finer-than-customer yearmonth column(s): {group_cols}",
            })
        if cust_grouped and sums_in_scope:
            has_customer_grain = True

        # Pattern A: same-scope GROUP BY CustomerID + HAVING SUM(Consumption) <op> X
        having = query.args.get("having")
        if cust_grouped and having is not None:
            for pred in _iter_predicates(having.this):
                if isinstance(pred, THRESHOLD_OPS) and any(
                    _is_sum_of_consumption(node, scope, low_cat) for node in pred.find_all(exp.Sum)
                ):
                    threshold_on_aggregated_sum = True
                    direction, val = _extract_comparison(
                        pred,
                        lambda side: any(_is_sum_of_consumption(n, scope, low_cat) for n in side.find_all(exp.Sum)),
                    )
                    if _scope_reaches_root(scope, scopes):
                        reaches_final_result = True
                        pattern_matched = "having_sum"
                        aggregated_scope = scope
                        actual_direction = direction
                        actual_threshold = val

        # Collect exported SUM aliases for Pattern B (CTE/derived) and Pattern C (window)
        aliases_b = set()
        aliases_c = set()
        for sel in query.selects:
            alias = sel.alias
            unaliased = sel.unalias()
            for win in unaliased.find_all(exp.Window):
                win_ok, win_finer, win_cum = _customer_window_sum(win, scope, low_cat)
                if win_finer:
                    finer_grain_group_by = True
                    findings.append({
                        "code": "FINER_THAN_CUSTOMER_GRAIN_GROUP_BY",
                        "detail": "Window PARTITION BY includes finer-than-customer yearmonth column.",
                    })
                if win_cum:
                    cumulative_window_detected = True
                    findings.append({
                        "code": "CUMULATIVE_WINDOW_NOT_ANNUAL_TOTAL",
                        "detail": f"Running/cumulative window is not a full-year customer total: {win.sql(dialect='sqlite')}",
                    })
                if win_ok and alias:
                    has_customer_grain = True
                    aliases_c.add(alias)
            if alias and cust_grouped and any(
                _is_sum_of_consumption(node, scope, low_cat)
                for node in unaliased.find_all(exp.Sum)
                if not isinstance(node.parent, exp.Window)
            ):
                aliases_b.add(alias)
        if aliases_b:
            exported_sum_aliases[id(scope)] = (scope, "cte_or_derived_outer_where", aliases_b)
        elif aliases_c:
            exported_sum_aliases[id(scope)] = (scope, "window_outer_where", aliases_c)

    # Check outer scopes consuming exported_sum_aliases
    if not pattern_matched and exported_sum_aliases:
        for outer in scopes:
            consumed = [
                exported_sum_aliases[id(src)]
                for _, src in outer.selected_sources.values()
                if id(src) in exported_sum_aliases
            ]
            if not consumed:
                continue
            outer_clauses = []
            if outer.expression.args.get("where"):
                outer_clauses.append(outer.expression.args["where"].this)
            if outer.expression.args.get("having"):
                outer_clauses.append(outer.expression.args["having"].this)
            for inner_scope, kind, aliases in consumed:
                for clause in outer_clauses:
                    for pred in _iter_predicates(clause):
                        matched_alias = next(
                            (alias for alias in aliases if _predicate_references_alias(pred, alias)),
                            None,
                        )
                        if isinstance(pred, THRESHOLD_OPS) and matched_alias is not None:
                            threshold_on_aggregated_sum = True
                            direction, val = _extract_comparison(
                                pred,
                                lambda side, a=matched_alias: _predicate_references_alias(side, a),
                            )
                            if _scope_reaches_root(outer, scopes):
                                reaches_final_result = True
                                pattern_matched = kind
                                aggregated_scope = inner_scope
                                actual_direction = direction
                                actual_threshold = val
                                break

    # 3. Validate year window specifically on the aggregated input scope (and its upstream sources)
    year_scopes = _upstream_scopes_of(aggregated_scope) if aggregated_scope is not None else scopes
    year_info = _analyze_year_window_on_scopes(year_scopes, low_cat)
    year_status = year_info["status"]
    actual_years = year_info["years"]
    has_year_window = year_status == "full_year"
    findings.extend(year_info["findings"])

    # 4. Separate structural_conformant from target_spec_match
    if (
        misplaced_monthly_where
        or finer_grain_group_by
        or cumulative_window_detected
        or year_status in {"bare_year_eq", "incomplete_year"}
    ):
        structural_conformant = False
    elif pattern_matched and year_status == "full_year" and reaches_final_result:
        structural_conformant = True
    elif pattern_matched and year_status == "undecidable" and reaches_final_result:
        structural_conformant = None
    elif has_any_sum:
        structural_conformant = None
        findings.append({
            "code": "AST_UNDECIDABLE",
            "detail": (
                "SUM(yearmonth.Consumption) is present without structural violation, "
                "but threshold flow or full-year window constraint falls outside supported static patterns."
            ),
        })
    else:
        structural_conformant = False
        findings.append({
            "code": "MISSING_ANNUAL_SUM_AGGREGATION",
            "detail": "No SUM(yearmonth.Consumption) aggregation found for annual customer threshold.",
        })

    # 5. Evaluate question-extracted target spec independently of structure
    target_spec_match = None
    target_mismatches = []
    if structural_conformant is True:
        exp_years = target_spec["expected_years"]
        exp_dir = target_spec["expected_direction"]
        exp_val = target_spec["expected_threshold"]

        if exp_years and actual_years and set(actual_years) != set(exp_years):
            target_mismatches.append({
                "code": "YEAR_WINDOW_MISMATCH",
                "detail": f"Expected year(s) {exp_years}, but SQL filters {actual_years}.",
            })
        if exp_dir and actual_direction and actual_direction != exp_dir:
            target_mismatches.append({
                "code": "THRESHOLD_DIRECTION_MISMATCH",
                "detail": f"Expected comparison direction {exp_dir!r}, but SQL uses {actual_direction!r}.",
            })
        if exp_val is not None and actual_threshold is not None and abs(actual_threshold - exp_val) > 1e-6:
            target_mismatches.append({
                "code": "THRESHOLD_VALUE_MISMATCH",
                "detail": f"Expected threshold {exp_val}, but SQL compares against {actual_threshold}.",
            })

        if target_mismatches:
            target_spec_match = False
            findings.extend(target_mismatches)
        elif exp_years and exp_dir and exp_val is not None and actual_years and actual_direction and actual_threshold is not None:
            target_spec_match = True
        else:
            target_spec_match = None
            findings.append({
                "code": "TARGET_SPEC_INSUFFICIENT",
                "detail": (
                    "SQL matches annual customer aggregation structure, but target year/direction/threshold "
                    "could not be fully verified from question and SQL; marked undecidable rather than full adoption."
                ),
            })

    # 6. Final verdict
    if structural_conformant is False or target_spec_match is False:
        verdict = "fail"
        ast_conformant = False
    elif structural_conformant is True and target_spec_match is True:
        verdict = "pass"
        ast_conformant = True
    else:
        verdict = "undecidable"
        ast_conformant = None

    return {
        "guard_id": "dcs_annual_customer_threshold_v2",
        "verdict": verdict,
        "structural_conformant": structural_conformant,
        "target_spec_match": target_spec_match,
        "ast_conformant": ast_conformant,
        "pattern_matched": pattern_matched,
        "year_window_status": year_status,
        "has_year_window": has_year_window,
        "has_customer_grain": has_customer_grain,
        "has_finer_grain_group_by": finer_grain_group_by,
        "has_cumulative_window": cumulative_window_detected,
        "has_misplaced_monthly_where": misplaced_monthly_where,
        "threshold_on_aggregated_sum": threshold_on_aggregated_sum,
        "reaches_final_result": reaches_final_result,
        "actual_target": {
            "years": actual_years,
            "direction": actual_direction,
            "threshold": actual_threshold,
        },
        "target_spec": target_spec,
        "findings": findings,
    }


def extract_projected_columns(sql, catalog):
    """Return ordered list of qualified projected column references in the top-level SELECT."""
    low_cat = _lower_catalog(catalog)
    try:
        tree = _qualify(sql, low_cat)
        scopes = list(traverse_scope(tree))
        if not scopes:
            return []
        root = scopes[-1]
        out = []
        for item in root.expression.selects:
            cols = sorted({
                ref for col in item.find_all(exp.Column)
                if (ref := resolve_column(col, root, low_cat))
            })
            if cols:
                out.extend(cols)
            else:
                value = item.this if isinstance(item, exp.Alias) else item
                out.append(value.sql(dialect="sqlite"))
        return out
    except Exception:
        return []


def check_f1_named_event_scope(sql, catalog, *, question=None, evidence_text=None):
    """Verify races.name event binding strictly separately from top-level output projection."""
    low_cat = _lower_catalog(catalog)
    try:
        tree = _qualify(sql, low_cat)
    except Exception as exc:
        return {
            "guard_id": "f1_named_event_scope_v1",
            "verdict": "fail",
            "structural_conformant": False,
            "ast_conformant": False,
            "filters_races_name": False,
            "filters_circuits_name": False,
            "projected_columns": [],
            "findings": [{"code": "SQL_PARSE_ERROR", "detail": str(exc)[:200]}],
        }

    scopes = list(traverse_scope(tree))
    filters_races_name = False
    filters_circuits_name = False
    for scope in scopes:
        query = scope.expression
        clauses = []
        if query.args.get("where"):
            clauses.append(query.args["where"].this)
        for join in query.args.get("joins") or []:
            if join.args.get("on"):
                clauses.append(join.args["on"])
        for clause in clauses:
            for pred in _iter_predicates(clause):
                item = reference_condition(pred, False, scope, low_cat)
                if not item:
                    continue
                ref, op, values, _ = item
                if ref == "races.name" and op in {"eq", "in", "like"} and values:
                    filters_races_name = True
                if ref == "circuits.name" and op in {"eq", "in", "like"} and values:
                    filters_circuits_name = True

    projected = extract_projected_columns(sql, low_cat)
    findings = []
    if filters_races_name and not filters_circuits_name:
        verdict = "pass"
        ast_conformant = True
    elif filters_circuits_name and not filters_races_name:
        verdict = "fail"
        ast_conformant = False
        findings.append({
            "code": "EVENT_BOUND_TO_CIRCUITS_NAME",
            "detail": "Named Grand Prix event is filtered on circuits.name instead of races.name.",
        })
    else:
        verdict = "undecidable"
        ast_conformant = None
        findings.append({
            "code": "AST_UNDECIDABLE",
            "detail": "Could not confirm races.name filter for named Grand Prix event.",
        })

    return {
        "guard_id": "f1_named_event_scope_v1",
        "verdict": verdict,
        "structural_conformant": ast_conformant,
        "ast_conformant": ast_conformant,
        "filters_races_name": filters_races_name,
        "filters_circuits_name": filters_circuits_name,
        "projected_columns": projected,
        "findings": findings,
    }


def check_ratio_shared_scope(sql, catalog, *, question=None, evidence_text=None):
    """Verify whether numerator and denominator branches share population qualifiers."""
    low_cat = _lower_catalog(catalog)
    try:
        tree = _qualify(sql, low_cat)
    except Exception as exc:
        return {
            "guard_id": "ratio_shared_scope_check_v1",
            "verdict": "fail",
            "structural_conformant": False,
            "ast_conformant": False,
            "findings": [{"code": "SQL_PARSE_ERROR", "detail": str(exc)[:200]}],
        }

    scopes = list(traverse_scope(tree))
    root = scopes[-1]
    div = root.expression.find(exp.Div)
    if div is None:
        return {
            "guard_id": "ratio_shared_scope_check_v1",
            "verdict": "undecidable",
            "structural_conformant": None,
            "ast_conformant": None,
            "findings": [{"code": "AST_UNDECIDABLE", "detail": "No division expression found in root query."}],
        }

    def qualifier_cols(scope):
        cols = set()
        where = scope.expression.args.get("where")
        if where:
            for pred in _iter_predicates(where.this):
                item = reference_condition(pred, False, scope, low_cat)
                if item and item[0] in {"schools.statustype", "schools.county"}:
                    cols.add(item[0])
        return cols

    subqueries = [s for s in scopes if s is not root and s.expression.find(exp.Table)]
    if len(subqueries) >= 2:
        branch_sets = [sorted(qualifier_cols(s)) for s in subqueries[:2]]
        if branch_sets[0] == branch_sets[1] and bool(branch_sets[0]):
            return {
                "guard_id": "ratio_shared_scope_check_v1",
                "verdict": "pass",
                "structural_conformant": True,
                "ast_conformant": True,
                "branch_qualifiers": branch_sets,
                "findings": [],
            }
        return {
            "guard_id": "ratio_shared_scope_check_v1",
            "verdict": "fail",
            "structural_conformant": False,
            "ast_conformant": False,
            "branch_qualifiers": branch_sets,
            "findings": [{
                "code": "RATIO_BRANCH_QUALIFIER_ASYMMETRY",
                "detail": f"Subquery branches have asymmetric qualifiers: {branch_sets}",
            }],
        }

    root_quals = sorted(qualifier_cols(root))
    if root_quals:
        return {
            "guard_id": "ratio_shared_scope_check_v1",
            "verdict": "pass",
            "structural_conformant": True,
            "ast_conformant": True,
            "shared_where_qualifiers": root_quals,
            "findings": [],
        }
    return {
        "guard_id": "ratio_shared_scope_check_v1",
        "verdict": "undecidable",
        "structural_conformant": None,
        "ast_conformant": None,
        "findings": [{"code": "AST_UNDECIDABLE", "detail": "No schools.statustype/county qualifiers found in root WHERE."}],
    }


GUARD_REGISTRY = {
    "dcs_annual_customer_threshold_v2": check_dcs_annual_customer_threshold,
    "f1_named_event_scope_v1": check_f1_named_event_scope,
    "ratio_shared_scope_check_v1": check_ratio_shared_scope,
}


def evaluate_sql_evidence(
    sql,
    catalog,
    applicable_rules,
    *,
    control_sql=None,
    question=None,
    evidence_text=None,
):
    """Evaluate structural conformance, target intent match, decision change, and output projection diff."""
    projected = extract_projected_columns(sql, catalog) if sql else []
    control_projected = extract_projected_columns(control_sql, catalog) if control_sql else []
    output_diff = {
        "bm25_projected": projected,
        "control_projected": control_projected,
        "added_in_bm25": [col for col in projected if col not in control_projected],
        "removed_in_bm25": [col for col in control_projected if col not in projected],
        "changed": projected != control_projected,
    }

    per_rule = []
    for rule in applicable_rules:
        guard_id = rule.get("ast_guard_id")
        checker = GUARD_REGISTRY.get(guard_id)
        if not checker:
            per_rule.append({
                "entry_id": rule["entry_id"],
                "guard_id": guard_id,
                "verdict": "not_applicable",
                "structural_conformant": None,
                "ast_conformant": None,
                "control_ast_conformant": None,
                "target_decision_changed": None,
                "findings": [],
            })
            continue
        actual = checker(sql, catalog, question=question, evidence_text=evidence_text) if sql else {
            "guard_id": guard_id, "verdict": "no_sql", "structural_conformant": None,
            "ast_conformant": None, "findings": [],
        }
        control = checker(control_sql, catalog, question=question, evidence_text=evidence_text) if control_sql else {
            "guard_id": guard_id, "verdict": "no_sql", "structural_conformant": None,
            "ast_conformant": None, "findings": [],
        }
        changed = (
            actual.get("ast_conformant") != control.get("ast_conformant")
            if actual.get("ast_conformant") is not None and control.get("ast_conformant") is not None
            else None
        )
        per_rule.append({
            "entry_id": rule["entry_id"],
            "guard_id": guard_id,
            "verdict": actual.get("verdict"),
            "structural_conformant": actual.get("structural_conformant"),
            "target_spec_match": actual.get("target_spec_match"),
            "ast_conformant": actual.get("ast_conformant"),
            "control_ast_conformant": control.get("ast_conformant"),
            "target_decision_changed": changed,
            "findings": actual.get("findings", []),
            "details": actual,
            "control_details": control,
        })

    return {
        "per_rule": per_rule,
        "output_projection_diff": output_diff,
    }
