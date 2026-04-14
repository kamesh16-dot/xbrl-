import re
import json
import urllib.request
import urllib.error
from pathlib import Path
import os

# ── third-party ──────────────────────────────────────────────────────────────
from rapidfuzz import process, fuzz
import spacy
from spacy.matcher import PhraseMatcher

# =============================================================================
# CONFIGURATION
# =============================================================================

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "your-key-here")
OPENAI_URL     = "https://api.openai.com/v1/chat/completions"

MAX_SOFP_CHARS = 6000          # max chars sent to LLM

# Minimum scores for each method to be accepted
ENSEMBLE_MIN_SCORE  = 0.55     # minimum combined score before falling back to GPT
FUZZY_MIN_SCORE     = 40.0     # threshold for token-set-ratio (0-100)
SPACY_MIN_SCORE     = 0.45     # threshold for cosine similarity (0-1)

STRICT_MIN_SCORE    = 1.00     # Regex is definitive
W_STRICT = 1.2                 # Strong weight for regex
W_PHRASE = 1.0
W_FUZZY  = 0.60
W_SPACY  = 0.80
W_SECTION= 0.30                # bonus for matching expected section

LEARNED_CACHE_PATH = Path("learned_mappings.json")

# =============================================================================
# FIELD DEFINITIONS  (expand synonyms for better coverage)
# =============================================================================

FIELD_DEFINITIONS: dict[str, list[str]] = {
    # ── CURRENT ASSETS ────────────────────────────────────────────────────────
    "cash_and_bank_balances": [
        "cash and bank balances", "cash at bank and in hand", "cash and cash equivalents",
        "cash equivalents", "deposits with banks", "cash on hand", "fixed deposits",
        "short term deposits", "money market funds"
    ],

    "trade_and_other_receivables_ca": [
        "trade and other receivables", "trade receivables", "other receivables",
        "amounts due from related parties", "debtors", "accounts receivable",
        "sundry debtors", "bills receivable", "intercompany receivables",
        "contract assets", "unbilled revenue", "amounts due from subsidiaries", "associates"
    ],

    "fin_assets_lease_rcv_ca": [
        "finance lease receivables", "lease receivables", "current portion of finance lease",
        "current finance lease"
    ],

    "fin_assets_derivatives_ca": [
        "derivative financial assets", "current derivatives", "fair value hedging instruments",
        "financial assets - derivatives"
    ],

    "fin_assets_fvtpl_ca": [
        "financial assets at fair value through profit or loss", "fvtpl investments",
        "equity securities at fair value", "quoted investments"
    ],

    "other_financial_assets_ca": [
        "other financial assets", "short term funds", "club memberships",
        "financial assets at amortised cost"
    ],

    "inventories_dev_properties": [
        "development properties", "properties under development", "property held for sale",
        "completed properties for sale", "development costs", "inventories - development properties"
    ],

    "inventories_others": [
        "inventories", "stock", "goods", "raw materials", "work in progress",
        "finished goods", "merchandise", "consumables", "inventories - others"
    ],

    "other_non_financial_assets_ca": [
        "prepayments", "deposits", "other non financial assets", "advances",
        "prepaid expenses", "advance payments", "input tax recoverable", "gst recoverable"
    ],

    "nca_held_for_sale": [
        "non current assets held for sale", "disposal group assets", "assets held for distribution",
        "assets classified as held for sale", "discontinued operations assets"
    ],

    "total_current_assets": [
        "total current assets", "sum of current assets", "total of current assets"
    ],

    # ── NON-CURRENT ASSETS ────────────────────────────────────────────────────
    "trade_and_other_receivables_nca": [
        "trade and other receivables", "non current receivables", "long term receivables",
        "amounts due long term", "trade receivables non current", "other receivables non current"
    ],

    "fin_assets_lease_rcv_nca": [
        "finance lease receivables", "lease receivables non current", "long term finance lease",
        "non current finance lease receivables"
    ],

    "fin_assets_derivatives_nca": [
        "derivative financial assets non current", "long term derivatives",
        "hedging instruments non current", "financial assets - derivatives non current"
    ],

    "fin_assets_fvtpl_nca": [
        "financial assets at fair value through profit or loss non current",
        "long term fvtpl investments", "quoted securities non current"
    ],

    "other_financial_assets_nca": [
        "other financial assets non current", "long term investments", "unquoted investments",
        "equity instruments long term"
    ],

    "property_plant_equipment": [
        "property plant and equipment", "ppe", "fixed assets", "tangible assets",
        "right of use assets", "machinery", "vehicles", "furniture and fittings",
        "land and buildings"
    ],

    "investment_properties": [
        "investment properties", "real estate held for investment", "rental properties",
        "commercial properties held for rental"
    ],

    "goodwill": [
        "goodwill", "business acquisition goodwill", "goodwill on consolidation"
    ],

    "intangible_assets": [
        "intangible assets", "software licenses", "trademarks", "patents",
        "customer relationships", "brand names", "intellectual property", "intangibles"
    ],

    "investments_subsidiaries": [
        "investment in subsidiaries", "investments in associates", "investments in joint ventures",
        "equity method investments", "interests in associates"
    ],

    "deferred_tax_assets": [
        "deferred tax assets", "future tax benefit", "deferred taxation asset"
    ],

    "other_non_financial_assets_nca": [
        "other non financial assets non current", "long term prepayments",
        "security deposits long term", "advance payments non current"
    ],

    "total_non_current_assets": [
        "total non current assets", "sum of non current assets", "total of non current assets"
    ],

    "total_assets": [
        "total assets", "overall assets", "total of assets"
    ],

    # ── CURRENT LIABILITIES ───────────────────────────────────────────────────
    "trade_and_other_payables_cl": [
        "trade and other payables", "trade payables", "other payables", "accruals",
        "accounts payable", "sundry creditors", "accrued expenses", "contract liabilities",
        "amounts due to related parties"
    ],

    "loans_and_borrowings_cl": [
        "loans and borrowings", "short term loans", "bank overdraft", "revolving credit",
        "term loans current", "bank loans current", "commercial papers", "trust receipts"
    ],

    "fin_liab_derivatives_fvtpl_cl": [
        "derivative financial liabilities current", "fair value through profit or loss liabilities current",
        "hedging liabilities current", "financial liabilities at fair value"
    ],

    "fin_liab_lease_liabilities_cl": [
        "lease liabilities current", "lease obligations current", "portion of lease liabilities",
        "operating lease liabilities current", "finance lease liabilities current"
    ],

    "other_financial_liabilities_cl": [
        "other financial liabilities", "financial obligations current", "financial guarantees current"
    ],

    "income_tax_liabilities": [
        "income tax payable", "tax liabilities current", "provision for taxation",
        "corporate tax payable", "taxation payable", "current tax liabilities"
    ],

    "provisions_cl": [
        "provisions current", "short term provisions", "warranty provisions",
        "restructuring provisions", "employee benefits current"
    ],

    "other_non_fin_liabilities_cl": [
        "other non financial liabilities current", "deferred income", "contract liabilities current",
        "advance receipts", "deferred revenue current", "government grants current"
    ],

    "liabilities_disposal_groups": [
        "liabilities associated with assets held for sale", "disposal group liabilities",
        "liabilities included in disposal groups"
    ],

    "total_current_liabilities": [
        "total current liabilities", "sum of current liabilities", "total of current liabilities"
    ],

    # ── NON-CURRENT LIABILITIES ───────────────────────────────────────────────
    "trade_and_other_payables_ncl": [
        "trade and other payables non current", "long term payables", "non current payables",
        "sundry creditors long term"
    ],

    "loans_and_borrowings_ncl": [
        "long term loans", "borrowings non current", "bonds and debentures",
        "term loans non current", "medium term notes", "senior notes", "bank loans non current"
    ],

    "fin_liab_derivatives_fvtpl_ncl": [
        "derivative financial liabilities non current", "fvtpl non current",
        "hedging instruments liabilities non current"
    ],

    "fin_liab_lease_liabilities_ncl": [
        "lease liabilities non current", "long term lease obligations",
        "finance lease liabilities non current", "operating lease liabilities non current"
    ],

    "other_financial_liabilities_ncl": [
        "other financial liabilities non current", "long term obligations",
        "financial guarantees non current", "deferred consideration"
    ],

    "deferred_tax_liabilities": [
        "deferred tax liabilities", "future tax payable", "deferred taxation liability"
    ],

    "provisions_ncl": [
        "provisions non current", "long term provisions", "warranty provisions non current",
        "employee benefits non current", "decommissioning provisions"
    ],

    "other_non_fin_liabilities_ncl": [
        "other non financial liabilities non current", "deferred income long term",
        "government grants non current", "deferred revenue non current"
    ],

    "total_non_current_liabilities": [
        "total non current liabilities", "sum of non current liabilities", "total of non current liabilities"
    ],

    "total_liabilities": [
        "total liabilities", "overall liabilities"
    ],

    # ── EQUITY ────────────────────────────────────────────────────────────────
    "share_capital": [
        "share capital", "issued capital", "equity capital", "ordinary shares",
        "paid up capital", "share premium", "issued and paid up capital"
    ],

    "retained_earnings": [
        "retained earnings", "retained profits", "accumulated profits", "accumulated losses",
        "revenue reserves", "profit and loss account balance", "accumulated profits / (losses)",
        "accumulated losses / (profits)"
    ],

    "other_reserves": [
        "other reserves", "equity reserves", "capital reserves", "revaluation reserves",
        "foreign currency translation reserve", "fair value reserve", "hedging reserve",
        "statutory reserve", "general reserve"
    ],

    "non_controlling_interests": [
        "non controlling interests", "minority interest", "interests of minority shareholders"
    ],

    "total_equity": [
        "total equity", "shareholders equity", "net assets", "equity attributable to owners"
    ],

    "total_equity_and_liabilities": [
        "total liabilities and equity", "total balance sheet total", "total equity and liabilities"
    ],
}

