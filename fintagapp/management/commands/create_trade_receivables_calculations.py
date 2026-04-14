from django.core.management.base import BaseCommand
from fintagapp.models import CalculationFormula, XBRLTabsByFormat


class Command(BaseCommand):
    help = 'Create Trade and Other Receivables calculations for all XBRL formats'

    def handle(self, *args, **options):
        columns = ["group_current", "group_prev", "company_current", "company_prev"]
        
        # Find all Trade and Other Receivables tabs
        # Check both possible codes
        receivables_tabs = XBRLTabsByFormat.objects.filter(code__in=["31000000", "35000000"])
        
        if not receivables_tabs.exists():
            self.stdout.write(self.style.ERROR('No Trade and Other Receivables tabs found'))
            return
        
        for receivables_tab in receivables_tabs:
            self.stdout.write(f"Processing tab: {receivables_tab.label} (Code: {receivables_tab.code}, Format: {receivables_tab.xbrl_format})")
            
            xbrl_format = receivables_tab.xbrl_format
            
            # Delete existing calculations
            deleted_count, _ = CalculationFormula.objects.filter(
                tab=receivables_tab,
                target_field_key__startswith="total_trade_and_other_receivables"
            ).delete()
            
            self.stdout.write(f"  Deleted {deleted_count} existing calculations")
            
            created_count = 0
            
            for i, col in enumerate(columns):
                # Total Trade and Other Receivables
                CalculationFormula.objects.create(
                    tab=receivables_tab,
                    xbrl_format=xbrl_format,
                    target_field_key=f"total_trade_and_other_receivables_curr_and_nc_{col}",
                    formula_type="sum",
                    formula_description=f"Total Trade and Other Receivables ({col.replace('_', ' ').title()})",
                    source_fields=[
                        {"field_key": f"trade_receivables_due_from_third_parties_curr_and_nc_{col}", "weight": 1},
                        {"field_key": f"trade_receivables_due_from_related_parties_curr_and_nc_{col}", "weight": 1},
                        {"field_key": f"contract_assets_curr_and_nc_{col}", "weight": 1},
                        {"field_key": f"non_trade_receivables_curr_and_nc_{col}", "weight": 1},
                    ],
                    calculation_order=100 + i,
                    is_active=True
                )
                created_count += 1
            
            self.stdout.write(
                self.style.SUCCESS(f"  Created {created_count} calculations for {receivables_tab.label}")
            )
        
        self.stdout.write(self.style.SUCCESS('\n✓ Trade and Other Receivables calculations created for all formats!'))