from fintagapp.models import XBRLValidationRule, FormField

def get_mandatory_form_fields_for_job(job):
    if not job.xbrl_format:
        return FormField.objects.none()

    mandatory_rules = (
        XBRLValidationRule.objects
        .filter(
            xbrl_format=job.xbrl_format,
            is_mandatory=True
        )
        .select_related("taxonomy_concept")
    )

    taxonomy_concepts = [
        r.taxonomy_concept for r in mandatory_rules
    ]

    return (
        FormField.objects
        .filter(taxonomy_concept__in=taxonomy_concepts)
        .select_related("taxonomy_concept")
    )
