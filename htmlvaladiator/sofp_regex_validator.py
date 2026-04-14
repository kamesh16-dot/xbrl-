import re
import sys
import os
import csv
import json
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime

# ── ANSI colours ─────────────────────────────────────────────────────────
GREEN  = "\033[92m"
RED    = "\033[91m"
YELLOW = "\033[93m"
CYAN   = "\033[96m"
BOLD   = "\033[1m"
DIM    = "\033[2m"
RESET  = "\033[0m"

# ── LLM config ────────────────────────────────────────────────────────────
LLM_URL   = "http://192.168.1.7:5000/v1/chat/completions"
LLM_MODEL = "qwen2.5:7b"

# =========================================================================
#  SOFP FIELD SCHEMA
#  (section_key, field_key, field_label)
#  section_key  is used to group lines in the report (matches old regex groups)
#  field_key    is the snake_case key the LLM is asked to return in JSON
#  field_label  is the human-readable name shown in the report
# =========================================================================

SOFP_SCHEMA = [
    # ── CURRENT ASSETS ──────────────────────────────────────────────────
    ("Current Assets", "cash_and_bank_balances",
     "Cash and bank balances"),

    ("Current Assets", "trade_and_other_receivables_ca",
     "Trade and other receivables (incl. contract assets)"),

    ("Current Assets", "fin_assets_lease_rcv_ca",
     "Financial assets – lease receivables"),

    ("Current Assets", "fin_assets_derivatives_ca",
     "Financial assets – derivatives"),

    ("Current Assets", "fin_assets_fvtpl_ca",
     "Financial assets – at fair value through P&L"),

    ("Current Assets", "other_financial_assets_ca",
     "Other financial assets / Other assets (Current)"),

    ("Current Assets", "inventories_dev_properties",
     "Inventories – development properties"),

    ("Current Assets", "inventories_others",
     "Inventories – others"),

    ("Current Assets", "other_non_financial_assets_ca",
     "Other non-financial assets / Other assets (Current)"),

    ("Current Assets", "nca_held_for_sale",
     "Non-current assets / disposal groups held for sale"),

    ("Current Assets", "total_current_assets",
     "Total current assets"),

    # ── NON-CURRENT ASSETS ──────────────────────────────────────────────
    ("Non-Current Assets", "trade_and_other_receivables_nca",
     "Trade and other receivables (incl. contract assets & restricted cash)"),

    ("Non-Current Assets", "fin_assets_lease_rcv_nca",
     "Financial assets – lease receivables"),

    ("Non-Current Assets", "fin_assets_derivatives_nca",
     "Financial assets – derivatives"),

    ("Non-Current Assets", "fin_assets_fvtpl_nca",
     "Financial assets – at fair value through P&L"),

    ("Non-Current Assets", "other_financial_assets_nca",
     "Other financial assets / Other assets (Non-current)"),

    ("Non-Current Assets", "property_plant_equipment",
     "Property, plant and equipment"),

    ("Non-Current Assets", "right_of_use_assets",
     "Right-of-use assets"),

    ("Non-Current Assets", "investment_properties",
     "Investment properties"),

    ("Non-Current Assets", "goodwill",
     "Goodwill"),

    ("Non-Current Assets", "intangible_assets",
     "Intangible assets (excluding goodwill)"),

    ("Non-Current Assets", "investments_subsidiaries",
     "Investments in subsidiaries / JVs / associates"),

    ("Non-Current Assets", "deferred_tax_assets",
     "Deferred tax assets"),

    ("Non-Current Assets", "other_non_financial_assets_nca",
     "Other non-financial assets / Other assets (Non-current)"),

    ("Non-Current Assets", "total_non_current_assets",
     "Total non-current assets"),

    ("Non-Current Assets", "total_assets",
     "Total assets"),

    # ── CURRENT LIABILITIES ─────────────────────────────────────────────
    ("Current Liabilities", "trade_and_other_payables_cl",
     "Trade and other payables (including Contract liabilities and Other payables)"),

    ("Current Liabilities", "loans_and_borrowings_cl",
     "Loans and borrowings"),

    ("Current Liabilities", "fin_liab_derivatives_fvtpl_cl",
     "Financial liabilities – derivatives and FVTPL"),

    ("Current Liabilities", "fin_liab_lease_liabilities_cl",
     "Financial liabilities – lease liabilities / Lease liabilities (Current)"),

    ("Current Liabilities", "other_financial_liabilities_cl",
     "Other financial liabilities"),

    ("Current Liabilities", "income_tax_liabilities",
     "Income tax liabilities"),

    ("Current Liabilities", "provisions_cl",
     "Provisions (excl. income tax liabilities)"),

    ("Current Liabilities", "other_non_fin_liabilities_cl",
     "Other non-financial liabilities"),

    ("Current Liabilities", "liabilities_disposal_groups",
     "Liabilities in disposal groups held for sale"),

    ("Current Liabilities", "total_current_liabilities",
     "Total current liabilities"),

    # ── NON-CURRENT LIABILITIES ─────────────────────────────────────────
    ("Non-Current Liabilities", "trade_and_other_payables_ncl",
     "Trade and other payables (including Other payables and Contract liabilities)"),

    ("Non-Current Liabilities", "loans_and_borrowings_ncl",
     "Loans and borrowings"),

    ("Non-Current Liabilities", "fin_liab_derivatives_fvtpl_ncl",
     "Financial liabilities – derivatives and FVTPL"),

    ("Non-Current Liabilities", "fin_liab_lease_liabilities_ncl",
     "Financial liabilities – lease liabilities / Lease liabilities (Non-current)"),

    ("Non-Current Liabilities", "other_financial_liabilities_ncl",
     "Other financial liabilities"),

    ("Non-Current Liabilities", "deferred_tax_liabilities",
     "Deferred tax liabilities"),

    ("Non-Current Liabilities", "provisions_ncl",
     "Provisions (excl. income tax liabilities)"),

    ("Non-Current Liabilities", "other_non_fin_liabilities_ncl",
     "Other non-financial liabilities"),

    ("Non-Current Liabilities", "total_non_current_liabilities",
     "Total non-current liabilities"),

    # ── EQUITY ──────────────────────────────────────────────────────────
    ("Equity", "share_capital",
     "Share capital"),

    ("Equity", "retained_earnings",
     "Retained earnings / (accumulated losses)"),

    ("Equity", "other_reserves",
     "Other reserves"),

    ("Equity", "non_controlling_interests",
     "Non-controlling interests"),

    ("Equity", "total_equity",
     "Total equity"),

    ("Equity", "total_equity_and_liabilities",
     "Total equity and liabilities"),
]

