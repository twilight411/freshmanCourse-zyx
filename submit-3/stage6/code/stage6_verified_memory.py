"""Review an accepted RSI SQL draft with narrowly scoped, evidence-checked memory."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import math
import re

import sqlglot
from sqlglot import exp

from bird_dev2024_ceiling import score_question
from bird_dev2024_luna_legacy import ARM, TERMINAL, provider_failure
from bird_dev2024_luna_n3_off import read
from bird_dev2024_n0_full import write_json
from bird_dev2024_n2_replay import snapshot
from bird_dev2024_n3_off_all import verify
from n4_binding_guard import evidence_packet, inspect_candidate
from sqlite_scoring import run_readonly


PERCENT = "percent_scale"
OUTPUT = "requested_projection"
SCOPE = "extremum_scope"
PERCENT_REQUEST = re.compile(
    r"\b(?:what (?:is|was) the|what|calculate(?: the)?|find(?: the)?|give(?: the)?|how many)"
    r" (?:ratio in |composition in )?percent(?:age)?\b|\banswer as a percentage\b", re.I
)
EXTREMUM = re.compile(r"\b(?:highest|lowest|largest|smallest|fewest|fastest|maximum|minimum|most|least)\b", re.I)
SCOPED_QUESTION = re.compile(
    r"\b(?:among|within|in the (?:set|(?:normal )?range)|whose|where|that (?:are|have|has|had))\b", re.I
)
FRPM = {
    "percent (%) eligible free (k-12)": ("Free Meal Count (K-12)", "Enrollment (K-12)"),
    "percent (%) eligible frpm (k-12)": ("FRPM Count (K-12)", "Enrollment (K-12)"),
    "percent (%) eligible free (ages 5-17)": ("Free Meal Count (Ages 5-17)", "Enrollment (Ages 5-17)"),
    "percent (%) eligible frpm (ages 5-17)": ("FRPM Count (Ages 5-17)", "Enrollment (Ages 5-17)"),
}


def unwrap(node):
    while isinstance(node, (exp.Paren, exp.Cast)):
        node = node.this
    return node


def fraction_numerator(node):
    node = unwrap(node)
    if isinstance(node, exp.Mul):
        for factor, other in ((node.this, node.expression), (node.expression, node.this)):
            if isinstance(factor, exp.Literal) and not factor.is_string and float(factor.this) == 1:
                return fraction_numerator(other)
        return False
    if not isinstance(node, (exp.Count, exp.Sum)) or not isinstance(node.this, exp.Case):
        return isinstance(node, exp.Sum) and isinstance(node.this, (exp.Predicate, exp.Connector))
    terms = [item.args.get("true") for item in node.this.args.get("ifs", [])]
    if node.this.args.get("default") is not None:
        terms.append(node.this.args["default"])
    for value in terms:
        if isinstance(node, exp.Count) and isinstance(value, (exp.Column, exp.Null)):
            continue
        if not isinstance(value, exp.Literal) or value.is_string or value.this not in {"0", "1"}:
            return False
        if isinstance(node, exp.Count) and value.this == "0":
            return False
    return bool(terms)


def projection_contract(q):
    question = q["question"].casefold()
    if ("coordinates" in question and not re.search(r"\b(?:also|as well as|indicate|and (?:the )?(?:name|country|year))\b", question)
            and re.search(r"(?:give the location coordinates|what (?:is|are) the (?:location )?coordinates|"
                          r"list the location coordinates|what(?:'s| is) the location coordinates)", question)):
        return {"lat", "lng"}
    if re.match(r"what is (?:the )?status of card\b", question) and " and " not in question:
        return {"status"}
    if ("rule of playing card" in question and " and " not in question
            and re.search(r"refers to\s+format\b", q["evidence"] or "", re.I)):
        return {"format"}
    return None


def retrieve(q, tree, *, expanded=False):
    question = q["question"]
    cards = []
    if (PERCENT_REQUEST.search(question) or (re.search(r"\d\s*%", question) and "percent" in question.casefold())
            or (expanded and any(label in question.casefold() for label in FRPM))):
        cards.append(PERCENT)
    if projection_contract(q) is not None:
        cards.append(OUTPUT)
    if EXTREMUM.search(question) and tree.find(exp.Max, exp.Min):
        cards.append(SCOPE)
    return cards


def source_map(tree):
    source = tree.args.get("from_")
    inputs = [source.this, *(join.this for join in tree.args.get("joins", []))] if source else []
    if not inputs or not all(isinstance(item, exp.Table) and not (item.catalog or item.db) for item in inputs):
        return {}
    return {item.alias_or_name.casefold(): item.name.casefold() for item in inputs}


def column_ref(node, sources, catalog):
    if not isinstance(node, exp.Column) or node.is_star:
        return None
    name = node.name.casefold()
    compatible = {alias for alias, table in sources.items() if name in catalog.get(table, {})}
    alias = node.table.casefold()
    if alias and alias in compatible:
        return sources[alias], name
    if not alias and len(compatible) == 1:
        return sources[next(iter(compatible))], name
    return None


def sql(tree):
    return tree.sql(dialect="sqlite")


def search_percent(q, tree, observed, catalog):
    if len(tree.expressions) == 1 and PERCENT_REQUEST.search(q["question"]):
        out = tree.expressions[0]
        outer = out.unalias()
        div = unwrap(outer.this if isinstance(outer, exp.Round) else outer)
        den = unwrap(div.expression) if isinstance(div, exp.Div) else None
        if isinstance(den, exp.Nullif):
            den = unwrap(den.this)
        if (isinstance(div, exp.Div) and isinstance(den, exp.Count)
                and fraction_numerator(div.this) and not div.find(exp.Subquery)):
            base = tree.copy()
            base.set("expressions", [div.copy()])
            raw = observed(base)
            if raw and all(isinstance(row[0], float) and 0 < row[0] <= 1 for row in raw):
                child = exp.Mul(this=exp.Literal.number("100.0"), expression=exp.Paren(this=div.this.copy()))
                div.replace(exp.Div(this=child, expression=div.expression.copy()))
                return tree, {"mode": "computed_fraction", "observed_unscaled": raw[:5],
                              "request": "explicit percentage", "probe_sql": sql(base)}
    if q["db_id"] != "california_schools" or not tree.args.get("where"):
        return None, "no verified unscaled ratio or FRPM threshold"
    sources = source_map(tree)
    for predicate in conjunctions(tree.args["where"].this):
        if not isinstance(predicate, (exp.LT, exp.LTE, exp.GT, exp.GTE)):
            continue
        col, limit = predicate.this, predicate.expression
        bound = column_ref(col, sources, catalog)
        if not bound or bound[0] != "frpm" or bound[1] not in FRPM or not isinstance(limit, exp.Literal):
            continue
        number = re.escape(limit.this)
        if limit.is_string or not re.search(rf"(?<![\d.]){number}\s*(?:%|percent\b)", q["question"], re.I):
            continue
        num, den = FRPM[bound[1]]
        hint = q["evidence"] or ""
        if (num.casefold() not in hint.casefold() or den.casefold() not in hint.casefold()
                or not re.search(r"(?:\*\s*100|100\s*\*)", hint)):
            continue
        stamp = f'SELECT count("{col.name}"),sum(abs("{col.name}"-1.0*"{num}"/"{den}")<0.0001) FROM frpm WHERE "{den}">0 AND "{num}" IS NOT NULL'
        rows = observed(stamp)
        if not rows or not rows[0][0] or (rows[0][1] or 0) / rows[0][0] < 0.98:
            continue
        formula = exp.Div(
            this=exp.Mul(this=exp.Literal.number("100.0"), expression=exp.column(num, table=col.table or None, quoted=True)),
            expression=exp.column(den, table=col.table or None, quoted=True),
        )
        col.replace(formula)
        return tree, {"mode": "stored_fraction_threshold", "agreement": rows[0], "probe_sql": stamp}
    return None, "FRPM unit or formula not sufficiently supported"


def search_projection(q, tree, observed, catalog):
    expected = projection_contract(q)
    sources = source_map(tree)
    outputs = [column_ref(item.unalias(), sources, catalog) for item in tree.expressions]
    selected = [i for i, col in enumerate(outputs) if col and col[1] in expected]
    if (None in outputs or len(selected) != len(expected)
            or {outputs[i][1] for i in selected} != expected or len(selected) == len(outputs)):
        return None, "explicit output already satisfied or projection cannot be proved"
    tables = {"circuits"} if expected == {"lat", "lng"} else {"legalities"}
    if {outputs[i][0] for i in selected} != tables:
        return None, "required output columns do not resolve to their expected relation"
    if any(tree.args.get(k) is not None for k in ("order", "limit", "offset", "group", "having", "qualify")):
        return None, "projection may affect a later SQL operator"
    old = observed(tree)
    if not old:
        return None, "original projection had no observable rows"
    tree.set("expressions", [tree.expressions[i] for i in selected])
    return tree, {"expected": sorted(expected), "kept_positions": selected, "projection": {
        "columns": outputs, "source_rows": len(old),
    }}


def search_projected_percent(q, tree, observed, catalog):
    if q["db_id"] != "california_schools" or any(
        tree.args.get(k) is not None for k in ("order", "limit", "offset", "group", "having", "with_")
    ):
        return None, "no bounded FRPM projection with an explicit unit"
    sources = source_map(tree)
    refs = [column_ref(item.unalias(), sources, catalog) for item in tree.expressions]
    candidates = [
        index for index, ref in enumerate(refs)
        if ref and ref[0] == "frpm" and ref[1] in FRPM and ref[1] in q["question"].casefold()
    ]
    if None in refs or len(candidates) != 1:
        return None, "no single explicitly requested FRPM fraction in the output slots"
    index = candidates[0]
    col = tree.expressions[index].unalias()
    num, den = FRPM[refs[index][1]]
    hint = (q["evidence"] or "").casefold()
    if not (num.casefold() in hint and den.casefold() in hint and re.search(r"(?:\*\s*100|100\s*\*)", hint)):
        return None, "published evidence does not specify the same grade-band percent formula"
    qual = col.table or None
    numerator = exp.column(num, table=qual, quoted=True)
    denominator = exp.column(den, table=qual, quoted=True)
    proof = tree.copy()
    proof.select(col.copy(), numerator.copy(), denominator.copy(), append=False, copy=False)
    rows = observed(proof)
    if not rows or not all(
        type(fraction) in (int, float) and type(n) in (int, float) and type(d) in (int, float)
        and d > 0 and 0 <= n <= d and math.isclose(fraction, n / d, abs_tol=1e-6)
        for fraction, n, d in rows
    ):
        return None, "stored values were not verified as fractions in the candidate's rows"
    formula = exp.Div(
        this=exp.Mul(this=exp.Literal.number("100.0"), expression=numerator), expression=denominator
    )
    if isinstance(tree.expressions[index], exp.Alias):
        col.replace(formula)
    else:
        col.replace(exp.alias_(formula, col.name, quoted=True))
    return tree, {"mode": "stored_fraction_projection", "projection_index": index,
                  "agreement_rows": len(rows), "probe_sql": sql(proof), "observed_inputs": rows[:5]}


def conjunctions(node):
    if isinstance(node, exp.And):
        return conjunctions(node.this) + conjunctions(node.expression)
    return [node]


def unique_numbers(rows):
    return (rows and len(rows) == 1 and len(rows[0]) == 1
            and type(rows[0][0]) in (int, float) and math.isfinite(rows[0][0]))


def search_extremum(q, tree, observed, catalog):
    where = tree.args.get("where")
    if (not where or not SCOPED_QUESTION.search(q["question"])
            or any(tree.args.get(k) is not None for k in ("with_", "limit", "group", "having", "qualify"))):
        return None, "no explicit local population or query scope is complex"
    sources = source_map(tree)
    if not sources or any(join.args.get("side") or not join.args.get("on") for join in tree.args.get("joins", [])):
        return None, "requires ordinary inner joins on concrete tables"
    text = f"{q['question']} {q['evidence'] or ''}".casefold()
    predicates = conjunctions(where.this)
    for pred in predicates:
        if not isinstance(pred, exp.EQ) or not isinstance(pred.expression, exp.Subquery):
            continue
        sub = pred.expression.this
        if not isinstance(sub, exp.Select) or len(sub.expressions) != 1:
            continue
        metric = sub.expressions[0].unalias()
        if (not isinstance(metric, (exp.Min, exp.Max))
                or any(sub.args.get(k) is not None for k in ("where", "with_", "group", "having", "qualify", "limit"))
                or sub.args.get("joins")):
            continue
        outer_ref = column_ref(pred.this, sources, catalog)
        if outer_ref is None or outer_ref != column_ref(metric.this, source_map(sub), catalog):
            continue
        remaining = [item for item in predicates if item is not pred]
        if not remaining or not all(grounded_filter(item, text, sources, catalog) for item in remaining):
            continue
        local = tree.copy()
        local.set("expressions", [type(metric)(this=pred.this.copy())])
        local.set("where", exp.Where(this=exp.and_(*(item.copy() for item in remaining))))
        local.set("order", None)
        local.set("distinct", None)
        original_extreme, local_extreme, before = observed(sub), observed(local), observed(tree)
        if (not unique_numbers(original_extreme) or not unique_numbers(local_extreme)
                or original_extreme == local_extreme or before != []):
            continue
        pred.expression.replace(exp.Subquery(this=local.copy()))
        return tree, {"metric": outer_ref, "old_extreme": original_extreme[0][0], "local_extreme": local_extreme[0][0],
                      "old_probe_sql": sql(sub), "local_probe_sql": sql(local), "before_rows": 0}
    return None, "no provable disconnected extreme with an empty result"


def grounded_filter(item, text, sources, catalog):
    if not isinstance(item, (exp.EQ, exp.LT, exp.LTE, exp.GT, exp.GTE)) or not isinstance(item.expression, exp.Literal):
        return False
    if not column_ref(item.this, sources, catalog):
        return False
    value = item.expression.this.casefold()
    return bool(value and re.search(rf"(?<!\w){re.escape(value)}(?!\w)", text))


def verified_keys(n2, left, right):
    neighbors = {left: set(), right: set()}
    for probe in n2.get("joins", []):
        if probe.get("physical_status") != "overlap_observed" or probe.get("declared_key") != "declared_single":
            continue
        for binding in probe["proposed"]:
            a, b = ((binding[f"{side}_table"].casefold(), binding[f"{side}_column"].casefold())
                    for side in ("left", "right"))
            for key, other in ((a, b), (b, a)):
                if key in neighbors:
                    neighbors[key].add(other)
    return right in neighbors[left] or bool(neighbors[left] & neighbors[right])


def plain_select(node, *, where=False):
    if not isinstance(node, exp.Select) or len(node.expressions) != 1 or node.args.get("joins"):
        return False
    return not any(node.args.get(k) is not None for k in (
        "with_", "group", "having", "order", "limit", "offset", "qualify", "distinct", *(() if where else ("where",))
    ))


def search_nested_extremum(q, tree, observed, catalog, n2):
    intent = re.search(r"\bof the patient\b.*\b(highest|lowest)\b.*\bin the normal range\b", q["question"], re.I)
    if not intent or not plain_select(tree, where=True) or not tree.args.get("where"):
        return None, "no explicit bounded patient metric with a single answer attribute"
    root_sources = source_map(tree)
    need = tree.args["where"].this
    id_query = need.args.get("query") if isinstance(need, exp.In) else None
    candidates = id_query.this if isinstance(id_query, exp.Subquery) else None
    if not plain_select(candidates, where=True) or not candidates.args.get("where"):
        return None, "no matching nested IN population"
    candidate_sources = source_map(candidates)
    answer_key = column_ref(need.this, root_sources, catalog)
    metric_key = column_ref(candidates.expressions[0], candidate_sources, catalog)
    answer = column_ref(tree.expressions[0].unalias(), root_sources, catalog)
    if (not answer_key or not metric_key or not answer or answer[0] != answer_key[0]
            or answer_key[0] == metric_key[0] or not verified_keys(n2, answer_key, metric_key)):
        return None, "the metric and answer tables do not share a verified entity key"
    equality = candidates.args["where"].this
    inner = equality.expression.this if isinstance(equality, exp.EQ) and isinstance(equality.expression, exp.Subquery) else None
    if not plain_select(inner, where=True) or not inner.args.get("where"):
        return None, "no isolated scalar extreme with an explicit original bound"
    aggregate = inner.expressions[0]
    inner_sources = source_map(inner)
    metric = column_ref(equality.this, candidate_sources, catalog)
    direction = exp.Max if intent[1].casefold() == "highest" else exp.Min
    if (not isinstance(aggregate, direction) or not metric or metric[0] != metric_key[0]
            or metric != column_ref(aggregate.this, inner_sources, catalog)):
        return None, "the compared column and extreme are not the same metric"
    evidence = (q["evidence"] or "").casefold()
    if (not all(re.search(rf"(?<!\w){re.escape(ref[1])}(?!\w)", evidence) for ref in (metric, answer))
            or not all(grounded_filter(predicate, evidence, inner_sources, catalog)
                       and column_ref(predicate.this, inner_sources, catalog) == metric
                       for predicate in conjunctions(inner.args["where"].this))):
        return None, "original metric bound is not supported by the supplied evidence"
    prior = observed(tree)
    old_extremum = observed(inner)
    if prior != [] or not unique_numbers(old_extremum):
        return None, "original extreme is not reproducibly empty and numeric"
    table = tree.args["from_"].this.copy()
    alias = "stage6_answer"
    if alias in inner_sources or len(inner_sources) != 1:
        return None, "cannot qualify the answer-table correlation"
    table.set("alias", exp.TableAlias(this=exp.to_identifier(alias)))
    other_key = exp.column(need.this.name, table=alias, quoted=True)
    local_key = exp.column(candidates.expressions[0].name, table=next(iter(inner_sources)), quoted=True)
    required_answer = exp.select("1").from_(table).where(exp.EQ(this=other_key, expression=local_key))
    local = inner.copy().where(exp.Exists(this=required_answer))
    eligible = observed(local)
    if not unique_numbers(eligible) or eligible == old_extremum:
        return None, "requiring the answer table did not change the numeric extreme"
    old_sql = sql(inner)
    inner.replace(local)
    after = observed(tree)
    if not after or len(after) != 1 or after[0][0] is None:
        return None, "the expanded scope did not recover exactly one non-null answer"
    return tree, {"mode": "nested_entity_coverage", "metric": metric, "related_keys": [answer_key, metric_key],
                  "old_extreme": old_extremum[0][0], "local_extreme": eligible[0][0],
                  "old_probe_sql": old_sql, "local_probe_sql": sql(local), "before_rows": 0}


CHECKS = {PERCENT: search_percent, OUTPUT: search_projection, SCOPE: search_extremum}


def repair(q, draft, n1, n2, database, *, expanded=False):
    original = draft.get("sql")
    if not original:
        return {"sql": original, "decisions": [], "status": "no_draft"}
    tree = sqlglot.parse_one(original, read="sqlite")
    if not isinstance(tree, exp.Select):
        return {"sql": original, "decisions": [], "status": "unsupported_draft"}
    path, _, exact, keys = database
    catalog = {name.casefold(): {col.casefold(): kind for col, kind in columns.items()} for name, columns in exact.items()}
    decisions = []
    outputs = draft["outputs"]

    def probe(query):
        statement = sql(query) if isinstance(query, exp.Expression) else query
        result = run_readonly(path, statement, tables=exact, columns=exact, timeout=4)
        return result["rows"] if result["status"] == "ok" else None

    for card in retrieve(q, tree, expanded=expanded):
        new, evidence = CHECKS[card](q, tree.copy(), probe, catalog)
        if expanded and new is None and card == PERCENT:
            new, evidence = search_projected_percent(q, tree.copy(), probe, catalog)
        if expanded and new is None and card == SCOPE:
            candidate, extra = search_nested_extremum(q, tree.copy(), probe, catalog, n2)
            if candidate is not None:
                new, evidence = candidate, extra
            else:
                evidence = f"{evidence}; {extra}"
        event = {"card": card, "status": "abstained"}
        if new is None:
            decisions.append({**event, "reason": evidence})
            continue
        event["evidence"] = evidence
        after = probe(new)
        new_sql = sql(new)
        if not after:
            decisions.append({**event, "reason": "changed SQL did not yield observable rows"})
            continue
        if card == OUTPUT:
            keep = evidence["kept_positions"]
            before = probe(tree) or []
            if {tuple(row[i] for i in keep) for row in before} != {tuple(row) for row in after}:
                decisions.append({**event, "reason": "retained output values changed"})
                continue
            replacement_outputs = [outputs[i] for i in keep]
        else:
            replacement_outputs = outputs
        if card == PERCENT and evidence["mode"] == "computed_fraction" and any(
            type(row[0]) not in (float, int) or not 0 <= row[0] <= 100 for row in after
        ):
            decisions.append({**event, "reason": "changed percentage out of range"})
            continue
        if card == PERCENT and evidence["mode"] == "stored_fraction_projection":
            index = evidence["projection_index"]
            before = probe(tree) or []
            normalized = Counter(
                tuple(row[:index] + [round(row[index] * 100, 8)] + row[index + 1:]) for row in before
            )
            updated = Counter(tuple(row[:index] + [round(row[index], 8)] + row[index + 1:]) for row in after)
            if normalized != updated:
                decisions.append({**event, "reason": "the isolated percent projection changed other output values"})
                continue
        if card == PERCENT and not isinstance(tree.expressions[0].unalias(), exp.Round):
            before = probe(tree)
            if before == after:
                decisions.append({**event, "reason": "scale adjustment did not change results"})
                continue
        checks = inspect_candidate(new_sql, replacement_outputs, q["question"], n1, evidence_packet(n1, n2), catalog, keys)
        if any(item["severity"] == "hard" for item in checks):
            decisions.append({**event, "reason": "existing RSI AST guard declined change", "findings": checks})
            continue
        decisions.append({**event, "status": "applied", "before_sql": original, "after_sql": new_sql,
                          "after_rows": len(after), "after_sample": after[:3]})
        return {"sql": new_sql, "decisions": decisions, "status": "changed"}
    return {"sql": original, "decisions": decisions, "status": "kept"}


def compare(manifest, identity, online, baseline, questions, trace, report, workers, *, expanded=False):
    saved = read(trace)
    cases = saved["cases"]
    if (saved["experiment"] != identity or cases.keys() != online.keys()
            or any(c[ARM].get("N6", {}).get("status") not in TERMINAL
                   or provider_failure(c[ARM].get("N4", {})) for c in cases.values())):
        raise ValueError("A complete shared-draft checkpoint is required")
    verify(cases, baseline)
    databases = {db: snapshot(db) for db in sorted({q["db_id"] for q in online.values()})}
    for cid, case in cases.items():
        n2 = case[ARM]["N2"]
        if n2["status"] == "done" and n2["snapshot_sha256"] != databases[online[cid]["db_id"]][1]:
            raise ValueError(f"Changed database snapshot for {cid}")

    def pair(cid):
        q, row, chain = online[cid], questions[cid], cases[cid][ARM]
        draft = chain["N4"]
        db = databases[q["db_id"]]
        result = repair(q, draft, chain["N1"].get("plan"), chain["N2"], db, expanded=expanded)
        off = draft.get("sql")
        on = result["sql"]
        candidates = {"off": off} if off else {}
        if on and on != off:
            candidates["on"] = on
        _, score = score_question((cid, q["db_id"], row["difficulty"], row["SQL"], candidates, {}, bool(result["decisions"])))
        scores = score["candidates"]
        delivered_off = chain["N6"]["status"] == "done"
        delivered_on = delivered_off
        if on and on != off:
            path, _, exact, _ = db
            delivered_on = run_readonly(path, on, tables=exact, columns=exact)["status"] == "ok"
        return {
            "case_id": cid, "stratum": manifest["cases"][cid], "db_id": q["db_id"], "question": q["question"],
            "off_sql": off, "on_sql": on, "status": result["status"], "decisions": result["decisions"],
            "off_ex": scores.get("off", {}).get("ex", 0), "on_ex": scores.get("on", scores.get("off", {})).get("ex", 0),
            "off_delivered": delivered_off, "on_delivered": delivered_on,
            "gold_error": score["gold_error"], "candidate_scores": scores,
        }

    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(pair, online))
    counts = Counter((r["off_ex"], r["on_ex"]) for r in rows)
    summary = {"questions": len(rows), "off_correct": counts[1, 0] + counts[1, 1],
               "on_correct": counts[0, 1] + counts[1, 1], "gains": counts[0, 1], "losses": counts[1, 0],
               "changed": sum(r["status"] == "changed" for r in rows),
               "gold_errors": [r["case_id"] for r in rows if r["gold_error"]],
               "off_delivered": sum(r["off_delivered"] for r in rows),
               "on_delivered": sum(r["on_delivered"] for r in rows)}
    write_json(report, {"experiment": {**identity, "memory_cards": list(CHECKS), "expanded_memory": expanded},
                        "summary": summary, "cases": rows})
    print(summary, flush=True)
