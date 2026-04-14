from django.core.management.base import BaseCommand
from fintagapp.models import (
    TaxonomyConcept,
    XBRLFormat,
    ConceptXBRLFormat,
)

import pandas as pd
from pathlib import Path


EXCEL_PATH = Path("/home/ubuntu/Downloads/acra-taxonomy-2022-v1-0.xlsx")


class Command(BaseCommand):
    help = "Load ConceptXBRLFormat mappings from ACRA taxonomy Excel"

    def handle(self, *args, **options):
        if not EXCEL_PATH.exists():
            self.stderr.write(f"❌ File not found: {EXCEL_PATH}")
            return

        xls = pd.ExcelFile(EXCEL_PATH)

        self.stdout.write(f"📘 Found sheets: {xls.sheet_names}")

        created_count = 0
        skipped_missing_concept = 0
        skipped_existing = 0

        for sheet_name in xls.sheet_names:
            self.stdout.write(f"\n➡ Processing sheet: {sheet_name}")

            # 1️⃣ Get or create XBRLFormat
            xbrl_format, _ = XBRLFormat.objects.get_or_create(
                code=sheet_name
            )

            df = pd.read_excel(xls, sheet_name=sheet_name)

            # 2️⃣ Identify concept column
            concept_col = None
            for col in df.columns:
                if col.lower() in {
                    "taxonomy_code",
                    "concept",
                    "element",
                    "element name",
                }:
                    concept_col = col
                    break

            if not concept_col:
                self.stderr.write(
                    f"⚠ No concept column found in sheet {sheet_name}, skipping"
                )
                continue

            # 3️⃣ Iterate concepts
            for raw_code in df[concept_col].dropna():
                taxonomy_code = str(raw_code).strip()

                try:
                    concept = TaxonomyConcept.objects.get(
                        taxonomy_code=taxonomy_code
                    )
                except TaxonomyConcept.DoesNotExist:
                    skipped_missing_concept += 1
                    continue

                obj, created = ConceptXBRLFormat.objects.get_or_create(
                    concept=concept,
                    xbrl_format=xbrl_format,
                )

                if created:
                    created_count += 1
                else:
                    skipped_existing += 1

        self.stdout.write("\n✅ DONE")
        self.stdout.write(f"✔ Created mappings: {created_count}")
        self.stdout.write(f"↩ Skipped existing: {skipped_existing}")
        self.stdout.write(f"❓ Missing concepts: {skipped_missing_concept}")