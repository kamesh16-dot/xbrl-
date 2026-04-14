from django.core.management.base import BaseCommand
from fintagapp.models import CalculationFormula, XBRLFormat  # Import XBRLFormat if needed


class Command(BaseCommand):
    help = 'Create calculation formulas for Intangible Assets tab'

    def add_arguments(self, parser):
        parser.add_argument('--tab-id', type=int, default=25, help='Tab ID')
        parser.add_argument('--xbrl-format-id', type=int, default=1, help='XBRL Format ID')

    def handle(self, *args, **options):
        TAB_ID = options['tab_id']
        XBRL_FORMAT_ID = options['xbrl_format_id']
        
        self.stdout.write(f"Creating calculations for Tab {TAB_ID}, XBRL Format {XBRL_FORMAT_ID}")
        
        # Delete existing calculations for this tab
        deleted = CalculationFormula.objects.filter(tab_id=TAB_ID).delete()
        self.stdout.write(f"Deleted {deleted[0]} existing calculations")
        
        columns = ['group_current', 'group_prev', 'company_current', 'company_prev']
        
        calculations = [
            {
                'target_base': 'intangible_gross_carrying_amount_at_end_of_period',
                'sources': [
                    {'base': 'intangible_gross_carrying_amount_at_beginning_of_period', 'weight': 1},
                    {'base': 'intangible_increase_decrease_through_exchange_differences_or_revaluation', 'weight': 1},
                    {'base': 'intangible_additions', 'weight': 1},
                    {'base': 'intangible_gross_disposals', 'weight': -1},
                    {'base': 'intangible_gross_other_changes', 'weight': 1},
                ],
                'description': 'Beginning + Exchange/Revaluation + Additions - Disposals + Other Changes',
                'order': 10
            },
            {
                'target_base': 'intangible_accumulated_depreciation_at_end',
                'sources': [
                    {'base': 'intangible_accumulated_depreciation_at_beginning', 'weight': 1},
                    {'base': 'intangible_exchange_revaluation_changes', 'weight': 1},
                    {'base': 'intangible_depreciation_recognised_in_profit_or_loss', 'weight': 1},
                    {'base': 'intangible_impairment_loss_recognised', 'weight': 1},
                    {'base': 'intangible_reversal_of_impairment_loss', 'weight': -1},
                    {'base': 'intangible_accum_disposals', 'weight': -1},
                    {'base': 'intangible_accum_other_changes', 'weight': 1},
                ],
                'description': 'Beginning + Exchange + Depreciation + Impairment - Reversal - Disposals + Other',
                'order': 20
            },
            {
                'target_base': 'intangible_net_book_value_at_beginning',
                'sources': [
                    {'base': 'intangible_gross_carrying_amount_at_beginning_of_period', 'weight': 1},
                    {'base': 'intangible_accumulated_depreciation_at_beginning', 'weight': -1},
                ],
                'description': 'Gross Carrying Amount (Beginning) - Accumulated Depreciation (Beginning)',
                'order': 30
            },
            {
                'target_base': 'intangible_net_book_value_at_end',
                'sources': [
                    {'base': 'intangible_gross_carrying_amount_at_end_of_period', 'weight': 1},
                    {'base': 'intangible_accumulated_depreciation_at_end', 'weight': -1},
                ],
                'description': 'Gross Carrying Amount (End) - Accumulated Depreciation (End)',
                'order': 40
            },
        ]
        
        created_count = 0
        
        for calc_def in calculations:
            for col_idx, column in enumerate(columns):
                target_field_key = f"{calc_def['target_base']}_{column}"
                
                source_fields_with_column = [
                    {
                        'field_key': f"{src['base']}_{column}",
                        'weight': src['weight']
                    }
                    for src in calc_def['sources']
                ]
                
                calc, created = CalculationFormula.objects.update_or_create(
                    tab_id=TAB_ID,
                    target_field_key=target_field_key,
                    defaults={
                        'source_fields': source_fields_with_column,
                        'formula_description': calc_def['description'],
                        'calculation_order': calc_def['order'] + col_idx,
                        'is_active': True,
                        'xbrl_format_id': XBRL_FORMAT_ID,  # ADD THIS!
                    }
                )
                
                action = "Created" if created else "Updated"
                self.stdout.write(f"✓ {action}: {target_field_key}")
                created_count += 1
        
        self.stdout.write(self.style.SUCCESS(f"\nTotal: {created_count} calculations created for Tab {TAB_ID}"))