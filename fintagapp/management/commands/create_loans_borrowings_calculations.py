from django.core.management.base import BaseCommand
from fintagapp.models import CalculationFormula, XBRLTabsByFormat


class Command(BaseCommand):
    help = 'Create Loans and Borrowings calculations for all XBRL formats'

    def handle(self, *args, **options):
        columns = ["group_current", "group_prev", "company_current", "company_prev"]
        
        # Find all Loans and Borrowings tabs (code 36000000)
        loans_tabs = XBRLTabsByFormat.objects.filter(code="36000000")
        
        if not loans_tabs.exists():
            self.stdout.write(self.style.ERROR('No Loans and Borrowings tabs found with code 36000000'))
            # List available tabs for debugging
            self.stdout.write('Available tabs:')
            for tab in XBRLTabsByFormat.objects.all()[:20]:
                self.stdout.write(f"  Code: {tab.code}, Label: {tab.label}")
            return
        
        for loans_tab in loans_tabs:
            self.stdout.write(f"Processing tab: {loans_tab.label} (Format: {loans_tab.xbrl_format})")
            
            xbrl_format = loans_tab.xbrl_format
            
            # Delete existing calculations for this tab
            deleted_count, _ = CalculationFormula.objects.filter(
                tab=loans_tab,
                target_field_key__startswith="lob_total_loans_and_borrowings"
            ).delete()
            
            # Also delete old incorrect calculation
            deleted_count2, _ = CalculationFormula.objects.filter(
                tab=loans_tab,
                target_field_key="total_loans_borrowings"
            ).delete()
            
            self.stdout.write(f"  Deleted {deleted_count + deleted_count2} existing calculations")
            
            created_count = 0
            
            for i, col in enumerate(columns):
                # Total Loans and Borrowings
                CalculationFormula.objects.create(
                    tab=loans_tab,
                    xbrl_format=xbrl_format,
                    target_field_key=f"lob_total_loans_and_borrowings_current_and_non_current_{col}",
                    formula_type="sum",
                    formula_description=f"Total Loans and Borrowings ({col.replace('_', ' ').title()})",
                    source_fields=[
                        {"field_key": f"lob_bank_overdrafts_current_and_non_current_{col}", "weight": 1},
                        {"field_key": f"lob_secured_bank_borrowings_current_and_non_current_{col}", "weight": 1},
                        {"field_key": f"lob_unsecured_bank_borrowings_current_and_non_current_{col}", "weight": 1},
                        {"field_key": f"lob_other_borrowings_current_and_non_current_{col}", "weight": 1},
                    ],
                    calculation_order=100 + i,
                    is_active=True
                )
                created_count += 1
            
            self.stdout.write(
                self.style.SUCCESS(f"  Created {created_count} calculations for {loans_tab.label}")
            )
        
        self.stdout.write(self.style.SUCCESS('\n✓ Loans and Borrowings calculations created for all formats!'))