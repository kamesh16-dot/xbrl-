import os
import xml.etree.ElementTree as ET

from django.core.management.base import BaseCommand
from django.db import transaction

from fintagapp.models import (
    TaxonomyConcept,
    CalculationRole,
    CalculationArc,
    CalculationType,
)

NS = {
    "link": "http://www.xbrl.org/2003/linkbase",
    "xlink": "http://www.w3.org/1999/xlink",
}


class Command(BaseCommand):
    help = "Load XBRL calculation linkbases (_cal.xml) from type-based folders"

    def add_arguments(self, parser):
        parser.add_argument(
            "--path",
            required=True,
            help="Path to Taxonomy2022 (e.g. /home/ubuntu/Downloads/Taxonomy_acra/Taxonomy2022)",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        base_path = options["path"]
        fr_root = os.path.join(base_path, "fr")

        if not os.path.isdir(fr_root):
            self.stderr.write(f"❌ fr directory not found: {fr_root}")
            return

        for type_code in os.listdir(fr_root):
            type_path = os.path.join(fr_root, type_code)

            if not os.path.isdir(type_path):
                continue

            self.stdout.write(f"\n📂 Processing type: {type_code}")

            calc_type, _ = CalculationType.objects.get_or_create(
                code=type_code,
                defaults={"name": type_code.upper()},
            )

            for file in os.listdir(type_path):
                if not file.lower().endswith("_cal.xml"):
                    continue

                file_path = os.path.join(type_path, file)
                self.stdout.write(f"  📄 {file}")

                tree = ET.parse(file_path)
                root = tree.getroot()

                for calc_link in root.findall("link:calculationLink", NS):
                    role_uri = calc_link.attrib.get(
                        "{http://www.w3.org/1999/xlink}role"
                    )

                    role, _ = CalculationRole.objects.get_or_create(
                        role_uri=role_uri,
                        calc_type=calc_type,
                    )

                    for arc in calc_link.findall("link:calculationArc", NS):
                        parent_qname = arc.attrib.get(
                            "{http://www.w3.org/1999/xlink}from"
                        )
                        child_qname = arc.attrib.get(
                            "{http://www.w3.org/1999/xlink}to"
                        )

                        weight = arc.attrib.get("weight", "1")
                        order = arc.attrib.get("order", "0")

                        parent_code = parent_qname.split(":")[-1]
                        child_code = child_qname.split(":")[-1]

                        try:
                            parent_concept = TaxonomyConcept.objects.get(
                                taxonomy_code=parent_code
                            )
                            child_concept = TaxonomyConcept.objects.get(
                                taxonomy_code=child_code
                            )
                        except TaxonomyConcept.DoesNotExist:
                            self.stderr.write(
                                f"    ⚠ Missing concept: {parent_code} or {child_code}"
                            )
                            continue

                        CalculationArc.objects.update_or_create(
                            role=role,
                            parent_concept=parent_concept,
                            child_concept=child_concept,
                            defaults={
                                "weight": weight,
                                "order": order,
                            },
                        )

        self.stdout.write(
            self.style.SUCCESS("\n✅ All calculation linkbases loaded successfully")
        )