# =============================================================================
# SECTION DEFINITIONS  (used for section-aware scoring)
# =============================================================================

SECTION_KEYWORDS: dict[str, list[str]] = {
    "current_assets":           ["current assets"],
    "non_current_assets":       ["non-current assets", "non current assets", "noncurrent assets"],
    "current_liabilities":      ["current liabilities"],
    "non_current_liabilities":  ["non-current liabilities", "non current liabilities"],
    "equity":                   ["equity", "shareholders", "capital and reserves"],
}

# Which FIELD_DEFINITION keys belong to each section
SECTION_KEY_GROUPS: dict[str, list[str]] = {
    "current_assets":   [
        "cash_and_bank_balances", "trade_and_other_receivables_ca",
        "fin_assets_lease_rcv_ca", "fin_assets_derivatives_ca",
        "fin_assets_fvtpl_ca", "other_financial_assets_ca",
        "inventories_dev_properties", "inventories_others",
        "other_non_financial_assets_ca", "nca_held_for_sale",
        "total_current_assets",
    ],
    "non_current_assets": [
        "trade_and_other_receivables_nca", "fin_assets_lease_rcv_nca",
        "fin_assets_derivatives_nca", "fin_assets_fvtpl_nca",
        "other_financial_assets_nca", "property_plant_equipment",
        "investment_properties", "goodwill", "intangible_assets",
        "investments_subsidiaries", "deferred_tax_assets",
        "other_non_financial_assets_nca", "total_non_current_assets",
        "total_assets",
    ],
    "current_liabilities": [
        "trade_and_other_payables_cl", "loans_and_borrowings_cl",
        "fin_liab_derivatives_fvtpl_cl", "fin_liab_lease_liabilities_cl",
        "other_financial_liabilities_cl", "income_tax_liabilities",
        "provisions_cl", "other_non_fin_liabilities_cl",
        "liabilities_disposal_groups", "total_current_liabilities",
    ],
    "non_current_liabilities": [
        "trade_and_other_payables_ncl", "loans_and_borrowings_ncl",
        "fin_liab_derivatives_fvtpl_ncl", "fin_liab_lease_liabilities_ncl",
        "other_financial_liabilities_ncl", "deferred_tax_liabilities",
        "provisions_ncl", "other_non_fin_liabilities_ncl",
        "total_non_current_liabilities", "total_liabilities",
    ],
    "equity": [
        "share_capital", "retained_earnings", "other_reserves",
        "non_controlling_interests", "total_equity",
        "total_equity_and_liabilities",
    ],
}

# =============================================================================
# FIELD MAP  (LLM key -> base data key)
# =============================================================================

