# from fintagapp.models import XBRLFormat, XBRLTabsByFormat

# DATA = {
#     "FSH-BFC": [
#         "Filing information",
#         "Statement by directors",
#         "Independent auditors’ report",
#         "Financial statements highlights - Statement of financial position",
#         "Financial statements highlights – Income statement",
#         "Financial statements highlights – Statement of cash flows",
#         "Axis – Consolidated and separate financial statements",
#     ],

#     "FSH-INS": [
#         "Filing information",
#         "Statement by directors",
#         "Independent auditors’ report",
#         "Financial statements highlights – Statement of financial position",
#         "Financial statements highlights – Income statement",
#         "Financial statements highlights – Statement of cash flows",
#         "Axis – Consolidated and separate financial statements",
#     ],

#     "Full XBRL": [
#         "Filing information",
#         "Full set of financial statements",
#         "Statement by directors",
#         "Independent auditors’ report",
#         "Statement of financial position, current and non-current",
#         "Statement of financial position, order of liquidity",
#         "Income statement, by nature of expense",
#         "Statement of cash flows",
#         "Note – Trade and other receivables",
#         "Note – Property, plant and equipment",
#         "Note – Intangible assets (excluding goodwill)",
#         "Note – Right-of-use assets",
#         "Note – Trade and other payables",
#         "Note – Loans and borrowings",
#         "Note – Revenue",
#         "Note – Selected income(expense)",
#         "Note – Related party",
#     ],

#     "SIM XBRL": [
#         "Filing information",
#         "Statement by directors",
#         "Independent auditors’ report",
#         "Statement of financial position, current and non-current",
#         "Statement of financial position, order of liquidity",
#         "Income statement, by nature of expense",
#         "Note – Trade and other receivables",
#         "Note – Trade and other payables",
#         "Note - Revenue",
#     ],
# }


# def run():
#     for format_name, labels in DATA.items():
#         xbrl_format = XBRLFormat.objects.get(name=format_name)

#         for label in labels:
#             XBRLTabsByFormat.objects.get_or_create(
#                 xbrl_format=xbrl_format,
#                 label=label,
#             )

#         print(f"Loaded tabs for {format_name}")


from fintagapp.models import XBRLFormat, XBRLTabsByFormat

DATA = {
    "FSH-BFC": [
        ("10000000", "Filing information"),
        ("12000000", "Statement by directors"),
        ("13000000", "Independent auditors’ report"),
        ("21000000", "Financial statements highlights - Statement of financial position"),
        ("22100000", "Financial statements highlights – Income statement"),
        ("23100000", "Financial statements highlights – Statement of cash flows"),
        ("90050000", "Axis – Consolidated and separate financial statements"),
    ],

    "FSH-INS": [
        ("10000000", "Filing information"),
        ("12000000", "Statement by directors"),
        ("13000000", "Independent auditors’ report"),
        ("21000000", "Financial statements highlights – Statement of financial position"),
        ("22100000", "Financial statements highlights – Income statement"),
        ("23100000", "Financial statements highlights – Statement of cash flows"),
        ("90050000", "Axis – Consolidated and separate financial statements"),
    ],

    "Full XBRL": [
        ("10000000", "Filing information"),
        ("11000000", "Full set of financial statements"),
        ("12000000", "Statement by directors"),
        ("13000000", "Independent auditors’ report"),
        ("21100000", "Statement of financial position, current and non-current"),
        ("21200000", "Statement of financial position, order of liquidity"),
        ("22000000", "Income statement, by nature of expense"),
        ("23000000", "Statement of cash flows"),
        ("31000000", "Note – Trade and other receivables"),
        ("32000000", "Note – Property, plant and equipment"),
        ("33000000", "Note – Intangible assets (excluding goodwill)"),
        ("34000000", "Note – Right-of-use assets"),
        ("35000000", "Note – Trade and other payables"),
        ("36000000", "Note – Loans and borrowings"),
        ("37000000", "Note – Revenue"),
        ("38000000", "Note – Selected income(expense)"),
        ("39000000", "Note – Related party"),
    ],

    "SIM XBRL": [
        ("10000000", "Filing information"),
        ("12000000", "Statement by directors"),
        ("13000000", "Independent auditors’ report"),
        ("21100000", "Statement of financial position, current and non-current"),
        ("21200000", "Statement of financial position, order of liquidity"),
        ("22000000", "Income statement, by nature of expense"),
        ("31000000", "Note – Trade and other receivables"),
        ("35000000", "Note – Trade and other payables"),
        ("37000000", "Note - Revenue"),
    ],
}


def run():
    for format_name, tabs in DATA.items():
        xbrl_format = XBRLFormat.objects.get(name=format_name)

        for order, (code, label) in enumerate(tabs, start=1):
            updated = XBRLTabsByFormat.objects.filter(
                xbrl_format=xbrl_format,
                label=label,
            ).update(
                code=code,
                display_order=order,
            )

            if updated == 0:
                print(f"⚠️ Missing tab: {format_name} → {label}")

        print(f"✅ Updated tabs for {format_name}")