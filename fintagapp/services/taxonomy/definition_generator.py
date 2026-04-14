from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom import minidom

from fintagapp.models import (
    Dimension,
    DimensionMember,
    Hypercube,
    HypercubeDimension,
    ConceptXBRLFormat,
)

DIM_NS = "http://xbrl.org/2005/xbrldt"


class DefinitionGenerator:

    def __init__(self, job):
        self.job = job

    def generate(self):
        root = Element("link:linkbase", {
            "xmlns:link": "http://www.xbrl.org/2003/linkbase",
            "xmlns:xlink": "http://www.w3.org/1999/xlink",
            "xmlns:xbrldt": DIM_NS,
        })

        allowed_concept_ids = set(
            ConceptXBRLFormat.objects
            .filter(xbrl_format=self.job.xbrl_format)
            .values_list("concept_id", flat=True)
        )

        hypercubes = Hypercube.objects.select_related(
            "role", "concept"
        ).prefetch_related(
            "hypercubedimension_set__dimension"
        ).all()

        for hc in hypercubes:
            if hc.concept_id in allowed_concept_ids:
                self._build_definition_link(root, hc, allowed_concept_ids)

        return self._pretty(root)

    def _build_definition_link(self, root, hypercube, allowed_concept_ids):
        dlink = SubElement(root, "link:definitionLink", {
            "xlink:type": "extended",
            "xlink:role": hypercube.role.role_uri,
        })

        loc_map = {}

        def add_loc(concept_code):
            if concept_code not in loc_map:
                label = f"loc_{concept_code.replace(':', '_')}"
                loc_map[concept_code] = label
                SubElement(dlink, "link:loc", {
                    "xlink:type": "locator",
                    "xlink:href": f"#{concept_code}",
                    "xlink:label": label,
                })
            return loc_map[concept_code]

        hc_code = f"{hypercube.concept.taxonomy_prefix}:{hypercube.concept.taxonomy_code}"
        hc_loc = add_loc(hc_code)

        dims = HypercubeDimension.objects.filter(
            hypercube=hypercube
        ).select_related("dimension")

        for hd in dims:
            dim = hd.dimension

            if dim.xbrl_format_id != self.job.xbrl_format_id:
                continue

            dim_loc = add_loc(dim.dimension_qname)

            SubElement(dlink, "link:definitionArc", {
                "xlink:type": "arc",
                "xlink:arcrole": f"{DIM_NS}/arcrole/hypercube-dimension",
                "xlink:from": hc_loc,
                "xlink:to": dim_loc,
                "order": "1.0",
            })

            members = DimensionMember.objects.filter(dimension=dim)

            for idx, mem in enumerate(members, start=1):
                mem_loc = add_loc(mem.member_qname)

                SubElement(dlink, "link:definitionArc", {
                    "xlink:type": "arc",
                    "xlink:arcrole": f"{DIM_NS}/arcrole/dimension-domain",
                    "xlink:from": dim_loc,
                    "xlink:to": mem_loc,
                    "order": f"{idx}.0",
                })

    def _pretty(self, el):
        return minidom.parseString(
            tostring(el, encoding="utf-8")
        ).toprettyxml(indent="  ", encoding="utf-8")