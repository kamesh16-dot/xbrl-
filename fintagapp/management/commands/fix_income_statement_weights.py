from django.core.management.base import BaseCommand
from fintagapp.models import CalculationFormula, XBRLTabsByFormat


class Command(BaseCommand):
    help = 'Fix Income Statement calculation weights (change -1 to 1 for expense fields)'

    def handle(self, *args, **options):
        # Find all Income Statement tabs (code 22000000)
        income_tabs = XBRLTabsByFormat.objects.filter(code="22000000")
        
        if not income_tabs.exists():
            self.stdout.write(self.style.ERROR('No Income Statement tabs found with code 22000000'))
            return
        
        total_updated = 0
        
        for income_tab in income_tabs:
            self.stdout.write(f"\nProcessing tab: {income_tab.label} (Format: {income_tab.xbrl_format})")
            
            # Get all calculations for this tab
            calculations = CalculationFormula.objects.filter(tab=income_tab)
            
            for calc in calculations:
                updated = False
                new_source_fields = []
                
                for source in calc.source_fields:
                    # Change weight from -1 to 1
                    if source.get('weight') == -1:
                        source['weight'] = 1
                        updated = True
                        self.stdout.write(f"  Changed weight for {source['field_key']}: -1 → 1")
                    
                    new_source_fields.append(source)
                
                if updated:
                    calc.source_fields = new_source_fields
                    calc.save()
                    total_updated += 1
                    self.stdout.write(self.style.SUCCESS(f"  ✓ Updated: {calc.target_field_key}"))
        
        self.stdout.write(self.style.SUCCESS(f'\n✓ Total calculations updated: {total_updated}'))