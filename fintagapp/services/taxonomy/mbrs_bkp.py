from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom import minidom

from fintagapp.models import (
    Context, ContextDimension,
    XBRLFact,
    Unit, SourceDocument,
    TaxonomyConcept,
)
from .utils import build_base_name


class InstanceGenerator:

    def __init__(self, job):
        self.job = job
        self.base_name = build_base_name(job)

    def _get_xhtml_text(self):
        """Load XHTML/RTF source document as plain text"""
        doc = SourceDocument.objects.filter(
            job=self.job,
            document_type="XHTML",
            status="converted"
        ).first()
        
        if not doc:
            return None

        try:
            with open(doc.file_path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()
        except Exception as e:
            print(f"⚠️  Could not read XHTML: {e}")
            return None

    def _get_all_taxonomy_namespaces(self):
        """
        Get ALL possible taxonomy namespaces.
        Returns comprehensive namespace map.
        """
        return {
            # Custom/ACRA
            'acra': f"http://www.{self.base_name}.com/{self.base_name}",
            
            # BizFinx Singapore taxonomies
            'sg-as': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-as',
            'sg-sfrs': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-sfrs',
            'sg-fsh-bfc': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-fsh-bfc',
            'sg-fsh-ins': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-fsh-ins',
            'sg-sim': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-sim',
            'sg-cor': 'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-cor',
            
            # IFRS
            'ifrs-full': 'http://xbrl.ifrs.org/taxonomy/2020-03-16/ifrs-full',
            
            # Common extensions
            'ixt': 'http://www.xbrl.org/inlineXBRL/transformation/2015-02-26',
            'ixt-sec': 'http://www.sec.gov/inlineXBRL/transformation/2015-08-31',
        }

    def generate(self):
        # ✅ Base XBRL namespaces (always needed)
        nsmap = {
            "xbrli": "http://www.xbrl.org/2003/instance",
            "xlink": "http://www.w3.org/1999/xlink",
            "link": "http://www.xbrl.org/2003/linkbase",
            "xbrldi": "http://xbrl.org/2006/xbrldi",
            "iso4217": "http://www.xbrl.org/2003/iso4217",
        }
        
        # ✅ Add ALL taxonomy namespaces (to prevent unbound prefix errors)
        taxonomy_namespaces = self._get_all_taxonomy_namespaces()
        nsmap.update(taxonomy_namespaces)

        # ✅ Create root with all namespaces
        root = Element("xbrli:xbrl")
        for prefix, uri in nsmap.items():
            root.set(f"xmlns:{prefix}", uri)

        # ✅ Primary schemaRef (BizFinx entry point)
        SubElement(
            root,
            "link:schemaRef",
            {
                "xlink:type": "simple",
                "xlink:href":
                    "http://www.bizfinx.gov.sg/taxonomy/2020-01-01/"
                    "sg-sfrs-ent_2020-01-01.xsd",
                "xlink:role": "http://www.xbrl.org/2003/role/link",
            }
        )

        # ✅ Custom schema
        SubElement(
            root,
            "link:schemaRef",
            {
                "xlink:type": "simple",
                "xlink:href": f"{self.base_name}.xsd"
            }
        )

        # ✅ Contexts
        contexts = Context.objects.filter(job=self.job).order_by('id')
        
        for ctx in contexts:
            c = SubElement(root, "xbrli:context", {"id": ctx.context_code})

            entity = SubElement(c, "xbrli:entity")
            identifier = SubElement(
                entity,
                "xbrli:identifier",
                {"scheme": "http://www.acra.gov.sg/entityID"}
            )
            identifier.text = ctx.entity_identifier

            # Dimensions (if any)
            dims = ContextDimension.objects.filter(context=ctx)
            if dims.exists():
                segment = SubElement(entity, "xbrli:segment")
                for d in dims:
                    em = SubElement(
                        segment,
                        "xbrldi:explicitMember",
                        {"dimension": d.dimension.dimension_qname}
                    )
                    em.text = d.member.member_qname

            # Period
            period = SubElement(c, "xbrli:period")
            if ctx.period_type == "instant":
                instant = SubElement(period, "xbrli:instant")
                instant.text = ctx.instant_date.isoformat()
            else:
                start = SubElement(period, "xbrli:startDate")
                start.text = ctx.start_date.isoformat()
                end = SubElement(period, "xbrli:endDate")
                end.text = ctx.end_date.isoformat()

        # ✅ Units
        units = Unit.objects.all()
        for unit in units:
            u = SubElement(root, "xbrli:unit", {"id": unit.unit_code})
            m = SubElement(u, "xbrli:measure")
            m.text = unit.unit_qname

        # ✅ Facts (ordered for readability)
        facts = (
            XBRLFact.objects
            .filter(job=self.job)
            .select_related('taxonomy_concept', 'context', 'unit')
            .order_by('context__context_code', 'taxonomy_concept__taxonomy_code')
        )

        for fact in facts:
            concept = fact.taxonomy_concept
            
            # ✅ Build QName with prefix
            prefix = concept.taxonomy_prefix or 'acra'
            code = concept.taxonomy_code
            qname = f"{prefix}:{code}"

            attrs = {"contextRef": fact.context.context_code}

            # Unit reference (for numeric facts)
            if fact.unit:
                attrs["unitRef"] = fact.unit.unit_code

            # Decimals (for numeric facts)
            if fact.value_numeric is not None:
                if fact.decimals is not None:
                    attrs["decimals"] = str(fact.decimals)
                else:
                    attrs["decimals"] = "INF"

            # ✅ Create fact element
            fact_element = SubElement(root, qname, attrs)

            # ✅ Set value
            if fact.value_numeric is not None:
                fact_element.text = str(fact.value_numeric)
            elif fact.value_text:
                fact_element.text = fact.value_text

        # ✅ Text block (XHTML disclosure) - if exists
        xhtml_text = self._get_xhtml_text()
        if xhtml_text:
            first_context = contexts.first()
            if first_context:
                tb = SubElement(
                    root,
                    "sg-as:DisclosureOfCompleteSetOfFinancialStatementsTextBlock",
                    {"contextRef": first_context.context_code}
                )
                tb.text = xhtml_text

        return self._pretty(root)

    def _pretty(self, el):
        """Pretty print XML with proper encoding"""
        try:
            rough_string = tostring(el, encoding="utf-8")
            reparsed = minidom.parseString(rough_string)
            return reparsed.toprettyxml(indent="  ", encoding="utf-8")
        except Exception as e:
            print(f"⚠️  Pretty print failed: {e}")
            return tostring(el, encoding="utf-8")