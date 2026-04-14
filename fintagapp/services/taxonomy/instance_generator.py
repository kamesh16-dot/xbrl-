from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom import minidom

from fintagapp.models import (
    Context, ContextDimension,
    XBRLFact,
    Unit, SourceDocument,
    TaxonomyConcept,
    XBRLFootnote
)
from .utils import build_base_name
from .rtf_helper import html_to_rtf_ascii


class InstanceGenerator:

    def __init__(self, job):
        self.job = job
        self.base_name = build_base_name(job)

    def _get_xhtml_text(self):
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
        return {
            'acra':      f"http://www.{self.base_name}.com/{self.base_name}",
            'sg-as':     'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/elts/sg-as',
            'sg-dei':    'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/elts/sg-dei',
            'sg-ca':     'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/elts/sg-ca',
            'sg-ssa':    'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/elts/sg-ssa',
            'sg-sfrs':   'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-sfrs',
            'sg-fsh-bfc':'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-fsh-bfc',
            'sg-fsh-ins':'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-fsh-ins',
            'sg-sim':    'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-sim',
            'sg-cor':    'http://www.bizfinx.gov.sg/taxonomy/2020-01-01/sg-cor',
            'ifrs-full': 'http://xbrl.ifrs.org/taxonomy/2020-03-16/ifrs-full',
            'ixt':       'http://www.xbrl.org/inlineXBRL/transformation/2015-02-26',
            'ixt-sec':   'http://www.sec.gov/inlineXBRL/transformation/2015-08-31',
        }

    def build_footnote_rtf(self, footnote):
        html = """
        <table border="1">
            <tr>
                <th>Label</th>
                <th>Group Current</th>
                <th>Group Prev</th>
                <th>Company Current</th>
                <th>Company Prev</th>
            </tr>
        """
        totals = {"gc": 0, "gp": 0, "cc": 0, "cp": 0}

        for line in footnote.lines.order_by('order'):
            gc = line.group_current or 0
            gp = line.group_previous or 0
            cc = line.company_current or 0
            cp = line.company_previous or 0
            totals["gc"] += gc
            totals["gp"] += gp
            totals["cc"] += cc
            totals["cp"] += cp
            html += f"""
            <tr>
                <td>{line.label}</td>
                <td>{gc}</td>
                <td>{gp}</td>
                <td>{cc}</td>
                <td>{cp}</td>
            </tr>
            """

        html += f"""
        <tr>
            <td><b>Total</b></td>
            <td><b>{totals['gc']}</b></td>
            <td><b>{totals['gp']}</b></td>
            <td><b>{totals['cc']}</b></td>
            <td><b>{totals['cp']}</b></td>
        </tr>
        </table>
        """
        return html_to_rtf_ascii(html)


    def _write_contexts(self, root):
        contexts = (
            Context.objects
            .filter(job=self.job)
            .order_by('id')
        )

        for ctx in contexts:
            if ctx.context_code == "CURRENT_PERIOD":
                continue

            c = SubElement(root, "xbrli:context", {"id": ctx.context_code})

            entity = SubElement(c, "xbrli:entity")
            identifier = SubElement(
                entity,
                "xbrli:identifier",
                {"scheme": "http://www.bizfinx.gov.sg/UEN"}  
            )
            identifier.text = ctx.entity_identifier

            period = SubElement(c, "xbrli:period")
            if ctx.period_type == "instant":
                instant = SubElement(period, "xbrli:instant")
                instant.text = ctx.instant_date.isoformat()
            else:
                s = ctx.start_date
                e = ctx.end_date
                if s and e and s > e:
                    s, e = e, s
                start_el = SubElement(period, "xbrli:startDate")
                start_el.text = s.isoformat()
                end_el = SubElement(period, "xbrli:endDate")
                end_el.text = e.isoformat()

            dims = ContextDimension.objects.filter(context=ctx)
            if dims.exists():
                scenario = SubElement(c, "xbrli:scenario")
                for d in dims:
                    em = SubElement(
                        scenario,
                        "xbrldi:explicitMember",
                        {"dimension": d.dimension.dimension_qname}
                    )
                    em.text = d.member.member_qname

        return contexts

    def _add_footnotes(self, root):
        footnotes = (
            XBRLFootnote.objects
            .filter(job=self.job)
            .select_related("concept", "context")
            .prefetch_related("lines")
        )
        if not footnotes.exists():
            return

        footnote_link = SubElement(root, "link:footnoteLink", {"xlink:type": "extended"})

        for fn in footnotes:
            fact = XBRLFact.objects.filter(
                job=self.job,
                taxonomy_concept=fn.concept
            ).first()

            if not fact:
                continue

            concept_name = fn.concept.taxonomy_code.strip()
            fact_id_num  = fact.id
            fact_elem_id = f"id_{concept_name}_{fact_id_num}"
            loc_label    = f"footnotelabel_{concept_name}_{fact_id_num}"
            fn_label     = f"footnote_{concept_name}_{fact_id_num}"

            rtf_content  = self.build_footnote_rtf(fn)

            SubElement(footnote_link, "link:loc", {
                "xlink:type":  "locator",
                "xlink:href":  f"#{fact_elem_id}",
                "xlink:label": loc_label,
            })

            fn_elem = SubElement(footnote_link, "link:footnote", {
                "xlink:label": fn_label,
                "xlink:role":  "http://www.xbrl.org/2003/role/footnote",
                "xlink:type":  "resource",
                "xml:lang":    "en",
            })
            fn_elem.text = rtf_content

            SubElement(footnote_link, "link:footnoteArc", {
                "order":         "1.0",
                "xlink:arcrole": "http://www.xbrl.org/2003/arcrole/fact-footnote",
                "xlink:from":    loc_label,
                "xlink:to":      fn_label,
                "xlink:type":    "arc",
            })

    def generate(self):
        nsmap = {
            "xbrli":   "http://www.xbrl.org/2003/instance",
            "xlink":   "http://www.w3.org/1999/xlink",
            "link":    "http://www.xbrl.org/2003/linkbase",
            "xbrldi":  "http://xbrl.org/2006/xbrldi",
            "iso4217": "http://www.xbrl.org/2003/iso4217",
        }
        nsmap.update(self._get_all_taxonomy_namespaces())

        root = Element("xbrli:xbrl")
        for prefix, uri in nsmap.items():
            root.set(f"xmlns:{prefix}", uri)

        SubElement(root, "link:schemaRef", {
            "xlink:type": "simple",
            "xlink:href": f"{self.base_name}.xsd"
        })

        self._write_contexts(root)

        used_unit_codes = set(
            XBRLFact.objects
            .filter(job=self.job, unit__isnull=False)
            .values_list('unit__unit_code', flat=True)
            .distinct()
        )
        for unit in Unit.objects.filter(unit_code__in=used_unit_codes):
            u = SubElement(root, "xbrli:unit", {"id": unit.unit_code})
            m = SubElement(u, "xbrli:measure")
            m.text = unit.unit_qname

        facts = (
            XBRLFact.objects
            .filter(job=self.job)
            .select_related('taxonomy_concept', 'context', 'unit')
            .order_by('context__context_code', 'taxonomy_concept__taxonomy_code')
        )

        for fact in facts:
            concept = fact.taxonomy_concept
            prefix  = (concept.taxonomy_prefix or 'acra').strip()
            code    = concept.taxonomy_code.strip()
            qname   = f"{prefix}:{code}"

            if prefix not in nsmap:
                print(f"❌ Missing namespace for prefix: {prefix}")

            attrs = {"contextRef": fact.context.context_code}

            if fact.unit:
                attrs["unitRef"] = fact.unit.unit_code

            if fact.value_numeric is not None:
                attrs["decimals"] = str(fact.decimals) if fact.decimals is not None else "-3"

            fact_element = SubElement(root, qname, attrs)
            fact_element.set("id", f"id_{code}_{fact.id}")

            if fact.value_numeric is not None:
                fact_element.text = str(fact.value_numeric)
            elif fact.value_text:
                fact_element.text = fact.value_text

        self._add_footnotes(root)

        xhtml_text = self._get_xhtml_text()
        if xhtml_text:
            first_ctx = (
                Context.objects
                .filter(job=self.job, period_type="duration")
                .exclude(context_code="CURRENT_PERIOD")
                .order_by('id')
                .first()
            )
            if first_ctx:
                tb = SubElement(
                    root,
                    "sg-as:DisclosureOfCompleteSetOfFinancialStatementsTextBlock",
                    {"contextRef": first_ctx.context_code}
                )
                tb.text = html_to_rtf_ascii(xhtml_text)

        xml_bytes = self._pretty(root)
        return xml_bytes if isinstance(xml_bytes, bytes) else xml_bytes.encode('utf-8')

    def _pretty(self, el):
        try:
            rough_string = tostring(el, encoding="utf-8")
            reparsed = minidom.parseString(rough_string)

            for node in reparsed.getElementsByTagName(
                "sg-as:DisclosureOfCompleteSetOfFinancialStatementsTextBlock"
            ):
                if node.firstChild:
                    text = node.firstChild.nodeValue
                    node.removeChild(node.firstChild)
                    node.appendChild(reparsed.createCDATASection(text))

            for node in reparsed.getElementsByTagName("link:footnote"):
                if node.firstChild:
                    text = node.firstChild.nodeValue
                    node.removeChild(node.firstChild)
                    node.appendChild(reparsed.createCDATASection(text))

            pretty_xml = reparsed.toprettyxml(indent="  ", encoding="utf-8")
            
            if not pretty_xml.startswith(b'<?xml'):
                pretty_xml = b'<?xml version="1.0" encoding="utf-8"?>\n' + pretty_xml
            pretty_xml = b"\n".join(
                line for line in pretty_xml.splitlines() if line.strip()
            )
            return pretty_xml
        except Exception as e:
            print(f"⚠️  Pretty print failed: {e}")
            raw_xml = tostring(el, encoding="utf-8")
            return b'<?xml version="1.0" encoding="utf-8"?>\n' + raw_xml