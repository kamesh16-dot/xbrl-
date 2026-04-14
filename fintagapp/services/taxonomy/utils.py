from datetime import datetime
from fintagapp.models import Context, TaxonomyLabel, PresentationRole
import hashlib
import re



def is_xbrl_standard_role(role_uri: str) -> bool:
    """XBRL 2003 standard roles - never need roleRef"""
    return role_uri.startswith("http://www.xbrl.org/2003/role/")


def is_external_role(role_uri: str) -> bool:
    """
    Roles defined in external taxonomies (BizFinx, XBRL 2009).
    We should NOT emit roleRef for these - they resolve through imports.
    """
    return (
        "bizfinx.gov.sg" in role_uri or
        role_uri.startswith("http://www.xbrl.org/2009/role/")
    )


def get_all_used_roles(job):
    """Get ALL roles used across ALL linkbases"""
    from fintagapp.models import (
        CalculationRole, PresentationRole, PresentationNode,
        ConceptXBRLFormat, TaxonomyLabel
    )
    
    roles = set()
    
    allowed_concept_ids = set(
        ConceptXBRLFormat.objects
        .filter(xbrl_format=job.xbrl_format)
        .values_list("concept_id", flat=True)
    )
    
    if not allowed_concept_ids:
        return roles
    
    # Calculation roles
    for role in CalculationRole.objects.prefetch_related("arcs"):
        has_valid = any(
            arc.parent_concept_id in allowed_concept_ids and
            arc.child_concept_id in allowed_concept_ids and
            not arc.parent_concept.is_abstract and
            not arc.child_concept.is_abstract
            for arc in role.arcs.all()
        )
        if has_valid:
            roles.add(role.role_uri)
    
    # Presentation roles
    pres_role_ids = (
        PresentationNode.objects
        .filter(concept_id__in=allowed_concept_ids)
        .values_list("role_id", flat=True)
        .distinct()
    )
    for role in PresentationRole.objects.filter(id__in=pres_role_ids):
        roles.add(role.role_uri)
    
    # Label roles
    label_roles = (
        TaxonomyLabel.objects
        .filter(concept_id__in=allowed_concept_ids)
        .values_list("role", flat=True)
        .distinct()
    )
    for role_uri in label_roles:
        if not is_xbrl_standard_role(role_uri):
            roles.add(role_uri)
    
    return roles


def get_custom_only_roles(job):
    """Get only LOCAL/CUSTOM roles (not BizFinx or XBRL standard)"""
    all_roles = get_all_used_roles(job)
    return {
        r for r in all_roles 
        if not is_external_role(r) and not is_xbrl_standard_role(r)
    }


def get_custom_label_roles(job):
    """Get non-standard label roles"""
    return (
        TaxonomyLabel.objects
        .filter(concept__conceptxbrlformat__xbrl_format=job.xbrl_format)
        .exclude(role__startswith="http://www.xbrl.org/2003/role/")
        .values_list("role", flat=True)
        .distinct()
    )


def get_presentation_roles(job):
    """Get all presentation roles"""
    return (
        PresentationRole.objects
        .filter(presentationnode__concept__conceptxbrlformat__xbrl_format=job.xbrl_format)
        .values_list("role_uri", flat=True)
        .distinct()
    )


# ═══════════════════════════════════════════════════════
# Naming and ID helpers
# ═══════════════════════════════════════════════════════

def build_base_name(job):
    """Build XBRL filename: ce{entity}-{YYYYMMDD}"""
    context = Context.objects.filter(job=job).order_by("id").first()
    if not context:
        raise Exception("No context found for job")

    entity = context.entity_identifier or "UNKNOWN"

    if context.period_type == "duration" and context.end_date:
        date_value = context.end_date
    elif context.period_type == "instant" and context.instant_date:
        date_value = context.instant_date
    else:
        date_value = datetime.now().date()

    return f"ce{entity}-{date_value.strftime('%Y%m%d')}"


def slugify_role_id(label: str) -> str:
    """Convert label to valid NCName"""
    return re.sub(r'[^A-Za-z0-9_]', '', label)


def role_uri_to_id(role_uri: str) -> str:
    """Generate unique ID for role URI with hash"""
    digest = hashlib.sha1(role_uri.encode("utf-8")).hexdigest()[:10]
    base = slugify_role_id(role_uri.split("/")[-1])
    return f"{base}_{digest}"


def get_local_role_id(role_uri: str) -> str:
    """Generate ID for roles defined in LOCAL schema only"""
    role_name = role_uri.split("/")[-1]
    return re.sub(r'[^A-Za-z0-9_]', '', role_name)