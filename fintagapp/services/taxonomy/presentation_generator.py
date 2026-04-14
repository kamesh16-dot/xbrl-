from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom import minidom
from fintagapp.models import PresentationNode, ConceptXBRLFormat, PresentationRole
from .utils import build_base_name


class PresentationGenerator:
    def __init__(self, job):
        self.job = job
        self.base_name = build_base_name(job)
        
        self.STANDARD_XBRL_ROLES = {
            'http://www.xbrl.org/2003/role/link',
            'http://www.xbrl.org/2003/role/label',
            'http://www.xbrl.org/2003/role/terseLabel',
            'http://www.xbrl.org/2003/role/verboseLabel',
            'http://www.xbrl.org/2003/role/totalLabel',
            'http://www.xbrl.org/2003/role/periodStartLabel',
            'http://www.xbrl.org/2003/role/periodEndLabel',
        }

        self.TAXONOMY_SCHEMAS = {
            'sg-fsh-bfc': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-fsh-bfc/sg-fsh-bfc_2020-01-01.xsd',
            'sg-fsh-ins': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-fsh-ins/sg-fsh-ins_2020-01-01.xsd',
            'sg-sfrs': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-sfrs/sg-sfrs_2020-01-01.xsd',
            'sg-sim': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-sim/sg-sim_2020-01-01.xsd',
            'sg-as': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-as/sg-as_2020-01-01.xsd',
            'sg-se': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-se/sg-se_2020-01-01.xsd',
        }

        self.CONCEPT_SCHEMAS = {
            'sg-fsh-bfc': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-fsh-bfc/sg-fsh-bfc_2020-01-01.xsd',
            'sg_fsh_bfc': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-fsh-bfc/sg-fsh-bfc_2020-01-01.xsd',
            'sg-fsh-ins': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-fsh-ins/sg-fsh-ins_2020-01-01.xsd',
            'sg_fsh_ins': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-fsh-ins/sg-fsh-ins_2020-01-01.xsd',
            'sg-sfrs': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-sfrs/sg-sfrs_2020-01-01.xsd',
            'sg_sfrs': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-sfrs/sg-sfrs_2020-01-01.xsd',
            'sg-sim': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-sim/sg-sim_2020-01-01.xsd',
            'sg_sim': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-sim/sg-sim_2020-01-01.xsd',
        }

    def generate(self):
        root = Element("link:linkbase", {
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
            "xmlns:link": "http://www.xbrl.org/2003/linkbase",
            "xmlns:xlink": "http://www.w3.org/1999/xlink",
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

        role_ids = (
            PresentationNode.objects
            .filter(concept_id__in=allowed)
            .values_list("role_id", flat=True)
            .distinct()
        )
        roles = PresentationRole.objects.filter(id__in=role_ids)

        emitted_roles = set()
        
        for role in roles:
            uri = role.role_uri
            
            if uri in self.STANDARD_XBRL_ROLES:
                continue
            
            if uri in emitted_roles:
                continue

            role_href = self._get_role_href(role)
            
            if role_href:
                SubElement(root, "link:roleRef", {
                    "xlink:type": "simple",
                    "roleURI": uri,
                    "xlink:href": role_href,
                })
                emitted_roles.add(uri)
        for role in roles:
            link = SubElement(root, "link:presentationLink", {
                "xlink:type": "extended",
                "xlink:role": role.role_uri,
            })

            nodes = (
                PresentationNode.objects
                .filter(role=role, concept_id__in=allowed)
                .select_related("concept", "parent__concept")
                .order_by("order")
            )

            loc_map = {}
            for node in nodes:
                if node.concept_id not in loc_map:
                    concept_href = self._get_concept_href(node.concept)
                    label = f"loc_{node.concept.taxonomy_code}"
                    
                    SubElement(link, "link:loc", {
                        "xlink:type": "locator",
                        "xlink:href": concept_href,
                        "xlink:label": label,
                    })
                    loc_map[node.concept_id] = label

            for node in nodes:
                if not node.parent or node.parent.concept_id not in loc_map:
                    continue

                arc_attrs = {
                    "xlink:type": "arc",
                    "xlink:arcrole": "http://www.xbrl.org/2003/arcrole/parent-child",
                    "xlink:from": loc_map[node.parent.concept_id],
                    "xlink:to": loc_map[node.concept_id],
                    "order": f"{float(node.order):.1f}",
                }
                if node.preferred_label and node.preferred_label in self.STANDARD_XBRL_ROLES:
                    arc_attrs["preferredLabel"] = node.preferred_label

                SubElement(link, "link:presentationArc", arc_attrs)

        return self._pretty(root)

    def _get_role_href(self, role):
        uri = role.role_uri
    
        if hasattr(role, 'schema_location') and role.schema_location:
            return role.schema_location
        
        for taxonomy_key, schema_url in self.TAXONOMY_SCHEMAS.items():
            if f'/{taxonomy_key}/' in uri:
                if '/role/' in uri:
                    role_name = uri.split('/role/')[-1]
                    return f"{schema_url}#role_{role_name}"
        return None

    def _get_concept_href(self, concept):
        prefix = concept.taxonomy_prefix
        
        normalized_prefix = prefix.replace('_', '-')
        
        if normalized_prefix in self.CONCEPT_SCHEMAS:
            schema_url = self.CONCEPT_SCHEMAS[normalized_prefix]
            return f"{schema_url}#{concept.taxonomy_code}"
        
        if prefix in self.CONCEPT_SCHEMAS:
            schema_url = self.CONCEPT_SCHEMAS[prefix]
            return f"{schema_url}#{concept.taxonomy_code}"
        
        return f"{self.base_name}.xsd#{concept.taxonomy_code}"

    def _pretty(self, el):
        return minidom.parseString(
            tostring(el, encoding="utf-8")
        ).toprettyxml(indent="  ", encoding="utf-8")