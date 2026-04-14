# generators/serial_notes_generator.py

from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom import minidom
from collections import defaultdict, OrderedDict

from fintagapp.models import (
    XBRLFact,
    PresentationRole,
    PresentationNode,
    TaxonomyLabel,
    Hypercube,
    HypercubeDimension,
    DimensionMember,
    FormFieldValue,
    XBRLTabsByFormat,
)
from .utils import build_base_name


class SerialNotesGenerator:

    def __init__(self, job):
        self.job = job
        self.base_name = build_base_name(job)
        self.namespace = f"http://www.{self.base_name}.com/{self.base_name}"
        
        self._fact_concepts = None
        self._labels_cache = {}

    def generate(self):
        
        root = Element("SerialNotes")
        root.set("xmlns", self.namespace)
        root.set("xmlns:xlink", "http://www.w3.org/1999/xlink")
        root.set("xmlns:xbrli", "http://www.xbrl.org/2003/instance")
        
        metadata = SubElement(root, "Metadata")
        SubElement(metadata, "GeneratedFor").text = self.base_name
        SubElement(metadata, "JobID").text = str(self.job.id)
        SubElement(metadata, "JobCode").text = self.job.job_code
        SubElement(metadata, "CompanyName").text = self.job.company_name or ""
        SubElement(metadata, "FinancialYear").text = str(self.job.financial_year)
        SubElement(metadata, "Version").text = "1.0"
        
        self._fact_concepts = self._get_fact_concepts()
        
        sections_el = SubElement(root, "Sections")
        self._add_sections(sections_el)
        
        notes_el = SubElement(root, "Notes")
        note_count = self._add_notes_from_presentation(notes_el)
        
        SubElement(metadata, "TotalNotes").text = str(note_count)
        SubElement(metadata, "TotalFactConcepts").text = str(len(self._fact_concepts))
        
        tables_el = SubElement(root, "DimensionalTables")
        self._add_dimensional_tables(tables_el)
        
        fields_el = SubElement(root, "FormFieldsIndex")
        self._add_form_fields_index(fields_el)
        
        return self._prettify(root)

    def _get_fact_concepts(self):
        facts = XBRLFact.objects.filter(
            job=self.job
        ).select_related('taxonomy_concept').values_list(
            'taxonomy_concept__taxonomy_code', 
            'taxonomy_concept__taxonomy_prefix',
            flat=False
        )
        return {(prefix, code) for prefix, code in facts if code}

    def _get_concept_label(self, concept, role='standard'):
        cache_key = (concept.id, role)
        
        if cache_key not in self._labels_cache:
            label_obj = TaxonomyLabel.objects.filter(
                concept=concept,
                role__icontains=role,
                language='en'
            ).first()
            
            if label_obj:
                self._labels_cache[cache_key] = label_obj.label
            else:
                self._labels_cache[cache_key] = concept.label or concept.taxonomy_code
        
        return self._labels_cache[cache_key]

    def _add_sections(self, parent):
        
        if self.job.xbrl_format:
            tabs = XBRLTabsByFormat.objects.filter(
                xbrl_format=self.job.xbrl_format
            ).order_by('display_order')
        else:
            tabs = XBRLTabsByFormat.objects.all().order_by('display_order')[:10]
        
        for tab in tabs:
            section_el = SubElement(parent, "Section")
            section_el.set("id", f"section_{tab.code}")
            section_el.set("order", str(tab.display_order))
            
            SubElement(section_el, "Code").text = tab.code
            SubElement(section_el, "Label").text = tab.label or tab.code
            SubElement(section_el, "Slug").text = tab.slug or tab.code.lower()

    def _add_notes_from_presentation(self, parent):
        roles = PresentationRole.objects.all().order_by('id')
        
        note_number = 1
        
        for role in roles:
            root_nodes = PresentationNode.objects.filter(
                role=role,
                parent__isnull=True
            ).select_related('concept').order_by('order')
            
            if not root_nodes.exists():
                continue
            role_has_facts = self._role_has_facts(role)
            
            note_el = SubElement(parent, "Note")
            note_el.set("id", f"note_{note_number}")
            note_el.set("roleUri", role.role_uri)
            note_el.set("hasFacts", str(role_has_facts).lower())
            
            SubElement(note_el, "NoteNumber").text = str(note_number)
            SubElement(note_el, "RoleDefinition").text = role.definition or ""
            
            note_title = self._extract_note_title(role)
            SubElement(note_el, "NoteTitle").text = note_title
            
            hierarchy_el = SubElement(note_el, "ConceptHierarchy")
            self._add_concept_hierarchy(hierarchy_el, role, root_nodes)
            
            facts_summary = SubElement(note_el, "FactsSummary")
            self._add_facts_summary(facts_summary, role)
            
            note_number += 1
        
        return note_number - 1

    def _role_has_facts(self, role):
        nodes = PresentationNode.objects.filter(role=role).select_related('concept')
        
        for node in nodes:
            concept = node.concept
            key = (concept.taxonomy_prefix, concept.taxonomy_code)
            if key in self._fact_concepts:
                return True
        return False

    def _extract_note_title(self, role):
        if role.definition:
            return role.definition
        
        uri = role.role_uri
        if '/role/' in uri:
            title = uri.split('/role/')[-1]
        elif '#' in uri:
            title = uri.split('#')[-1]
        else:
            title = uri.split('/')[-1]
        
        import re
        title = re.sub(r'([a-z])([A-Z])', r'\1 \2', title)
        title = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', title)
        
        return title.replace('_', ' ').replace('-', ' ').title()

    def _add_concept_hierarchy(self, parent, role, root_nodes, depth=0, max_depth=10):
        
        if depth > max_depth:
            return
        
        for node in root_nodes:
            concept = node.concept
            
            concept_el = SubElement(parent, "Concept")
            concept_el.set("id", f"{concept.taxonomy_prefix}_{concept.taxonomy_code}")
            concept_el.set("depth", str(depth))
            concept_el.set("order", str(node.order))
            
            key = (concept.taxonomy_prefix, concept.taxonomy_code)
            has_fact = key in self._fact_concepts
            concept_el.set("hasFact", str(has_fact).lower())
            concept_el.set("isAbstract", str(concept.is_abstract).lower())
            
            SubElement(concept_el, "QName").text = f"{concept.taxonomy_prefix}:{concept.taxonomy_code}"
            SubElement(concept_el, "Label").text = self._get_concept_label(concept)
            
            if node.preferred_label:
                SubElement(concept_el, "PreferredLabel").text = node.preferred_label
            
            children = PresentationNode.objects.filter(
                role=role,
                parent=node
            ).select_related('concept').order_by('order')
            
            if children.exists():
                children_el = SubElement(concept_el, "Children")
                self._add_concept_hierarchy(children_el, role, children, depth + 1, max_depth)

    def _add_facts_summary(self, parent, role):
        nodes = PresentationNode.objects.filter(
            role=role
        ).select_related('concept')
        
        concept_ids = [n.concept_id for n in nodes]
        
        facts = XBRLFact.objects.filter(
            job=self.job,
            taxonomy_concept_id__in=concept_ids
        ).select_related('taxonomy_concept', 'context', 'unit')
        
        SubElement(parent, "TotalFacts").text = str(facts.count())
        
        context_groups = defaultdict(list)
        for fact in facts:
            context_groups[fact.context.context_code].append(fact)
        
        SubElement(parent, "UniqueContexts").text = str(len(context_groups))
        
        fact_concepts_el = SubElement(parent, "FactConcepts")
        seen = set()
        for fact in facts:
            qname = f"{fact.taxonomy_concept.taxonomy_prefix}:{fact.taxonomy_concept.taxonomy_code}"
            if qname not in seen:
                fc_el = SubElement(fact_concepts_el, "FactConcept")
                fc_el.set("qname", qname)
                fc_el.set("hasNumericValue", str(fact.value_numeric is not None).lower())
                seen.add(qname)

    def _add_dimensional_tables(self, parent):
        
        hypercubes = Hypercube.objects.all().select_related('role', 'concept')
        
        for hc in hypercubes:
            table_el = SubElement(parent, "Table")
            table_el.set("id", f"table_{hc.id}")
            table_el.set("roleUri", hc.role.role_uri)
            
            SubElement(table_el, "HypercubeConcept").text = \
                f"{hc.concept.taxonomy_prefix}:{hc.concept.taxonomy_code}"
            SubElement(table_el, "RoleDefinition").text = hc.role.definition or ""
            
            dims_el = SubElement(table_el, "Dimensions")
            hc_dims = HypercubeDimension.objects.filter(
                hypercube=hc
            ).select_related('dimension')
            
            for hc_dim in hc_dims:
                dim = hc_dim.dimension
                dim_el = SubElement(dims_el, "Dimension")
                dim_el.set("qname", dim.dimension_qname)
                SubElement(dim_el, "Name").text = dim.dimension_name
                
                members_el = SubElement(dim_el, "Members")
                members = DimensionMember.objects.filter(dimension=dim)
                
                for member in members:
                    member_el = SubElement(members_el, "Member")
                    member_el.set("qname", member.member_qname)
                    member_el.text = member.member_name or member.member_qname

    def _add_form_fields_index(self, parent):
        field_values = FormFieldValue.objects.filter(
            job=self.job
        ).select_related('form_field', 'form_field__taxonomy_concept', 'context', 'unit')
        
        field_groups = defaultdict(list)
        for fv in field_values:
            field_groups[fv.form_field_id].append(fv)
        
        SubElement(parent, "TotalFields").text = str(len(field_groups))
        
        for field_id, values in field_groups.items():
            if not values:
                continue
            
            form_field = values[0].form_field
            
            field_el = SubElement(parent, "FormField")
            field_el.set("id", f"field_{field_id}")
            field_el.set("inputKey", form_field.input_key or "")
            
            SubElement(field_el, "FieldName").text = form_field.field_name
            SubElement(field_el, "IsEditable").text = str(form_field.is_editable).lower()
            
            if form_field.taxonomy_concept:
                concept = form_field.taxonomy_concept
                SubElement(field_el, "TaxonomyConcept").text = \
                    f"{concept.taxonomy_prefix}:{concept.taxonomy_code}"
            
            values_el = SubElement(field_el, "Values")
            for fv in values:
                value_el = SubElement(values_el, "Value")
                value_el.set("contextRef", fv.context.context_code)
                value_el.set("unitRef", fv.unit.unit_code if fv.unit else "")
                value_el.set("source", fv.source)
                
                if fv.value_numeric is not None:
                    value_el.set("type", "numeric")
                    value_el.text = str(fv.value_numeric)
                else:
                    value_el.set("type", "text")
                    value_el.text = fv.value_text or ""

    def _prettify(self, element):
        rough = tostring(element, encoding="utf-8")
        parsed = minidom.parseString(rough)
        return parsed.toprettyxml(indent="  ", encoding="utf-8")