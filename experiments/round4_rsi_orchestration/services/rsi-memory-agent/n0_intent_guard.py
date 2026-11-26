"""N0 intent extraction contract validation, deterministic evidence constraints, and N4 AST alignment.

Design principles:
- Pure data-driven rules: no db_id, no question_id, and no domain-instance hardcoding.
- Quote presence proves citation authenticity only; model self-reported confidence or 'exact'
  never triggers a hard block on its own.
- Hard N4 constraints come strictly from deterministic matches verified against raw question,
  raw evidence_text, and the read-only SQLite catalog.
- Unsupported AST shapes degrade to 'review' rather than false hard rejections.
"""

import json
import re

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from bird_dev2024_n1_score import resolve_column


N0_CONTRACT_VERSION = "n0.intent.v1"

REQUIRED_N0_KEYS = frozenset({
    "contract_version",
    "raw_question",
    "raw_evidence",
    "row_grain",
    "output_count_policy",
    "explicit_outputs",
    "filter_scopes",
    "explicit_formulas",
    "interpretations",
    "working_interpretation_id",
    "pending_ambiguities",
})
OPTIONAL_N0_KEYS = frozenset({"multi_candidate_hooks"})

CONFIDENCE_LEVELS = ("high", "medium", "low")
OUTPUT_COUNT_POLICIES = ("exact", "at_least", "uncertain")

# Generic definition clause: "<phrase> refers to <rhs>" / "<phrase> means <rhs>"
DEFINITION_CLAUSE_RE = re.compile(
    r"^\s*(?P<phrase>[^;=\n]+?)\s+(?:refers\s+to|means)\s+(?P<rhs>.+?)\s*$",
    re.IGNORECASE,
)

# Generic explicit SUM(...)/COUNT(...) ratio formula in raw evidence
EXPLICIT_SUM_COUNT_RE = re.compile(
    r"(?:(?P<lhs>[^;=\n]+?)\s*(?:=|refers\s+to|means)\s*)?"
    r"(?:CAST\s*\(\s*)?"
    r"SUM\s*\(\s*(?P<num>[^)]+?)\s*\)"
    r"(?:\s*AS\s+(?:REAL|FLOAT|DOUBLE)\s*\))?"
    r"(?:\s*\*\s*1(?:\.0+)?)?"
    r"\s*/\s*"
    r"(?:CAST\s*\(\s*)?"
    r"(?:NULLIF\s*\(\s*)?"
    r"COUNT\s*\(\s*(?P<den>[^)]+?)\s*\)"
    r"(?:\s*,\s*0\s*\))?"
    r"(?:\s*AS\s+(?:REAL|FLOAT|DOUBLE)\s*\))?",
    re.IGNORECASE,
)

FILTER_RHS_MARKERS_RE = re.compile(
    r"(?:=|!=|<>|>=|<=|>|<|\bbetween\b|\blike\b|\bcontains\b|\bin\s*\(|/|\*|\+)",
    re.IGNORECASE,
)

# Clauses that follow a phrase with "and" as a filter/predicate rather than a second output field
NON_OUTPUT_AFTER_AND_RE = re.compile(
    r"^(?:for|in|of|from|with|where|that|who|which|whose|when|during|between|on|at|by|after|before|under|over|more|less|higher|lower|greater|fewer|not|no|only|also|then|is|are|was|were|has|have|had)\b",
    re.IGNORECASE,
)

REQUEST_HEAD_RE = re.compile(
    r"\b(?:what\s+(?:is|are|was|were)|which|give|list|show|return|provide|find|name|tell|display|report|select)\b",
    re.IGNORECASE,
)
QUALIFIER_START_RE = re.compile(
    r"\b(?:where|whose|who|with|in|from|for|at|under|within|having|using|filtered by|based on|above|below|higher than|lower than)\b",
    re.IGNORECASE,
)

