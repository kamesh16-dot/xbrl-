import os
import glob
import xml.etree.ElementTree as ET

from django.core.management.base import BaseCommand
from fintagapp.models import (
    TaxonomyConcept,
    PresentationRole,
    Hypercube,
    HypercubeDimension,
    Dimension,
    CalculationType,
)

NS = {
    "link": "http://www.xbrl.org/2003/linkbase",
    "xlink": "http://www.w3.org/1999/xlink",
}

HYPERCUBE_ARC = "http://xbrl.org/int/dim/arcrole/hypercube-dimension"


class Command(BaseCommand):
    help = "Load hypercubes and hypercube-dimension mappings from ACRA taxonomy"

    def add_arguments(self, parser):
        parser.add_argument(
            "--path",
            required=True,
            help="Root path of ACRA taxonomy (Taxonomy2022)"
        )

    def handle(self, *args, **opts):
        root_path = opts["path"]

        def_files = glob.glob(
            os.path.join(root_path, "**", "*_def.xml"),
            recursive=True
        )

        if not def_files:
            self.stdout.write(self.style.WARNING("⚠ No _def.xml files found"))
            return

        for def_file in def_files:
            self.stdout.write(f"\n📄 Processing {def_file}")
            self._process_def_file(def_file)

        self.stdout.write(self.style.SUCCESS("\n✅ Hypercubes loaded successfully"))

    def _process_def_file(self, filepath):
        self.stdout.write(f"  📄 {os.path.basename(filepath)}")

        tree = ET.parse(filepath)
        root = tree.getroot()

        for dlink in root.findall("link:definitionLink", NS):
            role_uri = dlink.attrib.get("{http://www.w3.org/1999/xlink}role")

            role, _ = PresentationRole.objects.get_or_create(
                role_uri=role_uri
            )

            locators = {}
            for loc in dlink.findall("link:loc", NS):
                label = loc.attrib.get("{http://www.w3.org/1999/xlink}label")
                href = loc.attrib.get("{http://www.w3.org/1999/xlink}href").lstrip("#")
                locators[label] = href

            for arc in dlink.findall("link:definitionArc", NS):
                if arc.attrib.get("{http://www.w3.org/1999/xlink}arcrole") != HYPERCUBE_ARC:
                    continue

                frm = locators.get(arc.attrib.get("{http://www.w3.org/1999/xlink}from"))
                to = locators.get(arc.attrib.get("{http://www.w3.org/1999/xlink}to"))

                if not frm or not to:
                    continue

                prefix, local = self.parse_xlink_href(frm)

                if not prefix:
                    self.stdout.write(f"    ⚠ Invalid hypercube href: {frm}")
                    continue

                hc_concept = TaxonomyConcept.objects.filter(
                    taxonomy_code=local
                ).first()

                if not hc_concept:
                    self.stdout.write(f"    ⚠ Missing hypercube concept: {prefix}:{local}")
                    continue
                # --- FIX DIMENSION LOOKUP ---
                d_prefix, d_local = self.parse_xlink_href(to)

                if not d_prefix:
                    self.stdout.write(f"    ⚠ Invalid dimension href: {to}")
                    continue

                dim_concept = TaxonomyConcept.objects.filter(
                    taxonomy_code=d_local
                ).first()

                if not dim_concept:
                    self.stdout.write(f"    ⚠ Missing dimension concept: {d_prefix}:{d_local}")
                    continue

                dim, _ = Dimension.objects.get_or_create(
                    dimension_qname=f"{d_prefix}:{d_local}",
                    defaults={
                        "dimension_name": d_local,
                        "xbrl_format": None,
                    }
                )

                if not hc_concept or not dim:
                    continue

                hc, _ = Hypercube.objects.get_or_create(
                    role=role,
                    concept=hc_concept
                )

                HypercubeDimension.objects.get_or_create(
                    hypercube=hc,
                    dimension=dim
                )

    def _get_concept(self, qname):
        if ":" not in qname:
            return None
        prefix, code = qname.split(":", 1)
        return TaxonomyConcept.objects.filter(
            taxonomy_prefix=prefix,
            taxonomy_code=code
        ).first()

    def _get_dimension(self, qname):
        if ":" not in qname:
            return None

        prefix, code = qname.split(":", 1)

        concept = TaxonomyConcept.objects.filter(
            taxonomy_prefix=prefix,
            taxonomy_code=code
        ).first()

        if not concept:
            return None

        dim, _ = Dimension.objects.get_or_create(
            dimension_qname=qname,
            defaults={
                "dimension_name": code,
                "xbrl_format": None,
            }
        )

        return dim
    
    def parse_xlink_href(self, href):
        """
        ../../elts/sg-as-cor_2020-01-01.xsd#sg-as_StatementOfFinancialPositionTable
        → ("sg-as", "StatementOfFinancialPositionTable")
        """
        if "#" not in href:
            return None, None

        fragment = href.split("#", 1)[1]

        if "_" not in fragment:
            return None, None

        prefix, local = fragment.split("_", 1)
        return prefix, local