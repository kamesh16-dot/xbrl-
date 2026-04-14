import re

IMPAIRMENT_REGEX =re.compile(
    r'impairment\s+of\s+assets?'
    r'|impairment\s+loss'
    r'|impairment\s+assessment'
    r'|impairment\s+provision'
    r'|impairment\s+testing'
    r'|goodwill\s+impairment'
    r'|recoverable\s+amount'
    r'|carrying\s+amount\s+exceeds\s+recoverable\s+amount'
    r'|write\s*down\s+of\s+assets?'
    r'|asset\s+impairment'
    ,
    re.IGNORECASE
)

IMPAIRMENT_NO_REGEX = re.compile(
    r'no\s+impairment\s+(?:loss|charge|identified|recognized|recognised)'
    r'|no\s+indication\s+of\s+impairment'
    r'|no\s+impairment\s+indicators?'
    r'|no\s+impairment\s+of\s+assets?'
    r'|management\s+concluded\s+that\s+no\s+impairment\s+(?:was\s+)?required',
    re.IGNORECASE
)

GOING_CONCERN_REGEX = re.compile(
    r'going\s+concern'
    r'|material\s+uncertainty\s+related\s+to\s+going\s+concern'
    r'|material\s+uncertainty\s+.*continue\s+as\s+a\s+going\s+concern'
    r'|significant\s+doubt\s+.*continue\s+as\s+a\s+going\s+concern'
    r'|substantial\s+doubt\s+.*going\s+concern'
    r'|ability\s+to\s+continue\s+as\s+a\s+going\s+concern'
    r'|cast\s+significant\s+doubt',
    re.IGNORECASE
)
GOING_CONCERN_NO_REGEX = re.compile(
    r'no\s+material\s+uncertainty\s+.*going\s+concern'
    r'|nothing\s+to\s+report\s+in\s+respect\s+of\s+going\s+concern'
    r'|no\s+significant\s+doubt\s+.*going\s+concern',
    re.IGNORECASE
)

OPENING_BALANCE_REGEX = re.compile(
    r'opening\s+balances?'
    r'|opening\s+balance'
    r'|opening\s+balances?\s+were\s+not\s+audited'
    r'|corresponding\s+figures\s+were\s+not\s+audited'
    r'|prior\s+period\s+was\s+not\s+audited'
    r'|predecessor\s+auditor'
    r'|unable\s+to\s+obtain\s+sufficient\s+.*opening\s+balances'
    r'|could\s+not\s+verify\s+opening\s+balances',
    re.IGNORECASE
)

OPENING_BALANCE_NO_REGEX = re.compile(
    r'opening\s+balances?\s+were\s+audited'
    r'|opening\s+balances?\s+have\s+been\s+audited'
    r'|corresponding\s+figures\s+were\s+audited'
    r'|prior\s+period\s+was\s+audited'
    r'|opening\s+balances?\s+agree\s+with\s+prior\s+year\s+financial\s+statements'
    r'|no\s+issues?\s+with\s+opening\s+balances?',
    re.IGNORECASE
)

CONSOLIDATION_REGEX = re.compile(
    r'consolidated\s+financial\s+statements'
    r'|failure\s+to\s+consolidate'
    r'|not\s+consolidated'
    r'|subsidiar(y|ies)'
    r'|equity\s+method'
    r'|equity\s+account(ed|ing)'
    r'|investment\s+in\s+associate'
    r'|associate\s+company'
    r'|group\s+financial\s+statements'
    r'|control\s+over\s+subsidiary',
    re.IGNORECASE
)

CONSOLIDATION_NO_REGEX = re.compile(
    r'the\s+company\s+has\s+no\s+subsidiar(y|ies)'
    r'|the\s+entity\s+does\s+not\s+have\s+subsidiar(y|ies)'
    r'|no\s+subsidiaries\s+exist'
    r'|consolidation\s+is\s+not\s+required'
    r'|the\s+company\s+does\s+not\s+control\s+any\s+subsidiaries',
    re.IGNORECASE
)