# Output-role request heads (used for output mapping role & coverage checks; formula path keeps REQUEST_HEAD_RE)
OUTPUT_REQUEST_HEAD_RE = re.compile(
    r"\b(?:"
    r"what\s+(?:is|are|was|were)"
    r"|how\s+(?:many|much)"
    r"|which|who"
    r"|give|list|show|return|provide|find|name|tell|display|report|select|include|state|indicate|identify|get|output|print"
    r")\b",
    re.IGNORECASE,
)
BENIGN_LEADIN_RE = re.compile(
    r"^(?:(?:me|us)\s+)?(?:(?:all|only|just|exact|distinct|unique|the|a|an|its|their|his|her|corresponding|respective)\s+)*$",
    re.IGNORECASE,
)
PURE_COORD_GAP_RE = re.compile(
    r"^\s*(?:,\s*(?:(?:and|&)\s+)?|(?:and|&)\s+)(?:(?:the|a|an|all|distinct|unique|its|their|his|her)\s+)*$",
    re.IGNORECASE,
)
CLAUSE_QUALIFIER_IN_GAP_RE = re.compile(
    r"\b(?:of|for|in|from|with|where|that|which|who|whose|when|at|by|to|on|under|over|into|between|during|after|before|"
    r"has|had|have|is|are|was|were|did|does|do|having|using|based|filtered|located|edited|created|posted|asked|obtained)\b",
    re.IGNORECASE,
)
IMPERATIVE_HEAD_WORDS = frozenset({
    "give", "list", "show", "return", "provide", "find", "name", "tell",
    "display", "report", "select", "include", "state", "indicate", "identify", "get", "output", "print",
})
RELATIVE_HEAD_WORDS = frozenset({"which", "who"})
HEAD_PREFIX_ALLOWED_RE = re.compile(
    r"(?:^|[,;:]\s*|\b(?:and|&|or|please|also|then)\s+)$",
    re.IGNORECASE,
)
EXTRA_COORD_AFTER_RE = re.compile(
    r"^(?:,\s*)?(?:as\s+well\s+as|along\s+with|together\s+with|plus)\s+",
    re.IGNORECASE,
)
# Right-hand boundary required for a matched phrase to be a complete output noun phrase (not a prefix like "team" in "team name")
OUTPUT_RIGHT_BOUNDARY_RE = re.compile(
    r"^(?:"
    r"$"
    r"|[,;:\"'()&]"
    r"|(?:and|or|as\s+well\s+as|along\s+with|together\s+with|plus)\b"
    r"|(?:of|for|in|from|with|without|where|that|which|who|whom|whose|when|at|on|by|to|into|between|during|after|before|"
    r"under|over|above|below|within|across|per|if|having|using|based|filtered|sorted|ordered|ranked|grouped|rounded|"
    r"located|held|born|named|called|is|are|was|were|has|had|have|did|does|do|can|could|will|would|should|must)\b"
    r")",
    re.IGNORECASE,
)
# Non-output modifier clause starters allowed immediately after a comma without indicating a second output item
NON_OUTPUT_AFTER_COMMA_RE = re.compile(
    r"^(?:where|which|who|whom|whose|when|if|in|for|from|with|without|at|on|by|during|between|after|before|"
    r"under|over|sorted|ordered|ranked|grouped|rounded|filtered|based|using|having|please|excluding)\b",
    re.IGNORECASE,
)
PLAIN_WHERE_LEADIN_RE = re.compile(
    r"^where\s+(?:is|are|was|were)\b",
    re.IGNORECASE,
)
PRESENTATION_IMPERATIVE_RE = re.compile(
    r"^(?:(?:please|now|then)\s+)?(?:give|show|list|return|provide|display|report|state|output|print)\b",
    re.IGNORECASE,
)
COORDINATE_FORMAT_RE = re.compile(
    r"(?:(?:me|us)\s+)?(?:(?:the|its|their)\s+)?(?:exact\s+)?(?:(?:location|geographic|GPS)\s+)?coordinates",
    re.IGNORECASE,
)