SOFP_FIELD_MAP: dict[str, str] = {
    "cash_and_bank_balances":         "cash_and_bank_balances_curr",
    "trade_and_other_receivables_ca": "trade_and_other_receivables_curr",
    "fin_assets_lease_rcv_ca":        "fin_assets_lease_receivables_curr",
    "fin_assets_derivatives_ca":      "fin_assets_derivatives_curr",
    "fin_assets_fvtpl_ca":            "fin_assets_at_fair_value_through_profit_or_loss_curr",
    "other_financial_assets_ca":      "other_fin_assets_curr",
    "inventories_dev_properties":     "inventories_development_properties_curr",
    "inventories_others":             "inventories_others_curr",
    "other_non_financial_assets_ca":  "other_non_fin_assets_curr",
    "nca_held_for_sale":              "nc_assets_or_disposal_groups_classified_as_held_for_sale_or_as_held_for_distribution_to_owners",
    "total_current_assets":           "total_curr_assets",
    "trade_and_other_receivables_nca":"trade_and_other_receivables_nc",
    "fin_assets_lease_rcv_nca":       "fin_assets_lease_receivables_nc",
    "fin_assets_derivatives_nca":     "fin_assets_derivatives_nc",
    "fin_assets_fvtpl_nca":           "fin_assets_at_fair_value_through_profit_or_loss_nc",
    "other_financial_assets_nca":     "other_fin_assets_nc",
    "property_plant_equipment":       "property_plant_and_equipment_nc",
    "investment_properties":          "investment_properties_nc",
    "goodwill":                       "goodwill_nc",
    "intangible_assets":              "intangible_assets_nc",
    "investments_subsidiaries":       "investments_in_subsidiaries_joint_ventures_and_associates_nc",
    "deferred_tax_assets":            "deferred_tax_assets_nc",
    "other_non_financial_assets_nca": "other_non_fin_assets_nc",
    "total_non_current_assets":       "total_nc_assets",
    "total_assets":                   "total_assets",
    "trade_and_other_payables_cl":    "trade_and_other_payables_curr",
    "loans_and_borrowings_cl":        "loans_and_borrowings_curr",
    "fin_liab_derivatives_fvtpl_cl":  "fin_liabs_derivatives_and_at_fair_value_through_profit_or_loss_curr",
    "fin_liab_lease_liabilities_cl":  "fin_liabs_lease_liabilities_curr",
    "other_financial_liabilities_cl": "other_fin_liabs_curr",
    "income_tax_liabilities":         "income_tax_liabilities_curr",
    "provisions_cl":                  "provisions_curr",
    "other_non_fin_liabilities_cl":   "other_non_fin_liabs_curr",
    "liabilities_disposal_groups":    "liabilities_included_in_disposal_groups_classified_as_held_for_sale",
    "total_current_liabilities":      "total_curr_liabilities",
    "trade_and_other_payables_ncl":   "trade_and_other_payables_nc",
    "loans_and_borrowings_ncl":       "loans_and_borrowings_nc",
    "fin_liab_derivatives_fvtpl_ncl": "fin_liabs_derivatives_and_at_fair_value_through_profit_or_loss_nc",
    "fin_liab_lease_liabilities_ncl": "fin_liabs_lease_liabilities_nc",
    "other_financial_liabilities_ncl":"other_fin_liabs_nc",
    "deferred_tax_liabilities":       "deferred_tax_liabilities_nc",
    "provisions_ncl":                 "provisions_nc",
    "other_non_fin_liabilities_ncl":  "other_non_fin_liabs_nc",
    "total_non_current_liabilities":  "total_nc_liabilities",
    "total_liabilities":              "total_liabilities",
    "share_capital":                  "share_capital",
    "retained_earnings":              "accumulated_profits",
    "other_reserves":                 "other_reserves_attributable_to_owners_of_company",
    "non_controlling_interests":      "non_controlling_interests",
    "total_equity":                   "total_equity",
    "total_equity_and_liabilities":   "total_liabilities_and_equity",
    # patch keys
    "net_assets":                     "net_assets",
    "lease_liabilities_current":      "fin_liabs_lease_liabilities_curr",
    "lease_liabilities_non_current":  "fin_liabs_lease_liabilities_nc",
}

# =============================================================================
# FINANCIAL STOP-WORDS  (kept out of normalization)
# =============================================================================

FINANCIAL_STOP_WORDS: set[str] = {
    "and", "of", "in", "the",
    "including", "excluding", "less", "add", "amount", "amounts",
    "attributable", "relating", "related", "associated", "arising",
    "comprise", "consist", "represent", "include",
}

# Words that MUST be kept even if spaCy marks them as stop-words
KEEP_TOKENS: set[str] = {"non", "current", "lease", "long", "short", "term"}

# =============================================================================
# STRICT PATTERNS  (User-provided high-precision regex)
# =============================================================================

