"""
llm_identifier.py
-----------------
Strategy 1: Sliding Window Section Identification
Replaces strict regex with LLM-powered section detection.
Handles non-English headers, compiled reports, draft documents.
"""

import json
import hashlib
import re
from typing import Optional
from .ai_client import get_ai_client, get_model_name

client = get_ai_client()

SECTION_LABELS = [
    "SOFP",           # Statement of Financial Position / Balance Sheet
    "SOCI",           # Statement of Comprehensive Income / P&L
    "SOCE",           # Statement of Changes in Equity
    "SOCF",           # Statement of Cash Flows
    "AUDIT_REPORT",   # Independent Auditor's Report
    "DIRECTORS_STATEMENT",
    "NOTES",          # Notes to Financial Statements
    "COMPILATION_REPORT",
    "UNKNOWN",
]

IDENTIFICATION_PROMPT = """You are a Singapore XBRL financial analyst specializing in SFRS financial statements.

Below is a chunk of text extracted from a financial PDF.
Identify WHAT financial section this text belongs to.

POSSIBLE SECTIONS:
- SOFP: Statement of Financial Position / Balance Sheet / contains Total Assets, Liabilities, Equity
- SOCI: Statement of Comprehensive Income / P&L / contains Revenue, Expenses, Net Profit
- SOCE: Statement of Changes in Equity / Equity movements table
- SOCF: Statement of Cash Flows / Operating/Investing/Financing activities
- AUDIT_REPORT: Independent Auditor's Report / Compilation Report / Review Report
- DIRECTORS_STATEMENT: Directors' Statement / Declaration / Responsibility Statement
- NOTES: Notes to Financial Statements (include note number if visible, e.g. "NOTES:8")
- COMPILATION_REPORT: Compilation or review engagement reports
- UNKNOWN: Cannot determine section

TEXT CHUNK:
\"\"\"
{text_chunk}
\"\"\"

Respond ONLY in valid JSON with no extra text:
{{
  "section": "SOFP",
  "confidence": 0.95,
  "note_number": null,
  "reason": "Contains Total Assets and Shareholders Equity structure",
  "language_detected": "English",
  "report_type": "audited"
}}

report_type options: "audited", "compiled", "draft", "reviewed", "unknown"
note_number: integer if section is NOTES and number is visible, else null"""


_identification_cache: dict = {}


