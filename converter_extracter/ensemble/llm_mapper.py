"""
llm_mapper.py
-------------
Strategy 3: Few-Shot XBRL Mapping with Pre-Filtered Candidates
Solves creative label failures.
Pre-filters 2,422 keys → top 20 before LLM call (98% token reduction).
"""

import json
import re
import hashlib
from typing import Optional
from rapidfuzz import process, fuzz
import spacy
from .ai_client import get_ai_client, get_model_name

client = get_ai_client()

# Load spaCy model once at module level
try:
    _nlp = spacy.load("en_core_web_md")
    _SPACY_AVAILABLE = True
except OSError:
    _nlp = None
    _SPACY_AVAILABLE = False

# ── Few-shot examples (curated from real Singapore SFRS filings) ──────────────
FEW_SHOT_EXAMPLES = """EXAMPLES:
Input: "Cash at Bank" → cash_and_bank_balances
Input: "Cash & Cash Equivalents" → cash_and_cash_equivalents
Input: "Amounts owed by holding company" → amount_due_from_holding_company
Input: "Amounts owed by subsidiaries" → amount_due_from_subsidiaries
Input: "Trade and other receivables" → trade_and_other_receivables
Input: "Net profit for the year" → profit_loss
Input: "Revaluation surplus" → revaluation_reserve
Input: "Retained profits" → retained_earnings
Input: "Share capital" → share_capital
Input: "Property, plant and equipment" → property_plant_and_equipment
Input: "Right-of-use assets" → right_of_use_assets
Input: "Deferred tax liabilities" → deferred_tax_liabilities
Input: "Other payables and accruals" → other_payables_and_accrued_liabilities
Input: "Revenue from contracts with customers" → revenue
Input: "Finance costs" → finance_costs
Input: "Income tax expense" → income_tax_expense
Input: "Depreciation of PPE" → depreciation_of_property_plant_and_equipment
Input: "Amortisation of intangibles" → amortisation_of_intangible_assets"""

MAPPING_PROMPT = f"""{FEW_SHOT_EXAMPLES}

You are an XBRL taxonomy expert for Singapore SFRS standards.
Map the given financial label to the BEST matching XBRL key from the candidate list.

SECTION CONTEXT: {{section}}
(SOFP = Balance Sheet items, SOCI = P&L items, SOCF = Cash Flow items)

CANDIDATE XBRL KEYS (top candidates pre-filtered by similarity):
{{candidate_keys}}

LABEL TO MAP: "{{raw_label}}"

Consider:
- The section context (a "Tax" item in SOFP is likely deferred tax; in SOCI it's income tax expense)
- Common Singapore abbreviations (PPE, ROU, FVTPL, FVTOCI)
- Parenthetical descriptions like "Property, Plant and Equipment (Note 12)"

Respond ONLY in valid JSON:
{{{{
  "best_match_key": "cash_and_bank_balances",
  "confidence": 0.92,
  "reasoning": "Label refers to liquid bank holdings",
  "alternative_key": "cash_and_cash_equivalents",
  "alternative_confidence": 0.78,
  "unmappable": false
}}}}

unmappable: true ONLY if this is clearly not a financial line item (e.g. page number, blank, header text)"""


_mapping_cache: dict = {}


