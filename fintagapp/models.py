from django.db import models
from django.core.validators import RegexValidator

class User(models.Model):
    username = models.CharField(max_length=100, unique=True)
    email = models.EmailField(max_length=150, unique=True)
    password_hash = models.TextField()
    role = models.CharField(max_length=30, default='user')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.username


class XBRLFormat(models.Model):
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=255)

    def __str__(self):
        return self.code



class FilingJob(models.Model):
    job_code = models.CharField(max_length=50, unique=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    entity_identifier = models.CharField(max_length=50)
    company_name = models.CharField(max_length=255, null=True, blank=True)
    financial_year = models.IntegerField()
    filing_type = models.CharField(max_length=30, null=True, blank=True)
    xbrl_format = models.ForeignKey(
        XBRLFormat,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    status = models.CharField(max_length=20, default='draft')
    progress_percentage = models.IntegerField(default=0)
    created_by = models.ForeignKey( User, related_name="filing_jobs_created", on_delete=models.CASCADE )
    updated_by = models.ForeignKey( User, related_name="filing_jobs_updated", on_delete=models.CASCADE )
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_deleted = models.BooleanField(default=False)

    class Meta:
        indexes = [
            models.Index(fields=['user']),
            models.Index(fields=['entity_identifier', 'financial_year']),
        ]

    def __str__(self):
        return self.job_code

class SourceDocument(models.Model):
    DOCUMENT_TYPES = (
        ('PDF', 'PDF'),
        ('XHTML', 'XHTML'),
        ('XSD', 'XSD'),
        ('EXCEL', 'EXCEL'),
    )

    job = models.ForeignKey(FilingJob, on_delete=models.CASCADE)
    document_type = models.CharField(max_length=20, choices=DOCUMENT_TYPES)
    file_name = models.TextField()
    file_path = models.TextField()
    status = models.CharField(max_length=20, default='uploaded')
    created_at = models.DateTimeField(auto_now_add=True)

class XHTMLNode(models.Model):
    job = models.ForeignKey(FilingJob, on_delete=models.CASCADE)
    document = models.ForeignKey(
        SourceDocument, on_delete=models.CASCADE, null=True, blank=True
    )
    page_no = models.IntegerField(null=True, blank=True)
    node_xpath = models.TextField(null=True, blank=True)
    raw_text = models.TextField(null=True, blank=True)
    normalized_text = models.TextField(null=True, blank=True)
    confidence_score = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

class TaxonomyConcept(models.Model):
    PERIOD_TYPES = (
        ('instant', 'Instant'),
        ('duration', 'Duration'),
    )

    taxonomy_prefix = models.CharField(max_length=20)
    taxonomy_code = models.CharField(max_length=150)
    label = models.TextField(null=True, blank=True)
    data_type = models.TextField(null=True, blank=True)
    balance_type = models.CharField(max_length=20, null=True, blank=True)
    period_type = models.CharField(
        max_length=10, choices=PERIOD_TYPES, null=True, blank=True
    )
    is_mandatory = models.BooleanField(default=False)
    is_abstract = models.BooleanField(default=False)

    substitution_group = models.CharField(
        max_length=100, null=True, blank=True
    )
    is_nillable = models.BooleanField(default=False)
    class Meta:
        unique_together = ('taxonomy_prefix', 'taxonomy_code')

    def __str__(self):
        return f"{self.taxonomy_prefix}:{self.taxonomy_code}"

class Dimension(models.Model):
    dimension_name = models.CharField(max_length=100)
    dimension_qname = models.TextField(unique=True)
    xbrl_format = models.ForeignKey( XBRLFormat,on_delete=models.SET_NULL,null=True,blank=True)

    def __str__(self):
        return self.dimension_name

class DimensionMember(models.Model):
    dimension = models.ForeignKey(Dimension, on_delete=models.CASCADE)
    member_name = models.TextField(null=True, blank=True)
    member_qname = models.TextField()

    class Meta:
        unique_together = ('dimension', 'member_qname')

    def __str__(self):
        return self.member_name or self.member_qname

class Context(models.Model):
    PERIOD_TYPES = (
        ('instant', 'Instant'),
        ('duration', 'Duration'),
    )

    job = models.ForeignKey(FilingJob, on_delete=models.CASCADE)
    context_code = models.CharField(max_length=100)
    entity_identifier = models.CharField(max_length=50)
    period_type = models.CharField(max_length=10, choices=PERIOD_TYPES)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    instant_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('job', 'context_code','period_type')
        indexes = [models.Index(fields=['job'])]

class ContextDimension(models.Model):
    context = models.ForeignKey(Context, on_delete=models.CASCADE)
    dimension = models.ForeignKey(Dimension, on_delete=models.CASCADE)
    member = models.ForeignKey(DimensionMember, on_delete=models.CASCADE)

    class Meta:
        unique_together = ('context', 'dimension')

class Unit(models.Model):
    unit_code = models.CharField(max_length=20, unique=True)
    unit_qname = models.TextField()

    def __str__(self):
        return self.unit_code

class ConceptMapping(models.Model):
    MAPPING_TYPES = (
        ('ai', 'AI'),
        ('manual', 'Manual'),
    )

    job = models.ForeignKey(FilingJob, on_delete=models.CASCADE)
    xhtml_node = models.OneToOneField(XHTMLNode, on_delete=models.CASCADE)
    taxonomy_concept = models.ForeignKey(
        TaxonomyConcept, on_delete=models.SET_NULL, null=True
    )
    mapping_type = models.CharField(max_length=20, choices=MAPPING_TYPES)
    confidence_score = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

class FormField(models.Model):
    field_name = models.CharField(max_length=500)   # Human label
    input_key = models.CharField(
    max_length=100,
    null=True,
    blank=True,
    db_index=True,
)


    taxonomy_concept = models.ForeignKey(
        TaxonomyConcept,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    is_editable = models.BooleanField(default=True)

class FormFieldValue(models.Model):
    SOURCES = (
        ('extracted', 'Extracted'),
        ('manual', 'Manual'),
    )

    job = models.ForeignKey(FilingJob, on_delete=models.CASCADE)
    form_field = models.ForeignKey(FormField, on_delete=models.CASCADE)
    context = models.ForeignKey(Context, on_delete=models.CASCADE)
    unit = models.ForeignKey(Unit, on_delete=models.CASCADE)
    extracted_from_node = models.ForeignKey(
        XHTMLNode, on_delete=models.SET_NULL, null=True, blank=True
    )
    value_text = models.TextField(null=True, blank=True)
    value_numeric = models.DecimalField(
        max_digits=20, decimal_places=2, null=True, blank=True
    )
    source = models.CharField(max_length=20, choices=SOURCES)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['job'])]

class XBRLFact(models.Model):
    job = models.ForeignKey(FilingJob, on_delete=models.CASCADE)
    taxonomy_concept = models.ForeignKey(TaxonomyConcept, on_delete=models.CASCADE)
    context = models.ForeignKey(Context, on_delete=models.CASCADE)
    unit = models.ForeignKey(Unit, on_delete=models.SET_NULL, null=True)
    value_text = models.TextField(null=True, blank=True)
    value_numeric = models.DecimalField(
        max_digits=20, decimal_places=2, null=True, blank=True
    )
    decimals = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['job'])]