def _norm_text(text):
    if not isinstance(text, str):
        return ""
    cleaned = (
        text.replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    return re.sub(r"\s+", " ", cleaned).strip()


def _lower_catalog(catalog):
    return {
        table.casefold(): {col.casefold(): kind for col, kind in cols.items()}
        for table, cols in (catalog or {}).items()
    }


def _strip_ident(token):
    token = token.strip().rstrip(".,;:")
    if len(token) >= 2 and token[0] == token[-1] and token[0] in {"'", '"', "`"}:
        token = token[1:-1].strip()
    elif len(token) >= 2 and token[0] == "[" and token[-1] == "]":
        token = token[1:-1].strip()
    return token


def _resolve_rhs_identifier(raw_token, low_cat, all_cols):
    """Verify a candidate column identifier against the read-only catalog."""
    cleaned = _strip_ident(raw_token)
    if not cleaned or any(ch in cleaned for ch in ("(", ")", ";", "=", "/", "*")):
        return None
    low = cleaned.casefold()
    if "." in low:
        table_part, col_part = low.split(".", 1)
        table_part = _strip_ident(table_part)
        col_part = _strip_ident(col_part)
        if table_part in low_cat and col_part in low_cat[table_part]:
            return col_part
        # Allow table alias prefix (e.g. t2.col) only when col exists in catalog
        if col_part in all_cols:
            return col_part
        return None
    if low in all_cols:
        return low
    return None


def _mask_quoted_text(text):
    """Replace interior of quoted literals with spaces (preserving offsets) so quoted '?'/'.' never split sentences."""
    if not text:
        return ""
    masked = re.sub(r'"([^"]*)"', lambda m: '"' + (" " * len(m.group(1))) + '"', text)
    masked = re.sub(
        r"(?<!\w)'([^']*)'(?!\w)",
        lambda m: "'" + (" " * len(m.group(1))) + "'",
        masked,
    )
    return masked


def _split_sentences(masked_text):
    """Split masked text on sentence punctuation while preserving (start, end, text, delim) spans."""
    return [
        (m.start(1), m.end(1), m.group(1), m.group(2) or "")
        for m in re.finditer(r"([^?!.]+)([?!.]*)", masked_text)
        if m.group(1).strip()
    ]


def _find_output_request_heads(sentence):
    """Return valid request head matches in a sentence, excluding relative pronouns and noun-used imperatives."""
    heads = []
    for match in OUTPUT_REQUEST_HEAD_RE.finditer(sentence):
        word = match.group(0).split()[0].casefold()
        before = sentence[: match.start()]
        if word in IMPERATIVE_HEAD_WORDS or word in RELATIVE_HEAD_WORDS:
            if before.strip() and not HEAD_PREFIX_ALLOWED_RE.search(before):
                continue
        heads.append(match)
    return heads


def _has_trailing_coordinated_output(tail):
    """Check whether text immediately after a mapped output phrase coordinates or alternates another output item."""
    if not tail:
        return False
    stripped = tail.lstrip()
    if EXTRA_COORD_AFTER_RE.match(stripped):
        return True
    m_coord = re.match(
        r"^(?:,\s*)?(?:\band\b|\bor\b|&)\s+(?:the\s+|a\s+|an\s+|its\s+|their\s+|his\s+|her\s+)?([a-zA-Z_][\w\s-]{0,40})",
        stripped,
        re.IGNORECASE,
    )
    if m_coord:
        rhs_tail = m_coord.group(1).strip()
        if rhs_tail and not NON_OUTPUT_AFTER_AND_RE.match(rhs_tail):
            return True
    # Bare comma item (e.g. ", age" or ", ID, and age") unless followed by a non-output modifier clause
    if stripped.startswith(","):
        after_comma = stripped[1:].lstrip()
        if after_comma and not NON_OUTPUT_AFTER_COMMA_RE.match(after_comma):
            return True
    return False


def _match_phrase_as_output_slot(sentences, phrase):
    """Locate a phrase only when it occupies a complete requested output noun-phrase slot.

    Excludes filters, JOIN keys, ranking metrics, possessors, and prefixes of larger noun phrases.
    """
    p_norm = _norm_text(phrase).strip("'\"` ")
    if not p_norm:
        return None
    target = re.compile(r"\b" + re.escape(p_norm) + r"\b", re.IGNORECASE)

    for s_idx, (s_start, _s_end, sent, _delim) in enumerate(sentences):
        heads = _find_output_request_heads(sent)
        if not heads:
            continue
        for match in target.finditer(sent):
            # Reject possessor modifiers ("away team's full name") and prefixes of larger noun phrases ("team" in "team name")
            after = sent[match.end() :]
            if re.match(r"^\s*(?:'s\b|'\s)", after, re.IGNORECASE):
                continue
            if not OUTPUT_RIGHT_BOUNDARY_RE.match(after.lstrip()):
                continue

            # Find the nearest preceding request head in this sentence
            preceding = [(h_idx, h) for h_idx, h in enumerate(heads) if h.end() <= match.start()]
            if not preceding:
                continue
            h_idx, head = preceding[-1]
            between = sent[head.end() : match.start()]
            between_clean = between.strip()

            # Case 1: Directly after request head (only benign lead-in tokens)
            if BENIGN_LEADIN_RE.match(between_clean + (" " if between_clean else "")):
                return {
                    "sentence_idx": s_idx,
                    "head_idx": h_idx,
                    "head_end": head.end(),
                    "local_start": match.start(),
                    "local_end": match.end(),
                    "global_start": s_start + match.start(),
                    "coordinated_before": False,
                }

            # Case 2: Coordinated output slot after "and" / "or" / "&" / "," with no intervening qualifier/verb/preposition
            if (
                re.search(r"(?:\band\b|\bor\b|&|,)\s*(?:the\s+|a\s+|an\s+|its\s+|their\s+|his\s+|her\s+)?$", between, re.IGNORECASE)
                and not CLAUSE_QUALIFIER_IN_GAP_RE.search(between)
            ):
                return {
                    "sentence_idx": s_idx,
                    "head_idx": h_idx,
                    "head_end": head.end(),
                    "local_start": match.start(),
                    "local_end": match.end(),
                    "global_start": s_start + match.start(),
                    "coordinated_before": True,
                }

    return None


def _is_plain_where_leadin(sentences, s_idx):
    """Recognize a leading location question followed by a request to present it as coordinates."""
    if s_idx != 0 or len(sentences) != 2:
        return False
    _s0_start, _s0_end, sent0, delim0 = sentences[0]
    _s1_start, _s1_end, sent1, _delim1 = sentences[1]
    if "?" not in delim0:
        return False
    if not PLAIN_WHERE_LEADIN_RE.match(sent0.strip()):
        return False
    if _find_output_request_heads(sent0) or re.search(r"\b(?:and|or)\b", sent0, re.IGNORECASE):
        return False
    formatted_request = sent1.strip()
    presentation = PRESENTATION_IMPERATIVE_RE.match(formatted_request)
    return bool(presentation and COORDINATE_FORMAT_RE.fullmatch(formatted_request[presentation.end():].strip()))


def _requested_output_phrase(question, phrase):
    """Original request-clause check preserved unchanged for the explicit formula path."""
    target = re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE)
    for sentence in re.split(r"[?!.]+", _norm_text(question)):
        for match in target.finditer(sentence):
            prefix = sentence[:match.start()]
            requests = list(REQUEST_HEAD_RE.finditer(prefix))
            if requests and not QUALIFIER_START_RE.search(prefix[requests[0].end():]):
                return True
    return False


