from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom import minidom
from collections import defaultdict

from fintagapp.models import (
    XBRLFact,
    Context,
    ContextDimension,
    Unit,
    DimensionMember,
    PresentationRole,
    PresentationNode,
    Hypercube,
    HypercubeDimension,
    CalculationRole,
    CalculationArc,
    XBRLTabsByFormat
)
from .utils import build_base_name


class LayoutGenerator:
    DATA_TYPE_LAYOUTS = {
        'monetaryItemType': {
            'alignment': 'right',
            'format': '#,##0',
            'width': '120pt',
            'decimals': '0',
        },
        'sharesItemType': {
            'alignment': 'right',
            'format': '#,##0',
            'width': '100pt',
            'decimals': '0',
        },
        'perShareItemType': {
            'alignment': 'right',
            'format': '#,##0.00',
            'width': '100pt',
            'decimals': '2',
        },
        'percentItemType': {
            'alignment': 'right',
            'format': '0.00%',
            'width': '80pt',
            'decimals': '2',
        },
        'pureItemType': {
            'alignment': 'right',
            'format': '#,##0.00',
            'width': '100pt',
            'decimals': '2',
        },
        'decimalItemType': {
            'alignment': 'right',
            'format': '#,##0.00',
            'width': '100pt',
            'decimals': '2',
        },
        'integerItemType': {
            'alignment': 'right',
            'format': '#,##0',
            'width': '80pt',
            'decimals': '0',
        },
        'stringItemType': {
            'alignment': 'left',
            'format': None,
            'width': '250pt',
            'decimals': None,
        },
        'textBlockItemType': {
            'alignment': 'left',
            'format': None,
            'width': '100%',
            'decimals': None,
        },
        'dateItemType': {
            'alignment': 'center',
            'format': 'YYYY-MM-DD',
            'width': '100pt',
            'decimals': None,
        },
        'booleanItemType': {
            'alignment': 'center',
            'format': None,
            'width': '60pt',
            'decimals': None,
        },
        'durationItemType': {
            'alignment': 'center',
            'format': None,
            'width': '100pt',
            'decimals': None,
        },
    }

    BALANCE_TYPE_STYLES = {
        'debit': {'negativeColor': '#d93025'},
        'credit': {'negativeColor': '#d93025'},
    }

    def __init__(self, job):
        self.job = job
        self.base_name = build_base_name(job)
        self.namespace = f"http://www.{self.base_name}.com/{self.base_name}"

    def generate(self):
        
        root = Element("Layout")
        root.set("xmlns", self.namespace)
        root.set("xmlns:xlink", "http://www.w3.org/1999/xlink")
        root.set("version", "1.0")
        
        metadata = SubElement(root, "Metadata")
        SubElement(metadata, "GeneratedFor").text = self.base_name
        SubElement(metadata, "JobID").text = str(self.job.id)
        SubElement(metadata, "JobCode").text = self.job.job_code
        SubElement(metadata, "CompanyName").text = self.job.company_name or ""
        SubElement(metadata, "FinancialYear").text = str(self.job.financial_year)
        SubElement(metadata, "EntityIdentifier").text = self.job.entity_identifier
        SubElement(metadata, "Version").text = "1.0"
        
        global_styles = SubElement(root, "GlobalStyles")
        self._add_global_styles(global_styles)
        
        unit_formats = SubElement(root, "UnitFormats")
        self._add_unit_formats(unit_formats)
        
        period_layouts = SubElement(root, "PeriodLayouts")
        self._add_period_layouts(period_layouts)
        
        concept_layouts = SubElement(root, "ConceptLayouts")
        self._add_concept_layouts(concept_layouts)
        
        presentation_layouts = SubElement(root, "PresentationLayouts")
        self._add_presentation_layouts(presentation_layouts)
        
        dimensional_layouts = SubElement(root, "DimensionalLayouts")
        self._add_dimensional_layouts(dimensional_layouts)
        
        calculation_layouts = SubElement(root, "CalculationLayouts")
        self._add_calculation_layouts(calculation_layouts)
        
        tab_layouts = SubElement(root, "TabLayouts")
        self._add_tab_layouts(tab_layouts)
        
        return self._prettify(root)

    def _add_global_styles(self, parent):
        fonts = SubElement(parent, "Fonts")
        
        font_defs = [
            ('default', 'Arial, Helvetica, sans-serif', '10pt', '#000000', 'normal'),
            ('header', 'Arial, Helvetica, sans-serif', '11pt', '#000000', 'bold'),
            ('title', 'Arial, Helvetica, sans-serif', '14pt', '#000000', 'bold'),
            ('subtitle', 'Arial, Helvetica, sans-serif', '12pt', '#333333', 'bold'),
            ('footnote', 'Arial, Helvetica, sans-serif', '8pt', '#666666', 'normal'),
            ('total', 'Arial, Helvetica, sans-serif', '10pt', '#000000', 'bold'),
            ('abstract', 'Arial, Helvetica, sans-serif', '10pt', '#000000', 'bold'),
        ]
        
        for font_id, family, size, color, weight in font_defs:
            font_el = SubElement(fonts, "Font")
            font_el.set("id", font_id)
            SubElement(font_el, "Family").text = family
            SubElement(font_el, "Size").text = size
            SubElement(font_el, "Color").text = color
            SubElement(font_el, "Weight").text = weight
        colors = SubElement(parent, "Colors")
        
        color_defs = [
            ('primary', '#1a73e8', 'Primary brand color'),
            ('secondary', '#5f6368', 'Secondary text color'),
            ('background', '#ffffff', 'Page background'),
            ('surface', '#f8f9fa', 'Surface/card background'),
            ('headerBackground', '#e8eaed', 'Table header background'),
            ('alternateRow', '#f8f9fa', 'Alternate row background'),
            ('border', '#dadce0', 'Border color'),
            ('negative', '#d93025', 'Negative values'),
            ('positive', '#188038', 'Positive values'),
            ('highlight', '#fef7e0', 'Highlighted cells'),
            ('total', '#e8f0fe', 'Total row background'),
            ('subtotal', '#f1f3f4', 'Subtotal row background'),
        ]
        
        for color_id, color_value, description in color_defs:
            color_el = SubElement(colors, "Color")
            color_el.set("id", color_id)
            color_el.set("description", description)
            color_el.text = color_value
        
        formats = SubElement(parent, "NumberFormats")
        
        format_defs = [
            ('monetary', '#,##0', '0', '(#,##0)', True),
            ('monetaryDecimal', '#,##0.00', '2', '(#,##0.00)', True),
            ('shares', '#,##0', '0', None, False),
            ('percent', '0.00%', '2', '-0.00%', False),
            ('decimal', '0.00', '2', '-0.00', False),
            ('integer', '#,##0', '0', '-#,##0', False),
            ('ratio', '0.0000', '4', '-0.0000', False),
        ]
        
        for fmt_id, pattern, decimals, negative, show_currency in format_defs:
            fmt_el = SubElement(formats, "Format")
            fmt_el.set("id", fmt_id)
            SubElement(fmt_el, "Pattern").text = pattern
            SubElement(fmt_el, "Decimals").text = decimals
            SubElement(fmt_el, "ShowCurrency").text = str(show_currency).lower()
            if negative:
                SubElement(fmt_el, "NegativePattern").text = negative
        
        spacing = SubElement(parent, "Spacing")
        SubElement(spacing, "CellPadding").text = "8px"
        SubElement(spacing, "RowGap").text = "2px"
        SubElement(spacing, "SectionGap").text = "24px"
        SubElement(spacing, "IndentWidth").text = "20px"

    def _add_unit_formats(self, parent):
        
        units = Unit.objects.all()
        
        for unit in units:
            unit_el = SubElement(parent, "UnitFormat")
            unit_el.set("id", unit.unit_code)
            unit_el.set("qname", unit.unit_qname)
            
            if 'iso4217' in unit.unit_qname.lower():
                currency_code = unit.unit_qname.split(':')[-1] if ':' in unit.unit_qname else unit.unit_qname
                SubElement(unit_el, "Type").text = "currency"
                SubElement(unit_el, "Symbol").text = self._get_currency_symbol(currency_code)
                SubElement(unit_el, "CurrencyCode").text = currency_code
                SubElement(unit_el, "Format").text = "monetary"
                SubElement(unit_el, "Alignment").text = "right"
            elif 'pure' in unit.unit_qname.lower():
                SubElement(unit_el, "Type").text = "pure"
                SubElement(unit_el, "Symbol").text = ""
                SubElement(unit_el, "Format").text = "decimal"
                SubElement(unit_el, "Alignment").text = "right"
            elif 'shares' in unit.unit_qname.lower():
                SubElement(unit_el, "Type").text = "shares"
                SubElement(unit_el, "Symbol").text = ""
                SubElement(unit_el, "Format").text = "shares"
                SubElement(unit_el, "Alignment").text = "right"
            else:
                SubElement(unit_el, "Type").text = "other"
                SubElement(unit_el, "Symbol").text = ""
                SubElement(unit_el, "Format").text = "decimal"
                SubElement(unit_el, "Alignment").text = "right"

    def _get_currency_symbol(self, currency_code):
        symbols = {
            'SGD': 'S$',
            'USD': '$',
            'EUR': '€',
            'GBP': '£',
            'JPY': '¥',
            'CNY': '¥',
            'MYR': 'RM',
            'IDR': 'Rp',
            'THB': '฿',
            'INR': '₹',
            'AUD': 'A$',
            'HKD': 'HK$',
        }
        return symbols.get(currency_code.upper(), currency_code)

    def _add_period_layouts(self, parent):
        
        contexts = Context.objects.filter(job=self.job).order_by('id')
        
        instant_contexts = contexts.filter(period_type='instant').order_by('-instant_date')
        duration_contexts = contexts.filter(period_type='duration').order_by('-end_date')
        
        for i, ctx in enumerate(contexts):
            period_el = SubElement(parent, "Period")
            period_el.set("contextId", ctx.context_code)
            period_el.set("type", ctx.period_type)
            
            if ctx.period_type == 'instant':
                is_current = (i == 0) if instant_contexts else False
            else:
                is_current = (i == 0) if duration_contexts else False
            
            period_el.set("isCurrent", str(is_current).lower())
            
            if ctx.period_type == 'instant':
                SubElement(period_el, "Date").text = ctx.instant_date.isoformat()
                SubElement(period_el, "DisplayLabel").text = \
                    f"As at {ctx.instant_date.strftime('%d %B %Y')}"
                SubElement(period_el, "ShortLabel").text = ctx.instant_date.strftime('%Y')
                SubElement(period_el, "ColumnHeader").text = ctx.instant_date.strftime('%Y')
            else:
                SubElement(period_el, "StartDate").text = ctx.start_date.isoformat()
                SubElement(period_el, "EndDate").text = ctx.end_date.isoformat()
                SubElement(period_el, "DisplayLabel").text = \
                    f"For the year ended {ctx.end_date.strftime('%d %B %Y')}"
                SubElement(period_el, "ShortLabel").text = ctx.end_date.strftime('%Y')
                SubElement(period_el, "ColumnHeader").text = ctx.end_date.strftime('%Y')
            
            dims = ContextDimension.objects.filter(context=ctx).select_related('dimension', 'member')
            if dims.exists():
                dims_el = SubElement(period_el, "Dimensions")
                for dim in dims:
                    dim_el = SubElement(dims_el, "Dimension")
                    dim_el.set("qname", dim.dimension.dimension_qname)
                    dim_el.set("member", dim.member.member_qname)
            
            style_el = SubElement(period_el, "ColumnStyle")
            SubElement(style_el, "Width").text = "120pt"
            SubElement(style_el, "MinWidth").text = "80pt"
            SubElement(style_el, "Alignment").text = "right"
            if is_current:
                SubElement(style_el, "FontWeight").text = "normal"
            else:
                SubElement(style_el, "FontWeight").text = "normal"
                SubElement(style_el, "FontStyle").text = "normal"

    def _add_concept_layouts(self, parent):
        facts = XBRLFact.objects.filter(job=self.job).select_related('taxonomy_concept')
        
        concepts_by_type = defaultdict(list)
        
        for fact in facts:
            concept = fact.taxonomy_concept
            if concept:
                data_type = concept.data_type or 'stringItemType'
                concepts_by_type[data_type].append(concept)
        
        for data_type, concepts in concepts_by_type.items():
            layout_config = self._get_layout_for_data_type(data_type)
            
            type_group = SubElement(parent, "DataTypeGroup")
            type_group.set("dataType", data_type)
            type_group.set("alignment", layout_config['alignment'])
            type_group.set("width", layout_config['width'])
            
            if layout_config['format']:
                type_group.set("format", layout_config['format'])
            if layout_config['decimals']:
                type_group.set("decimals", layout_config['decimals'])
            
            seen_concepts = set()
            for concept in concepts:
                qname = f"{concept.taxonomy_prefix}:{concept.taxonomy_code}"
                if qname in seen_concepts:
                    continue
                seen_concepts.add(qname)
                
                concept_el = SubElement(type_group, "Concept")
                concept_el.set("qname", qname)
                concept_el.set("isAbstract", str(concept.is_abstract).lower())
                
                if concept.balance_type:
                    concept_el.set("balanceType", concept.balance_type)
                    
                    if concept.balance_type in self.BALANCE_TYPE_STYLES:
                        style = self.BALANCE_TYPE_STYLES[concept.balance_type]
                        for key, value in style.items():
                            concept_el.set(key, value)
                
                if concept.period_type:
                    concept_el.set("periodType", concept.period_type)

    def _get_layout_for_data_type(self, data_type):

        if data_type in self.DATA_TYPE_LAYOUTS:
            return self.DATA_TYPE_LAYOUTS[data_type]
        
        data_type_lower = data_type.lower()
        
        if 'monetary' in data_type_lower:
            return self.DATA_TYPE_LAYOUTS['monetaryItemType']
        elif 'share' in data_type_lower:
            return self.DATA_TYPE_LAYOUTS['sharesItemType']
        elif 'percent' in data_type_lower:
            return self.DATA_TYPE_LAYOUTS['percentItemType']
        elif 'decimal' in data_type_lower or 'pure' in data_type_lower:
            return self.DATA_TYPE_LAYOUTS['decimalItemType']
        elif 'integer' in data_type_lower:
            return self.DATA_TYPE_LAYOUTS['integerItemType']
        elif 'date' in data_type_lower:
            return self.DATA_TYPE_LAYOUTS['dateItemType']
        elif 'boolean' in data_type_lower:
            return self.DATA_TYPE_LAYOUTS['booleanItemType']
        elif 'text' in data_type_lower or 'block' in data_type_lower:
            return self.DATA_TYPE_LAYOUTS['textBlockItemType']
        else:
            return self.DATA_TYPE_LAYOUTS['stringItemType']

    def _add_presentation_layouts(self, parent):
        
        roles = PresentationRole.objects.all()
        
        for role in roles:
            root_nodes = PresentationNode.objects.filter(
                role=role,
                parent__isnull=True
            ).select_related('concept').order_by('order')
            
            if not root_nodes.exists():
                continue
            
            role_el = SubElement(parent, "PresentationRole")
            role_el.set("roleUri", role.role_uri)
            
            SubElement(role_el, "Definition").text = role.definition or ""
            
            table_el = SubElement(role_el, "TableStructure")
            
            label_col = SubElement(table_el, "Column")
            label_col.set("type", "label")
            label_col.set("width", "300pt")
            label_col.set("alignment", "left")
            
            node_concept_ids = list(
                PresentationNode.objects.filter(role=role).values_list('concept_id', flat=True)
            )
            
            contexts_in_role = Context.objects.filter(
                job=self.job,
                xbrlfact__taxonomy_concept_id__in=node_concept_ids
            ).distinct().order_by('-end_date', '-instant_date')
            
            for ctx in contexts_in_role:
                ctx_col = SubElement(table_el, "Column")
                ctx_col.set("type", "value")
                ctx_col.set("contextRef", ctx.context_code)
                ctx_col.set("width", "120pt")
                ctx_col.set("alignment", "right")
            
            row_styles = SubElement(role_el, "RowStyles")
            
            abstract_style = SubElement(row_styles, "RowStyle")
            abstract_style.set("type", "abstract")
            SubElement(abstract_style, "FontWeight").text = "bold"
            SubElement(abstract_style, "Background").text = "#f1f3f4"
            
            total_style = SubElement(row_styles, "RowStyle")
            total_style.set("type", "total")
            SubElement(total_style, "FontWeight").text = "bold"
            SubElement(total_style, "Background").text = "#e8f0fe"
            SubElement(total_style, "BorderTop").text = "1px solid #000000"
            SubElement(total_style, "BorderBottom").text = "2px solid #000000"
            
            regular_style = SubElement(row_styles, "RowStyle")
            regular_style.set("type", "regular")
            SubElement(regular_style, "FontWeight").text = "normal"
            SubElement(regular_style, "Background").text = "transparent"

    def _add_dimensional_layouts(self, parent):
        
        hypercubes = Hypercube.objects.all().select_related('role', 'concept')
        
        for hc in hypercubes:
            table_el = SubElement(parent, "DimensionalTable")
            table_el.set("hypercubeId", str(hc.id))
            table_el.set("roleUri", hc.role.role_uri)
            
            SubElement(table_el, "HypercubeConcept").text = \
                f"{hc.concept.taxonomy_prefix}:{hc.concept.taxonomy_code}"
            
            hc_dims = HypercubeDimension.objects.filter(
                hypercube=hc
            ).select_related('dimension')
            
            dims_el = SubElement(table_el, "DimensionLayouts")
            
            for i, hc_dim in enumerate(hc_dims):
                dim = hc_dim.dimension
                dim_layout = SubElement(dims_el, "DimensionLayout")
                dim_layout.set("qname", dim.dimension_qname)
                dim_layout.set("name", dim.dimension_name)
                
                if i == 0:
                    dim_layout.set("axis", "y")
                    dim_layout.set("headerPosition", "left")
                else:
                    dim_layout.set("axis", "x")  
                    dim_layout.set("headerPosition", "top")
                
                members = DimensionMember.objects.filter(dimension=dim)
                members_el = SubElement(dim_layout, "MemberLayouts")
                
                for member in members:
                    member_layout = SubElement(members_el, "MemberLayout")
                    member_layout.set("qname", member.member_qname)
                    member_layout.set("label", member.member_name or member.member_qname.split(':')[-1])
                    member_layout.set("width", "120pt")
            
            style_el = SubElement(table_el, "TableStyle")
            SubElement(style_el, "BorderCollapse").text = "collapse"
            SubElement(style_el, "BorderSpacing").text = "0"
            SubElement(style_el, "HeaderBackground").text = "#e8eaed"
            SubElement(style_el, "CellBorder").text = "1px solid #dadce0"

    def _add_calculation_layouts(self, parent):
        
        calc_roles = CalculationRole.objects.all().select_related('calc_type')
        
        for calc_role in calc_roles:
            role_el = SubElement(parent, "CalculationRole")
            role_el.set("roleUri", calc_role.role_uri)
            role_el.set("calcType", calc_role.calc_type.code if calc_role.calc_type else "")
            
            SubElement(role_el, "Definition").text = calc_role.definition or ""
            
            arcs = CalculationArc.objects.filter(
                role=calc_role
            ).select_related('parent_concept', 'child_concept').order_by('order')
            
            parent_concept_ids = set(arc.parent_concept_id for arc in arcs)
            
            totals_el = SubElement(role_el, "Totals")
            
            for arc in arcs:
                if arc.parent_concept_id not in parent_concept_ids:
                    continue
                
                existing = totals_el.findall(f".//Total[@qname='{arc.parent_concept.taxonomy_prefix}:{arc.parent_concept.taxonomy_code}']")
                
                if not existing:
                    total_el = SubElement(totals_el, "Total")
                    total_el.set("qname", f"{arc.parent_concept.taxonomy_prefix}:{arc.parent_concept.taxonomy_code}")
                    
                    SubElement(total_el, "FontWeight").text = "bold"
                    SubElement(total_el, "Background").text = "#e8f0fe"
                    SubElement(total_el, "BorderTop").text = "1px solid #000000"
                    
                    is_top_total = arc.parent_concept_id not in set(a.child_concept_id for a in arcs)
                    if is_top_total:
                        SubElement(total_el, "BorderBottom").text = "2px solid #000000"
                        total_el.set("isGrandTotal", "true")
                    else:
                        total_el.set("isGrandTotal", "false")
                    
                    components_el = SubElement(total_el, "Components")
                    children = arcs.filter(parent_concept=arc.parent_concept)
                    for child_arc in children:
                        comp_el = SubElement(components_el, "Component")
                        comp_el.set("qname", f"{child_arc.child_concept.taxonomy_prefix}:{child_arc.child_concept.taxonomy_code}")
                        comp_el.set("weight", str(child_arc.weight))

    def _add_tab_layouts(self, parent):
        
        if self.job.xbrl_format:
            tabs = XBRLTabsByFormat.objects.filter(
                xbrl_format=self.job.xbrl_format
            ).order_by('display_order')
        else:
            tabs = []
        
        for tab in tabs:
            tab_el = SubElement(parent, "Tab")
            tab_el.set("id", f"tab_{tab.code}")
            tab_el.set("order", str(tab.display_order))
            
            SubElement(tab_el, "Code").text = tab.code
            SubElement(tab_el, "Label").text = tab.label or tab.code
            SubElement(tab_el, "Slug").text = tab.slug or tab.code.lower()
            
            style_el = SubElement(tab_el, "Style")
            SubElement(style_el, "PaddingTop").text = "16px"
            SubElement(style_el, "PaddingBottom").text = "16px"
            SubElement(style_el, "BackgroundColor").text = "#ffffff"

    def _prettify(self, element):
        rough = tostring(element, encoding="utf-8")
        parsed = minidom.parseString(rough)
        return parsed.toprettyxml(indent="  ", encoding="utf-8")