STRICT_PATTERNS: dict[str, list[str]] = {
    "cash_and_bank_balances": [
        r'(?:Cash\s+and\s+(?:bank\s+(?:balance(?:s)?|deposits?)|cash\s+equivalent(?:s)?))'
    ],
    "trade_and_other_receivables_ca": [
        r'(?:(?:Trade\s+an(?:d)?\s+other\s+receivable(?:s)?|Trade\s+receivable(?:s)?|Other\s+receivable(?:s)?))'
    ],
    "fin_assets_lease_rcv_ca": [
        r'(?:(?:Financial\s+assets\s+\-\s+lease\s+receivable(?:s)?|Finance\s+lease\s+receivable(?:s)?))'
    ],
    "fin_assets_derivatives_ca": [
        r'(?:Financial\s+assets\s+\-\s+derivatives)'
    ],
    "fin_assets_fvtpl_ca": [
        r'(?:Financial\s+assets\s+\-\s+at\s+fair\s+value\s+through\s+profit\s+or\s+loss)'
    ],
    "other_financial_assets_ca": [
        r'(?:Other\s+financial\s+assets|Prepaid\s+lease\s+payments|Right\-of\-use\s+assets|Other\s+assets)',
        r'(?:Other\s*non[\s\-\u2011–—−]*financial\s*assets|Other\s*current\s*assets|Prepayments)'
    ],
    "inventories_dev_properties": [
        r'Inventories(?:,\s*at\s+cost)?\s+\-\s+development\s+propert(?:y|ies)?'
    ],
    "inventories_others": [
        r'(?:Inventories(?:(?!\s+\-\s+development\s+properties).)*(?:,\s*at\s+cost)?(?:\s+\-\s+others)?)'
    ],
    "other_non_financial_assets_ca": [
        r'(?:Other\s+non\-financial\s+assets)'
    ],
    "total_current_assets": [
        r'(?:(?:Sub)?total\s+current\s+assets)'
    ],
    # Non-current
    "trade_and_other_receivables_nca": [
        r'(?:(?:Trade\s+an(?:d)?\s+other\s+receivable(?:s)?|Trade\s+receivable(?:s)?|Other\s+receivable(?:s)?))'
    ],
    "fin_assets_lease_rcv_nca": [
        r'(?:(?:Financial\s+assets\s+\-\s+lease\s+receivable(?:s)?|Finance\s+lease\s+receivable(?:s)?))'
    ],
    "fin_assets_derivatives_nca": [
        r'(?:Financial\s+assets\s+\-\s+derivatives)'
    ],
    "fin_assets_fvtpl_nca": [
        r'(?:Financial\s+assets\s+\-\s+at\s+fair\s+value\s+through\s+profit\s+or\s+loss)'
    ],
    "other_financial_assets_nca": [
        r'(?:Other\s+financial\s+assets|Prepaid\s+lease\s+payments|Right\-of\-use\s+assets|Other\s+assets)',
        r'(?:Other\s+non\-financial\s+assets|Prepayments)'
    ],
    "property_plant_equipment": [
        r'(?:Property,\s+plant\s+and\s+equipment|Plant\s+and\s+equipment)'
    ],
    "investment_properties": [
        r'(?:Investment\s+properties)'
    ],
    "goodwill": [
        r'(?:Goodwill)'
    ],
    "intangible_assets": [
        r'(?:Intangible\s+assets?)'
    ],
    "investments_subsidiaries": [
        r'(?:Investments?\s+in\s+subsidiar(?:y|ies)|Investments?\s+in\s+associate\s+(?:company|companies)|Associates?|Subsidiaries?)'
    ],
    "deferred_tax_assets": [
        r'(?:Deferred\s+tax\s+asset(?:s)?(?!\s+and\s+liabilities))'
    ],
    "other_non_financial_assets_nca": [
        r'(?:Other\s*non[\s\-\u2011\u2013]*financial\s*assets|Other\s*current\s*assets|Other\s*non[\s\-\u2011\u2013]*current\s*assets)'
    ],
    "total_non_current_assets": [
        r'(?:(?:Sub)?total\s+non\-current\s+assets)'
    ],
    "total_assets": [
        r'(?:Total\s+assets)'
    ],
    # Liabilities
    "trade_and_other_payables_cl": [
        r'(?:Trade\s+an(?:d)?\s+other\s+payable(?:s)?|Trade\s+payable(?:s)?|Other\s+payable(?:s)?|Contract\s+liabilit(?:y|ies))'
    ],
    "loans_and_borrowings_cl": [
        r'(?:Loans\s+and\s+borrowings|Bank\s+loans)'
    ],
    "fin_liab_derivatives_fvtpl_cl": [
        r'(?:Financial\s+liabilities\s+\-\s+derivatives\s+and\s+at\s+fair\s+value\s+through\s+profit\s+or\s+loss)'
    ],
    "fin_liab_lease_liabilities_cl": [
        r'(?:Financial\s+liabilities\s+\-\s+lease\s+liabilities|Lease\s+liabilities)'
    ],
    "other_financial_liabilities_cl": [
        r'(?:Other\s+financial\s+liabilities)'
    ],
    "income_tax_liabilities": [
        r'(?:Income\s+tax\s+liabilities|Income\s+tax\s+payable)'
    ],
    "provisions_cl": [
        r'(?:Provisions|Provision\s+for\s+restoration\s+costs|Provision)'
    ],
    "other_non_fin_liabilities_cl": [
        r'(?:Other\s+non\-financial\s+liabilities)'
    ],
    "liabilities_disposal_groups": [
        r'(?:Liabilities\s+included\s+in\s+disposal\s+groups\s+classified\s+as\s+held\s+for\s+sale)'
    ],
    "total_current_liabilities": [
        r'(?:Total\s*current\s*liabilities)'
    ],
    # Non-current Liabilities
    "trade_and_other_payables_ncl": [
        r'(?:Trade\s+an(?:d)?\s+other\s+payable(?:s)?|Trade\s+payable(?:s)?|Other\s+payable(?:s)?)'
    ],
    "loans_and_borrowings_ncl": [
        r'(?:Loans\s+and\s+borrowings|Bank\s+loans)'
    ],
    "fin_liab_derivatives_fvtpl_ncl": [
        r'(?:Financial\s+liabilities\s+\-\s+derivatives\s+and\s+at\s+fair\s+value\s+through\s+profit\s+or\s+loss)'
    ],
    "fin_liab_lease_liabilities_ncl": [
        r'(?:Financial\s+liabilities\s+\-\s+lease\s+liabilities|Lease\s+liabilities)'
    ],
    "other_financial_liabilities_ncl": [
        r'(?:Other\s+financial\s+liabilities)'
    ],
    "deferred_tax_liabilities": [
        r'(?:Deferred\s*tax\s*(?:liabilities|liability)(?!\s*and\s*assets))'
    ],
    "provisions_ncl": [
        r'(?:Provisions|Provision\s+for\s+restoration\s+costs|Provision)'
    ],
    "other_non_fin_liabilities_ncl": [
        r'(?:Other\s*non[\s\-\u2011–—−]*financial\s*liabilities)'
    ],
    "total_non_current_liabilities": [
        r'(?:(?:Sub)?total\s*non[\s\-\u2011–—−]*current\s*liabilities)'
    ],
    "total_liabilities": [
        r'(?:Total\s+liabilities)'
    ],
    "total_equity_and_liabilities": [
        r'(?:Total\s+liabilities\s+and\s+equity|Total\s+equity\s+and\s+liabilities)'
    ],
    # Equity
    "share_capital": [
        r'(?:Share\s*capital)'
    ],
    "retained_earnings": [
        r'(?:Accumulated\s+(?:profits|losses|profit|loss)|Retained\s+earnings)'
    ],
    "non_controlling_interests": [
        r'(?:Non\-controlling\s+interests)'
    ],
    "total_equity": [
        r'(?:Total\s*equity)'
    ],
}

# =============================================================================
# SPACY SETUP
# =============================================================================

print("[spaCy] Loading model …")
try:
    nlp = spacy.load("en_core_web_md")
