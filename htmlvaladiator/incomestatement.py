import json
import os
import re
import urllib.request

from rapidfuzz import fuzz, process

# -- Configuration --
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "your-key-here")
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
MAX_IS_CHARS = 7000

# Canonical key -> tab_22000000 form base key
# Field Mapping for Income Statement (Nature of Expense)
IS_FIELD_MAP = {
    "revenue": "revenue",
    "other_income": "other_income",
    "employee_benefits_expense": "employee_benefits_expense",
    "depreciation_expense": "depreciation_expense",
    "amortisation_expense": "amortisation_expense",
    "repairs_and_maintenance_expense": "repairs_and_maintenance_expense",
    "sales_and_marketing_expense": "sales_and_marketing_expense",
    "other_expenses": "other_expenses",
    "other_gains_losses": "other_gains",
    "finance_costs": "finance_costs",
    "share_of_results_of_associates": "share_of_profit_of_associates",
    "profit_before_tax": "profit_before_taxation_from_continuing_operations",
    "income_tax": "income_tax_benefit",
    "profit_discontinued": "profit_from_discontinued_operations",
    "total_profit": "total_profit_net_of_taxation_for_the_year",
    "attributable_to_owners": "attributable_to_owners_of_company",
    "attributable_to_nci": "attributable_to_non_controlling_interests",
}

# Semantic phrases for fuzzy + LLM mapping
IS_FIELD_DEFINITIONS = {
    "revenue": "revenue sales turnover",
    "other_income": "other income other operating income",
    "employee_benefits_expense": "employee benefits salaries wages staff cost",
    "depreciation_expense": "depreciation property plant equipment depreciation expense",
    "amortisation_expense": "amortisation intangible amortization",
    "repairs_and_maintenance_expense": "repairs maintenance upkeep",
    "sales_and_marketing_expense": "sales marketing advertising promotion",
    "other_expenses": "other expenses administrative general expenses",
    "other_gains_losses": "other gains losses fair value gain loss",
    "finance_costs": "finance costs interest expense borrowing cost",
    "share_of_results_of_associates": "share of profit associates joint ventures equity method",
    "profit_before_tax": "profit before tax pbt profit before taxation",
    "income_tax": "income tax expense tax benefit",
    "profit_discontinued": "profit loss from discontinued operations net of taxation",
    "total_profit": "total profit loss net of taxation for the year net profit",
    "attributable_to_owners": "attributable to owners equity holders",
    "attributable_to_nci": "non controlling interest minority interest",
}

LEARNED_MAPPINGS = {}