# =========================================================================
#  TEXT EXTRACTION  (mirrors extract_data.py → clean_html)
# =========================================================================

def clean_html(html_content: str) -> str:
    text = re.sub(r'&amp;',  '&',  html_content)
    text = re.sub(r'&nbsp;', ' ',  text)
    text = re.sub(r'&#160;', ' ',  text)
    text = re.sub(r'&#39;|&#x27;', "'", text)
    text = re.sub(r'(<br\s*/?>|</div>|</p>|</tr>|</th>)',
                  '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'[\u2011\u002d\u2013\u2014\u2212\uFFFD]', '-', text)
    text = re.sub(r'[ \t]+', ' ', text)
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    return '\n'.join(lines)


def load_xhtml(path: str) -> str:
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        raw = f.read()
    return clean_html(raw)


# =========================================================================
#  BALANCE SHEET SECTION EXTRACTOR
#  Skips the TOC entry and grabs the real section body
# =========================================================================

def extract_sofp_section(text: str) -> str:
    """
    Strategy:
      1. Find ALL occurrences of BALANCE SHEET / SOFP headings.
      2. TOC entries sit right next to another TOC entry (tiny gap).
         The real section is followed by 'ASSETS' / 'Current assets'
         within ~2500 chars.
      3. From the real start, the next statement heading marks the end.
    """
    heading_pat = re.compile(
        r'(?im)^.{0,80}?(?:BALANCE\s+SHEET|STATEMENT\s+OF\s+FINANCIAL\s+POSITION).{0,80}?$'
    )
    content_sentinel = re.compile(
        r'(?i)(?:^\s*ASSETS\s*$|current\s+assets?|'
        r'non[\-\s]current\s+assets?|total\s+assets)',
        re.MULTILINE
    )
    end_pat = re.compile(
        r'(?im)^.{0,80}?(?:STATEMENT\s+OF\s+CHANGES\s+IN\s+EQUITY'
        r'|STATEMENT\s+OF\s+CASH\s+FLOWS'
        r'|NOTES\s+TO\s+THE\s+FINANCIAL).{0,80}?$'
    )

    all_matches = list(heading_pat.finditer(text))
    if not all_matches:
        print(f"{YELLOW}  ⚠  Could not find Balance Sheet heading – using full text.{RESET}")
        return text

    LOOKAHEAD = 2500
    start_pos = None
    for m in all_matches:
        probe = text[m.start(): m.start() + LOOKAHEAD]
        if content_sentinel.search(probe):
            start_pos = m.start()
            break

    if start_pos is None:
        start_pos = all_matches[-1].start()
        print(f"{YELLOW}  ⚠  Content sentinel not found; using last heading.{RESET}")

    end_match = end_pat.search(text, start_pos + 10)
    end_pos = end_match.start() if end_match else len(text)

    # If end is too close, keep scanning
    while end_pos - start_pos < 200:
        end_match = end_pat.search(text, end_pos + 1)
        end_pos = end_match.start() if end_match else len(text)
        if not end_match:
            break

    section = text[start_pos:end_pos]
    print(f"{DIM}  Balance Sheet section: chars {start_pos}–{end_pos} "
          f"({len(section)} chars){RESET}")
    return section


# =========================================================================
#  BUILD SYSTEM PROMPT WITH SOFP FIELD NAMES
# =========================================================================

def _build_system_prompt() -> str:
    """
    Builds a system prompt that includes every SOFP field key and label,
    so the LLM can return values keyed exactly by our variable names.
    """
    lines = [
        "You are a financial data extraction assistant for Singapore XBRL filings.",
        "You will receive plain-text content of a Balance Sheet.",
        "",
        "Your task: extract the numeric value(s) for each of the field keys listed below.",
        "Rules:",
        "  - Values in parentheses like (123,456) are negative → return as -123456.",
        "  - A dash '-' or nil/zero/blank means the field is zero → return 0 (not null).",
        "  - Strip all commas from numbers: 1,234,567 → 1234567.",
        "  - If a field is explicitly mentioned with a dash or zero, return 0.",
        "  - If a field is NOT present at all in the text, return null for its values.",
        "  - The balance sheet has 2 columns (Current Year | Previous Year). Return a list of 2 values.",
        "  - Return ONLY valid JSON — no markdown, no explanation, no extra text.",
        "",
        "Output format (strict JSON):",
        "{",
        '  "company": "<company name or empty string>",',
        '  "period_columns": ["2025", "2024"],',
        '  "fields": {',
        '    "<field_key>": [<value_col1_or_0_or_null>, <value_col2_or_0_or_null>],',
        "    ...",
        "  }",
        "}",
        "",
        "Field keys to extract (key: exact label or typical synonym):",
    ]
    for (_, key, label) in SOFP_SCHEMA:
        lines.append(f"  {key}: {label}")

    # Add specific rules to ensure the LLM sums multiple lines if they map to the same field
    lines.extend([
        "",
        "Rules for Extraction:",
        "  1. Summation Rule: If the text contains multiple separate line items that belong to the same field key (e.g. 'Trade and other payables' AND 'Contract liabilities' BOTH under Current liabilities), you MUST SUM their values and return the total for that key.",
        "  2. Dash as Zero Rule: A dash '-' or '–' or '—' MUST be treated as 0. Return 0 for these columns. Example: '9,000 -' -> [9000, 0].",
        "  3. Context Rule: Carefully distinguish between 'Current' and 'Non-current' sections. Do NOT use a value from one section for a field in another section unless it is explicitly repeated there.",
        "  4. No Nulls: Return 0 instead of null if the line item is explicitly mentioned with a dash or nil value.",
        "  5. Verification: Total Assets must equal Total Equity + Total Liabilities. Ensure your extracted totals make sense."
    ])

    return "\n".join(lines)


SYSTEM_PROMPT = _build_system_prompt()


# =========================================================================
#  LLM CALL
# =========================================================================

def call_llm(sofp_text: str) -> dict | None:
    """
    Sends balance-sheet plain text to qwen2.5:7b via Ollama OpenAI-compat API.
    Returns the parsed JSON dict or None on failure.
    """
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",
             "content": f"Here is the Balance Sheet text:\n\n{sofp_text}"}
        ],
        "temperature": 0,
        "stream": False,
    }

    body = json.dumps(payload).encode("utf-8")
    req  = urllib.request.Request(
        LLM_URL,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        print(f"  {DIM}Calling LLM ({LLM_MODEL}) at {LLM_URL} …{RESET}")
        with urllib.request.urlopen(req, timeout=600) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body_msg = e.read().decode("utf-8", errors="replace")[:300]
        print(f"{RED}  ✗  HTTP {e.code} from Ollama: {body_msg}{RESET}")
        print(f"{YELLOW}  Make sure '{LLM_MODEL}' is pulled: ollama pull {LLM_MODEL}{RESET}")
        return None
    except urllib.error.URLError as e:
        print(f"{RED}  ✗  LLM request failed: {e}{RESET}")
        print(f"{YELLOW}  Make sure Ollama is running at {LLM_URL}{RESET}")
        return None

    # Parse outer envelope
    try:
        outer   = json.loads(raw)
        content = outer["choices"][0]["message"]["content"]
    except (KeyError, IndexError, json.JSONDecodeError) as e:
        print(f"{RED}  ✗  Could not parse LLM envelope: {e}{RESET}")
        print(f"{DIM}  Raw (first 400): {raw[:400]}{RESET}")
        return None

    # Strip markdown fences if present
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r'^```[a-zA-Z]*\n?', '', content)
        content = re.sub(r'\n?```$', '', content.strip())

    # Remove <think>...</think> blocks (some reasoning models emit these)
    content = re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()

    try:
        return json.loads(content)
    except json.JSONDecodeError as e:
        print(f"{RED}  ✗  LLM returned invalid JSON: {e}{RESET}")
        print(f"{DIM}  Content (first 800):\n{content[:800]}{RESET}")
        return None