def extract_deterministic_constraints(question, evidence_text, catalog):
    """Independently extract verifiable output-column and SUM/COUNT formula constraints from raw text.

    Uses only raw question, raw evidence_text, and read-only catalog metadata.
    Never hardcodes db_id, question_id, or domain column names.
    """
    low_cat = _lower_catalog(catalog)
    all_cols = {col for cols in low_cat.values() for col in cols}
    q_masked = _mask_quoted_text(_norm_text(question))
    sentences = _split_sentences(q_masked)

    output_candidates = []
    formula_constraints = []

    clauses = [c.strip() for c in re.split(r"[;\n]+", evidence_text or "") if c.strip()]
    for clause in clauses:
        # 1. Explicit SUM/COUNT formula (preserves original detection mechanism)
        fm = EXPLICIT_SUM_COUNT_RE.search(clause)
        if fm:
            raw_num = _strip_ident(fm.group("num"))
            raw_den = _strip_ident(fm.group("den"))
            den_distinct = False
            if re.match(r"^distinct\s+", raw_den, re.IGNORECASE):
                den_distinct = True
                raw_den = re.sub(r"^distinct\s+", "", raw_den, flags=re.IGNORECASE).strip()
            num_col = _resolve_rhs_identifier(raw_num, low_cat, all_cols)
            den_col = "*" if raw_den == "*" else _resolve_rhs_identifier(raw_den, low_cat, all_cols)
            lhs = _norm_text(fm.group("lhs") or "").strip("'\"` ")
            if num_col and den_col and lhs and _requested_output_phrase(question, lhs):
                formula_constraints.append({
                    "constraint_kind": "explicit_sum_count_formula",
                    "target_phrase": lhs,
                    "raw_formula": _norm_text(fm.group(0)),
                    "numerator_col": num_col,
                    "denominator_col": den_col,
                    "denominator_distinct": den_distinct,
                    "overrides_default_avg": True,
                    "source": "evidence",
                    "evidence_quote": clause,
                })
            continue

        # 2. Explicit output column mapping ("<phrase> refers to (col1, col2)" or "<phrase> refers to col")
        dm = DEFINITION_CLAUSE_RE.match(clause)
        if not dm:
            continue
        phrase = _norm_text(dm.group("phrase")).strip("'\"` ")
        rhs = dm.group("rhs").strip().rstrip(".")
        if not phrase or not rhs or FILTER_RHS_MARKERS_RE.search(rhs):
            continue

        slot = _match_phrase_as_output_slot(sentences, phrase)
        if slot is None:
            # Auxiliary / filter / JOIN / ranking / possessor phrase: exclude completely
            continue

        tuple_match = re.fullmatch(r"\(\s*([^)]+?)\s*\)", rhs)
        raw_items = [part.strip() for part in tuple_match.group(1).split(",")] if tuple_match else [rhs]
        resolved_cols = []
        valid = True
        for raw_item in raw_items:
            col = _resolve_rhs_identifier(raw_item, low_cat, all_cols)
            if not col:
                valid = False
                break
            resolved_cols.append(col)
        if not valid or not resolved_cols:
            continue

        output_candidates.append({
            "constraint_kind": "explicit_output_mapping",
            "phrase": phrase,
            "expected_columns": resolved_cols,
            "expected_count": len(resolved_cols),
            "exact_count_locked": False,
            "parallel_request_detected": False,
            "source": "evidence",
            "evidence_quote": clause,
            "_slot": slot,
        })

    # Order confirmed output mappings by appearance in question and drop overlapping shorter spans
    output_candidates.sort(key=lambda item: (item["_slot"]["global_start"], -(item["_slot"]["local_end"] - item["_slot"]["local_start"])))
    deduped = []
    for item in output_candidates:
        s = item["_slot"]
        if any(
            d["_slot"]["sentence_idx"] == s["sentence_idx"]
            and not (s["local_end"] <= d["_slot"]["local_start"] or s["local_start"] >= d["_slot"]["local_end"])
            for d in deduped
        ):
            continue
        deduped.append(item)

    # Prove whether the confirmed output mapping(s) cover the ENTIRE requested output of the question
    whole_output_covered = False
    if deduped:
        by_head = {}
        for item in deduped:
            key = (item["_slot"]["sentence_idx"], item["_slot"]["head_idx"])
            by_head.setdefault(key, []).append(item)

        all_heads_covered = True
        for s_idx, (_s_start, _s_end, sent, _delim) in enumerate(sentences):
            heads = _find_output_request_heads(sent)
            if not heads:
                if _is_plain_where_leadin(sentences, s_idx):
                    continue
                # An unclassified sentence can contain an independent output request.
                all_heads_covered = False
                break
            for h_idx, head in enumerate(heads):
                covered_items = by_head.get((s_idx, h_idx))
                if not covered_items:
                    all_heads_covered = False
                    break
                covered_items.sort(key=lambda it: it["_slot"]["local_start"])
                # 1) Gap before first mapped output must be benign lead-in only
                first_gap = sent[head.end() : covered_items[0]["_slot"]["local_start"]].strip()
                if not BENIGN_LEADIN_RE.match(first_gap + (" " if first_gap else "")):
                    all_heads_covered = False
                    break
                # 2) Internal gaps between ordered mappings must be pure coordination only
                for prev_it, next_it in zip(covered_items, covered_items[1:]):
                    mid_gap = sent[prev_it["_slot"]["local_end"] : next_it["_slot"]["local_start"]]
                    if not PURE_COORD_GAP_RE.match(mid_gap):
                        all_heads_covered = False
                        break
                if not all_heads_covered:
                    break
                # 3) Tail after last mapped output (before next head) must not coordinate another output
                tail_end = heads[h_idx + 1].start() if h_idx + 1 < len(heads) else len(sent)
                tail = sent[covered_items[-1]["_slot"]["local_end"] : tail_end]
                if _has_trailing_coordinated_output(tail):
                    all_heads_covered = False
                    break
            if not all_heads_covered:
                break
        whole_output_covered = all_heads_covered

    combined_output_lock = None
    locked_output_columns = []
    output_mappings = []

    for item in deduped:
        clean = {k: v for k, v in item.items() if k != "_slot"}
        clean["parallel_request_detected"] = not whole_output_covered
        if whole_output_covered and len(deduped) == 1:
            clean["exact_count_locked"] = True
        output_mappings.append(clean)

    if whole_output_covered and output_mappings:
        combined_cols = []
        for item in output_mappings:
            combined_cols.extend(item["expected_columns"])
        combined_output_lock = {
            "expected_columns": combined_cols,
            "expected_count": len(combined_cols),
            "phrases": [item["phrase"] for item in output_mappings],
        }
        locked_output_columns = list(dict.fromkeys(combined_cols))

    return {
        "output_mappings": output_mappings,
        "formula_constraints": formula_constraints,
        "locked_output_columns": locked_output_columns,
        "combined_output_lock": combined_output_lock,
    }