except OSError:
    raise SystemExit(
        "[ERROR] spaCy model not found.\n"
        "Run:  python -m spacy download en_core_web_md"
    )

# Pre-compute definition docs for vector similarity (use first synonym for vector)
_FIELD_DEF_DOCS: dict[str, spacy.tokens.Doc] = {
    k: nlp(v[0]) for k, v in FIELD_DEFINITIONS.items()
}

# Build PhraseMatcher from all synonym phrases
_phrase_matcher = PhraseMatcher(nlp.vocab, attr="LOWER")

for _key, _phrases in FIELD_DEFINITIONS.items():
    _patterns = [nlp.make_doc(ph) for ph in _phrases if ph]
    if _patterns:
        _phrase_matcher.add(_key, _patterns)

print("[spaCy] PhraseMatcher ready.")

# =============================================================================
# LEARNED CACHE  (persistent JSON)
# =============================================================================

def _load_cache() -> dict:
    if LEARNED_CACHE_PATH.exists():
        try:
            with open(LEARNED_CACHE_PATH, encoding="utf-8") as f:
                data = json.load(f)
            print(f"[Cache] Loaded {len(data)} learned mappings from {LEARNED_CACHE_PATH}")
            return data
        except Exception as e:
            print(f"[Cache] Could not load cache: {e}")
    return {}


def _save_cache(cache: dict) -> None:
    try:
        with open(LEARNED_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[Cache] Could not save cache: {e}")


LEARNED_MAPPINGS: dict[str, str] = _load_cache()

# =============================================================================
# NORMALIZE  (spaCy-powered)
# =============================================================================

def normalize_spacy(label: str) -> str:
    """Lemmatize, remove punctuation, drop financial/spaCy stop-words."""
    doc = nlp(label.lower())
    tokens = []
    for token in doc:
        if token.is_punct or token.is_space:
            continue
        lemma = token.lemma_
        if lemma in FINANCIAL_STOP_WORDS:
            continue
        if token.is_stop and lemma not in KEEP_TOKENS:
            continue
        tokens.append(lemma)
    return " ".join(tokens)


def normalize_simple(label: str) -> str:
    """Plain normalize (fallback, same as original code)."""
    label = label.lower()
    label = re.sub(r'[^a-z ]', ' ', label)
    return re.sub(r'\s+', ' ', label).strip()

# =============================================================================
# SECTION TRACKER
# =============================================================================

class SectionTracker:
    """Tracks which SOFP section we are currently parsing."""

    def __init__(self):
        self.current: str = "unknown"

    def update(self, label: str) -> str:
        l = label.lower()
        for section, keywords in SECTION_KEYWORDS.items():
            if any(kw in l for kw in keywords):
                self.current = section
                print(f"[Section] -> {section}")
        return self.current

    def boost_keys(self, scores: dict[str, float]) -> dict[str, float]:
        """Apply a multiplicative bonus to keys that belong to the current section."""
        if self.current == "unknown":
            return scores
        allowed = SECTION_KEY_GROUPS.get(self.current, [])
        return {
            k: v * (1 + W_SECTION) if k in allowed else v
            for k, v in scores.items()
        }

# =============================================================================
# STEP 0 – Strict Regex (User Patterns)
# =============================================================================

def strict_map(label: str) -> str | None:
    """
    Check label against high-precision user-provided regex patterns.
    """
    for key, patterns in STRICT_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, label, re.IGNORECASE):
                return key
    return None


# =============================================================================
# STEP 1 – PhraseMatcher
# =============================================================================

def phrase_map(label: str) -> str | None:
    """
    Exact / near-exact phrase match using spaCy PhraseMatcher.
    Returns the best-matching key (longest span) or None.
    """
    doc = nlp(label.lower())
    matches = _phrase_matcher(doc)
    if not matches:
        return None
    # Longest span wins (most specific match)
    best = max(matches, key=lambda m: m[2] - m[1])
    key = nlp.vocab.strings[best[0]]
    return key if key in FIELD_DEFINITIONS else None

# =============================================================================
# STEP 2 – RapidFuzz
# =============================================================================

def fuzzy_map(label: str) -> tuple[str | None, float]:
    """
    Token-set-ratio fuzzy match against FIELD_DEFINITIONS values.
    Returns (key, normalised_score 0-1) or (None, 0).
    """
    best_key = None
    best_score = 0.0

    for key, synonyms in FIELD_DEFINITIONS.items():
        # Match against all synonyms for this key
        _, score, _ = process.extractOne(
            label,
            synonyms,
            scorer=fuzz.token_set_ratio,
        )
        if score > best_score:
            best_score = score
            best_key = key

    if best_score < FUZZY_MIN_SCORE:
        return None, 0.0

    return best_key, best_score / 100.0

# =============================================================================
# STEP 3 – spaCy vector similarity
# =============================================================================

def spacy_map(label: str) -> tuple[str | None, float]:
    """
    Cosine similarity between label doc and each FIELD_DEFINITION doc.
    Returns (best_key, score) or (None, 0).
    """
    doc = nlp(label)
    if not doc.has_vector:
        return None, 0.0
    best_key, best_score = None, 0.0
    for key, def_doc in _FIELD_DEF_DOCS.items():
        sim = doc.similarity(def_doc)
        if sim > best_score:
            best_score, best_key = sim, key
    if best_score < SPACY_MIN_SCORE:
        return None, 0.0
    return best_key, best_score

# =============================================================================
# STEP 4 – GPT-4o fallback
# =============================================================================

def chatgpt_map(label: str, nature: str = "company") -> str | None:
    """Last-resort LLM mapping via OpenAI gpt-4o."""
    if not OPENAI_API_KEY:
        return None

    prompt = f"""
You are a high-precision financial data extraction agent. 
Your task is to map a label from a Statement of Financial Position (Balance Sheet) to the most appropriate standard accounting key.

CONTEXT:
- Entity Type: {nature.upper()}
- Label to map: "{label}"

INSTRUCTIONS:
1. Choose the most precise key from the "Available Keys" list below.
2. Distinguish between CURRENT and NON-CURRENT assets/liabilities. 
3. If the label is a subtotal (e.g., "Total assets"), map it to the "total_..." key.
4. If the label is boilerplate (e.g., "Note", "Page"), or cannot be mapped accurately, return "NONE".
5. Return ONLY the key name. No conversation, no quotes, no explanation.

AVAILABLE KEYS:
{json.dumps(list(FIELD_DEFINITIONS.keys()), indent=2)}
"""
    payload = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": "You are a specialized financial mapping engine."},
            {"role": "user", "content": prompt}
        ],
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
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.loads(r.read().decode())
            content = (
                res.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
                .replace("`", "")
            )
            return content if content in FIELD_DEFINITIONS else None
    except Exception as e:
        print(f"[GPT] Error: {e}")
        return None