# =========================================================================
#  MAP LLM RESULT → list of result dicts (one per SOFP field)
# =========================================================================

def map_to_results(llm_data: dict) -> list:
    """
    For every entry in SOFP_SCHEMA, look up the field_key in llm_data['fields']
    and build a result dict compatible with print_report / export_csv.
    """
    fields_map = llm_data.get("fields", {})
    cols = llm_data.get("period_columns", [])

    def fmt(vals):
        if not vals:
            return ""
        parts = []
        for v in vals:
            if v is None:
                parts.append("")
            elif isinstance(v, float) and v == int(v):
                parts.append(str(int(v)))
            else:
                parts.append(str(v))
        return " | ".join(p for p in parts if p != "")

    results = []
    for (group, key, label) in SOFP_SCHEMA:
        raw_vals = fields_map.get(key)          # list or None
        if raw_vals and any(v is not None for v in raw_vals):
            status    = "MAPPED"
            extracted = fmt(raw_vals)
        else:
            status    = "NOT MAPPED"
            extracted = ""

        results.append({
            "group"             : group,
            "field"             : label,
            "field_key"         : key,
            "section"           : group.upper().replace(" ", "_"),
            "section_available" : True,
            "status"            : status,
            "note"              : "",
            "extracted_values"  : extracted,
            "matched_text"      : "",
        })

    return results