def _verify_spans(spans, question, evidence_text, owner_id, diagnostics):
    """Verify verbatim substring grounding for evidence_spans.

    Note: grounding proves citation authenticity only; it never promotes model self-reports
    into hard AST blocks.
    """
    q_norm = _norm_text(question)
    e_norm = _norm_text(evidence_text)
    verified = []
    all_grounded = isinstance(spans, list) and bool(spans)
    for span in spans if isinstance(spans, list) else []:
        if not isinstance(span, dict):
            all_grounded = False
            diagnostics.append({"code": "INVALID_SPAN_SHAPE", "owner_id": owner_id})
            continue
        src = span.get("source")
        quote = span.get("quote")
        if src not in ("question", "evidence") or not isinstance(quote, str) or not quote.strip():
            all_grounded = False
            diagnostics.append({"code": "INVALID_SPAN_SHAPE", "owner_id": owner_id})
            continue
        haystack = q_norm if src == "question" else e_norm
        needle = _norm_text(quote)
        grounded = bool(needle and needle in haystack)
        if not grounded:
            all_grounded = False
            diagnostics.append({
                "code": "UNGROUNDED_SPAN",
                "owner_id": owner_id,
                "source": src,
                "quote": quote[:120],
            })
        verified.append({"source": src, "quote": quote, "grounded": grounded})
    return verified, all_grounded


