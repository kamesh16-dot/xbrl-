import re
import os
import html
from datetime import datetime
from bs4 import BeautifulSoup
from dateutil.relativedelta import relativedelta
from .mapping_config import TOPIC_DETECTION_PATTERNS
from .regex_config.independent_auditors_report import IMPAIRMENT_REGEX,AUDITING_STANDARDS_PATTERNS,AUDITOR_APPOINTMENT_PATTERNS,GOING_CONCERN_REGEX,OPENING_BALANCE_REGEX,CONSOLIDATION_REGEX,LEGAL_CASE_REGEX,GOING_CONCERN_UNCERTAINTY_REGEX,OTHER_INFORMATION_PATTERNS
from .regex_config.independent_auditors_report import IMPAIRMENT_NO_REGEX,GOING_CONCERN_NO_REGEX,OPENING_BALANCE_NO_REGEX,CONSOLIDATION_NO_REGEX,LEGAL_CASE_NO_REGEX,GOING_CONCERN_UNCERTAINTY_NO_REGEX
from .regex_config.independent_auditors_report import AUDIT_RECORDS_YES_REGEX,AUDIT_RECORDS_NO_REGEX,AUDIT_RECORDS_UNABLE_REGEX

def parse_financial_val(v):
    if not v or v == "-" or v == "Nil" or v == "nil" or v == "–" or v == "—" or v == "−": return 0
    v = str(v).replace(",", "").strip()
    if not v: return 0
    if v.startswith("(") and v.endswith(")"):
        inner = v[1:-1].strip()
        return -int(inner) if inner.isdigit() else 0
    # Also handle en-dash/em-dash in the digit check replacement
    return int(v) if re.sub(r'[\-–—−]', '', v).isdigit() else 0

def _parse_v(v):
    if not v or v == '-': return 0
    v = str(v).replace(',', '').replace('(', '-').replace(')', '')
    try: 
        return int(float(v))
    except: 
        return 0

def format_financial_val(val):
    if val < 0:
        return f"({abs(val):,})"
    return f"{val:,}"

def pd_fmt_date(date_str):
    if not date_str: return ""
    fmts = ["%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y", "%d/%m/%Y", "%d-%m-%Y"]
    for fmt in fmts:
        try:
            dt = datetime.strptime(date_str, fmt)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return date_str 

def normalize(val):
    if not val:
        return ""
    val = str(val).strip()
    if val in ("-", "–", "—", "−", "nil", "Nil"):
        return "0"
    val = val.replace(",", "")
    if val.startswith("(") and val.endswith(")"):
        return "-" + val[1:-1]
    # Handle em-dash etc in common numbers
    val = re.sub(r'[–—−]', '-', val)
    return val

def _R(label: str) -> str:
    """Make label robust to split lines/newlines between words (synced with validator)."""
    return label.replace(' ', r'(?:[ \t\xa0\u200b]+(?:\r?\n[ \t\xa0\u200b]*)*)')

def clean_html(html_content):
    text = html.unescape(html_content)
    text = re.sub(r'&nbsp;|&#160;', ' ', text)
    
    # Normalize various dash characters to standard hyphen
    text = re.sub(r'[\u2011\u2013\u2014\u2212]', '-', text)
    
    text = re.sub(r'(<br\s*/?>|</div>|</p>|</tr>|</th>)', '\n', text, flags=re.IGNORECASE)
    
    text = re.sub(r'<[^>]+>', ' ', text)
    
    text = re.sub(r'[ \t]+', ' ', text)
    
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    return '\n'.join(lines)
    
def normalize_text(text):
    text = html.unescape(text)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    return text.lower()


def extract_audit_report(text):
    start_pattern = re.compile(r'independent\s+auditor[s]?[\'’]?\s+report', re.I)
    matches = list(start_pattern.finditer(text))
    if not matches:
        return text
    for m in matches:
        section = text[m.start():m.start()+8000]
        if len(section) < 500:
            continue
        if re.search(r'\bin\s+our\s+opinion\b|\bwe\s+have\s+audited\b', section):
            return section
    return text[matches[-1].start():matches[-1].start()+8000]


def extract_financial_data(file_path):
    with open(file_path, 'r', encoding='utf-8') as f:
        html_content = f.read()

    soup = BeautifulSoup(html_content, "xml")
    text_content = clean_html(html_content)
    footnotes = {}
    results = {
        "Entity name": "Not found",
        "UEN": "Not found",
        "Current period start date": "Not found",
        "Current period end date": "Not found",
        "Type of XBRL filing": "Full XBRL",  
        "Nature of financial statements": "Not found",
        "Prepared on going concern basis": "Not found",
        "Presentation currency": "Not found",
        "Functional currency": "Not found",
        "Type of audit opinion": "Not found",
        "Auditing standards": "Others"
    }
    for topic in TOPIC_DETECTION_PATTERNS.keys():
        results[topic] = ""
    ppe_text = ""
    intangible_text = ""
    ca_text = ""
    nca_text = ""
    is_text = ""
    is_start = re.search(r'Revenue', text_content, re.IGNORECASE)
    is_end_match = re.search(r'(?:Total\s+comprehensive\s+income|Profit\s+for\s+the\s+year)', text_content[is_start.start():] if is_start else text_content, re.IGNORECASE)
    
    # Identify section starts carefully (handling the fact that "Current assets" is a substring of "Non-current assets")
    def find_distinct_headers(text, cur_pat, noncur_pat):
        nc_matches = list(re.finditer(noncur_pat, text, re.IGNORECASE))
        c_match = None
        for m in re.finditer(cur_pat, text, re.IGNORECASE):
            if not any(nm.start() <= m.start() < nm.end() for nm in nc_matches):
                c_match = m
                break
        return c_match, (nc_matches[0] if nc_matches else None)

    ca_start, nca_start = find_distinct_headers(text_content, r'(?m)^\s*Current\s*assets?', r'(?m)^\s*Non[\s\-\u2011\u2013]*current\s*assets?')
    cl_start, ncl_start = find_distinct_headers(text_content, r'(?m)^\s*Current\s*liabilit(?:y|ies)', r'(?m)^\s*Non[\s\-\u2011\u2013]*current\s*liabilit(?:y|ies)')
    
    eq_start = re.search(r'\n(?:EQUITY|Capital\s+and\s+reserves|Capital,\s+reserves\s+and)', text_content, re.IGNORECASE)
    if not eq_start:
        eq_start = re.search(r'(?:EQUITY|Capital\s+and\s+reserves)', text_content, re.IGNORECASE)

    idx_is = is_start.start() if is_start else 0
    idx_is_end = idx_is + is_end_match.end() + 2000 if is_end_match else len(text_content) # give it 2000 chars padding

    idx_ca = ca_start.start() if ca_start else 0
    idx_nca = nca_start.start() if nca_start else len(text_content)
    idx_cl = cl_start.start() if cl_start else len(text_content)
    idx_ncl = ncl_start.start() if ncl_start else len(text_content)
    idx_eq = eq_start.start() if eq_start else len(text_content)

    is_text = text_content[idx_is:idx_is_end]
    # Build a sorted list of FOUND section positions to determine correct boundaries.
    # This handles any document ordering (e.g. NCA-before-CA, or NCL-before-CL).
    _sec_positions = sorted(
        p for _, p in [
            (ca_start, idx_ca), (nca_start, idx_nca),
            (cl_start, idx_cl), (ncl_start, idx_ncl),
            (eq_start, idx_eq),
        ] if _ is not None
    )
    _sec_positions.append(len(text_content))  # sentinel

    def _next_sec_end(start_idx):
        """Return the start of the next known section after start_idx."""
        for p in _sec_positions:
            if p > start_idx:
                return p
        return len(text_content)

    # --- Asset sections (handles NCA-before-CA ordering) ---
    if ca_start and nca_start:
        if idx_nca <= idx_ca:
            nca_text = text_content[idx_nca:idx_ca]
            ca_text  = text_content[idx_ca:_next_sec_end(idx_ca)]
        else:
            ca_text  = text_content[idx_ca:idx_nca]
            nca_text = text_content[idx_nca:_next_sec_end(idx_nca)]
    elif ca_start and not nca_start:
        ca_text  = text_content[idx_ca:_next_sec_end(idx_ca)]
        nca_text = ""
    elif nca_start and not ca_start:
        nca_text = text_content[idx_nca:_next_sec_end(idx_nca)]
        ca_text  = ""
    else:
        ca_text  = text_content
        nca_text = text_content

    # --- Liability sections (handles NCL-before-CL ordering) ---
    if cl_start and ncl_start:
        if idx_ncl <= idx_cl:
            ncl_text = text_content[idx_ncl:idx_cl]
            cl_text  = text_content[idx_cl:_next_sec_end(idx_cl)]
        else:
            cl_text  = text_content[idx_cl:idx_ncl]
            ncl_text = text_content[idx_ncl:_next_sec_end(idx_ncl)]
    elif cl_start and not ncl_start:
        cl_text  = text_content[idx_cl:_next_sec_end(idx_cl)]
        ncl_text = ""
    elif ncl_start and not cl_start:
        ncl_text = text_content[idx_ncl:_next_sec_end(idx_ncl)]
        cl_text  = ""
    else:
        cl_text  = ""
        ncl_text = ""

    eq_text = text_content[idx_eq:]
    # Improved pattern to find actual note headings like '13. Trade...' or '13 Trade...'
    note_header_pattern = r'(?:^|\n)\s*\d{1,2}(?:\s*\.|\s+)(?=\s*[A-Z][a-z])'


    rou_match = re.search(
        rf'{note_header_pattern}\s+10\s+RIGHT-OF-USE\s+ASSETS',
        text_content, re.IGNORECASE
    )
    ppe_start_match = re.search(
        rf'{note_header_pattern}\s+\d+\s+PROPERTY,\s+PLANT\s+AND\s+EQUIPMENT',
        text_content, re.IGNORECASE
    )

    if ppe_start_match:
        idx_ppe_start = ppe_start_match.start()
    elif rou_match:
        policy_match = re.search(
            rf'{note_header_pattern}\s+PROPERTY,\s+PLANT\s+AND\s+EQUIPMENT\s*[-\u2013]',
            text_content, re.IGNORECASE
        )
        if policy_match:
            idx_ppe_start = policy_match.start()
        else:
            # Use a large search window: all notes headers before Note 10, take the one just before PPE policy
            ppe_policy_pos = text_content.find('PROPERTY, PLANT AND EQUIPMENT')
            if ppe_policy_pos != -1:
                pre_ppe = text_content[:ppe_policy_pos]
                prior_hdrs = list(re.finditer(rf'{note_header_pattern}', pre_ppe, re.IGNORECASE))
                idx_ppe_start = prior_hdrs[-1].start() if prior_hdrs else 0
            else:
                idx_ppe_start = 0
    else:
        ppe_policy_pos = text_content.find('PROPERTY, PLANT AND EQUIPMENT')
        idx_ppe_start = ppe_policy_pos if ppe_policy_pos != -1 else 0

    note11_match = re.search(
        rf'{note_header_pattern}\s+11\s+PREPAID\s+LEASE\s+PAYMENTS',
        text_content, re.IGNORECASE
    )
    if not note11_match:
        note11_match = re.search(
            rf'{note_header_pattern}\s+(?:\d+\s+)?(?:PREPAID\s+LEASE\s+PAYMENTS|INVESTMENT\s+PROPERTIES|ASSOCIATES|JOINT\s+VENTURES)',
            text_content[rou_match.end() if rou_match else 0:], re.IGNORECASE
        )
        if note11_match and rou_match:
            note11_match = type('obj', (object,), {'start': lambda self: rou_match.end() + note11_match.start()})() 

    if note11_match:
        idx_ppe_end = note11_match.start()
    elif rou_match:
        idx_ppe_end = rou_match.start() + 2000
    else:
        after_ppe = text_content[idx_ppe_start:]
        ppe_end_m = re.search(
            rf'{note_header_pattern}\s+(?:\d+\s+)?(?:PREPAID\s+LEASE\s+PAYMENTS|INTANGIBLE\s+ASSETS|INVESTMENT\s+PROPERTIES|ASSOCIATES)',
            after_ppe, re.IGNORECASE
        )
        idx_ppe_end = idx_ppe_start + ppe_end_m.start() if ppe_end_m else len(text_content)
    ppe_text = text_content[idx_ppe_start:idx_ppe_end]

    intangible_start = re.search(rf'{note_header_pattern}\s+(?:\d+\s+)?INTANGIBLE\s+ASSETS', text_content, re.IGNORECASE)
    if intangible_start:
        idx_int_start = intangible_start.start()
        after_int = text_content[idx_int_start + len(intangible_start.group(0)):]
        int_end = re.search(rf'{note_header_pattern}\s+(?:\d+\s+)?(?:PREPAID\s+LEASE\s+PAYMENTS|INVESTMENT\s+PROPERTIES|ASSOCIATES|JOINT\s+VENTURES)', after_int, re.IGNORECASE | re.DOTALL)
        if int_end:
            idx_int_end = idx_int_start + len(intangible_start.group(0)) + int_end.start()
        else:
            idx_int_end = len(text_content)
        intangible_text = text_content[idx_int_start:idx_int_end]
    receivables_note_text = ca_text
    payables_note_text = ncl_text
    
    notes_hdrs = list(re.finditer(note_header_pattern, text_content, re.IGNORECASE))
    if notes_hdrs:
        idx_notes_start = notes_hdrs[0].start()
        # Handle Note 13. style with or without part of the number
        rec_m_iter = re.finditer(r'(?:\d+\s*(?:\.|\s+))?TRADE\s+AND\s+OTHER\s+RECEIVABLES', text_content[idx_notes_start:], re.IGNORECASE)

        idx_rec_start = None
        for m in rec_m_iter:
            ctx = text_content[idx_notes_start + m.start() : idx_notes_start + m.start() + 1000]
            # Accept company-only filings (no Group column) — just need Company + year
            if re.search(r'Company', ctx, re.I) and re.search(r'20\d{2}', ctx):
                # Check if it's a consolidated filing by scanning earlier content
                is_consolidated = bool(re.search(r'(?:Nature\s+of\s+financial\s+statements|Group)', text_content[:20000], re.I))
                if is_consolidated and not re.search(r'Group', ctx, re.I):
                    continue
                # Reject if this is clearly the Balance Sheet (SOFP) instead of the actual Note
                # We check for common SOFP headers and sub-headers that shouldn't appear in Note ctx
                if re.search(r'Total\s+assets|Equity\s*(?:and|&)\s*liabilities|Current\s+assets|Non-current\s+assets', ctx, re.IGNORECASE):
                    # Exception: If "Notes" or "Note 13" is also present right next to it, maybe it IS the SOFP table 
                    # but we want to skip the SOFP table to find the actual disclosure.
                    continue
                if not re.search(r'measured\s+at|effective\s+interest|impairment|aging|credit\s+risk', ctx, re.IGNORECASE):
                    idx_rec_start = idx_notes_start + m.start()
                    break
        
        if idx_rec_start:
            after_rec = text_content[idx_rec_start + 10:]
            # Look for NEXT note heading to bound the section
            rec_end_m = re.search(r'(?:\r?\n)\s*\d{1,2}(?:\s*\.|\s+)(?=\s*[A-Z][a-z])', after_rec)
            idx_rec_end = idx_rec_start + 10 + rec_end_m.start() if rec_end_m else idx_rec_start + 8000
            receivables_note_text = text_content[idx_rec_start:idx_rec_end]
        
        pay_m_iter = re.finditer(r'(?:\d+\s*(?:\.|\s+))?TRADE\s+AND\s+OTHER\s+PAYABLES', text_content[idx_notes_start:], re.IGNORECASE)

        idx_pay_start = None
        for m in pay_m_iter:
            ctx = text_content[idx_notes_start + m.start() : idx_notes_start + m.start() + 1000]
            if re.search(r'Group', ctx, re.I) and re.search(r'Company', ctx, re.I) and re.search(r'20\d{2}', ctx):
                if re.search(r'Total\s+assets|Equity\s*(?:and|&)\s*liabilities|Current\s+assets|Non-current\s+assets', ctx, re.IGNORECASE):
                    continue
                if not re.search(r'measured\s+at|effective\s+interest|amortised\s+cost|terms\s+and\s+conditions', ctx, re.IGNORECASE):
                    idx_pay_start = idx_notes_start + m.start()
                    break

        if idx_pay_start:
            after_pay = text_content[idx_pay_start + 10:]
            pay_end_m = re.search(r'\n\s*\d+\s+[A-Z][A-Z\s]{4,}', after_pay)
            idx_pay_end = idx_pay_start + 10 + pay_end_m.start() if pay_end_m else idx_pay_start + 10000
            payables_note_text = text_content[idx_pay_start:idx_pay_end]

    ppe_cost_text = ppe_text
    ppe_accum_text = ppe_text
    ppe_carry_text = ppe_text
    
    idx_cost = ppe_text.find('Cost:')
    idx_accum = ppe_text.find('Accumulated depreciation:')
    if idx_accum == -1:
        idx_accum = ppe_text.find('Accumulated amortisation:')
    idx_carry = ppe_text.find('Carrying amount:')
    if idx_carry == -1:
        idx_carry = ppe_text.find('Net book value:')
        
    if idx_cost != -1:
        end_cost = idx_accum if idx_accum != -1 else (idx_carry if idx_carry != -1 else len(ppe_text))
        ppe_cost_text = ppe_text[idx_cost:end_cost]
    
    if idx_accum != -1:
        end_accum = idx_carry if idx_carry != -1 else len(ppe_text)
        ppe_accum_text = ppe_text[idx_accum:end_accum]
        
    if idx_carry != -1:
        ppe_carry_text = ppe_text[idx_carry:]
    int_cost_text = intangible_text
    int_accum_text = intangible_text
    int_carry_text = intangible_text
    
    idx_cost_i = intangible_text.find('Cost:')
    idx_accum_i = intangible_text.find('Accumulated depreciation:')
    if idx_accum_i == -1:
        idx_accum_i = intangible_text.find('Accumulated amortisation:')
    idx_carry_i = intangible_text.find('Carrying amount:')
    if idx_carry_i == -1:
        idx_carry_i = intangible_text.find('Net book value:')
        
    if idx_cost_i != -1:
        end_cost_i = idx_accum_i if idx_accum_i != -1 else (idx_carry_i if idx_carry_i != -1 else len(intangible_text))
        int_cost_text = intangible_text[idx_cost_i:end_cost_i]
    
    if idx_accum_i != -1:
        end_accum_i = idx_carry_i if idx_carry_i != -1 else len(intangible_text)
        int_accum_text = intangible_text[idx_accum_i:end_accum_i]
        
    if idx_carry_i != -1:
        int_carry_text = intangible_text[idx_carry_i:]
    else:
        intangible_text = text_content
    if not is_start or len(is_text) < 500:
        is_text = text_content
    if not ca_start and not nca_start:
        ca_text = nca_text = text_content


    clean_text = normalize_text(text_content)
    report = extract_audit_report(clean_text)

 ########################################################################
 ########### General Filing Information #################################
 ########################################################################

    lines = text_content.split('\n')
    for i, line in enumerate(lines[:50]):
        line_clean = line.strip()
        if re.search(r'(PRIVATE LIMITED|PTE\.? LTD\.?)', line_clean, re.IGNORECASE):
            results["Entity name"] = line_clean
            break
        if i + 1 < len(lines) and re.search(r'PTE\.?$', line_clean, re.IGNORECASE) and re.match(r'^LTD\.?$', lines[i+1].strip(), re.IGNORECASE):
            results["Entity name"] = line_clean + " " + lines[i+1].strip()
            break
    if results.get("Entity name") == "Not found" and len(lines) > 5:
        for i in [7, 12, 0, 1, 2]:
            if i < len(lines) and len(lines[i].strip()) > 5:
                 results["Entity name"] = lines[i].strip()
                 if re.search(r'PTE\.?$', results["Entity name"], re.IGNORECASE) and i+1 < len(lines):
                     next_line = lines[i+1].strip()
                     if re.match(r'^LTD\.?$', next_line, re.IGNORECASE):
                         results["Entity name"] += " " + next_line
                 break 
    
    uen_match = re.search(r'\b\d{8,10}[A-Za-z]\b', text_content)
    if uen_match:
        results["UEN"] = uen_match.group(0).strip()
    
    
    date_match = re.search(r'(?:financial\s+)?year ended[\s:]*([0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4}|[A-Za-z]+\s+[0-9]{1,2},?\s+[0-9]{4})', text_content, re.IGNORECASE)
    if date_match:
        end_date_str = date_match.group(1).replace("  ", " ").strip()
        results["Current period end date"] = pd_fmt_date(end_date_str)

        try:
            date_fmts = ["%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y"]
            end_date_obj = None
            for fmt in date_fmts:
                try:
                    end_date_obj = datetime.strptime(end_date_str, fmt)
                    break
                except ValueError:
                    continue
            if not end_date_obj:
                raise ValueError("Format mismatch")
                
            start_date_obj = end_date_obj - relativedelta(years=1) + relativedelta(days=1)
            results["Current period start date"] = start_date_obj.strftime("%Y-%m-%d")
        except ValueError:
            results["Current period start date"] = ""


    # Prior period extraction
    results["Prior period start date"] = "Not found"
    results["Prior period end date"] = "Not found"
    results["Prior period confidence"] = "manual_review"
 
    prior_end_obj = None
    confidence_level = "manual_review"
    period_type = "annual"
   
    if re.search(r'quarter ended', text_content, re.IGNORECASE):
        period_type = "quarter"
    elif re.search(r'half-year ended|six months ended', text_content, re.IGNORECASE):
        period_type = "half-year"
 
    current_end_obj = None
    if results.get("Current period end date") and results["Current period end date"] != "Not found":
        try:
            current_end_obj = datetime.strptime(results["Current period end date"], "%Y-%m-%d")
        except ValueError:
            pass
 
    phrases_pattern = r'(?:For\s+the\s+(?:year|quarter|half\-year|period)\s+ended|Comparative\s+figures|Prior\s+year|Previous\s+year)[\s\w]{0,50}?([0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4}|[A-Za-z]+\s+[0-9]{1,2},?\s+[0-9]{4})'
    all_matches = re.finditer(phrases_pattern, text_content, re.IGNORECASE)
 
    for m in all_matches:
        d_str = m.group(1).replace("  ", " ").strip()
        try:
            d_obj = None
            date_fmts = ["%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y"]
            for fmt in date_fmts:
                try:
                    d_obj = datetime.strptime(d_str, fmt)
                    break
                except ValueError:
                    continue
           
            if d_obj:
                if current_end_obj and d_obj < current_end_obj:
                    prior_end_obj = d_obj
                    confidence_level = "high"
                    break
                elif not current_end_obj:
                    prior_end_obj = d_obj
                    confidence_level = "high"
                    break
        except Exception:
            continue
 
    if prior_end_obj:
        results["Prior period end date"] = prior_end_obj.strftime("%Y-%m-%d")
        if period_type == "quarter":
            prior_start_obj = prior_end_obj - relativedelta(months=3) + relativedelta(days=1)
        elif period_type == "half-year":
            prior_start_obj = prior_end_obj - relativedelta(months=6) + relativedelta(days=1)
        else: # annual
            prior_start_obj = prior_end_obj - relativedelta(years=1) + relativedelta(days=1)
           
        results["Prior period start date"] = prior_start_obj.strftime("%Y-%m-%d")
        results["Prior period confidence"] = confidence_level
    else:
        if current_end_obj:
            if period_type == "quarter":
                prior_end_obj = current_end_obj - relativedelta(years=1)
                prior_start_obj = prior_end_obj - relativedelta(months=3) + relativedelta(days=1)
            elif period_type == "half-year":
                prior_end_obj = current_end_obj - relativedelta(years=1)
                prior_start_obj = prior_end_obj - relativedelta(months=6) + relativedelta(days=1)
            else:
                prior_end_obj = current_end_obj - relativedelta(years=1)
                prior_start_obj = prior_end_obj - relativedelta(years=1) + relativedelta(days=1)
 
            results["Prior period end date"] = prior_end_obj.strftime("%Y-%m-%d")
            results["Prior period start date"] = prior_start_obj.strftime("%Y-%m-%d")
            results["Prior period confidence"] = "manual_review"
 

    # Nature of financial statements
    if re.search(r'Consolidated\s+(?:and\s+[a-z]+\s+)?financial\s+statements', text_content, re.IGNORECASE):
        results["Nature of financial statements"] = "consolidated"
    elif re.search(r'financial\s+statements', text_content, re.IGNORECASE):
        results["Nature of financial statements"] = "company"
    
    # if re.search(r'going concern', text_content, re.IGNORECASE):
    #     results["Prepared on going concern basis"] = "true"

    if re.search(r'going\s+concern', text_content, re.IGNORECASE):
        results["Prepared on going concern basis"] = "Yes"
 
    def map_curr(c):
        c = c.upper()
        if "SINGAPORE" in c or "SGD" in c or "$" in c: return "SGD"
        if "UNITED STATES" in c or "USD" in c: return "USD"
        return c
 
 

    currency_pattern = r'(Singapore\s+Dollar|United\s+States\s+Dollar|SGD|USD|\$)'
    pres_match = re.search(rf'(?:presentation currency|presented in|expressed in).*?{currency_pattern}', text_content, re.IGNORECASE | re.DOTALL)
    if pres_match:
        results["Presentation currency"] = map_curr(pres_match.group(1))
    func_match = re.search(rf'(?:functional currency).*?{currency_pattern}', text_content, re.IGNORECASE | re.DOTALL)
    if func_match:
        results["Functional currency"] = map_curr(func_match.group(1))
    # acc_std_match = re.search(
    #     r'(?:in accordance with|prepared under)\s+.*?'
    #     r'(Singapore Financial Reporting Standards(?:\s*\(International\))?(?:\s*\("?SFRS\(?I?\)?s?\)?)?|SFRS\(I\)(?:\s*\d)?)',
    #     text_content, re.IGNORECASE | re.DOTALL
    # )
    # if acc_std_match:
    #     raw = acc_std_match.group(1).strip()
    #     if 'International' in raw or '(I)' in raw.upper():
    #         results["Type of accounting standard used"] = "SFRS(I) 1"
    #     else:
    #         results["Type of accounting standard used"] = "SFRS"
    # elif re.search(r'SFRS\(I\)', text_content):
    #     results["Type of accounting standard used"] = "SFRS(I) 1"
    # elif re.search(r'\bSFRS\b', text_content, re.IGNORECASE):
    #     results["Type of accounting standard used"] = "SFRS"


    def detect_accounting_standard(text_content):
        text = text_content.upper()
        if re.search(r'SFRS\s*\(\s*I\s*\)', text_content, re.IGNORECASE):
            return "SFRS(I)"
        if re.search(r'\bIFRS\b', text) and not re.search(r'SFRS', text):
            return "IFRS"
        if re.search(r'SFRS.*small\s+entit', text_content, re.IGNORECASE):
            return "SFRS for SE"
        if re.search(r'\bSFRS\b', text):
            return "SFRS"
        frs_patterns = [
            r'Financial\s+Reporting\s+Standards\s+in\s+Singapore',
            r'\bFRSs?\b.*Singapore',
            r'Singapore.*\bFRSs?\b'
        ]
    
        for pattern in frs_patterns:
            if re.search(pattern, text_content, re.IGNORECASE):
                return "SFRS"
    
        acc_std_match = re.search(
            r'(?:in\s+accordance\s+with|prepared\s+(?:under|in\s+accordance\s+with)|drawn\s+up\s+in\s+accordance\s+with)'
            r'.*?'
            r'(Singapore\s+Financial\s+Reporting\s+Standards?|'
            r'Financial\s+Reporting\s+Standards\s+in\s+Singapore|'
            r'SFRS\s*\(\s*I\s*\)|'
            r'International\s+Financial\s+Reporting\s+Standards?|'
            r'IFRS)',
            text_content,
            re.IGNORECASE | re.DOTALL
        )
    
        if acc_std_match:
            matched_text = acc_std_match.group(1).upper()
        
            if 'INTERNATIONAL' in matched_text or '(I)' in matched_text or 'IFRS' in matched_text:
                if 'SFRS' in matched_text or 'SINGAPORE' in matched_text:
                    return "SFRS(I)"
                else:
                    return "IFRS"
            elif 'SINGAPORE' in matched_text or 'SFRS' in matched_text or 'FRS' in matched_text:
                return "SFRS"
    
        return "Other"
    
    results["Type of accounting standard used"] = detect_accounting_standard(text_content)

    # auth_match = re.search(
    #     r'authoris(?:ed|ation)\s+(?:for\s+)?(?:issue|issuance)\s+(?:of\s+(?:these\s+)?financial\s+statements\s+)?'
    #     r'(?:by\s+the\s+Board\s+of\s+Directors\s+)?on\s+([A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]+\s+\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{4})',
    #     text_content, re.IGNORECASE
    # )
    # if auth_match:
    #     results["Date of authorisation for issue"] = pd_fmt_date(auth_match.group(1).strip())

    # def extract_date_authorisation(text, end_date_str, auditor_date_str):
    #     date_pattern = r'(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{4})'
       
    #     patterns = [
    #         (r'authoris(?:ed|ation)\s+for\s+issue.*?(?:by\s+the\s+Board\s+of\s+Directors)?.*?on\s+' + date_pattern, True),
    #         (r'approved\s+by\s+the\s+Board.*?on\s+' + date_pattern, False),
    #         (r'date\s+of\s+authoris(?:ed|ation).*?on\s+' + date_pattern, False),
    #         (r'authoris(?:ed|ation).*?issue.*?on\s+' + date_pattern, False)
    #     ]
       
    #     found_dates = []
    #     for pat, is_explicit in patterns:
    #         for match in re.finditer(pat, text, re.IGNORECASE | re.DOTALL):
    #             raw_date = match.group(1).strip()
    #             fmt_date = pd_fmt_date(raw_date)
    #             if fmt_date:
    #                 found_dates.append((fmt_date, is_explicit))
       
    #     if not found_dates:
    #         return "Not found", "manual_review"
 
    #     valid_dates = []
    #     for d_str, is_explicit in found_dates:
    #         try:
    #             d_obj = datetime.strptime(d_str, "%Y-%m-%d")
    #         except:
    #             continue
               
    #         is_valid = True
    #         if end_date_str and end_date_str != "Not found":
    #             try:
    #                 end_obj = datetime.strptime(end_date_str, "%Y-%m-%d")
    #                 if d_obj <= end_obj:
    #                     is_valid = False
    #             except: pass
               
    #         if auditor_date_str and auditor_date_str != "Not found":
    #             try:
    #                 aud_obj = datetime.strptime(auditor_date_str, "%Y-%m-%d")
    #                 if d_obj > aud_obj:
    #                     is_valid = False
    #             except: pass
               
    #         if is_valid:
    #             valid_dates.append((d_str, d_obj, is_explicit))
               
    #     if not valid_dates:
    #         return "Not found", "manual_review"
           
    #     valid_dates.sort(key=lambda x: (not x[2], x[1]))
    #     return valid_dates[0][0], "high"



    def extract_date_authorisation(text, end_date_str, auditor_date_str):
        date_pattern = r'(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{4})'
       
        patterns = [
            (r'authoris(?:ed|ation)\s+for\s+issue.*?(?:by\s+the\s+Board\s+of\s+Directors)?.*?on\s+' + date_pattern, True),
            (r'approved\s+by\s+the\s+Board.*?on\s+' + date_pattern, False),
            (r'date\s+of\s+authoris(?:ed|ation).*?on\s+' + date_pattern, False),
            (r'authoris(?:ed|ation).*?issue.*?on\s+' + date_pattern, False),
            (r'as\s+at\s+' + date_pattern, False),
            (r'year\s+ended\s+' + date_pattern, False),
            (r'for\s+the\s+year\s+ended\s+on\s+' + date_pattern, False),
        ]
       
        found_dates = []
        for pat, is_explicit in patterns:
            for match in re.finditer(pat, text, re.IGNORECASE | re.DOTALL):
                raw_date = match.group(1).strip()
                fmt_date = pd_fmt_date(raw_date)
                if fmt_date:
                    found_dates.append((fmt_date, is_explicit))
       
        if not found_dates:
            return "Not found", "manual_review"
 
        valid_dates = []
        for d_str, is_explicit in found_dates:
            try:
                d_obj = datetime.strptime(d_str, "%Y-%m-%d")
            except:
                continue
               
            is_valid = True
            if end_date_str and end_date_str != "Not found":
                try:
                    end_obj = datetime.strptime(end_date_str, "%Y-%m-%d")
                    if d_obj <= end_obj:
                        is_valid = False
                except: pass
               
            if auditor_date_str and auditor_date_str != "Not found":
                try:
                    aud_obj = datetime.strptime(auditor_date_str, "%Y-%m-%d")
                    if d_obj > aud_obj:
                        is_valid = False
                except: pass
               
            if is_valid:
                valid_dates.append((d_str, d_obj, is_explicit))
               
        if not valid_dates:
            return "Not found", "manual_review"
           
        valid_dates.sort(key=lambda x: (not x[2], x[1]))
        return valid_dates[0][0], "high"
 
    auditor_date = results.get("Auditor report date", "Not found")
    date_auth, confidence = extract_date_authorisation(text_content, results.get("Current period end date", ""), auditor_date)
   
    if date_auth != "Not found":
        results["Date of authorisation for issue"] = date_auth
    results["Date of authorisation confidence"] = confidence
 
    if re.search(r'Current\s+assets?', text_content, re.IGNORECASE) and \
    re.search(r'Non[-\s]?current\s+assets?', text_content, re.IGNORECASE):
        results["Type of statement of financial position"] = "Current and non-current"
    elif re.search(r'\bOrder\s+of\s+liquidity\b', text_content, re.IGNORECASE):
        results["Type of statement of financial position"] = "Order of liquidity"

    _comp_match = re.search(
        r'changes?\s+(?:to|in)\s+comparative\s+amounts?\s*\([^)]{0,80}?\)'
        r'[\s\w,()]*?(Yes|No)'            
        r'|'
        r'changes?\s+(?:to|in)\s+comparative\s+amounts?[^.]{0,40}?(Yes|No)',
        text_content,
        re.IGNORECASE | re.DOTALL
    )

    if _comp_match:
        _comp_val = (_comp_match.group(1) or _comp_match.group(2) or "").strip().lower()
        _comp_result = "true" if _comp_val == "yes" else "false"
    else:
        _comp_result = "false"

    results["Whether there are any changes to comparative amounts"] = _comp_result

    # ops_match = re.search(
    #     r'The\s+principal\s+activities\s+of\s+the\s+(?:company|group)\s+are\s+(.*?)(?:\.\s*(?:The|There|In|Note|These)|$)',
    #     text_content, re.IGNORECASE | re.DOTALL
    # )
    # if ops_match:
    #     ops_text = ops_match.group(1).strip()
    #     ops_text = re.sub(r'\s+', ' ', ops_text)[:500].strip()
    #     if ops_text and ops_text[-1] not in '.!?':
    #         ops_text = ops_text.rsplit('.', 1)[0] + '.' if '.' in ops_text else ops_text
    #     results["Nature of entity's operations"] = ops_text

     
    ops_text = ""
    ops_confidence = "manual_review"
 
    headings_pattern = r'(?:Nature\s+of\s+operations|Principal\s+activities|Corporate\s+information|General\s+information|GENERAL)'
    heading_matches = list(re.finditer(headings_pattern, text_content, re.IGNORECASE))
 
    if heading_matches:
        for match in heading_matches:
            chunk = text_content[match.end():match.end() + 1500]
            sentences = re.split(r'(?<=[.!?])\s+', chunk)
           
            valid_sentences = []
            for s in sentences:
                s_clean = s.strip()
                if not s_clean: continue
                # Stop looking if we clearly hit another section header
                if len(s_clean) > 5 and s_clean.isupper() and len(s_clean.split()) < 6:
                    break
                if re.search(r'accompanying\s+financial\s+statements|authorised\s+for\s+issue', s_clean, re.IGNORECASE):
                    continue
                if re.search(r'(?:principal\s+activit|engaged\s+in|business\s+is|operations)', s_clean, re.IGNORECASE):
                    valid_sentences.append(s_clean)
           
            if valid_sentences:
                ops_text = " ".join(valid_sentences)
                ops_confidence = "high"
                break
 
    if not ops_text:
        ops_match = re.search(
            r'(?:The\s+principal\s+activities\s+of\s+the\s+(?:company|group)\s+are|The\s+(?:company|group)\s+is\s+(?:principally\s+)?engaged\s+in)\s+(.*?)(?:\.\s*(?:The|There|In|Note|These|As\s+at)|$)',
            text_content, re.IGNORECASE | re.DOTALL
        )
        if ops_match:
            ops_text = ops_match.group(0).strip()
            ops_confidence = "high"
 
    if ops_text:
        ops_text = re.sub(r'The\s+accompanying\s+financial\s+statements.*?(?:\.|$)', '', ops_text, flags=re.IGNORECASE | re.DOTALL)
        ops_text = re.sub(r'\s+', ' ', ops_text).strip()
        ops_text = ops_text[:500]
        if ops_text and ops_text[-1] not in '.!?':
            ops_text = ops_text.rsplit('.', 1)[0] + '.' if '.' in ops_text else ops_text
           
        results["Nature of entity's operations"] = ops_text
        results["entity_operations_description"] = ops_text
        results["entity_operations_description confidence"] = ops_confidence
 
    nature_of_fs = "company"
    fs_confidence = "manual_review"
 
    has_consolidated = bool(re.search(r'\bConsolidated\s+financial\s+statements\b', text_content, re.IGNORECASE))
    has_group = bool(re.search(r'\bGroup[\'’]?s?\s+financial\s+statements\b|\bfinancial\s+statements\s+of\s+the\s+Group\b', text_content, re.IGNORECASE))
    has_separate = bool(re.search(r'\b(Separate|Company)\s+financial\s+statements\b', text_content, re.IGNORECASE))
 
    if (has_consolidated or has_group) and has_separate:
        bop_match = re.search(r'Basis\s+of\s+preparation.*?(?=\n\s*\d+\.\d+|\n\s*[A-Z][a-z])', text_content, re.IGNORECASE | re.DOTALL)
        auditor_match = re.search(r'Opinion.*?(?:In\s+our\s+opinion).*?(?=\n\s*[A-Z][a-z])', text_content, re.IGNORECASE | re.DOTALL)
       
        context_text = ""
        if bop_match: context_text += bop_match.group(0)
        if auditor_match: context_text += auditor_match.group(0)
 
        if context_text and (re.search(r'\bConsolidated\b', context_text, re.IGNORECASE) or re.search(r'\b(Separate|Company)\b', context_text, re.IGNORECASE)):
            if re.search(r'\bConsolidated\s+financial\s+statements\b', context_text, re.IGNORECASE):
                nature_of_fs = "consolidated"
                fs_confidence = "high"
            elif re.search(r'\b(Separate|Company)\s+financial\s+statements\b', context_text, re.IGNORECASE):
                nature_of_fs = "company"
                fs_confidence = "high"
        else:
            if re.search(r'\b(Non-controlling\s+interests?|Subsidiaries)\b', text_content, re.IGNORECASE):
                nature_of_fs = "consolidated"
                fs_confidence = "manual_review"
            else:
                nature_of_fs = "company"
                fs_confidence = "manual_review"
    elif has_consolidated or has_group:
        nature_of_fs = "consolidated"
        fs_confidence = "high"
    elif has_separate:
        nature_of_fs = "company"
        fs_confidence = "high"
    else:
        if re.search(r'\b(Non-controlling\s+interests?|Subsidiaries)\b', text_content, re.IGNORECASE):
            nature_of_fs = "consolidated"
            fs_confidence = "manual_review"
        else:
            nature_of_fs = "company"
            fs_confidence = "high"
 
    # Mapping to standard values for UI selection robustness
    nature_of_fs_mapped = "consolidated" if nature_of_fs == "consolidated" else "company"
    results["Nature of financial statements"] = nature_of_fs_mapped
    results["nature_of_fs"] = nature_of_fs
    results["nature_of_fs confidence"] = fs_confidence

    # --- Extract Employee Count Logic ---
    has_more_than_50 = "false"
    emp_confidence = "manual_review"
    employee_count_found = False

    # Regex to find patterns like "employees was 60", "staff of 45", "workforce of 100"
    emp_patterns = [
        r'(?:number\s+of\s+)?(?:employees|staff|workforce)\s+(?:was|is|of|at|has|had|have|totalled|totaling)\s+(\d+)',
        r'(?:employed|employs|has|had|have)\s+(\d+)\s+(?:employees|staff|workforce|people)',
        r'(?:employees|staff|workforce)\s*:\s*(\d+)'
    ]

    found_numbers = []
    for pattern in emp_patterns:
        matches = re.finditer(pattern, text_content, re.IGNORECASE)
        for match in matches:
            try:
                num = int(match.group(1))
                found_numbers.append(num)
            except ValueError:
                continue

    if found_numbers:
        employee_count_found = True
        max_emp = max(found_numbers)
        has_more_than_50 = "true" if max_emp > 50 else "false"
        emp_confidence = "high"

    results["More than 50 employees"] = "Yes" if has_more_than_50 == "true" else ("No" if has_more_than_50 == "false" else "Not found") if employee_count_found else "Not found"
    results["has_more_than_50_employees"] = has_more_than_50
    results["has_more_than_50_employees confidence"] = emp_confidence
    # -----------------------------------
 
 

    # if re.search(r"\$[\u2018\u2019'\"&#x27;]+000,000|\$\s*million|in\s+millions", text_content, re.IGNORECASE):
    #     results["Level of rounding used"] = "Millions"
    # elif re.search(r"\$[\u2018\u2019'\"&#x27;]+000|in\s+thousands|stated\s+in\s+thousands", text_content, re.IGNORECASE):
    #     results["Level of rounding used"] = "Thousands"

    # elif re.search(
    #         r'in\s+(?:singapore\s+)?dollars'
    #         r'|amounts\s+are\s+stated\s+in\s+dollars'
    #         r'|expressed\s+in\s+dollars'
    #         r'|presented\s+in\s+dollars'
    #         r'|amounts\s+are\s+shown\s+in\s+full'
    #         r'|no\s+rounding'
    #         r'|figures\s+are\s+presented\s+in\s+\$',
    #         text_content,
    #         re.IGNORECASE
    # ):
    #     results["Level of rounding used"] = "Actual"
    # rounding_level = "Units"
    # confidence = "manual_review"
 
    # rounding_match = re.search(
    #     r'(rounded\s+to\s+the\s+nearest\s+(thousand|million)s?|'
    #     r'figures\s+are\s+stated\s+in\s+(thousand|million)s?|'
    #     r'amounts\s+are\s+in\s+(?:[A-Za-z\s\$]+)?(thousand|million)s?)',
    #     text_content,
    #     re.IGNORECASE
    # )
 
    # if rounding_match:
    #     matched_text = rounding_match.group(0).lower()
    #     if 'thousand' in matched_text:
    #         rounding_level = "Thousands"
    #     elif 'million' in matched_text:
    #         rounding_level = "Millions"
    #     confidence = "high"
    # else:
    #     if re.search(r'\bin\s+thousands\b|\$[\u2018\u2019\'\"&#x27;]*000(?!\d)', text_content, re.IGNORECASE):
    #         rounding_level = "Thousands"
    #     elif re.search(r'\bin\s+millions\b|\$[\u2018\u2019\'\"&#x27;]*000,000|\$\s*million', text_content, re.IGNORECASE):
    #         rounding_level = "Millions"
    #     elif re.search(r'\b\d{1,3},\d{3},\d{3}\b', text_content):
    #         rounding_level = "Units"
    #     else:
    #         rounding_level = "Units"
           
    # results["Level of rounding used"] = rounding_level
    # results["Level of rounding used confidence"] = confidence

    rounding_level = "Actual"
    confidence = "manual_review"
 
    rounding_match = re.search(
        r'(rounded\s+to\s+the\s+nearest\s+(thousand|million)s?|'
        r'figures\s+are\s+stated\s+in\s+(thousand|million)s?|'
        r'amounts\s+are\s+in\s+(?:[A-Za-z\s\$]+)?(thousand|million)s?)',
        text_content,
        re.IGNORECASE
    )
 
    if rounding_match:
        matched_text = rounding_match.group(0).lower()
        if 'thousand' in matched_text:
            rounding_level = "Thousands"
        elif 'million' in matched_text:
            rounding_level = "Millions"
        confidence = "high"
    else:
        if re.search(r'\bin\s+thousands\b|\$[\u2018\u2019\'\"&#x27;]*000(?!\d)', text_content, re.IGNORECASE):
            rounding_level = "Thousands"
        elif re.search(r'\bin\s+millions\b|\$[\u2018\u2019\'\"&#x27;]*000,000|\$\s*million', text_content, re.IGNORECASE):
            rounding_level = "Millions"
        else:
            rounding_level = "Actual"
           
    results["Level of rounding used"] = rounding_level
    results["Level of rounding used confidence"] = confidence
 

    ppob_match = re.search(
        r'principal\s+place\s+of\s+business(?:\s+and\s+registered\s+office)?(?:\s+of\s+the\s+company)?\s+(?:is\s+)?(?:located\s+)?(?:at\s+)?([\w\s,#\-\/]+)',
        text_content,
        re.IGNORECASE
    )

    if ppob_match:
        results["Principal place of business"] = ppob_match.group(1).strip().rstrip(',')

    else:
        # reg_match = re.search(
        #     r'registered\s+(?:office|address)(?:\s+of\s+the\s+company)?(?:\s+is\s+)?(?:\s+located\s+)?(?:\s+at\s+)?([\w\s,#\-\/]{10,120})',
        #     text_content,
        #     re.IGNORECASE
        # )
        reg_match = re.search(
            r'registered\s+(?:office|address)(?:\s+of\s+the\s+company)?'
            r'(?:\s+is\s+)?(?:\s+located\s+)?(?:\s+at\s+)?'
            r'([\w\s,#\-\/]+?)(?=\s+(?:INDEX|Page|Director|$))',
            text_content,
            re.IGNORECASE
        )

        if reg_match:
            results["Principal place of business"] = reg_match.group(1).strip()
        uen_address_match = re.search(
            r'UEN[:\s]*\w+\s+([\w\s,#\-\/]+Singapore\s*\d{6})',
            text_content,
            re.IGNORECASE
        )

        if uen_address_match:
            results["Principal place of business"] = uen_address_match.group(1).strip()

    # Unified Employee Count Logic: Use text search if specific numbers weren't found
    if results.get("More than 50 employees") == "Not found":
        if re.search(r'(?:more\s+than\s+50|more\s+than\s+fifty)\s+employees', text_content, re.IGNORECASE):
            results["More than 50 employees"] = "Yes"
        elif re.search(r'(?:less\s+than\s+50|not\s+more\s+than\s+50)\s+employees', text_content, re.IGNORECASE):
            results["More than 50 employees"] = "No"
        elif results.get("Nature of financial statements") == "consolidated":
            results["More than 50 employees"] = "Yes"
 
        
    parent_name = ""
    parent_confidence = "manual_review"
    parent_patterns = [
        r'(?:immediate|ultimate)?\s*holding\s+company\s+(?:is|:)\s*([A-Z][A-Za-z0-9&.,\-\s()]*?(?:Ltd\.?|Limited|Pte\.?\s+Ltd\.?|Inc\.?|Corporation))',
        
        r'parent\s+company\s+(?:is|:)\s*([A-Z][A-Za-z0-9&.,\-\s()]*?(?:Ltd\.?|Limited|Pte\.?\s+Ltd\.?|Inc\.?|Corporation))',
        
        r'The\s+(?:Company|Group)\s+is\s+a\s+subsidiary\s+of\s+([A-Z][A-Za-z0-9&.,\-\s()]*?(?:Ltd\.?|Limited|Pte\.?\s+Ltd\.?|Inc\.?|Corporation))',
        
        r'ultimate\s+holding\s+company\s+(?:is|:)\s*([A-Z][A-Za-z0-9&.,\-\s()]*?(?:Ltd\.?|Limited|Pte\.?\s+Ltd\.?|Inc\.?|Corporation))'
    ]
    def is_valid_company(name):
        invalid_keywords = [
            "interest", "repayable", "loan", "facility", "rate",
            "unsecured", "secured", "demand"
        ]
        return not any(word in name.lower() for word in invalid_keywords)
    for pattern in parent_patterns:
        match = re.search(pattern, text_content, re.IGNORECASE)
        if match:
            candidate = match.group(1).strip()
            if is_valid_company(candidate):
                parent_name = candidate
                parent_confidence = "high"
                break

    if parent_name:
        results["Name of parent entity"] = parent_name
        results["parent_entity_name"] = parent_name
        results["parent_entity_name confidence"] = parent_confidence
    else:
        results["Name of parent entity"] = ""
        results["parent_entity_name"] = ""
        results["parent_entity_name confidence"] = "manual_review"

    ultimate_parent_patterns = [
        r'ultimate\s+holding\s+company,\s*([A-Z][A-Za-z0-9&.,\-\s()]*?(?:L\.P\.|LP|Ltd\.?|Limited|Pte\.?\s+Ltd\.?|Inc\.?|Corporation|Corp\.?|LLC))',
        r'ultimate\s+holding\s+company\s+(?:is|:)\s*([A-Z][A-Za-z0-9&.,\-\s()]*?(?:Ltd\.?|Limited|Pte\.?\s+Ltd\.?|Inc\.?|Corporation|Corp\.?|LLC))',
        r'ultimate\s+parent\s+(?:company|entity)?\s+(?:is|:)\s*([A-Z][A-Za-z0-9&.,\-\s()]*?(?:Ltd\.?|Limited|Pte\.?\s+Ltd\.?|Inc\.?|Corporation|Corp\.?|LLC))',
        r'The\s+ultimate\s+parent\s+of\s+the\s+(?:Group|Company)\s+(?:is|:)\s*([A-Z][A-Za-z0-9&.,\-\s()]*?(?:Ltd\.?|Limited|Pte\.?\s+Ltd\.?|Inc\.?|Corporation|Corp\.?|LLC))'
    ]

    ultimate_parent_name = ""
    ultimate_parent_confidence = "manual_review"

    def is_valid_company(name):
        invalid_keywords = [
            "interest", "repayable", "loan", "facility",
            "unsecured", "secured", "rate", "demand"
        ]
        return not any(word in name.lower() for word in invalid_keywords)

    for pattern in ultimate_parent_patterns:
        match = re.search(pattern, text_content, re.IGNORECASE)
        if match:
            candidate = match.group(1).strip()

            if is_valid_company(candidate):
                ultimate_parent_name = candidate
                ultimate_parent_confidence = "high"
                break

    if ultimate_parent_name:
        results["Name of ultimate parent of group"] = ultimate_parent_name
        results["ultimate_parent_name"] = ultimate_parent_name
        results["ultimate_parent_name confidence"] = ultimate_parent_confidence
    else:
        results["Name of ultimate parent of group"] = "Not found"
        results["ultimate_parent_name"] = ""
        results["ultimate_parent_name confidence"] = "manual_review"

    latest_taxonomy = "2026_v1.0"
    taxonomy_version = "Not found"
    
    schema_match = re.search(r'taxonomy/(\d{4}-?\d{0,2}-?\d{0,2})/(?:full|sim)/.*?-(\d{4}-?\d{0,2}-?\d{0,2})\.xsd', html_content)
    if schema_match:
        taxonomy_version = schema_match.group(1)
    version_match = re.search(r'(?:Full_XBRL_|SIM_XBRL_)?(20\d{2}[_v\-][0-9.]+)', text_content, re.IGNORECASE)
    if version_match:
        taxonomy_version = version_match.group(0)
    if taxonomy_version == "Not found":
        period_end = results.get("Current period end date", "")
        if "2026" in period_end:
            taxonomy_version = "2026_v1.0"
        elif "2025" in period_end:
            taxonomy_version = "2025_v1.0"
        elif "2024" in period_end:
            taxonomy_version = "2024_v1.0"

    if taxonomy_version != "Not found":
        if latest_taxonomy in taxonomy_version:
            results["taxonomy_version_status"] = "Correct"
            xbrl_type = results.get("Type of XBRL filing", "Full XBRL")
            if "2026_v1.0" in taxonomy_version:
                if xbrl_type == "Full XBRL":
                    taxonomy_version = "Full_XBRL_2026_v1.0"
                elif xbrl_type == "SIM XBRL" or "simplified" in xbrl_type.lower():
                    taxonomy_version = "Simplified_XBRL_2026_v1.0"
                elif "FSH-INS" in xbrl_type or "insurance" in xbrl_type.lower():
                    taxonomy_version = "FSH_Insurance_2026_v1.0"
                elif "FSH-BFC" in xbrl_type or "banks" in xbrl_type.lower():
                    taxonomy_version = "FSH_Banks_&_Finance_Company_2026_v1.0"
        else:
            results["taxonomy_version_status"] = "Incorrect"
    else:
        results["taxonomy_version_status"] = "manual_review"
    
    results["Taxonomy version"] = taxonomy_version

