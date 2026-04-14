from django.core.management.base import BaseCommand
from fintagapp.models import CalculationFormula, XBRLTabsByFormat


class Command(BaseCommand):
    help = 'Create Revenue calculations for all XBRL formats'

    def handle(self, *args, **options):
        columns = ["group_current", "group_prev", "company_current", "company_prev"]
        
        # Find all Revenue tabs (code 37000000)
        revenue_tabs = XBRLTabsByFormat.objects.filter(code="37000000")
        
        if not revenue_tabs.exists():
            self.stdout.write(self.style.ERROR('No Revenue tabs found with code 37000000'))
            return
        
        for revenue_tab in revenue_tabs:
            self.stdout.write(f"Processing tab: {revenue_tab.label} (Format: {revenue_tab.xbrl_format})")
            
            xbrl_format = revenue_tab.xbrl_format
            
            # Delete existing calculations for this tab
            deleted_count, _ = CalculationFormula.objects.filter(
                tab=revenue_tab,
                target_field_key__startswith="rev_total_revenue"
            ).delete()
            
            # Also delete old incorrect calculation
            deleted_count2, _ = CalculationFormula.objects.filter(
                tab=revenue_tab,
                target_field_key="total_revenue"
            ).delete()
            
            self.stdout.write(f"  Deleted {deleted_count + deleted_count2} existing calculations")
            
            created_count = 0
            
            for i, col in enumerate(columns):
                # Total Revenue
                CalculationFormula.objects.create(
                    tab=revenue_tab,
                    xbrl_format=xbrl_format,
                    target_field_key=f"rev_total_revenue_{col}",
                    formula_type="sum",
                    formula_description=f"Total Revenue ({col.replace('_', ' ').title()})",
                    source_fields=[
                        {"field_key": f"rev_revenue_recognised_at_a_point_in_time_properties_{col}", "weight": 1},
                        {"field_key": f"rev_revenue_recognised_at_a_point_in_time_goods_{col}", "weight": 1},
                        {"field_key": f"rev_revenue_recognised_at_a_point_in_time_services_{col}", "weight": 1},
                        {"field_key": f"rev_revenue_recognised_over_time_properties_{col}", "weight": 1},
                        {"field_key": f"rev_revenue_recognised_over_time_construction_contracts_{col}", "weight": 1},
                        {"field_key": f"rev_revenue_recognised_over_time_services_{col}", "weight": 1},
                        {"field_key": f"rev_revenue_others_{col}", "weight": 1},
                    ],
                    calculation_order=100 + i,
                    is_active=True
                )
                created_count += 1
            
            self.stdout.write(
                self.style.SUCCESS(f"  Created {created_count} calculations for {revenue_tab.label}")
            )
        
        self.stdout.write(self.style.SUCCESS('\n✓ Revenue calculations created for all formats!'))