# =============================================================================
# ENSEMBLE  (combines all methods with section boost)
# =============================================================================

def ensemble_map(
    label: str,
    nature: str,
    section_tracker: SectionTracker,
) -> str | None:
    """
    Full pipeline:
      normalize -> cache -> PhraseMatcher -> Ensemble(fuzzy+spaCy+section) -> GPT
    """
    # ── Normalize ─────────────────────────────────────────────────────────────
    norm  = normalize_spacy(label)
    norm2 = normalize_simple(label)   # for rapidfuzz (less aggressive)

    # ── 1. Cache check ────────────────────────────────────────────────────────
    if norm in LEARNED_MAPPINGS:
        key = LEARNED_MAPPINGS[norm]
        print(f"  [Cache] '{label}' -> '{key}'")
        return key

    # ── 2. Strict Regex (New Step 0) ──────────────────────────────────────────
    st_key = strict_map(label)
    if st_key:
        print(f"  [Strict] '{label}' -> '{st_key}'")
        return st_key

    scores: dict[str, float] = {}

    # ── 3. PhraseMatcher (binary, high weight) ────────────────────────────────
    ph_key = phrase_map(label)
    if ph_key:
        scores[ph_key] = scores.get(ph_key, 0) + W_PHRASE
        print(f"  [Phrase] '{label}' -> '{ph_key}'")

    # ── 4. RapidFuzz ──────────────────────────────────────────────────────────
    fz_key, fz_score = fuzzy_map(norm2)
    if fz_key:
        # Penalize if it's a subtotal and we are mapping to a line item
        is_total = "total" in label.lower() or "subtotal" in label.lower()
        if is_total and not fz_key.startswith("total_"):
            fz_score *= 0.5  # Heavy penalty for subtotal collision
        
        scores[fz_key] = scores.get(fz_key, 0) + fz_score * W_FUZZY
        print(f"  [Fuzzy]  '{label}' -> '{fz_key}' ({fz_score:.2f})")

    # ── 4. spaCy vectors ──────────────────────────────────────────────────────
    sp_key, sp_score = spacy_map(norm)
    if sp_key:
        scores[sp_key] = scores.get(sp_key, 0) + sp_score * W_SPACY
        print(f"  [spaCy]  '{label}' -> '{sp_key}' ({sp_score:.2f})")

    # ── 5. Section boost ──────────────────────────────────────────────────────
    scores = section_tracker.boost_keys(scores)

    # ── 6. Pick best ──────────────────────────────────────────────────────────
    if scores:
        best_key   = max(scores, key=scores.__getitem__)
        best_score = scores[best_key]
        print(f"  [Ensemble] '{label}' -> '{best_key}' (score={best_score:.3f})")

        if best_score >= ENSEMBLE_MIN_SCORE:
            LEARNED_MAPPINGS[norm] = best_key
            _save_cache(LEARNED_MAPPINGS)
            return best_key

    # ── 7. GPT fallback ───────────────────────────────────────────────────────
    print(f"  [GPT] Calling API for '{label}' …")
    gpt_key = chatgpt_map(label, nature=nature)
    if gpt_key:
        print(f"  [GPT] '{label}' -> '{gpt_key}'")
        LEARNED_MAPPINGS[norm] = gpt_key
        _save_cache(LEARNED_MAPPINGS)
        return gpt_key

    print(f"  [!] No mapping found for '{label}'")
    return None

# =============================================================================
# HTML CLEANING
# =============================================================================

def clean_html(html: str) -> str:
    # 1. Structural breakpoints placeholders
    text = re.sub(r'</tr>|</p>|</div>|</li>|</h1>|</h2>|</h3>|</h4>|</h5>|</h6>', '__STRUCTBR__', html, flags=re.IGNORECASE)
    text = re.sub(r'<br\s*/?>', '__STRUCTBR__', text, flags=re.IGNORECASE)
    
    # 2. Entities
    text = re.sub(r'&nbsp;|&#160;', ' ', text)
    
    # 3. Remove all source formatting newlines
    text = text.replace('\r', ' ').replace('\n', ' ')
    
    # 4. Strip all other tags
    text = re.sub(r'<[^>]+>', ' ', text)
    
    # 5. Restore structural newlines
    text = text.replace('__STRUCTBR__', '\n')
    
    # 6. Normalize whitespace
    lines = []
    for line in text.split('\n'):
        l = re.sub(r'[ \t]+', ' ', line).strip()
        if l:
            lines.append(l)
    return '\n'.join(lines)

# =============================================================================
# SOFP SECTION EXTRACTOR
# =============================================================================

def extract_sofp_section(text: str) -> str:
    start_pat = re.compile(
        r'(?im)^(?:\s*(BALANCE\s+SHEET|STATEMENTS?\s+OF\s+FINANCIAL\s+POSITION)\s*)$'
    )
    content_check = re.compile(
        r'(?i)(current\s+assets|non[\-\s]?current\s+assets|total\s+assets)'
    )
    end_pat = re.compile(
        r'(?im)^.*('
        r'STATEMENT\s+OF\s+PROFIT'
        r'|STATEMENT\s+OF\s+COMPREHENSIVE\s+INCOME'
        r'|INCOME\s+STATEMENT'
        r'|PROFIT\s+AND\s+LOSS'
        r'|STATEMENT\s+OF\s+CHANGES\s+IN\s+EQUITY'
        r'|STATEMENT\s+OF\s+CASH\s+FLOWS'
        r'|NOTES\s+TO\s+THE\s+FINANCIAL'
        r').*$',
        re.MULTILINE
    )

    matches = list(start_pat.finditer(text))
    if not matches:
        return text[:MAX_SOFP_CHARS]

    start_pos = None
    for m in matches:
        if content_check.search(text[m.start(): m.start() + 3000]):
            start_pos = m.start()
            break
    if start_pos is None:
        start_pos = matches[-1].start()

    end_match = end_pat.search(text, start_pos + 50)
    end_pos   = end_match.start() if end_match else len(text)

    section    = text[start_pos:end_pos]
    stop_words = ["revenue", "expenses"]
    safe_lines = []
    for line in section.split("\n"):
        if any(w in line.lower() for w in stop_words):
            print(f"[STOP] P&L word hit -> {line}")
            break
        safe_lines.append(line)

    section = "\n".join(safe_lines)
    return section[:MAX_SOFP_CHARS]

