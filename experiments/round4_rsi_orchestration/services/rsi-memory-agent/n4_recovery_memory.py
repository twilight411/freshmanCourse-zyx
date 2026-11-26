"""Activate scoped Memory from question, N2 observations and read-only evidence."""

from functools import lru_cache
import json
from pathlib import Path
import re

from n2_binding_probe import quote_identifier
from sqlite_scoring import run_readonly


ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "memory_registry" / "bird_sqlite_n4_recovery_v1.json"


@lru_cache(maxsize=1)
def registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def values_for(path, table, column, values, fold=False):
    col = quote_identifier(column)
    expression = f"CAST({col} AS TEXT)"
    left = f"LOWER({expression})" if fold else expression
    values = [value.lower() for value in values] if fold else values
    marks = ",".join("?" for _ in values)
    result = run_readonly(path,
                          f"SELECT DISTINCT {expression} COLLATE BINARY FROM {quote_identifier(table)} "
                          f"WHERE {left} COLLATE BINARY IN ({marks}) LIMIT 13",
                          tables={table}, columns={table: {column}}, parameters=values, timeout=2, row_limit=13)
    return [row[0] for row in result["rows"]] if result["status"] == "ok" else []


@lru_cache(maxsize=4)
def f1_names(path, fingerprint):
    result = run_readonly(path, "SELECT DISTINCT name FROM races WHERE name IS NOT NULL",
                          tables={"races"}, columns={"races": {"name"}}, timeout=2, row_limit=128)
    return tuple(row[0] for row in result["rows"]) if result["status"] == "ok" else ()


@lru_cache(maxsize=4)
def yearmonth_layout(path, fingerprint):
    result = run_readonly(
        path,
        """SELECT COUNT(Date), SUM(CASE WHEN length(Date)=6
           AND CAST(substr(Date,5,2) AS INTEGER) BETWEEN 1 AND 12 THEN 1 ELSE 0 END) FROM yearmonth""",
        tables={"yearmonth"}, columns={"yearmonth": {"Date"}}, timeout=3, row_limit=1,
    )
    return result["status"] == "ok" and 0 < result["rows"][0][0] == result["rows"][0][1]


def literal(rule_id, table, column, values, guidance, replaced=None):
    return {"id": rule_id, "kind": "literal", "table": table, "column": column, "values": values,
            "guidance": guidance, **({"refuted_binding": replaced} if replaced else {})}


def matches(pattern, text):
    return bool(re.search(pattern, text, re.I))


def activate(path, fingerprint, db_id, question, evidence, packet):
    configuration = registry()
    rules = []
    for spec in configuration["literal_rules"]:
        if spec["db"] != db_id or not matches(spec["question_pattern"], question):
            continue
        if spec.get("exclude_pattern") and matches(spec["exclude_pattern"], question):
            continue
        if spec.get("evidence_pattern") and not matches(spec["evidence_pattern"], evidence):
            continue
        if set(values_for(path, spec["table"], spec["column"], spec["values"])) == set(spec["values"]):
            rules.append(literal(spec["id"], spec["table"], spec["column"], spec["values"], spec["guidance"]))

    allowed = configuration["same_column_case_lookup"].get(db_id, [])
    for item in packet["filters"]:
        binding = item["binding"]
        table, column = binding["table"], binding["column"]
        if binding["operator"] != "eq" or binding.get("alternative"):
            continue
        for checked in item["value_checks"]:
            if checked["status"] != "no_match" or checked.get("exact_count") != 0:
                continue
            value = checked["proposed"]
            if [table, column] in allowed and 0 < len(value) < 100:
                stored = values_for(path, table, column, [value], fold=True)
                if len(stored) == 1 and stored[0].casefold() == value.casefold():
                    rules.append(literal("N2_CASE_VARIANT_UNIQUE", table, column, stored,
                                         "Use the unique stored case variant for this categorical value.",
                                         {"table": table, "column": column, "value": value}))
            if (db_id, table, column) == ("card_games", "cards", "name") and matches(
                r"\b(?:language|translat\w*)\b", question
            ) and value.casefold() in question.casefold():
                if values_for(path, "foreign_data", "name", [value]) == [value]:
                    rules.append(literal("CARD_LOCALIZED_TITLE", "foreign_data", "name", [value],
                                         configuration["scope_rules"]["CARD_LOCALIZED_TITLE"],
                                         {"table": table, "column": column, "value": value}))

    scopes = configuration["scope_rules"]
    if db_id == "formula_1" and matches(r"\b(?:grand prix|gp)\b", question):
        event = []
        for name in f1_names(path, fingerprint):
            alias = re.escape(name).replace(re.escape("Grand Prix"), r"(?:Grand Prix|GP)")
            if matches(rf"(?<!\w){alias}(?!\w)", question):
                event.append(name)
        if len(event) == 1:
            event_roles = {event[0].casefold(), (event[0] + " Circuit").casefold()}
            rejected = next((
                row["proposed"]
                for item in packet["filters"] if (
                    item["binding"]["table"], item["binding"]["column"], item["binding"]["operator"]
                ) == ("circuits", "name", "eq") and not item["binding"].get("alternative")
                for row in item["value_checks"]
                if row["status"] == "no_match" and row.get("exact_count") == 0
                and row["proposed"].casefold() in event_roles
            ), None)
            rules.append(literal(
                "F1_NAMED_EVENT", "races", "name", event, scopes["F1_NAMED_EVENT"],
                {"table": "circuits", "column": "name", "value": rejected} if rejected else None,
            ))
            if matches(r"\b(?:how many|number of)\s+accidents?\b", question) and matches(
                r"\b(?:highest|most|maximum)\b", question
            ):
                rules.append({"id": "F1_AGGREGATE_IN_EVENT", "kind": "event_count", "event": event[0],
                              "guidance": scopes["F1_AGGREGATE_IN_EVENT"]})
    if db_id == "european_football_2" and matches(r"\b(?:highest|maximum|max)\s+balance\b", question):
        potential = re.search(r"\bpotential(?:\s+score)?\s+(?:of\s+|equal(?:s)?\s+to\s+)?(\d+)\b",
                              question, re.I)
        if potential and values_for(path, "Player_Attributes", "potential", [potential[1]]) == [potential[1]]:
            rules.append({"id": "PLAYER_BALANCE_IN_POTENTIAL", "kind": "filtered_max",
                          "potential": potential[1], "guidance": scopes["PLAYER_BALANCE_IN_POTENTIAL"]})
    if db_id == "debit_card_specializing" and matches(r"\bconsumption\b", question):
        without_days = re.sub(r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b", "", question)
        years = sorted(set(re.findall(r"\b20\d{2}\b", without_days)))
        if years and not matches(r"\b(?:per month|monthly|single month)\b", question) and yearmonth_layout(path, fingerprint):
            rules.append({"id": "DEBIT_YEARLY_CUSTOMER_GRAIN", "kind": "annual_customer", "years": years,
                          "compare_years": len(years) > 1, "guidance": scopes["DEBIT_YEARLY_CUSTOMER_GRAIN"]})
    if db_id == "toxicology" and matches(r"\bhow many\b", question) and matches(
        r"\bmolecules?\b", question
    ) and matches(r"\b(?:contain\w*|with)\s+\w+\s+atoms?\b", question):
        rules.append({"id": "TOXICOLOGY_COUNT_MOLECULES", "kind": "molecule_count",
                      "guidance": scopes["TOXICOLOGY_COUNT_MOLECULES"]})
    return rules