########################################################################
########### General Filing Information End #############################
########################################################################


########################################################################
###########  independent auditors' report ##############################
########################################################################

    # def detect_audit_opinion(text):
    #     text = normalize_text(text)
    #     report = extract_audit_report(text)
    #     disclaimer_rules = [
    #         r'basis\s+for\s+disclaimer\s+of\s+opinion',
    #         r'do\s+not\s+express\s+an\s+opinion',
    #         r'unable\s+to\s+obtain\s+sufficient\s+appropriate\s+audit\s+evidence',
    #         r'we\s+do\s+not\s+express\s+an\s+opinion',
    #     ]
    #     for rule in disclaimer_rules:
    #         if re.search(rule, report):
    #             return "Disclaimer of opinion"
    #     adverse_rules = [
    #         r'basis\s+for\s+adverse\s+opinion',
    #         r'do\s+not\s+present\s+a\s+true\s+and\s+fair\s+view',
    #         r'financial\s+statements\s+do\s+not\s+give\s+a\s+true\s+and\s+fair',
    #         r'because\s+of\s+the\s+significance\s+of\s+the\s+matter',
    #     ]
    #     for rule in adverse_rules:
    #         if re.search(rule, report):
    #             return "Adverse opinion"
    #     qualified_rules = [
    #         r'basis\s+for\s+qualified\s+opinion',
    #         r'except\s+for\s+the\s+effects\s+of',
    #         r'subject\s+to\s+the\s+effects\s+of',
    #         r'qualified\s+opinion',
    #     ]
    #     for rule in qualified_rules:
    #         if re.search(rule, report):
    #             return "Qualified opinion"
    #     emphasis_rules = [
    #         r'emphasis\s+of\s+matter',
    #         r'without\s+modifying\s+our\s+opinion',
    #         r'our\s+opinion\s+is\s+not\s+modified',
    #         r'draw\s+attention\s+to\s+note',
    #     ]
    #     for rule in emphasis_rules:
    #         if re.search(rule, report):
    #             return "Unqualified with emphasis of matter"
    #     clean_rules = [
    #         r'true\s+and\s+fair\s+view',
    #         r'present\s+fairly',
    #         r'properly\s+prepared\s+in\s+accordance',
    #         r'properly\s+drawn\s+up',
    #         r'\bin\s+our\s+opinion\b'
    #     ]

    #     for rule in clean_rules:
    #         if re.search(rule, report):
    #             return "Unqualified (clean) audit opinion"

    #     not_audited_rules = [
    #         r'unaudited\s+financial\s+statements',
    #         r'unaudited\s+account[s]?',
    #         r'this\s+is\s+an\s+unaudited',
    #         r'audit\s+exemption',
    #         r'audit\s+exemptions',
    #         r'exempted\s+from\s+statutory\s+requirements\s+for\s+audit',
    #         r'exempt\s+from\s+audit',
    #         r'not\s+audited'
    #     ]

    #     for rule in not_audited_rules:
    #         if re.search(rule, text):
    #             return "Not audited"

    #     return None

    def detect_audit_opinion(text):
        text = normalize_text(text)
        report = extract_audit_report(text)
        disclaimer_rules = [
            r'basis\s+for\s+disclaimer\s+of\s+opinion',
            r'do\s+not\s+express\s+an\s+opinion',
            r'unable\s+to\s+obtain\s+sufficient\s+appropriate\s+audit\s+evidence',
            r'we\s+do\s+not\s+express\s+an\s+opinion',
        ]
        for rule in disclaimer_rules:
            if re.search(rule, report):
                return "Disclaimer of opinion"
        adverse_rules = [
            r'basis\s+for\s+adverse\s+opinion',
            r'do\s+not\s+present\s+a\s+true\s+and\s+fair\s+view',
            r'financial\s+statements\s+do\s+not\s+give\s+a\s+true\s+and\s+fair',
            r'because\s+of\s+the\s+significance\s+of\s+the\s+matter',
        ]
        for rule in adverse_rules:
            if re.search(rule, report):
                return "Adverse opinion"
        qualified_rules = [
            r'basis\s+for\s+qualified\s+opinion',
            r'except\s+for\s+the\s+effects\s+of',
            r'subject\s+to\s+the\s+effects\s+of',
            r'qualified\s+opinion',
        ]
        for rule in qualified_rules:
            if re.search(rule, report):
                return "Qualified opinion"
        emphasis_rules = [
            r'emphasis\s+of\s+matter',
            r'without\s+modifying\s+our\s+opinion',
            r'our\s+opinion\s+is\s+not\s+modified',
            r'draw\s+attention\s+to\s+note',
        ]
        for rule in emphasis_rules:
            if re.search(rule, report):
                return "Unqualified with emphasis of matter"
           
 
        not_audited_rules = [
            r'unaudited\s+financial\s+statements',
            r'unaudited\s+account[s]?',
            r'this\s+is\s+an\s+unaudited',
            r'audit\s+exemption',
            r'audit\s+exemptions',
            r'exempted\s+from\s+statutory\s+requirements\s+for\s+audit',
            r'exempt\s+from\s+audit',
            r'not\s+audited',
            r'unaudited'
        ]
 
        for rule in not_audited_rules:
            if re.search(rule, report):
                return "Not audited"
 
 
        clean_rules = [
            r'true\s+and\s+fair\s+view',
            r'present\s+fairly',
            r'properly\s+prepared\s+in\s+accordance',
            r'properly\s+drawn\s+up',
            r'\bin\s+our\s+opinion\b'
        ]
 
        for rule in clean_rules:
            if re.search(rule, report):
                return "Unqualified (clean) audit opinion"

    def detect_yes_no(report, yes_regex, no_regex=None):
        if yes_regex.search(report):
            return "Yes"
        if no_regex and no_regex.search(report):
            return "No"
        return None

    def detect_other_information(report):

        for p in OTHER_INFORMATION_PATTERNS["unable"]:
            if re.search(p, report):
                return "Unable to conclude"

        for p in OTHER_INFORMATION_PATTERNS["yes"]:
            if re.search(p, report):
                return "Yes"

        return "No"
    
    def extract_auditor_year(text):

        for p in AUDITOR_APPOINTMENT_PATTERNS:
            m = re.search(p, text)
            if m:
                return m.group(1)

        return None

    def detect_audit_records(text):
        if AUDIT_RECORDS_NO_REGEX.search(text):
            return "No"
        elif AUDIT_RECORDS_UNABLE_REGEX.search(text):
            return "Unable to conclude"
        elif AUDIT_RECORDS_YES_REGEX.search(text):
            return "Yes"
        return "Not found"
    results["Accounting records properly kept"] = detect_audit_records(report)
    results["Type of audit opinion"] = detect_audit_opinion(report)

    results["Auditing standards"] = "Others"
    for pattern, std in AUDITING_STANDARDS_PATTERNS:
        if re.search(pattern, report):
            results["Auditing standards"] = std
            break

    results["Impairment of assets"] = detect_yes_no(report, IMPAIRMENT_REGEX, IMPAIRMENT_NO_REGEX)
    results["Going concern"] = detect_yes_no(report, GOING_CONCERN_REGEX,GOING_CONCERN_NO_REGEX)
    results["Audit of opening balance"] = detect_yes_no(report, OPENING_BALANCE_REGEX, OPENING_BALANCE_NO_REGEX)
    results["Consolidation or equity accounting"] = detect_yes_no(report, CONSOLIDATION_REGEX, CONSOLIDATION_NO_REGEX)
    results["Ongoing investigation or legal cases"] = detect_yes_no(report, LEGAL_CASE_REGEX, LEGAL_CASE_NO_REGEX)
    results["Material uncertainty relating to going concern"] = detect_yes_no(report, GOING_CONCERN_UNCERTAINTY_REGEX, GOING_CONCERN_UNCERTAINTY_NO_REGEX)
    results["Material misstatement of Other Information"] = detect_other_information(report)
    year = extract_auditor_year(clean_text)
    if year:
        results["Year of appointment of signing auditor"] = year

###############################################################
############### independent auditors' report END ###############
###############################################################

###############################################################
############## Disclosure of Additional Information ###########
###############################################################

    # results["No of employees of the Company"] = 0
    # results["No of employees of the Group"] = 
    # results["Whether the company is a subsidiary"] = 
    # results["UEN of Singapore parent company"] = 
    # results["Does parent file consolidated FS with ACRA"] = 
    # results["Singapore-incorporated parent company"] = 
    # results["Has subsidiary associate JV"] =
    # results["Foreign parent company publishing FS"] = 
    



###############################################################
## Statement of Financial Position, Current And Non-Current ###
###############################################################

#current assets
#     match = re.search(r'(?:Cash\s+and\s+(?:bank\s+(?:balance(?:s)?|deposits?)|cash\s+equivalent(?:s)?))\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', ca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Cash and bank balances, current company label"] =label_only or ""       
#         results["Cash and bank balances, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Cash and bank balances, current company current"] = v1 if v1 else ""
#             results["Cash and bank balances, current company prev"] = v2 if v2 else ""
#             results["Cash and bank balances, current group current"] = ""
#             results["Cash and bank balances, current group prev"] = ""
#         else:
#             results["Cash and bank balances, current group current"] = v1 if v1 else ""
#             results["Cash and bank balances, current group prev"] = v2 if v2 else ""
#             results["Cash and bank balances, current company current"] = v3 if v3 else ""
#             results["Cash and bank balances, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:(?:Trade\s+an(?:d)?\s+other\s+receivable(?:s)?|Trade\s+receivable(?:s)?|Other\s+receivable(?:s)?))\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', receivables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Trade and other receivables (including contract assets), current company label"] =label_only or "" 
#         results["Trade and other receivables (including contract assets), current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Trade and other receivables (including contract assets), current company current"] = v1 if v1 else ""
#             results["Trade and other receivables (including contract assets), current company prev"] = v2 if v2 else ""
#             results["Trade and other receivables (including contract assets), current group current"] = ""
#             results["Trade and other receivables (including contract assets), current group prev"] = ""
#         else:
#             results["Trade and other receivables (including contract assets), current group current"] = v1 if v1 else ""
#             results["Trade and other receivables (including contract assets), current group prev"] = v2 if v2 else ""
#             results["Trade and other receivables (including contract assets), current company current"] = v3 if v3 else ""
#             results["Trade and other receivables (including contract assets), current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:(?:Financial\s+assets\s+\-\s+lease\s+receivable(?:s)?|Finance\s+lease\s+receivable(?:s)?))\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', receivables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Financial assets - lease receivables, current company label"] =label_only or "" 
#         results["Financial assets - lease receivables, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Financial assets - lease receivables, current company current"] = v1 if v1 else ""
#             results["Financial assets - lease receivables, current company prev"] = v2 if v2 else ""
#             results["Financial assets - lease receivables, current group current"] = ""
#             results["Financial assets - lease receivables, current group prev"] = ""
#         else:
#             results["Financial assets - lease receivables, current group current"] = v1 if v1 else ""
#             results["Financial assets - lease receivables, current group prev"] = v2 if v2 else ""
#             results["Financial assets - lease receivables, current company current"] = v3 if v3 else ""
#             results["Financial assets - lease receivables, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Financial\s+assets\s+\-\s+derivatives)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', receivables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Financial assets - derivatives, current company label"] =label_only or "" 
#         results["Financial assets - derivatives, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Financial assets - derivatives, current company current"] = v1 if v1 else ""
#             results["Financial assets - derivatives, current company prev"] = v2 if v2 else ""
#             results["Financial assets - derivatives, current group current"] = ""
#             results["Financial assets - derivatives, current group prev"] = ""
#         else:
#             results["Financial assets - derivatives, current group current"] = v1 if v1 else ""
#             results["Financial assets - derivatives, current group prev"] = v2 if v2 else ""
#             results["Financial assets - derivatives, current company current"] = v3 if v3 else ""
#             results["Financial assets - derivatives, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Financial\s+assets\s+\-\s+at\s+fair\s+value\s+through\s+profit\s+or\s+loss)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', receivables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Financial assets - at fair value through profit or loss, current company label"] =label_only or "" 
#         results["Financial assets - at fair value through profit or loss, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Financial assets - at fair value through profit or loss, current company current"] = v1 if v1 else ""
#             results["Financial assets - at fair value through profit or loss, current company prev"] = v2 if v2 else ""
#             results["Financial assets - at fair value through profit or loss, current group current"] = ""
#             results["Financial assets - at fair value through profit or loss, current group prev"] = ""
#         else:
#             results["Financial assets - at fair value through profit or loss, current group current"] = v1 if v1 else ""
#             results["Financial assets - at fair value through profit or loss, current group prev"] = v2 if v2 else ""
#             results["Financial assets - at fair value through profit or loss, current company current"] = v3 if v3 else ""
#             results["Financial assets - at fair value through profit or loss, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Other\s+financial\s+assets|Prepaid\s+lease\s+payments|Right\-of\-use\s+assets|Other\s+assets)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', ca_text, re.IGNORECASE)
#     if not match:
#         match = re.search(r'(?:Other\s*non[\s\-\u2011–—−]*financial\s*assets|Other\s*current\s*assets|Prepayments)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', ca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Other financial assets, current company label"] =label_only or "" 
#         results["Other financial assets, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Other financial assets, current company current"] = v1 if v1 else ""
#             results["Other financial assets, current company prev"] = v2 if v2 else ""
#             results["Other financial assets, current group current"] = ""
#             results["Other financial assets, current group prev"] = ""
#         else:
#             results["Other financial assets, current group current"] = v1 if v1 else ""
#             results["Other financial assets, current group prev"] = v2 if v2 else ""
#             results["Other financial assets, current company current"] = v3 if v3 else ""
#             results["Other financial assets, current company prev"] = v4 if v4 else ""

#     match = re.search(r'Inventories(?:,\s*at\s+cost)?\s+\-\s+development\s+propert(?:y|ies)?\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', ca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Inventories - development properties, current company label"] =label_only or "" 
#         results["Inventories - development properties, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Inventories - development properties, current company current"] = v1 if v1 else ""
#             results["Inventories - development properties, current company prev"] = v2 if v2 else ""
#             results["Inventories - development properties, current group current"] = ""
#             results["Inventories - development properties, current group prev"] = ""
#         else:
#             results["Inventories - development properties, current group current"] = v1 if v1 else ""
#             results["Inventories - development properties, current group prev"] = v2 if v2 else ""
#             results["Inventories - development properties, current company current"] = v3 if v3 else ""
#             results["Inventories - development properties, current company prev"] = v4 if v4 else ""
    
#     match = re.search(r'(?:Inventories(?:(?!\s+\-\s+development\s+properties).)*(?:,\s*at\s+cost)?(?:\s+\-\s+others)?)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', ca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Inventories - others, current company label"] =label_only or "" 
#         results["Inventories - others, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Inventories - others, current company current"] = v1 if v1 else ""
#             results["Inventories - others, current company prev"] = v2 if v2 else ""
#             results["Inventories - others, current group current"] = ""
#             results["Inventories - others, current group prev"] = ""
#         else:
#             results["Inventories - others, current group current"] = v1 if v1 else ""
#             results["Inventories - others, current group prev"] = v2 if v2 else ""
#             results["Inventories - others, current company current"] = v3 if v3 else ""
#             results["Inventories - others, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Other\s+non\-financial\s+assets)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', ca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Other non-financial assets, current company label"] =label_only or "" 
#         results["Other non-financial assets, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Other non-financial assets, current company current"] = v1 if v1 else ""
#             results["Other non-financial assets, current company prev"] = v2 if v2 else ""
#             results["Other non-financial assets, current group current"] = ""
#             results["Other non-financial assets, current group prev"] = ""
#         else:
#             results["Other non-financial assets, current group current"] = v1 if v1 else ""
#             results["Other non-financial assets, current group prev"] = v2 if v2 else ""
#             results["Other non-financial assets, current company current"] = v3 if v3 else ""
#             results["Other non-financial assets, current company prev"] = v4 if v4 else ""

#     # Specifically for "Total trade and other receivables" in SOFP (CA section)
#     match = re.search(r'(?:(?:Total\s*)?Trade\s*an(?:d)?\s*other\s*receivable(?:s)?(?:\s*\(includ(?:ing|ive)\s*of\s*contract\s*assets\))?)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', ca_text, re.IGNORECASE)
#     if match:
#         results["Total trade and other receivables, current note"] = match.group(1) or ""
#         v1, v2, v3, v4 = map(normalize, [match.group(2), match.group(3), match.group(4), match.group(5)])
#         if results.get("Nature of financial statements") == "company":
#             results["Total trade and other receivables, current and non-current company current"] = v1 if v1 else ""
#             results["Total trade and other receivables, current and non-current company prev"] = v2 if v1 else ""
#         else:
#             results["Total trade and other receivables, current and non-current group current"] = v1 if v1 else ""
#             results["Total trade and other receivables, current and non-current group prev"] = v2 if v1 else ""
#             results["Total trade and other receivables, current and non-current company current"] = v3 if v1 else ""
#             results["Total trade and other receivables, current and non-current company prev"] = v4 if v1 else ""
#     match = re.search(r'(?:Non\-current\s+assets\s+or\s+disposal\s+groups\s+classified\s+as\s+held\s+for\s+sale\s+or\s+as\s+held\s+for\s+distribution\s+to\s+owners)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', payables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Non-current assets or disposal groups classified as held for sale or as held for distribution to owners company label"] =label_only or "" 
#         results["Non-current assets or disposal groups classified as held for sale or as held for distribution to owners note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Non-current assets or disposal groups classified as held for sale or as held for distribution to owners company current"] = v1 if v1 else ""
#             results["Non-current assets or disposal groups classified as held for sale or as held for distribution to owners company prev"] = v2 if v2 else ""
#             results["Non-current assets or disposal groups classified as held for sale or as held for distribution to owners group current"] = ""
#             results["Non-current assets or disposal groups classified as held for sale or as held for distribution to owners group prev"] = ""
#         else:
#             results["Non-current assets or disposal groups classified as held for sale or as held for distribution to owners group current"] = v1 if v1 else ""
#             results["Non-current assets or disposal groups classified as held for sale or as held for distribution to owners group prev"] = v2 if v2 else ""
#             results["Non-current assets or disposal groups classified as held for sale or as held for distribution to owners company current"] = v3 if v3 else ""
#             results["Non-current assets or disposal groups classified as held for sale or as held for distribution to owners company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:(?:Sub)?total\s+current\s+assets)\s*(\d{1,2}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[–—−\-])\s*([\(]?[\d,]+[\)]?|[–—−\-])?(?:\s*([\(]?[\d,]+[\)]?|[–—−\-]))?(?:\s*([\(]?[\d,]+[\)]?|[–—−\-]))?', ca_text, re.IGNORECASE)
#     if match:
#         results["Total current assets note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         if results.get("Nature of financial statements") == "company":
#             results["Total current assets company current"] = v1 if v1 else ""
#             results["Total current assets company prev"] = v2 if v2 else ""
#             results["Total current assets group current"] = ""
#             results["Total current assets group prev"] = ""
#         else:
#             results["Total current assets group current"] = v1 if v1 else ""
#             results["Total current assets group prev"] = v2 if v2 else ""
#             results["Total current assets company current"] = v3 if v3 else ""
#             results["Total current assets company prev"] = v4 if v4 else ""

# #non current assets
#     match = re.search(r'(?:(?:Trade\s+an(?:d)?\s+other\s+receivable(?:s)?|Trade\s+receivable(?:s)?|Other\s+receivable(?:s)?))\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Trade and other receivables (including contract assets and restricted cash and bank balance), non-current company label"] =label_only or "" 
#         results["Trade and other receivables (including contract assets and restricted cash and bank balance), non-current note"] = match.group(1) or ""
        
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Trade and other receivables (including contract assets and restricted cash and bank balance), non-current company current"] = v1 if v1 else ""
#             results["Trade and other receivables (including contract assets and restricted cash and bank balance), non-current company prev"] = v2 if v2 else ""
#             results["Trade and other receivables (including contract assets and restricted cash and bank balance), non-current group current"] = ""
#             results["Trade and other receivables (including contract assets and restricted cash and bank balance), non-current group prev"] = ""
#         else:
#             results["Trade and other receivables (including contract assets and restricted cash and bank balance), non-current group current"] = v1 if v1 else ""
#             results["Trade and other receivables (including contract assets and restricted cash and bank balance), non-current group prev"] = v2 if v2 else ""
#             results["Trade and other receivables (including contract assets and restricted cash and bank balance), non-current company current"] = v3 if v3 else ""
#             results["Trade and other receivables (including contract assets and restricted cash and bank balance), non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:(?:Financial\s+assets\s+\-\s+lease\s+receivable(?:s)?|Finance\s+lease\s+receivable(?:s)?))\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Financial assets - lease receivables, non-current company label"] =label_only or "" 
#         results["Financial assets - lease receivables, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Financial assets - lease receivables, non-current company current"] = v1 if v1 else ""
#             results["Financial assets - lease receivables, non-current company prev"] = v2 if v2 else ""
#             results["Financial assets - lease receivables, non-current group current"] = ""
#             results["Financial assets - lease receivables, non-current group prev"] = ""
#         else:
#             results["Financial assets - lease receivables, non-current group current"] = v1 if v1 else ""
#             results["Financial assets - lease receivables, non-current group prev"] = v2 if v2 else ""
#             results["Financial assets - lease receivables, non-current company current"] = v3 if v3 else ""
#             results["Financial assets - lease receivables, non-current company prev"] = v4 if v4 else ""
#     match = re.search(r'(?:Financial\s+assets\s+\-\s+derivatives)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Financial assets - derivatives, non-current company label"] =label_only or "" 
#         results["Financial assets - derivatives, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Financial assets - derivatives, non-current company current"] = v1 if v1 else ""
#             results["Financial assets - derivatives, non-current company prev"] = v2 if v2 else ""
#             results["Financial assets - derivatives, non-current group current"] = ""
#             results["Financial assets - derivatives, non-current group prev"] = ""
#         else:
#             results["Financial assets - derivatives, non-current group current"] = v1 if v1 else ""
#             results["Financial assets - derivatives, non-current group prev"] = v2 if v2 else ""
#             results["Financial assets - derivatives, non-current company current"] = v3 if v3 else ""
#             results["Financial assets - derivatives, non-current company prev"] = v4 if v4 else ""
#     match = re.search(r'(?:Financial\s+assets\s+\-\s+at\s+fair\s+value\s+through\s+profit\s+or\s+loss)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Financial assets - at fair value through profit or loss, non-current company label"] =label_only or "" 
#         results["Financial assets - at fair value through profit or loss, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Financial assets - at fair value through profit or loss, non-current company current"] = v1 if v1 else ""
#             results["Financial assets - at fair value through profit or loss, non-current company prev"] = v2 if v2 else ""
#             results["Financial assets - at fair value through profit or loss, non-current group current"] = ""
#             results["Financial assets - at fair value through profit or loss, non-current group prev"] = ""
#         else:
#             results["Financial assets - at fair value through profit or loss, non-current group current"] = v1 if v1 else ""
#             results["Financial assets - at fair value through profit or loss, non-current group prev"] = v2 if v2 else ""
#             results["Financial assets - at fair value through profit or loss, non-current company current"] = v3 if v3 else ""
#             results["Financial assets - at fair value through profit or loss, non-current company prev"] = v4 if v4 else ""
#     match = re.search(r'(?:Other\s+financial\s+assets|Prepaid\s+lease\s+payments|Right\-of\-use\s+assets|Other\s+assets)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if not match:
#         match = re.search(r'(?:Other\s+non\-financial\s+assets|Prepayments)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Other financial assets, non-current company label"] =label_only or "" 
#         results["Other financial assets, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Other financial assets, non-current company current"] = v1 if v1 else ""
#             results["Other financial assets, non-current company prev"] = v2 if v2 else ""
#             results["Other financial assets, non-current group current"] = ""
#             results["Other financial assets, non-current group prev"] = ""
#         else:
#             results["Other financial assets, non-current group current"] = v1 if v1 else ""
#             results["Other financial assets, non-current group prev"] = v2 if v2 else ""
#             results["Other financial assets, non-current company current"] = v3 if v3 else ""
#             results["Other financial assets, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Property,\s+plant\s+and\s+equipment|Plant\s+and\s+equipment)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Property, plant and equipment, non-current company label"] =label_only or "" 
#         results["Property, plant and equipment, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Property, plant and equipment, non-current company current"] = v1 if v1 else ""
#             results["Property, plant and equipment, non-current company prev"] = v2 if v2 else ""
#             results["Property, plant and equipment, non-current group current"] = ""
#             results["Property, plant and equipment, non-current group prev"] = ""
#         else:
#             results["Property, plant and equipment, non-current group current"] = v1 if v1 else ""
#             results["Property, plant and equipment, non-current group prev"] = v2 if v2 else ""
#             results["Property, plant and equipment, non-current company current"] = v3 if v3 else ""
#             results["Property, plant and equipment, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Investment\s+properties)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Investment properties, non-current company label"] =label_only or "" 
#         results["Investment properties, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Investment properties, non-current company current"] = v1 if v1 else ""
#             results["Investment properties, non-current company prev"] = v2 if v2 else ""
#             results["Investment properties, non-current group current"] = ""
#             results["Investment properties, non-current group prev"] = ""
#         else:
#             results["Investment properties, non-current group current"] = v1 if v1 else ""
#             results["Investment properties, non-current group prev"] = v2 if v2 else ""
#             results["Investment properties, non-current company current"] = v3 if v3 else ""
#             results["Investment properties, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Goodwill)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Goodwill, non-current company label"] =label_only or "" 
#         results["Goodwill, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Goodwill, non-current company current"] = v1 if v1 else ""
#             results["Goodwill, non-current company prev"] = v2 if v2 else ""
#             results["Goodwill, non-current group current"] = ""
#             results["Goodwill, non-current group prev"] = ""
#         else:
#             results["Goodwill, non-current group current"] = v1 if v1 else ""
#             results["Goodwill, non-current group prev"] = v2 if v2 else ""
#             results["Goodwill, non-current company current"] = v3 if v3 else ""
#             results["Goodwill, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Intangible\s+assets?)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Intangible assets (excluding goodwill), non-current company label"] =label_only or "" 
#         results["Intangible assets (excluding goodwill), non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Intangible assets (excluding goodwill), non-current company current"] = v1 if v1 else ""
#             results["Intangible assets (excluding goodwill), non-current company prev"] = v2 if v2 else ""
#             results["Intangible assets (excluding goodwill), non-current group current"] = ""
#             results["Intangible assets (excluding goodwill), non-current group prev"] = ""
#         else:
#             results["Intangible assets (excluding goodwill), non-current group current"] = v1 if v1 else ""
#             results["Intangible assets (excluding goodwill), non-current group prev"] = v2 if v2 else ""
#             results["Intangible assets (excluding goodwill), non-current company current"] = v3 if v3 else ""
#             results["Intangible assets (excluding goodwill), non-current company prev"] = v4 if v4 else ""