class FactDimension(models.Model):
    fact = models.ForeignKey(XBRLFact, on_delete=models.CASCADE)
    dimension = models.ForeignKey(Dimension, on_delete=models.CASCADE)
    member = models.ForeignKey(DimensionMember, on_delete=models.CASCADE)

    class Meta:
        unique_together = ('fact', 'dimension')

class XBRLInstance(models.Model):
    STATUSES = (
        ('generated', 'Generated'),
        ('validated', 'Validated'),
        ('submitted', 'Submitted'),
    )

    job = models.ForeignKey(FilingJob, on_delete=models.CASCADE)
    instance_file_path = models.TextField()
    status = models.CharField(max_length=20, choices=STATUSES)
    created_at = models.DateTimeField(auto_now_add=True)

class AuditLog(models.Model):
    ACTIONS = (
        ('insert', 'Insert'),
        ('update', 'Update'),
        ('delete', 'Delete'),
    )

    job = models.ForeignKey(FilingJob, on_delete=models.CASCADE, null=True)
    entity_type = models.CharField(max_length=50)
    entity_id = models.BigIntegerField()
    action = models.CharField(max_length=20, choices=ACTIONS)
    old_value = models.JSONField(null=True, blank=True)
    new_value = models.JSONField(null=True, blank=True)
    updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    updated_at = models.DateTimeField(auto_now_add=True)