# =============================================================================
# NUMBER UTILS
# =============================================================================

def clean_num(x) -> float:
    if not x:
        return 0
    x = str(x).strip()
    # Handle various dash types and zero-placeholders
    if x in ("", "-", "–", "—", "−", ".", ".."):
        return 0
    # Strip commas
    x = x.replace(",", "")
    # Check for brackets first (negative)
    is_neg = False
    if ("(" in x and ")" in x) or ("[" in x and "]" in x):
        is_neg = True
        x = x.replace("(", "").replace(")", "").replace("[", "").replace("]", "")
    
    # Clean remaining characters (keep digits, dot, and leading minus if any)
    x = re.sub(r'[^\d\.\-]', '', x)
    if x == "-" or not x:
        return 0
        
    try:
        val = float(x)
        return -val if is_neg else val
    except Exception:
        return 0


def normalize_columns(nums: list) -> dict:
    clean = [clean_num(n) if n else 0 for n in nums]
    has_3 = bool(nums[2])
    has_4 = bool(nums[3])
    if not has_3 and not has_4:
        return {
            "company_current":  clean[0],
            "company_previous": clean[1],
            "group_current":    0,
            "group_previous":   0,
            "col_count":        2,
        }
    return {
        "group_current":    clean[0],
        "group_previous":   clean[1],
        "company_current":  clean[2],
        "company_previous": clean[3],
        "col_count":        4,
    }

# =============================================================================
# ROW STRUCTURING
# =============================================================================

def is_header_row(label: str, nums: list) -> bool:
    l = label.lower()
    if l in ("note", "notes", "as at", "schedule", "page") or "balance sheet" in l or "statement of financial position" in l:
        return True
    if re.match(r'^\d{4}$', label.strip()):
        return True
    for n in nums:
        if n in ("2023", "2024", "2025", "2026"):
            return True
    return False


def structure_rows(text: str) -> list[dict]:
    rows = []
    # Pattern designed to handle: Label [Note] Col1 Col2 [Col3 Col4]
    # Includes support for multiple dash types – — −
    pattern = re.compile(
        r'([A-Za-z][A-Za-z0-9\s,\-\/\&\(\)\.]+?)[ \t]+'     # Label followed by horizontal space
        r'(?:\d{1,3}[ \t]+)?'                                # Optional Note followed by horiz space
        r'([\(]?[\d,]+(?:[\.]\d+)?[\)]?|[\-–—−])'            # Col 1
        r'(?:[ \t]+([\(]?[\d,]+(?:[\.]\d+)?[\)]?|[\-–—−]))?' # Col 2
        r'(?:[ \t]+([\(]?[\d,]+(?:[\.]\d+)?[\)]?|[\-–—−]))?' # Col 3
        r'(?:[ \t]+([\(]?[\d,]+(?:[\.]\d+)?[\)]?|[\-–—−]))?' # Col 4
        r'(?=[ \t]*(?:\r?\n|$))',                           # Must end row on this line
        re.MULTILINE
    )
    for m in pattern.finditer(text):
        label = m.group(1).strip()
        label = re.sub(r'\s{2,}', ' ', label)
        label = re.sub(r'[^A-Za-z &/()-]', '', label).strip()

        nums = [m.group(2), m.group(3), m.group(4), m.group(5)]
        if is_header_row(label, [n for n in nums if n]):
            continue

        cols = normalize_columns(nums)
        rows.append({"label": label, **cols})
    return rows

# =============================================================================
# PATCH RULES
# =============================================================================

_NET_ASSETS_TRIGGERS = [
    "net assets", "net liabilities",
    "net assets / (liabilities)", "net liabilities / (assets)",
    "net position",
]
_NET_ASSETS_BLACKLIST = {
    "liabilities_disposal_groups",
    "fin_liab_derivatives_fvtpl_cl", "fin_liab_derivatives_fvtpl_ncl",
    "fin_assets_fvtpl_ca", "fin_assets_fvtpl_nca",
    "fin_assets_derivatives_ca", "fin_assets_derivatives_nca",
}


def _is_net_assets_label(label: str) -> bool:
    l = label.lower().strip()
    return any(t in l for t in _NET_ASSETS_TRIGGERS)


def _is_strict_disposal_group(label: str) -> bool:
    l = label.lower()
    return "disposal group" in l and "held for sale" in l


def _patch_apply_overrides(
    label: str, key: str, r: dict, results: dict, detected_nature: str
) -> bool:
    # Rule 1 & 2: Net Assets / Net Liabilities override
    if _is_net_assets_label(label):
        base = "net_assets"
        results[f"{base}_company_current"] = r["company_current"]
        results[f"{base}_company_prev"]    = r["company_previous"]
        lk = f"{base}_company_label"
        if lk not in results:
            results[lk] = label
        if detected_nature == "consolidated":
            results[f"{base}_group_current"] = r["group_current"]
            results[f"{base}_group_prev"]    = r["group_previous"]
        return True

    # Rule 3: Strict disposal group
    if key == "liabilities_disposal_groups" and not _is_strict_disposal_group(label):
        return True

    # Rule 4: Lease liabilities split
    l_lower = label.lower()
    if "lease liabilit" in l_lower:
        if any(x in l_lower for x in ("non-current", "non current", "noncurrent")):
            split_key = "lease_liabilities_non_current"
            base      = SOFP_FIELD_MAP.get(split_key, "fin_liabs_lease_liabilities_nc")
        elif "current" in l_lower:
            split_key = "lease_liabilities_current"
            base      = SOFP_FIELD_MAP.get(split_key, "fin_liabs_lease_liabilities_curr")
        else:
            return False

        results.setdefault(f"{base}_company_current", 0)
        results.setdefault(f"{base}_company_prev", 0)
        results[f"{base}_company_current"] += r["company_current"]
        results[f"{base}_company_prev"]    += r["company_previous"]
        if detected_nature == "consolidated":
            results.setdefault(f"{base}_group_current", 0)
            results.setdefault(f"{base}_group_prev", 0)
            results[f"{base}_group_current"] += r["group_current"]
            results[f"{base}_group_prev"]    += r["group_previous"]
        return True

    return False

