import json
from django.core.management.base import BaseCommand
from fintagapp.models import (
    XBRLFormat, XBRLTabsByFormat, CalculationFormula, 
    TaxonomyConcept, CalculationDependency
)

# Complete calculation configuration
CALCULATION_CONFIG = {
    "statement_of_financial_position": {
    "tab_codes": ["21100000"],
    "calculations": [
        # =============================================================================
        # TOTAL CURRENT ASSETS (4 calculations - one per column)
        # =============================================================================
        {
            "target_field_key": "total_curr_assets_group_current",
            "formula_type": "sum",
            "formula_description": "Sum of all current assets (Group Current Period)",
            "calculation_order": 1,
            "source_fields": [
                {"field_key": "cash_and_bank_balances_curr_group_current", "weight": 1},
                {"field_key": "trade_and_other_receivables_curr_group_current", "weight": 1},
                {"field_key": "fin_assets_lease_receivables_curr_group_current", "weight": 1},
                {"field_key": "fin_assets_derivatives_curr_group_current", "weight": 1},
                {"field_key": "fin_assets_at_fair_value_through_profit_or_loss_curr_group_current", "weight": 1},
                {"field_key": "other_fin_assets_curr_group_current", "weight": 1},
                {"field_key": "inventories_development_properties_curr_group_current", "weight": 1},
                {"field_key": "inventories_others_curr_group_current", "weight": 1},
                {"field_key": "other_non_fin_assets_curr_group_current", "weight": 1},
                {"field_key": "nc_assets_or_disposal_groups_classified_as_held_for_sale_or_as_held_for_distribution_to_owners_group_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_curr_assets_group_prev",
            "formula_type": "sum",
            "formula_description": "Sum of all current assets (Group Previous Period)",
            "calculation_order": 2,
            "source_fields": [
                {"field_key": "cash_and_bank_balances_curr_group_prev", "weight": 1},
                {"field_key": "trade_and_other_receivables_curr_group_prev", "weight": 1},
                {"field_key": "fin_assets_lease_receivables_curr_group_prev", "weight": 1},
                {"field_key": "fin_assets_derivatives_curr_group_prev", "weight": 1},
                {"field_key": "fin_assets_at_fair_value_through_profit_or_loss_curr_group_prev", "weight": 1},
                {"field_key": "other_fin_assets_curr_group_prev", "weight": 1},
                {"field_key": "inventories_development_properties_curr_group_prev", "weight": 1},
                {"field_key": "inventories_others_curr_group_prev", "weight": 1},
                {"field_key": "other_non_fin_assets_curr_group_prev", "weight": 1},
                {"field_key": "nc_assets_or_disposal_groups_classified_as_held_for_sale_or_as_held_for_distribution_to_owners_group_prev", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_curr_assets_company_current",
            "formula_type": "sum",
            "formula_description": "Sum of all current assets (Company Current Period)",
            "calculation_order": 3,
            "source_fields": [
                {"field_key": "cash_and_bank_balances_curr_company_current", "weight": 1},
                {"field_key": "trade_and_other_receivables_curr_company_current", "weight": 1},
                {"field_key": "fin_assets_lease_receivables_curr_company_current", "weight": 1},
                {"field_key": "fin_assets_derivatives_curr_company_current", "weight": 1},
                {"field_key": "fin_assets_at_fair_value_through_profit_or_loss_curr_company_current", "weight": 1},
                {"field_key": "other_fin_assets_curr_company_current", "weight": 1},
                {"field_key": "inventories_development_properties_curr_company_current", "weight": 1},
                {"field_key": "inventories_others_curr_company_current", "weight": 1},
                {"field_key": "other_non_fin_assets_curr_company_current", "weight": 1},
                {"field_key": "nc_assets_or_disposal_groups_classified_as_held_for_sale_or_as_held_for_distribution_to_owners_company_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_curr_assets_company_prev",
            "formula_type": "sum",
            "formula_description": "Sum of all current assets (Company Previous Period)",
            "calculation_order": 4,
            "source_fields": [
                {"field_key": "cash_and_bank_balances_curr_company_prev", "weight": 1},
                {"field_key": "trade_and_other_receivables_curr_company_prev", "weight": 1},
                {"field_key": "fin_assets_lease_receivables_curr_company_prev", "weight": 1},
                {"field_key": "fin_assets_derivatives_curr_company_prev", "weight": 1},
                {"field_key": "fin_assets_at_fair_value_through_profit_or_loss_curr_company_prev", "weight": 1},
                {"field_key": "other_fin_assets_curr_company_prev", "weight": 1},
                {"field_key": "inventories_development_properties_curr_company_prev", "weight": 1},
                {"field_key": "inventories_others_curr_company_prev", "weight": 1},
                {"field_key": "other_non_fin_assets_curr_company_prev", "weight": 1},
                {"field_key": "nc_assets_or_disposal_groups_classified_as_held_for_sale_or_as_held_for_distribution_to_owners_company_prev", "weight": 1}
            ]
        },

        # =============================================================================
        # TOTAL NON-CURRENT ASSETS (4 calculations - one per column)
        # =============================================================================
        {
            "target_field_key": "total_nc_assets_group_current",
            "formula_type": "sum",
            "formula_description": "Sum of all non-current assets (Group Current Period)",
            "calculation_order": 5,
            "source_fields": [
                {"field_key": "trade_and_other_receivables_nc_group_current", "weight": 1},
                {"field_key": "fin_assets_lease_receivables_nc_group_current", "weight": 1},
                {"field_key": "fin_assets_derivatives_nc_group_current", "weight": 1},
                {"field_key": "fin_assets_at_fair_value_through_profit_or_loss_nc_group_current", "weight": 1},
                {"field_key": "other_fin_assets_nc_group_current", "weight": 1},
                {"field_key": "property_plant_and_equipment_nc_group_current", "weight": 1},
                {"field_key": "investment_properties_nc_group_current", "weight": 1},
                {"field_key": "goodwill_nc_group_current", "weight": 1},
                {"field_key": "intangible_assets_nc_group_current", "weight": 1},
                {"field_key": "investments_in_subsidiaries_joint_ventures_and_associates_nc_group_current", "weight": 1},
                {"field_key": "deferred_tax_assets_nc_group_current", "weight": 1},
                {"field_key": "other_non_fin_assets_nc_group_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_nc_assets_group_prev",
            "formula_type": "sum",
            "formula_description": "Sum of all non-current assets (Group Previous Period)",
            "calculation_order": 6,
            "source_fields": [
                {"field_key": "trade_and_other_receivables_nc_group_prev", "weight": 1},
                {"field_key": "fin_assets_lease_receivables_nc_group_prev", "weight": 1},
                {"field_key": "fin_assets_derivatives_nc_group_prev", "weight": 1},
                {"field_key": "fin_assets_at_fair_value_through_profit_or_loss_nc_group_prev", "weight": 1},
                {"field_key": "other_fin_assets_nc_group_prev", "weight": 1},
                {"field_key": "property_plant_and_equipment_nc_group_prev", "weight": 1},
                {"field_key": "investment_properties_nc_group_prev", "weight": 1},
                {"field_key": "goodwill_nc_group_prev", "weight": 1},
                {"field_key": "intangible_assets_nc_group_prev", "weight": 1},
                {"field_key": "investments_in_subsidiaries_joint_ventures_and_associates_nc_group_prev", "weight": 1},
                {"field_key": "deferred_tax_assets_nc_group_prev", "weight": 1},
                {"field_key": "other_non_fin_assets_nc_group_prev", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_nc_assets_company_current",
            "formula_type": "sum",
            "formula_description": "Sum of all non-current assets (Company Current Period)",
            "calculation_order": 7,
            "source_fields": [
                {"field_key": "trade_and_other_receivables_nc_company_current", "weight": 1},
                {"field_key": "fin_assets_lease_receivables_nc_company_current", "weight": 1},
                {"field_key": "fin_assets_derivatives_nc_company_current", "weight": 1},
                {"field_key": "fin_assets_at_fair_value_through_profit_or_loss_nc_company_current", "weight": 1},
                {"field_key": "other_fin_assets_nc_company_current", "weight": 1},
                {"field_key": "property_plant_and_equipment_nc_company_current", "weight": 1},
                {"field_key": "investment_properties_nc_company_current", "weight": 1},
                {"field_key": "goodwill_nc_company_current", "weight": 1},
                {"field_key": "intangible_assets_nc_company_current", "weight": 1},
                {"field_key": "investments_in_subsidiaries_joint_ventures_and_associates_nc_company_current", "weight": 1},
                {"field_key": "deferred_tax_assets_nc_company_current", "weight": 1},
                {"field_key": "other_non_fin_assets_nc_company_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_nc_assets_company_prev",
            "formula_type": "sum",
            "formula_description": "Sum of all non-current assets (Company Previous Period)",
            "calculation_order": 8,
            "source_fields": [
                {"field_key": "trade_and_other_receivables_nc_company_prev", "weight": 1},
                {"field_key": "fin_assets_lease_receivables_nc_company_prev", "weight": 1},
                {"field_key": "fin_assets_derivatives_nc_company_prev", "weight": 1},
                {"field_key": "fin_assets_at_fair_value_through_profit_or_loss_nc_company_prev", "weight": 1},
                {"field_key": "other_fin_assets_nc_company_prev", "weight": 1},
                {"field_key": "property_plant_and_equipment_nc_company_prev", "weight": 1},
                {"field_key": "investment_properties_nc_company_prev", "weight": 1},
                {"field_key": "goodwill_nc_company_prev", "weight": 1},
                {"field_key": "intangible_assets_nc_company_prev", "weight": 1},
                {"field_key": "investments_in_subsidiaries_joint_ventures_and_associates_nc_company_prev", "weight": 1},
                {"field_key": "deferred_tax_assets_nc_company_prev", "weight": 1},
                {"field_key": "other_non_fin_assets_nc_company_prev", "weight": 1}
            ]
        },

        # =============================================================================
        # TOTAL ASSETS (4 calculations - one per column)
        # =============================================================================
        {
            "target_field_key": "total_assets_group_current",
            "formula_type": "sum",
            "formula_description": "Total Current Assets + Total Non-Current Assets (Group Current)",
            "calculation_order": 9,
            "source_fields": [
                {"field_key": "total_curr_assets_group_current", "weight": 1},
                {"field_key": "total_nc_assets_group_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_assets_group_prev",
            "formula_type": "sum",
            "formula_description": "Total Current Assets + Total Non-Current Assets (Group Previous)",
            "calculation_order": 10,
            "source_fields": [
                {"field_key": "total_curr_assets_group_prev", "weight": 1},
                {"field_key": "total_nc_assets_group_prev", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_assets_company_current",
            "formula_type": "sum",
            "formula_description": "Total Current Assets + Total Non-Current Assets (Company Current)",
            "calculation_order": 11,
            "source_fields": [
                {"field_key": "total_curr_assets_company_current", "weight": 1},
                {"field_key": "total_nc_assets_company_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_assets_company_prev",
            "formula_type": "sum",
            "formula_description": "Total Current Assets + Total Non-Current Assets (Company Previous)",
            "calculation_order": 12,
            "source_fields": [
                {"field_key": "total_curr_assets_company_prev", "weight": 1},
                {"field_key": "total_nc_assets_company_prev", "weight": 1}
            ]
        },

        # =============================================================================
        # TOTAL CURRENT LIABILITIES (4 calculations - one per column)
        # =============================================================================
        {
            "target_field_key": "total_curr_liabilities_group_current",
            "formula_type": "sum",
            "formula_description": "Sum of all current liabilities (Group Current Period)",
            "calculation_order": 13,
            "source_fields": [
                {"field_key": "trade_and_other_payables_curr_group_current", "weight": 1},
                {"field_key": "loans_and_borrowings_curr_group_current", "weight": 1},
                {"field_key": "fin_liabs_derivatives_and_at_fair_value_through_profit_or_loss_curr_group_current", "weight": 1},
                {"field_key": "fin_liabs_lease_liabilities_curr_group_current", "weight": 1},
                {"field_key": "other_fin_liabs_curr_group_current", "weight": 1},
                {"field_key": "income_tax_liabilities_curr_group_current", "weight": 1},
                {"field_key": "provisions_curr_group_current", "weight": 1},
                {"field_key": "other_non_fin_liabs_curr_group_current", "weight": 1},
                {"field_key": "liabilities_included_in_disposal_groups_classified_as_held_for_sale_group_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_curr_liabilities_group_prev",
            "formula_type": "sum",
            "formula_description": "Sum of all current liabilities (Group Previous Period)",
            "calculation_order": 14,
            "source_fields": [
                {"field_key": "trade_and_other_payables_curr_group_prev", "weight": 1},
                {"field_key": "loans_and_borrowings_curr_group_prev", "weight": 1},
                {"field_key": "fin_liabs_derivatives_and_at_fair_value_through_profit_or_loss_curr_group_prev", "weight": 1},
                {"field_key": "fin_liabs_lease_liabilities_curr_group_prev", "weight": 1},
                {"field_key": "other_fin_liabs_curr_group_prev", "weight": 1},
                {"field_key": "income_tax_liabilities_curr_group_prev", "weight": 1},
                {"field_key": "provisions_curr_group_prev", "weight": 1},
                {"field_key": "other_non_fin_liabs_curr_group_prev", "weight": 1},
                {"field_key": "liabilities_included_in_disposal_groups_classified_as_held_for_sale_group_prev", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_curr_liabilities_company_current",
            "formula_type": "sum",
            "formula_description": "Sum of all current liabilities (Company Current Period)",
            "calculation_order": 15,
            "source_fields": [
                {"field_key": "trade_and_other_payables_curr_company_current", "weight": 1},
                {"field_key": "loans_and_borrowings_curr_company_current", "weight": 1},
                {"field_key": "fin_liabs_derivatives_and_at_fair_value_through_profit_or_loss_curr_company_current", "weight": 1},
                {"field_key": "fin_liabs_lease_liabilities_curr_company_current", "weight": 1},
                {"field_key": "other_fin_liabs_curr_company_current", "weight": 1},
                {"field_key": "income_tax_liabilities_curr_company_current", "weight": 1},
                {"field_key": "provisions_curr_company_current", "weight": 1},
                {"field_key": "other_non_fin_liabs_curr_company_current", "weight": 1},
                {"field_key": "liabilities_included_in_disposal_groups_classified_as_held_for_sale_company_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_curr_liabilities_company_prev",
            "formula_type": "sum",
            "formula_description": "Sum of all current liabilities (Company Previous Period)",
            "calculation_order": 16,
            "source_fields": [
                {"field_key": "trade_and_other_payables_curr_company_prev", "weight": 1},
                {"field_key": "loans_and_borrowings_curr_company_prev", "weight": 1},
                {"field_key": "fin_liabs_derivatives_and_at_fair_value_through_profit_or_loss_curr_company_prev", "weight": 1},
                {"field_key": "fin_liabs_lease_liabilities_curr_company_prev", "weight": 1},
                {"field_key": "other_fin_liabs_curr_company_prev", "weight": 1},
                {"field_key": "income_tax_liabilities_curr_company_prev", "weight": 1},
                {"field_key": "provisions_curr_company_prev", "weight": 1},
                {"field_key": "other_non_fin_liabs_curr_company_prev", "weight": 1},
                {"field_key": "liabilities_included_in_disposal_groups_classified_as_held_for_sale_company_prev", "weight": 1}
            ]
        },

        # =============================================================================
        # TOTAL NON-CURRENT LIABILITIES (4 calculations - one per column)
        # =============================================================================
        {
            "target_field_key": "total_nc_liabilities_group_current",
            "formula_type": "sum",
            "formula_description": "Sum of all non-current liabilities (Group Current Period)",
            "calculation_order": 17,
            "source_fields": [
                {"field_key": "trade_and_other_payables_nc_group_current", "weight": 1},
                {"field_key": "loans_and_borrowings_nc_group_current", "weight": 1},
                {"field_key": "fin_liabs_derivatives_and_at_fair_value_through_profit_or_loss_nc_group_current", "weight": 1},
                {"field_key": "fin_liabs_lease_liabilities_nc_group_current", "weight": 1},
                {"field_key": "other_fin_liabs_nc_group_current", "weight": 1},
                {"field_key": "deferred_tax_liabilities_nc_group_current", "weight": 1},
                {"field_key": "provisions_nc_group_current", "weight": 1},
                {"field_key": "other_non_fin_liabs_nc_group_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_nc_liabilities_group_prev",
            "formula_type": "sum",
            "formula_description": "Sum of all non-current liabilities (Group Previous Period)",
            "calculation_order": 18,
            "source_fields": [
                {"field_key": "trade_and_other_payables_nc_group_prev", "weight": 1},
                {"field_key": "loans_and_borrowings_nc_group_prev", "weight": 1},
                {"field_key": "fin_liabs_derivatives_and_at_fair_value_through_profit_or_loss_nc_group_prev", "weight": 1},
                {"field_key": "fin_liabs_lease_liabilities_nc_group_prev", "weight": 1},
                {"field_key": "other_fin_liabs_nc_group_prev", "weight": 1},
                {"field_key": "deferred_tax_liabilities_nc_group_prev", "weight": 1},
                {"field_key": "provisions_nc_group_prev", "weight": 1},
                {"field_key": "other_non_fin_liabs_nc_group_prev", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_nc_liabilities_company_current",
            "formula_type": "sum",
            "formula_description": "Sum of all non-current liabilities (Company Current Period)",
            "calculation_order": 19,
            "source_fields": [
                {"field_key": "trade_and_other_payables_nc_company_current", "weight": 1},
                {"field_key": "loans_and_borrowings_nc_company_current", "weight": 1},
                {"field_key": "fin_liabs_derivatives_and_at_fair_value_through_profit_or_loss_nc_company_current", "weight": 1},
                {"field_key": "fin_liabs_lease_liabilities_nc_company_current", "weight": 1},
                {"field_key": "other_fin_liabs_nc_company_current", "weight": 1},
                {"field_key": "deferred_tax_liabilities_nc_company_current", "weight": 1},
                {"field_key": "provisions_nc_company_current", "weight": 1},
                {"field_key": "other_non_fin_liabs_nc_company_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_nc_liabilities_company_prev",
            "formula_type": "sum",
            "formula_description": "Sum of all non-current liabilities (Company Previous Period)",
            "calculation_order": 20,
            "source_fields": [
                {"field_key": "trade_and_other_payables_nc_company_prev", "weight": 1},
                {"field_key": "loans_and_borrowings_nc_company_prev", "weight": 1},
                {"field_key": "fin_liabs_derivatives_and_at_fair_value_through_profit_or_loss_nc_company_prev", "weight": 1},
                {"field_key": "fin_liabs_lease_liabilities_nc_company_prev", "weight": 1},
                {"field_key": "other_fin_liabs_nc_company_prev", "weight": 1},
                {"field_key": "deferred_tax_liabilities_nc_company_prev", "weight": 1},
                {"field_key": "provisions_nc_company_prev", "weight": 1},
                {"field_key": "other_non_fin_liabs_nc_company_prev", "weight": 1}
            ]
        },

        # =============================================================================
        # TOTAL LIABILITIES (4 calculations - one per column)
        # =============================================================================
        {
            "target_field_key": "total_liabilities_group_current",
            "formula_type": "sum",
            "formula_description": "Total Current Liabilities + Total Non-Current Liabilities (Group Current)",
            "calculation_order": 21,
            "source_fields": [
                {"field_key": "total_curr_liabilities_group_current", "weight": 1},
                {"field_key": "total_nc_liabilities_group_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_liabilities_group_prev",
            "formula_type": "sum",
            "formula_description": "Total Current Liabilities + Total Non-Current Liabilities (Group Previous)",
            "calculation_order": 22,
            "source_fields": [
                {"field_key": "total_curr_liabilities_group_prev", "weight": 1},
                {"field_key": "total_nc_liabilities_group_prev", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_liabilities_company_current",
            "formula_type": "sum",
            "formula_description": "Total Current Liabilities + Total Non-Current Liabilities (Company Current)",
            "calculation_order": 23,
            "source_fields": [
                {"field_key": "total_curr_liabilities_company_current", "weight": 1},
                {"field_key": "total_nc_liabilities_company_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_liabilities_company_prev",
            "formula_type": "sum",
            "formula_description": "Total Current Liabilities + Total Non-Current Liabilities (Company Previous)",
            "calculation_order": 24,
            "source_fields": [
                {"field_key": "total_curr_liabilities_company_prev", "weight": 1},
                {"field_key": "total_nc_liabilities_company_prev", "weight": 1}
            ]
        },

        # =============================================================================
        # TOTAL EQUITY (4 calculations - one per column)
        # Note: Treasury shares have weight -1 (subtracted)
        # =============================================================================
        {
            "target_field_key": "total_equity_group_current",
            "formula_type": "sum",
            "formula_description": "Share Capital - Treasury Shares + Accumulated Profits + Other Reserves + NCI (Group Current)",
            "calculation_order": 25,
            "source_fields": [
                {"field_key": "share_capital_group_current", "weight": 1},
                {"field_key": "treasury_shares_group_current", "weight": -1},
                {"field_key": "accumulated_profits_group_current", "weight": 1},
                {"field_key": "other_reserves_attributable_to_owners_of_company_group_current", "weight": 1},
                {"field_key": "non_controlling_interests_group_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_equity_group_prev",
            "formula_type": "sum",
            "formula_description": "Share Capital - Treasury Shares + Accumulated Profits + Other Reserves + NCI (Group Previous)",
            "calculation_order": 26,
            "source_fields": [
                {"field_key": "share_capital_group_prev", "weight": 1},
                {"field_key": "treasury_shares_group_prev", "weight": -1},
                {"field_key": "accumulated_profits_group_prev", "weight": 1},
                {"field_key": "other_reserves_attributable_to_owners_of_company_group_prev", "weight": 1},
                {"field_key": "non_controlling_interests_group_prev", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_equity_company_current",
            "formula_type": "sum",
            "formula_description": "Share Capital - Treasury Shares + Accumulated Profits + Other Reserves + NCI (Company Current)",
            "calculation_order": 27,
            "source_fields": [
                {"field_key": "share_capital_company_current", "weight": 1},
                {"field_key": "treasury_shares_company_current", "weight": -1},
                {"field_key": "accumulated_profits_company_current", "weight": 1},
                {"field_key": "other_reserves_attributable_to_owners_of_company_company_current", "weight": 1},
                {"field_key": "non_controlling_interests_company_current", "weight": 1}
            ]
        },
        {
            "target_field_key": "total_equity_company_prev",
            "formula_type": "sum",
            "formula_description": "Share Capital - Treasury Shares + Accumulated Profits + Other Reserves + NCI (Company Previous)",
            "calculation_order": 28,
            "source_fields": [
                {"field_key": "share_capital_company_prev", "weight": 1},
                {"field_key": "treasury_shares_company_prev", "weight": -1},
                {"field_key": "accumulated_profits_company_prev", "weight": 1},
                {"field_key": "other_reserves_attributable_to_owners_of_company_company_prev", "weight": 1},
                {"field_key": "non_controlling_interests_company_prev", "weight": 1}
            ]
        }
    ]
},
}


class Command(BaseCommand):
    help = 'Load XBRL calculation formulas into database'
    
    def handle(self, *args, **options):
        # Get all XBRL formats
        xbrl_formats = XBRLFormat.objects.all()
        
        for xbrl_format in xbrl_formats:
            self.stdout.write(f"Processing format: {xbrl_format.code}")
            
            for section_name, section_config in CALCULATION_CONFIG.items():
                tab_codes = section_config.get('tab_codes', [])
                calculations = section_config.get('calculations', [])
                
                # Find matching tabs for this format
                matching_tabs = XBRLTabsByFormat.objects.filter(
                    xbrl_format=xbrl_format,
                    code__in=tab_codes
                )
                
                for tab in matching_tabs:
                    for calc in calculations:
                        formula, created = CalculationFormula.objects.update_or_create(
                            xbrl_format=xbrl_format,
                            tab=tab,
                            target_field_key=calc['target_field_key'],
                            defaults={
                                'formula_type': calc['formula_type'],
                                'source_fields': calc['source_fields'],
                                'formula_description': calc['formula_description'],
                                'calculation_order': calc['calculation_order'],
                                'is_active': True
                            }
                        )
                        
                        action = "Created" if created else "Updated"
                        self.stdout.write(
                            f"  {action}: {calc['target_field_key']}"
                        )
        
        # Create dependencies
        self.create_dependencies()
        
        self.stdout.write(
            self.style.SUCCESS('Successfully loaded all calculation formulas')
        )
    
    def create_dependencies(self):
        """Create calculation dependencies based on source fields"""
        formulas = CalculationFormula.objects.all()
        formula_map = {f.target_field_key: f for f in formulas}
        
        for formula in formulas:
            for source in formula.source_fields:
                source_key = source.get('field_key')
                if source_key in formula_map:
                    CalculationDependency.objects.get_or_create(
                        formula=formula,
                        depends_on=formula_map[source_key]
                    )