def _cache_key(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()


def identify_section(
    text_chunk: str,
    window_size: int = 500,
    confidence_threshold: float = 0.70,
    retry_with_wider: bool = True,
) -> dict:
    """
    Identify the financial section of a text chunk using LLM.

    Args:
        text_chunk:           Raw text (400–800 chars recommended)
        window_size:          Characters to send in first attempt
        confidence_threshold: If below this, retry with wider window
        retry_with_wider:     Whether to retry with 2× window on low confidence

    Returns:
        {
            "section": str,
            "confidence": float,
            "note_number": int | None,
            "reason": str,
            "language_detected": str,
            "report_type": str,
            "source": "cache" | "regex" | "llm"
        }
    """
    # --- Layer 0: Quick regex pre-check (avoids LLM call for obvious cases) ---
    quick = _quick_regex_identify(text_chunk)
    if quick:
        return {**quick, "source": "regex"}

    # --- Layer 1: Cache check ---
    trimmed = text_chunk[:window_size].strip()
    key = _cache_key(trimmed)
    if key in _identification_cache:
        cached = _identification_cache[key].copy()
        cached["source"] = "cache"
        return cached

    # --- Layer 2: LLM call ---
    result = _call_llm_identify(trimmed)

    # --- Layer 3: Retry with wider window if confidence is low ---
    if retry_with_wider and result["confidence"] < confidence_threshold:
        wider = text_chunk[: window_size * 2].strip()
        wider_key = _cache_key(wider)
        if wider_key in _identification_cache:
            result = _identification_cache[wider_key].copy()
        else:
            result = _call_llm_identify(wider)
            _identification_cache[wider_key] = result

    _identification_cache[key] = result
    result["source"] = "llm"
    return result


def identify_sections_bulk(
    text_chunks: list[dict],
    window_size: int = 500,
) -> list[dict]:
    """
    Identify sections for multiple chunks.
    Batches non-cached items to reduce API calls.

    Args:
        text_chunks: List of {"index": int, "text": str}

    Returns:
        List of {"index": int, "text": str, "section_info": dict}
    """
    results = []
    for chunk in text_chunks:
        section_info = identify_section(
            chunk["text"], window_size=window_size
        )
        results.append({**chunk, "section_info": section_info})
    return results


def _call_llm_identify(text: str) -> dict:
    """Raw LLM call for section identification."""
    prompt = IDENTIFICATION_PROMPT.format(text_chunk=text)

    try:
        response = client.chat.completions.create(
            model=get_model_name("gpt-4o-mini"),          # Cheap model — identification only
            temperature=0,
            max_tokens=200,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.choices[0].message.content.strip()

        # Strip markdown fences if present
        raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        result = json.loads(raw)

        # Validate and fill defaults
        return {
            "section": result.get("section", "UNKNOWN"),
            "confidence": float(result.get("confidence", 0.0)),
            "note_number": result.get("note_number"),
            "reason": result.get("reason", ""),
            "language_detected": result.get("language_detected", "Unknown"),
            "report_type": result.get("report_type", "unknown"),
        }

    except (json.JSONDecodeError, KeyError, ValueError):
        return {
            "section": "UNKNOWN",
            "confidence": 0.0,
            "note_number": None,
            "reason": "LLM parse error",
            "language_detected": "Unknown",
            "report_type": "unknown",
        }


def _quick_regex_identify(text: str) -> Optional[dict]:
    """
    Fast pre-check for obvious section markers.
    Returns result dict if confident match found, else None.
    """
    t = text.lower()

    patterns = [
        (r"independent\s+auditor[s']?\s*report|auditor[s']?\s*report",
         "AUDIT_REPORT", "audited"),
        (r"compilation\s+report|compilation\s+engagement",
         "COMPILATION_REPORT", "compiled"),
        (r"directors[']?\s+statement|directors[']?\s+declaration",
         "DIRECTORS_STATEMENT", "audited"),
        (r"statement\s+of\s+financial\s+position|balance\s+sheet",
         "SOFP", "audited"),
        (r"statement\s+of\s+(comprehensive\s+)?income|profit\s+(or|and)\s+loss",
         "SOCI", "audited"),
        (r"statement\s+of\s+changes\s+in\s+equity",
         "SOCE", "audited"),
        (r"statement\s+of\s+cash\s+flow",
         "SOCF", "audited"),
        (r"notes?\s+to\s+the\s+financial\s+statement",
         "NOTES", "audited"),
    ]

    for pattern, section, report_type in patterns:
        if re.search(pattern, t):
            return {
                "section": section,
                "confidence": 0.95,
                "note_number": None,
                "reason": f"Matched regex pattern: {pattern}",
                "language_detected": "English",
                "report_type": report_type,
            }
    return None


def sliding_window_scan(
    full_text: str,
    window_size: int = 500,
    step_size: int = 400,
    min_confidence: float = 0.65,
) -> list[dict]:
    """
    Scan an entire document using sliding windows.
    Returns a list of detected section boundaries.

    Args:
        full_text:      Full document text
        window_size:    Characters per window
        step_size:      Step between windows (overlap = window_size - step_size)
        min_confidence: Minimum confidence to record a detection

    Returns:
        List of {"position": int, "section_info": dict}
    """
    detections = []
    prev_section = None

    for pos in range(0, len(full_text), step_size):
        chunk = full_text[pos: pos + window_size]
        if len(chunk) < 50:
            break

        result = identify_section(chunk, window_size=window_size)

        # Only record transitions or high-confidence detections
        if (
            result["confidence"] >= min_confidence
            and result["section"] != "UNKNOWN"
            and result["section"] != prev_section
        ):
            detections.append({"position": pos, "section_info": result})
            prev_section = result["section"]

    return detections