#     invest_matches = re.finditer(r'(?:Investments?\s+in\s+subsidiar(?:y|ies)|Investments?\s+in\s+associate\s+(?:company|companies)|Associates?|Subsidiaries?)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
    
#     def _parse_v(v):
#         if not v or v == '-': return 0
#         v = v.replace(',', '').replace('(', '-').replace(')', '')
#         try: return int(float(v))
#         except: return 0

#     _labels = set()
#     _notes = set()

#     rows = []

#     _gc, _gp, _cc, _cp = 0, 0, 0, 0
#     _found = False

#     for m in invest_matches:
#         _found = True

#         full_match = m.group(0)

#         label = re.sub(r'[\d,()\-\s]+$', '', full_match).strip()
#         label = re.sub(r'\s+', ' ', label)

#         if label:
#             _labels.add(label)

#         if m.group(1):
#             _notes.add(m.group(1))

#         v1, v2, v3, v4 = m.group(2), m.group(3), m.group(4), m.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])

#         gc = gp = cc = cp = 0

#         if results.get("Nature of financial statements") == "company":
#             cc = _parse_v(v1)
#             cp = _parse_v(v2)
#         else:
#             gc = _parse_v(v1)
#             gp = _parse_v(v2)
#             cc = _parse_v(v3)
#             cp = _parse_v(v4)
#         rows.append({
#             "label": label,
#             "group_current": gc,
#             "group_previous": gp,
#             "company_current": cc,
#             "company_previous": cp,
#         })
#         _gc += gc
#         _gp += gp
#         _cc += cc
#         _cp += cp
    
#     if rows:
#         footnotes["investments_in_subsidiaries_joint_ventures_and_associates_nc"] = rows


#     if _found:
#         results["Investments in subsidiaries, joint ventures and associates, non-current company label"] = " | ".join(sorted(_labels))
#         results["Investments in subsidiaries, joint ventures and associates, non-current note"] = ", ".join(sorted(_notes, key=int))
#         results["Investments in subsidiaries, joint ventures and associates, non-current group current"] = f"{_gc:,}" if _gc != 0 else ""
#         results["Investments in subsidiaries, joint ventures and associates, non-current group prev"] = f"{_gp:,}" if _gp != 0 else ""
#         results["Investments in subsidiaries, joint ventures and associates, non-current company current"] = f"{_cc:,}" if _cc != 0 else ""
#         results["Investments in subsidiaries, joint ventures and associates, non-current company prev"] = f"{_cp:,}" if _cp != 0 else ""
        
#     match = re.search(r'(?:Deferred\s+tax\s+asset(?:s)?(?!\s+and\s+liabilities))\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Deferred tax assets, non-current company label"] =label_only or "" 
#         results["Deferred tax assets, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         if results.get('Deferred tax assets, non-current note') and v1 and v1.startswith(','):
#             v1 = results['Deferred tax assets, non-current note'] + v1
#             results['Deferred tax assets, non-current note'] = ''
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Deferred tax assets, non-current company current"] = v1 if v1 else ""
#             results["Deferred tax assets, non-current company prev"] = v2 if v2 else ""
#             results["Deferred tax assets, non-current group current"] = ""
#             results["Deferred tax assets, non-current group prev"] = ""
#         else:
#             results["Deferred tax assets, non-current group current"] = v1 if v1 else ""
#             results["Deferred tax assets, non-current group prev"] = v2 if v2 else ""
#             results["Deferred tax assets, non-current company current"] = v3 if v3 else ""
#             results["Deferred tax assets, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Other\s*non[\s\-\u2011\u2013]*financial\s*assets|Other\s*current\s*assets|Other\s*non[\s\-\u2011\u2013]*current\s*assets)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', nca_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Other non-financial assets, non-current company label"] =label_only or "" 
#         results["Other non-financial assets, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Other non-financial assets, non-current company current"] = v1 if v1 else ""
#             results["Other non-financial assets, non-current company prev"] = v2 if v2 else ""
#             results["Other non-financial assets, non-current group current"] = ""
#             results["Other non-financial assets, non-current group prev"] = ""
#         else:
#             results["Other non-financial assets, non-current group current"] = v1 if v1 else ""
#             results["Other non-financial assets, non-current group prev"] = v2 if v2 else ""
#             results["Other non-financial assets, non-current company current"] = v3 if v3 else ""
#             results["Other non-financial assets, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:(?:Sub)?total\s+non\-current\s+assets)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', nca_text, re.IGNORECASE)
#     if match:
#         results["Total non-current assets note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         if results.get("Nature of financial statements") == "company":
#             results["Total non-current assets company current"] = v1 if v1 else ""
#             results["Total non-current assets company prev"] = v2 if v2 else ""
#             results["Total non-current assets group current"] = ""
#             results["Total non-current assets group prev"] = ""
#         else:
#             results["Total non-current assets group current"] = v1 if v1 else ""
#             results["Total non-current assets group prev"] = v2 if v2 else ""
#             results["Total non-current assets company current"] = v3 if v3 else ""
#             results["Total non-current assets company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Total\s+assets)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
#     if match:
#         results["Total assets note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         if results.get("Nature of financial statements") == "company":
#             results["Total assets company current"] = v1 if v1 else ""
#             results["Total assets company prev"] = v2 if v2 else ""
#             results["Total assets group current"] = ""
#             results["Total assets group prev"] = ""
#         else:
#             results["Total assets group current"] = v1 if v1 else ""
#             results["Total assets group prev"] = v2 if v2 else ""
#             results["Total assets company current"] = v3 if v3 else ""
#             results["Total assets company prev"] = v4 if v4 else ""

#     p_match = re.search(r'(?:Trade\s+an(?:d)?\s+other\s+payable(?:s)?|Trade\s+payable(?:s)?|Other\s+payable(?:s)?)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', cl_text, re.IGNORECASE)
#     c_match = re.search(r'(?:Contract\s+liabilit(?:y|ies))\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', cl_text, re.IGNORECASE)
    
#     if p_match or c_match:
#         pv1 = parse_financial_val(p_match.group(2)) if p_match else 0
#         pv2 = parse_financial_val(p_match.group(3)) if p_match and p_match.group(3) else 0
#         pv3 = parse_financial_val(p_match.group(4)) if p_match and p_match.group(4) else 0
#         pv4 = parse_financial_val(p_match.group(5)) if p_match and p_match.group(5) else 0
        
#         cv1 = parse_financial_val(c_match.group(2)) if c_match else 0
#         cv2 = parse_financial_val(c_match.group(3)) if c_match and c_match.group(3) else 0
#         cv3 = parse_financial_val(c_match.group(4)) if c_match and c_match.group(4) else 0
#         cv4 = parse_financial_val(c_match.group(5)) if c_match and c_match.group(5) else 0
        
#         v1_val, v2_val, v3_val, v4_val = pv1 + cv1, pv2 + cv2, pv3 + cv3, pv4 + cv4
#         v1 = format_financial_val(v1_val) if (p_match or c_match) else ""
#         v2 = format_financial_val(v2_val) if (p_match or c_match) else ""
#         v3 = format_financial_val(v3_val) if (p_match or c_match) else ""
#         v4 = format_financial_val(v4_val) if (p_match or c_match) else ""
        
#         notes = []
#         if p_match and p_match.group(1): notes.append(p_match.group(1))
#         if c_match and c_match.group(1): notes.append(c_match.group(1))
#         note_str = ", ".join(notes)
        
#         if p_match and c_match:
#             label = "Contract liabilities/Trade and other payables"
#         elif p_match:
#             label = re.sub(r'[\d,()\-\s]+$', '', p_match.group(0)).strip()
#         else:
#             label = re.sub(r'[\d,()\-\s]+$', '', c_match.group(0)).strip()
            
#         results["Trade and other payables (including contract liabilities), current company label"] = label
#         results["Trade and other payables (including contract liabilities), current note"] = note_str
        
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Trade and other payables (including contract liabilities), current company current"] = v1
#             results["Trade and other payables (including contract liabilities), current company prev"] = v2
#             results["Trade and other payables (including contract liabilities), current group current"] = ""
#             results["Trade and other payables (including contract liabilities), current group prev"] = ""
#         else:
#             results["Trade and other payables (including contract liabilities), current group current"] = v1
#             results["Trade and other payables (including contract liabilities), current group prev"] = v2
#             results["Trade and other payables (including contract liabilities), current company current"] = v3
#             results["Trade and other payables (including contract liabilities), current company prev"] = v4

#     match = re.search(r'(?:Loans\s+and\s+borrowings|Bank\s+loans)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', cl_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Loans and borrowings, current company label"] =label_only or ""
#         results["Loans and borrowings, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Loans and borrowings, current company current"] = v1 if v1 else ""
#             results["Loans and borrowings, current company prev"] = v2 if v2 else ""
#             results["Loans and borrowings, current group current"] = ""
#             results["Loans and borrowings, current group prev"] = ""
#         else:
#             results["Loans and borrowings, current group current"] = v1 if v1 else ""
#             results["Loans and borrowings, current group prev"] = v2 if v2 else ""
#             results["Loans and borrowings, current company current"] = v3 if v3 else ""
#             results["Loans and borrowings, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Financial\s+liabilities\s+\-\s+derivatives\s+and\s+at\s+fair\s+value\s+through\s+profit\s+or\s+loss)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', cl_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Financial liabilities - derivatives and at fair value through profit or loss, current company label"] =label_only or ""
#         results["Financial liabilities - derivatives and at fair value through profit or loss, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Financial liabilities - derivatives and at fair value through profit or loss, current company current"] = v1 if v1 else ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, current company prev"] = v2 if v2 else ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, current group current"] = ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, current group prev"] = ""
#         else:
#             results["Financial liabilities - derivatives and at fair value through profit or loss, current group current"] = v1 if v1 else ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, current group prev"] = v2 if v2 else ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, current company current"] = v3 if v3 else ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Financial\s+liabilities\s+\-\s+lease\s+liabilities|Lease\s+liabilities)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', cl_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Financial liabilities - lease liabilities, current company label"] =label_only or ""
#         results["Financial liabilities - lease liabilities, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Financial liabilities - lease liabilities, current company current"] = v1 if v1 else ""
#             results["Financial liabilities - lease liabilities, current company prev"] = v2 if v2 else ""
#             results["Financial liabilities - lease liabilities, current group current"] = ""
#             results["Financial liabilities - lease liabilities, current group prev"] = ""
#         else:
#             results["Financial liabilities - lease liabilities, current group current"] = v1 if v1 else ""
#             results["Financial liabilities - lease liabilities, current group prev"] = v2 if v2 else ""
#             results["Financial liabilities - lease liabilities, current company current"] = v3 if v3 else ""
#             results["Financial liabilities - lease liabilities, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Other\s+financial\s+liabilities)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', cl_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Other financial liabilities, current company label"] =label_only or ""
#         results["Other financial liabilities, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Other financial liabilities, current company current"] = v1 if v1 else ""
#             results["Other financial liabilities, current company prev"] = v2 if v2 else ""
#             results["Other financial liabilities, current group current"] = ""
#             results["Other financial liabilities, current group prev"] = ""
#         else:
#             results["Other financial liabilities, current group current"] = v1 if v1 else ""
#             results["Other financial liabilities, current group prev"] = v2 if v2 else ""
#             results["Other financial liabilities, current company current"] = v3 if v3 else ""
#             results["Other financial liabilities, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Income\s+tax\s+liabilities|Income\s+tax\s+payable)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?\(?\d[\d,]*\)?[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', cl_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Income tax liabilities, current company label"] =label_only or ""
#         results["Income tax liabilities, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Income tax liabilities, current company current"] = v1 if v1 else ""
#             results["Income tax liabilities, current company prev"] = v2 if v2 else ""
#             results["Income tax liabilities, current group current"] = ""
#             results["Income tax liabilities, current group prev"] = ""
#         else:
#             results["Income tax liabilities, current group current"] = v1 if v1 else ""
#             results["Income tax liabilities, current group prev"] = v2 if v2 else ""
#             results["Income tax liabilities, current company current"] = v3 if v3 else ""
#             results["Income tax liabilities, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Provisions|Provision\s+for\s+restoration\s+costs|Provision)\s*(\d{1,2})?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', cl_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Provisions (excluding income tax liabilities), current company label"] =label_only or ""
#         results["Provisions (excluding income tax liabilities), current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Provisions (excluding income tax liabilities), current company current"] = v1 if v1 else ""
#             results["Provisions (excluding income tax liabilities), current company prev"] = v2 if v2 else ""
#             results["Provisions (excluding income tax liabilities), current group current"] = ""
#             results["Provisions (excluding income tax liabilities), current group prev"] = ""
#         else:
#             results["Provisions (excluding income tax liabilities), current group current"] = v1 if v1 else ""
#             results["Provisions (excluding income tax liabilities), current group prev"] = v2 if v2 else ""
#             results["Provisions (excluding income tax liabilities), current company current"] = v3 if v3 else ""
#             results["Provisions (excluding income tax liabilities), current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Other\s+non\-financial\s+liabilities)\s*(\d{1,2})?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', cl_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Other non-financial liabilities, current company label"] =label_only or ""
#         results["Other non-financial liabilities, current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Other non-financial liabilities, current company current"] = v1 if v1 else ""
#             results["Other non-financial liabilities, current company prev"] = v2 if v2 else ""
#             results["Other non-financial liabilities, current group current"] = ""
#             results["Other non-financial liabilities, current group prev"] = ""
#         else:
#             results["Other non-financial liabilities, current group current"] = v1 if v1 else ""
#             results["Other non-financial liabilities, current group prev"] = v2 if v2 else ""
#             results["Other non-financial liabilities, current company current"] = v3 if v3 else ""
#             results["Other non-financial liabilities, current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Liabilities\s+included\s+in\s+disposal\s+groups\s+classified\s+as\s+held\s+for\s+sale)\s*(\d{1,2})?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', text_content, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Liabilities included in disposal groups classified as held for sale company label"] =label_only or ""
#         results["Liabilities included in disposal groups classified as held for sale note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Liabilities included in disposal groups classified as held for sale company current"] = v1 if v1 else ""
#             results["Liabilities included in disposal groups classified as held for sale company prev"] = v2 if v2 else ""
#             results["Liabilities included in disposal groups classified as held for sale group current"] = ""
#             results["Liabilities included in disposal groups classified as held for sale group prev"] = ""
#         else:
#             results["Liabilities included in disposal groups classified as held for sale group current"] = v1 if v1 else ""
#             results["Liabilities included in disposal groups classified as held for sale group prev"] = v2 if v2 else ""
#             results["Liabilities included in disposal groups classified as held for sale company current"] = v3 if v3 else ""
#             results["Liabilities included in disposal groups classified as held for sale company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Total\s*current\s*liabilities)\s*(\d{1,2})?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', cl_text, re.IGNORECASE)
#     if match:
#         results["Total current liabilities note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
        
#         if results.get("Nature of financial statements") == "company":
#             results["Total current liabilities company current"] = v1 if v1 else ""
#             results["Total current liabilities company prev"] = v2 if v2 else ""
#             results["Total current liabilities group current"] = ""
#             results["Total current liabilities group prev"] = ""
#         else:
#             results["Total current liabilities group current"] = v1 if v1 else ""
#             results["Total current liabilities group prev"] = v2 if v2 else ""
#             results["Total current liabilities company current"] = v3 if v3 else ""
#             results["Total current liabilities company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:(?:Trade\s+an(?:d)?\s+other\s+payable(?:s)?|Trade\s+payable(?:s)?|Other\s+payable(?:s)?))\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', payables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Trade and other payables (including contract liabilities), non-current company label"] =label_only or ""
#         results["Trade and other payables (including contract liabilities), non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Trade and other payables (including contract liabilities), non-current company current"] = v1 if v1 else ""
#             results["Trade and other payables (including contract liabilities), non-current company prev"] = v2 if v2 else ""
#             results["Trade and other payables (including contract liabilities), non-current group current"] = ""
#             results["Trade and other payables (including contract liabilities), non-current group prev"] = ""
#         else:
#             results["Trade and other payables (including contract liabilities), non-current group current"] = v1 if v1 else ""
#             results["Trade and other payables (including contract liabilities), non-current group prev"] = v2 if v2 else ""
#             results["Trade and other payables (including contract liabilities), non-current company current"] = v3 if v3 else ""
#             results["Trade and other payables (including contract liabilities), non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Loans\s+and\s+borrowings|Bank\s+loans)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', payables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Loans and borrowings, non-current company label"] =label_only or ""
#         results["Loans and borrowings, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Loans and borrowings, non-current company current"] = v1 if v1 else ""
#             results["Loans and borrowings, non-current company prev"] = v2 if v2 else ""
#             results["Loans and borrowings, non-current group current"] = ""
#             results["Loans and borrowings, non-current group prev"] = ""
#         else:
#             results["Loans and borrowings, non-current group current"] = v1 if v1 else ""
#             results["Loans and borrowings, non-current group prev"] = v2 if v2 else ""
#             results["Loans and borrowings, non-current company current"] = v3 if v3 else ""
#             results["Loans and borrowings, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Financial\s+liabilities\s+\-\s+derivatives\s+and\s+at\s+fair\s+value\s+through\s+profit\s+or\s+loss)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', payables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Financial liabilities - derivatives and at fair value through profit or loss, non-current company label"] =label_only or ""
#         results["Financial liabilities - derivatives and at fair value through profit or loss, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Financial liabilities - derivatives and at fair value through profit or loss, non-current company current"] = v1 if v1 else ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, non-current company prev"] = v2 if v2 else ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, non-current group current"] = ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, non-current group prev"] = ""
#         else:
#             results["Financial liabilities - derivatives and at fair value through profit or loss, non-current group current"] = v1 if v1 else ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, non-current group prev"] = v2 if v2 else ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, non-current company current"] = v3 if v3 else ""
#             results["Financial liabilities - derivatives and at fair value through profit or loss, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Financial\s+liabilities\s+\-\s+lease\s+liabilities|Lease\s+liabilities)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', ncl_text if ncl_text else payables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Financial liabilities - lease liabilities, non-curren company label"] =label_only or ""
#         results["Financial liabilities - lease liabilities, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Financial liabilities - lease liabilities, non-current company current"] = v1 if v1 else ""
#             results["Financial liabilities - lease liabilities, non-current company prev"] = v2 if v2 else ""
#             results["Financial liabilities - lease liabilities, non-current group current"] = ""
#             results["Financial liabilities - lease liabilities, non-current group prev"] = ""
#         else:
#             results["Financial liabilities - lease liabilities, non-current group current"] = v1 if v1 else ""
#             results["Financial liabilities - lease liabilities, non-current group prev"] = v2 if v2 else ""
#             results["Financial liabilities - lease liabilities, non-current company current"] = v3 if v3 else ""
#             results["Financial liabilities - lease liabilities, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Other\s+financial\s+liabilities)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', payables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Other financial liabilities, non-current company label"] =label_only or ""
#         results["Other financial liabilities, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Other financial liabilities, non-current company current"] = v1 if v1 else ""
#             results["Other financial liabilities, non-current company prev"] = v2 if v2 else ""
#             results["Other financial liabilities, non-current group current"] = ""
#             results["Other financial liabilities, non-current group prev"] = ""
#         else:
#             results["Other financial liabilities, non-current group current"] = v1 if v1 else ""
#             results["Other financial liabilities, non-current group prev"] = v2 if v2 else ""
#             results["Other financial liabilities, non-current company current"] = v3 if v3 else ""
#             results["Other financial liabilities, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Deferred\s*tax\s*(?:liabilities|liability)(?!\s*and\s*assets))\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', payables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Deferred tax liabilities, non-current company label"] =label_only or ""
#         results["Deferred tax liabilities, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Deferred tax liabilities, non-current company current"] = v1 if v1 else ""
#             results["Deferred tax liabilities, non-current company prev"] = v2 if v2 else ""
#             results["Deferred tax liabilities, non-current group current"] = ""
#             results["Deferred tax liabilities, non-current group prev"] = ""
#         else:
#             results["Deferred tax liabilities, non-current group current"] = v1 if v1 else ""
#             results["Deferred tax liabilities, non-current group prev"] = v2 if v2 else ""
#             results["Deferred tax liabilities, non-current company current"] = v3 if v3 else ""
#             results["Deferred tax liabilities, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Provisions|Provision\s+for\s+restoration\s+costs|Provision)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', payables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Provisions (including non-current income tax liabilities), non-current company label"] =label_only or ""
#         results["Provisions (including non-current income tax liabilities), non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Provisions (including non-current income tax liabilities), non-current company current"] = v1 if v1 else ""
#             results["Provisions (including non-current income tax liabilities), non-current company prev"] = v2 if v2 else ""
#             results["Provisions (including non-current income tax liabilities), non-current group current"] = ""
#             results["Provisions (including non-current income tax liabilities), non-current group prev"] = ""
#         else:
#             results["Provisions (including non-current income tax liabilities), non-current group current"] = v1 if v1 else ""
#             results["Provisions (including non-current income tax liabilities), non-current group prev"] = v2 if v2 else ""
#             results["Provisions (including non-current income tax liabilities), non-current company current"] = v3 if v3 else ""
#             results["Provisions (including non-current income tax liabilities), non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Other\s*non[\s\-\u2011–—−]*financial\s*liabilities)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', payables_note_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Other non-financial liabilities, non-current company label"] =label_only or ""
#         results["Other non-financial liabilities, non-current note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Other non-financial liabilities, non-current company current"] = v1 if v1 else ""
#             results["Other non-financial liabilities, non-current company prev"] = v2 if v2 else ""
#             results["Other non-financial liabilities, non-current group current"] = ""
#             results["Other non-financial liabilities, non-current group prev"] = ""
#         else:
#             results["Other non-financial liabilities, non-current group current"] = v1 if v1 else ""
#             results["Other non-financial liabilities, non-current group prev"] = v2 if v2 else ""
#             results["Other non-financial liabilities, non-current company current"] = v3 if v3 else ""
#             results["Other non-financial liabilities, non-current company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:(?:Sub)?total\s*non[\s\-\u2011–—−]*current\s*liabilities)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', ncl_text if ncl_text else payables_note_text, re.IGNORECASE)
#     if match:
#         results["Total non-current liabilities note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         if results.get("Nature of financial statements") == "company":
#             results["Total non-current liabilities company current"] = v1 if v1 else ""
#             results["Total non-current liabilities company prev"] = v2 if v2 else ""
#             results["Total non-current liabilities group current"] = ""
#             results["Total non-current liabilities group prev"] = ""
#         else:
#             results["Total non-current liabilities group current"] = v1 if v1 else ""
#             results["Total non-current liabilities group prev"] = v2 if v2 else ""
#             results["Total non-current liabilities company current"] = v3 if v3 else ""
#             results["Total non-current liabilities company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Total\s+liabilities)\s*(\d{1,2})?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', text_content, re.IGNORECASE)
#     if match:
#         results["Total liabilities note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         if results.get("Nature of financial statements") == "company":
#             results["Total liabilities company current"] = v1 if v1 else ""
#             results["Total liabilities company prev"] = v2 if v2 else ""
#             results["Total liabilities group current"] = ""
#             results["Total liabilities group prev"] = ""
#         else:
#             results["Total liabilities group current"] = v1 if v1 else ""
#             results["Total liabilities group prev"] = v2 if v2 else ""
#             results["Total liabilities company current"] = v3 if v3 else ""
#             results["Total liabilities company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Share\s*capital)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', eq_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Share capital company label"] =label_only or ""
#         results["Share capital note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Share capital company current"] = v1 if v1 else ""
#             results["Share capital company prev"] = v2 if v2 else ""
#             results["Share capital group current"] = ""
#             results["Share capital group prev"] = ""
#         else:
#             results["Share capital group current"] = v1 if v1 else ""
#             results["Share capital group prev"] = v2 if v2 else ""
#             results["Share capital company current"] = v3 if v3 else ""
#             results["Share capital company prev"] = v4 if v4 else ""

#     # match = re.search(r'(?:Treasury\s+shares)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
#     match = re.search(r'(?:Treasury\s+shares)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', eq_text, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Treasury shares company label"] =label_only or ""
#         results["Treasury shares note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Treasury shares company current"] = v1 if v1 else ""
#             results["Treasury shares company prev"] = v2 if v2 else ""
#             results["Treasury shares group current"] = ""
#             results["Treasury shares group prev"] = ""
#         else:
#             results["Treasury shares group current"] = v1 if v1 else ""
#             results["Treasury shares group prev"] = v2 if v2 else ""
#             results["Treasury shares company current"] = v3 if v3 else ""
#             results["Treasury shares company prev"] = v4 if v4 else ""

#     # match = re.search(
#     #     r'(?:Accumulated\s+profits|Retained\s+earnings)\s*(?:&#160;\s*)?(?:(\d{1,2})(?!,)\s+)?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?',
#     #     text_content,
#     #     re.IGNORECASE
#     #     )
#     match= re.search(
#          r'(?:Accumulated\s+(?:profits|losses|profit|loss)|Retained\s+earnings)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?',
#         eq_text,
#          re.IGNORECASE
#     )
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Accumulated profits (losses) company label"] =label_only or ""
#         results["Accumulated profits (losses) note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Accumulated profits (losses) company current"] = v1 if v1 else ""
#             results["Accumulated profits (losses) company prev"] = v2 if v2 else ""
#             results["Accumulated profits (losses) group current"] = ""
#             results["Accumulated profits (losses) group prev"] = ""
#         else:
#             results["Accumulated profits (losses) group current"] = v1 if v1 else ""
#             results["Accumulated profits (losses) group prev"] = v2 if v2 else ""
#             results["Accumulated profits (losses) company current"] = v3 if v3 else ""
#             results["Accumulated profits (losses) company prev"] = v4 if v4 else ""

#     _sfp_eq_m = re.search(
#         r'Capital,?\s+reserves\s+and\s+non[\-\s]controlling|Share\s+capital',
#         text_content, re.IGNORECASE
#     )
#     _sfp_eq_end = re.search(
#         r'Total\s+equity|Non[\-\s]controlling\s+interests',
#         text_content[_sfp_eq_m.start():] if _sfp_eq_m else '',
#         re.IGNORECASE
#     )
#     _sfp_eq_chunk = (
#         text_content[_sfp_eq_m.start(): _sfp_eq_m.start() + _sfp_eq_end.end() + 500]
#         if _sfp_eq_m and _sfp_eq_end else
#         text_content[_sfp_eq_m.start(): _sfp_eq_m.start() + 1500] if _sfp_eq_m else ''
#     )

#     _v  = r'([\(]?[\d,]+[\)]?|[\-–—−])'
#     _vv = r'\s+' + _v + r'(?:\s+' + _v + r')?(?:\s+' + _v + r')?(?:\s+' + _v + r')?'

#     _OR_ITEMS = [
#         ('Capital reserve',     r'Capital\s+reserve(?:\s+\d+)?'),
#         ('Translation reserve', r'Translation\s+reserve(?:\s+\d+)?'),
#     ]

#     _or_gc, _or_gp, _or_cc, _or_cp = 0, 0, 0, 0
#     _or_labels = []

#     rows=[]
#     for _lbl, _pat in _OR_ITEMS:
#         _m = re.search(_pat + _vv, _sfp_eq_chunk, re.IGNORECASE)
#         if not _m:
#             continue
        
#         _v1 = parse_financial_val(_m.group(1)) if _m.group(1) else 0
#         _v2 = parse_financial_val(_m.group(2)) if len(_m.groups()) > 1 and _m.group(2) else 0
#         _v3 = parse_financial_val(_m.group(3)) if len(_m.groups()) > 2 and _m.group(3) else 0
#         _v4 = parse_financial_val(_m.group(4)) if len(_m.groups()) > 3 and _m.group(4) else 0
        
        
#         if not any([_v1, _v2, _v3, _v4]):
#             continue

#         _or_labels.append(_lbl)
#         if results.get("Nature of financial statements") == "company":
#             _or_cc += _v1
#             _or_cp += _v2
#         else:
#             _or_gc += _v1
#             _or_gp += _v2
#             _or_cc += _v3
#             _or_cp += _v4

#         rows.append({
#             "label": _lbl,
#             "group_current": _v1,
#             "group_previous": _v2,
#             "company_current": _v3,
#             "company_previous": _v4,
#         })
#     if _lbl:
#         footnotes["other_reserves_attributable_to_owners_of_company"] = rows

#     if _or_labels:
#         results["Other reserves attributable to owners of company company label"]   = " | ".join(_or_labels)
#         results["Other reserves attributable to owners of company note"]            = ""
#         results["Other reserves attributable to owners of company group current"]   = f"{_or_gc:,}" if _or_gc else "-"
#         results["Other reserves attributable to owners of company group prev"]      = f"{_or_gp:,}" if _or_gp else "-"
#         results["Other reserves attributable to owners of company company current"] = f"{_or_cc:,}" if _or_cc else "-"
#         results["Other reserves attributable to owners of company company prev"]    = f"{_or_cp:,}" if _or_cp else "-"

#     match = re.search(r'(?:Non\-controlling\s+interests)\s*([a-zA-Z0-9\(\)]{1,6}(?!\d|,))?\s*([\(]?\(?\d[\d,]*\)?[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', text_content, re.IGNORECASE)
#     if match:
#         full_text= match.group(0)
#         label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
#         results["Non-controlling interests company label"] =label_only or ""
#         results["Non-controlling interests note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
#         if results.get("Nature of financial statements") == "company":
#             results["Non-controlling interests company current"] = v1 if v1 else ""
#             results["Non-controlling interests company prev"] = v2 if v2 else ""
#             results["Non-controlling interests group current"] = ""
#             results["Non-controlling interests group prev"] = ""
#         else:
#             results["Non-controlling interests group current"] = v1 if v1 else ""
#             results["Non-controlling interests group prev"] = v2 if v2 else ""
#             results["Non-controlling interests company current"] = v3 if v3 else ""
#             results["Non-controlling interests company prev"] = v4 if v4 else ""

#     match = re.search(r'(?:Total\s*equity)\s*((?:\d{1,2}|(?=.*[a-zA-Z\(\)])[a-zA-Z0-9\(\)]{1,6})(?!\d|,))?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', eq_text, re.IGNORECASE)
#     if match:
#         results["Total equity note"] = match.group(1) or ""
#         v1 = match.group(2)
#         v2 = match.group(3)
#         v3 = match.group(4)
#         v4 = match.group(5)
#         if results.get("Nature of financial statements") == "company":
#             results["Total equity company current"] = v1 if v1 else ""
#             results["Total equity company prev"] = v2 if v2 else ""
#             results["Total equity group current"] = ""
#             results["Total equity group prev"] = ""
#         else:
#             results["Total equity group current"] = v1 if v1 else ""
#             results["Total equity group prev"] = v2 if v2 else ""
#             results["Total equity company current"] = v3 if v3 else ""
#             results["Total equity company prev"] = v4 if v4 else ""

