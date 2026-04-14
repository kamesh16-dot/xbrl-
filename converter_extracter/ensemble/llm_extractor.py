"""
llm_extractor.py
----------------
Strategy 2: Column-Aware LLM Extraction
Solves Group vs Company column bleeding.
Captures note references for footnote linking.
"""

import json
import re
import hashlib
from typing import Optional
from .ai_client import get_ai_client, get_model_name

client = get_ai_client()

EXTRACTION_PROMPT = """You are extracting structured financial data from a Singapore SFRS financial statement.

CRITICAL RULES:
1. This text may contain TWO sets of columns: "Group"/"Consolidated" AND "Company"/"Separate"
   - Extract BOTH separately
   - If only one column exists, use column key "single"
2. Numbers in parentheses mean NEGATIVE: (500) → -500
3. Numbers with commas are thousands: 1,250,000 → 1250000
4. Ignore: page numbers, headers, footers, currency labels (SGD, $)
5. Missing or blank value → null
6. Capture note reference if present: "Note 8", "(8)", "8." → note_ref: "8"
7. Preserve the RAW label exactly as written — do not clean or normalize it

SECTION TYPE: {section}
YEARS VISIBLE: detect from column headers (e.g. "2024", "2023")

TEXT:
\"\"\"
{text}
\"\"\"

Respond ONLY in valid JSON with no extra text:
{{
  "columns_detected": ["Group", "Company"],
  "years_detected": ["2024", "2023"],
  "currency": "SGD",
  "unit": "thousands",
  "line_items": [
    {{
      "raw_label": "Cash and cash equivalents",
      "indent_level": 0,
      "is_subtotal": false,
      "is_total": false,
      "note_ref": "5",
      "values": {{
        "Group_2024": 1250000,
        "Group_2023": 980000,
        "Company_2024": 870000,
        "Company_2023": 650000
      }}
    }}
  ]
}}

indent_level: 0 = top level, 1 = one indent in, 2 = two indents (sub-item)
is_subtotal: true if label starts with "Sub-total", "Total [category]"
is_total: true if label is "Total Assets", "Total Equity and Liabilities", etc.
unit: "thousands", "millions", "actual" — detect from document header if visible"""


FOOTNOTE_EXTRACTION_PROMPT = """You are extracting footnote/note content from a Singapore financial statement.

The note reference number is: {note_number}

Extract ALL data from this note, including:
- Narrative text (description of accounting policy or event)
- Any sub-tables within the note (e.g. PPE schedule, intangible assets breakdown)
- Carrying amounts, additions, disposals, depreciation

TEXT:
\"\"\"
{text}
\"\"\"

Respond ONLY in valid JSON:
{{
  "note_number": "{note_number}",
  "note_title": "Property, Plant and Equipment",
  "narrative": "Brief description of the note content",
  "has_table": true,
  "sub_tables": [
    {{
      "table_title": "Movement in PPE",
      "columns": ["Cost", "Accumulated Depreciation", "Net Book Value"],
      "rows": [
        {{
          "label": "At 1 January 2024",
          "Cost": 500000,
          "Accumulated Depreciation": -200000,
          "Net Book Value": 300000
        }}
      ]
    }}
  ]
}}"""


_extraction_cache: dict = {}


def extract_line_items(
    text: str,
    section: str = "SOFP",
    use_cache: bool = True,
) -> dict:
    """
    Extract all financial line items from a section of text.

    Args:
        text:      Raw text from a detected financial section
        section:   Section type (SOFP, SOCI, SOCE, SOCF)
        use_cache: Cache results by text hash

    Returns:
        Extraction result dict with columns_detected, years_detected, line_items
    """
    key = hashlib.md5(f"{section}:{text}".encode()).hexdigest()
    if use_cache and key in _extraction_cache:
        return {**_extraction_cache[key], "source": "cache"}

    # Pre-process: clean obvious noise before sending to LLM
    cleaned = _preprocess_text(text)

    result = _call_llm_extract(cleaned, section)
    result["source"] = "llm"

    if use_cache:
        _extraction_cache[key] = result

    return result