class TaxonomyLabel(models.Model):
    concept = models.ForeignKey(
        "TaxonomyConcept",
        on_delete=models.CASCADE,
        related_name="labels"
    )
    role = models.CharField(max_length=255)
    language = models.CharField(max_length=20, default="en")
    label = models.TextField()

    class Meta:
        unique_together = ("concept", "role", "language")

    def __str__(self):
        return f"{self.concept.taxonomy_code} [{self.role}]"

class PresentationRole(models.Model):
    role_uri = models.CharField(max_length=255, unique=True)
    definition = models.TextField(blank=True)
    schema_location = models.CharField(max_length=500, blank=True, default='')

class PresentationNode(models.Model):
    role = models.ForeignKey(PresentationRole, on_delete=models.CASCADE)
    concept = models.ForeignKey(TaxonomyConcept, on_delete=models.CASCADE)

    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.CASCADE
    )

    order = models.DecimalField(max_digits=10, decimal_places=5, default=0)
    preferred_label = models.CharField(max_length=255, blank=True)

    class Meta:
        unique_together = ("role", "concept", "parent")
        ordering = ["order"]


class FilingJobFieldValue(models.Model):
    filing_job = models.ForeignKey(
        FilingJob,
        on_delete=models.CASCADE,
        related_name="field_values"
    )
    field_key = models.CharField(max_length=200)
    field_value = models.TextField(blank=True, null=True)

    class Meta:
        unique_together = ("filing_job", "field_key")

class XBRLValidationRule(models.Model):
    xbrl_format = models.ForeignKey(
        XBRLFormat, on_delete=models.CASCADE
    )
    taxonomy_concept = models.ForeignKey(
        TaxonomyConcept, on_delete=models.CASCADE
    )

    is_mandatory = models.BooleanField(default=False)

    severity = models.CharField(
        max_length=20,
        choices=(("error", "Error"), ("warning", "Warning")),
        default="error"
    )

    reference_text = models.TextField(
        null=True, blank=True
    )

    class Meta:
        unique_together = ("xbrl_format", "taxonomy_concept")


class XBRLTabsByFormat(models.Model):
    xbrl_format = models.ForeignKey(
        XBRLFormat, on_delete=models.CASCADE
    )
    code = models.CharField(max_length=20)
    label=models.TextField(blank=True, null=True)
    slug = models.SlugField(max_length=120, blank=True)
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["display_order"]


class CalculationType(models.Model):
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=255)

    def __str__(self):
        return self.code


class CalculationRole(models.Model):
    role_uri = models.CharField(max_length=255)
    definition = models.TextField(blank=True)

    calc_type = models.ForeignKey(
        CalculationType,
        on_delete=models.CASCADE,
        related_name="calculation_roles"
    )

    class Meta:
        unique_together = ("role_uri", "calc_type")

    def __str__(self):
        return f"{self.calc_type.code} | {self.role_uri}"


class CalculationArc(models.Model):
    role = models.ForeignKey(
        CalculationRole,
        on_delete=models.CASCADE,
        related_name="arcs"
    )

    parent_concept = models.ForeignKey(
        TaxonomyConcept,
        on_delete=models.CASCADE,
        related_name="calculation_parent_arcs"
    )

    child_concept = models.ForeignKey(
        TaxonomyConcept,
        on_delete=models.CASCADE,
        related_name="calculation_child_arcs"
    )

    weight = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        help_text="Usually 1 or -1"
    )

    order = models.DecimalField(
        max_digits=10,
        decimal_places=5,
        default=0
    )

    class Meta:
        unique_together = (
            "role",
            "parent_concept",
            "child_concept",
        )
        ordering = ["order"]

    def __str__(self):
        return (
            f"{self.parent_concept} "
            f"({self.weight}) → {self.child_concept}"
        )
    
class ConceptXBRLFormat(models.Model):
    concept = models.ForeignKey(
        TaxonomyConcept,
        on_delete=models.CASCADE
    )
    xbrl_format = models.ForeignKey(
        XBRLFormat,
        on_delete=models.CASCADE
    )

    class Meta:
        unique_together = ("concept", "xbrl_format")