# =========================================================================
#  VALIDATE ONE FILE
# =========================================================================

def validate_file(xhtml_path: str):
    text      = load_xhtml(xhtml_path)
    sofp_text = extract_sofp_section(text)
    llm_data  = call_llm(sofp_text)
    if llm_data is None:
        return [], {}
    results = map_to_results(llm_data)
    return results, llm_data


# =========================================================================
#  PRINT REPORT
# =========================================================================

def print_report(file_path: str, results: list, llm_data: dict):
    fname   = Path(file_path).name
    cols    = llm_data.get("period_columns", [])
    company = llm_data.get("company", "")

    print(f"\n{BOLD}{'='*72}{RESET}")
    print(f"{BOLD}{CYAN}  SOFP LLM Extraction Report{RESET}")
    print(f"  File    : {YELLOW}{fname}{RESET}")
    if company:
        print(f"  Company : {company}")
    if cols:
        print(f"  Columns : {', '.join(str(c) for c in cols)}")
    print(f"  Model   : {LLM_MODEL}")
    print(f"  Run     : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{BOLD}{'='*72}{RESET}")

    current_group = None
    mapped_total = 0
    not_mapped_total = 0

    for r in results:
        if r["group"] != current_group:
            current_group = r["group"]
            print(f"\n  {BOLD}{CYAN}--- {current_group} ---{RESET}")

        if r["status"] == "MAPPED":
            mapped_total += 1
            icon  = f"{GREEN}[OK] MAPPED   {RESET}"
            key_  = f"{DIM}({r['field_key']}){RESET}"
            extra = f"{DIM}  values=[{r['extracted_values']}]{RESET}"
        else:
            not_mapped_total += 1
            icon  = f"{RED}[!!] NOT MAPPED{RESET}"
            key_  = f"{DIM}({r['field_key']}){RESET}"
            extra = ""

        print(f"    {icon}  {r['field']}  {key_}{extra}")

    total = mapped_total + not_mapped_total
    pct   = mapped_total / total * 100 if total else 0
    print(f"\n{BOLD}{'='*72}{RESET}")
    print(f"  {BOLD}Summary:{RESET}  "
          f"{GREEN}{mapped_total} mapped{RESET}  |  "
          f"{RED}{not_mapped_total} not mapped{RESET}  |  "
          f"Total {total}  |  Coverage {pct:.1f}%")
    print(f"{BOLD}{'='*72}{RESET}\n")


