from django.core.management.base import BaseCommand
from fintagapp.models import CalculationFormula, XBRLTabsByFormat


class Command(BaseCommand):
    help = 'Create Selected Income Expenses calculations for all XBRL formats'

    def handle(self, *args, **options):
        columns = ["group_current", "group_prev", "company_current", "company_prev"]
        
        # Find all Selected Income Expenses tabs (code 38000000)
        income_expense_tabs = XBRLTabsByFormat.objects.filter(code="38000000")
        
        if not income_expense_tabs.exists():
            self.stdout.write(self.style.ERROR('No Selected Income Expenses tabs found with code 38000000'))
            return
        
        for ie_tab in income_expense_tabs:
            self.stdout.write(f"Processing tab: {ie_tab.label} (Format: {ie_tab.xbrl_format})")
            
            xbrl_format = ie_tab.xbrl_format
            
            # Delete existing calculations for this tab
            deleted_count, _ = CalculationFormula.objects.filter(
                tab=ie_tab,
                target_field_key__startswith="sie_total_other_income"
            ).delete()
            
            # Also delete old incorrect calculation
            deleted_count2, _ = CalculationFormula.objects.filter(
                tab=ie_tab,
                target_field_key="total_other_income"
            ).delete()
            
            self.stdout.write(f"  Deleted {deleted_count + deleted_count2} existing calculations")
            
            created_count = 0
            
            for i, col in enumerate(columns):
                # Total Other Income
                CalculationFormula.objects.create(
                    tab=ie_tab,
                    xbrl_format=xbrl_format,
                    target_field_key=f"sie_total_other_income_{col}",
                    formula_type="sum",
                    formula_description=f"Total Other Income ({col.replace('_', ' ').title()})",
                    source_fields=[
                        {"field_key": f"sie_interest_income_{col}", "weight": 1},
                        {"field_key": f"sie_dividend_income_{col}", "weight": 1},
                        {"field_key": f"sie_investment_income_{col}", "weight": 1},
                        {"field_key": f"sie_government_grants_{col}", "weight": 1},
                        {"field_key": f"sie_other_income_miscellaneous_{col}", "weight": 1},
                    ],
                    calculation_order=100 + i,
                    is_active=True
                )
                created_count += 1
            
            self.stdout.write(
                self.style.SUCCESS(f"  Created {created_count} calculations for {ie_tab.label}")
            )
        
        self.stdout.write(self.style.SUCCESS('\n✓ Selected Income Expenses calculations created for all formats!'))