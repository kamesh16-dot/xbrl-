from django.core.management.base import BaseCommand
from fintagapp.models import CalculationFormula, XBRLTabsByFormat


class Command(BaseCommand):
    help = 'Create Income Statement calculations for all XBRL formats'

    def handle(self, *args, **options):
        columns = ["group_current", "group_prev", "company_current", "company_prev"]
        
        # Find all Income Statement tabs (code 22000000) across all formats
        income_tabs = XBRLTabsByFormat.objects.filter(code="22000000")
        
        if not income_tabs.exists():
            self.stdout.write(self.style.ERROR('No Income Statement tabs found with code 22000000'))
            return
        
        for income_tab in income_tabs:
            self.stdout.write(f"Processing tab: {income_tab.label} (Format: {income_tab.xbrl_format})")
            
            # Get the xbrl_format from the tab
            xbrl_format = income_tab.xbrl_format
            
            # Delete existing calculations for this tab to avoid duplicates
            deleted_count, _ = CalculationFormula.objects.filter(
                tab=income_tab,
                target_field_key__startswith="profit_before_taxation"
            ).delete()
            
            deleted_count2, _ = CalculationFormula.objects.filter(
                tab=income_tab,
                target_field_key__startswith="total_profit_net_of_taxation"
            ).delete()
            
            self.stdout.write(f"  Deleted {deleted_count + deleted_count2} existing calculations")
            
            created_count = 0
            
            for i, col in enumerate(columns):
                # Profit Before Tax calculation
                CalculationFormula.objects.create(
                    tab=income_tab,
                    xbrl_format=xbrl_format,  # ← ADD THIS
                    target_field_key=f"profit_before_taxation_from_continuing_operations_{col}",
                    formula_type="sum",
                    formula_description=f"Profit Before Tax ({col.replace('_', ' ').title()})",
                    source_fields=[
                        {"field_key": f"revenue_{col}", "weight": 1},
                        {"field_key": f"other_income_{col}", "weight": 1},
                        {"field_key": f"employee_benefits_expense_{col}", "weight": -1},
                        {"field_key": f"depreciation_expense_{col}", "weight": -1},
                        {"field_key": f"amortisation_expense_{col}", "weight": -1},
                        {"field_key": f"repairs_and_maintenance_expense_{col}", "weight": -1},
                        {"field_key": f"sales_and_marketing_expense_{col}", "weight": -1},
                        {"field_key": f"other_expenses_{col}", "weight": -1},
                        {"field_key": f"finance_costs_{col}", "weight": -1},
                    ],
                    calculation_order=100 + i,
                    is_active=True
                )
                created_count += 1
                
                # Total Profit Net of Tax calculation
                CalculationFormula.objects.create(
                    tab=income_tab,
                    xbrl_format=xbrl_format,  # ← ADD THIS
                    target_field_key=f"total_profit_net_of_taxation_for_the_year_{col}",
                    formula_type="sum",
                    formula_description=f"Total Profit Net of Tax ({col.replace('_', ' ').title()})",
                    source_fields=[
                        {"field_key": f"profit_before_taxation_from_continuing_operations_{col}", "weight": 1},
                        {"field_key": f"income_tax_benefit_{col}", "weight": 1},
                    ],
                    calculation_order=200 + i,
                    is_active=True
                )
                created_count += 1
            
            self.stdout.write(
                self.style.SUCCESS(f"  Created {created_count} calculations for {income_tab.label}")
            )
        
        self.stdout.write(self.style.SUCCESS('\n✓ Income statement calculations created for all formats!'))