class Hypercube(models.Model):
    role = models.ForeignKey(PresentationRole, on_delete=models.CASCADE)
    concept = models.ForeignKey(TaxonomyConcept, on_delete=models.CASCADE)

class HypercubeDimension(models.Model):
    hypercube = models.ForeignKey(Hypercube, on_delete=models.CASCADE)
    dimension = models.ForeignKey(Dimension, on_delete=models.CASCADE)


class CalculationFormula(models.Model):
    FORMULA_TYPES = (
        ('sum', 'Sum of Fields'),
        ('subtract', 'Subtraction'),
        ('custom', 'Custom Formula'),
    )
    
    xbrl_format = models.ForeignKey(
        'XBRLFormat',
        on_delete=models.CASCADE,
        related_name='calculation_formulas'
    )
    tab = models.ForeignKey(
        'XBRLTabsByFormat',
        on_delete=models.CASCADE,
        related_name='calculations',
        null=True,
        blank=True
    )
    target_field_key = models.CharField(
        max_length=200,
        help_text="The field_key of the input that shows the result"
    )
    target_concept = models.ForeignKey(
        'TaxonomyConcept',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='target_calculations'
    )
    
    formula_type = models.CharField(
        max_length=20,
        choices=FORMULA_TYPES,
        default='sum'
    )
    source_fields = models.JSONField(
        default=list,
        help_text="List of source fields with weights"
    )
    formula_description = models.TextField(
        blank=True,
        help_text="Human readable formula like: A + B - C"
    )
    calculation_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    
    class Meta:
        unique_together = ('xbrl_format', 'target_field_key','tab')
        ordering = ['calculation_order']
    
    def __str__(self):
        return f"{self.target_field_key} = {self.formula_description}"


class CalculationDependency(models.Model):
    formula = models.ForeignKey(
        CalculationFormula,
        on_delete=models.CASCADE,
        related_name='dependencies'
    )
    depends_on = models.ForeignKey(
        CalculationFormula,
        on_delete=models.CASCADE,
        related_name='dependents'
    )
    
    class Meta:
        unique_together = ('formula', 'depends_on')


class CalculationValidationResult(models.Model):
    job = models.ForeignKey(
        'FilingJob',
        on_delete=models.CASCADE,
        related_name='calculation_validations'
    )
    formula = models.ForeignKey(
        CalculationFormula,
        on_delete=models.CASCADE
    )
    expected_value = models.DecimalField(
        max_digits=20,
        decimal_places=2,
        null=True
    )
    actual_value = models.DecimalField(
        max_digits=20,
        decimal_places=2,
        null=True
    )
    is_valid = models.BooleanField(default=False)
    difference = models.DecimalField(
        max_digits=20,
        decimal_places=2,
        null=True
    )
    validated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        unique_together = ('job', 'formula')


class XBRLFootnote(models.Model):
    job = models.ForeignKey(FilingJob, on_delete=models.CASCADE)

    concept = models.ForeignKey(
        TaxonomyConcept,
        on_delete=models.CASCADE
    )

    context = models.ForeignKey(Context, on_delete=models.CASCADE)

    note_number = models.CharField(max_length=20, blank=True,null=True)
    title = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)


class FootnoteLineItem(models.Model):
    footnote = models.ForeignKey(
        XBRLFootnote,
        on_delete=models.CASCADE,
        related_name="lines"
    )

    label = models.TextField()
    group_current = models.DecimalField(max_digits=20, decimal_places=2, null=True, blank=True)
    group_previous = models.DecimalField(max_digits=20, decimal_places=2, null=True, blank=True)
    company_current = models.DecimalField(max_digits=20, decimal_places=2, null=True, blank=True)
    company_previous = models.DecimalField(max_digits=20, decimal_places=2, null=True, blank=True)
    order = models.IntegerField(default=0)

class Currency(models.Model):
    code = models.CharField(max_length=10, unique=True)   # e.g., USD
    name = models.CharField(max_length=100)               # e.g., US Dollar
    symbol = models.CharField(max_length=10, blank=True, null=True)  # optional
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['code']

    def __str__(self):
        return f"{self.code} - {self.name}"