def clean_html(html: str) -> str:
    text = re.sub(r"&nbsp;|&#160;", " ", html)
    text = re.sub(r"<br\s*/?>", "\n", text)
    text = re.sub(r"</tr>|</p>|</div>|</th>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    return "\n".join(lines)


def normalize(label: str) -> str:
    label = label.lower()
    label = re.sub(r"[^a-z ]", " ", label)
    return re.sub(r"\s+", " ", label).strip()


def clean_num(x):
    if not x:
        return 0
    x = x.strip()
    # Handle Various dash/minus variants: -\u2013 (en), \u2014 (em), \u2212 (minus)
    if x in ["", "-", "–", "—", "−", ".", "..", "nil", "Nil"]:
        return 0
    x = x.replace(",", "")
    # Normalize special dashes to standard ASCII minus for float()
    x = x.replace("−", "-").replace("–", "-").replace("—", "-")
    x = re.sub(r"[^\d\.\-\(\)]", "", x)
    if "(" in x and ")" in x:
        x = x.replace("(", "").replace(")", "")
        try:
            return -float(x)
        except Exception:
            return 0
    try:
        return float(x)
    except Exception:
        return 0


def normalize_columns(nums):
    """
    Returns column dict with col_count tracking (mirrors sofp_ai_extractor pattern).
    nums: [raw_v1, raw_v2, raw_v3, raw_v4] — raw strings from regex.
    """
    clean = [clean_num(n) if n else 0 for n in nums]
    has_3 = bool(nums[2])
    has_4 = bool(nums[3])

    if not has_3 and not has_4:
        return {
            "company_current": clean[0],
            "company_previous": clean[1],
            "group_current": 0,
            "group_previous": 0,
            "col_count": 2,
        }
    return {
        "group_current": clean[0],
        "group_previous": clean[1],
        "company_current": clean[2],
        "company_previous": clean[3],
        "col_count": 4,
    }


def extract_income_statement_section(text: str) -> str:
    start_pat = re.compile(
        r'(?ims)^\s*(STATEMENT\s+OF\s+(?:PROFIT(?:\s+OR\s+LOSS)?'
        r'(?:\s+AND\s+OTHER\s+COMPREHENSIVE\s+INCOME)?'
        r'|COMPREHENSIVE\s+INCOME)|INCOME\s+STATEMENT|PROFIT\s+AND\s+LOSS|Consolidated\s+statement\s+of\s+comprehensive\s+income)'
        r'(?:\s*(?:FOR\s+THE\s+(?:FINANCIAL\s+)?YEAR.*))?$'
    )
    
    # Require financial line items (Revenue, Expenses, Profit) AND numbers
    content_check = re.compile(r"(?is)(revenue|expenses|profit|income|cost of sales).{1,1000}?\d")
    note_check = re.compile(r"(?is)Note\s+\d|S\$")

    end_pat = re.compile(
        r"(?im)^.*("
        r"STATEMENT\s+OF\s+FINANCIAL\s+POSITION"
        r"|BALANCE\s+SHEET"
        r"|STATEMENT\s+OF\s+CHANGES\s+IN\s+EQUITY"
        r"|STATEMENT\s+OF\s+CASH\s+FLOWS"
        r"|NOTES\s+TO\s+THE\s+FINANCIAL"
        r").*$"
    )

    matches = list(start_pat.finditer(text))
    if not matches:
        return text[:MAX_IS_CHARS]

    best_section = ""
    for match in matches:
        start_pos = match.start()
        probe = text[start_pos: start_pos + 3000]
        
        # Check if probe contains typical IS content
        if not content_check.search(probe):
            continue
            
        end_match = end_pat.search(text, start_pos + 100)
        end_pos = end_match.start() if end_match else len(text)
        
        section = text[start_pos:end_pos]
        
        # If section is too short (< 500 chars), it's likely just a TOC line or audit mention
        if len(section) < 500:
            # print(f"[DEBUG] Skipping short section at {start_pos} (len={len(section)})")
            continue
            
        # If it looks like a real table (contains 'Note' or currency symbols)
        if note_check.search(section):
            # print(f"[DEBUG] Found real-looking section at {start_pos} (len={len(section)})")
            best_section = section
            break
            
        # Fallback to the first decent sized section if we find nothing better
        if not best_section:
            best_section = section

    if not best_section:
        best_section = text[matches[0].start():] # Last resort

    if len(best_section) > MAX_IS_CHARS:
        best_section = best_section[:MAX_IS_CHARS]
    return best_section


# Header words to ignore (labels that indicate a non-data row)
_IS_HEADER_WORDS = {"note", "notes", "as at", "schedule", "page", "year ended", "period ended"}
_IS_YEAR_VALUES  = {"2022", "2023", "2024", "2025", "2026"}


def is_header_row(label: str, raw_nums: list) -> bool:
    """Returns True if this row is a header/boilerplate that should be skipped."""
    l = label.lower().strip()
    if l in _IS_HEADER_WORDS:
        return True
    if re.match(r'^\d{4}$', label.strip()):
        return True
    # If numeric values match years, it's a header row
    for n in raw_nums:
        if n and n.strip() in _IS_YEAR_VALUES:
            return True
    return False


def structure_rows(text: str):
    rows = []
    # HYBRID REGEX: allow \s+ for label->note->company but restrict group columns to
    # same line ([ \t]+) to prevent cross-line contamination (e.g. total rows spill-over).
    pattern = re.compile(
        r"(.+?)\s+"                                    # label
        r"(?:\d+\s+)?"                                 # optional note number
        r"([\(\-\u2212]?\d[\d,]*\.?\d*\)?|[\-\u2013\u2014\u2212])\s+"    # company current
        r"([\(\-\u2212]?\d[\d,]*\.?\d*\)?|[\-\u2013\u2014\u2212])"        # company previous
        r"(?:\s+([\(\-\u2212]?\d[\d,]*\.?\d*\)?|[\-\u2013\u2014\u2212]))?"  # optional group current
        r"(?:\s+([\(\-\u2212]?\d[\d,]*\.?\d*\)?|[\-\u2013\u2014\u2212]))?"  # optional group previous
    )

    for match in pattern.finditer(text):
        label = match.group(1).strip()
        label = re.sub(r"\s{2,}", " ", label)
        label = re.sub(r"[^A-Za-z &/()\-]", "", label).strip()

        raw_nums = [match.group(2), match.group(3), match.group(4), match.group(5)]

        # print(f"[ROW RAW] {label} | {raw_nums[0]} | {raw_nums[1]} | {raw_nums[2]} | {raw_nums[3]}")

        # Skip header / boilerplate rows
        if is_header_row(label, raw_nums):
            # print(f"--- Skipping Header Row: {label} ---")
            continue

        if not label:
            continue

        rows.append({"label": label, **normalize_columns(raw_nums)})
    return rows


def fuzzy_map_is(label: str):
    best = process.extractOne(label, IS_FIELD_DEFINITIONS.values(), scorer=fuzz.WRatio)
    if not best:
        return None
    match, score, _ = best
    if score > 72:
        for key, value in IS_FIELD_DEFINITIONS.items():
            if value == match:
                return key
    return None


def chatgpt_map(label: str, nature: str = "company") -> str | None:
    """Fallback: ask GPT-4o to map an income statement label to an IS_FIELD_DEFINITIONS key."""
    if not OPENAI_API_KEY:
        return None
    prompt = f"""
You are a financial accounting expert.
Map the following label from an Income Statement (Statement of Profit or Loss) to the most appropriate key.

Context:
- Reporting Nature: {nature.upper()}
- Label to Map: "{label}"

Instructions:
1. Choose exactly one key from the list below.
2. If the label represents a TOTAL line (e.g. "Net Profit"), choose the closest total key.
3. If the label is NOT a financial line item or is boilerplate, return "NONE".
4. Return ONLY the key. No explanation.

Available Keys:
{list(IS_FIELD_DEFINITIONS.keys())}
"""
    payload = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {OPENAI_API_KEY}",
    }
    try:
        req = urllib.request.Request(
            OPENAI_URL,
            data=json.dumps(payload).encode(),
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = json.loads(response.read().decode())
        content = (
            raw.get("choices", [{}])[0].get("message", {}).get("content", "")
        ).strip()
        content = content.replace("`", "").strip().lower()
        return content if content in IS_FIELD_DEFINITIONS else None
    except Exception as e:
        print(f"ChatGPT IS mapping error: {e}")
        return None


def auto_map(label: str, nature: str = "company") -> str | None:
    """Resolve: learned cache -> rapidfuzz -> ChatGPT fallback."""
    norm = normalize(label)
    if norm in LEARNED_MAPPINGS:
        return LEARNED_MAPPINGS[norm]

    key = fuzzy_map_is(norm)
    if key:
        LEARNED_MAPPINGS[norm] = key
        return key

    key = chatgpt_map(norm, nature=nature)
    if key:
        LEARNED_MAPPINGS[norm] = key
        return key

    return None


def _put_row(results: dict, base: str, row: dict, label: str):
    # Summation logic for multi-line items mapping to the same field
    results[f"{base}_company_current"] = results.get(f"{base}_company_current", 0) + row["company_current"]
    results[f"{base}_company_prev"]    = results.get(f"{base}_company_prev", 0) + row["company_previous"]
    results[f"{base}_group_current"]   = results.get(f"{base}_group_current", 0) + row["group_current"]
    results[f"{base}_group_prev"]     = results.get(f"{base}_group_prev", 0) + row["group_previous"]
    
    # Combined label tracking
    label_key = f"{base}_company_label"
    if label_key in results:
        if label not in results[label_key]:
             results[label_key] = f"{results[label_key]} + {label}"
    else:
        results[label_key] = label


def extract_income_statement_ai_data(xhtml_path: str, nature_hint: str = "company") -> dict:
    """
    AI-style extraction for tab_22000000 (Income statement, by nature of expense).
    Returns flat keys matching form/db field_key names.
    """
    try:
        with open(xhtml_path, encoding="utf-8", errors="ignore") as f:
            html = f.read()

        text = clean_html(html)
        section = extract_income_statement_section(text)
        rows = structure_rows(section)

        # --- AUTO-DETECT NATURE (Consolidated vs Company) ---
        max_cols = max((r.get("col_count", 0) for r in rows), default=0)
        detected_nature = "consolidated" if max_cols == 4 else "company"
        # print(f"--- IS Detected Nature: {detected_nature.upper()} (Max columns found: {max_cols}) ---")

        results = {}
        results["Nature of financial statements"] = detected_nature

        for row in rows:
            # print(f"\n🔍 IS Label: {row['label']}")
            key = auto_map(row["label"], nature=detected_nature)
            if not key or key not in IS_FIELD_MAP:
                continue
            _put_row(results, IS_FIELD_MAP[key], row, row["label"])

        # Optional note placeholders for consistent tab structure
        for base in IS_FIELD_MAP.values():
            results.setdefault(f"{base}_note", "")

        return results
    except Exception as err:
        print(f"Error in extract_income_statement_ai_data: {err}")
        return {}


if __name__ == "__main__":
    import sys
    file = (
        sys.argv[1]
        if len(sys.argv) > 1
        else r"C:\Users\DELL\Documents\SG_Xberra\FIntag-pdf-to-xhtml\fintagapp\XHTML\Univar_Solutions_Singapore_Pte__Ltd__and_its_Subsidiary___31Dec2022.xhtml"
    )

    print("\n=== INCOME STATEMENT AI EXTRACTOR ===\n")

    if os.path.exists(file):
        output = extract_income_statement_ai_data(file)
        print("\n=== RESULT ===\n")
        for key, value in output.items():
            if not key.endswith("_note"):
                print(f"{key}: {value}")
    else:
        print(f"File not found: {file}")