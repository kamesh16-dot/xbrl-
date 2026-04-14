# from django.core.management.base import BaseCommand
# from openpyxl import load_workbook
# from fintagapp.models import TaxonomyConcept

# EXCEL_PATH = "C:\\Users\\DELL\\Documents\\sg_files\\acra-taxonomy-2022-v1-0.xlsx"


# class Command(BaseCommand):
#     help = "Update TaxonomyConcept balance_type, period_type, is_abstract from Excel"

#     def handle(self, *args, **options):
#         wb = load_workbook(EXCEL_PATH, read_only=True)
#         sheet = wb["Elements"]

#         headers = [cell.value for cell in next(sheet.iter_rows(max_row=1))]
#         col_map = {h: i for i, h in enumerate(headers)}

#         updated = 0
#         skipped = 0

#         for row in sheet.iter_rows(min_row=2, values_only=True):
#             taxonomy_code = row[col_map["Element Name"]]
#             if not taxonomy_code:
#                 continue

#             try:
#                 concept = TaxonomyConcept.objects.get(
#                     taxonomy_code=taxonomy_code
#                 )
#             except TaxonomyConcept.DoesNotExist:
#                 skipped += 1
#                 continue

#             # Excel values
#             balance_type = row[col_map["Balance Type"]]
#             period_type = row[col_map["Period Type"]]
#             abstract_val = row[col_map["Abstract"]]

#             # Normalization
#             concept.balance_type = (
#                 balance_type.lower() if balance_type else None
#             )

#             if period_type:
#                 period_type = period_type.lower()
#                 if period_type in ("instant", "duration"):
#                     concept.period_type = period_type

#             concept.is_abstract = str(abstract_val).lower() in ("true", "yes", "1")

#             concept.save(update_fields=[
#                 "balance_type",
#                 "period_type",
#                 "is_abstract"
#             ])
#             updated += 1

#         self.stdout.write(
#             self.style.SUCCESS(
#                 f"Updated {updated} concepts, skipped {skipped} (not found)"
#             )
#         )


from django.core.management.base import BaseCommand
from openpyxl import load_workbook
from fintagapp.models import TaxonomyConcept

EXCEL_PATH = "C:\\Users\\DELL\\Documents\\sg_files\\acra-taxonomy-2022-v1-0.xlsx"


class Command(BaseCommand):
    help = (
        "Update TaxonomyConcept balance_type, period_type, "
        "is_abstract, substitution_group, is_nillable from Excel"
    )

    def handle(self, *args, **options):
        wb = load_workbook(EXCEL_PATH, read_only=True)
        sheet = wb["Elements"]

        headers = [cell.value for cell in next(sheet.iter_rows(max_row=1))]
        col_map = {h: i for i, h in enumerate(headers)}

        updated = 0
        skipped = 0

        for row in sheet.iter_rows(min_row=2, values_only=True):
            taxonomy_code = row[col_map.get("Element Name")]
            if not taxonomy_code:
                continue

            try:
                concept = TaxonomyConcept.objects.get(
                    taxonomy_code=taxonomy_code
                )
            except TaxonomyConcept.DoesNotExist:
                skipped += 1
                continue

            # Excel values
            balance_type = row[col_map.get("Balance Type")]
            period_type = row[col_map.get("Period Type")]
            abstract_val = row[col_map.get("Abstract")]
            substitution_group = row[col_map.get("Substitution Group")]
            nillable_val = row[col_map.get("Nillable")]

            # Normalize balance type
            concept.balance_type = (
                balance_type.lower() if balance_type else None
            )

            # Normalize period type
            if period_type:
                period_type = period_type.lower()
                if period_type in ("instant", "duration"):
                    concept.period_type = period_type

            # Normalize booleans
            concept.is_abstract = (
                str(abstract_val).strip().lower() in ("true", "yes", "1")
            )
            concept.is_nillable = (
                str(nillable_val).strip().lower() in ("true", "yes", "1")
            )

            # Substitution group
            concept.substitution_group = substitution_group

            concept.save(update_fields=[
                "balance_type",
                "period_type",
                "is_abstract",
                "substitution_group",
                "is_nillable",
            ])

            updated += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Updated {updated} concepts, skipped {skipped} (not found)"
            )
        )