def map_label_to_xbrl(
    raw_label: str,
    all_xbrl_keys: list[str],
    section: str = "SOFP",
    fuzzy_threshold: float = 0.85,
    spacy_threshold: float = 0.80,
    llm_threshold: float = 0.55,
    top_candidates: int = 20,
) -> dict:
    """
    4-layer ensemble mapping: Regex → Fuzzy → spaCy → LLM.

    Args:
        raw_label:        The label text as extracted from PDF
        all_xbrl_keys:    Full list of 2,422 XBRL keys from mapping_config.py
        section:          Section context (SOFP/SOCI/SOCE/SOCF)
        fuzzy_threshold:  Confidence cutoff to skip spaCy layer
        spacy_threshold:  Confidence cutoff to skip LLM layer
        llm_threshold:    Minimum acceptable LLM confidence
        top_candidates:   How many keys to pre-filter before LLM

    Returns:
        {
            "xbrl_key": str,
            "confidence": float,
            "method": "exact" | "fuzzy" | "spacy" | "llm" | "unmappable",
            "alternative_key": str | None,
            "raw_label": str,
        }
    """
    if not raw_label or not raw_label.strip():
        return _unmappable(raw_label, "empty label")

    normalized = _normalize_label(raw_label)

    # ── Layer 1: Exact match ──────────────────────────────────────────────────
    cache_key = hashlib.md5(f"{section}:{normalized}".encode()).hexdigest()
    if cache_key in _mapping_cache:
        return {**_mapping_cache[cache_key], "source": "cache"}

    exact = _exact_match(normalized, all_xbrl_keys)
    if exact:
        result = _make_result(exact, 1.0, "exact", raw_label)
        _mapping_cache[cache_key] = result
        return result

    # ── Layer 2: RapidFuzz (string similarity) ────────────────────────────────
    fuzzy_result = _fuzzy_match(normalized, all_xbrl_keys, top_n=top_candidates)
    best_fuzzy_key, best_fuzzy_score = fuzzy_result[0]
    fuzzy_confidence = best_fuzzy_score / 100.0

    if fuzzy_confidence >= fuzzy_threshold:
        result = _make_result(
            best_fuzzy_key, fuzzy_confidence, "fuzzy", raw_label,
            alt_key=fuzzy_result[1][0] if len(fuzzy_result) > 1 else None,
        )
        _mapping_cache[cache_key] = result
        return result

    # ── Layer 3: spaCy semantic similarity ───────────────────────────────────
    if _SPACY_AVAILABLE:
        spacy_key, spacy_score = _spacy_match(
            normalized, [r[0] for r in fuzzy_result[:10]]  # Only top 10 fuzzy
        )
        # Blend fuzzy + spaCy scores
        blended = (fuzzy_confidence * 0.4) + (spacy_score * 0.6)

        if blended >= spacy_threshold:
            result = _make_result(
                spacy_key, blended, "spacy", raw_label,
                alt_key=best_fuzzy_key,
            )
            _mapping_cache[cache_key] = result
            return result
    else:
        spacy_key, blended = best_fuzzy_key, fuzzy_confidence

    # ── Layer 4: LLM (last resort) ────────────────────────────────────────────
    # Pre-filter to top 20 candidates before sending to LLM
    candidates = [r[0] for r in fuzzy_result[:top_candidates]]

    llm_result = _llm_map(raw_label, normalized, candidates, section)

    if llm_result.get("unmappable"):
        return _unmappable(raw_label, "LLM marked as unmappable")

    llm_confidence = float(llm_result.get("confidence", 0.0))

    if llm_confidence < llm_threshold:
        # Still use best available result, flagged as low confidence
        result = _make_result(
            llm_result.get("best_match_key", best_fuzzy_key),
            llm_confidence,
            "llm_low_confidence",
            raw_label,
            alt_key=llm_result.get("alternative_key"),
            needs_review=True,
        )
    else:
        result = _make_result(
            llm_result["best_match_key"],
            llm_confidence,
            "llm",
            raw_label,
            alt_key=llm_result.get("alternative_key"),
        )

    _mapping_cache[cache_key] = result
    return result


def map_batch(
    items: list[dict],
    all_xbrl_keys: list[str],
    section: str = "SOFP",
) -> list[dict]:
    """
    Map a batch of line items efficiently.
    Groups items by section context to optimize LLM calls.

    Args:
        items:         List of {"raw_label": str, ...} dicts
        all_xbrl_keys: Full XBRL key list
        section:       Default section (can be overridden per item)

    Returns:
        Same list with "xbrl_mapping" added to each item
    """
    results = []
    for item in items:
        item_section = item.get("section", section)
        mapping = map_label_to_xbrl(
            item["raw_label"],
            all_xbrl_keys,
            section=item_section,
        )
        results.append({**item, "xbrl_mapping": mapping})
    return results


