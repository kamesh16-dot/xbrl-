FILING_FIELD_MAP = {
    "entity_name": "Entity name",
    "entity_identifier": "UEN",
    "current_period_start": "Current period start date",
    "current_period_end": "Current period end date",
    "filing_type": "Type of XBRL filing",
    "nature_fs": "Nature of financial statements",
    "accounting_standard": "Accounting standard used",
    "authorisation_date": "Date of authorisation for issue",
    "going_concern": "Going concern basis",
    "presentation_currency": "Presentation currency",
    "functional_currency": "Functional currency",
    "rounding_level": "Rounding level",
}


TEXT_TYPES = {
    "stringItemType",
    "textBlockItemType",
    "UENItemType",
    "XBRLFilingItemType",
    "CurrencyCodeItemType",
    "AccountingStandardsItemType",
    "NatureOfFinancialStatementsItemType"
}

BOOLEAN_TYPES = {
    "booleanItemType",
    "YesNoItemType",
}

DATE_TYPES = {
    "dateItemType",
}

NUMERIC_TYPES = {
    "monetaryItemType",
    "decimalItemType",
    "integerItemType",
    "sharesItemType",
}