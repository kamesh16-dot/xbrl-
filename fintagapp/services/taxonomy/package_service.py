import zipfile
from io import BytesIO

from .schema_generator import SchemaGenerator
from .label_generator import LabelGenerator
from .presentation_generator import PresentationGenerator
from .definition_generator import DefinitionGenerator
from .instance_generator import InstanceGenerator
from .calculation_generator import CalculationGenerator
from .serialize_generator import SerialNotesGenerator
from .layout_generator import LayoutGenerator
from .utils import build_base_name
from pathlib import Path


class TaxonomyPackageService:

    def __init__(self, job):
        self.job = job
        self.base_name = build_base_name(job)

    def generate(self):
        buffer = BytesIO()
        
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zipf:
            
            schema_xml = SchemaGenerator(self.job).generate()
            label_xml = LabelGenerator(self.job).generate()
            presentation_xml = PresentationGenerator(self.job).generate()
            definition_xml = DefinitionGenerator(self.job).generate()
            instance_xml = InstanceGenerator(self.job).generate()
            calculation_xml = CalculationGenerator(self.job).generate()

            zipf.writestr(f"{self.base_name}.xsd", schema_xml)
            zipf.writestr(f"{self.base_name}_cal.xml", calculation_xml)
            zipf.writestr(f"{self.base_name}_lab.xml", label_xml)
            zipf.writestr(f"{self.base_name}_pre.xml", presentation_xml)
            zipf.writestr(f"{self.base_name}_def.xml", definition_xml)
            zipf.writestr(f"{self.base_name}.xbrl", instance_xml)
            
            serial_notes_xml = SerialNotesGenerator(self.job).generate()
            layout_xml = LayoutGenerator(self.job).generate()
            
            zipf.writestr(f"{self.base_name}_notes.xml", serial_notes_xml)
            zipf.writestr(f"{self.base_name}_layout.xml", layout_xml)

        buffer.seek(0)
        return buffer, f"{self.base_name}.zip"