from django.core.management.base import BaseCommand
from openpyxl import load_workbook

from fintagapp.models import (
    XBRLFormat,
    TaxonomyConcept,
    XBRLValidationRule,
)

EXCEL_PATH = r"C:\Users\DELL\Documents\sg_files\acra-taxonomy-2022-v1-0.xlsx"

FORMAT_SHEETS = [
    "FSH-BFC",
    "FSH-INS",
    "Full XBRL",
    "SIM XBRL",
]


class Command(BaseCommand):
    help = "Import XBRL mandatory validation rules from ACRA taxonomy Excel"

    def handle(self, *args, **options):
        wb = load_workbook(EXCEL_PATH, read_only=True)

        total_created = 0
        total_skipped = 0
        skipped_rows = []

        for sheet_name in FORMAT_SHEETS:
            sheet = wb[sheet_name]

            headers = [c.value for c in next(sheet.iter_rows(max_row=1))]
            self.stdout.write(f"{sheet_name} headers → {headers}")

            col = {h: i for i, h in enumerate(headers) if h}

            xbrl_format, _ = XBRLFormat.objects.get_or_create(
                code=sheet_name,
                defaults={"name": sheet_name}
            )
            for row_idx, row in enumerate(
                sheet.iter_rows(min_row=2, values_only=True),
                start=2
            ):
                element_name = row[col["Element Name"]]

                mandatory_val = (
                    row[col["Mandatory Tags"]]
                    if "Mandatory Tags" in col else None
                )

                if not element_name:
                    total_skipped += 1
                    skipped_rows.append({
                        "sheet": sheet_name,
                        "row": row_idx,
                        "element_name": None,
                        "mandatory_tags": mandatory_val,
                        "reason": "Empty Element Name",
                    })
                    continue

                try:
                    concept = TaxonomyConcept.objects.get(
                        taxonomy_code=element_name
                    )
                except TaxonomyConcept.DoesNotExist:
                    total_skipped += 1
                    skipped_rows.append({
                        "sheet": sheet_name,
                        "row": row_idx,
                        "element_name": element_name,
                        "mandatory_tags": mandatory_val,
                        "reason": "TaxonomyConcept not found",
                    })
                    continue

                is_mandatory = (
                    str(mandatory_val).strip().upper() == "Y"
                )

                XBRLValidationRule.objects.update_or_create(
                    xbrl_format=xbrl_format,
                    taxonomy_concept=concept,
                    defaults={
                        "is_mandatory": is_mandatory,
                        "severity": "error" if is_mandatory else "warning",
                        "reference_text": (
                            row[col["Reference"]]
                            if "Reference" in col else None
                        ),
                    }
                )

                total_created += 1
        from openpyxl import Workbook

        if skipped_rows:
            out_wb = Workbook()
            ws = out_wb.active
            ws.title = "Skipped Rules"

            ws.append([
                "Sheet",
                "Row",
                "Element Name",
                "Mandatory Tags",
                "Reason",
            ])

            for r in skipped_rows:
                ws.append([
                    r["sheet"],
                    r["row"],
                    r["element_name"],
                    r["mandatory_tags"],
                    r["reason"],
                ])

            output_path = "skipped_xbrl_validation_rules.xlsx"
            out_wb.save(output_path)

            self.stdout.write(
                self.style.WARNING(
                    f"Skipped rows exported to {output_path}"
                )
            )


        self.stdout.write(
            self.style.SUCCESS(
                f"Import completed → Rules created/updated: {total_created}, Skipped: {total_skipped}"
            )
        )