def _validate_accounting_balance(results: dict, nature: str) -> dict:
    pre = "group" if nature == "consolidated" else "company"
    
    # 2025 (Current)
    assets = results.get(f"total_assets_{pre}_current", 0)
    liabs  = results.get(f"total_liabilities_{pre}_current", 0)
    equity = results.get(f"total_equity_{pre}_current", 0)
    
    # Fallback for liabilities if not mapped directly
    if not liabs:
        liabs = results.get(f"total_curr_liabilities_{pre}_current", 0) + results.get(f"total_nc_liabilities_{pre}_current", 0)

    diff = abs(assets - (liabs + equity))
    if diff > 10:  # Tolerance for rounding
        print(f"[Validation] Warning: {pre.upper()} 2025 Balance Mismatch! Assets={assets}, Liabs+Equity={liabs+equity}, Diff={diff}")
    else:
        print(f"[Validation] Success: {pre.upper()} 2025 balances perfectly.")

    # 2024 (Previous)
    assets_p = results.get(f"total_assets_{pre}_prev", 0)
    liabs_p  = results.get(f"total_liabilities_{pre}_prev", 0)
    equity_p = results.get(f"total_equity_{pre}_prev", 0)
    
    if not liabs_p:
        liabs_p = results.get(f"total_curr_liabilities_{pre}_prev", 0) + results.get(f"total_nc_liabilities_{pre}_prev", 0)

    diff_p = abs(assets_p - (liabs_p + equity_p))
    if diff_p > 10:
        print(f"[Validation] Warning: {pre.upper()} 2024 Balance Mismatch! Assets={assets_p}, Liabs+Equity={liabs_p+equity_p}, Diff={diff_p}")
    else:
        print(f"[Validation] Success: {pre.upper()} 2024 balances perfectly.")

    return results

def _patch_validate_net_assets(results: dict) -> dict:
    if "net_assets_company_current" in results:
        return results
    total_assets = results.get("total_assets_company_current", 0)
    total_liab   = (
        results.get("total_curr_liabilities_company_current", 0)
        + results.get("total_nc_liabilities_company_current", 0)
    )
    total_equity = results.get("total_equity_company_current", 0)
    implied      = round(total_assets - total_liab, 2) if total_assets else 0
    if implied and total_equity and abs(implied - total_equity) <= 1:
        results["net_assets_company_current"] = implied
        prev_assets = results.get("total_assets_company_prev", 0)
        prev_liab   = (
            results.get("total_curr_liabilities_company_prev", 0)
            + results.get("total_nc_liabilities_company_prev", 0)
        )
        results["net_assets_company_prev"]  = round(prev_assets - prev_liab, 2)
        results["net_assets_company_label"] = "[Inferred: Total Assets - Total Liabilities]"
        print("[Rule 5] Net Assets inferred from totals.")
    return results

# =============================================================================
# MAIN PIPELINE
# =============================================================================

def extract_sofp_ai_data(xhtml_path: str, nature_hint: str = "company") -> dict:
    with open(xhtml_path, encoding="utf-8", errors="ignore") as f:
        html = f.read()

    text = clean_html(html)
    sofp = extract_sofp_section(text)
    rows = structure_rows(sofp)

    # Auto-detect nature (respect hint if provided)
    max_cols       = max((r.get("col_count", 0) for r in rows), default=0)
    if nature_hint and nature_hint.lower() == "consolidated":
        detected_nature = "consolidated"
    else:
        detected_nature = "consolidated" if max_cols == 4 else "company"

    print(f"\n[Nature] {detected_nature.upper()} (max cols={max_cols})\n")

    results: dict = {"Nature of financial statements": detected_nature}
    section_tracker = SectionTracker()

    for r in rows:
        label = r["label"]
        print(f"\n[Row] '{label}'")

        # Update section context BEFORE mapping
        section_tracker.update(label)

        # Pre-patch: net assets override (before auto_map)
        if _is_net_assets_label(label):
            _patch_apply_overrides(label, "net_assets", r, results, detected_nature)
            continue

        # Full ensemble pipeline
        key = ensemble_map(label, nature=detected_nature, section_tracker=section_tracker)

        if not key or key not in SOFP_FIELD_MAP:
            continue

        # Post-map patch rules
        if key in _NET_ASSETS_BLACKLIST and _is_net_assets_label(label):
            _patch_apply_overrides(label, key, r, results, detected_nature)
            continue

        if _patch_apply_overrides(label, key, r, results, detected_nature):
            continue

        # Normal accumulation
        base = SOFP_FIELD_MAP[key]

        results[f"{base}_company_current"] = (
            results.get(f"{base}_company_current", 0) + r["company_current"]
        )
        results[f"{base}_company_prev"] = (
            results.get(f"{base}_company_prev", 0) + r["company_previous"]
        )

        lk = f"{base}_company_label"
        if lk in results:
            if label not in results[lk]:
                results[lk] = f"{results[lk]} + {label}"
        else:
            results[lk] = label

        if detected_nature == "consolidated":
            # If 2 columns but consolidated, map to Group Current/Prev
            gc_key = f"{base}_group_current"
            gp_key = f"{base}_group_prev"
            
            # Map values
            if max_cols == 2:
                results[gc_key] = results.get(gc_key, 0) + r["company_current"]
                results[gp_key] = results.get(gp_key, 0) + r["company_previous"]
            else:
                results[gc_key] = results.get(gc_key, 0) + r["group_current"]
                results[gp_key] = results.get(gp_key, 0) + r["group_previous"]

    results = _patch_validate_net_assets(results)
    results = _validate_accounting_balance(results, detected_nature)
    return results

# =============================================================================
# CLI
# =============================================================================

if __name__ == "__main__":
    import sys

    print("\n=== SOFP AI EXTRACTOR (spaCy Pipeline) ===\n")

    if len(sys.argv) > 1:
        arg = sys.argv[1]
        nature = sys.argv[2] if len(sys.argv) > 2 else "company"
        if os.path.isfile(arg):
            res = extract_sofp_ai_data(arg, nature_hint=nature)
            print("\n=== RESULT ===\n")
            for k, v in res.items():
                print(f"{k}: {v}")
        else:
            print(f"[ERROR] File not found: {arg}")
            sys.exit(1)
    else:
        print("[USAGE] python sofp_ai_extractor.py <xhtml_path> [nature_hint]")
        sys.exit(1)