def _exact_match(normalized: str, keys: list[str]) -> Optional[str]:
    """Direct lookup after normalization."""
    # Try exact key match
    if normalized in keys:
        return normalized
    # Try with underscores replacing spaces
    underscored = normalized.replace(" ", "_")
    if underscored in keys:
        return underscored
    return None


def _fuzzy_match(
    normalized: str, keys: list[str], top_n: int = 20
) -> list[tuple[str, float]]:
    """
    RapidFuzz pre-filter: 2,422 keys → top N.
    Uses token_sort_ratio for robustness to word order changes.
    """
    results = process.extract(
        normalized,
        keys,
        scorer=fuzz.token_sort_ratio,
        limit=top_n,
    )
    # Returns list of (key, score, index)
    return [(r[0], r[1]) for r in results]


def _spacy_match(label: str, candidate_keys: list[str]) -> tuple[str, float]:
    """
    spaCy semantic similarity against pre-filtered candidates.
    Converts both to vectors and finds cosine similarity.
    """
    if not _nlp or not candidate_keys:
        return candidate_keys[0] if candidate_keys else "", 0.0

    label_doc = _nlp(label)
    best_key = candidate_keys[0]
    best_score = 0.0

    for key in candidate_keys:
        # Convert key format: cash_and_bank_balances → cash and bank balances
        readable_key = key.replace("_", " ")
        key_doc = _nlp(readable_key)

        if label_doc.has_vector and key_doc.has_vector:
            score = label_doc.similarity(key_doc)
            if score > best_score:
                best_score = score
                best_key = key

    return best_key, best_score


def _llm_map(
    raw_label: str,
    normalized: str,
    candidates: list[str],
    section: str,
) -> dict:
    """Raw LLM mapping call with pre-filtered candidates."""
    # Format candidate list with readable versions alongside keys
    candidate_lines = []
    for key in candidates:
        readable = key.replace("_", " ").title()
        candidate_lines.append(f"  - {key}  ({readable})")

    candidate_str = "\n".join(candidate_lines)

    prompt = MAPPING_PROMPT.format(
        section=section,
        candidate_keys=candidate_str,
        raw_label=raw_label,
    )

    try:
        response = client.chat.completions.create(
            model=get_model_name("gpt-4o"),             # Full model for accurate mapping
            temperature=0,
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.choices[0].message.content.strip()
        raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        return json.loads(raw)

    except (json.JSONDecodeError, Exception):
        return {
            "best_match_key": candidates[0] if candidates else "",
            "confidence": 0.0,
            "reasoning": "LLM parse error",
            "unmappable": False,
        }


def _normalize_label(label: str) -> str:
    """Normalize a label for matching."""
    # Lowercase
    label = label.lower().strip()
    # Remove note references: "(Note 8)", "(8)", "Note 8"
    label = re.sub(r"\(?note\s*\d+\)?", "", label, flags=re.I)
    label = re.sub(r"\(\d+\)$", "", label)
    # Normalize dashes
    label = re.sub(r"[–—−‐-]+", " ", label)
    # Normalize ampersands
    label = re.sub(r"\s*&\s*", " and ", label)
    # Remove punctuation except alphanumeric and spaces
    label = re.sub(r"[^\w\s]", " ", label)
    # Collapse whitespace
    label = re.sub(r"\s+", " ", label).strip()
    return label


def _make_result(
    xbrl_key: str,
    confidence: float,
    method: str,
    raw_label: str,
    alt_key: Optional[str] = None,
    needs_review: bool = False,
) -> dict:
    return {
        "xbrl_key": xbrl_key,
        "confidence": round(confidence, 4),
        "method": method,
        "alternative_key": alt_key,
        "raw_label": raw_label,
        "needs_review": needs_review,
    }


def _unmappable(raw_label: str, reason: str) -> dict:
    return {
        "xbrl_key": None,
        "confidence": 0.0,
        "method": "unmappable",
        "alternative_key": None,
        "raw_label": raw_label,
        "needs_review": False,
        "reason": reason,
    }