def validate_n0_intent(raw_content, question, evidence_text, catalog):
    """Validate N0 JSON contract, check verbatim span grounding, and attach independent constraints.

    Returns dict with:
      ok: bool
      intent: normalized intent dict (or None on contract failure)
      issues: list[str] (contract issues if ok is False)
      diagnostics: list[dict] (ungrounded spans, missed explicit formulas/outputs, etc.)
      deterministic_constraints: always populated from raw question + evidence_text + catalog
    """
    det = extract_deterministic_constraints(question, evidence_text, catalog)
    diagnostics = []
    issues = []

    if not isinstance(raw_content, str) or not raw_content.strip():
        return {
            "ok": False,
            "intent": None,
            "issues": ["EMPTY_N0_RESPONSE"],
            "diagnostics": [{"code": "N0_EMPTY_RESPONSE"}],
            "deterministic_constraints": det,
        }

    duplicate_keys = []

    def unique_object(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            duplicate_keys.append(True)
        return obj

    def reject_constant(value):
        raise ValueError(f"Invalid JSON constant: {value}")

    try:
        payload = json.loads(raw_content, object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        return {
            "ok": False,
            "intent": None,
            "issues": ["INVALID_JSON"],
            "diagnostics": [{"code": "N0_INVALID_JSON"}],
            "deterministic_constraints": det,
        }

    if duplicate_keys:
        issues.append("DUPLICATE_JSON_KEY")
    if not isinstance(payload, dict):
        return {
            "ok": False,
            "intent": None,
            "issues": ["ROOT_NOT_OBJECT"],
            "diagnostics": [{"code": "N0_ROOT_NOT_OBJECT"}],
            "deterministic_constraints": det,
        }

    missing = REQUIRED_N0_KEYS - payload.keys()
    extra = payload.keys() - REQUIRED_N0_KEYS - OPTIONAL_N0_KEYS
    if missing:
        issues.append(f"MISSING_KEYS:{','.join(sorted(missing))}")
    if extra:
        issues.append(f"EXTRA_KEYS:{','.join(sorted(extra))}")
    if payload.get("contract_version") != N0_CONTRACT_VERSION:
        issues.append("UNSUPPORTED_CONTRACT_VERSION")
    if payload.get("output_count_policy") not in OUTPUT_COUNT_POLICIES:
        issues.append("INVALID_OUTPUT_COUNT_POLICY")
    for list_key in ("explicit_outputs", "filter_scopes", "explicit_formulas", "interpretations", "pending_ambiguities"):
        if not isinstance(payload.get(list_key), list):
            issues.append(f"INVALID_LIST:{list_key}")
    if not isinstance(payload.get("row_grain"), dict):
        issues.append("INVALID_ROW_GRAIN")

    if issues:
        return {
            "ok": False,
            "intent": None,
            "issues": issues,
            "diagnostics": [{"code": "N0_CONTRACT_INVALID", "issues": issues}],
            "deterministic_constraints": det,
        }

    # Verify interpretations and working_interpretation_id
    interp_ids = []
    cleaned_interps = []
    for idx, interp in enumerate(payload["interpretations"]):
        if not isinstance(interp, dict) or not isinstance(interp.get("interp_id"), str) or not interp["interp_id"].strip():
            issues.append(f"INVALID_INTERP_ITEM:{idx}")
            continue
        iid = interp["interp_id"].strip()
        if iid in interp_ids:
            issues.append(f"DUPLICATE_INTERP_ID:{iid}")
            continue
        interp_ids.append(iid)
        spans, all_ok = _verify_spans(interp.get("supporting_spans", []), question, evidence_text, iid, diagnostics)
        cleaned_interps.append({
            **interp,
            "interp_id": iid,
            "supporting_spans": spans,
            "spans_grounded": all_ok,
        })

    working_id = payload.get("working_interpretation_id")
    if not interp_ids or working_id not in interp_ids:
        issues.append("INVALID_WORKING_INTERPRETATION_ID")

    if issues:
        return {
            "ok": False,
            "intent": None,
            "issues": issues,
            "diagnostics": diagnostics + [{"code": "N0_CONTRACT_INVALID", "issues": issues}],
            "deterministic_constraints": det,
        }

    # Ground spans and downgrade ungrounded items
    req_ids = set()

    def _clean_items(items, prefix):
        out = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                diagnostics.append({"code": "INVALID_ITEM_SKIPPED", "section": prefix, "index": idx})
                continue
            rid = item.get("req_id")
            if not isinstance(rid, str) or not rid.strip():
                rid = f"{prefix}_{idx + 1}"
            rid = rid.strip()
            if rid in req_ids:
                issues.append(f"DUPLICATE_REQ_ID:{rid}")
            req_ids.add(rid)
            conf = item.get("confidence") if item.get("confidence") in CONFIDENCE_LEVELS else "low"
            spans, all_grounded = _verify_spans(item.get("evidence_spans", []), question, evidence_text, rid, diagnostics)
            effective_conf = conf if all_grounded else "low"
            out.append({
                **item,
                "req_id": rid,
                "evidence_spans": spans,
                "spans_grounded": all_grounded,
                "reported_confidence": conf,
                "confidence": effective_conf,
            })
        return out

    row_grain = dict(payload["row_grain"])
    g_id = row_grain.get("req_id") if isinstance(row_grain.get("req_id"), str) and row_grain["req_id"].strip() else "g1"
    req_ids.add(g_id)
    g_spans, g_grounded = _verify_spans(row_grain.get("evidence_spans", []), question, evidence_text, g_id, diagnostics)
    g_conf = row_grain.get("confidence") if row_grain.get("confidence") in CONFIDENCE_LEVELS else "low"
    row_grain.update({
        "req_id": g_id,
        "evidence_spans": g_spans,
        "spans_grounded": g_grounded,
        "reported_confidence": g_conf,
        "confidence": g_conf if g_grounded else "low",
    })

    cleaned_outputs = _clean_items(payload["explicit_outputs"], "out")
    cleaned_filters = _clean_items(payload["filter_scopes"], "flt")
    cleaned_formulas = _clean_items(payload["explicit_formulas"], "frm")

    # Keep a pending hypothesis only when its cross-references exist in this intent.
    cleaned_pending = []
    for idx, amb in enumerate(payload["pending_ambiguities"]):
        if not isinstance(amb, dict):
            issues.append(f"INVALID_PENDING_AMBIGUITY:{idx}")
            continue
        req_refs = amb.get("target_req_ids")
        interp_refs = amb.get("competing_interp_ids")
        if (not isinstance(req_refs, list) or not req_refs
                or not all(isinstance(r, str) and r in req_ids for r in req_refs)
                or not isinstance(interp_refs, list)
                or not all(isinstance(i, str) and i in interp_ids for i in interp_refs)
                or len(set(interp_refs)) < 2):
            issues.append(f"INVALID_PENDING_REFERENCES:{idx}")
            continue
        cleaned_pending.append({
            **amb,
            "amb_id": amb.get("amb_id") or f"amb_{idx + 1}",
            "resolution_policy": "hold_pending",
        })

    if issues:
        return {
            "ok": False, "intent": None, "issues": issues,
            "diagnostics": diagnostics + [{"code": "N0_CONTRACT_INVALID", "issues": issues}],
            "deterministic_constraints": det,
        }

    # Record diagnostics if N0 missed any deterministically verified formula or output mapping
    if det["formula_constraints"] and not cleaned_formulas:
        diagnostics.append({
            "code": "N0_MISSED_EXPLICIT_FORMULA",
            "expected_formulas": [f["raw_formula"] for f in det["formula_constraints"]],
        })
    if det["output_mappings"] and not cleaned_outputs:
        diagnostics.append({
            "code": "N0_MISSED_EXPLICIT_OUTPUT",
            "expected_mappings": [m["expected_columns"] for m in det["output_mappings"]],
        })

    normalized = {
        "contract_version": N0_CONTRACT_VERSION,
        "raw_question": question,
        "raw_evidence": evidence_text or "",
        "row_grain": row_grain,
        "output_count_policy": payload["output_count_policy"],
        "explicit_outputs": cleaned_outputs,
        "filter_scopes": cleaned_filters,
        "explicit_formulas": cleaned_formulas,
        "interpretations": cleaned_interps,
        "working_interpretation_id": working_id,
        "alternative_interpretation_ids": [iid for iid in interp_ids if iid != working_id],
        "pending_ambiguities": cleaned_pending,
        "multi_candidate_hooks": {
            "enabled": False,
            "candidate_interp_ids": list(interp_ids),
            "voting_policy": "never_override_high_confidence_explicit",
        },
        "valid_req_ids": sorted(req_ids),
        "valid_interp_ids": list(interp_ids),
    }

    return {
        "ok": True,
        "intent": normalized,
        "issues": [],
        "diagnostics": diagnostics,
        "deterministic_constraints": det,
    }


def _simple_select_column(sel_expr, root, low_cat):
    """Return (qualified_ref, bare_col_lower) for a simple column projection, or (None, None)."""
    node = sel_expr.unalias() if isinstance(sel_expr, exp.Alias) else sel_expr
    while isinstance(node, exp.Paren):
        node = node.this
    if isinstance(node, exp.Distinct) and len(node.expressions) == 1:
        node = node.expressions[0]
    if isinstance(node, exp.Column):
        resolved = resolve_column(node, root, low_cat)
        if resolved:
            return resolved, resolved.rsplit(".", 1)[-1].casefold()
        if node.name:
            return None, node.name.casefold()
    return None, None


def _expr_column_names(node, root, low_cat):
    names = set()
    for col in node.find_all(exp.Column):
        resolved = resolve_column(col, root, low_cat)
        if resolved:
            names.add(resolved.rsplit(".", 1)[-1].casefold())
        elif col.name:
            names.add(col.name.casefold())
    return names


def _formula_output_index(selects, outputs, constraint, root, catalog):
    """Prefer a unique target label, then a unique reference to the measure."""
    if len(selects) == 1:
        return 0
    target = re.findall(r"[a-z0-9]+", constraint["target_phrase"].casefold())
    labels = []
    for index, selection in enumerate(selects):
        declared = outputs[index] if index < len(outputs) else ""
        if any(re.findall(r"[a-z0-9]+", label.casefold()) == target
               for label in (selection.alias, declared)):
            labels.append(index)
    if labels:
        return labels[0] if len(labels) == 1 else None

    measures = [index for index, selection in enumerate(selects)
                if constraint["numerator_col"] in _expr_column_names(selection, root, catalog)]
    return measures[0] if len(measures) == 1 else None


def inspect_n0_alignment(sql, outputs, n0_constraints, catalog):
    """Independently check SQL against deterministic constraints derived from raw question/evidence.

    - Checks output arity and positional column roles for locked explicit output mappings.
    - Checks explicit SUM/COUNT formula adherence strictly on the bound output item(s).
    - Degrades unsupported AST shapes (e.g. CTE indirection, complex expressions) to 'review'.
    """
    if not n0_constraints:
        return []
    output_mappings = n0_constraints.get("output_mappings") or []
    formula_constraints = n0_constraints.get("formula_constraints") or []
    if not output_mappings and not formula_constraints:
        return []

    low_cat = _lower_catalog(catalog)
    try:
        tree = sqlglot.parse_one(sql, read="sqlite")
        if not isinstance(tree, exp.Query):
            return []
        qualified = qualify(
            tree.copy(),
            dialect="sqlite",
            schema=low_cat,
            expand_stars=False,
            validate_qualify_columns=False,
            allow_partial_qualification=True,
            quote_identifiers=False,
            identify=False,
        )
        scopes = list(traverse_scope(qualified))
        if not scopes:
            return []
    except (ValueError, sqlglot.errors.SqlglotError):
        return []

    root = scopes[-1]
    selects = list(root.expression.selects)
    findings = []

    def flag(code, severity, detail):
        findings.append({"code": code, "severity": severity, "detail": detail})

    # 1. Explicit output column mapping checks
    combined_lock = n0_constraints.get("combined_output_lock")
    if combined_lock is None:
        locked_only = [m for m in output_mappings if m.get("exact_count_locked")]
        if len(locked_only) == 1:
            combined_lock = {
                "expected_columns": locked_only[0]["expected_columns"],
                "expected_count": locked_only[0]["expected_count"],
                "phrases": [locked_only[0]["phrase"]],
            }

    if combined_lock is not None:
        expected_cols = combined_lock["expected_columns"]
        expected_count = combined_lock["expected_count"]
        label = ", ".join(f"'{p}'" for p in combined_lock.get("phrases") or [])
        if len(selects) > expected_count:
            flag(
                "N0_EXTRA_OUTPUT_COLUMN",
                "hard",
                f"Evidence maps {label} to {expected_cols} ({expected_count} column(s)), "
                f"but SQL returns {len(selects)} columns.",
            )
        elif len(selects) < expected_count:
            flag(
                "N0_MISSING_OUTPUT_COLUMN",
                "hard",
                f"Evidence maps {label} to {expected_cols} ({expected_count} column(s)), "
                f"but SQL returns only {len(selects)} columns.",
            )
        else:
            for pos, expected_col in enumerate(expected_cols):
                _, actual_col = _simple_select_column(selects[pos], root, low_cat)
                if actual_col is None:
                    flag(
                        "N0_OUTPUT_AST_UNSUPPORTED",
                        "review",
                        f"Output position {pos} uses a complex expression; cannot statically verify column '{expected_col}'.",
                    )
                elif actual_col != expected_col:
                    flag(
                        "N0_OUTPUT_COLUMN_MISMATCH",
                        "hard",
                        f"Output position {pos} expects column '{expected_col}' (from {label}), "
                        f"but SQL projects '{actual_col}'.",
                    )
    else:
        # Partial output coverage only: never hard-limit arity or positions; emit review if missing.
        projected_simple = {_simple_select_column(sel, root, low_cat)[1] for sel in selects}
        projected_simple.discard(None)
        for mapping in output_mappings:
            missing_cols = [c for c in mapping["expected_columns"] if c not in projected_simple]
            if missing_cols:
                flag(
                    "N0_MAPPED_OUTPUT_NOT_LOCATED",
                    "review",
                    f"Mapped columns {missing_cols} for '{mapping['phrase']}' were not directly located in simple top-level outputs.",
                )

    # 2. Explicit SUM/COUNT formula checks (strictly bound to matching output item(s))
    for fc in formula_constraints:
        target_index = _formula_output_index(selects, outputs or [], fc, root, low_cat)
        if target_index is None:
            flag(
                "N0_FORMULA_AST_UNSUPPORTED",
                "review",
                f"Could not bind explicit formula '{fc['raw_formula']}' to a top-level SELECT item.",
            )
            continue

        idx = target_index
        expr = selects[idx].unalias() if isinstance(selects[idx], exp.Alias) else selects[idx]
        while isinstance(expr, (exp.Paren, exp.Cast)):
            expr = expr.this

        if isinstance(expr, exp.Avg):
            flag(
                "N0_EXPLICIT_FORMULA_AVG_OVERRIDE",
                "hard",
                f"Output position {idx} uses AVG() instead of explicit evidence formula '{fc['raw_formula']}'.",
            )
            continue

        if not isinstance(expr, exp.Div):
            flag(
                "N0_FORMULA_AST_UNSUPPORTED",
                "review",
                f"Output position {idx} has no supported top-level ratio for '{fc['raw_formula']}'.",
            )
            continue

        sums = list(expr.this.find_all(exp.Sum))
        counts = list(expr.expression.find_all(exp.Count))
        if not sums or not counts:
            flag(
                "N0_FORMULA_AST_UNSUPPORTED",
                "review",
                f"Division at output position {idx} does not have direct SUM/COUNT operands for '{fc['raw_formula']}'.",
            )
            continue

        num_cols = _expr_column_names(sums[0], root, low_cat)
        if num_cols and fc["numerator_col"] not in num_cols:
            flag(
                "N0_EXPLICIT_FORMULA_NUMERATOR_MISMATCH",
                "hard",
                f"Explicit formula '{fc['raw_formula']}' expects SUM({fc['numerator_col']}), "
                f"but SQL sums {sorted(num_cols)}.",
            )

        count_arg = counts[0].this
        distinct = isinstance(count_arg, exp.Distinct)
        if distinct != fc["denominator_distinct"]:
            flag("N0_EXPLICIT_FORMULA_DENOMINATOR_MISMATCH", "hard",
                 f"COUNT DISTINCT does not match the explicit denominator of '{fc['raw_formula']}'.")
        if distinct:
            count_arg = count_arg.expressions[0] if count_arg.expressions else None
        if fc["denominator_col"] == "*":
            if count_arg is not None and not isinstance(count_arg, exp.Star):
                den_cols = _expr_column_names(count_arg, root, low_cat)
                flag(
                    "N0_EXPLICIT_FORMULA_DENOMINATOR_MISMATCH",
                    "hard",
                    f"Explicit formula '{fc['raw_formula']}' expects COUNT(*), but SQL counts {sorted(den_cols)}.",
                )
        else:
            if isinstance(count_arg, exp.Star):
                flag(
                    "N0_EXPLICIT_FORMULA_DENOMINATOR_MISMATCH",
                    "hard",
                    f"Explicit formula '{fc['raw_formula']}' expects COUNT({fc['denominator_col']}), but SQL uses COUNT(*).",
                )
            else:
                den_cols = _expr_column_names(count_arg, root, low_cat) if count_arg is not None else set()
                if not den_cols:
                    flag(
                        "N0_FORMULA_AST_UNSUPPORTED",
                        "review",
                        f"Could not resolve COUNT denominator column at output position {idx}.",
                    )
                elif fc["denominator_col"] not in den_cols:
                    flag(
                        "N0_EXPLICIT_FORMULA_DENOMINATOR_MISMATCH",
                        "hard",
                        f"Explicit formula '{fc['raw_formula']}' expects COUNT({fc['denominator_col']}), "
                        f"but SQL counts {sorted(den_cols)}.",
                    )

    return findings
