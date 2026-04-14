
from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom import minidom

from fintagapp.models import CalculationRole, ConceptXBRLFormat, PresentationRole
from .utils import build_base_name


class CalculationGenerator:
    
    STANDARD_XBRL_ROLES = {
        'http://www.xbrl.org/2003/role/link',
        'http://www.xbrl.org/2003/role/label',
        'http://www.xbrl.org/2003/role/terseLabel',
        'http://www.xbrl.org/2003/role/verboseLabel',
        'http://www.xbrl.org/2003/role/totalLabel',
        'http://www.xbrl.org/2003/role/periodStartLabel',
        'http://www.xbrl.org/2003/role/periodEndLabel',
    }

    def __init__(self, job):
        self.job = job
        self.base_name = build_base_name(job)
        self.role_schema_map = {}
        for pr in PresentationRole.objects.exclude(schema_location=''):
            self.role_schema_map[pr.role_uri] = pr.schema_location

    def generate(self):
        root = Element("link:linkbase", {
            "xmlns:link": "http://www.xbrl.org/2003/linkbase",
            "xmlns:xlink": "http://www.w3.org/1999/xlink",
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
            "xsi:schemaLocation":
                "http://www.xbrl.org/2003/linkbase "
                "http://www.xbrl.org/2003/xbrl-linkbase-2003-12-31.xsd",
        })

        allowed = set(
            ConceptXBRLFormat.objects
            .filter(xbrl_format=self.job.xbrl_format)
            .values_list("concept_id", flat=True)
        )
        if not allowed:
            return self._pretty(root)

        roles_with_arcs = []
        for role in CalculationRole.objects.prefetch_related(
            "arcs__parent_concept", "arcs__child_concept",
        ):
            valid = [
                a for a in role.arcs.all()
                if (a.parent_concept_id in allowed and
                    a.child_concept_id in allowed and
                    not a.parent_concept.is_abstract and
                    not a.child_concept.is_abstract)
            ]
            if valid:
                roles_with_arcs.append((role, valid))

        emitted = set()
        for role, _ in roles_with_arcs:
            uri = role.role_uri
            
            if uri in self.STANDARD_XBRL_ROLES:
                continue
            
            if uri in emitted:
                continue

            schema_location = self.role_schema_map.get(uri)
            
            if schema_location:
                SubElement(root, "link:roleRef", {
                    "xlink:type": "simple",
                    "roleURI": uri,
                    "xlink:href": schema_location,
                })
                emitted.add(uri)

        for role, valid_arcs in roles_with_arcs:
            calc_link = SubElement(root, "link:calculationLink", {
                "xlink:type": "extended",
                "xlink:role": role.role_uri,
            })
            
            loc_map = {}
            for arc in valid_arcs:
                for concept in [arc.parent_concept, arc.child_concept]:
                    label_name = f"loc_{concept.taxonomy_code}"
                    
                    if label_name not in loc_map:
                        loc_map[label_name] = True
                        concept_href = self._get_concept_href(concept)
                        
                        SubElement(calc_link, "link:loc", {
                            "xlink:type": "locator",
                            "xlink:href": concept_href,
                            "xlink:label": label_name,
                        })

                SubElement(calc_link, "link:calculationArc", {
                    "xlink:type": "arc",
                    "xlink:arcrole": "http://www.xbrl.org/2003/arcrole/summation-item",
                    "xlink:from": f"loc_{arc.parent_concept.taxonomy_code}",
                    "xlink:to": f"loc_{arc.child_concept.taxonomy_code}",
                    "weight": str(arc.weight),
                    "order": f"{float(arc.order):.1f}",
                })

        return self._pretty(root)

    def _get_concept_href(self, concept):
        if hasattr(concept, 'schema_location') and concept.schema_location:
            return f"{concept.schema_location}#{concept.taxonomy_code}"

        return f"{self.base_name}.xsd#{concept.taxonomy_code}"

    @staticmethod
    def _pretty(el):
        return minidom.parseString(
            tostring(el, encoding="utf-8")
        ).toprettyxml(indent="  ", encoding="utf-8")