########################################################################
#################### Income statement, by nature of expense ############
########################################################################

    # match = re.search(r'(?:Revenue)\s*(\d{1,2})?\s*([\(]?[\d,]+[\)]?|[\-–—−])\s*([\(]?[\d,]+[\)]?|[\-–—−])?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?(?:\s*([\(]?[\d,]+[\)]?|[\-–—−]))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Revenue company label"] =label_only or ""
    #     results["Revenue note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Revenue company current"] = v1 if v1 else ""
    #         results["Revenue company prev"] = v2 if v2 else ""
    #         results["Revenue group current"] = ""
    #         results["Revenue group prev"] = ""
    #     else:
    #         results["Revenue group current"] = v1 if v1 else ""
    #         results["Revenue group prev"] = v2 if v2 else ""
    #         results["Revenue company current"] = v3 if v3 else ""
    #         results["Revenue company prev"] = v4 if v4 else ""

    # match = re.search(
    #         r'(?:Other\s+income|Other\s+operating\s+income)\s*'
    #         r'(?:\(?([0-9]{1,2})\)?\s+)?'  
    #         r'([\(]?\d[\d,]*\)?|[\-–—−])\s*'   
    #         r'([\(]?\d[\d,]*\)?|[\-–—−])?\s*'   
    #         r'([\(]?\d[\d,]*\)?|[\-–—−])?\s*'   
    #         r'([\(]?\d[\d,]*\)?|[\-–—−])?',    
    #         text_content,
    #         re.IGNORECASE
    #     )
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Other income statement company label"] =label_only or ""
    #     results["Other income statement note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Other income statement company current"] = v1 if v1 else ""
    #         results["Other income statement company prev"] = v2 if v2 else ""
    #         results["Other income statement group current"] = ""
    #         results["Other income statement group prev"] = ""
    #     else:
    #         results["Other income statement group current"] = v1 if v1 else ""
    #         results["Other income statement group prev"] = v2 if v2 else ""
    #         results["Other income statement company current"] = v3 if v3 else ""
    #         results["Other income statement company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:Employee\s+benefits\s+expense)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Employee benefits expense company label"] =label_only or ""
    #     results["Employee benefits expense note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Employee benefits expense company current"] = v1 if v1 else ""
    #         results["Employee benefits expense company prev"] = v2 if v2 else ""
    #         results["Employee benefits expense group current"] = ""
    #         results["Employee benefits expense group prev"] = ""
    #     else:
    #         results["Employee benefits expense group current"] = format_financial_val(abs(parse_financial_val(v1))) if v1 and v1 != "-" else v1
    #         results["Employee benefits expense group prev"] = format_financial_val(abs(parse_financial_val(v2))) if v2 and v2 != "-" else v2
    #         results["Employee benefits expense company current"] = v3 if v3 else ""
    #         results["Employee benefits expense company prev"] = v4 if v4 else ""

    # depreciation_matches = re.finditer(
    #     r'(Depreciation\s+of\s+(?:property,\s+plant\s+and\s+equipment|right\-of\-use\s+assets))'
    #     r'(?:\s+(\d{1,2}))?'  
    #     r'\s+([\(]?\d[\d,]*[\)]?|-)'
    #     r'\s+([\(]?\d[\d,]*[\)]?|-)'
    #     r'(?:\s+([\(]?\d[\d,]*[\)]?|-))?'
    #     r'(?:\s+([\(]?\d[\d,]*[\)]?|-))?',
    #     text_content,
    #     re.IGNORECASE
    # )
    # _labels = set()
    # _notes = set()

    # rows = []

    # _gc, _gp, _cc, _cp = 0, 0, 0, 0
    # _found = False

    # for m in depreciation_matches:
    #     _found = True

    #     full_match = m.group(0)

    #     label = m.group(1)
    #     note  = m.group(2)

    #     values = m.groups()[2:]  # only numeric parts
    #     values = [normalize(v) for v in values if v]

    #     gc = gp = cc = cp = 0

    #     if len(values) == 2:
    #         cc = _parse_v(values[0])
    #         cp = _parse_v(values[1])
    #     elif len(values) == 4:
    #         gc = _parse_v(values[0])
    #         gp = _parse_v(values[1])
    #         cc = _parse_v(values[2])
    #         cp = _parse_v(values[3])
    #     rows.append({
    #         "label": label,
    #         "group_current": gc,
    #         "group_previous": gp,
    #         "company_current": cc,
    #         "company_previous": cp,
    #     })
    #     _gc += gc
    #     _gp += gp
    #     _cc += cc
    #     _cp += cp
    
    
    # if rows:
    #     footnotes["depreciation_expense"] = rows


    # if _found:
    #     results["Depreciation expense company label"] = " | ".join(sorted(_labels))
    #     results["Depreciation expense note"] = ", ".join(sorted(_notes, key=int))
    #     results["Depreciation expense group current"] = f"{_gc:,}" if _gc != 0 else ""
    #     results["Depreciation expense group prev"] = f"{_gp:,}" if _gp != 0 else ""
    #     results["Depreciation expense company current"] = f"{_cc:,}" if _cc != 0 else ""
    #     results["Depreciation expense company prev"] = f"{_cp:,}" if _cp != 0 else ""


    # match = re.search(r'(?:Amortisation\s+expense)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Amortisation expense company label"] =label_only or ""
    #     results["Amortisation expense note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Amortisation expense company current"] = v1 if v1 else ""
    #         results["Amortisation expense company prev"] = v2 if v2 else ""
    #         results["Amortisation expense group current"] = ""
    #         results["Amortisation expense group prev"] = ""
    #     else:
    #         results["Amortisation expense group current"] = v1 if v1 else ""
    #         results["Amortisation expense group prev"] = v2 if v2 else ""
    #         results["Amortisation expense company current"] = v3 if v3 else ""
    #         results["Amortisation expense company prev"] = v4 if v4 else ""
            
    # match = re.search(r'(?:Repairs\s+and\s+maintenance\s+expense)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Repairs and maintenance expense company label"] =label_only or ""
    #     results["Repairs and maintenance expense note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Repairs and maintenance expense company current"] = v1 if v1 else ""
    #         results["Repairs and maintenance expense company prev"] = v2 if v2 else ""
    #         results["Repairs and maintenance expense group current"] = ""
    #         results["Repairs and maintenance expense group prev"] = ""
    #     else:
    #         results["Repairs and maintenance expense group current"] = v1 if v1 else ""
    #         results["Repairs and maintenance expense group prev"] = v2 if v2 else ""
    #         results["Repairs and maintenance expense company current"] = v3 if v3 else ""
    #         results["Repairs and maintenance expense company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:(?:Sales\s+and\s+marketing\s+expense|Selling\s+and\s+distribution\s+cost(?:s)?|Cost\s+of\s+sales))\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Sales and marketing expense company label"] =label_only or ""
    #     results["Sales and marketing expense note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Sales and marketing expense company current"] = v1 if v1 else ""
    #         results["Sales and marketing expense company prev"] = v2 if v2 else ""
    #         results["Sales and marketing expense group current"] = ""
    #         results["Sales and marketing expense group prev"] = ""
    #     else:
    #         results["Sales and marketing expense group current"] = v1 if v1 else ""
    #         results["Sales and marketing expense group prev"] = v2 if v2 else ""
    #         results["Sales and marketing expense company current"] = v3 if v3 else ""
    #         results["Sales and marketing expense company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:Other\s+expense(?:s)?|Other\s+operating\s+expense(?:s)?|Administrative\s+expense(?:s)?)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', is_text, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Other expenses company label"] =label_only or ""
    #     results["Other expenses note"] = match.group(1) or ""
    #     v1, v2, v3, v4 = match.group(2), match.group(3), match.group(4), match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Other expenses company current"] = v1 if v1 else ""
    #         results["Other expenses company prev"] = v2 if v2 else ""
    #         results["Other expenses group current"] = ""
    #         results["Other expenses group prev"] = ""
    #     else:
    #         results["Other expenses group current"] = v1 if v1 else ""
    #         results["Other expenses group prev"] = v2 if v2 else ""
    #         results["Other expenses company current"] = v3 if v3 else ""
    #         results["Other expenses company prev"] = v4 if v4 else ""

    # _is_m = re.search(r'\bRevenue\b', text_content, re.IGNORECASE)
    # _is_end = re.search(
    #     r'Profit\s+(?:before\s+tax|for\s+the\s+year)',
    #     text_content[_is_m.start():] if _is_m else '',
    #     re.IGNORECASE
    # )
    # _is_chunk = (
    #     text_content[_is_m.start(): _is_m.start() + _is_end.end() + 100]
    #     if _is_m and _is_end else
    #     text_content[_is_m.start(): _is_m.start() + 1000] if _is_m else ''
    # )

    # _vv2 = r'\s+([\(]?[\d,]+[\)]?|\-)\s+([\(]?[\d,]+[\)]?|\-)'
    

    # _OG_ITEMS = [
    #     ('Cost of sales',            r'Cost\s+of\s+(?:sales|goods\s+sold)(?:\s+\d+)?'),
    #     ('Administrative expenses',  r'Administrative\s+expenses(?:\s+\d+)?'),
    #     ('Other operating expenses', r'Other\s+operating\s+expenses(?:\s+\d+)?'),
    # ]

    # _og_gc, _og_gp, _og_cc, _og_cp = 0, 0, 0, 0
    # _og_labels = []
    # rows=[]
    # for _lbl, _pat in _OG_ITEMS:
    #     _m = re.search(_pat + _vv2, _is_chunk, re.IGNORECASE)
    #     if not _m:
    #         continue
    #     _v1 = _parse_v(_m.group(1)) 
    #     _v2 = _parse_v(_m.group(2))
    #     if not _v1 and not _v2:
    #         continue

    #     _og_labels.append(_lbl)

    #     if results.get("Nature of financial statements") == "company":
    #         _og_cc += _v1
    #         _og_cp += _v2
    #     else:
    #         _og_gc += _v1
    #         _og_gp += _v2
        
    #     rows.append({
    #         "label": _lbl,
    #         "group_current": _v1,
    #         "group_previous": _v2,
    #     })
    
    
    # if rows:
    #     footnotes["other_gains_losses"] = rows

    # if _og_labels:
    #     results["Other gains (losses) company label"]   = " | ".join(_og_labels)
    #     results["Other gains (losses) note"]            = ""
    #     results["Other gains (losses) group current"]   = f"{_og_gc:,}" if _og_gc else "-"
    #     results["Other gains (losses) group prev"]      = f"{_og_gp:,}" if _og_gp else "-"
    #     results["Other gains (losses) company current"] = f"{_og_cc:,}" if _og_cc else "-"
    #     results["Other gains (losses) company prev"]    = f"{_og_cp:,}" if _og_cp else "-"

    # match = re.search(r'(?:Share\s+of\s+(?:results|profit)\s+of\s+associates)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Share of profit (loss) of associates and joint ventures accounted for using equity method company label"] =label_only or ""
    #     results["Share of profit (loss) of associates and joint ventures accounted for using equity method note"] = match.group(1) or ""
    #     v1, v2, v3, v4 = match.group(2), match.group(3), match.group(4), match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method company current"] = v1 if v1 else ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method company prev"] = v2 if v2 else ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method group current"] = ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method group prev"] = ""
    #     else:
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method group current"] = v1 if v1 else ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method group prev"] = v2 if v2 else ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method company current"] = v3 if v3 else ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:(?:Finance\s+cost(?:s)?\s+\-\s+\(net\)|Finance\s+cost(?:s)?))\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', is_text, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Finance costs - (net) company label"] =label_only or ""
    #     results["Finance costs - (net) note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Finance costs - (net) company current"] = v1 if v1 else ""
    #         results["Finance costs - (net) company prev"] = v2 if v2 else ""
    #         results["Finance costs - (net) group current"] = ""
    #         results["Finance costs - (net) group prev"] = ""
    #     else:
    #         results["Finance costs - (net) group current"] = v1 if v1 else ""
    #         results["Finance costs - (net) group prev"] = v2 if v2 else ""
    #         results["Finance costs - (net) company current"] = v3 if v3 else ""
    #         results["Finance costs - (net) company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:Profit\s+(?:\(?loss\)?\s+)?before\s+tax(?:ation)?)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', is_text, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Profit (loss) before taxation from continuing operations company label"] =label_only or ""
    #     results["Profit (loss) before taxation from continuing operations note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     if results.get('Profit (loss) before taxation from continuing operations note') and v1 and v1.startswith(','):
    #         v1 = results['Profit (loss) before taxation from continuing operations note'] + v1
    #         results['Profit (loss) before taxation from continuing operations note'] = ''
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Profit (loss) before taxation from continuing operations company current"] = v1 if v1 else ""
    #         results["Profit (loss) before taxation from continuing operations company prev"] = v2 if v2 else ""
    #         results["Profit (loss) before taxation from continuing operations group current"] = ""
    #         results["Profit (loss) before taxation from continuing operations group prev"] = ""
    #     else:
    #         results["Profit (loss) before taxation from continuing operations group current"] = v1 if v1 else ""
    #         results["Profit (loss) before taxation from continuing operations group prev"] = v2 if v2 else ""
    #         results["Profit (loss) before taxation from continuing operations company current"] = v3 if v3 else ""
    #         results["Profit (loss) before taxation from continuing operations company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:Income\s+tax\s+(?:expense|benefit))\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', is_text, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Income tax (expense) benefit company label"] =label_only or ""
    #     results["Income tax (expense) benefit note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
        
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Income tax (expense) benefit company current"] = v1 if v1 else ""
    #         results["Income tax (expense) benefit company prev"] = v2 if v2 else ""
    #         results["Income tax (expense) benefit group current"] = ""
    #         results["Income tax (expense) benefit group prev"] = ""
    #     else:
    #         results["Income tax (expense) benefit group current"] = v1 if v1 else ""
    #         results["Income tax (expense) benefit group prev"] = v2 if v2 else ""
    #         results["Income tax (expense) benefit company current"] = v3 if v3 else ""
    #         results["Income tax (expense) benefit company prev"] = v4 if v4 else ""
    
    # match = re.search(r'(?:Profit\s+(?:loss|from)|discontinued\s+operations)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', is_text, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Profit (loss) from discontinued operations, net of taxation company label"] =label_only or ""
    #     results["Profit (loss) from discontinued operations, net of taxation note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
        
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Profit (loss) from discontinued operations, net of taxation company current"] = v1 if v1 else ""
    #         results["Profit (loss) from discontinued operations, net of taxation company prev"] = v2 if v2 else ""
    #         results["Profit (loss) from discontinued operations, net of taxation group current"] = ""
    #         results["Profit (loss) from discontinued operations, net of taxation group prev"] = ""
    #     else:
    #         results["Profit (loss) from discontinued operations, net of taxation group current"] = v1 if v1 else ""
    #         results["Profit (loss) from discontinued operations, net of taxation group prev"] = v2 if v2 else ""
    #         results["Profit (loss) from discontinued operations, net of taxation company current"] = v3 if v3 else ""
    #         results["Profit (loss) from discontinued operations, net of taxation company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:(?:Total\s+)?profit\s+(?:loss\s+)?(?:for\s+the\s+year|net\s+of\s+taxation))\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', is_text, re.IGNORECASE)
    # if match:
    #     results["Total profit (loss), net of taxation for the year note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
        
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Total profit (loss), net of taxation for the year company current"] = v1 if v1 else ""
    #         results["Total profit (loss), net of taxation for the year company prev"] = v2 if v2 else ""
    #         results["Total profit (loss), net of taxation for the year group current"] = ""
    #         results["Total profit (loss), net of taxation for the year group prev"] = ""
    #     else:
    #         results["Total profit (loss), net of taxation for the year group current"] = v1 if v1 else ""
    #         results["Total profit (loss), net of taxation for the year group prev"] = v2 if v2 else ""
    #         results["Total profit (loss), net of taxation for the year company current"] = v3 if v3 else ""
    #         results["Total profit (loss), net of taxation for the year company prev"] = v4 if v4 else ""

    
    # match = re.search(r'(?:(?:Attributable\s+to\s+owners\s+of\s+company|Profit\s+\(loss\)\s+attributable\s+to\s+owners\s+of\s+company|Owners\s+of\s+the\s+company))\s*(?:&#160;\s*)?(?:\(?([0-9]{1,2})\)?\s+)?(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', is_text, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Attributable to owners of company company label"] =label_only or ""
    #     results["Attributable to owners of company note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Attributable to owners of company company current"] = v1 if v1 else ""
    #         results["Attributable to owners of company company prev"] = v2 if v2 else ""
    #         results["Attributable to owners of company group current"] = ""
    #         results["Attributable to owners of company group prev"] = ""
    #     else:
    #         results["Attributable to owners of company group current"] = v1 if v1 else ""
    #         results["Attributable to owners of company group prev"] = v2 if v2 else ""
    #         results["Attributable to owners of company company current"] = v3 if v3 else ""
    #         results["Attributable to owners of company company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:(?:Attributable\s+to\s+non\-controlling\s+interests|Non\-controlling\s+interests))\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Attributable to non-controlling interests company label"] =label_only or ""
    #     results["Attributable to non-controlling interests note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Attributable to non-controlling interests company current"] = v1 if v1 else ""
    #         results["Attributable to non-controlling interests company prev"] = v2 if v2 else ""
    #         results["Attributable to non-controlling interests group current"] = ""
    #         results["Attributable to non-controlling interests group prev"] = ""
    #     else:
    #         results["Attributable to non-controlling interests group current"] = v1 if v1 else ""
    #         results["Attributable to non-controlling interests group prev"] = v2 if v2 else ""
    #         results["Attributable to non-controlling interests company current"] = v3 if v3 else ""
    #         results["Attributable to non-controlling interests company prev"] = v4 if v4 else ""
    
    # income_section_text=""
    # income_section_match = re.search(
    #         r'STATEMENT\s+OF\s+(?:PROFIT\s+OR\s+LOSS\s+AND\s+OTHER\s+)?COMPREHENSIVE\s+INCOME(.*?)(Income\s+tax.*?|Profit\s+before.*?|Loss\s+before.*?|Total\s+expenses.*?|Net\s+profit.*?|Total\s+comprehensive\s+income.*?)',
    #     text_content,
    #     re.IGNORECASE | re.DOTALL
    # )
    # income_section_text = income_section_match.group(1) if income_section_match else text_content

    # match = re.search(r'(?:Revenue)\s*(?:&#160;\s*)?(\d{1,2}(?:\([a-z]\))?)?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Revenue company label"] =label_only or ""
    #     results["Revenue note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Revenue company current"] = v1 if v1 else ""
    #         results["Revenue company prev"] = v2 if v2 else ""
    #         results["Revenue group current"] = ""
    #         results["Revenue group prev"] = ""
    #     else:
    #         results["Revenue group current"] = v1 if v1 else ""
    #         results["Revenue group prev"] = v2 if v2 else ""
    #         results["Revenue company current"] = v3 if v3 else ""
    #         results["Revenue company prev"] = v4 if v4 else ""

    # match = re.search(
    #         r'(?:Other\s+income|Other\s+operating\s+income)\s*'
    #         r'(?:\(?([0-9]{1,2})\)?\s+)?'  
    #         r'([\(]?\d[\d,]*\)?|\-)\s*'   
    #         r'([\(]?\d[\d,]*\)?|\-)?\s*'   
    #         r'([\(]?\d[\d,]*\)?|\-)?\s*'   
    #         r'([\(]?\d[\d,]*\)?|\-)?',    
    #         text_content,
    #         re.IGNORECASE
    #     )
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Other income statement company label"] =label_only or ""
    #     results["Other income statement note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Other income statement company current"] = v1 if v1 else ""
    #         results["Other income statement company prev"] = v2 if v2 else ""
    #         results["Other income statement group current"] = ""
    #         results["Other income statement group prev"] = ""
    #     else:
    #         results["Other income statement group current"] = v1 if v1 else ""
    #         results["Other income statement group prev"] = v2 if v2 else ""
    #         results["Other income statement company current"] = v3 if v3 else ""
    #         results["Other income statement company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:Employee\s+benefits?\s+expenses?|Salaries\s+and\s+employee\s+benefits)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', income_section_text, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Employee benefits expense company label"] =label_only or ""
    #     results["Employee benefits expense note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Employee benefits expense company current"] = v1 if v1 else ""
    #         results["Employee benefits expense company prev"] = v2 if v2 else ""
    #         results["Employee benefits expense group current"] = ""
    #         results["Employee benefits expense group prev"] = ""
    #     else:
    #         results["Employee benefits expense group current"] = format_financial_val(abs(parse_financial_val(v1))) if v1 and v1 != "-" else v1
    #         results["Employee benefits expense group prev"] = format_financial_val(abs(parse_financial_val(v2))) if v2 and v2 != "-" else v2
    #         results["Employee benefits expense company current"] = v3 if v3 else ""
    #         results["Employee benefits expense company prev"] = v4 if v4 else ""
            
    # depreciation_matches = re.finditer(
    #         r'-?\s*(Depreciation\s+of\s+(?:property,\s+plant\s+and\s+equipment|right\-of\-use\s+assets)|Depreciation\s+of\s+property\s+and\s+equipment|Depreciation\s+of\s+investment\s+property|Depreciation\s+of\s+plant\s+and\s+equipment|Depreciation\s+on\s+ROU\s+asset)'
    #         r'(?:\s+(\d{1,2}))?'  
    #         r'\s+([\(]?\d[\d,]*[\)]?|-)'
    #         r'\s+([\(]?\d[\d,]*[\)]?|-)'
    #         r'(?:\s+([\(]?\d[\d,]*[\)]?|[-−]))?'
    #         r'(?:\s+([\(]?\d[\d,]*[\)]?|-))?',
    #         income_section_text,
    #         re.IGNORECASE
    #     )
    # _labels = set()
    # _notes = set()

    # rows = []

    # _gc, _gp, _cc, _cp = 0, 0, 0, 0
    # _found = False

    # for m in depreciation_matches:
    #     _found = True

    #     full_match = m.group(0)

    #     label = m.group(1)
    #     note  = m.group(2)

    #     values = m.groups()[2:]  # only numeric parts
    #     values = [normalize(v) for v in values if v]

    #     gc = gp = cc = cp = 0
    #     if label:
    #         _labels.add(label)
    #     if results.get("Nature of financial statements") == "company":
    #         cc = _parse_v(values[0])
    #         cp = _parse_v(values[1])
    #     else:
    #         gc = _parse_v(values[0])
    #         gp = _parse_v(values[1])
    #         cc = _parse_v(values[2]) if len(values)>2 else 0
    #         cp = _parse_v(values[3]) if len(values)>3 else 0
    #     rows.append({
    #         "label": label,
    #         "group_current": gc,
    #         "group_previous": gp,
    #         "company_current": cc,
    #         "company_previous": cp,
    #     })
    #     _gc += gc
    #     _gp += gp
    #     _cc += cc
    #     _cp += cp
    
    
    # if rows:
    #     footnotes["depreciation_expense"] = rows


    # if _found:
    #     results["Depreciation expense company label"] = " | ".join(sorted(_labels))
    #     results["Depreciation expense note"] = ", ".join(sorted(_notes, key=int))
    #     results["Depreciation expense group current"] = f"{_gc:,}" if _gc != 0 else ""
    #     results["Depreciation expense group prev"] = f"{_gp:,}" if _gp != 0 else ""
    #     results["Depreciation expense company current"] = f"{_cc:,}" if _cc != 0 else ""
    #     results["Depreciation expense company prev"] = f"{_cp:,}" if _cp != 0 else ""


    # match = re.search(r'(?:Amortisation\s+expense)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', income_section_text, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Amortisation expense company label"] =label_only or ""
    #     results["Amortisation expense note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Amortisation expense company current"] = v1 if v1 else ""
    #         results["Amortisation expense company prev"] = v2 if v2 else ""
    #         results["Amortisation expense group current"] = ""
    #         results["Amortisation expense group prev"] = ""
    #     else:
    #         results["Amortisation expense group current"] = v1 if v1 else ""
    #         results["Amortisation expense group prev"] = v2 if v2 else ""
    #         results["Amortisation expense company current"] = v3 if v3 else ""
    #         results["Amortisation expense company prev"] = v4 if v4 else ""
            
    # match = re.search(r'(?:Repairs\s+and\s+maintenance\s+expense)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', income_section_text, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Repairs and maintenance expense company label"] =label_only or ""
    #     results["Repairs and maintenance expense note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Repairs and maintenance expense company current"] = v1 if v1 else ""
    #         results["Repairs and maintenance expense company prev"] = v2 if v2 else ""
    #         results["Repairs and maintenance expense group current"] = ""
    #         results["Repairs and maintenance expense group prev"] = ""
    #     else:
    #         results["Repairs and maintenance expense group current"] = v1 if v1 else ""
    #         results["Repairs and maintenance expense group prev"] = v2 if v2 else ""
    #         results["Repairs and maintenance expense company current"] = v3 if v3 else ""
    #         results["Repairs and maintenance expense company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:(?:Sales\s+and\s+marketing\s+expense|Selling\s+and\s+distribution\s+cost(?:s)?|Marketing\s+and\s+distribution\s+expenses|Selling\s+and\s+marketing\s+expenses|Selling\s+and\s+distribution\s+expenses|Distribution\s+cost))\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Sales and marketing expense company label"] =label_only or ""
    #     results["Sales and marketing expense note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Sales and marketing expense company current"] = v1 if v1 else ""
    #         results["Sales and marketing expense company prev"] = v2 if v2 else ""
    #         results["Sales and marketing expense group current"] = ""
    #         results["Sales and marketing expense group prev"] = ""
    #     else:
    #         results["Sales and marketing expense group current"] = v1 if v1 else ""
    #         results["Sales and marketing expense group prev"] = v2 if v2 else ""
    #         results["Sales and marketing expense company current"] = v3 if v3 else ""
    #         results["Sales and marketing expense company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:Other\s+expense(?:s)?)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Other expenses company label"] =label_only or ""
    #     results["Other expenses note"] = match.group(1) or ""
    #     v1, v2, v3, v4 = match.group(2), match.group(3), match.group(4), match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Other expenses company current"] = v1 if v1 else ""
    #         results["Other expenses company prev"] = v2 if v2 else ""
    #         results["Other expenses group current"] = ""
    #         results["Other expenses group prev"] = ""
    #     else:
    #         results["Other expenses group current"] = v1 if v1 else ""
    #         results["Other expenses group prev"] = v2 if v2 else ""
    #         results["Other expenses company current"] = v3 if v3 else ""
    #         results["Other expenses company prev"] = v4 if v4 else ""

    # _is_m = re.search(r'\bRevenue\b', text_content, re.IGNORECASE)
    # _is_end = re.search(
    #     r'Profit\s+(?:before\s+tax|for\s+the\s+year)',
    #     text_content[_is_m.start():] if _is_m else '',
    #     re.IGNORECASE
    # )
    # _is_chunk = (
    #     text_content[_is_m.start(): _is_m.start() + _is_end.end() + 100]
    #     if _is_m and _is_end else
    #     text_content[_is_m.start(): _is_m.start() + 1000] if _is_m else ''
    # )

    # _vv2 = r'\s+([\(]?[\d,]+[\)]?|\-)\s+([\(]?[\d,]+[\)]?|\-)'
    

    # _OG_ITEMS = [
    #         ('Cost of sales',            r'Cost\s+of\s+(?:sales|goods\s+sold)(?:\s+\d+)?'),
    #         ('Administrative expenses',  r'Administrative\s+expenses(?:\s+\d+)?'),
    #         ('Other operating expenses', r'Other\s+operating\s+expenses(?:\s+\d+)?'),
    #         ('Other losses', r'Other\s+losses(?:\s+\d+)?'),
    #         ('Other gains', r'Other\s+gains(?:\s+\d+)?'),
    #         ('Gain from dissolution of a subsidiary', r'Gain\s+from\s+dissolution\s+of\s+a\s+subsidiary(?:\s+\d+)?'),
    #         ('Gain on derecognition of right-of-use assets', r'Gain\s+on\s+derecognition\s+of\s+right-of-use\s+assets(?:\s+\d+)?'),
    #         ('Allowance for doubtful debts', r'Allowance\s+for\s+doubtful\s+debts(?:\s+\d+)?'),
    #     ]

    # _og_gc, _og_gp, _og_cc, _og_cp = 0, 0, 0, 0
    # _og_labels = []
    # rows=[]
    # for _lbl, _pat in _OG_ITEMS:
    #     _m = re.search(_pat + _vv2, _is_chunk, re.IGNORECASE)
    #     if not _m:
    #         continue
    #     _v1 = _parse_v(_m.group(1)) 
    #     _v2 = _parse_v(_m.group(2))
    #     if not _v1 and not _v2:
    #         continue

    #     _og_labels.append(_lbl)

    #     if results.get("Nature of financial statements") == "company":
    #         _og_cc += _v1
    #         _og_cp += _v2
    #     else:
    #         _og_gc += _v1
    #         _og_gp += _v2
        
    #     rows.append({
    #         "label": _lbl,
    #         "group_current": _v1,
    #         "group_previous": _v2,
    #     })
    
    
    # if rows:
    #     footnotes["other_gains_losses"] = rows

    # if _og_labels:
    #     results["Other gains (losses) company label"]   = " | ".join(_og_labels)
    #     results["Other gains (losses) note"]            = ""
    #     results["Other gains (losses) group current"]   = f"{_og_gc:,}" if _og_gc else "-"
    #     results["Other gains (losses) group prev"]      = f"{_og_gp:,}" if _og_gp else "-"
    #     results["Other gains (losses) company current"] = f"{_og_cc:,}" if _og_cc else "-"
    #     results["Other gains (losses) company prev"]    = f"{_og_cp:,}" if _og_cp else "-"

    # match = re.search(r'(?:Share\s+of\s+(?:results|profit)\s+of\s+associates)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Share of profit (loss) of associates and joint ventures accounted for using equity method company label"] =label_only or ""
    #     results["Share of profit (loss) of associates and joint ventures accounted for using equity method note"] = match.group(1) or ""
    #     v1, v2, v3, v4 = match.group(2), match.group(3), match.group(4), match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method company current"] = v1 if v1 else ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method company prev"] = v2 if v2 else ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method group current"] = ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method group prev"] = ""
    #     else:
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method group current"] = v1 if v1 else ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method group prev"] = v2 if v2 else ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method company current"] = v3 if v3 else ""
    #         results["Share of profit (loss) of associates and joint ventures accounted for using equity method company prev"] = v4 if v4 else ""

    # mmatch = re.search(r'(?:(?:Finance\s+cost(?:s)?\s+\-\s+\(net\)|Finance\s+cost(?:s)?|Interest\s+expenses?|Finance\s+expenses?))\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Finance costs - (net) company label"] =label_only or ""
    #     results["Finance costs - (net) note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Finance costs - (net) company current"] = v1 if v1 else ""
    #         results["Finance costs - (net) company prev"] = v2 if v2 else ""
    #         results["Finance costs - (net) group current"] = ""
    #         results["Finance costs - (net) group prev"] = ""
    #     else:
    #         results["Finance costs - (net) group current"] = v1 if v1 else ""
    #         results["Finance costs - (net) group prev"] = v2 if v2 else ""
    #         results["Finance costs - (net) company current"] = v3 if v3 else ""
    #         results["Finance costs - (net) company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:Profit\s+(?:\(?loss\)?\s+)?before\s+tax(?:ation)?|Profit\s+for\s+the\s+financial\s+year\s+before\s+taxation|\(Loss\)\s+before\s+taxation|Loss\s+Before\s+Tax\s+From\s+Continuing\s+Operations|Loss\s+before\s+income\s+tax|Profit\/\(loss\)\s+before\s+tax|\(Loss\)\s+before\s+income\s+tax|Profit\s+before\s+income\s+tax|Net\s+profit\s+for\s+the\s+year\s+before\s+tax|\(Loss\)\/Profit\s+for\s+the\s+financial\s+year\s+before\s+taxation|Loss\s+before\s+tax|Profit\s+/\s+\(Loss\)\s+before\s+tax|Loss\s+for\s+the\s+financial\s+year\s+before\s+taxation)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Profit (loss) before taxation from continuing operations company label"] =label_only or ""
    #     results["Profit (loss) before taxation from continuing operations note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     if results.get('Profit (loss) before taxation from continuing operations note') and v1 and v1.startswith(','):
    #         v1 = results['Profit (loss) before taxation from continuing operations note'] + v1
    #         results['Profit (loss) before taxation from continuing operations note'] = ''
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Profit (loss) before taxation from continuing operations company current"] = v1 if v1 else ""
    #         results["Profit (loss) before taxation from continuing operations company prev"] = v2 if v2 else ""
    #         results["Profit (loss) before taxation from continuing operations group current"] = ""
    #         results["Profit (loss) before taxation from continuing operations group prev"] = ""
    #     else:
    #         results["Profit (loss) before taxation from continuing operations group current"] = v1 if v1 else ""
    #         results["Profit (loss) before taxation from continuing operations group prev"] = v2 if v2 else ""
    #         results["Profit (loss) before taxation from continuing operations company current"] = v3 if v3 else ""
    #         results["Profit (loss) before taxation from continuing operations company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:Income\s+tax\s+(?:expenses?|benefit)|Income\s+tax\s+\(expense\)\/credit|Income\s+Tax\s+Benefit\s+\(Expense\)|Corporate\s+income\s+tax|Tax\s+expense)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Income tax (expense) benefit company label"] =label_only or ""
    #     results["Income tax (expense) benefit note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
        
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Income tax (expense) benefit company current"] = v1 if v1 else ""
    #         results["Income tax (expense) benefit company prev"] = v2 if v2 else ""
    #         results["Income tax (expense) benefit group current"] = ""
    #         results["Income tax (expense) benefit group prev"] = ""
    #     else:
    #         results["Income tax (expense) benefit group current"] = v1 if v1 else ""
    #         results["Income tax (expense) benefit group prev"] = v2 if v2 else ""
    #         results["Income tax (expense) benefit company current"] = v3 if v3 else ""
    #         results["Income tax (expense) benefit company prev"] = v4 if v4 else ""
    
    # match = re.search(r'(?:Profit\s+(?:loss|from)|discontinued\s+operations)\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', is_text, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Profit (loss) from discontinued operations, net of taxation company label"] =label_only or ""
    #     results["Profit (loss) from discontinued operations, net of taxation note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
        
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Profit (loss) from discontinued operations, net of taxation company current"] = v1 if v1 else ""
    #         results["Profit (loss) from discontinued operations, net of taxation company prev"] = v2 if v2 else ""
    #         results["Profit (loss) from discontinued operations, net of taxation group current"] = ""
    #         results["Profit (loss) from discontinued operations, net of taxation group prev"] = ""
    #     else:
    #         results["Profit (loss) from discontinued operations, net of taxation group current"] = v1 if v1 else ""
    #         results["Profit (loss) from discontinued operations, net of taxation group prev"] = v2 if v2 else ""
    #         results["Profit (loss) from discontinued operations, net of taxation company current"] = v3 if v3 else ""
    #         results["Profit (loss) from discontinued operations, net of taxation company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:(?:Total\s+)?profit\s+(?:loss\s+)?(?:for\s+the\s+year|net\s+of\s+taxation))\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', is_text, re.IGNORECASE)
    # if match:
    #     results["Total profit (loss), net of taxation for the year note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
        
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Total profit (loss), net of taxation for the year company current"] = v1 if v1 else ""
    #         results["Total profit (loss), net of taxation for the year company prev"] = v2 if v2 else ""
    #         results["Total profit (loss), net of taxation for the year group current"] = ""
    #         results["Total profit (loss), net of taxation for the year group prev"] = ""
    #     else:
    #         results["Total profit (loss), net of taxation for the year group current"] = v1 if v1 else ""
    #         results["Total profit (loss), net of taxation for the year group prev"] = v2 if v2 else ""
    #         results["Total profit (loss), net of taxation for the year company current"] = v3 if v3 else ""
    #         results["Total profit (loss), net of taxation for the year company prev"] = v4 if v4 else ""

    
    # match = re.search(r'(?:(?:Attributable\s+to\s+owners\s+of\s+company|Profit\s+\(loss\)\s+attributable\s+to\s+owners\s+of\s+company|Owners\s+of\s+the\s+company|Equity\s+holders\s+of\s+the\s+Company))\s*(?:&#160;\s*)?(?:\(?([0-9]{1,2})\)?\s+)?(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Attributable to owners of company company label"] =label_only or ""
    #     results["Attributable to owners of company note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Attributable to owners of company company current"] = v1 if v1 else ""
    #         results["Attributable to owners of company company prev"] = v2 if v2 else ""
    #         results["Attributable to owners of company group current"] = ""
    #         results["Attributable to owners of company group prev"] = ""
    #     else:
    #         results["Attributable to owners of company group current"] = v1 if v1 else ""
    #         results["Attributable to owners of company group prev"] = v2 if v2 else ""
    #         results["Attributable to owners of company company current"] = v3 if v3 else ""
    #         results["Attributable to owners of company company prev"] = v4 if v4 else ""

    # match = re.search(r'(?:(?:Attributable\s+to\s+non\-controlling\s+interests|Non\-controlling\s+interests?))\s*(?:&#160;\s*)?(\d{1,2})?\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?(?:\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-))?', text_content, re.IGNORECASE)
    # if match:
    #     full_text= match.group(0)
    #     label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
    #     results["Attributable to non-controlling interests company label"] =label_only or ""
    #     results["Attributable to non-controlling interests note"] = match.group(1) or ""
    #     v1 = match.group(2)
    #     v2 = match.group(3)
    #     v3 = match.group(4)
    #     v4 = match.group(5)
    #     v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
    #     if results.get("Nature of financial statements") == "company":
    #         results["Attributable to non-controlling interests company current"] = v1 if v1 else ""
    #         results["Attributable to non-controlling interests company prev"] = v2 if v2 else ""
    #         results["Attributable to non-controlling interests group current"] = ""
    #         results["Attributable to non-controlling interests group prev"] = ""
    #     else:
    #         results["Attributable to non-controlling interests group current"] = v1 if v1 else ""
    #         results["Attributable to non-controlling interests group prev"] = v2 if v2 else ""
    #         results["Attributable to non-controlling interests company current"] = v3 if v3 else ""
    #         results["Attributable to non-controlling interests company prev"] = v4 if v4 else ""

#########################################################################################
################################### Statement of cash flows #############################
#########################################################################################


    match = re.search(
                r'(?:Net\s+cash\s+provided\s+by\s+operating\s+activities|'
                r'Net\s+cash\s+provided\s+by\/\s*\(\s*used\s+in\s*\)\s*operating[\s\S]{0,20}?activities|'
                r'Net\s+cash\s+flows?\s+(?:\(\s*used\s+in\s*\)\/from|from|used\s+in)\s+operating\s+activities|'
                r'Net\s+cash\s+generated\s+from\s*\/\s*\(\s*used\s+in\s*\)\s*operating[\s\S]{0,20}?activities|'
                r'Net\s+cash\s+flows?\s+generated\s+from\s+operations|'
                r'Net\s+cash\s+(?:generated\s+)?(?:from|used\s+in)\s+operating\s+activities|'
                r'Net\s+cash\s+from\s+operating\s+activities|'
                r'Net\s+Cash\s+\(\s*Used\s+In\s*\)\s*(?:\/)?\s*Flows?\s+From\s+Operating\s+Activities|'
                r'Cash\s+flows\s+from\s+operating\s+activities|'
                r'Net\s+cash\s*\(\s*used\s+in\s*\)\s*(?:\/\s*(?:from|generated\s+from))?\s*operating[\s\S]{0,20}?activities|'
                r'Cash\s*\(\s*used\s+in\s*\)\s*(?:\/\s*(?:from|generated\s+from))?\s*operating[\s\S]{0,20}?activities|'
                r'Net\s+cash\s+flows?.{0,100}?operating\s+activities)'
                r'(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+'
                r'(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-)\s+'
                r'(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-)'
                r'(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-))?'
                r'(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-))?',
                text_content,
                re.IGNORECASE
            )
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Net cash flows generated from (used in) operating activities company label"] =label_only or ""
        results["Net cash flows generated from (used in) operating activities note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Net cash flows generated from (used in) operating activities company current"] = v1 if v1 else ""
            results["Net cash flows generated from (used in) operating activities company prev"] = v2 if v2 else ""
            results["Net cash flows generated from (used in) operating activities group current"] = ""
            results["Net cash flows generated from (used in) operating activities group prev"] = ""
        else:
            results["Net cash flows generated from (used in) operating activities group current"] = v1 if v1 else ""
            results["Net cash flows generated from (used in) operating activities group prev"] = v2 if v2 else ""
            results["Net cash flows generated from (used in) operating activities company current"] = v3 if v3 else ""
            results["Net cash flows generated from (used in) operating activities company prev"] = v4 if v4 else ""

    match = re.search(
            r'(?:(?:Net\s+cash\s+used\s+in\s+investing\s+activities|'
            r'Net\s+cash\s+(?:used\s+in|from)\s+investing\s+activities|'
            r'Net\s+cash\s+flows\s+from\s+\(used\s+in\)\s+investing\s+activities|'
            r'Net\s+cash\s+flows\s+from\s+investing\s+activities|'
            r'Net\s+cash\s+flows\s+used\s+in\s+investing\s+activities'

            r'|Net\s+cash\s+provided\s+by\s+investing\s+activities'
            r'|Cash\s+flows\s+from\s+investing\s+activities'
            r'|Net\s+cash\s+generated\s+from\s*\/\s*\(\s*used\s+in\s*\)\s*investing[\s\S]{0,20}?activities'
            r'|Net\s+cash\s+flows\s+generated\s+from\s+investing\s+activities'
            r'|Cash\s+used\s+in\s+investing\s+activities'
            r'|Net\s+cash\s+from\s+investing\s+activity'
            r'|Cash\s+used\s+in\s+investing\s+activity'
            r'|Net\s+cash\s+generated\s+from\/\(\s*used\s+in\s*\)\s*investing[\s\S]{0,20}?activities'
            r'|Net\s+Cash\s+Flow\s+From\s+\(\s*Used\s+In\s*\)\s+Investing\s+Activities'
            r'|Net\s+cash\s*\(\s*used\s+in\s*\)\s*investing[\s\S]{0,20}?activities'
            r'|Net\s+cash\s*\(\s*used\s+in\s*\)\s*\/\s*from\s*investing[\s\S]{0,20}?activities'
            r'|Net\s+cash\s+flows\s*\(\s*used\s+in\s*\)\s*investing\s+activities'
            r'|Net\s+cash\s+used\s+in\s+investing\s+activities'

            r'))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+'
            r'(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-)\s+'
            r'(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-)'
            r'(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-))?'
            r'(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-))?',
            text_content,
            re.IGNORECASE
        )
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Net cash flows from (used in) investing activities company label"] = label_only or ""
        results["Net cash flows from (used in) investing activities note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Net cash flows from (used in) investing activities company current"] = v1 if v1 else ""
            results["Net cash flows from (used in) investing activities company prev"] = v2 if v2 else ""
            results["Net cash flows from (used in) investing activities group current"] = ""
            results["Net cash flows from (used in) investing activities group prev"] = ""
        else:
            results["Net cash flows from (used in) investing activities group current"] = v1 if v1 else ""
            results["Net cash flows from (used in) investing activities group prev"] = v2 if v2 else ""
            results["Net cash flows from (used in) investing activities company current"] = v3 if v3 else ""
            results["Net cash flows from (used in) investing activities company prev"] = v4 if v4 else ""

    match = re.search(
            r'(?:(?:Net\s+cash\s+(?:\w+\s+){0,3}financing\s+activities|'
            r'Net\s+cash\s+(?:used\s+in|from)\s+financing\s+activities|'
            r'Net\s+cash\s+flows\s+from\s+\(used\s+in\)\s+financing\s+activities|'
            r'Net\s+cash\s+flows\s+from\s+financing\s+activities|'
            r'Net\s+cash\s+(?:flows\s+)?(?:\(used\s+in\)/generated\s+from|used\s+in|from)\s+financing(?:\s+activities|Net\s+cash.*?financing\s+activities)?'

            r'|Net\s+cash\s*\(\s*used\s+in\s*\)\s*\/\s*generated\s+from\s*financing[\s\S]{0,20}?activities'
            r'|Net\s+cash\s+provided\s+by\/\s*\(\s*used\s+in\s*\)\s*financing\s+activities?'
            r'|Cash\s+flows\s+from\s+financing\s+activit(?:y|ies)'
            r'|Net\s+cash\s+generated\s+from\s*\/\s*\(\s*used\s+in\s*\)\s*from\s*financing[\s\S]{0,20}?activities'
            r'|Net\s+cash\s+generated\s+from\s+financing\s+activities'
            r'|Net\s+cash\s+from\s+financing\s+activities'
            r'|Net\s+cash\s+generated\s+from\/\(\s*used\s+in\s*\)\s*financing[\s\S]{0,20}?activities'
            r'|Net\s+cash\s*\(\s*used\s+in\s*\)\s*\/\s*provided\s+by\s*financing\s+activity'
            r'|Net\s+cash\s+provided\s+by\/\s*\(\s*used\s+in\s*\)\s*financing\s+activities'

            r'))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+'
            r'(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-)\s+'
            r'(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-)'
            r'(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-))?'
            r'(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-))?',
            text_content,
            re.IGNORECASE
        )
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Net cash flows from (used in) financing activities company label"] = label_only or ""
        results["Net cash flows from (used in) financing activities note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Net cash flows from (used in) financing activities company current"] = v1 if v1 else ""
            results["Net cash flows from (used in) financing activities company prev"] = v2 if v2 else ""
            results["Net cash flows from (used in) financing activities group current"] = ""
            results["Net cash flows from (used in) financing activities group prev"] = ""
        else:
            results["Net cash flows from (used in) financing activities group current"] = v1 if v1 else ""
            results["Net cash flows from (used in) financing activities group prev"] = v2 if v2 else ""
            results["Net cash flows from (used in) financing activities company current"] = v3 if v3 else ""
            results["Net cash flows from (used in) financing activities company prev"] = v4 if v4 else ""

