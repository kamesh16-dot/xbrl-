from decimal import Decimal, InvalidOperation
from django.db import transaction

from fintagapp.models import (
    FilingJobFieldValue,
    FormField,
    Context,
    Unit,
    XBRLFact
)


def get_or_create_default_context(job):
    """
    Default FY duration context
    """
    return Context.objects.get_or_create(
        job=job,
        context_code=f"FY{job.financial_year}",
        defaults={
            "entity_identifier": job.entity_identifier,
            "period_type": "duration",
            "start_date": f"{job.financial_year - 1}-04-01",
            "end_date": f"{job.financial_year}-03-31",
        }
    )[0]


def get_or_create_inr_unit():
    """
    INR monetary unit
    """
    return Unit.objects.get_or_create(
        unit_code="INR",
        defaults={"unit_qname": "iso4217:INR"}
    )[0]


@transaction.atomic
def promote_job_to_xbrl(job):
    """
    Converts FilingJobFieldValue → XBRLFact
    Idempotent & safe
    """

    context = get_or_create_default_context(job)
    inr_unit = get_or_create_inr_unit()

    raw_values = (
        FilingJobFieldValue.objects
        .filter(filing_job=job)
        .exclude(field_value__isnull=True)
        .exclude(field_value="")
    )

    created = 0
    for raw in raw_values:

        # ✅ STRICT STRING MAPPING
        form_field = (
            FormField.objects
            .filter(field_name=raw.field_key)
            .select_related("taxonomy_concept")
            .first()
        )

        if not form_field or not form_field.taxonomy_concept:
            print("ssfs")
            continue

        concept = form_field.taxonomy_concept

        value_text = None
        value_numeric = None
        unit = None
        decimals = None

        try:
            value_numeric = Decimal(str(raw.field_value).strip())
            unit = inr_unit
            decimals = 0
        except (InvalidOperation, ValueError):
            value_text = str(raw.field_value).strip()
        print("it happened")
        _, was_created = XBRLFact.objects.update_or_create(
            job=job,
            taxonomy_concept=concept,
            context=context,
            defaults={
                "unit": unit,
                "value_numeric": value_numeric,
                "value_text": value_text,
                "decimals": decimals,
            }
        )

        if was_created:
            created += 1

    return created
