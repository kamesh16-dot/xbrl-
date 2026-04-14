from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom import minidom
import re

from fintagapp.models import XBRLTabsByFormat, TaxonomyConcept
from .utils import (
    build_base_name, slugify_role_id,
    is_external_role, get_local_role_id,
)


def normalize_ncname(name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_]", "", name)
    if name and name[0].isdigit():
        name = f"N{name}"
    return name


class SchemaGenerator:
    def __init__(self, job):
        self.job = job
        self.base_name = build_base_name(job)

    def generate(self):
        target_ns = f"http://www.{self.base_name}.com/{self.base_name}"

        root = Element("xsd:schema", {
            "xmlns:xsd": "http://www.w3.org/2001/XMLSchema",
            "xmlns:link": "http://www.xbrl.org/2003/linkbase",
            "xmlns:xlink": "http://www.w3.org/1999/xlink",
            "xmlns:xbrli": "http://www.xbrl.org/2003/instance",
            "xmlns:xbrldt": "http://xbrl.org/2005/xbrldt",
            "xmlns:xbrldi": "http://xbrl.org/2006/xbrldi",
            "xmlns:num": "http://www.xbrl.org/dtr/type/numeric",
            "xmlns:nonnum": "http://www.xbrl.org/dtr/type/non-numeric",
            "xmlns:iso4217": "http://www.xbrl.org/2003/iso4217",
            "xmlns:acra": target_ns,
            "targetNamespace": target_ns,
            "elementFormDefault": "qualified",
            "attributeFormDefault": "unqualified",
        })

        annotation = SubElement(root, "xsd:annotation")
        appinfo = SubElement(annotation, "xsd:appinfo")

        for suffix, role in [
            ("_pre.xml", "presentationLinkbaseRef"),
            ("_cal.xml", "calculationLinkbaseRef"),
            ("_def.xml", "definitionLinkbaseRef"),
            ("_lab.xml", "labelLinkbaseRef"),
        ]:
            SubElement(appinfo, "link:linkbaseRef", {
                "xlink:type": "simple",
                "xlink:href": f"{self.base_name}{suffix}",
                "xlink:role": f"http://www.xbrl.org/2003/role/{role}",
                "xlink:arcrole": "http://www.w3.org/1999/xlink/properties/linkbase",
            })

        # Standard imports
        for ns, loc in [
            ("http://www.xbrl.org/2003/instance",
             "https://www.xbrl.org/2003/xbrl-instance-2003-12-31.xsd"),
            ("http://xbrl.org/2005/xbrldt",
             "https://www.xbrl.org/2005/xbrldt-2005.xsd"),
            ("http://www.xbrl.org/dtr/type/numeric",
             "https://www.xbrl.org/dtr/type/numeric-2009-12-16.xsd"),
            ("http://www.xbrl.org/dtr/type/non-numeric",
             "https://www.xbrl.org/dtr/type/nonNumeric-2009-12-16.xsd"),
            ("http://www.xbrl.org/2003/iso4217", "https://www.xbrl.org/2003/iso4217-2003-05-16.xsd"),
        ]:
            SubElement(root, "xsd:import", {
                "namespace": ns, "schemaLocation": loc,
            })

        used_ids = set()

        tabs = XBRLTabsByFormat.objects.filter(
            xbrl_format=self.job.xbrl_format
        ).order_by("display_order")

        for tab in tabs:
            role_id = tab.slug or slugify_role_id(tab.label)
            role_uri = f"{target_ns}/role/{role_id}"
            role_id_attr = f"role_{role_id}"

            if role_id_attr in used_ids:
                continue
            used_ids.add(role_id_attr)

            role_el = SubElement(appinfo, "link:roleType", {
                "id": role_id_attr,
                "roleURI": role_uri,
            })
            SubElement(role_el, "link:definition").text = f"[{tab.code}] {tab.label}"
            for used in ("link:presentationLink", "link:calculationLink",
                         "link:definitionLink", "link:labelLink"):
                SubElement(role_el, "link:usedOn").text = used

        concepts = TaxonomyConcept.objects.filter(
            conceptxbrlformat__xbrl_format=self.job.xbrl_format
        ).distinct()

        for concept in concepts:
            cname = normalize_ncname(concept.taxonomy_code)
            if cname in used_ids:
                cname = f"elem_{cname}"
            used_ids.add(cname)

            attrs = {
                "name": concept.taxonomy_code,
                "id": cname,
                "substitutionGroup": "xbrli:item",
                "nillable": "true",
            }
            if concept.period_type:
                attrs["xbrli:periodType"] = concept.period_type

            dt = (concept.data_type or "").lower()
            if "monetary" in dt:
                attrs["type"] = "xbrli:monetaryItemType"
            elif "percent" in dt:
                attrs["type"] = "num:percentItemType"
            elif "decimal" in dt or "numeric" in dt:
                attrs["type"] = "num:decimalItemType"
            else:
                attrs["type"] = "nonnum:textBlockItemType"

            SubElement(root, "xsd:element", attrs)

        return minidom.parseString(
            tostring(root, encoding="utf-8")
        ).toprettyxml(indent="  ", encoding="utf-8")