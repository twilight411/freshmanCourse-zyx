"""Read-only N2 evidence for validated N1 v3 filters and join keys."""

from collections import defaultdict
import hashlib
import json
import re

from sqlite_scoring import run_readonly
from n2_value_discovery import (
    MISSING_TOKEN, NAME_COLUMN, audited_event_alias, date_observation, missing_observation, name_candidates,
)


LEAGUE_CONTEXT = {
    "England Premier League": r"\b(?:english|england)\s+premier\s+league\b|英超",
    "Scotland Premier League": r"\b(?:scottish|scotland)\s+premier\s+league\b|苏超",
}
PROBE_LIMIT = 24


def parse_advisory(content, *, binding_id, allowed_candidates, question, can_rebind=False):
    """Decode optional advice. A valid result is never a verification decision."""
    def unique_object(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate advisory key")
        return result

    advice = json.loads(content, object_pairs_hook=unique_object)
    if not isinstance(advice, dict) or set(advice) != {"binding_id", "action", "candidate_id", "question_quote"}:
        raise ValueError("Invalid advisory fields")
    if any(value is not None and not isinstance(value, str) for value in advice.values()):
        raise ValueError("Invalid advisory value type")
    if advice["binding_id"] != binding_id:
        raise ValueError("Unexpected binding ID")
    action, candidate, quote = (advice[key] for key in ("action", "candidate_id", "question_quote"))
    if action == "leave_pending":
        if candidate is not None or quote is not None:
            raise ValueError("Pending advice cannot select a candidate")
        return advice
    if not quote or not quote.strip() or quote not in question:
        raise ValueError("Missing original question span")
    if action == "suggest_candidate" and candidate in allowed_candidates:
        return advice
    if candidate is None and (action == "flag_role_conflict" or (action == "suggest_rebind" and can_rebind)):
        return advice
    raise ValueError("Action or candidate is outside the allowed scope")


def quote_identifier(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def observe_literal(query, table, column, value):
    return query(
        f"SELECT COUNT(*) FROM {quote_identifier(table)} "
        f"WHERE CAST({quote_identifier(column)} AS TEXT) COLLATE BINARY = ?",
        (value,),
    )


def league_alias(query, question, value, rows):
    league_mentioned = re.search(r"\bpremier\s+league\b|英超|苏超", question, re.IGNORECASE)
    if not league_mentioned:
        return None
    roles = {name: re.search(pattern, question, re.IGNORECASE) for name, pattern in LEAGUE_CONTEXT.items()}
    roles = {name: match.group() for name, match in roles.items() if match}
    combined = re.search(r"\b(?:english|england|scottish|scotland)\s+(?:and|or|vs\.?|versus)\s+"
                         r"(?:english|england|scottish|scotland)\s+premier\s+league\b", question, re.IGNORECASE)
    if combined:
        roles = {}
    if len(roles) == 1:
        canonical, phrase = next(iter(roles.items()))
        role = canonical.split(" ", 1)[0]
        allowed_aliases = {"premier league", canonical.casefold()}
        allowed_aliases.update(
            {"english premier league", "英超"} if role == "England" else {"scottish premier league", "苏超"}
        )
        if value.casefold() not in allowed_aliases:
            return {"status": "needs_review", "reason": "N1_LEAGUE_CONFLICT", "canonical_hint": canonical}
        result = query(
            "SELECT League.name, Country.name FROM League JOIN Country ON League.country_id=Country.id "
            "WHERE League.name COLLATE BINARY = ? AND Country.name COLLATE BINARY = ?",
            (canonical, role), row_limit=3,
        )
        if result["status"] == "ok" and len(result["rows"]) == 1:
            return {"status": "exact_match" if value == canonical else "verified_alias",
                    "stored_value": result["rows"][0][0], "country": result["rows"][0][1],
                    "question_quote": phrase, "alias_rule": "N2_LEAGUE_COUNTRY_V1",
                    "reason": "QUESTION_LEAGUE_ROLE_AND_EXACT_CATALOG_MATCH"}
        return {"status": "needs_review", "reason": "LEAGUE_ROLE_NOT_VERIFIED",
                "probe_status": result.get("code", result["status"])}
    result = query(
        "SELECT DISTINCT League.name, Country.name FROM League JOIN Country ON League.country_id=Country.id "
        "WHERE instr(League.name, ?) > 0 ORDER BY League.name",
        ("Premier League",), row_limit=12,
    )
    candidates = [{"stored_value": name, "country": country} for name, country in result.get("rows", [])]
    return {"status": "needs_review", "reason": "LEAGUE_COUNTRY_AMBIGUOUS" if len(candidates) > 1
            else "LEAGUE_CANDIDATES_INCONCLUSIVE",
            "exact_count": rows, "candidates": candidates,
            "probe_status": result.get("code", result["status"])}


def filter_evidence(query, path, db_id, question, item):
    table, column, operator = (item[key] for key in ("table", "column", "operator"))
    values = item["values"]
    if operator in {"is_null", "is_not_null"} and not values and "right_table" not in item:
        token = "IS NULL" if operator == "is_null" else "IS NOT NULL"
        result = query(f"SELECT COUNT(*) FROM {quote_identifier(table)} WHERE {quote_identifier(column)} {token}")
        if result["status"] == "ok":
            return {"status": "observed", "matching_rows": result["rows"][0][0]}
        return {"status": "needs_review", "reason": "PROBE_INCOMPLETE", "probe_status": result.get("code")}
    if (operator not in {"eq", "in"} or not values or len(values) > 12 or "right_table" in item
            or (operator == "eq" and len(values) != 1)):
        return {"status": "needs_review", "reason": "PREDICATE_REQUIRES_SEPARATE_VALIDATION"}

    observations = []
    for value in dict.fromkeys(values):
        exact = observe_literal(query, table, column, value)
        if exact["status"] != "ok":
            observations.append({"proposed_value": value, "status": "needs_review",
                                 "reason": "PROBE_INCOMPLETE", "probe_status": exact.get("code")})
            continue
        count = exact["rows"][0][0]
        observed = {"status": "present_in_column", "stored_value": value} if count else {
            "status": "no_match", "reason": "EXACT_VALUE_ABSENT",
        }
        if (db_id, table, column, operator) == ("european_football_2", "League", "name", "eq"):
            observed = league_alias(query, question, value, count) or observed
        if ((db_id, table, column, operator, value) == ("toxicology", "bond", "bond_type", "eq", " = ")
                and not count and re.search(r"\bdouble\s+bonds?\b", question, re.IGNORECASE)):
            dictionary = path.parent / "database_description" / "bond.csv"
            source = dictionary.read_bytes() if dictionary.is_file() else b""
            if b"'=': double bond" in source:
                stored = observe_literal(query, table, column, "=")
                if stored["status"] == "ok" and stored["rows"][0][0]:
                    observed = {"status": "verified_alias", "stored_value": "=",
                                "stored_match_count": stored["rows"][0][0], "reason": "BOND_DATA_DICTIONARY",
                                "alias_rule": "N2_TOXICOLOGY_DOUBLE_BOND_V1",
                                "dictionary_sha256": hashlib.sha256(source).hexdigest()}
        observations.append({"proposed_value": value, "exact_count": count, **observed})
    statuses = {row["status"] for row in observations}
    status = "value_verified" if statuses <= {"exact_match", "verified_alias"} else "needs_review"
    if statuses <= {"present_in_column", "exact_match", "verified_alias"} and "present_in_column" in statuses:
        status = "observed"
    elif statuses == {"no_match"}:
        status = "no_match"
    return {"status": status, "values": observations}


def discover_filter(query, db_id, question, item, evidence):
    table, column, operator = (item[key] for key in ("table", "column", "operator"))
    table_sql, column_sql = quote_identifier(table), quote_identifier(column)
    values = item["values"]
    if operator in {"is_null", "is_not_null"} or any(MISSING_TOKEN.fullmatch(value) for value in values):
        evidence["missing_value_probe"] = missing_observation(query, table_sql, column_sql)
    if "right_table" not in item:
        dates = date_observation(query, table_sql, column_sql, column, operator, values, question)
        if dates:
            evidence["date_probe"] = dates
    if operator != "eq" or not NAME_COLUMN.search(column):
        return evidence
    for observation in evidence.get("values", []):
        if observation["status"] != "no_match":
            continue
        proposed = observation["proposed_value"]
        candidates = name_candidates(query, table_sql, column_sql, proposed)
        if candidates is None:
            continue
        observation["distinct_probe"] = candidates
        observation["candidates"] = [{"stored_value": value} for value in candidates["values"]]
        alias = audited_event_alias(db_id=db_id, table=table, column=column, question=question,
                                    proposed=proposed, candidates=candidates)
        if alias is not None:
            observation.update(status="verified_alias", stored_value=alias, reason="RACE_GP_ABBREVIATION")
            evidence["status"] = "value_verified"
        elif candidates["values"] or candidates["status"] != "ok":
            observation.update(status="needs_review", reason="NAME_MATCH_REQUIRES_EVIDENCE")
            evidence["status"] = "needs_review"
    return evidence


def declared_key_status(keys, left, right, left_keys, right_keys):
    supplied = set(zip(left_keys, right_keys))
    partial = False
    directions = ((left, right, supplied), (right, left, {(b, a) for a, b in supplied}))
    for source, target, pairs in directions:
        for fk in keys.get(source, {}).get("foreign_keys", []):
            if fk["to_table"] != target:
                continue
            declared = set(zip(fk["from_columns"], fk["to_columns"]))
            if pairs == declared:
                return "declared_composite" if len(declared) > 1 else "declared_single"
            partial |= pairs < declared
    return "partial_declared_composite" if partial else "undeclared"


def join_evidence(query, items, keys):
    left, right = items[0]["left_table"], items[0]["right_table"]
    signature = (left, right, items[0].get("left_role"), items[0].get("right_role"), items[0].get("alternative", False))
    if any((row["left_table"], row["right_table"], row.get("left_role"), row.get("right_role"),
            row.get("alternative", False)) != signature for row in items):
        return {"status": "needs_review", "reason": "INCONSISTENT_COMPOSITE_EDGE"}
    left_keys = [row["left_column"] for row in items]
    right_keys = [row["right_column"] for row in items]
    if len(items) > 8 or len(set(left_keys)) != len(items) or len(set(right_keys)) != len(items):
        return {"status": "needs_review", "reason": "UNSUPPORTED_KEY_GROUP"}

    def groups(table, columns):
        names = [quote_identifier(column) for column in columns]
        projection = ", ".join(f"{name} AS k{i}" for i, name in enumerate(names))
        non_null = " AND ".join(f"{name} IS NOT NULL" for name in names)
        return f"SELECT {projection}, COUNT(*) AS copies FROM main.{quote_identifier(table)} WHERE {non_null} GROUP BY {', '.join(names)}"

    on = " AND ".join(f"l.k{i} = r.k{i}" for i in range(len(items)))
    fk_status = declared_key_status(keys, left, right, left_keys, right_keys)
    result = query(
        f"""WITH l AS ({groups(left, left_keys)}), r AS ({groups(right, right_keys)})
        SELECT (SELECT COUNT(*) FROM main.{quote_identifier(left)}),
               (SELECT COUNT(*) FROM main.{quote_identifier(right)}),
               (SELECT COALESCE(SUM(copies),0) FROM l), (SELECT COALESCE(SUM(copies),0) FROM r),
               COALESCE(SUM(l.copies),0), COALESCE(SUM(r.copies),0),
               COALESCE(MAX(l.copies),0), COALESCE(MAX(r.copies),0), COUNT(*)
        FROM l JOIN r ON {on}"""
    )
    if result["status"] != "ok":
        return {"status": "needs_review", "reason": "JOIN_PROBE_INCOMPLETE", "declared_key": fk_status,
                "probe_status": result.get("code")}
    l_total, r_total, l_keys, r_keys, l_hit, r_hit, l_max, r_max, pairs = result["rows"][0]
    if l_hit > l_keys or r_hit > r_keys:
        return {"status": "needs_review", "reason": "KEY_COMPARISON_NOT_ONE_TO_ONE_AT_GROUP_LEVEL"}
    physical_status = "overlap_observed" if pairs else "no_overlap"
    return {"status": "needs_review" if fk_status == "partial_declared_composite" else physical_status,
            "physical_status": physical_status,
            "declared_key": fk_status, "semantic_status": "unverified",
            "left_rows": l_total, "right_rows": r_total, "left_nonnull_keys": l_keys, "right_nonnull_keys": r_keys,
            "left_matched_rows": l_hit, "right_matched_rows": r_hit,
            "left_max_per_matching_key": l_max, "right_max_per_matching_key": r_max,
            "observed_cardinality": f"{'1' if l_max == 1 else 'n'}-{'1' if r_max == 1 else 'n'}" if pairs else None}


def probe_plan(path, *, db_id, catalog, keys, plan, question):
    available = PROBE_LIMIT

    def query(sql, parameters=(), row_limit=1):
        nonlocal available
        if not available:
            return {"status": "blocked", "code": "N2_PROBE_BUDGET"}
        available -= 1
        return run_readonly(path, sql, tables=catalog, columns=catalog,
                            timeout=2, row_limit=row_limit, parameters=parameters)

    filters = []
    for index, item in enumerate(plan["filters"]):
        binding_id = f"filter:{index}"
        observations = discover_filter(query, db_id, question, item, filter_evidence(query, path, db_id, question, item))
        for value_index, value in enumerate(observations.get("values", [])):
            for candidate_index, candidate in enumerate(value.get("candidates", [])):
                candidate["candidate_id"] = f"{binding_id}:{value_index}:{candidate_index}"
        filters.append({"binding_id": binding_id, "proposed": item, **observations})
    edges = defaultdict(list)
    for row in plan["joins"]:
        edges[row["edge_id"]].append(row)
    joins = [
        {"binding_id": f"join:{edge_id}", "proposed": items, **join_evidence(query, items, keys)}
        for edge_id, items in edges.items()
    ]
    notices = []
    countries = {(row["left_table"], row["left_column"]) for row in plan["joins"]}
    countries.update((row["right_table"], row["right_column"]) for row in plan["joins"])
    if db_id == "european_football_2" and ("Match", "country_id") in countries and re.search(
        r"\b(?:nationalit(?:y|ies)|players?\s+(?:who\s+)?(?:came|come|comes)\s+from)\b",
        question, re.IGNORECASE,
    ):
        notices.append("PLAYER_NATIONALITY_UNSUPPORTED_BY_MATCH_COUNTRY")
    return {"status": "done", "filters": filters, "joins": joins,
            "notices": notices, "pending_from_n1": plan["pending"],
            "sqlite_probes": PROBE_LIMIT - available}