LEGAL_CASE_REGEX = re.compile(
    r'ongoing\s+investigation'
    r'|legal\s+proceedings'
    r'|legal\s+case(s)?'
    r'|litigation'
    r'|lawsuit'
    r'|legal\s+dispute'
    r'|court\s+proceedings'
    r'|regulatory\s+investigation'
    r'|claims?\s+against\s+the\s+company'
    r'|pending\s+legal\s+(case|proceeding)'
    r'|contingent\s+liabilit(y|ies)',
    re.IGNORECASE
)
LEGAL_CASE_NO_REGEX = re.compile(
    r'no\s+litigation'
    r'|no\s+legal\s+proceedings'
    r'|no\s+legal\s+cases'
    r'|no\s+claims\s+against\s+the\s+company'
    r'|the\s+company\s+is\s+not\s+involved\s+in\s+any\s+legal\s+proceedings'
    r'|no\s+pending\s+litigation'
    r'|no\s+ongoing\s+investigation',
    re.IGNORECASE
)

GOING_CONCERN_UNCERTAINTY_REGEX = re.compile(
    r'(material\s+uncertainty\s+(related|relating)\s+to\s+going\s+concern'
    r'|significant\s+doubt\s+.*going\s+concern'
    r'|going\s+concern\s+uncertainty)',
    re.IGNORECASE
)

GOING_CONCERN_UNCERTAINTY_NO_REGEX = re.compile(
    r'no\s+material\s+uncertainty\s+related\s+to\s+going\s+concern'
    r'|no\s+material\s+uncertainty\s+exists'
    r'|nothing\s+to\s+report\s+in\s+respect\s+of\s+going\s+concern'
    r'|no\s+significant\s+doubt\s+.*going\s+concern',
    re.IGNORECASE
)
OTHER_INFORMATION_PATTERNS = {
    "yes": [
        r'material\s+misstatement\s+of\s+the\s+other\s+information',
        r'other\s+information\s+contains\s+a\s+material\s+misstatement',
        r'identified\s+a\s+material\s+misstatement\s+in\s+the\s+other\s+information'
    ],
    
    "no": [
        r'nothing\s+to\s+report\s+in\s+this\s+regard',
        r'did\s+not\s+identify\s+any\s+material\s+misstatement',
        r'no\s+material\s+misstatement\s+of\s+the\s+other\s+information'
    ],
    
    "unable": [
        r'unable\s+to\s+conclude',
        r'unable\s+to\s+obtain\s+sufficient\s+appropriate\s+evidence',
        r'could\s+not\s+conclude\s+whether\s+.*other\s+information'
    ]
}
AUDIT_RECORDS_YES_REGEX = re.compile(
    r'accounting\s+and\s+other\s+records\s+(?:required\s+)?'
    r'(?:to\s+be\s+kept\s+)?'
    r'.{0,100}?'
    r'(?:have\s+been|are)\s+properly\s+kept'
    r'.{0,100}?'
    r'(?:act|law|regulations)',
    re.IGNORECASE | re.DOTALL
)
AUDIT_RECORDS_NO_REGEX = re.compile(
    r'accounting\s+and\s+other\s+records\s+(?:required\s+)?'
    r'.{0,100}?'
    r'(?:have\s+not\s+been|are\s+not)\s+properly\s+kept',
    re.IGNORECASE | re.DOTALL
)

AUDIT_RECORDS_UNABLE_REGEX = re.compile(
    r'unable\s+to\s+conclude.*records'
    r'|cannot\s+determine.*records',
    re.IGNORECASE | re.DOTALL
)
AUDITOR_APPOINTMENT_PATTERNS = [
    r'auditor\s+since\s+(?:the\s+year\s+)?(\d{4})',
    r'appointed\s+as\s+auditor\s+in\s+(\d{4})',
    r'first\s+appointed\s+in\s+(\d{4})',
    r'appointed\s+since\s+(\d{4})',
    r'serving\s+as\s+auditor\s+since\s+(\d{4})',
    r'we\s+have\s+been\s+the\s+auditor\s+since\s+(\d{4})'
]

AUDITING_STANDARDS_PATTERNS = [

    (
        r'singapore\s+standards\s+on\s+auditing|\bssa[s]?\b|auditing\s+standards\s+applicable\s+in\s+singapore',
        "Singapore Standards on Auditing"
    ),

    (
        r'international\s+standards\s+on\s+auditing|\bisa[s]?\b',
        "International Standards on Auditing"
    ),

    (
        r'(us\s+generally\s+accepted\s+auditing\s+standards|\bgaas\b|auditing\s+standards\s+generally\s+accepted\s+in\s+the\s+united\s+states)',
        "US Generally Accepted Auditing Standards"
    )
]
