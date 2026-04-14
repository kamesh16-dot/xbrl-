from datetime import date
from ..models import Context,Unit,XHTMLNode
import pdfplumber
import re

def topological_sort(formulas):
    graph = {}
    in_degree = {}

    for f in formulas:
        target = f.target_field_key
        in_degree.setdefault(target, 0)

        for src in f.source_fields:
            s = src["field_key"]

            graph.setdefault(s, []).append(target)
            in_degree[target] = in_degree.get(target, 0) + 1

    queue = [k for k in in_degree if in_degree[k] == 0]
    order = []

    while queue:
        node = queue.pop(0)
        order.append(node)

        for neighbor in graph.get(node, []):
            in_degree[neighbor] -= 1
            if in_degree[neighbor] == 0:
                queue.append(neighbor)

    return order

def normalize_xbrl_datatype(dt):
    if not dt:
        return ""

    dt = dt.lower().strip()

    if ":" in dt:
        dt = dt.split(":")[-1]

    return dt

def normalize_text(text):
    text = text.replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()

def extract_pdf_text(job, source_doc):
    with pdfplumber.open(source_doc.file_path) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            raw_text = page.extract_text()

            if not raw_text:
                continue

            XHTMLNode.objects.create(
                job=job,
                document=source_doc,
                page_no=page_no,
                node_xpath=None,              
                raw_text=raw_text,
                normalized_text=normalize_text(raw_text),
                confidence_score=None,
            )

def get_default_context(job):
    context, _ = Context.objects.get_or_create(
        job=job,
        context_code="CURRENT_PERIOD",
        defaults={
            "entity_identifier": job.entity_identifier,
            "period_type": "duration",
            "start_date": date(job.financial_year, 1, 1),
            "end_date": date(job.financial_year, 12, 31),
        }
    )
    return context


def get_na_unit():
    unit, _ = Unit.objects.get_or_create(
        unit_code="NA",
        defaults={"unit_qname": "xbrli:pure"}
    )
    return unit

def get_current_job(request):
    from django.shortcuts import get_object_or_404
    from fintagapp.models import FilingJob

    job_id = None

    job_id = request.POST.get("filing_job_id")

    if not job_id:
        job_id = request.GET.get("job_id")

    if not job_id:
        job_id = request.session.get("current_job_id")

    if job_id:
        job = get_object_or_404(FilingJob, id=job_id)
        request.session["current_job_id"] = job.id
        return job
    if request.user.is_authenticated:
        job = FilingJob.objects.filter(user=request.user).order_by("-created_at").first()

        if job:
            request.session["current_job_id"] = job.id
            return job

    raise Exception("❌ No active FilingJob found")