##################################################################################################
################################### Trade and other receivables ##################################
##################################################################################################

    in_trade_receivables = False

    gc = gp = cc = cp = 0
    labels = set()
    in_trade_receivables = False
    gc_3rd = gp_3rd = cc_3rd = cp_3rd = 0
    gc_rel = gp_rel = cc_rel = cp_rel = 0
    labels_3rd = set()
    labels_rel = set()
    rows_3rd = []
    rows_rel = []
    
    in_note_13_section = False
    note_13_start_row = -1
    processed_any_note_13_data = False
    
    for i, row in enumerate(soup.find_all("tr")):

        cols = [td.get_text(strip=True) for td in row.find_all("td")]

        if not cols:
            continue

        first_col = cols[0].lower() if cols else ""
        full_row_text = " ".join(cols).lower()

        # Anchor: Start collecting once we hit the Note 13 header
        # Relaxed regex to catch split headers like "Trade receivables" or "Other receivables"
        if not in_note_13_section and i > 150:
            if re.search(r'note\s+13|trade\s+(and\s+other\s+)?receivables|other\s+receivables', first_col) or \
               re.search(r'^note\s+13', full_row_text):
                # Ensure it's not a row with numbers (data row)
                v_check = [val for val in cols[1:] if _parse_v(val) != 0]
                if not v_check:
                    in_note_13_section = True
                    note_13_start_row = i
                    # Capture the note number for boundary detection
                    _nm = re.search(r'note\s+(\d+)', full_row_text)
                    note_num = _nm.group(1) if _nm else "13"
                    in_trade_receivables = True # Pre-set to True to catch sub-items immediately
                    processed_any_note_13_data = False
                    continue

        # Stop condition: End of Note section
        if in_note_13_section:
            # If we hit the next note or Cash...
            if re.search(r'note\s+\d+|cash\s+and\s+cash\s+equivalents|total\s+financial\s+assets', first_col) or \
               re.search(r'^note\s+\d+', full_row_text):
                
                # Check if it's the SAME note header (sometimes repeated)
                if re.search(rf'note\s+{note_num}', first_col) or re.search(rf'^note\s+{note_num}', full_row_text):
                    continue

                # TOC Skip Logic: If we found another Note header within 15 rows of the start AND haven't processed data,
                # it's likely the Table of Contents. Reset and keep searching.
                if (i - note_13_start_row) < 15 and not processed_any_note_13_data:
                    in_note_13_section = False
                    continue
                else:
                    in_note_13_section = False
                    break

        if not in_note_13_section:
            continue

        # If we reach here, we are in the potential Note 13 section
        if "trade receivables" in first_col:
            in_trade_receivables = True
            # We don't continue here to allow data processing if the row has values
        
        # Check if this row has actual numeric data (to validate we're in a table)
        v_check_data = [val for val in cols[1:] if _parse_v(val) != 0]
        if v_check_data:
            processed_any_note_13_data = True

        if in_trade_receivables and any(x in first_col for x in [
            "note", "2025", "2024", "other receivables", "trade payables",
            "current liabilities", "non-current liabilities", "equity"
        ]):
            # If we see labels/headers, stay in section but don't treat them as data yet
            # Unless they are 'Other receivables' which marks the transition
            if any(y in first_col for y in ["2025", "2024", "note"]):
                continue
            # End of TR sub-section
            if any(z in first_col for z in ["other receivables", "trade payables", "current liabilities"]):
                in_trade_receivables = False

        if not in_trade_receivables:
            # Check for generic 'Other' keywords even if TR is False
            if any(nt in first_col for nt in ["other receivables", "non-trade"]):
                pass # Allow to fall through to label processing
            else:
                continue

        lbl = re.sub(r'\(.*?\)', '', cols[0]).strip()
        if not lbl: continue

        # Robust Column Extraction: Ignore empty spacer cells ('') and capture first 4 valid data points
        v_list = [val for val in cols[1:] if _parse_v(val) != 0 or val in ['-', 'Nil', 'nil', '0']]
        v = [_parse_v(x) for x in v_list[:4]] + [0] * (4 - len(v_list[:4]))
        v1, v2, v3, v4 = v


        # Mapping for Third Party and Related Party
        is_rel = bool(re.search(r'Related\s+parties|Related\s+companies|Related\s+corp', lbl, re.IGNORECASE))
        is_3rd = any(x in lbl.lower() for x in ["third parties", "non-related parties", "external parties"])
        
        if is_rel:
            labels_rel.add(lbl)
            if any(v):
                gc_rel += v1; gp_rel += v2; cc_rel += v3; cp_rel += v4
                rows_rel.append({"label": lbl, "group_current": v1, "group_previous": v2, "company_current": v3, "company_previous": v4})
        elif is_3rd:
            labels_3rd.add(lbl)
            if any(v):
                gc_3rd += v1; gp_3rd += v2; cc_3rd += v3; cp_3rd += v4
                rows_3rd.append({"label": lbl, "group_current": v1, "group_previous": v2, "company_current": v3, "company_previous": v4})

    if rows_3rd:
        footnotes["trade_receivables_due_from_third_parties_curr_and_nc"] = rows_3rd
    if labels_3rd:
        results["Trade receivables (excluding contract assets) due from third parties, current and non-current company label"] = " | ".join(sorted(labels_3rd))
        if results.get("Nature of financial statements", "").lower() == "company":
            results["Trade receivables (excluding contract assets) due from third parties, current and non-current company current"] = f"{cc_3rd:,}" if cc_3rd else ""
            results["Trade receivables (excluding contract assets) due from third parties, current and non-current company prev"]    = f"{cp_3rd:,}" if cp_3rd else ""
        else:
            results["Trade receivables (excluding contract assets) due from third parties, current and non-current group current"]   = f"{gc_3rd:,}" if gc_3rd else ""
            results["Trade receivables (excluding contract assets) due from third parties, current and non-current group prev"]      = f"{gp_3rd:,}" if gp_3rd else ""
            results["Trade receivables (excluding contract assets) due from third parties, current and non-current company current"] = f"{cc_3rd:,}" if cc_3rd else ""
            results["Trade receivables (excluding contract assets) due from third parties, current and non-current company prev"]    = f"{cp_3rd:,}" if cp_3rd else ""

    if rows_rel:
        footnotes["trade_receivables_due_from_related_parties_curr_and_nc"] = rows_rel
    if labels_rel:
        results["Trade receivables (excluding contract assets) due from related parties, current and non-current company label"] = "Trade receivables - Related parties, " + " | ".join(sorted(labels_rel))
        if results.get("Nature of financial statements", "").lower() == "company":
            results["Trade receivables (excluding contract assets) due from related parties, current and non-current company current"] = f"{cc_rel:,}" if cc_rel else ""
            results["Trade receivables (excluding contract assets) due from related parties, current and non-current company prev"]    = f"{cp_rel:,}" if cp_rel else ""
        else:
            results["Trade receivables (excluding contract assets) due from related parties, current and non-current group current"]   = f"{gc_rel:,}" if gc_rel else ""
            results["Trade receivables (excluding contract assets) due from related parties, current and non-current group prev"]      = f"{gp_rel:,}" if gp_rel else ""
            results["Trade receivables (excluding contract assets) due from related parties, current and non-current company current"] = f"{cc_rel:,}" if cc_rel else ""
            results["Trade receivables (excluding contract assets) due from related parties, current and non-current company prev"]    = f"{cp_rel:,}" if cp_rel else ""

    # --- Regex-based extraction (Fallbacks if soup failed or items are outside the main table) ---
    if receivables_note_text:
        _sep = r'[ \t\xa0\u200b]*(?:\r?\n[ \t\xa0\u200b]*){0,8}'
        _sep_c = r'[: \t\xa0\u200b]*(?:\r?\n[ \t\xa0\u200b]*){0,8}'

        # 1. Third Parties
        if not labels_3rd:
            tp_pat = (r'(?:' + _R('Third parties') + r'|' + _R('Third party customers') + r'|' + _R('Trade receivables - third parties') + r')'
                      + _sep_c + r'([\w\-]+)?'           # optional note
                      + _sep_c + r'([\(]?[\d,]{2,}[\)]?|[\-\u2013\u2014\u2212])' # v1
                      + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?'    # v2
                      + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?'    # v3
                      + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?')   # v4
            tp_m = re.search(tp_pat, receivables_note_text)
            if tp_m:
                rv1, rv2, rv3, rv4 = map(normalize, [tp_m.group(2), tp_m.group(3), tp_m.group(4), tp_m.group(5)])
                results["Trade receivables (excluding contract assets) due from third parties, current and non-current company label"] = "Third parties (regex)"
                if results.get("Nature of financial statements", "").lower() == "company":
                    results["Trade receivables (excluding contract assets) due from third parties, current and non-current company current"] = rv1
                    results["Trade receivables (excluding contract assets) due from third parties, current and non-current company prev"]    = rv2
                else:
                    results["Trade receivables (excluding contract assets) due from third parties, current and non-current group current"]   = rv1
                    results["Trade receivables (excluding contract assets) due from third parties, current and non-current group prev"]      = rv2
                    results["Trade receivables (excluding contract assets) due from third parties, current and non-current company current"] = rv3
                    results["Trade receivables (excluding contract assets) due from third parties, current and non-current company prev"]    = rv4

        # 2. Related Parties
        if not labels_rel:
            # Pattern: match label then capture up to 4 numbers on following lines
            rp_pat = (r'(?:' + _R('Related parties') + r'|' + _R('Related companies') + r'|' + _R('Trade receivables - related parties') + r')'
                      + _sep_c + r'([\w\-]+)?'           # optional note
                      + _sep_c + r'([\(]?[\d,]{2,}[\)]?|[\-\u2013\u2014\u2212])' # v1
                      + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?'    # v2
                      + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?'    # v3
                      + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?')   # v4
            rp_m = re.search(rp_pat, receivables_note_text)
            if rp_m:

                rv1, rv2, rv3, rv4 = map(normalize, [rp_m.group(2), rp_m.group(3), rp_m.group(4), rp_m.group(5)])
                results["Trade receivables (excluding contract assets) due from related parties, current and non-current company label"] = "Trade receivables - Related parties (regex)"
                if results.get("Nature of financial statements", "").lower() == "company":
                    results["Trade receivables (excluding contract assets) due from related parties, current and non-current company current"] = rv1
                    results["Trade receivables (excluding contract assets) due from related parties, current and non-current company prev"]    = rv2
                else:
                    results["Trade receivables (excluding contract assets) due from related parties, current and non-current group current"]   = rv1
                    results["Trade receivables (excluding contract assets) due from related parties, current and non-current group prev"]      = rv2
                    results["Trade receivables (excluding contract assets) due from related parties, current and non-current company current"] = rv3
                    results["Trade receivables (excluding contract assets) due from related parties, current and non-current company prev"]    = rv4

        # 3. Total Trade and Other Receivables (from Note 13)
        tot_pat = (r'(?:Total\s+trade\s+and\s+other\s+receivables?|Total\s+receivables?|' + _R('Total TOR') + r')'
                   + _sep_c + r'([\w\-]+)?'           # optional note
                   + _sep_c + r'([\(]?[\d,]{5,}[\)]?|[\-\u2013\u2014\u2212])' # v1
                   + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?'    # v2
                   + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?'    # v3
                   + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?')   # v4
        tot_m = re.search(tot_pat, receivables_note_text, re.IGNORECASE)
        if tot_m:
            rv1, rv2, rv3, rv4 = map(normalize, [tot_m.group(2), tot_m.group(3), tot_m.group(4), tot_m.group(5)])
            if results.get("Nature of financial statements", "").lower() == "company":
                results["Total trade and other receivables, current and non-current company current"] = rv1
                results["Total trade and other receivables, current and non-current company prev"]    = rv2
            else:
                results["Total trade and other receivables, current and non-current group current"]   = rv1
                results["Total trade and other receivables, current and non-current group prev"]      = rv2
                results["Total trade and other receivables, current and non-current company current"] = rv3
                results["Total trade and other receivables, current and non-current company prev"]    = rv4


    # Contract Assets - Regex update (Sync with Validator)
    _sep = r'[ \t\xa0\u200b]*(?:\r?\n[ \t\xa0\u200b]*){0,8}'
    _sep_c = r'[: \t\xa0\u200b]*(?:\r?\n[ \t\xa0\u200b]*){0,8}'
    ca_pat = (_R('Contract assets')
              + _sep_c + r'([\w\-]+)?'
              + _sep_c + r'([\(]?[\d,]{3,}[\)]?|[\-\u2013\u2014\u2212])'
              + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?'
              + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?'
              + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?')
    match = re.search(ca_pat, receivables_note_text)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Contract assets, current and non-current company label"] = label_only or ""
        results["Contract assets, current and non-current note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements", "").lower() == "company":
            results["Contract assets, current and non-current company current"] = v1 if v1 else ""
            results["Contract assets, current and non-current company prev"] = v2 if v2 else ""
            results["Contract assets, current and non-current group current"] = ""
            results["Contract assets, current and non-current group prev"] = ""
        else:
            results["Contract assets, current and non-current group current"] = v1 if v1 else ""
            results["Contract assets, current and non-current group prev"] = v2 if v2 else ""
            results["Contract assets, current and non-current company current"] = v3 if v3 else ""
            results["Contract assets, current and non-current company prev"] = v4 if v4 else ""


        
    in_receivables_section = False

    _ntr_gc = _ntr_gp = _ntr_cc = _ntr_cp = 0
    _ntr_labels = []
    rows = []

    for row in soup.find_all("tr"):
        cols = [td.get_text(strip=True) for td in row.find_all("td")]

        if not cols:
            continue

        first_col = cols[0].lower()
        if any(x in first_col for x in [
            "trade and other receivables",
            "other receivables",
            "non-trade receivables"
        ]):
            in_receivables_section = True
            continue

        if in_receivables_section and any(x in first_col for x in [
            "trade payables",
            "liabilities",
            "equity",
            "cash and cash equivalents"
        ]):
            in_receivables_section = False

        if not in_receivables_section:
            continue

        # Re-using the same anchoring for Non-trade inside the loop if needed, 
        # but the restricted Row Loop (above) will already prevent most leakage.
        # Ensure we only pick up non-trade items if they are likely receivables.
        if any(x in first_col for x in [
            "other receivables",
            "non-trade",
            "amount due from",
            "due from",
            "advance",
            "interest receivable",
            "deposit",
            # "prepayment" -> Removed 'prepayment' if not explicitly in Note 13
        ]):
            # Exclusion filter for Payables or unrelated items
            if any(y in first_col for y in ["payables", "liability", "accrued operating"]):
                continue

            # Robust Column Extraction: Handle potential Note column
            # We want to skip the first column if it's likely a Note number (small integer) 
            # and there are 4 more numeric values following it.
            temp_v = []
            for val in cols[1:]:
                p_v = _parse_v(val)
                if p_v != 0 or val in ['-', 'Nil', 'nil', '0']:
                    temp_v.append(p_v)
            
            # If we have 5 values and the first is small, it's likely [Note, GC, GP, CC, CP]
            if len(temp_v) >= 5 and temp_v[0] < 100:
                v_list = temp_v[1:]
            else:
                v_list = temp_v

            v = [x for x in v_list[:4]] + [0] * (4 - len(v_list[:4]))
            v1, v2, v3, v4 = v


            if not any([v1, v2, v3, v4]) and not any(x in v_list[:4] for x in [0]): # check for explicit zeros
                if not v_list: continue

            label_clean = cols[0].strip()
            _ntr_labels.append(label_clean)

            if results.get("Nature of financial statements", "").lower() == "company":
                _ntr_cc += v1
                _ntr_cp += v2
            else:
                _ntr_gc += v1
                _ntr_gp += v2
                _ntr_cc += v3
                _ntr_cp += v4


            rows.append({
                "label": label_clean,
                "group_current": v1,
                "group_previous": v2,
                "company_current": v3,
                "company_previous": v4,
            })
    
    if rows:
        footnotes["non_trade_receivables_curr_and_nc"] = rows

    if _ntr_labels:
        results["Non-trade receivables, current and non-current company label"]   = " | ".join(_ntr_labels)
        results["Non-trade receivables, current and non-current note"]            = ""
        results["Non-trade receivables, current and non-current group current"]   = f"{_ntr_gc:,}" if _ntr_gc else "-"
        results["Non-trade receivables, current and non-current group prev"]      = f"{_ntr_gp:,}" if _ntr_gp else "-"
        results["Non-trade receivables, current and non-current company current"] = f"{_ntr_cc:,}" if _ntr_cc else "-"
        results["Non-trade receivables, current and non-current company prev"]    = f"{_ntr_cp:,}" if _ntr_cp else "-"

    # Total TOR - Regex update (Sync with Validator + Fallback)
    _sep = r'[ \t\xa0\u200b]*(?:\r?\n[ \t\xa0\u200b]*){0,8}'
    _sep_c = r'[: \t\xa0\u200b]*(?:\r?\n[ \t\xa0\u200b]*){0,8}'
    _gap = r'(?:[ \t\xa0\u200b]*(?:\r?\n[ \t\xa0\u200b]*){0,12})'
    
    # Prioritize labels that explicitly start with 'Total' to avoid matching the section heading
    _lbl_base = _R('Total trade and other receivables') + r'|' + _R('Total Trade and other receivables') + r'|' + _R('Total')

    
    # Use (?im) to allow matching anywhere in the note section, not just the start
    tt_pat = rf'(?im)^\s*(?:{_lbl_base})\s*(?:\(total\))?[ \t]*' + _gap + _sep_c + r'()?' + _sep_c + r'([\(]?[\d,]{5,}[\)]?|[\-\u2013\u2014\u2212])' + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?' + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?' + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?'
    
    match = re.search(tt_pat, receivables_note_text)
    if not match:
        # Extreme fallback for Univar: "Total trade and other" then "receivables" on next line
        _lbl_univar = _R('Total trade and other') + r'(?:[ \t\xa0\u200b]*(?:\r?\n[ \t\xa0\u200b]*)*)' + _R('receivables')
        tt_pat_u = rf'(?im)^\s*(?:{_lbl_univar})\s*' + _gap + _sep_c + r'()?' + _sep_c + r'([\(]?[\d,]{5,}[\)]?|[\-\u2013\u2014\u2212])' + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?' + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?' + _sep + r'([\(]?[\d,]+[\)]?|[\-\u2013\u2014\u2212])?'
        match = re.search(tt_pat_u, receivables_note_text)



        
    if not match:
        # Fallback for vertical unlabeled totals (5003_HSO and Univar styles)
        match = re.search(r'(?ms)^\s*()([\(]?[\d,]{5,}[\)]?)[ \t\xa0]*(?:\r?\n[ \t\xa0]*){1,6}([\(]?[\d,]{5,}[\)]?)[ \t\xa0]*(?:\r?\n[ \t\xa0]*){1,6}([\(]?[\d,]{5,}[\)]?)[ \t\xa0]*(?:\r?\n[ \t\xa0]*){1,6}([\(]?[\d,]{5,}[\)]?)[ \t\xa0]*(?=\r?\n[ \t\xa0\u200b]*\r?\n[ \t\xa0\u200b]*\r?\n|\s*$)', receivables_note_text)
        
    if not match:
        match = re.search(r'(?ms)^\s*()([\(]?[\d,]{5,}[\)]?)[ \t\xa0]*(?:\r?\n[ \t\xa0]*){1,6}([\(]?[\d,]{5,}[\)]?)[ \t\xa0]*()()(?=\r?\n[ \t\xa0\u200b]*\r?\n|\s*$)', receivables_note_text)

    if match:
        results["Total trade and other receivables, current and non-current note"] = match.group(1) or ""
        # Handle cases where only 2 values are captured (v1, v2) but regex expected 4
        # We need to be careful with group numbering based on which regex matched
        res_groups = [g for g in match.groups()[1:] if g is not None]
        v1 = res_groups[0] if len(res_groups) > 0 else ""
        v2 = res_groups[1] if len(res_groups) > 1 else ""
        v3 = res_groups[2] if len(res_groups) > 2 else ""
        v4 = res_groups[3] if len(res_groups) > 3 else ""

        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements", "").lower() == "company":
            results["Total trade and other receivables, current and non-current company current"] = v1 if v1 else ""
            results["Total trade and other receivables, current and non-current company prev"] = v2 if v2 else ""
            results["Total trade and other receivables, current and non-current group current"] = ""
            results["Total trade and other receivables, current and non-current group prev"] = ""
        else:
            results["Total trade and other receivables, current and non-current group current"] = v1 if v1 else ""
            results["Total trade and other receivables, current and non-current group prev"] = v2 if v2 else ""
            results["Total trade and other receivables, current and non-current company current"] = v3 if v3 else ""
            results["Total trade and other receivables, current and non-current company prev"] = v4 if v4 else ""

##################################################################################################
################################### Disclosure of Right-of-Use Assets ############################
##################################################################################################

    match = re.search(r'(?:(?:Net\s+book\s+value\s+of\s+right-of-use\s+assets\s+classified\s+in\s+property,\s+plant\s+and\s+equipment|Right-of-use\s+assets\s+-\s+property))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Net book value of right-of-use assets classified in property, plant and equipment company label"] = label_only or ""
        results["Net book value of right-of-use assets classified in property, plant and equipment note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Net book value of right-of-use assets classified in property, plant and equipment group current"] =""
            results["Net book value of right-of-use assets classified in property, plant and equipment group prev"] =""
            results["Net book value of right-of-use assets classified in property, plant and equipment company current"] =v1 if v1 else ""
            results["Net book value of right-of-use assets classified in property, plant and equipment company prev"] = v2 if v2 else ""
        else:
            results["Net book value of right-of-use assets classified in property, plant and equipment group current"] = v1 if v1 else ""
            results["Net book value of right-of-use assets classified in property, plant and equipment group prev"] = v2 if v2 else ""
            results["Net book value of right-of-use assets classified in property, plant and equipment company current"] = v3 if v3 else ""
            results["Net book value of right-of-use assets classified in property, plant and equipment company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Net\s+book\s+value\s+of\s+right-of-use\s+assets\s+classified\s+in\s+intangible\s+assets(?:\s+\(excluding\s+goodwill\))?|Right-of-use\s+assets\s+-\s+intangible))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Net book value of right-of-use assets classified in intangible assets (excluding goodwill) company label"] = label_only or ""
        results["Net book value of right-of-use assets classified in intangible assets (excluding goodwill) note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Net book value of right-of-use assets classified in intangible assets (excluding goodwill) group current"] =""
            results["Net book value of right-of-use assets classified in intangible assets (excluding goodwill) group prev"] =""
            results["Net book value of right-of-use assets classified in intangible assets (excluding goodwill) company current"] =v1 if v1 else ""
            results["Net book value of right-of-use assets classified in intangible assets (excluding goodwill) company prev"] = v2 if v2 else ""
        else:
            results["Net book value of right-of-use assets classified in intangible assets (excluding goodwill) group current"] = v1 if v1 else ""
            results["Net book value of right-of-use assets classified in intangible assets (excluding goodwill) group prev"] = v2 if v2 else ""
            results["Net book value of right-of-use assets classified in intangible assets (excluding goodwill) company current"] = v3 if v3 else ""
            results["Net book value of right-of-use assets classified in intangible assets (excluding goodwill) company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Net\s+book\s+value\s+of\s+right-of-use\s+assets\s+classified\s+in\s+other\s+assets|Right-of-use\s+assets))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Net book value of right-of-use assets classified in other assets company label"] = label_only or ""
        results["Net book value of right-of-use assets classified in other assets note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Net book value of right-of-use assets classified in other assets group current"] =""
            results["Net book value of right-of-use assets classified in other assets group prev"] =""
            results["Net book value of right-of-use assets classified in other assets company current"] = v1 if v1 else ""
            results["Net book value of right-of-use assets classified in other assets company prev"] = v2 if v2 else ""
        else:
            results["Net book value of right-of-use assets classified in other assets group current"] = v1 if v1 else ""
            results["Net book value of right-of-use assets classified in other assets group prev"] = v2 if v2 else ""
            results["Net book value of right-of-use assets classified in other assets company current"] = v3 if v3 else ""
            results["Net book value of right-of-use assets classified in other assets company prev"] = v4 if v4 else ""

########################################################################################################
############################ Trade and Other Payables ##################################################
########################################################################################################

    
    match = re.search(
        r'(?:'
        r'Trade\s+payables\s*:?\s*(?:[\s\S]{0,300}?)(?:-\s*)?Third\s+parties'
        r'|'
        r'Trade\s+payables(?:\s+\(excluding\s+contract\s+liabilities\))?(?:\s+due\s+to\s+third\s+parties)?(?:,\s*current\s*and\s*non-current)?'
        r')'
        r'(?:\s+(?:Note\s+)?([\w\-]+))?'
        r'\s+([\(]?[\d,]+[\)]?|\-|Nil|nil)'
        r'\s+([\(]?[\d,]+[\)]?|\-|Nil|nil)'
        r'(?:\s+([\(]?[\d,]+[\)]?|\-|Nil|nil))?'
        r'(?:\s+([\(]?[\d,]+[\)]?|\-|Nil|nil))?',
        payables_note_text,
        re.IGNORECASE
    )
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Trade payables (excluding contract liabilities) due to third parties, current and non-current company label"] = label_only or ""
        results["Trade payables (excluding contract liabilities) due to third parties, current and non-current note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Trade payables (excluding contract liabilities) due to third parties, current and non-current group current"] =""
            results["Trade payables (excluding contract liabilities) due to third parties, current and non-current group prev"] =""
            results["Trade payables (excluding contract liabilities) due to third parties, current and non-current company current"] = v1 if v1 else ""
            results["Trade payables (excluding contract liabilities) due to third parties, current and non-current company prev"] = v2 if v2 else ""
        else:
            results["Trade payables (excluding contract liabilities) due to third parties, current and non-current group current"] = v1 if v1 else ""
            results["Trade payables (excluding contract liabilities) due to third parties, current and non-current group prev"] = v2 if v2 else ""
            results["Trade payables (excluding contract liabilities) due to third parties, current and non-current company current"] = v3 if v3 else ""
            results["Trade payables (excluding contract liabilities) due to third parties, current and non-current company prev"] = v4 if v4 else ""
    match = re.search(
        r'Trade\s+payables\s*:?\s*'
        r'(?:[\s\S]{0,500}?)'
        r'(?:-\s*)?Related\s+part(?:y|ies)|Related\s+companies'
        r'(?:\s*\(Note\s*([\w\-]+)\))?'
        r'\s+'
        r'([\(]?[\d,]+[\)]?|\-|Nil|nil)'
        r'\s+'
        r'([\(]?[\d,]+[\)]?|\-|Nil|nil)'
        r'(?:\s+([\(]?[\d,]+[\)]?|\-|Nil|nil))?'
        r'(?:\s+([\(]?[\d,]+[\)]?|\-|Nil|nil))?',
        payables_note_text,
        re.IGNORECASE
    )
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Trade payables (excluding contract liabilities) due to related parties, current and non-current company label"] = label_only or ""
        results["Trade payables (excluding contract liabilities) due to related parties, current and non-current note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Trade payables (excluding contract liabilities) due to related parties, current and non-current group current"] =""
            results["Trade payables (excluding contract liabilities) due to related parties, current and non-current group prev"] =""
            results["Trade payables (excluding contract liabilities) due to related parties, current and non-current company current"] = v1 if v1 else ""
            results["Trade payables (excluding contract liabilities) due to related parties, current and non-current company prev"] = v2 if v2 else ""
        else:    
            results["Trade payables (excluding contract liabilities) due to related parties, current and non-current group current"] = v1 if v1 else ""
            results["Trade payables (excluding contract liabilities) due to related parties, current and non-current group prev"] = v2 if v2 else ""
            results["Trade payables (excluding contract liabilities) due to related parties, current and non-current company current"] = v3 if v3 else ""
            results["Trade payables (excluding contract liabilities) due to related parties, current and non-current company prev"] = v4 if v4 else ""

    match = re.search(r'(?:[\-]\s*)?(?:(?:Contract\s+liabilities(?:\s+\(including\s+deferred\s+income\))?(?:,\s+current\s+and\s+non-current)?))(?:\s+(?:&#160;\s+)?[\(]?(?:Note\s+)?([\w\-]+)[\)]?)?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', payables_note_text, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Contract liabilities (including deferred income), current and non-current company label"] = label_only or ""
        results["Contract liabilities (including deferred income), current and non-current note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Contract liabilities (including deferred income), current and non-current group current"] =""
            results["Contract liabilities (including deferred income), current and non-current group prev"] =""
            results["Contract liabilities (including deferred income), current and non-current company current"] = v1 if v1 else ""
            results["Contract liabilities (including deferred income), current and non-current company prev"] = v2 if v2 else ""
        else:
            results["Contract liabilities (including deferred income), current and non-current group current"] = v1 if v1 else ""
            results["Contract liabilities (including deferred income), current and non-current group prev"] = v2 if v2 else ""
            results["Contract liabilities (including deferred income), current and non-current company current"] = v3 if v3 else ""
            results["Contract liabilities (including deferred income), current and non-current company prev"] = v4 if v4 else ""

    _ntp_note_m = re.search(
        r'\b\d{1,2}\s+TRADE\s+AND\s+OTHER\s+PAYABLES\b',
        text_content, re.IGNORECASE
    )
    _ntp_note_end = re.search(
        r'PROVISION\s+FOR\s+RESTORATION|LEASE\s+LIABILITIES|DEFERRED\s+TAX',
        text_content[_ntp_note_m.start():] if _ntp_note_m else '',
        re.IGNORECASE
    )
    _top_note_text = (
        text_content[_ntp_note_m.start(): _ntp_note_m.start() + _ntp_note_end.start()]
        if _ntp_note_m and _ntp_note_end else
        text_content[_ntp_note_m.start(): _ntp_note_m.start() + 1500] if _ntp_note_m else ''
    )
    _ntp_start = _top_note_text.find('Non-trade payables')
    _ntp_end   = _top_note_text.find('Less:', _ntp_start if _ntp_start != -1 else 0)
    _ntp_chunk = (
        _top_note_text[_ntp_start:_ntp_end]
        if _ntp_start != -1 and _ntp_end != -1 else _top_note_text
    )

    _v  = r'([\(]?[\d,]+[\)]?|\-)'
    _vv = r'\s+' + _v + r'\s+' + _v + r'(?:\s+' + _v + r')?(?:\s+' + _v + r')?'

    _NTP_ITEMS = [
        ('Third parties',            r'\-\s*Third\s+parties'),
        ('Related party',            r'\-\s*Related\s+part(?:y|ies)(?:\s+\(Note\s+\d+\))?'),
        ('Subsidiary',               r'\-\s*Subsidiary(?:\s+\(Note\s+\d+\))?'),
        ('Director of subsidiaries', r'\-\s*Director\s+of\s+subsidiaries(?:\s+\(Note\s+\d+\))?'),
        ('Value-added tax payables', r'Value[\-\s]added\s+tax\s+payables?'),
        ('Accruals',                 r'\bAccruals\b'),
    ]

    _ntp_gc, _ntp_gp, _ntp_cc, _ntp_cp = 0, 0, 0, 0
    _ntp_labels = []

    for _lbl, _pat in _NTP_ITEMS:
        _m = re.search(_pat + _vv, _ntp_chunk, re.IGNORECASE)
        if not _m:
            continue
        _v1 = _parse_v(_m.group(1))
        _v2 = _parse_v(_m.group(2))
        _v3 = _parse_v(_m.group(3)) if _m.group(3) else 0
        _v4 = _parse_v(_m.group(4)) if _m.group(4) else 0

        if not any([_v1, _v2, _v3, _v4]):
            continue

        _ntp_labels.append(_lbl)

        if results.get("Nature of financial statements") == "company":
            _ntp_cc += _v1
            _ntp_cp += _v2
        else:
            _ntp_gc += _v1
            _ntp_gp += _v2
            _ntp_cc += _v3
            _ntp_cp += _v4
    
        rows.append({
                "label": _lbl,
                "group_current": _v1,
                "group_previous": _v2,
                "company_current": _v3,
                "company_previous": _v4,
            })
    
    if rows:
        footnotes["top_non_trade_payables_current_and_non_current"] = rows


    if _ntp_labels:
        results["Non-trade payables, current and non-current company label"]   = " | ".join(_ntp_labels)
        results["Non-trade payables, current and non-current note"]            = ""
        results["Non-trade payables, current and non-current group current"]   = f"{_ntp_gc:,}" if _ntp_gc else ""
        results["Non-trade payables, current and non-current group prev"]      = f"{_ntp_gp:,}" if _ntp_gp else ""
        results["Non-trade payables, current and non-current company current"] = f"{_ntp_cc:,}" if _ntp_cc else ""
        results["Non-trade payables, current and non-current company prev"]    = f"{_ntp_cp:,}" if _ntp_cp else ""
    
    match = re.search(r'Total\s+trade\s+and\s+other\s+payables,?(?:\s*current\s*and\s*non-current)?' 
        r'[\s\S]*?([\(]?[\d,]{2,}[\)]?)\s+([\(]?[\d,]{2,}[\)]?)' 
        r'(?:\s+([\(]?[\d,]+[\)]?))?(?:\s+([\(]?[\d,]+[\)]?))?',
        text_content,
        re.IGNORECASE | re.DOTALL
        )
    if not match:
        match = re.search(r'(?:Total\s+trade\s+and\s+other\s+payables(?:,?\s*current\s*and\s*non-current)?):?(?:[\s\S]*?(?:Note\s+)?(?!(?:Group|Company|20\d\d)\b)([a-zA-Z][\w\-]*\d*|\(\d+\)))?,?\s+([\(]?[\d,]{2,}[\)]?|\-|Nil|nil)(?:\s*\[\d+\])?\s+([\(]?[\d,]{2,}[\)]?|\-|Nil|nil)(?:\s*\[\d+\])?(?:\s+([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s*\[\d+\])?)?(?:\s+([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s*\[\d+\])?)?',
            payables_note_text,
            re.IGNORECASE | re.DOTALL
            )
    if match:
        if len(match.groups()) == 4:
            v1, v2, v3, v4 = match.groups()
            note = ""
        else:
            note = match.group(1) or ""
            v1 = match.group(2)
            v2 = match.group(3)
            v3 = match.group(4)
            v4 = match.group(5)
            
        results["Total trade and other payables, current and non-current note"] = note
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Total trade and other payables, current and non-current group current"] =""
            results["Total trade and other payables, current and non-current group prev"] =""
            results["Total trade and other payables, current and non-current company current"] = v1 if v1 else ""
            results["Total trade and other payables, current and non-current company prev"] = v2 if v2 else ""
        else:
            results["Total trade and other payables, current and non-current group current"] = v1 if v1 else ""
            results["Total trade and other payables, current and non-current group prev"] = v2 if v2 else ""
            results["Total trade and other payables, current and non-current company current"] = v3 if v3 else ""
            results["Total trade and other payables, current and non-current company prev"] = v4 if v4 else ""

########################################################################################################
############################ Loans and Borrowings ######################################################
########################################################################################################

    match = re.search(r'(?:(?:Bank\s+overdrafts(?:,\s+current\s+and\s+non-current)?))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', payables_note_text, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Bank overdrafts, current and non-current company label"] = label_only or ""
        results["Bank overdrafts, current and non-current note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Bank overdrafts, current and non-current group current"] =""
            results["Bank overdrafts, current and non-current group prev"] =""
            results["Bank overdrafts, current and non-current company current"] = v1 if v1 else ""
            results["Bank overdrafts, current and non-current company prev"] = v2 if v2 else ""
        else:
            results["Bank overdrafts, current and non-current group current"] = v1 if v1 else ""
            results["Bank overdrafts, current and non-current group prev"] = v2 if v2 else ""
            results["Bank overdrafts, current and non-current company current"] = v3 if v3 else ""
            results["Bank overdrafts, current and non-current company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Secured\s+bank\s+borrowings(?:,\s+current\s+and\s+non-current)?))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', payables_note_text, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Secured bank borrowings, current and non-current company label"] = label_only or ""
        results["Secured bank borrowings, current and non-current note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Secured bank borrowings, current and non-current group current"] =""
            results["Secured bank borrowings, current and non-current group prev"] =""
            results["Secured bank borrowings, current and non-current company current"] = v1 if v1 else ""
            results["Secured bank borrowings, current and non-current company prev"] = v2 if v2 else ""
        else:
            results["Secured bank borrowings, current and non-current group current"] = v1 if v1 else ""
            results["Secured bank borrowings, current and non-current group prev"] = v2 if v2 else ""
            results["Secured bank borrowings, current and non-current company current"] = v3 if v3 else ""
            results["Secured bank borrowings, current and non-current company prev"] = v4 if v4 else ""
    
    _loans_m = re.search(
        r'\b\d{1,2}\s+(?:BANK\s+LOANS?|LOANS?\s+AND\s+BORROWINGS?)\b',
        text_content, re.IGNORECASE
    )
    _loans_end = re.search(
        r'Management\s+is\s+of\s+the\s+opinion|Fair\s+value|TRADE\s+AND\s+OTHER\s+PAYABLES',
        text_content[_loans_m.start():] if _loans_m else '',
        re.IGNORECASE
    )
    _loans_text = (
        text_content[_loans_m.start(): _loans_m.start() + _loans_end.start() + 50]
        if _loans_m and _loans_end else
        text_content[_loans_m.start(): _loans_m.start() + 1000] if _loans_m else ''
    )

    _loan_row = re.compile(
        r'(Loan\s+[A-Z\d]+(?:\s*[\(\-][^\n\d]{0,30}[\)\-])?)'  
        r'\s+([\(]?[\d,]+[\)]?|\-)'                              
        r'\s+([\(]?[\d,]+[\)]?|\-)',                             
        re.IGNORECASE
    )

    _loans_gc, _loans_gp, _loans_cc, _loans_cp = 0, 0, 0, 0
    _loans_labels = []

    _loans_gross_text = re.split(r'Less\s*:', _loans_text, maxsplit=1)[0]

    for _m in _loan_row.finditer(_loans_gross_text):
        _lbl = _m.group(1).strip()
        _v1  = _parse_v(_m.group(2))
        _v2  = _parse_v(_m.group(3))

        if not _v1 and not _v2:
            continue

        _loans_labels.append(_lbl)

        if results.get("Nature of financial statements") == "company":
            _loans_cc += _v1
            _loans_cp += _v2
        else:
            _loans_gc += _v1
            _loans_gp += _v2
        
        rows.append({
                "label": _lbl,
                "group_current": _v1,
                "group_previous": _v2,
            })
    
    if rows:
        footnotes["lob_unsecured_bank_borrowings_current_and_non_current"] = rows

    if _loans_labels:
        results["Unsecured bank borrowings, current and non-current company label"]   = " | ".join(_loans_labels)
        results["Unsecured bank borrowings, current and non-current note"]            = ""
        results["Unsecured bank borrowings, current and non-current group current"]   = f"{_loans_gc:,}" if _loans_gc else ""
        results["Unsecured bank borrowings, current and non-current group prev"]      = f"{_loans_gp:,}" if _loans_gp else ""
        results["Unsecured bank borrowings, current and non-current company current"] = f"{_loans_cc:,}" if _loans_cc else ""
        results["Unsecured bank borrowings, current and non-current company prev"]    = f"{_loans_cp:,}" if _loans_cp else ""

    match = re.search(r'(?:(?:Other\s+borrowings(?:,\s+current\s+and\s+non-current)?))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', payables_note_text, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Other borrowings, current and non-current company label"] = label_only or ""
        results["Other borrowings, current and non-current note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Other borrowings, current and non-current group current"] =""
            results["Other borrowings, current and non-current group prev"] =""
            results["Other borrowings, current and non-current company current"] = v1 if v1 else ""
            results["Other borrowings, current and non-current company prev"] = v1 if v1 else ""
        else:
            results["Other borrowings, current and non-current group current"] = v1 if v1 else ""
            results["Other borrowings, current and non-current group prev"] = v2 if v2 else ""
            results["Other borrowings, current and non-current company current"] = v3 if v3 else ""
            results["Other borrowings, current and non-current company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Total\s+loans\s+and\s+borrowings(?:,\s+current\s+and\s+non-current)?))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', payables_note_text, re.IGNORECASE)
    if match:
        results["Total loans and borrowings, current and non-current note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Total loans and borrowings, current and non-current group current"] =""
            results["Total loans and borrowings, current and non-current group prev"] =""
            results["Total loans and borrowings, current and non-current company current"] = v1 if v1 else ""
            results["Total loans and borrowings, current and non-current company prev"] = v2 if v2 else ""
        else:
            results["Total loans and borrowings, current and non-current group current"] = v1 if v1 else ""
            results["Total loans and borrowings, current and non-current group prev"] = v2 if v2 else ""
            results["Total loans and borrowings, current and non-current company current"] = v3 if v3 else ""
            results["Total loans and borrowings, current and non-current company prev"] = v4 if v4 else ""

#########################################################################################################
########################## Disclosure of Revenue ###################################################
#########################################################################################################

    match = re.search(r'(?:(?:Revenue\s+recognised\s+at\s+a\s+point\s+in\s+time\s+-\s+properties))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Revenue recognised at a point in time - properties company label"] = label_only or ""
        results["Revenue recognised at a point in time - properties note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Revenue recognised at a point in time - properties group current"] = ""
            results["Revenue recognised at a point in time - properties group prev"] =""
            results["Revenue recognised at a point in time - properties company current"] = v1 if v1 else ""
            results["Revenue recognised at a point in time - properties company prev"] = v2 if v2 else ""
        else:
            results["Revenue recognised at a point in time - properties group current"] = v1 if v1 else ""
            results["Revenue recognised at a point in time - properties group prev"] = v2 if v2 else ""
            results["Revenue recognised at a point in time - properties company current"] = v3 if v3 else ""
            results["Revenue recognised at a point in time - properties company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Revenue\s+recognised\s+at\s+a\s+point\s+in\s+time\s+-\s+goods(?:\s+\(excluding\s+properties\))?|Sales\s+of\s+goods|Sales\s+of\s+chemicals))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Revenue recognised at a point in time - goods (excluding properties) company label"] = label_only or ""
        results["Revenue recognised at a point in time - goods (excluding properties) note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Revenue recognised at a point in time - goods (excluding properties) group current"] =""
            results["Revenue recognised at a point in time - goods (excluding properties) group prev"] =""
            results["Revenue recognised at a point in time - goods (excluding properties) company current"] = v1 if v1 else ""
            results["Revenue recognised at a point in time - goods (excluding properties) company prev"] = v2 if v2 else ""
        else:
            results["Revenue recognised at a point in time - goods (excluding properties) group current"] = v1 if v1 else ""
            results["Revenue recognised at a point in time - goods (excluding properties) group prev"] = v2 if v2 else ""
            results["Revenue recognised at a point in time - goods (excluding properties) company current"] = v3 if v3 else ""
            results["Revenue recognised at a point in time - goods (excluding properties) company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Revenue\s+recognised\s+at\s+a\s+point\s+in\s+time\s+-\s+services|Rendering\s+of\s+services))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Revenue recognised at a point in time - services company label"] = label_only or ""
        results["Revenue recognised at a point in time - services note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Revenue recognised at a point in time - services group current"] =""
            results["Revenue recognised at a point in time - services group prev"] =""
            results["Revenue recognised at a point in time - services company current"] = v1 if v1 else ""
            results["Revenue recognised at a point in time - services company prev"] = v2 if v2 else ""
        else:
            results["Revenue recognised at a point in time - services group current"] = v1 if v1 else ""
            results["Revenue recognised at a point in time - services group prev"] = v2 if v2 else ""
            results["Revenue recognised at a point in time - services company current"] = v3 if v3 else ""
            results["Revenue recognised at a point in time - services company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Revenue\s+recognised\s+over\s+time\s+-\s+properties))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Revenue recognised over time - properties label"] = label_only or ""
        results["Revenue recognised over time - properties note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Revenue recognised over time - properties group current"] =""
            results["Revenue recognised over time - properties group prev"] =""
            results["Revenue recognised over time - properties company current"] = v1 if v1 else ""
            results["Revenue recognised over time - properties company prev"] = v2 if v2 else ""
        else:
            results["Revenue recognised over time - properties group current"] = v1 if v1 else ""
            results["Revenue recognised over time - properties group prev"] = v2 if v2 else ""
            results["Revenue recognised over time - properties company current"] = v3 if v3 else ""
            results["Revenue recognised over time - properties company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Revenue\s+recognised\s+over\s+time\s+-\s+construction\s+contracts(?:\s+\(excluding\s+properties\))?))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Revenue recognised over time - construction contracts (excluding properties) company label"] = label_only or ""
        results["Revenue recognised over time - construction contracts (excluding properties) note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Revenue recognised over time - construction contracts (excluding properties) group current"] =""
            results["Revenue recognised over time - construction contracts (excluding properties) group prev"] =""
            results["Revenue recognised over time - construction contracts (excluding properties) company current"] = v1 if v1 else ""
            results["Revenue recognised over time - construction contracts (excluding properties) company prev"] = v2 if v2 else ""
        else:
            results["Revenue recognised over time - construction contracts (excluding properties) group current"] = v1 if v1 else ""
            results["Revenue recognised over time - construction contracts (excluding properties) group prev"] = v2 if v2 else ""
            results["Revenue recognised over time - construction contracts (excluding properties) company current"] = v3 if v3 else ""
            results["Revenue recognised over time - construction contracts (excluding properties) company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Revenue\s+recognised\s+over\s+time\s+-\s+services))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Revenue recognised over time - services company label"] = label_only or ""
        results["Revenue recognised over time - services note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Revenue recognised over time - services group current"] =""
            results["Revenue recognised over time - services group prev"] =""
            results["Revenue recognised over time - services company current"] = v1 if v1 else ""
            results["Revenue recognised over time - services company prev"] = v2 if v2 else ""
        else:
            results["Revenue recognised over time - services group current"] = v1 if v1 else ""
            results["Revenue recognised over time - services group prev"] = v2 if v2 else ""
            results["Revenue recognised over time - services company current"] = v3 if v3 else ""
            results["Revenue recognised over time - services company prev"] = v4 if v4 else ""


    _rev_note_m = re.search(r'\b\d{1,2}\s+REVENUE\b', text_content, re.IGNORECASE)
    _rev_note_end = re.search(
        r'Timing\s+of\s+revenue\s+recognition|Geographical|performance\s+obligation',
        text_content[_rev_note_m.start():] if _rev_note_m else '',
        re.IGNORECASE
    )
    _rev_note_text = (
        text_content[_rev_note_m.start(): _rev_note_m.start() + _rev_note_end.end() + 100]
        if _rev_note_m and _rev_note_end else
        text_content[_rev_note_m.start(): _rev_note_m.start() + 1000] if _rev_note_m else ''
    )

    _vv = r'\s+([\(]?[\d,]+[\)]?|\-)\s+([\(]?[\d,]+[\)]?|\-)'

    _REVENUE_OTHER_ITEMS = [
        ('Rendering of services', r'Rendering\s+of\s+services'),
        ('Others',                r'\bOthers\b'),
    ]

    _rev_gc, _rev_gp, _rev_cc, _rev_cp = 0, 0, 0, 0
    _rev_labels = []

    for _lbl, _pat in _REVENUE_OTHER_ITEMS:
        _m = re.search(_pat + _vv, _rev_note_text, re.IGNORECASE)
        if not _m:
            continue
        _v1 = _parse_v(_m.group(1))
        _v2 = _parse_v(_m.group(2))
        _v3 = _parse_v(_m.group(3)) if len(_m.groups()) >= 3 and _m.group(3) else 0
        _v4 = _parse_v(_m.group(4)) if len(_m.groups()) >= 4 and _m.group(4) else 0

        if not any([_v1, _v2, _v3, _v4]):
            continue

        _rev_labels.append(_lbl)

        if results.get("Nature of financial statements") == "company":
            _rev_cc += _v1
            _rev_cp += _v2
        else:
            _rev_gc += _v1
            _rev_gp += _v2
            _rev_cc += _v3
            _rev_cp += _v4

        rows.append({
                "label": _lbl,
                "group_current": _v1,
                "group_previous": _v2,
                "company_current": _v3,
                "company_previous": _v4,
            })
    
    if rows:
        footnotes["rev_revenue_others"] = rows

    if _rev_labels:
        results["Revenue - others company label"]   = " | ".join(_rev_labels)
        results["Revenue - others note"]            = ""
        results["Revenue - others group current"]   = f"{_rev_gc:,}" if _rev_gc else ""
        results["Revenue - others group prev"]      = f"{_rev_gp:,}" if _rev_gp else ""
        results["Revenue - others company current"] = f"{_rev_cc:,}" if _rev_cc else ""
        results["Revenue - others company prev"]    = f"{_rev_cp:,}" if _rev_cp else ""

    match = re.search(r'(?:(?:Total\s+revenue))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        results["Total revenue note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Total revenue group current"] =""
            results["Total revenue group prev"] =""
            results["Total revenue company current"] = v1 if v1 else ""
            results["Total revenue company prev"] = v2 if v2 else ""
        else:
            results["Total revenue group current"] = v1 if v1 else ""
            results["Total revenue group prev"] = v2 if v2 else ""
            results["Total revenue company current"] = v3 if v3 else ""
            results["Total revenue company prev"] = v4 if v4 else ""

#########################################################################################################
########################## Disclosure of Selected Income Expenses ###################################################
#########################################################################################################

    match = re.search(r'Interest\s*income\s*(?:<[^>]*?>\s*)+(\d+)', text_content, re.IGNORECASE)
    # match = re.search(r'(?:(?:Interest\s+income))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Interest income, classified as other income company label"] = label_only or ""
        results["Interest income, classified as other income note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Interest income, classified as other income group current"] =""
            results["Interest income, classified as other income group prev"] =""
            results["Interest income, classified as other income company current"] = v1 if v1 else ""
            results["Interest income, classified as other income company prev"] = v2 if v2 else ""
        else:
            results["Interest income, classified as other income group current"] = v1 if v1 else ""
            results["Interest income, classified as other income group prev"] = v2 if v2 else ""
            results["Interest income, classified as other income company current"] = v3 if v3 else ""
            results["Interest income, classified as other income company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Dividend\s+income\s+,\s+classified\s+as\s+other\s+income))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Dividend income, classified as other income company label"] = label_only or ""
        results["Dividend income, classified as other income note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Dividend income, classified as other income group current"] =""
            results["Dividend income, classified as other income group prev"] =""
            results["Dividend income, classified as other income company current"] = v1 if v1 else ""
            results["Dividend income, classified as other income company prev"] = v2 if v2 else ""
        else:
            results["Dividend income, classified as other income group current"] = v1 if v1 else ""
            results["Dividend income, classified as other income group prev"] = v2 if v2 else ""
            results["Dividend income, classified as other income company current"] = v3 if v3 else ""
            results["Dividend income, classified as other income company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Other\s+investment\s+income))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Other investment income company label"] = label_only or ""
        results["Other investment income note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Other investment income group current"] =""
            results["Other investment income group prev"] =""
            results["Other investment income company current"] = v1 if v1 else ""
            results["Other investment income company prev"] = v2 if v2 else ""
        else:
            results["Other investment income group current"] = v1 if v1 else ""
            results["Other investment income group prev"] = v2 if v2 else ""
            results["Other investment income company current"] = v3 if v3 else ""
            results["Other investment income company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Government\s+grants|Government\s+subsidies))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Government grants company label"] = label_only or ""
        results["Government grants note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Government grants group current"] =""
            results["Government grants group prev"] =""
            results["Government grants company current"] = v1 if v1 else ""
            results["Government grants company prev"] = v2 if v2 else ""
        else:
            results["Government grants group current"] = v1 if v1 else ""
            results["Government grants group prev"] = v2 if v2 else ""
            results["Government grants company current"] = v3 if v3 else ""
            results["Government grants company prev"] = v4 if v4 else ""


    
    _ooi_idx = text_content.find('OTHER OPERATING INCOME')
    if _ooi_idx == -1:
        _ooi_idx = text_content.lower().find('other operating income')
    _ooi_end = text_content.find('OTHER OPERATING EXPENSES', _ooi_idx) if _ooi_idx != -1 else -1
    _ooi_text = text_content[_ooi_idx:_ooi_end] if _ooi_idx != -1 and _ooi_end != -1 else ''

    if not _ooi_text:
        _sie_idx = text_content.lower().find('selected income')
        _ooi_text = text_content[_sie_idx:_sie_idx + 2000] if _sie_idx != -1 else ''

    _vv = r'\s+([\(]?[\d,]+[\)]?|\-)\s+([\(]?[\d,]+[\)]?|\-)'

    _OTHER_INCOME_ITEMS = [
        ('Gain on disposal of property, plant and equipment',
            r'Gain\s+on\s+disposal\s+of\s+(?:property,?\s*plant\s+and\s+equipment|PPE)'),
        ('Utilities recharged to sub-tenants',
            r'Utilities\s+recharged\s+to\s+sub[\-\s]tenants'),
        ('Insurance claim received',
            r'Insurance\s+claims?\s+received?'),
        ('Sub-contracting rental income',
            r'Sub[\-\s]contracting\s+rental\s+income'),
        ('Restoration cost recovery',
            r'Restoration\s+cost\s+recovery'),
        ('Others',
            r'\bOthers\b'),
    ]

    _ooi_gc, _ooi_gp, _ooi_cc, _ooi_cp = 0, 0, 0, 0
    _ooi_labels = []

    for _lbl, _pat in _OTHER_INCOME_ITEMS:
        _m = re.search(_pat + _vv, _ooi_text, re.IGNORECASE)
        if not _m:
            continue
        _v1 = _parse_v(_m.group(1))
        _v2 = _parse_v(_m.group(2))
        _v3 = _parse_v(_m.group(3)) if len(_m.groups()) >= 3 and _m.group(3) else 0
        _v4 = _parse_v(_m.group(4)) if len(_m.groups()) >= 4 and _m.group(4) else 0

        if not any([_v1, _v2, _v3, _v4]):
            continue

        _ooi_labels.append(_lbl)

        if results.get("Nature of financial statements") == "company":
            _ooi_cc += _v1
            _ooi_cp += _v2
        else:
            _ooi_gc += _v1
            _ooi_gp += _v2
            _ooi_cc += _v3
            _ooi_cp += _v4

        rows.append({
                "label": _lbl,
                "group_current": _v1,
                "group_previous": _v2,
                "company_current": _v3,
                "company_previous": _v4,
            })
    
    if rows:
        footnotes["sie_other_income_miscellaneous"] = rows

    if _ooi_labels:
        results["Other income company label"]    = " | ".join(_ooi_labels)
        results["Other income note"]             = ""
        results["Other income group current"]    = f"{_ooi_gc:,}" if _ooi_gc else ""
        results["Other income group prev"]       = f"{_ooi_gp:,}" if _ooi_gp else ""
        results["Other income company current"]  = f"{_ooi_cc:,}" if _ooi_cc else ""
        results["Other income company prev"]     = f"{_ooi_cp:,}" if _ooi_cp else ""


    match = re.search(r'(?:(?:Cost\s+of\s+inventories\s+recognised\s+as\s+expense))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Changes in inventories of finished goods and work-in-progress company label"] = label_only or ""
        results["Changes in inventories of finished goods and work-in-progress note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Changes in inventories of finished goods and work-in-progress group current"] =""
            results["Changes in inventories of finished goods and work-in-progress group prev"] =""
            results["Changes in inventories of finished goods and work-in-progress company current"] = v1 if v1 else ""
            results["Changes in inventories of finished goods and work-in-progress company prev"] = v2 if v2 else ""
        else:
            results["Changes in inventories of finished goods and work-in-progress group current"] = v1 if v1 else ""
            results["Changes in inventories of finished goods and work-in-progress group prev"] = v2 if v2 else ""
            results["Changes in inventories of finished goods and work-in-progress company current"] = v3 if v3 else ""
            results["Changes in inventories of finished goods and work-in-progress company prev"] = v4 if v4 else ""


    match = re.search(r'(?:(?:Raw\s+materials\s+and\s+consumables\s+used\s+note))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Raw materials and consumables used company label"] = label_only or ""
        results["Raw materials and consumables used note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Raw materials and consumables used group current"] =""
            results["Raw materials and consumables used group prev"] =""
            results["Raw materials and consumables used company current"] = v1 if v1 else ""
            results["Raw materials and consumables used company prev"] = v2 if v2 else ""
        else:
            results["Raw materials and consumables used group current"] = v1 if v1 else ""
            results["Raw materials and consumables used group prev"] = v2 if v2 else ""
            results["Raw materials and consumables used company current"] = v3 if v3 else ""
            results["Raw materials and consumables used company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Subcontractor\s+cost))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Subcontractor cost company label"] = label_only or ""
        results["Subcontractor cost note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Subcontractor cost group current"] =""
            results["Subcontractor cost group prev"] =""
            results["Subcontractor cost company current"] = v1 if v1 else ""
            results["Subcontractor cost company prev"] = v2 if v2 else ""
        else:
            results["Subcontractor cost group current"] = v1 if v1 else ""
            results["Subcontractor cost group prev"] = v2 if v2 else ""
            results["Subcontractor cost company current"] = v3 if v3 else ""
            results["Subcontractor cost company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Dividends\s+declared\s+during\s+the\s+year|Dividends\s+paid|Dividend\s+on\s+equity\s+shares))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Dividends declared during the year company label"] = label_only or ""
        results["Dividends declared during the year note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Dividends declared during the year group current"] =""
            results["Dividends declared during the year group prev"] =""
            results["Dividends declared during the year company current"] = v1 if v1 else ""
            results["Dividends declared during the year company prev"] = v2 if v2 else ""
        else:
            results["Dividends declared during the year group current"] = v1 if v1 else ""
            results["Dividends declared during the year group prev"] = v2 if v2 else ""
            results["Dividends declared during the year company current"] = v3 if v3 else ""
            results["Dividends declared during the year company prev"] = v4 if v4 else ""

    match = re.search(r'(Net\s+foreign\s+exchange\s+loss|Foreign\s+exchange\s+loss/\(gain\)|Foreign\s+exchange\s+\(?loss\)?\s*/\s*gain)(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Net gains/(losses) on foreign exchange company label"] = label_only or ""
        results["Net gains/(losses) on foreign exchange note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Net gains/(losses) on foreign exchange group current"] =""
            results["Net gains/(losses) on foreign exchange group prev"] =""
            results["Net gains/(losses) on foreign exchange company current"] = v1 if v1 else ""
            results["Net gains/(losses) on foreign exchange company prev"] = v2 if v2 else ""
        else:
            results["Net gains/(losses) on foreign exchange group current"] = v1 if v1 else ""
            results["Net gains/(losses) on foreign exchange group prev"] = v2 if v2 else ""
            results["Net gains/(losses) on foreign exchange company current"] = v3 if v3 else ""
            results["Net gains/(losses) on foreign exchange company prev"] = v4 if v4 else ""

    match = re.search(r'(?:(?:Raw\s+materials\s+and\s+consumables\s+used\s+note|\(Gain\)\s+Loss\s+on\s+disposal\s+of\s+property\,\s+plant\s+and\s+equipment))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Net gains/(losses) on disposal of property, plant and equipment company label"] = label_only or ""
        results["Net gains/(losses) on disposal of property, plant and equipment note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Net gains/(losses) on disposal of property, plant and equipment group current"] =""
            results["Net gains/(losses) on disposal of property, plant and equipment group prev"] =""
            results["Net gains/(losses) on disposal of property, plant and equipment company current"] = v1 if v1 else ""
            results["Net gains/(losses) on disposal of property, plant and equipment company prev"] = v2 if v2 else ""
        else:
            results["Net gains/(losses) on disposal of property, plant and equipment group current"] = v1 if v1 else ""
            results["Net gains/(losses) on disposal of property, plant and equipment group prev"] = v2 if v2 else ""
            results["Net gains/(losses) on disposal of property, plant and equipment company current"] = v3 if v3 else ""
            results["Net gains/(losses) on disposal of property, plant and equipment company prev"] = v4 if v4 else ""
    
    match = re.search(r'(?:(?:Loss\s+on\s+disposal\s+of\s+intangible assets))(?:\s+(?:&#160;\s+)?([\w\-]+))?\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil)(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?(?:\s+(?:&#160;\s+)?([\(]?[\d,]+[\)]?|\-|Nil|nil))?', text_content, re.IGNORECASE)
    if match:
        full_text= match.group(0)
        label_only = re.sub(r'[\d,()\-\s]+$', '', full_text).strip()
        results["Net gains/(losses) on disposal of intangible assets company label"] = label_only or ""
        results["Net gains/(losses) on disposal of intangible assets note"] = match.group(1) or ""
        v1 = match.group(2)
        v2 = match.group(3)
        v3 = match.group(4)
        v4 = match.group(5)
        v1, v2, v3, v4 = map(normalize, [v1, v2, v3, v4])
        if results.get("Nature of financial statements") == "company":
            results["Net gains/(losses) on disposal of intangible assets group current"] =""
            results["Net gains/(losses) on disposal of intangible assets group prev"] =""
            results["Net gains/(losses) on disposal of intangible assets company current"] = v1 if v1 else ""
            results["Net gains/(losses) on disposal of intangible assets company prev"] = v2 if v2 else ""
        else:
            results["Net gains/(losses) on disposal of intangible assets group current"] = v1 if v1 else ""
            results["Net gains/(losses) on disposal of intangible assets group prev"] = v2 if v2 else ""
            results["Net gains/(losses) on disposal of intangible assets company current"] = v3 if v3 else ""
            results["Net gains/(losses) on disposal of intangible assets company prev"] = v4 if v4 else ""

#########################################################################################################
########################## Related Party Transactions ###################################################
#########################################################################################################

    match = re.search(
        r'(Whether\s+the\s+company\s+has\s+overseas\s+investment|subsidiaries|associates|joint\s+venture[s])',
        text_content,
        re.IGNORECASE
    )
    if match:
        results["Whether the company has overseas investment (subsidiaries, associates or joint ventures) group current"] ="yes"
        results["Whether the company has overseas investment (subsidiaries, associates or joint ventures) group prev"] = "yes"
        results["Whether the company has overseas investment (subsidiaries, associates or joint ventures) company current"] ="yes"
        results["Whether the company has overseas investment (subsidiaries, associates or joint ventures) company prev"] ="yes"
    else:
        results["Whether the company has overseas investment (subsidiaries, associates or joint ventures) group current"] ="no"
        results["Whether the company has overseas investment (subsidiaries, associates or joint ventures) group prev"] = "no"
        results["Whether the company has overseas investment (subsidiaries, associates or joint ventures) company current"] ="no"
        results["Whether the company has overseas investment (subsidiaries, associates or joint ventures) company prev"] ="no"

    _rpt_idx = text_content.find('RELATED PARTY TRANSACTIONS')
    if _rpt_idx == -1:
        _rpt_idx = text_content.lower().find('related party transactions')
    _rpt_text = text_content[_rpt_idx:_rpt_idx + 12000] if _rpt_idx != -1 else ''

    _val     = r'([\(]?[\d,]+[\)]?|\-)'
    _val_any = r'(?:[^\d\n(]{0,60}?)\s+([\d,]+|\-)\s+([\d,]+|\-)'
    _col_row = re.compile(
        r'(Companies\s+in\s+which\s+directors?\s+of\s+the\s+(?:subsidiaries?|company)'
        r'\s+have\s+substantial\s+financial\s+interest)'
        + (r'\s+' + _val) * 6,
        re.IGNORECASE
    )

    _yr_cur_m  = re.search(r'\b(\d{4})\b(.+?)(?=\b\d{4}\b)', _rpt_text, re.DOTALL)
    _yr_prev_m = re.search(
        r'\b(\d{4})\b(.+?)(?=In\s+20\d\d|Compensation|NEK\s+CONTAINER|\Z)',
        _rpt_text[_yr_cur_m.end() if _yr_cur_m else 0:],
        re.DOTALL
    ) if _yr_cur_m else None

    _cur_block  = _yr_cur_m.group(2)  if _yr_cur_m  else ''
    _prev_block = _yr_prev_m.group(2) if _yr_prev_m else ''

    def _sum_expense_rows(block):
        total, by_label = 0, {}
        for _m in _col_row.finditer(block):
            _lbl  = _m.group(1).strip()
            _vals = [_parse_v(_m.group(i)) for i in range(2, 8)]
            # Purchases are expenses/outflows in XBRL; keep the sign convention
            # consistent with your Excel mappings.
            _exp  = -sum(_vals[:4])
            by_label[_lbl] = _exp
            total += _exp
        return total, by_label

    def _sum_income_rows(block):
        total = 0
        by_col = {"Rental income": {}, "Rendering of services income": {}}
        for _m in _col_row.finditer(block):
            _lbl  = _m.group(1).strip()
            _vals = [_parse_v(_m.group(i)) for i in range(2, 8)]
            _rental   = abs(_vals[4])
            _services = abs(_vals[5])
            if _rental:   by_col["Rental income"][_lbl]                  = _rental
            if _services: by_col["Rendering of services income"][_lbl]   = _services
            total += _rental + _services
        return total, by_col

    _gc_col, _gc_by_lbl = _sum_expense_rows(_cur_block)
    _gp_col, _gp_by_lbl = _sum_expense_rows(_prev_block)
    _gc_rev, _gc_rev_by_col = _sum_income_rows(_cur_block)
    _gp_rev, _gp_rev_by_col = _sum_income_rows(_prev_block)

    _layout_a_purchases = bool(_gc_by_lbl or _gp_by_lbl)
    _layout_a_revenue   = bool(_gc_rev or _gp_rev)

    # _PURCHASE_ITEMS_B = [
    #     ('Purchase from immediate holding company',
    #         r'Purchase\s+from\s+immediate\s+holding\s+company'),
    #     ('Purchase from related companies',
    #         r'Purchase\s+from\s+related\s+compan(?:y|ies)'),
    #     ('Employee benefits expenses paid on behalf by immediate holding company',
    #         r'Employee\s+benefits\s+expenses\s+paid\s+on\s+behalf'),
    #     ('Purchased and contracted services fees charged by key management personnel',
    #         r'Purchased\s+and\s+contracted\s+services\s+fees'),
    #     ('Administrative service fees paid to a related company',
    #         r'Administrative\s+service\s+fees\s+paid'),
    # ]

    _PURCHASE_ITEMS_B = [
            ('Purchase from immediate holding company',
                r'Purchase\s+from\s+immediate\s+holding\s+company'),
            ('Purchase from related companies',
                r'Purchase\s+from\s+related\s+compan(?:y|ies)'),
            ('Employee benefits expenses paid on behalf by immediate holding company',
                r'Employee\s+benefits\s+expenses\s+paid\s+on\s+behalf'),
            ('Purchased and contracted services fees charged by key management personnel',
                r'Purchased\s+and\s+contracted\s+services\s+fees'),
            ('Administrative service fees paid to a related company',
                r'Administrative\s+service\s+fees\s+paid'),
            ('Interest expense paid',
                r'Interest\s+expense\s+paid'),
            ('Management fee paid',
                r'Management\s+fee\s+paid'),
            ('Share based compensation expenses',
                r'Share\s+based\s+compensation\s+expenses'),
            ('Corporate cost recovery',
                r'Corporate\s+cost\s+recovery'),    
            ('Expenses paid on behalf by related parties',
                r'Expenses\s+paid\s+on\s+behalf\s+by\s+related\s+parties'),  
            ('Recharge of expenses by related parties',
                r'Recharge\s+of\s+expenses\s+by\s+related\s+part(?:y|ies)'),  
    ]

    # _REVENUE_ITEMS_B = [
    #     ('Rental income from a related company',
    #         r'Rental\s+income\s+from\s+a?\s*related\s+(?:company|compan(?:y|ies)|parties?)'),
    #     ('Rendering of services income',
    #         r'Rendering\s+of\s+services\s+income'),
    #     ('Sales to immediate holding company',
    #         r'Sales\s+to\s+immediate\s+holding\s+company'),
    #     ('Sales to related companies',
    #         r'Sales\s+to\s+related\s+compan(?:y|ies)'),
    #     ('Service rendered to',
    #         r'Service\s+rendered\s+to'),
    # ]

    _REVENUE_ITEMS_B = [
            ('Rental income from a related company',
                r'Rental\s+income\s+from\s+a?\s*related\s+(?:company|compan(?:y|ies)|parties?)'),
            ('Rental income collected by a related company',
                r'Rental\s+income\s+collected\s+by\s+a?\s*related\s+(?:company|compan(?:y|ies)|parties?)'),
            ('Rendering of services income',
                r'Rendering\s+of\s+services\s+income'),
            ('Sales to immediate holding company',
                r'Sales\s+to\s+immediate\s+holding\s+company'),
            ('Sale of goods to immediate holding company ',
                r'Sale\s+of\s+goods\s+to\s+immediate\s+holding\s+company'),
            ('Sales to related companies',
                r'Sales\s+to\s+related\s+compan(?:y|ies)'),
            ('Sales to related parties',
                r'Sales\s+to\s+related\s+part(?:y|ies)'),
            ('Revenue receipt on behalf by related parties',
                r'Revenue\s+receipt\s+on\s+behalf\s+by\s+related\s+part(?:y|ies)'),
            ('Expenses paid on behalf for related parties',
                r'Expenses\s+paid\s+on\s+behalf\s+by\s+related\s+part(?:y|ies)'),
            ('Recharge of staff salaries',
                r'Recharge\s+of\s+staff\s+salar(?:y|ies)'),
            ('Recharge of expenses to related parties',
                r'Recharge\s+of\s+expenses\s+to\s+related\s+part(?:y|ies)'),
            ('Service rendered to',
                r'Service\s+rendered\s+to'),
            ('Interest income received',
                r'Interest\s+income\s+received'),
            ('Treasury service fee',
                r'Treasury\s+service\s+fee'),
            ('Initial setup fees received',
                r'Initial\s+setup\s+fees\s+received'),
    ]

    def _extract_line_items(items, chunk):
        gc, gp, labels = 0, 0, []
        by_label = {}
        for lbl, pat in items:
            m = re.search(pat + _val_any, chunk, re.IGNORECASE)
            if not m:
                continue
            v1 = _parse_v(m.group(1))
            v2 = _parse_v(m.group(2))
            if v1 or v2:
                labels.append(lbl)
                gc += v1
                gp += v2
                by_label[lbl] = {"group_current": v1, "group_previous": v2}
        return gc, gp, labels, by_label

    _b_pur_gc, _b_pur_gp, _b_pur_labels, _b_pur_by_label = _extract_line_items(_PURCHASE_ITEMS_B, _rpt_text)
    _b_rev_gc, _b_rev_gp, _b_rev_labels, _b_rev_by_label = _extract_line_items(_REVENUE_ITEMS_B,  _rpt_text)

    # Purchases should be negative (XBRL outflow/expense convention)
    _b_pur_gc = -_b_pur_gc
    _b_pur_gp = -_b_pur_gp
    for _k in list(_b_pur_by_label.keys()):
        if "group_current" in _b_pur_by_label[_k] and _b_pur_by_label[_k]["group_current"] is not None:
            _b_pur_by_label[_k]["group_current"] = -_b_pur_by_label[_k]["group_current"]
        if "group_previous" in _b_pur_by_label[_k] and _b_pur_by_label[_k]["group_previous"] is not None:
            _b_pur_by_label[_k]["group_previous"] = -_b_pur_by_label[_k]["group_previous"]

    _layout_b_purchases = bool(_b_pur_labels)
    _layout_b_revenue   = bool(_b_rev_labels)

    purchase_footnote_rows = []
    revenue_footnote_rows = []

    def _maybe_int(v):
        if v is None:
            return None
        if isinstance(v, (int, float)):
            return int(v)
        v = str(v).strip()
        if not v or v == "-":
            return None
        try:
            return int(float(v))
        except Exception:
            return None

    if _layout_a_purchases:
        _purchase_labels = sorted(
            {lbl for lbl, v in {**_gc_by_lbl, **_gp_by_lbl}.items() if v != 0}
        )
        results["Purchases from related parties company label"] = " | ".join(_purchase_labels)
        results["Purchases from related parties note"]          = ""
        results["Purchases from related parties group current"] = f"{_gc_col:,}" if _gc_col else ""
        results["Purchases from related parties group prev"]    = f"{_gp_col:,}" if _gp_col else ""
        results["Purchases from related parties company current"] = ""
        results["Purchases from related parties company prev"]    = ""

        for _lbl in _purchase_labels:
            purchase_footnote_rows.append({
                "label": _lbl,
                "group_current": _gc_by_lbl.get(_lbl, 0) or None,
                "group_previous": _gp_by_lbl.get(_lbl, 0) or None,
                "company_current": None,
                "company_previous": None,
            })

    elif _layout_b_purchases:
        _is_company_level = results.get("Nature of financial statements") == "company"
        results["Purchases from related parties company label"] = " | ".join(_b_pur_labels)
        results["Purchases from related parties note"]          = ""
        if _is_company_level:
            results["Purchases from related parties group current"]   = ""
            results["Purchases from related parties group prev"]      = ""
            results["Purchases from related parties company current"] = f"{_b_pur_gc:,}" if _b_pur_gc else ""
            results["Purchases from related parties company prev"]    = f"{_b_pur_gp:,}" if _b_pur_gp else ""
        else:
            results["Purchases from related parties group current"]   = f"{_b_pur_gc:,}" if _b_pur_gc else ""
            results["Purchases from related parties group prev"]      = f"{_b_pur_gp:,}" if _b_pur_gp else ""
            results["Purchases from related parties company current"] = ""
            results["Purchases from related parties company prev"]    = ""

        for _lbl in _b_pur_labels:
            _vals = _b_pur_by_label.get(_lbl, {})
            purchase_footnote_rows.append({
                "label": _lbl,
                "group_current": None if _is_company_level else (_vals.get("group_current") or None),
                "group_previous": None if _is_company_level else (_vals.get("group_previous") or None),
                "company_current": (_vals.get("group_current") or None) if _is_company_level else None,
                "company_previous": (_vals.get("group_previous") or None) if _is_company_level else None,
            })

    else:
        _simple = re.search(
            r'(?:Purchases\s+from\s+related\s+parties|Purchases\s+of\s+goods)'
            r'(?:\s+(?:&#160;\s+)?([\w\-]+))?'
            r'\s+(?:&#160;\s+)?([\(]?[\w,\.\-]+[\)]?|\-|Nil|nil)'
            r'\s+(?:&#160;\s+)?([\(]?[\w,\.\-]+[\)]?|\-|Nil|nil)'
            r'(?:\s+(?:&#160;\s+)?([\(]?[\w,\.\-]+[\)]?|\-|Nil|nil))?'
            r'(?:\s+(?:&#160;\s+)?([\(]?[\w,\.\-]+[\)]?|\-|Nil|nil))?',
            text_content, re.IGNORECASE
        )
        if _simple:
            _full = _simple.group(0)
            _label_only = re.sub(r'[\d,()\-\s]+$', '', _full).strip()
            results["Purchases from related parties company label"] = _label_only
            results["Purchases from related parties note"] = _simple.group(1) or ""
            v1, v2, v3, v4 = map(normalize, [_simple.group(2), _simple.group(3), _simple.group(4), _simple.group(5)])

            def _invert_sign_str(x):
                if not x:
                    return x
                x = str(x).strip()
                if not x:
                    return x
                return x[1:] if x.startswith("-") else "-" + x

            v1 = _invert_sign_str(v1)
            v2 = _invert_sign_str(v2)
            v3 = _invert_sign_str(v3)
            v4 = _invert_sign_str(v4)

            if results.get("Nature of financial statements") == "company":
                results["Purchases from related parties group current"]   = ""
                results["Purchases from related parties group prev"]      = ""
                results["Purchases from related parties company current"] = v1 or ""
                results["Purchases from related parties company prev"]    = v2 or ""

                purchase_footnote_rows.append({
                    "label": _label_only,
                    "group_current": None,
                    "group_previous": None,
                    "company_current": _maybe_int(v1),
                    "company_previous": _maybe_int(v2),
                })
            else:
                results["Purchases from related parties group current"]   = v1 or ""
                results["Purchases from related parties group prev"]      = v2 or ""
                results["Purchases from related parties company current"] = v3 or ""
                results["Purchases from related parties company prev"]    = v4 or ""

                purchase_footnote_rows.append({
                    "label": _label_only,
                    "group_current": _maybe_int(v1),
                    "group_previous": _maybe_int(v2),
                    "company_current": _maybe_int(v3),
                    "company_previous": _maybe_int(v4),
                })

    if _layout_a_revenue:
        _rev_label_parts = []
        for _col_name in ["Rental income", "Rendering of services income"]:
            _all_entities = sorted(set(
                list(_gc_rev_by_col[_col_name]) + list(_gp_rev_by_col[_col_name])
            ))
            for _ent in _all_entities:
                if _gc_rev_by_col[_col_name].get(_ent, 0) or _gp_rev_by_col[_col_name].get(_ent, 0):
                    _rev_label_parts.append(f"{_col_name} - {_ent}")
        results["Revenue from related parties company label"]   = " | ".join(_rev_label_parts)
        results["Revenue from related parties note"]            = ""
        results["Revenue from related parties group current"]   = f"{_gc_rev:,}" if _gc_rev else ""
        results["Revenue from related parties group prev"]      = f"{_gp_rev:,}" if _gp_rev else ""
        results["Revenue from related parties company current"] = ""
        results["Revenue from related parties company prev"]    = ""

        for _col_name in ["Rental income", "Rendering of services income"]:
            _all_entities = sorted(set(
                list(_gc_rev_by_col[_col_name]) + list(_gp_rev_by_col[_col_name])
            ))
            for _ent in _all_entities:
                _cur_amt = _gc_rev_by_col[_col_name].get(_ent, 0) or 0
                _prev_amt = _gp_rev_by_col[_col_name].get(_ent, 0) or 0
                if _cur_amt or _prev_amt:
                    revenue_footnote_rows.append({
                        "label": f"{_col_name} - {_ent}",
                        "group_current": _cur_amt or None,
                        "group_previous": _prev_amt or None,
                        "company_current": None,
                        "company_previous": None,
                    })

    elif _layout_b_revenue:
        _is_company_level = results.get("Nature of financial statements") == "company"
        results["Revenue from related parties company label"] = " | ".join(_b_rev_labels)
        results["Revenue from related parties note"]          = ""
        if _is_company_level:
            results["Revenue from related parties group current"]   = ""
            results["Revenue from related parties group prev"]      = ""
            results["Revenue from related parties company current"] = f"{_b_rev_gc:,}" if _b_rev_gc else ""
            results["Revenue from related parties company prev"]    = f"{_b_rev_gp:,}" if _b_rev_gp else ""
        else:
            results["Revenue from related parties group current"]   = f"{_b_rev_gc:,}" if _b_rev_gc else ""
            results["Revenue from related parties group prev"]      = f"{_b_rev_gp:,}" if _b_rev_gp else ""
            results["Revenue from related parties company current"] = ""
            results["Revenue from related parties company prev"]    = ""

        for _lbl in _b_rev_labels:
            _vals = _b_rev_by_label.get(_lbl, {})
            revenue_footnote_rows.append({
                "label": _lbl,
                "group_current": None if _is_company_level else (_vals.get("group_current") or None),
                "group_previous": None if _is_company_level else (_vals.get("group_previous") or None),
                "company_current": (_vals.get("group_current") or None) if _is_company_level else None,
                "company_previous": (_vals.get("group_previous") or None) if _is_company_level else None,
            })

    else:
        _simple_rev = re.search(
            r'(?:Revenue\s+from\s+related\s+parties'
            r'|Rendering\s+of\s+services\s+income'
            r'|Service\s+rendered\s+to'
            r'|Sale\s+of\s+goods'
            r'|Related\s+company\s+\-Revenue\s+from\s+operations)'
            r'(?:\s+([\w\-]+))?'
            r'\s+([\(]?[\w,\.\-]+[\)]?|\-|Nil|nil)'
            r'\s+([\(]?[\w,\.\-]+[\)]?|\-|Nil|nil)'
            r'(?:\s+([\(]?[\w,\.\-]+[\)]?|\-|Nil|nil))?'
            r'(?:\s+([\(]?[\w,\.\-]+[\)]?|\-|Nil|nil))?',
            text_content, re.IGNORECASE
        )
        if _simple_rev:
            _full = _simple_rev.group(0)
            _label_only = re.sub(r'[\d,()\-\s]+$', '', _full).strip()
            results["Revenue from related parties company label"] = _label_only
            results["Revenue from related parties note"] = _simple_rev.group(1) or ""
            v1, v2, v3, v4 = map(normalize, [_simple_rev.group(2), _simple_rev.group(3), _simple_rev.group(4), _simple_rev.group(5)])
            if results.get("Nature of financial statements") == "company":
                results["Revenue from related parties group current"]   = ""
                results["Revenue from related parties group prev"]      = ""
                results["Revenue from related parties company current"] = v1 or ""
                results["Revenue from related parties company prev"]    = v2 or ""

                revenue_footnote_rows.append({
                    "label": _label_only,
                    "group_current": None,
                    "group_previous": None,
                    "company_current": _maybe_int(v1),
                    "company_previous": _maybe_int(v2),
                })
            else:
                results["Revenue from related parties group current"]   = v1 or ""
                results["Revenue from related parties group prev"]      = v2 or ""
                results["Revenue from related parties company current"] = v3 or ""
                results["Revenue from related parties company prev"]    = v4 or ""  

                revenue_footnote_rows.append({
                    "label": _label_only,
                    "group_current": _maybe_int(v1),
                    "group_previous": _maybe_int(v2),
                    "company_current": _maybe_int(v3),
                    "company_previous": _maybe_int(v4),
                })

    if purchase_footnote_rows:
        footnotes["rpt_purchases_from_related_parties"] = purchase_footnote_rows
    if revenue_footnote_rows:
        footnotes["rpt_revenue_from_related_parties"] = revenue_footnote_rows

###############################################################
### Disclosure of detailed information about property, plant and equipment ###
###############################################################

    match = re.search(r'(?:Gross\\s+carrying\\s+amount\\s+at\\s+beginning\\s+of\\s+period)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Gross carrying amount at beginning of period note company current"] = v_note
            results["PPE Gross carrying amount at beginning of period company label company current"] = v_label
            results["PPE Gross carrying amount at beginning of period note company prev"] = ""
            for i in range(9):
                results[f"PPE Gross carrying amount at beginning of period col{i+1} company current"] = v_cols[i]
                results[f"PPE Gross carrying amount at beginning of period col{i+1} company prev"] = ""
                results[f"PPE Gross carrying amount at beginning of period col{i+1} group current"] = ""
                results[f"PPE Gross carrying amount at beginning of period col{i+1} group prev"] = ""
            results["PPE Gross carrying amount at beginning of period note group current"] = ""
            results["PPE Gross carrying amount at beginning of period note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Gross carrying amount at beginning of period note group current"] = v_note
            results["PPE Gross carrying amount at beginning of period company label group current"] = v_label
            results["PPE Gross carrying amount at beginning of period note group prev"] = ""
            for i in range(9):
                results[f"PPE Gross carrying amount at beginning of period col{i+1} group current"] = v_cols[i]
                results[f"PPE Gross carrying amount at beginning of period col{i+1} group prev"] = ""
                results[f"PPE Gross carrying amount at beginning of period col{i+1} company current"] = ""
                results[f"PPE Gross carrying amount at beginning of period col{i+1} company prev"] = ""
            results["PPE Gross carrying amount at beginning of period note company current"] = ""
            results["PPE Gross carrying amount at beginning of period note company prev"] = ""

    match = re.search(r'(?:Increase\\s+(?:\(|decrease)?\\s+through\\s+exchange\\s+differences\\s+/\\s+revaluation)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Increase (decrease) through exchange differences / revaluation note company current"] = v_note
            results["PPE Increase (decrease) through exchange differences / revaluation company label company current"] = v_label
            results["PPE Increase (decrease) through exchange differences / revaluation note company prev"] = ""
            for i in range(9):
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} company current"] = v_cols[i]
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} company prev"] = ""
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} group current"] = ""
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} group prev"] = ""
            results["PPE Increase (decrease) through exchange differences / revaluation note group current"] = ""
            results["PPE Increase (decrease) through exchange differences / revaluation note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Increase (decrease) through exchange differences / revaluation note group current"] = v_note
            results["PPE Increase (decrease) through exchange differences / revaluation company label group current"] = v_label
            results["PPE Increase (decrease) through exchange differences / revaluation note group prev"] = ""
            for i in range(9):
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} group current"] = v_cols[i]
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} group prev"] = ""
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} company current"] = ""
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} company prev"] = ""
            results["PPE Increase (decrease) through exchange differences / revaluation note company current"] = ""
            results["PPE Increase (decrease) through exchange differences / revaluation note company prev"] = ""

    match = re.search(r'(?:Additions\\s+(?:\(|including\\s+those\\s+through\\s+business\\s+combinations)?)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Additions (including those through business combinations) note company current"] = v_note
            results["PPE Additions (including those through business combinations) company label company current"] = v_label
            results["PPE Additions (including those through business combinations) note company prev"] = ""
            for i in range(9):
                results[f"PPE Additions (including those through business combinations) col{i+1} company current"] = v_cols[i]
                results[f"PPE Additions (including those through business combinations) col{i+1} company prev"] = ""
                results[f"PPE Additions (including those through business combinations) col{i+1} group current"] = ""
                results[f"PPE Additions (including those through business combinations) col{i+1} group prev"] = ""
            results["PPE Additions (including those through business combinations) note group current"] = ""
            results["PPE Additions (including those through business combinations) note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Additions (including those through business combinations) note group current"] = v_note
            results["PPE Additions (including those through business combinations) company label group current"] = v_label
            results["PPE Additions (including those through business combinations) note group prev"] = ""
            for i in range(9):
                results[f"PPE Additions (including those through business combinations) col{i+1} group current"] = v_cols[i]
                results[f"PPE Additions (including those through business combinations) col{i+1} group prev"] = ""
                results[f"PPE Additions (including those through business combinations) col{i+1} company current"] = ""
                results[f"PPE Additions (including those through business combinations) col{i+1} company prev"] = ""
            results["PPE Additions (including those through business combinations) note company current"] = ""
            results["PPE Additions (including those through business combinations) note company prev"] = ""

    match = re.search(r'(?:Disposals\\s+(?:\(|including\\s+those\\s+through\\s+loss\\s+of\\s+control\\s+of\\s+subsidiary)?)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Disposals (including those through loss of control of subsidiary) note company current"] = v_note
            results["PPE Disposals (including those through loss of control of subsidiary) company label company current"] = v_label
            results["PPE Disposals (including those through loss of control of subsidiary) note company prev"] = ""
            for i in range(9):
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} company current"] = v_cols[i]
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} company prev"] = ""
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} group current"] = ""
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} group prev"] = ""
            results["PPE Disposals (including those through loss of control of subsidiary) note group current"] = ""
            results["PPE Disposals (including those through loss of control of subsidiary) note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Disposals (including those through loss of control of subsidiary) note group current"] = v_note
            results["PPE Disposals (including those through loss of control of subsidiary) company label group current"] = v_label
            results["PPE Disposals (including those through loss of control of subsidiary) note group prev"] = ""
            for i in range(9):
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} group current"] = v_cols[i]
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} group prev"] = ""
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} company current"] = ""
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} company prev"] = ""
            results["PPE Disposals (including those through loss of control of subsidiary) note company current"] = ""
            results["PPE Disposals (including those through loss of control of subsidiary) note company prev"] = ""

    match = re.search(r'(?:Increase\\s+(?:\(|decrease)?\\s+through\\s+other\\s+changes)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Increase (decrease) through other changes note company current"] = v_note
            results["PPE Increase (decrease) through other changes company label company current"] = v_label
            results["PPE Increase (decrease) through other changes note company prev"] = ""
            for i in range(9):
                results[f"PPE Increase (decrease) through other changes col{i+1} company current"] = v_cols[i]
                results[f"PPE Increase (decrease) through other changes col{i+1} company prev"] = ""
                results[f"PPE Increase (decrease) through other changes col{i+1} group current"] = ""
                results[f"PPE Increase (decrease) through other changes col{i+1} group prev"] = ""
            results["PPE Increase (decrease) through other changes note group current"] = ""
            results["PPE Increase (decrease) through other changes note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Increase (decrease) through other changes note group current"] = v_note
            results["PPE Increase (decrease) through other changes company label group current"] = v_label
            results["PPE Increase (decrease) through other changes note group prev"] = ""
            for i in range(9):
                results[f"PPE Increase (decrease) through other changes col{i+1} group current"] = v_cols[i]
                results[f"PPE Increase (decrease) through other changes col{i+1} group prev"] = ""
                results[f"PPE Increase (decrease) through other changes col{i+1} company current"] = ""
                results[f"PPE Increase (decrease) through other changes col{i+1} company prev"] = ""
            results["PPE Increase (decrease) through other changes note company current"] = ""
            results["PPE Increase (decrease) through other changes note company prev"] = ""

    match = re.search(r'(?:Gross\\s+carrying\\s+amount\\s+at\\s+end\\s+of\\s+period)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Gross carrying amount at end of period note company current"] = v_note
            results["PPE Gross carrying amount at end of period company label company current"] = v_label
            results["PPE Gross carrying amount at end of period note company prev"] = ""
            for i in range(9):
                results[f"PPE Gross carrying amount at end of period col{i+1} company current"] = v_cols[i]
                results[f"PPE Gross carrying amount at end of period col{i+1} company prev"] = ""
                results[f"PPE Gross carrying amount at end of period col{i+1} group current"] = ""
                results[f"PPE Gross carrying amount at end of period col{i+1} group prev"] = ""
            results["PPE Gross carrying amount at end of period note group current"] = ""
            results["PPE Gross carrying amount at end of period note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Gross carrying amount at end of period note group current"] = v_note
            results["PPE Gross carrying amount at end of period company label group current"] = v_label
            results["PPE Gross carrying amount at end of period note group prev"] = ""
            for i in range(9):
                results[f"PPE Gross carrying amount at end of period col{i+1} group current"] = v_cols[i]
                results[f"PPE Gross carrying amount at end of period col{i+1} group prev"] = ""
                results[f"PPE Gross carrying amount at end of period col{i+1} company current"] = ""
                results[f"PPE Gross carrying amount at end of period col{i+1} company prev"] = ""
            results["PPE Gross carrying amount at end of period note company current"] = ""
            results["PPE Gross carrying amount at end of period note company prev"] = ""

    match = re.search(r'(?:Accumulated\\s+depreciation\\s+and\\s+impairment\\s+at\\s+beginning\\s+of\\s+period)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Accumulated depreciation and impairment at beginning of period note company current"] = v_note
            results["PPE Accumulated depreciation and impairment at beginning of period company label company current"] = v_label
            results["PPE Accumulated depreciation and impairment at beginning of period note company prev"] = ""
            for i in range(9):
                results[f"PPE Accumulated depreciation and impairment at beginning of period col{i+1} company current"] = v_cols[i]
                results[f"PPE Accumulated depreciation and impairment at beginning of period col{i+1} company prev"] = ""
                results[f"PPE Accumulated depreciation and impairment at beginning of period col{i+1} group current"] = ""
                results[f"PPE Accumulated depreciation and impairment at beginning of period col{i+1} group prev"] = ""
            results["PPE Accumulated depreciation and impairment at beginning of period note group current"] = ""
            results["PPE Accumulated depreciation and impairment at beginning of period note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Accumulated depreciation and impairment at beginning of period note group current"] = v_note
            results["PPE Accumulated depreciation and impairment at beginning of period company label group current"] = v_label
            results["PPE Accumulated depreciation and impairment at beginning of period note group prev"] = ""
            for i in range(9):
                results[f"PPE Accumulated depreciation and impairment at beginning of period col{i+1} group current"] = v_cols[i]
                results[f"PPE Accumulated depreciation and impairment at beginning of period col{i+1} group prev"] = ""
                results[f"PPE Accumulated depreciation and impairment at beginning of period col{i+1} company current"] = ""
                results[f"PPE Accumulated depreciation and impairment at beginning of period col{i+1} company prev"] = ""
            results["PPE Accumulated depreciation and impairment at beginning of period note company current"] = ""
            results["PPE Accumulated depreciation and impairment at beginning of period note company prev"] = ""

    match = re.search(r'(?:Increase\\s+(?:\(|decrease)?\\s+through\\s+exchange\\s+differences\\s+/\\s+revaluation)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Increase (decrease) through exchange differences / revaluation note company current"] = v_note
            results["PPE Increase (decrease) through exchange differences / revaluation company label company current"] = v_label
            results["PPE Increase (decrease) through exchange differences / revaluation note company prev"] = ""
            for i in range(9):
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} company current"] = v_cols[i]
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} company prev"] = ""
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} group current"] = ""
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} group prev"] = ""
            results["PPE Increase (decrease) through exchange differences / revaluation note group current"] = ""
            results["PPE Increase (decrease) through exchange differences / revaluation note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Increase (decrease) through exchange differences / revaluation note group current"] = v_note
            results["PPE Increase (decrease) through exchange differences / revaluation company label group current"] = v_label
            results["PPE Increase (decrease) through exchange differences / revaluation note group prev"] = ""
            for i in range(9):
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} group current"] = v_cols[i]
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} group prev"] = ""
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} company current"] = ""
                results[f"PPE Increase (decrease) through exchange differences / revaluation col{i+1} company prev"] = ""
            results["PPE Increase (decrease) through exchange differences / revaluation note company current"] = ""
            results["PPE Increase (decrease) through exchange differences / revaluation note company prev"] = ""

    match = re.search(r'(?:Depreciation\\s+recognised\\s+in\\s+profit\\s+or\\s+loss)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Depreciation recognised in profit or loss note company current"] = v_note
            results["PPE Depreciation recognised in profit or loss company label company current"] = v_label
            results["PPE Depreciation recognised in profit or loss note company prev"] = ""
            for i in range(9):
                results[f"PPE Depreciation recognised in profit or loss col{i+1} company current"] = v_cols[i]
                results[f"PPE Depreciation recognised in profit or loss col{i+1} company prev"] = ""
                results[f"PPE Depreciation recognised in profit or loss col{i+1} group current"] = ""
                results[f"PPE Depreciation recognised in profit or loss col{i+1} group prev"] = ""
            results["PPE Depreciation recognised in profit or loss note group current"] = ""
            results["PPE Depreciation recognised in profit or loss note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Depreciation recognised in profit or loss note group current"] = v_note
            results["PPE Depreciation recognised in profit or loss company label group current"] = v_label
            results["PPE Depreciation recognised in profit or loss note group prev"] = ""
            for i in range(9):
                results[f"PPE Depreciation recognised in profit or loss col{i+1} group current"] = v_cols[i]
                results[f"PPE Depreciation recognised in profit or loss col{i+1} group prev"] = ""
                results[f"PPE Depreciation recognised in profit or loss col{i+1} company current"] = ""
                results[f"PPE Depreciation recognised in profit or loss col{i+1} company prev"] = ""
            results["PPE Depreciation recognised in profit or loss note company current"] = ""
            results["PPE Depreciation recognised in profit or loss note company prev"] = ""

    match = re.search(r'(?:Impairment\\s+loss\\s+recognised\\s+in\\s+profit\\s+or\\s+loss)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Impairment loss recognised in profit or loss note company current"] = v_note
            results["PPE Impairment loss recognised in profit or loss company label company current"] = v_label
            results["PPE Impairment loss recognised in profit or loss note company prev"] = ""
            for i in range(9):
                results[f"PPE Impairment loss recognised in profit or loss col{i+1} company current"] = v_cols[i]
                results[f"PPE Impairment loss recognised in profit or loss col{i+1} company prev"] = ""
                results[f"PPE Impairment loss recognised in profit or loss col{i+1} group current"] = ""
                results[f"PPE Impairment loss recognised in profit or loss col{i+1} group prev"] = ""
            results["PPE Impairment loss recognised in profit or loss note group current"] = ""
            results["PPE Impairment loss recognised in profit or loss note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Impairment loss recognised in profit or loss note group current"] = v_note
            results["PPE Impairment loss recognised in profit or loss company label group current"] = v_label
            results["PPE Impairment loss recognised in profit or loss note group prev"] = ""
            for i in range(9):
                results[f"PPE Impairment loss recognised in profit or loss col{i+1} group current"] = v_cols[i]
                results[f"PPE Impairment loss recognised in profit or loss col{i+1} group prev"] = ""
                results[f"PPE Impairment loss recognised in profit or loss col{i+1} company current"] = ""
                results[f"PPE Impairment loss recognised in profit or loss col{i+1} company prev"] = ""
            results["PPE Impairment loss recognised in profit or loss note company current"] = ""
            results["PPE Impairment loss recognised in profit or loss note company prev"] = ""

    match = re.search(r'(?:Reversal\\s+of\\s+impairment\\s+loss\\s+recognised\\s+in\\s+profit\\s+or\\s+loss)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Reversal of impairment loss recognised in profit or loss note company current"] = v_note
            results["PPE Reversal of impairment loss recognised in profit or loss company label company current"] = v_label
            results["PPE Reversal of impairment loss recognised in profit or loss note company prev"] = ""
            for i in range(9):
                results[f"PPE Reversal of impairment loss recognised in profit or loss col{i+1} company current"] = v_cols[i]
                results[f"PPE Reversal of impairment loss recognised in profit or loss col{i+1} company prev"] = ""
                results[f"PPE Reversal of impairment loss recognised in profit or loss col{i+1} group current"] = ""
                results[f"PPE Reversal of impairment loss recognised in profit or loss col{i+1} group prev"] = ""
            results["PPE Reversal of impairment loss recognised in profit or loss note group current"] = ""
            results["PPE Reversal of impairment loss recognised in profit or loss note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Reversal of impairment loss recognised in profit or loss note group current"] = v_note
            results["PPE Reversal of impairment loss recognised in profit or loss company label group current"] = v_label
            results["PPE Reversal of impairment loss recognised in profit or loss note group prev"] = ""
            for i in range(9):
                results[f"PPE Reversal of impairment loss recognised in profit or loss col{i+1} group current"] = v_cols[i]
                results[f"PPE Reversal of impairment loss recognised in profit or loss col{i+1} group prev"] = ""
                results[f"PPE Reversal of impairment loss recognised in profit or loss col{i+1} company current"] = ""
                results[f"PPE Reversal of impairment loss recognised in profit or loss col{i+1} company prev"] = ""
            results["PPE Reversal of impairment loss recognised in profit or loss note company current"] = ""
            results["PPE Reversal of impairment loss recognised in profit or loss note company prev"] = ""

    match = re.search(r'(?:Disposals\\s+(?:\(|including\\s+those\\s+through\\s+loss\\s+of\\s+control\\s+of\\s+subsidiary)?)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Disposals (including those through loss of control of subsidiary) note company current"] = v_note
            results["PPE Disposals (including those through loss of control of subsidiary) company label company current"] = v_label
            results["PPE Disposals (including those through loss of control of subsidiary) note company prev"] = ""
            for i in range(9):
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} company current"] = v_cols[i]
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} company prev"] = ""
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} group current"] = ""
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} group prev"] = ""
            results["PPE Disposals (including those through loss of control of subsidiary) note group current"] = ""
            results["PPE Disposals (including those through loss of control of subsidiary) note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Disposals (including those through loss of control of subsidiary) note group current"] = v_note
            results["PPE Disposals (including those through loss of control of subsidiary) company label group current"] = v_label
            results["PPE Disposals (including those through loss of control of subsidiary) note group prev"] = ""
            for i in range(9):
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} group current"] = v_cols[i]
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} group prev"] = ""
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} company current"] = ""
                results[f"PPE Disposals (including those through loss of control of subsidiary) col{i+1} company prev"] = ""
            results["PPE Disposals (including those through loss of control of subsidiary) note company current"] = ""
            results["PPE Disposals (including those through loss of control of subsidiary) note company prev"] = ""

    match = re.search(r'(?:Increase\\s+(?:\(|decrease)?\\s+through\\s+other\\s+changes)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Increase (decrease) through other changes note company current"] = v_note
            results["PPE Increase (decrease) through other changes company label company current"] = v_label
            results["PPE Increase (decrease) through other changes note company prev"] = ""
            for i in range(9):
                results[f"PPE Increase (decrease) through other changes col{i+1} company current"] = v_cols[i]
                results[f"PPE Increase (decrease) through other changes col{i+1} company prev"] = ""
                results[f"PPE Increase (decrease) through other changes col{i+1} group current"] = ""
                results[f"PPE Increase (decrease) through other changes col{i+1} group prev"] = ""
            results["PPE Increase (decrease) through other changes note group current"] = ""
            results["PPE Increase (decrease) through other changes note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Increase (decrease) through other changes note group current"] = v_note
            results["PPE Increase (decrease) through other changes company label group current"] = v_label
            results["PPE Increase (decrease) through other changes note group prev"] = ""
            for i in range(9):
                results[f"PPE Increase (decrease) through other changes col{i+1} group current"] = v_cols[i]
                results[f"PPE Increase (decrease) through other changes col{i+1} group prev"] = ""
                results[f"PPE Increase (decrease) through other changes col{i+1} company current"] = ""
                results[f"PPE Increase (decrease) through other changes col{i+1} company prev"] = ""
            results["PPE Increase (decrease) through other changes note company current"] = ""
            results["PPE Increase (decrease) through other changes note company prev"] = ""

    match = re.search(r'(?:Accumulated\\s+depreciation\\s+and\\s+impairment\\s+at\\s+end\\s+of\\s+period)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Accumulated depreciation and impairment at end of period note company current"] = v_note
            results["PPE Accumulated depreciation and impairment at end of period company label company current"] = v_label
            results["PPE Accumulated depreciation and impairment at end of period note company prev"] = ""
            for i in range(9):
                results[f"PPE Accumulated depreciation and impairment at end of period col{i+1} company current"] = v_cols[i]
                results[f"PPE Accumulated depreciation and impairment at end of period col{i+1} company prev"] = ""
                results[f"PPE Accumulated depreciation and impairment at end of period col{i+1} group current"] = ""
                results[f"PPE Accumulated depreciation and impairment at end of period col{i+1} group prev"] = ""
            results["PPE Accumulated depreciation and impairment at end of period note group current"] = ""
            results["PPE Accumulated depreciation and impairment at end of period note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Accumulated depreciation and impairment at end of period note group current"] = v_note
            results["PPE Accumulated depreciation and impairment at end of period company label group current"] = v_label
            results["PPE Accumulated depreciation and impairment at end of period note group prev"] = ""
            for i in range(9):
                results[f"PPE Accumulated depreciation and impairment at end of period col{i+1} group current"] = v_cols[i]
                results[f"PPE Accumulated depreciation and impairment at end of period col{i+1} group prev"] = ""
                results[f"PPE Accumulated depreciation and impairment at end of period col{i+1} company current"] = ""
                results[f"PPE Accumulated depreciation and impairment at end of period col{i+1} company prev"] = ""
            results["PPE Accumulated depreciation and impairment at end of period note company current"] = ""
            results["PPE Accumulated depreciation and impairment at end of period note company prev"] = ""

    match = re.search(r'(?:Net\\s+book\\s+value\\s+at\\s+beginning\\s+of\\s+period)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_carry_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Net book value at beginning of period note company current"] = v_note
            results["PPE Net book value at beginning of period company label company current"] = v_label
            results["PPE Net book value at beginning of period note company prev"] = ""
            for i in range(9):
                results[f"PPE Net book value at beginning of period col{i+1} company current"] = v_cols[i]
                results[f"PPE Net book value at beginning of period col{i+1} company prev"] = ""
                results[f"PPE Net book value at beginning of period col{i+1} group current"] = ""
                results[f"PPE Net book value at beginning of period col{i+1} group prev"] = ""
            results["PPE Net book value at beginning of period note group current"] = ""
            results["PPE Net book value at beginning of period note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Net book value at beginning of period note group current"] = v_note
            results["PPE Net book value at beginning of period company label group current"] = v_label
            results["PPE Net book value at beginning of period note group prev"] = ""
            for i in range(9):
                results[f"PPE Net book value at beginning of period col{i+1} group current"] = v_cols[i]
                results[f"PPE Net book value at beginning of period col{i+1} group prev"] = ""
                results[f"PPE Net book value at beginning of period col{i+1} company current"] = ""
                results[f"PPE Net book value at beginning of period col{i+1} company prev"] = ""
            results["PPE Net book value at beginning of period note company current"] = ""
            results["PPE Net book value at beginning of period note company prev"] = ""

    match = re.search(r'(?:Net\\s+book\\s+value\\s+at\\s+end\\s+of\\s+period)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_carry_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE Net book value at end of period note company current"] = v_note
            results["PPE Net book value at end of period company label company current"] = v_label
            results["PPE Net book value at end of period note company prev"] = ""
            for i in range(9):
                results[f"PPE Net book value at end of period col{i+1} company current"] = v_cols[i]
                results[f"PPE Net book value at end of period col{i+1} company prev"] = ""
                results[f"PPE Net book value at end of period col{i+1} group current"] = ""
                results[f"PPE Net book value at end of period col{i+1} group prev"] = ""
            results["PPE Net book value at end of period note group current"] = ""
            results["PPE Net book value at end of period note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE Net book value at end of period note group current"] = v_note
            results["PPE Net book value at end of period company label group current"] = v_label
            results["PPE Net book value at end of period note group prev"] = ""
            for i in range(9):
                results[f"PPE Net book value at end of period col{i+1} group current"] = v_cols[i]
                results[f"PPE Net book value at end of period col{i+1} group prev"] = ""
                results[f"PPE Net book value at end of period col{i+1} company current"] = ""
                results[f"PPE Net book value at end of period col{i+1} company prev"] = ""
            results["PPE Net book value at end of period note company current"] = ""
            results["PPE Net book value at end of period note company prev"] = ""

    match = re.search(r'(?:At\\s+cost)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE At cost note company current"] = v_note
            results["PPE At cost company label company current"] = v_label
            results["PPE At cost note company prev"] = ""
            for i in range(9):
                results[f"PPE At cost col{i+1} company current"] = v_cols[i]
                results[f"PPE At cost col{i+1} company prev"] = ""
                results[f"PPE At cost col{i+1} group current"] = ""
                results[f"PPE At cost col{i+1} group prev"] = ""
            results["PPE At cost note group current"] = ""
            results["PPE At cost note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE At cost note group current"] = v_note
            results["PPE At cost company label group current"] = v_label
            results["PPE At cost note group prev"] = ""
            for i in range(9):
                results[f"PPE At cost col{i+1} group current"] = v_cols[i]
                results[f"PPE At cost col{i+1} group prev"] = ""
                results[f"PPE At cost col{i+1} company current"] = ""
                results[f"PPE At cost col{i+1} company prev"] = ""
            results["PPE At cost note company current"] = ""
            results["PPE At cost note company prev"] = ""

    match = re.search(r'(?:At\\s+valuation)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*9, ppe_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(9)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\\d,()\\-\\s]+$', '', v_label_str).strip()
        
        # Determine if we populate company or group based on context format
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["PPE At valuation note company current"] = v_note
            results["PPE At valuation company label company current"] = v_label
            results["PPE At valuation note company prev"] = ""
            for i in range(9):
                results[f"PPE At valuation col{i+1} company current"] = v_cols[i]
                results[f"PPE At valuation col{i+1} company prev"] = ""
                results[f"PPE At valuation col{i+1} group current"] = ""
                results[f"PPE At valuation col{i+1} group prev"] = ""
            results["PPE At valuation note group current"] = ""
            results["PPE At valuation note group prev"] = ""
        else:
            # Assume group uses v_cols, what about company? Mappings define group & coy. For now just set group.
            results["PPE At valuation note group current"] = v_note
            results["PPE At valuation company label group current"] = v_label
            results["PPE At valuation note group prev"] = ""
            for i in range(9):
                results[f"PPE At valuation col{i+1} group current"] = v_cols[i]
                results[f"PPE At valuation col{i+1} group prev"] = ""
                results[f"PPE At valuation col{i+1} company current"] = ""
                results[f"PPE At valuation col{i+1} company prev"] = ""
            results["PPE At valuation note company current"] = ""
            results["PPE At valuation note company prev"] = ""



    match = re.search(r'(?:Gross\s+carrying\s+amount\s+at\s+beginning\s+of\s+period|As\s+at\s+1\s+January)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Gross carrying amount at beginning of period note company current"] = v_note
            results["Intangible Gross carrying amount at beginning of period company label company current"] = v_label
            results["Intangible Gross carrying amount at beginning of period note company prev"] = ""
            for i in range(7):
                results[f"Intangible Gross carrying amount at beginning of period col{i+1} company current"] = v_cols[i]
                results[f"Intangible Gross carrying amount at beginning of period col{i+1} company prev"] = ""
                results[f"Intangible Gross carrying amount at beginning of period col{i+1} group current"] = ""
                results[f"Intangible Gross carrying amount at beginning of period col{i+1} group prev"] = ""
            results["Intangible Gross carrying amount at beginning of period note group current"] = ""
            results["Intangible Gross carrying amount at beginning of period note group prev"] = ""
        else:
            results["Intangible Gross carrying amount at beginning of period note group current"] = v_note
            results["Intangible Gross carrying amount at beginning of period company label group current"] = v_label
            results["Intangible Gross carrying amount at beginning of period note group prev"] = ""
            for i in range(7):
                results[f"Intangible Gross carrying amount at beginning of period col{i+1} group current"] = v_cols[i]
                results[f"Intangible Gross carrying amount at beginning of period col{i+1} group prev"] = ""
                results[f"Intangible Gross carrying amount at beginning of period col{i+1} company current"] = ""
                results[f"Intangible Gross carrying amount at beginning of period col{i+1} company prev"] = ""
            results["Intangible Gross carrying amount at beginning of period note company current"] = ""
            results["Intangible Gross carrying amount at beginning of period note company prev"] = ""

    match = re.search(r'(?:Increase\s+\(decrease\)\s+through\s+net\s+exchange\s+differences\s+or\s+revaluation(?:\s+of\s+assets)?|Increase/decrease\s+through\s+exchange\s+differences\s+or\s+revaluation|Exchange\s+differences)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Increase (decrease) through net exchange differences or revaluation note company current"] = v_note
            results["Intangible Increase (decrease) through net exchange differences or revaluation company label company current"] = v_label
            results["Intangible Increase (decrease) through net exchange differences or revaluation note company prev"] = ""
            for i in range(7):
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} company current"] = v_cols[i]
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} company prev"] = ""
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} group current"] = ""
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} group prev"] = ""
            results["Intangible Increase (decrease) through net exchange differences or revaluation note group current"] = ""
            results["Intangible Increase (decrease) through net exchange differences or revaluation note group prev"] = ""
        else:
            results["Intangible Increase (decrease) through net exchange differences or revaluation note group current"] = v_note
            results["Intangible Increase (decrease) through net exchange differences or revaluation company label group current"] = v_label
            results["Intangible Increase (decrease) through net exchange differences or revaluation note group prev"] = ""
            for i in range(7):
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} group current"] = v_cols[i]
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} group prev"] = ""
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} company current"] = ""
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} company prev"] = ""
            results["Intangible Increase (decrease) through net exchange differences or revaluation note company current"] = ""
            results["Intangible Increase (decrease) through net exchange differences or revaluation note company prev"] = ""

    match = re.search(r'(?:Additions?\s+\(including\s+those\s+through\s+business\s+combinations\)|Additions?\s+\(including\s+business\s+combinations\)|Additions?)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Additions (including those through business combinations) note company current"] = v_note
            results["Intangible Additions (including those through business combinations) company label company current"] = v_label
            results["Intangible Additions (including those through business combinations) note company prev"] = ""
            for i in range(7):
                results[f"Intangible Additions (including those through business combinations) col{i+1} company current"] = v_cols[i]
                results[f"Intangible Additions (including those through business combinations) col{i+1} company prev"] = ""
                results[f"Intangible Additions (including those through business combinations) col{i+1} group current"] = ""
                results[f"Intangible Additions (including those through business combinations) col{i+1} group prev"] = ""
            results["Intangible Additions (including those through business combinations) note group current"] = ""
            results["Intangible Additions (including those through business combinations) note group prev"] = ""
        else:
            results["Intangible Additions (including those through business combinations) note group current"] = v_note
            results["Intangible Additions (including those through business combinations) company label group current"] = v_label
            results["Intangible Additions (including those through business combinations) note group prev"] = ""
            for i in range(7):
                results[f"Intangible Additions (including those through business combinations) col{i+1} group current"] = v_cols[i]
                results[f"Intangible Additions (including those through business combinations) col{i+1} group prev"] = ""
                results[f"Intangible Additions (including those through business combinations) col{i+1} company current"] = ""
                results[f"Intangible Additions (including those through business combinations) col{i+1} company prev"] = ""
            results["Intangible Additions (including those through business combinations) note company current"] = ""
            results["Intangible Additions (including those through business combinations) note company prev"] = ""

    match = re.search(r'(?:Disposals?\s+\(including\s+those\s+through\s+loss\s+of\s+control\s+of\s+subsidiary\)|Disposals?|Disposals?\s*\/?\s*Written\s+off)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Disposals (including those through loss of control of subsidiary) note company current"] = v_note
            results["Intangible Disposals (including those through loss of control of subsidiary) company label company current"] = v_label
            results["Intangible Disposals (including those through loss of control of subsidiary) note company prev"] = ""
            for i in range(7):
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} company current"] = v_cols[i]
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} company prev"] = ""
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} group current"] = ""
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} group prev"] = ""
            results["Intangible Disposals (including those through loss of control of subsidiary) note group current"] = ""
            results["Intangible Disposals (including those through loss of control of subsidiary) note group prev"] = ""
        else:
            results["Intangible Disposals (including those through loss of control of subsidiary) note group current"] = v_note
            results["Intangible Disposals (including those through loss of control of subsidiary) company label group current"] = v_label
            results["Intangible Disposals (including those through loss of control of subsidiary) note group prev"] = ""
            for i in range(7):
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} group current"] = v_cols[i]
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} group prev"] = ""
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} company current"] = ""
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} company prev"] = ""
            results["Intangible Disposals (including those through loss of control of subsidiary) note company current"] = ""
            results["Intangible Disposals (including those through loss of control of subsidiary) note company prev"] = ""

    match = re.search(r'(?:Increase\s+\(decrease\)\s+through\s+other\s+changes(?:\s+\(including\s+transfers,\s+write-offs,\s+grants\))?|Other\s+changes)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note company current"] = v_note
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) company label company current"] = v_label
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note company prev"] = ""
            for i in range(7):
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} company current"] = v_cols[i]
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} company prev"] = ""
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} group current"] = ""
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} group prev"] = ""
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note group current"] = ""
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note group prev"] = ""
        else:
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note group current"] = v_note
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) company label group current"] = v_label
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note group prev"] = ""
            for i in range(7):
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} group current"] = v_cols[i]
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} group prev"] = ""
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} company current"] = ""
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} company prev"] = ""
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note company current"] = ""
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note company prev"] = ""

    match = re.search(r'(?:Gross\s+carrying\s+amount\s+at\s+end\s+of\s+period|As\s+at\s+31\s+December)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_cost_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Gross carrying amount at end of period note company current"] = v_note
            results["Intangible Gross carrying amount at end of period company label company current"] = v_label
            results["Intangible Gross carrying amount at end of period note company prev"] = ""
            for i in range(7):
                results[f"Intangible Gross carrying amount at end of period col{i+1} company current"] = v_cols[i]
                results[f"Intangible Gross carrying amount at end of period col{i+1} company prev"] = ""
                results[f"Intangible Gross carrying amount at end of period col{i+1} group current"] = ""
                results[f"Intangible Gross carrying amount at end of period col{i+1} group prev"] = ""
            results["Intangible Gross carrying amount at end of period note group current"] = ""
            results["Intangible Gross carrying amount at end of period note group prev"] = ""
        else:
            results["Intangible Gross carrying amount at end of period note group current"] = v_note
            results["Intangible Gross carrying amount at end of period company label group current"] = v_label
            results["Intangible Gross carrying amount at end of period note group prev"] = ""
            for i in range(7):
                results[f"Intangible Gross carrying amount at end of period col{i+1} group current"] = v_cols[i]
                results[f"Intangible Gross carrying amount at end of period col{i+1} group prev"] = ""
                results[f"Intangible Gross carrying amount at end of period col{i+1} company current"] = ""
                results[f"Intangible Gross carrying amount at end of period col{i+1} company prev"] = ""
            results["Intangible Gross carrying amount at end of period note company current"] = ""
            results["Intangible Gross carrying amount at end of period note company prev"] = ""

    match = re.search(r'(?:Accumulated\s+amortisation\s+and\s+impairment\s+at\s+beginning\s+of\\s+period|Accumulated\s+amortisation\s+at\s+beginning|As\s+at\s+1\s+January)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Accumulated amortisation and impairment at beginning of period note company current"] = v_note
            results["Intangible Accumulated amortisation and impairment at beginning of period company label company current"] = v_label
            results["Intangible Accumulated amortisation and impairment at beginning of period note company prev"] = ""
            for i in range(7):
                results[f"Intangible Accumulated amortisation and impairment at beginning of period col{i+1} company current"] = v_cols[i]
                results[f"Intangible Accumulated amortisation and impairment at beginning of period col{i+1} company prev"] = ""
                results[f"Intangible Accumulated amortisation and impairment at beginning of period col{i+1} group current"] = ""
                results[f"Intangible Accumulated amortisation and impairment at beginning of period col{i+1} group prev"] = ""
            results["Intangible Accumulated amortisation and impairment at beginning of period note group current"] = ""
            results["Intangible Accumulated amortisation and impairment at beginning of period note group prev"] = ""
        else:
            results["Intangible Accumulated amortisation and impairment at beginning of period note group current"] = v_note
            results["Intangible Accumulated amortisation and impairment at beginning of period company label group current"] = v_label
            results["Intangible Accumulated amortisation and impairment at beginning of period note group prev"] = ""
            for i in range(7):
                results[f"Intangible Accumulated amortisation and impairment at beginning of period col{i+1} group current"] = v_cols[i]
                results[f"Intangible Accumulated amortisation and impairment at beginning of period col{i+1} group prev"] = ""
                results[f"Intangible Accumulated amortisation and impairment at beginning of period col{i+1} company current"] = ""
                results[f"Intangible Accumulated amortisation and impairment at beginning of period col{i+1} company prev"] = ""
            results["Intangible Accumulated amortisation and impairment at beginning of period note company current"] = ""
            results["Intangible Accumulated amortisation and impairment at beginning of period note company prev"] = ""

    match = re.search(r'(?:Increase\s+\(decrease\)\s+through\s+net\s+exchange\s+differences\s+or\s+revaluation(?:\s+of\s+assets)?|Exchange/revaluation\s+changes|Exchange/revaluation\s+adjustments|Exchange\s+differences)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Increase (decrease) through net exchange differences or revaluation note company current"] = v_note
            results["Intangible Increase (decrease) through net exchange differences or revaluation company label company current"] = v_label
            results["Intangible Increase (decrease) through net exchange differences or revaluation note company prev"] = ""
            for i in range(7):
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} company current"] = v_cols[i]
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} company prev"] = ""
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} group current"] = ""
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} group prev"] = ""
            results["Intangible Increase (decrease) through net exchange differences or revaluation note group current"] = ""
            results["Intangible Increase (decrease) through net exchange differences or revaluation note group prev"] = ""
        else:
            results["Intangible Increase (decrease) through net exchange differences or revaluation note group current"] = v_note
            results["Intangible Increase (decrease) through net exchange differences or revaluation company label group current"] = v_label
            results["Intangible Increase (decrease) through net exchange differences or revaluation note group prev"] = ""
            for i in range(7):
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} group current"] = v_cols[i]
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} group prev"] = ""
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} company current"] = ""
                results[f"Intangible Increase (decrease) through net exchange differences or revaluation col{i+1} company prev"] = ""
            results["Intangible Increase (decrease) through net exchange differences or revaluation note company current"] = ""
            results["Intangible Increase (decrease) through net exchange differences or revaluation note company prev"] = ""

    match = re.search(r'(?:Amortisation\s+recognised\s+in\s+profit\s+or\s+loss|Amortisation\s+for\s+the\s+year|Amortisation\s+charge)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Amortisation recognised in profit or loss note company current"] = v_note
            results["Intangible Amortisation recognised in profit or loss company label company current"] = v_label
            results["Intangible Amortisation recognised in profit or loss note company prev"] = ""
            for i in range(7):
                results[f"Intangible Amortisation recognised in profit or loss col{i+1} company current"] = v_cols[i]
                results[f"Intangible Amortisation recognised in profit or loss col{i+1} company prev"] = ""
                results[f"Intangible Amortisation recognised in profit or loss col{i+1} group current"] = ""
                results[f"Intangible Amortisation recognised in profit or loss col{i+1} group prev"] = ""
            results["Intangible Amortisation recognised in profit or loss note group current"] = ""
            results["Intangible Amortisation recognised in profit or loss note group prev"] = ""
        else:
            results["Intangible Amortisation recognised in profit or loss note group current"] = v_note
            results["Intangible Amortisation recognised in profit or loss company label group current"] = v_label
            results["Intangible Amortisation recognised in profit or loss note group prev"] = ""
            for i in range(7):
                results[f"Intangible Amortisation recognised in profit or loss col{i+1} group current"] = v_cols[i]
                results[f"Intangible Amortisation recognised in profit or loss col{i+1} group prev"] = ""
                results[f"Intangible Amortisation recognised in profit or loss col{i+1} company current"] = ""
                results[f"Intangible Amortisation recognised in profit or loss col{i+1} company prev"] = ""
            results["Intangible Amortisation recognised in profit or loss note company current"] = ""
            results["Intangible Amortisation recognised in profit or loss note company prev"] = ""

    match = re.search(r'(?:Impairment\s+loss\s+recognised\s+in\s+profit\s+or\s+loss|Impairment\s+loss\s+recognised|Impairment\s+loss)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Impairment loss recognised in profit or loss note company current"] = v_note
            results["Intangible Impairment loss recognised in profit or loss company label company current"] = v_label
            results["Intangible Impairment loss recognised in profit or loss note company prev"] = ""
            for i in range(7):
                results[f"Intangible Impairment loss recognised in profit or loss col{i+1} company current"] = v_cols[i]
                results[f"Intangible Impairment loss recognised in profit or loss col{i+1} company prev"] = ""
                results[f"Intangible Impairment loss recognised in profit or loss col{i+1} group current"] = ""
                results[f"Intangible Impairment loss recognised in profit or loss col{i+1} group prev"] = ""
            results["Intangible Impairment loss recognised in profit or loss note group current"] = ""
            results["Intangible Impairment loss recognised in profit or loss note group prev"] = ""
        else:
            results["Intangible Impairment loss recognised in profit or loss note group current"] = v_note
            results["Intangible Impairment loss recognised in profit or loss company label group current"] = v_label
            results["Intangible Impairment loss recognised in profit or loss note group prev"] = ""
            for i in range(7):
                results[f"Intangible Impairment loss recognised in profit or loss col{i+1} group current"] = v_cols[i]
                results[f"Intangible Impairment loss recognised in profit or loss col{i+1} group prev"] = ""
                results[f"Intangible Impairment loss recognised in profit or loss col{i+1} company current"] = ""
                results[f"Intangible Impairment loss recognised in profit or loss col{i+1} company prev"] = ""
            results["Intangible Impairment loss recognised in profit or loss note company current"] = ""
            results["Intangible Impairment loss recognised in profit or loss note company prev"] = ""

    match = re.search(r'(?:Reversal\s+of\s+impairment\s+loss\s+recognised\s+in\s+profit\s+or\s+loss|Reversal\s+of\s+impairment\s+loss)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Reversal of impairment loss recognised in profit or loss note company current"] = v_note
            results["Intangible Reversal of impairment loss recognised in profit or loss company label company current"] = v_label
            results["Intangible Reversal of impairment loss recognised in profit or loss note company prev"] = ""
            for i in range(7):
                results[f"Intangible Reversal of impairment loss recognised in profit or loss col{i+1} company current"] = v_cols[i]
                results[f"Intangible Reversal of impairment loss recognised in profit or loss col{i+1} company prev"] = ""
                results[f"Intangible Reversal of impairment loss recognised in profit or loss col{i+1} group current"] = ""
                results[f"Intangible Reversal of impairment loss recognised in profit or loss col{i+1} group prev"] = ""
            results["Intangible Reversal of impairment loss recognised in profit or loss note group current"] = ""
            results["Intangible Reversal of impairment loss recognised in profit or loss note group prev"] = ""
        else:
            results["Intangible Reversal of impairment loss recognised in profit or loss note group current"] = v_note
            results["Intangible Reversal of impairment loss recognised in profit or loss company label group current"] = v_label
            results["Intangible Reversal of impairment loss recognised in profit or loss note group prev"] = ""
            for i in range(7):
                results[f"Intangible Reversal of impairment loss recognised in profit or loss col{i+1} group current"] = v_cols[i]
                results[f"Intangible Reversal of impairment loss recognised in profit or loss col{i+1} group prev"] = ""
                results[f"Intangible Reversal of impairment loss recognised in profit or loss col{i+1} company current"] = ""
                results[f"Intangible Reversal of impairment loss recognised in profit or loss col{i+1} company prev"] = ""
            results["Intangible Reversal of impairment loss recognised in profit or loss note company current"] = ""
            results["Intangible Reversal of impairment loss recognised in profit or loss note company prev"] = ""

    match = re.search(r'(?:Disposals?\s+\(including\s+those\s+through\s+loss\s+of\s+control\s+of\s+subsidiary\)|Disposals?|Disposals?\s*\/?\s*Written\s+off)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Disposals (including those through loss of control of subsidiary) note company current"] = v_note
            results["Intangible Disposals (including those through loss of control of subsidiary) company label company current"] = v_label
            results["Intangible Disposals (including those through loss of control of subsidiary) note company prev"] = ""
            for i in range(7):
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} company current"] = v_cols[i]
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} company prev"] = ""
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} group current"] = ""
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} group prev"] = ""
            results["Intangible Disposals (including those through loss of control of subsidiary) note group current"] = ""
            results["Intangible Disposals (including those through loss of control of subsidiary) note group prev"] = ""
        else:
            results["Intangible Disposals (including those through loss of control of subsidiary) note group current"] = v_note
            results["Intangible Disposals (including those through loss of control of subsidiary) company label group current"] = v_label
            results["Intangible Disposals (including those through loss of control of subsidiary) note group prev"] = ""
            for i in range(7):
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} group current"] = v_cols[i]
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} group prev"] = ""
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} company current"] = ""
                results[f"Intangible Disposals (including those through loss of control of subsidiary) col{i+1} company prev"] = ""
            results["Intangible Disposals (including those through loss of control of subsidiary) note company current"] = ""
            results["Intangible Disposals (including those through loss of control of subsidiary) note company prev"] = ""

    match = re.search(r'(?:Increase\s+\(decrease\)\s+through\s+other\s+changes(?:\s+\(including\s+transfers,\s+write-offs,\s+grants\))?|Other\s+changes)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note company current"] = v_note
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) company label company current"] = v_label
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note company prev"] = ""
            for i in range(7):
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} company current"] = v_cols[i]
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} company prev"] = ""
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} group current"] = ""
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} group prev"] = ""
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note group current"] = ""
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note group prev"] = ""
        else:
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note group current"] = v_note
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) company label group current"] = v_label
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note group prev"] = ""
            for i in range(7):
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} group current"] = v_cols[i]
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} group prev"] = ""
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} company current"] = ""
                results[f"Intangible Increase (decrease) through other changes (incl. transfers, write-offs) col{i+1} company prev"] = ""
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note company current"] = ""
            results["Intangible Increase (decrease) through other changes (incl. transfers, write-offs) note company prev"] = ""

    match = re.search(r'(?:Accumulated\s+amortisation\s+and\s+impairment\\s+at\s+end\s+of\s+period|Accumulated\s+amortisation\s+at\s+end|As\s+at\s+31\s+December)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_accum_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Accumulated amortisation and impairment at end of period note company current"] = v_note
            results["Intangible Accumulated amortisation and impairment at end of period company label company current"] = v_label
            results["Intangible Accumulated amortisation and impairment at end of period note company prev"] = ""
            for i in range(7):
                results[f"Intangible Accumulated amortisation and impairment at end of period col{i+1} company current"] = v_cols[i]
                results[f"Intangible Accumulated amortisation and impairment at end of period col{i+1} company prev"] = ""
                results[f"Intangible Accumulated amortisation and impairment at end of period col{i+1} group current"] = ""
                results[f"Intangible Accumulated amortisation and impairment at end of period col{i+1} group prev"] = ""
            results["Intangible Accumulated amortisation and impairment at end of period note group current"] = ""
            results["Intangible Accumulated amortisation and impairment at end of period note group prev"] = ""
        else:
            results["Intangible Accumulated amortisation and impairment at end of period note group current"] = v_note
            results["Intangible Accumulated amortisation and impairment at end of period company label group current"] = v_label
            results["Intangible Accumulated amortisation and impairment at end of period note group prev"] = ""
            for i in range(7):
                results[f"Intangible Accumulated amortisation and impairment at end of period col{i+1} group current"] = v_cols[i]
                results[f"Intangible Accumulated amortisation and impairment at end of period col{i+1} group prev"] = ""
                results[f"Intangible Accumulated amortisation and impairment at end of period col{i+1} company current"] = ""
                results[f"Intangible Accumulated amortisation and impairment at end of period col{i+1} company prev"] = ""
            results["Intangible Accumulated amortisation and impairment at end of period note company current"] = ""
            results["Intangible Accumulated amortisation and impairment at end of period note company prev"] = ""

    match = re.search(r'(?:Net\s+book\s+value\s+at\s+beginning\s+of\s+period|As\s+at\s+1\s+January)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_carry_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Net book value at beginning of period note company current"] = v_note
            results["Intangible Net book value at beginning of period company label company current"] = v_label
            results["Intangible Net book value at beginning of period note company prev"] = ""
            for i in range(7):
                results[f"Intangible Net book value at beginning of period col{i+1} company current"] = v_cols[i]
                results[f"Intangible Net book value at beginning of period col{i+1} company prev"] = ""
                results[f"Intangible Net book value at beginning of period col{i+1} group current"] = ""
                results[f"Intangible Net book value at beginning of period col{i+1} group prev"] = ""
            results["Intangible Net book value at beginning of period note group current"] = ""
            results["Intangible Net book value at beginning of period note group prev"] = ""
        else:
            results["Intangible Net book value at beginning of period note group current"] = v_note
            results["Intangible Net book value at beginning of period company label group current"] = v_label
            results["Intangible Net book value at beginning of period note group prev"] = ""
            for i in range(7):
                results[f"Intangible Net book value at beginning of period col{i+1} group current"] = v_cols[i]
                results[f"Intangible Net book value at beginning of period col{i+1} group prev"] = ""
                results[f"Intangible Net book value at beginning of period col{i+1} company current"] = ""
                results[f"Intangible Net book value at beginning of period col{i+1} company prev"] = ""
            results["Intangible Net book value at beginning of period note company current"] = ""
            results["Intangible Net book value at beginning of period note company prev"] = ""

    match = re.search(r'(?:Net\s+book\s+value\s+at\s+end\s+of\s+period|As\s+at\s+31\s+December)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_carry_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible Net book value at end of period note company current"] = v_note
            results["Intangible Net book value at end of period company label company current"] = v_label
            results["Intangible Net book value at end of period note company prev"] = ""
            for i in range(7):
                results[f"Intangible Net book value at end of period col{i+1} company current"] = v_cols[i]
                results[f"Intangible Net book value at end of period col{i+1} company prev"] = ""
                results[f"Intangible Net book value at end of period col{i+1} group current"] = ""
                results[f"Intangible Net book value at end of period col{i+1} group prev"] = ""
            results["Intangible Net book value at end of period note group current"] = ""
            results["Intangible Net book value at end of period note group prev"] = ""
        else:
            results["Intangible Net book value at end of period note group current"] = v_note
            results["Intangible Net book value at end of period company label group current"] = v_label
            results["Intangible Net book value at end of period note group prev"] = ""
            for i in range(7):
                results[f"Intangible Net book value at end of period col{i+1} group current"] = v_cols[i]
                results[f"Intangible Net book value at end of period col{i+1} group prev"] = ""
                results[f"Intangible Net book value at end of period col{i+1} company current"] = ""
                results[f"Intangible Net book value at end of period col{i+1} company prev"] = ""
            results["Intangible Net book value at end of period note company current"] = ""
            results["Intangible Net book value at end of period note company prev"] = ""

    match = re.search(r'(?:At\s+cost)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_carry_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible At cost note company current"] = v_note
            results["Intangible At cost company label company current"] = v_label
            results["Intangible At cost note company prev"] = ""
            for i in range(7):
                results[f"Intangible At cost col{i+1} company current"] = v_cols[i]
                results[f"Intangible At cost col{i+1} company prev"] = ""
                results[f"Intangible At cost col{i+1} group current"] = ""
                results[f"Intangible At cost col{i+1} group prev"] = ""
            results["Intangible At cost note group current"] = ""
            results["Intangible At cost note group prev"] = ""
        else:
            results["Intangible At cost note group current"] = v_note
            results["Intangible At cost company label group current"] = v_label
            results["Intangible At cost note group prev"] = ""
            for i in range(7):
                results[f"Intangible At cost col{i+1} group current"] = v_cols[i]
                results[f"Intangible At cost col{i+1} group prev"] = ""
                results[f"Intangible At cost col{i+1} company current"] = ""
                results[f"Intangible At cost col{i+1} company prev"] = ""
            results["Intangible At cost note company current"] = ""
            results["Intangible At cost note company prev"] = ""

    match = re.search(r'(?:At\s+valuation)\s*(?:&#160;\s*)?(\w+)?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*7, int_carry_text, re.IGNORECASE)
    if match:
        v_note = match.group(1) or ""
        v_cols = [normalize(match.group(i+2)) if match.group(i+2) else "" for i in range(7)]
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        
        is_company_only = results.get("Nature of financial statements") == "company"
        
        if is_company_only:
            results["Intangible At valuation note company current"] = v_note
            results["Intangible At valuation company label company current"] = v_label
            results["Intangible At valuation note company prev"] = ""
            for i in range(7):
                results[f"Intangible At valuation col{i+1} company current"] = v_cols[i]
                results[f"Intangible At valuation col{i+1} company prev"] = ""
                results[f"Intangible At valuation col{i+1} group current"] = ""
                results[f"Intangible At valuation col{i+1} group prev"] = ""
            results["Intangible At valuation note group current"] = ""
            results["Intangible At valuation note group prev"] = ""
        else:
            results["Intangible At valuation note group current"] = v_note
            results["Intangible At valuation company label group current"] = v_label
            results["Intangible At valuation note group prev"] = ""
            for i in range(7):
                results[f"Intangible At valuation col{i+1} group current"] = v_cols[i]
                results[f"Intangible At valuation col{i+1} group prev"] = ""
                results[f"Intangible At valuation col{i+1} company current"] = ""
                results[f"Intangible At valuation col{i+1} company prev"] = ""
            results["Intangible At valuation note company current"] = ""
            results["Intangible At valuation note company prev"] = ""



    # === Tab 21 Financial Highlights ===
    match = re.search(r'(?:Total\s+current\s+assets)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Total current assets company label"] = v_label
        results["Tab 21 Total current assets current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Total current assets previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Total\s+non-?current\s+assets)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Total non-current assets company label"] = v_label
        results["Tab 21 Total non-current assets current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Total non-current assets previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Total\s+assets)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Total assets company label"] = v_label
        results["Tab 21 Total assets current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Total assets previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Total\s+current\s+liabilities)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Total current liabilities company label"] = v_label
        results["Tab 21 Total current liabilities current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Total current liabilities previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Total\s+non-?current\s+liabilities)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Total non-current liabilities company label"] = v_label
        results["Tab 21 Total non-current liabilities current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Total non-current liabilities previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Total\s+liabilities)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Total liabilities company label"] = v_label
        results["Tab 21 Total liabilities current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Total liabilities previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Share\s+capital|Issued\s+share\s+capital)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Share capital company label"] = v_label
        results["Tab 21 Share capital current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Share capital previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Treasury\s+shares)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Treasury shares company label"] = v_label
        results["Tab 21 Treasury shares current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Treasury shares previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Accumulated\s+profits|Accumulated\s+losses|Retained\s+earnings)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Accumulated profits (losses) company label"] = v_label
        results["Tab 21 Accumulated profits (losses) current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Accumulated profits (losses) previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Other\s+reserves\s+attributable\s+to\s+owners|Other\s+reserves)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Other reserves attributable to owners company label"] = v_label
        results["Tab 21 Other reserves attributable to owners current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Other reserves attributable to owners previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Non-controlling\s+interests?)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Non-controlling interests company label"] = v_label
        results["Tab 21 Non-controlling interests current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Non-controlling interests previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Total\s+equity)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Total equity company label"] = v_label
        results["Tab 21 Total equity current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Total equity previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Credit\s+facilities\s+categorised\s+as\s+pass|Pass)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Credit facilities categorised as pass company label"] = v_label
        results["Tab 21 Credit facilities categorised as pass current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Credit facilities categorised as pass previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Credit\s+facilities\s+categorised\s+as\s+special\s+mention|Special\s+mention)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Credit facilities categorised as special mention company label"] = v_label
        results["Tab 21 Credit facilities categorised as special mention current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Credit facilities categorised as special mention previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Credit\s+facilities\s+categorised\s+as\s+substandard|Substandard)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Credit facilities categorised as substandard company label"] = v_label
        results["Tab 21 Credit facilities categorised as substandard current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Credit facilities categorised as substandard previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Credit\s+facilities\s+categorised\s+as\s+doubtful|Doubtful)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Credit facilities categorised as doubtful company label"] = v_label
        results["Tab 21 Credit facilities categorised as doubtful current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Credit facilities categorised as doubtful previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Credit\s+facilities\s+categorised\s+as\s+loss|Loss)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Credit facilities categorised as loss company label"] = v_label
        results["Tab 21 Credit facilities categorised as loss current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Credit facilities categorised as loss previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Total\s+credit\s+facilities)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Total credit facilities company label"] = v_label
        results["Tab 21 Total credit facilities current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Total credit facilities previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:General\s+allowance\s+for\s+debts|General\s+allowance)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 General allowance for debts company label"] = v_label
        results["Tab 21 General allowance for debts current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 General allowance for debts previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Specific\s+allowance\s+for\s+debts|Specific\s+allowance)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Specific allowance for debts company label"] = v_label
        results["Tab 21 Specific allowance for debts current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Specific allowance for debts previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Total\s+allowance\s+for\s+debts|Total\s+allowance)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Total allowance for debts company label"] = v_label
        results["Tab 21 Total allowance for debts current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Total allowance for debts previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Collaterals?\s+for\s+debts?)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Collaterals for debts company label"] = v_label
        results["Tab 21 Collaterals for debts current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Collaterals for debts previous"] = v_cols[1] if v_cols[1] else ""

    match = re.search(r'(?:Commitments?\s+against\s+debts?)\s*(?:&#160;\s*)?[^\d\(\)\-]*' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        v_cols = [normalize(match.group(i+1)) if match.group(i+1) else "" for i in range(4)]
        
        # We assign to generic Tab 21 keys
        results["Tab 21 Commitments against debts company label"] = v_label
        results["Tab 21 Commitments against debts current"] = v_cols[0] if v_cols[0] else ""
        results["Tab 21 Commitments against debts previous"] = v_cols[1] if v_cols[1] else ""


    # === Tab 22100000 Insurance Income Statement ===
    match = re.search(r'(?:Insurance\s+premium\s+income,?\s+gross|Gross\s+premiums?\s+written|Premium\s+income,?\s+gross)(?:\s*(?:&#160;\s*)?(\w+))?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = match.groups()
        g = [x or "" for x in g]
        offset = 1 if True else 0
        v_note = g[0] if True else ""
        v_cur  = normalize(g[offset])   if len(g) > offset   else ""
        v_prev = normalize(g[offset+1]) if len(g) > offset+1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r"[\d,()\-\s]+$", "", v_label_str).strip()
        results["Tab 22100000 Insurance premium income, gross note"]          = v_note
        results["Tab 22100000 Insurance premium income, gross current"]       = v_cur
        results["Tab 22100000 Insurance premium income, gross previous"]      = v_prev
        results["Tab 22100000 Insurance premium income, gross company label"] = v_label

    match = re.search(r"(?:Reinsurers?'?\s+share\s+of\s+(?:gross\s+)?written\s+premium|Reinsurance\s+ceded)(?:\s*(?:&#160;\s*)?(\w+))?" + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?' *4, text_content, re.IGNORECASE)
    if match:
        g = match.groups()
        g = [x or "" for x in g]
        offset = 1 if True else 0
        v_note = g[0] if True else ""
        v_cur  = normalize(g[offset])   if len(g) > offset   else ""
        v_prev = normalize(g[offset+1]) if len(g) > offset+1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r"[\d,()\-\s]+$", "", v_label_str).strip()
        results["Tab 22100000 Reinsurers' share of gross written premium note"]          = v_note
        results["Tab 22100000 Reinsurers' share of gross written premium current"]       = v_cur
        results["Tab 22100000 Reinsurers' share of gross written premium previous"]      = v_prev
        results["Tab 22100000 Reinsurers' share of gross written premium company label"] = v_label

    match = re.search(r'(?:Insurance\s+premium\s+income,?\s+net|Net\s+premiums?\s+earned|Net\s+premiums?\s+written)(?:\s*(?:&#160;\s*)?(\w+))?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = match.groups()
        g = [x or "" for x in g]
        offset = 1 if True else 0
        v_note = g[0] if True else ""
        v_cur  = normalize(g[offset])   if len(g) > offset   else ""
        v_prev = normalize(g[offset+1]) if len(g) > offset+1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r"[\d,()\-\s]+$", "", v_label_str).strip()
        results["Tab 22100000 Insurance premium income, net note"]          = v_note
        results["Tab 22100000 Insurance premium income, net current"]       = v_cur
        results["Tab 22100000 Insurance premium income, net previous"]      = v_prev
        results["Tab 22100000 Insurance premium income, net company label"] = v_label

    match = re.search(r'(?:Insurance\s+underwriting\s+profit|Underwriting\s+(?:profit|surplus))(?:\s*(?:&#160;\s*)?(\w+))?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = match.groups()
        g = [x or "" for x in g]
        offset = 1 if True else 0
        v_note = g[0] if True else ""
        v_cur  = normalize(g[offset])   if len(g) > offset   else ""
        v_prev = normalize(g[offset+1]) if len(g) > offset+1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r"[\d,()\-\s]+$", "", v_label_str).strip()
        results["Tab 22100000 Insurance underwriting profit note"]          = v_note
        results["Tab 22100000 Insurance underwriting profit current"]       = v_cur
        results["Tab 22100000 Insurance underwriting profit previous"]      = v_prev
        results["Tab 22100000 Insurance underwriting profit company label"] = v_label

    match = re.search(r'(?:Other\s+revenue,?\s+gross|Other\s+income)(?:\s*(?:&#160;\s*)?(\w+))?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = match.groups()
        g = [x or "" for x in g]
        offset = 1 if True else 0
        v_note = g[0] if True else ""
        v_cur  = normalize(g[offset])   if len(g) > offset   else ""
        v_prev = normalize(g[offset+1]) if len(g) > offset+1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r"[\d,()\-\s]+$", "", v_label_str).strip()
        results["Tab 22100000 Other revenue, gross note"]          = v_note
        results["Tab 22100000 Other revenue, gross current"]       = v_cur
        results["Tab 22100000 Other revenue, gross previous"]      = v_prev
        results["Tab 22100000 Other revenue, gross company label"] = v_label

    match = re.search(r'(?:Total\s+revenue|Total\s+income)' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = match.groups()
        g = [x or "" for x in g]
        offset = 1 if False else 0
        v_note = g[0] if False else ""
        v_cur  = normalize(g[offset])   if len(g) > offset   else ""
        v_prev = normalize(g[offset+1]) if len(g) > offset+1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r"[\d,()\-\s]+$", "", v_label_str).strip()
        results["Tab 22100000 Total revenue note"]          = v_note
        results["Tab 22100000 Total revenue current"]       = v_cur
        results["Tab 22100000 Total revenue previous"]      = v_prev
        results["Tab 22100000 Total revenue company label"] = v_label

    match = re.search(r'(?:Profit\s+\(loss\)\s+before\s+taxation\s+from\s+continuing\s+operations|Profit\s+before\s+(?:income\s+)?tax)(?:\s*(?:&#160;\s*)?(\w+))?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = match.groups()
        g = [x or "" for x in g]
        offset = 1 if True else 0
        v_note = g[0] if True else ""
        v_cur  = normalize(g[offset])   if len(g) > offset   else ""
        v_prev = normalize(g[offset+1]) if len(g) > offset+1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r"[\d,()\-\s]+$", "", v_label_str).strip()
        results["Tab 22100000 Profit (loss) before taxation from continuing operations note"]          = v_note
        results["Tab 22100000 Profit (loss) before taxation from continuing operations current"]       = v_cur
        results["Tab 22100000 Profit (loss) before taxation from continuing operations previous"]      = v_prev
        results["Tab 22100000 Profit (loss) before taxation from continuing operations company label"] = v_label

    match = re.search(r'(?:Income\s+tax\s+(?:expense|benefit)\s+from\s+continuing\s+operations|Income\s+tax)(?:\s*(?:&#160;\s*)?(\w+))?' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = match.groups()
        g = [x or "" for x in g]
        offset = 1 if True else 0
        v_note = g[0] if True else ""
        v_cur  = normalize(g[offset])   if len(g) > offset   else ""
        v_prev = normalize(g[offset+1]) if len(g) > offset+1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r"[\d,()\-\s]+$", "", v_label_str).strip()
        results["Tab 22100000 Income tax (expense) benefit from continuing operations note"]          = v_note
        results["Tab 22100000 Income tax (expense) benefit from continuing operations current"]       = v_cur
        results["Tab 22100000 Income tax (expense) benefit from continuing operations previous"]      = v_prev
        results["Tab 22100000 Income tax (expense) benefit from continuing operations company label"] = v_label

    match = re.search(r'(?:Profit\s+\(loss\)\s+from\s+discontinued\s+operations|Discontinued\s+operations)' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = match.groups()
        g = [x or "" for x in g]
        offset = 1 if False else 0
        v_note = g[0] if False else ""
        v_cur  = normalize(g[offset])   if len(g) > offset   else ""
        v_prev = normalize(g[offset+1]) if len(g) > offset+1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r"[\d,()\-\s]+$", "", v_label_str).strip()
        results["Tab 22100000 Profit (loss) from discontinued operations note"]          = v_note
        results["Tab 22100000 Profit (loss) from discontinued operations current"]       = v_cur
        results["Tab 22100000 Profit (loss) from discontinued operations previous"]      = v_prev
        results["Tab 22100000 Profit (loss) from discontinued operations company label"] = v_label

    match = re.search(r'(?:Total\s+profit\s+\(loss\),?\s+net\s+of\s+taxation|Net\s+profit\s+\(loss\)\s+for\s+the\s+year|Total\s+profit)' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = match.groups()
        g = [x or "" for x in g]
        offset = 1 if False else 0
        v_note = g[0] if False else ""
        v_cur  = normalize(g[offset])   if len(g) > offset   else ""
        v_prev = normalize(g[offset+1]) if len(g) > offset+1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r"[\d,()\-\s]+$", "", v_label_str).strip()
        results["Tab 22100000 Total profit (loss), net of taxation for the year note"]          = v_note
        results["Tab 22100000 Total profit (loss), net of taxation for the year current"]       = v_cur
        results["Tab 22100000 Total profit (loss), net of taxation for the year previous"]      = v_prev
        results["Tab 22100000 Total profit (loss), net of taxation for the year company label"] = v_label


    match = re.search(r'(?:Net\s+cash\s+flows?\s+(?:generated\s+from|from|used\s+in)\s+\(?used\s+in\)?\s+operating\s+activities|Net\s+cash\s+(?:from|used\s+in)\s+operating\s+activities)' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = [x or "" for x in match.groups()]
        v_cur  = normalize(g[0]) if len(g) > 0 else ""
        v_prev = normalize(g[1]) if len(g) > 1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        results["Tab 23100000 Net cash flows generated from (used in) operating activities current"]       = v_cur
        results["Tab 23100000 Net cash flows generated from (used in) operating activities previous"]      = v_prev
        results["Tab 23100000 Net cash flows generated from (used in) operating activities company label"] = v_label

    match = re.search(r'(?:Net\s+cash\s+flows?\s+from\s+\(?used\s+in\)?\s+investing\s+activities|Net\s+cash\s+(?:from|used\s+in)\s+investing\s+activities)' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = [x or "" for x in match.groups()]
        v_cur  = normalize(g[0]) if len(g) > 0 else ""
        v_prev = normalize(g[1]) if len(g) > 1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        results["Tab 23100000 Net cash flows from (used in) investing activities current"]       = v_cur
        results["Tab 23100000 Net cash flows from (used in) investing activities previous"]      = v_prev
        results["Tab 23100000 Net cash flows from (used in) investing activities company label"] = v_label

    match = re.search(r'(?:Net\s+cash\s+flows?\s+from\s+\(?used\s+in\)?\s+financing\s+activities|Net\s+cash\s+(?:from|used\s+in)\s+financing\s+activities)' + r'\s*(?:&#160;\s*)?([\(]?[\d,]+[\)]?|\-)?'*4, text_content, re.IGNORECASE)
    if match:
        g = [x or "" for x in match.groups()]
        v_cur  = normalize(g[0]) if len(g) > 0 else ""
        v_prev = normalize(g[1]) if len(g) > 1 else ""
        v_label_str = match.group(0)
        v_label = re.sub(r'[\d,()\-\s]+$', '', v_label_str).strip()
        results["Tab 23100000 Net cash flows from (used in) financing activities current"]       = v_cur
        results["Tab 23100000 Net cash flows from (used in) financing activities previous"]      = v_prev
        results["Tab 23100000 Net cash flows from (used in) financing activities company label"] = v_label


    return {
        "results": results,
        "footnotes":footnotes
    }