# =========================================================================
#  CSV EXPORT
# =========================================================================

def export_csv(file_path: str, results: list) -> str:
    out_path = str(Path(file_path).stem) + "_sofp_llm.csv"
    fieldnames = [
        "group", "field", "field_key", "section",
        "section_available", "status", "extracted_values"
    ]
    with open(out_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)
    print(f"  {GREEN}CSV saved → {out_path}{RESET}")
    return out_path


def export_json(file_path: str, llm_data: dict) -> str:
    out_path = str(Path(file_path).stem) + "_sofp_llm_raw.json"
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(llm_data, f, indent=2, ensure_ascii=False)
    print(f"  {GREEN}Raw LLM JSON → {out_path}{RESET}\n")
    return out_path


# =========================================================================
#  ENTRY POINT
# =========================================================================

def main():
    paths = sys.argv[1:]

    if not paths:
        script_dir = Path(__file__).parent
        defaults   = [str(script_dir / "Ascend_Medical_Pte_Ltd_FY25_FS_(Amended).xhtml")]
        paths      = [p for p in defaults if os.path.exists(p)]

    if not paths:
        print(f"{RED}Usage: py sofp_regex_validator.py <file.xhtml> "
              f"[file2.xhtml ...]{RESET}")
        sys.exit(1)

    for fp in paths:
        if not os.path.exists(fp):
            print(f"{RED}File not found: {fp}{RESET}")
            continue
        print(f"\n{BOLD}Processing: {fp}{RESET}")
        results, llm_data = validate_file(fp)
        if not results:
            print(f"{RED}  No results – LLM call failed or returned empty.{RESET}")
            continue
        print_report(fp, results, llm_data)
        export_csv(fp, results)
        export_json(fp, llm_data)


if __name__ == "__main__":
    main()
