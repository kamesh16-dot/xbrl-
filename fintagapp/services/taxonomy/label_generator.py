from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom import minidom

from fintagapp.models import TaxonomyLabel, ConceptXBRLFormat
from .utils import build_base_name


class LabelGenerator:

    def __init__(self, job):
        self.job = job
        self.base_name = build_base_name(job)

    def generate(self):
        root = Element("link:linkbase", {
            "xmlns:link": "http://www.xbrl.org/2003/linkbase",
            "xmlns:xlink": "http://www.w3.org/1999/xlink",
        })

        label_link = SubElement(root, "link:labelLink", {
            "xlink:type": "extended",
            "xlink:role": "http://www.xbrl.org/2003/role/link",
        })

        concept_ids = list(
            ConceptXBRLFormat.objects
            .filter(xbrl_format=self.job.xbrl_format)
            .values_list("concept_id", flat=True)
        )

        labels = (
            TaxonomyLabel.objects
            .select_related("concept")
            .filter(concept_id__in=concept_ids)
            .order_by("concept__taxonomy_code", "role", "language")
        )

        locators_created = set()
        label_counter = 0

        for lbl in labels:
            code = lbl.concept.taxonomy_code
            loc_label = f"loc_{code}"

            if code not in locators_created:
                SubElement(label_link, "link:loc", {
                    "xlink:type": "locator",
                    "xlink:href": f"{self.base_name}.xsd#{code}",
                    "xlink:label": loc_label,
                })
                locators_created.add(code)

            label_counter += 1
            res_label = f"lab_{label_counter}"

            label_el = SubElement(label_link, "link:label", {
                "xlink:type": "resource",
                "xlink:label": res_label,
                "xlink:role": lbl.role,
                "xml:lang": lbl.language or "en",
            })
            label_el.text = lbl.label

            SubElement(label_link, "link:labelArc", {
                "xlink:type": "arc",
                "xlink:arcrole": "http://www.xbrl.org/2003/arcrole/concept-label",
                "xlink:from": loc_label,
                "xlink:to": res_label,
            })

        return self._pretty(root)

    def _pretty(self, el):
        return minidom.parseString(
            tostring(el, encoding="utf-8")
        ).toprettyxml(indent="  ", encoding="utf-8")