def extract_note(
    text: str,
    note_number: str,
    use_cache: bool = True,
) -> dict:
    """
    Extract structured data from a footnote/note section.

    Args:
        text:        Raw text of the note
        note_number: The note number (e.g. "8")

    Returns:
        Structured note data including sub-tables
    """
    key = hashlib.md5(f"note:{note_number}:{text}".encode()).hexdigest()
    if use_cache and key in _extraction_cache:
        return _extraction_cache[key]

    prompt = FOOTNOTE_EXTRACTION_PROMPT.format(
        note_number=note_number,
        text=text[:3000],   # Cap at 3000 chars per note
    )

    try:
        response = client.chat.completions.create(
            model=get_model_name("gpt-4o"),             # Full model for complex note tables
            temperature=0,
            max_tokens=2000,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.choices[0].message.content.strip()
        raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        result = json.loads(raw)

    except (json.JSONDecodeError, Exception):
        result = {
            "note_number": note_number,
            "note_title": "Unknown",
            "narrative": "",
            "has_table": False,
            "sub_tables": [],
        }

    if use_cache:
        _extraction_cache[key] = result

    return result


def build_note_index(
    extracted_items: list[dict],
    note_texts: dict[str, str],
) -> dict[str, dict]:
    """
    Link extracted line items to their note references.

    Args:
        extracted_items: Output from extract_line_items()["line_items"]
        note_texts:      {"8": "full text of note 8", ...}

    Returns:
        {"8": {"note_data": ..., "linked_items": [...]}}
    """
    index = {}

    # Find all unique note refs in line items
    for item in extracted_items:
        ref = item.get("note_ref")
        if ref and ref not in index:
            note_text = note_texts.get(ref, "")
            if note_text:
                index[ref] = {
                    "note_data": extract_note(note_text, ref),
                    "linked_items": [],
                }

    # Link line items to their notes
    for item in extracted_items:
        ref = item.get("note_ref")
        if ref and ref in index:
            index[ref]["linked_items"].append(item["raw_label"])

    return index


def _call_llm_extract(text: str, section: str) -> dict:
    """Raw LLM extraction call."""
    prompt = EXTRACTION_PROMPT.format(section=section, text=text)

    try:
        response = client.chat.completions.create(
            model=get_model_name("gpt-4o"),             # Full model — extraction is precise work
            temperature=0,
            max_tokens=3000,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.choices[0].message.content.strip()
        raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        result = json.loads(raw)

        # Post-process: normalize all numeric values
        for item in result.get("line_items", []):
            for col_key, val in item.get("values", {}).items():
                item["values"][col_key] = _normalize_number(val)

        return result

    except (json.JSONDecodeError, Exception) as e:
        return {
            "columns_detected": [],
            "years_detected": [],
            "currency": "SGD",
            "unit": "thousands",
            "line_items": [],
            "error": str(e),
        }


def _preprocess_text(text: str) -> str:
    """
    Clean text before sending to LLM.
    Removes noise while preserving financial structure.
    """
    # Normalize different dash types to standard hyphen
    text = re.sub(r"[–—−‐]", "-", text)

    # Normalize different quote types
    text = re.sub(r"[''`]", "'", text)
    text = re.sub(r'[""]', '"', text)

    # Remove form-feed characters
    text = text.replace("\f", "\n")

    # Collapse 3+ consecutive newlines to 2
    text = re.sub(r"\n{3,}", "\n\n", text)

    # Remove page number patterns like "Page 12" or "- 12 -"
    text = re.sub(r"(?i)\bpage\s+\d+\b", "", text)
    text = re.sub(r"\s-\s*\d+\s*-\s", " ", text)

    return text.strip()


def _normalize_number(val) -> Optional[float]:
    """
    Normalize a numeric value from LLM output.
    Handles: None, strings, parentheses for negatives.
    """
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        val = val.strip()
        if val in ("-", "", "—", "N/A", "n/a"):
            return None
        # Handle parentheses negatives: (500) → -500
        if val.startswith("(") and val.endswith(")"):
            val = "-" + val[1:-1]
        # Remove commas and currency symbols
        val = re.sub(r"[,$S\u00a0]", "", val)
        try:
            return float(val)
        except ValueError:
            return None
    return None


def split_dual_columns(
    line_items: list[dict],
    group_key: str = "Group",
    company_key: str = "Company",
) -> tuple[list[dict], list[dict]]:
    """
    Split extracted line items into Group and Company datasets.

    Returns:
        (group_items, company_items) — each as flat list of {label, year, value}
    """
    group_items = []
    company_items = []

    for item in line_items:
        label = item["raw_label"]
        values = item.get("values", {})

        for col_year, val in values.items():
            if col_year.startswith(group_key):
                year = col_year.replace(group_key + "_", "")
                group_items.append({
                    "label": label,
                    "year": year,
                    "value": val,
                    "note_ref": item.get("note_ref"),
                    "is_total": item.get("is_total", False),
                    "indent_level": item.get("indent_level", 0),
                })
            elif col_year.startswith(company_key):
                year = col_year.replace(company_key + "_", "")
                company_items.append({
                    "label": label,
                    "year": year,
                    "value": val,
                    "note_ref": item.get("note_ref"),
                    "is_total": item.get("is_total", False),
                    "indent_level": item.get("indent_level", 0),
                })

    return group_items, company_items
