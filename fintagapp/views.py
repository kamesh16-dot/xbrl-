import os, datetime, threading, re, fitz, json, time
from django.http import FileResponse, Http404
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from decimal import Decimal, InvalidOperation
from django.shortcuts import render, redirect,get_object_or_404
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.http import require_http_methods,require_POST
from django.views.decorators.csrf import csrf_exempt
from django.utils.dateparse import parse_date
from django.utils import timezone
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.http import HttpResponse,JsonResponse
from django.contrib import messages
from django.conf import settings
from django.db.models import Q
from django.db import transaction
from django.db.models.functions import TruncMonth
from django.db.models import Count,F
from django.core.cache import cache

from .services.taxonomy.package_service import TaxonomyPackageService
from fintagapp.models import (
    User,
    FilingJob,
    SourceDocument,
    XHTMLNode,
    Context,
    Unit,
    XBRLFact,
    FormField,
    FormFieldValue,
    FilingJobFieldValue,
    TaxonomyConcept,
    XBRLFormat,
    XBRLValidationRule,
    XBRLTabsByFormat,
    CalculationValidationResult,
    CalculationFormula,
    PresentationNode,
    DimensionMember,
    ContextDimension,
    FootnoteLineItem,
    XBRLFootnote

)
from .utils.utils import get_default_context,get_na_unit,normalize_xbrl_datatype,topological_sort,get_current_job
from .services.taxonomy.rtf_helper import html_to_rtf_ascii
from .utils.cache import simple_cache
from .decorators.decorators import login_required
from converter_extracter.pdf_to_xhtml_v20 import pdf_to_xhtml
from converter_extracter.extract_data import extract_financial_data
from converter_extracter.mapping_config import FIELD_MAPPING,INS_FIELD_MAPPING
from htmlvaladiator.sofp_ai_extractor import extract_sofp_ai_data
from htmlvaladiator.incomestatement import extract_income_statement_ai_data
from .constants import FILING_FIELD_MAP,TEXT_TYPES,BOOLEAN_TYPES,DATE_TYPES,NUMERIC_TYPES

#Html views
def login_view(request):
    if request.method == 'POST':
        email = request.POST.get('email')
        password = request.POST.get('password')

        try:
            user = User.objects.get(Q(email=email) | Q(username=email))
            if password==user.password_hash:
                request.session['user_id'] = user.id
                request.session['user_role'] = user.role
                return redirect('upload_view')
            else:
                messages.error(request, "Invalid email or password")
        
        except User.DoesNotExist:
            messages.error(request, "Invalid email or password")
    return render(request, 'fintagapp/login.html')

@login_required

def upload_view(request):
    xbrl_formats = XBRLFormat.objects.all().order_by('id')
    return render(request, 'fintagapp/upload.html', {'xbrl_formats': xbrl_formats})


@login_required
@xframe_options_exempt
def edit_xhtml(request, job_id):
    job = get_object_or_404(FilingJob, id=job_id)
    xhtml_doc = SourceDocument.objects.filter(job=job, document_type="XHTML").first()
    
    if not xhtml_doc or not os.path.exists(xhtml_doc.file_path):
        return HttpResponse("XHTML not found", status=404)
        
    with open(xhtml_doc.file_path, "r", encoding="utf-8") as f:
        content = f.read()
        
    return render(request, "fintagapp/filings/edit_xhtml.html", {
        "job": job,
        "content": content
    })


@login_required
def filing_jobs(request):
    PROCESSING_STATUSES = ['process', 'validating']
 
    base_qs = FilingJob.objects.filter(is_deleted=False).select_related(
        'created_by', 'updated_by'
    )

    tab_counts = {
        'all':        base_qs.count(),
        'draft':      base_qs.filter(status='draft').count(),
        'processing': base_qs.filter(status__in=PROCESSING_STATUSES).count(),
        'submitted':  base_qs.filter(status='submitted').count(),
        'error':      base_qs.filter(status='error').count(),
    }
 
    status_filter = request.GET.get('status', 'all').lower()
    if status_filter == 'processing':
        base_qs = base_qs.filter(status__in=PROCESSING_STATUSES)
    elif status_filter in ('draft', 'submitted', 'error'):
        base_qs = base_qs.filter(status=status_filter)
    search_query = request.GET.get('search', '').strip()
    if search_query:
        base_qs = base_qs.filter(
            Q(company_name__icontains=search_query) |
            Q(entity_identifier__icontains=search_query)
        )
 
    sort_map = {
        'company': 'company_name',
        'year':    'financial_year',
        'status':  'status',
        'created': 'created_at',
        'updated': 'updated_at',
    }
    sort_col = request.GET.get('sort', 'updated')
    sort_dir = request.GET.get('dir', 'desc')
    sort_field = sort_map.get(sort_col, 'updated_at')
    if sort_dir == 'asc':
        base_qs = base_qs.order_by(sort_field)
    else:
        base_qs = base_qs.order_by(f'-{sort_field}')
 
    page_size = request.GET.get('page_size', 10)
    try:
        page_size = int(page_size)
        if page_size not in [10, 25, 50, 100]:
            page_size = 10
    except (ValueError, TypeError):
        page_size = 10
 
    paginator = Paginator(base_qs, page_size)
    page = request.GET.get('page', 1)
    try:
        page_obj = paginator.page(page)
    except PageNotAnInteger:
        page_obj = paginator.page(1)
    except EmptyPage:
        page_obj = paginator.page(paginator.num_pages)
 
    context = {
        'page_obj':      page_obj,
        'total_count':   paginator.count,
        'page_size':     page_size,
        'tab_counts':    tab_counts,
        'status_filter': status_filter,
        'search_query':  search_query,
        'sort_col':      sort_col,
        'sort_dir':      sort_dir,
    }
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        from django.utils.timesince import timesince
        now = timezone.now()

        def _timesince(dt):
            return timesince(dt, now) + ' ago'

        rows = []
        for job in page_obj:
            rows.append({
                'id':           job.id,
                'company_name': job.company_name or '—',
                'entity_id':    job.entity_identifier,
                'year':         job.financial_year,
                'status':       job.status,
                'progress':     job.progress_percentage,
                'created_by':   job.created_by.username,
                'created_at':   _timesince(job.created_at),
                'updated_by':   job.updated_by.username,
                'updated_at':   _timesince(job.updated_at),
            })

        return JsonResponse({
            'rows':          rows,
            'total_count':   paginator.count,
            'tab_counts':    tab_counts,
            'has_previous':  page_obj.has_previous(),
            'has_next':      page_obj.has_next(),
            'page_number':   page_obj.number,
            'num_pages':     paginator.num_pages,
            'start_index':   page_obj.start_index(),
            'end_index':     page_obj.end_index(),
        })
    return render(request, 'fintagapp/filings/filing_job_list.html', context)
   
@login_required
def filing_job_form(request, job_id):
    filing_job = FilingJob.objects.get(id=job_id, is_deleted=False)

    if not filing_job.xbrl_format:
        filing_job.xbrl_format = XBRLFormat.objects.filter(code="Full XBRL").first()
        filing_job.save(update_fields=["xbrl_format"])

    tabs = (
        XBRLTabsByFormat.objects
        .filter(xbrl_format=filing_job.xbrl_format)
        .order_by("display_order")
    )
    mandatory_concepts = set(
        XBRLValidationRule.objects.filter(
            xbrl_format=filing_job.xbrl_format,
            is_mandatory=True
        ).values_list("taxonomy_concept_id", flat=True)
    )
    mandatory_fields = {
        f.input_key: True
        for f in FormField.objects.filter(
            taxonomy_concept_id__in=mandatory_concepts
        ).exclude(input_key__isnull=True)
    }

    values = {
        fv.field_key: fv.field_value
        for fv in filing_job.field_values.all()
    }
    pdf_doc = SourceDocument.objects.filter(
        job=filing_job,
        document_type='PDF'
    ).order_by('-created_at').first()

    from django.urls import reverse
    pdf_path = reverse('serve_pdf', args=[job_id]) if pdf_doc else None
    nature= values.get('financial_statement_nature') or 'consolidated'
    return render(
        request,
        "fintagapp/filing-forms/form.html",
        {
            "filing_job": filing_job,
            "values": values,
            "tabs": tabs,
            "mandatory_fields": mandatory_fields,
            "nature":nature,
            "pdf_path": pdf_path
        }
    )


@login_required
def dashboard(request):
    return render(request, 'fintagapp/dashboard.html')

#Helper apis
@login_required
def logout_view(request):
    request.session.flush()
    return redirect('login')

@login_required
def upload_pdf(request):
    if request.method != "POST":
        return redirect("upload")

    uploaded_file = request.FILES.get("file")
    if not uploaded_file:
        return redirect("upload")
    user = User.objects.get(id=1)
    calc_type_id = request.POST.get("calculation_type_id")
    
    company_name = request.POST.get("company_name", "").strip() or None
    entity_identifier = request.POST.get("uen", "").strip() or "UNKNOWN"
    
    year_end_str = request.POST.get("year_end", "").strip()
    financial_year = timezone.now().year
    if year_end_str and year_end_str.isdigit():
        financial_year = int(year_end_str)
    
    job = FilingJob.objects.create(
        job_code=f"JOB-{timezone.now().strftime('%Y%m%d%H%M%S')}",
        user=user,
        created_by=user,
        updated_by=user,
        entity_identifier=entity_identifier,
        company_name=company_name,
        financial_year=financial_year,
        xbrl_format_id=calc_type_id,
        status="process",
        progress_percentage=5,
    )

    upload_dir = os.path.join(settings.MEDIA_ROOT, "pdfs")
    os.makedirs(upload_dir, exist_ok=True)

    file_path = os.path.join(upload_dir, uploaded_file.name)

    with open(file_path, "wb+") as destination:
        for chunk in uploaded_file.chunks():
            destination.write(chunk)

    source_doc = SourceDocument.objects.create(
        job=job,
        document_type="PDF",
        file_name=uploaded_file.name,
        file_path=file_path,
        status="uploaded",
    )

    xhtml_dir = os.path.join(settings.BASE_DIR, "fintagapp", "XHTML")
    os.makedirs(xhtml_dir, exist_ok=True)
    xhtml_filename = f"{os.path.splitext(uploaded_file.name)[0]}.xhtml"
    xhtml_path = os.path.join(xhtml_dir, xhtml_filename)

    thread = threading.Thread(
        target=process_filing_background,
        args=(job.id, file_path, xhtml_path, xhtml_filename)
    )
    thread.daemon = True
    thread.start()

    return redirect("filing_jobs")

def process_filing_background(job_id, file_path, xhtml_path, xhtml_filename):
    from django.db import connection
    connection.close()
    
    cache_key = f'job_progress_{job_id}'
    
    job = FilingJob.objects.get(id=job_id)
    job.status = "process"
    job.progress_percentage = 10 
    job.save(update_fields=["status", "progress_percentage"])
    simple_cache.delete(cache_key)

    def progress_callback(pct, *args):
        # pct is the first positional argument
        # msg is the second positional argument if provided
        msg = args[0] if args else "Processing..."
        
        # Map 0-100% from converter to 10-85% in overall job
        current_pct = 10 + int(pct * 0.75)
        job.progress_percentage = current_pct
        job.save(update_fields=["progress_percentage"])
        simple_cache.set(cache_key, {"status": job.status, "progress": current_pct, "message": msg}, timeout=10)

    try:
        pdf_to_xhtml(file_path, xhtml_path, progress_callback=progress_callback)
        
        SourceDocument.objects.create(
            job=job,
            document_type="XHTML",
            file_name=xhtml_filename,
            file_path=xhtml_path,
            status="converted",
        )

        job.progress_percentage = 85
        job.status = "validating"
        job.save(update_fields=["progress_percentage", "status"])
        simple_cache.set(cache_key, {"status": job.status, "progress": 85, "message": "Validating extracted data..."}, timeout=10)

        # Validation heartbeat (85% to 94%)
        hb_stop = threading.Event()
        def validation_hb():
            curr = 85
            while not hb_stop.is_set() and curr < 94:
                time.sleep(4)
                if not hb_stop.is_set():
                    curr += 1
                    job.progress_percentage = curr
                    job.save(update_fields=["progress_percentage"])
                    simple_cache.set(cache_key, {"status": job.status, "progress": curr, "message": "Validating extracted data..."}, timeout=10)
        
        # Set OpenAI key from settings for the LLM components
        if hasattr(settings, "OPENAI_API_KEY") and settings.OPENAI_API_KEY:
            os.environ["OPENAI_API_KEY"] = settings.OPENAI_API_KEY
            
        hb_thread = threading.Thread(target=validation_hb)
        hb_thread.daemon = True
        hb_thread.start()

        # Standard mapping must be available even if ensemble logic fails
        from converter_extracter.mapping_config import FIELD_MAPPING, INS_FIELD_MAPPING
        mapping = INS_FIELD_MAPPING if job.xbrl_format and job.xbrl_format.id in [1, 2] else FIELD_MAPPING

        try:
            from converter_extracter.ensemble import run_on_existing_project
            
            with open(xhtml_path, 'r', encoding='utf-8') as f:
                xhtml_text = f.read()

            # -- 1. Run New Ensemble Pipeline --
            print("--- Starting Ensemble Pipeline Extraction ---")
            ensemble_output = run_on_existing_project(
                xhtml_text=xhtml_text,
                source_file=xhtml_filename,
                field_mapping=mapping
            )

            # Determine max year across all extracted items correctly to label 'current' vs 'prev'
            all_years = []
            for sec in ensemble_output.sections:
                for item in sec.line_items:
                    if item.year and item.year != "single":
                        all_years.append(item.year)
            max_year = max(all_years) if all_years else None

            ensemble_mapped_keys = set()
            if ensemble_output and ensemble_output.sections:
                for section in ensemble_output.sections:
                    for item in section.line_items:
                        if not item.xbrl_key or item.xbrl_key not in mapping:
                            continue
                        
                        # Fix column/year specific keys
                        base_key = item.xbrl_key.lower()
                        for suffix in [" company current", " company prev", " group current", " group prev"]:
                            if base_key.endswith(suffix):
                                base_key = base_key[:-len(suffix)]
                                break
                        
                        suffix = ""
                        col = " company" if item.column.lower() == "company" else " group" if item.column.lower() == "group" else " company"
                        yr_suffix = " current" if str(item.year) == str(max_year) else " prev"
                        
                        final_raw_key = None
                        # find original casing
                        for k in mapping.keys():
                            if k.lower().startswith(base_key) and k.lower().endswith(col + yr_suffix):
                                final_raw_key = k
                                break
                        
                        db_key = mapping.get(final_raw_key) if final_raw_key else mapping.get(item.xbrl_key)
                        if db_key and item.value is not None:
                            # Save to Database
                            FilingJobFieldValue.objects.update_or_create(
                                filing_job=job,
                                field_key=db_key,
                                defaults={"field_value": str(item.value)}
                            )
                            ensemble_mapped_keys.add(db_key)

                        if db_key and item.note_ref:
                            # Map Note reference 
                            note_db_key = db_key.replace("_current", "_note").replace("_prev", "_note").replace("_company", "").replace("_group", "")
                            FilingJobFieldValue.objects.update_or_create(
                                filing_job=job,
                                field_key=note_db_key,
                                defaults={"field_value": str(item.note_ref)}
                            )
        finally:
            hb_stop.set()
            hb_thread.join(timeout=1)

            # -- 2. Run Old Fallback Pipeline --
            print("--- Running Fallback Extraction ---")
            extracted_output = extract_financial_data(xhtml_path)
            extracted_data = extracted_output.get("results", {})
            footnote_data = extracted_output.get("footnotes", {})

            job.progress_percentage = 95
            job.save(update_fields=["progress_percentage"])
            simple_cache.set(cache_key, {"status": job.status, "progress": 95, "message": "Mapping financial fields..."}, timeout=10)

            for ext_key, field_key in mapping.items():
                val = extracted_data.get(ext_key)
                if val and val != "Not found":
                    if field_key == "going_concern":
                        val = "true" if val.lower() == "yes" else "false"
                    elif field_key == "financial_statement_nature":
                        val = "consolidated" if "consolidated" in val.lower() else "company"
                        job.detected_nature = val
                    elif field_key == "whether_company_or_group_if_consolidated_accounts_are_prepared_has_more_than50_employees":
                        val = "true" if val.lower() == "yes" else "false"
                    elif field_key in ["current_period_start", "current_period_end"]:
                        try:
                            for fmt in ("%d %B %Y", "%d %b %Y"):
                                try:
                                    dt = datetime.datetime.strptime(val, fmt)
                                    val = dt.strftime("%Y-%m-%d")
                                    break
                                except ValueError:
                                    continue
                        except Exception:
                            pass
                    
                    # Only insert fallback if ensemble didn't capture it
                    if field_key not in ensemble_mapped_keys:
                        FilingJobFieldValue.objects.update_or_create(
                            filing_job=job,
                            field_key=field_key,
                            defaults={"field_value": val}
                        )

            for base_key, rows in footnote_data.items():
                try:
                    if rows:
                        create_footnote_from_rows(job, base_key, rows)
                except Exception as e:
                    print(f"⚠️ Footnote creation failed for {base_key}: {e}")

            # --- AI Extraction for SOFP (Statement of Financial Position) Fallback ---
            try:
                print("--- Starting Fallback AI-based SOFP Extraction ---")
                detected_nature = getattr(job, 'detected_nature', 'company')
                ai_results = extract_sofp_ai_data(xhtml_path, nature_hint=detected_nature)
                if ai_results:
                    for field_key, field_value in ai_results.items():
                        if field_value and field_value != "null" and field_key not in ensemble_mapped_keys:
                            FilingJobFieldValue.objects.update_or_create(
                                filing_job=job,
                                field_key=field_key,
                                defaults={"field_value": field_value}
                            )
                    
                    if ai_results.get("Entity name") and not job.company_name:
                        job.company_name = ai_results.get("Entity name")
            except Exception as ai_e:
                print(f"⚠️ AI SOFP Extraction fallback failed: {ai_e}")

            # --- AI Extraction for Income Statement (tab_22000000) Fallback ---
            try:
                print("--- Starting Fallback AI-based Income Statement Extraction ---")
                detected_nature = getattr(job, 'detected_nature', 'company')
                is_ai_results = extract_income_statement_ai_data(xhtml_path, nature_hint=detected_nature)
                if is_ai_results:
                    for field_key, field_value in is_ai_results.items():
                        if field_value is not None and field_key not in ensemble_mapped_keys:
                            FilingJobFieldValue.objects.update_or_create(
                                filing_job=job,
                                field_key=field_key,
                                defaults={"field_value": field_value}
                            )
            except Exception as is_ai_e:
                print(f"⚠️ AI Income Statement Extraction fallback failed: {is_ai_e}")

            if extracted_data.get("Entity name") and extracted_data.get("Entity name") != "Not found" and not job.company_name:
                job.company_name = extracted_data.get("Entity name")
            
            job.progress_percentage = 100
            job.status = "draft"
            job.save(update_fields=["company_name", "status", "progress_percentage"])
            simple_cache.delete(cache_key)

    except Exception as e:
        import traceback
        error_msg = f"Error during background processing: {str(e)}"
        print(error_msg)
        traceback.print_exc()
        
        # Mark job as error and save the exception detail if status allows
        job.status = "error"
        job.save(update_fields=["status"])
        simple_cache.set(cache_key, {"status": "error", "progress": 0, "message": f"Failed: {str(e)[:100]}"}, timeout=60)
    finally:
        connection.close()

@login_required
def get_job_progress(request, job_id):
    cache_key = f'job_progress_{job_id}'
    
    cached_data = simple_cache.get(cache_key)
    if cached_data:
        return JsonResponse(cached_data)
    
    try:
        job = FilingJob.objects.only('status', 'progress_percentage').get(id=job_id)
        data = {
            "status": job.status,
            "progress": job.progress_percentage,
            "message": "Processing..." if job.status in ["process", "validating"] else ""
        }
        simple_cache.set(cache_key, data, timeout=2)
        
        return JsonResponse(data)
    except FilingJob.DoesNotExist:
        return JsonResponse({"status": "error", "progress": 0}, status=404)
       
@login_required
@xframe_options_exempt
def view_xhtml(request, job_id):
    import logging
    logger = logging.getLogger(__name__)
    print(f"DEBUG: view_xhtml called for job {job_id}")
    print(f"DEBUG: Session user_id: {request.session.get('user_id')}")
    
    try:
        job = get_object_or_404(FilingJob, id=job_id)
        xhtml_doc = SourceDocument.objects.filter(job=job, document_type="XHTML").first()
        
        if not xhtml_doc:
            logger.error(f"XHTML document not found in database for job {job_id}")
            return HttpResponse(f"XHTML not found in database for job {job_id}", status=404)
            
        if not os.path.exists(xhtml_doc.file_path):
            logger.error(f"XHTML file not found on disk at {xhtml_doc.file_path}")
            return HttpResponse(f"XHTML file not found on disk: {xhtml_doc.file_path}", status=404)
        
        with open(xhtml_doc.file_path, "r", encoding="utf-8") as f:
            content = f.read()
        
        return HttpResponse(content, content_type="text/html")
    except Exception as e:
        logger.exception(f"Error viewing XHTML for job {job_id}")
        return HttpResponse(f"Error: {str(e)}", status=500)

@login_required
@csrf_exempt
def save_xhtml(request, job_id):
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "POST required"}, status=405)
        
    job = get_object_or_404(FilingJob, id=job_id)
    xhtml_doc = SourceDocument.objects.filter(job=job, document_type="XHTML").first()
    
    if not xhtml_doc:
        return JsonResponse({"status": "error", "message": "XHTML document not found"}, status=404)
        
    content = request.POST.get("content")
    if content is None:
        return JsonResponse({"status": "error", "message": "No content provided"}, status=400)
        
    try:
        # In a real app, you might want to sanitize the HTML here
        with open(xhtml_doc.file_path, "w", encoding="utf-8") as f:
            f.write(content)
            
        return JsonResponse({"status": "success", "message": "XHTML saved successfully"})
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)



@login_required
def filing_job_delete(request, job_id):
    try:
        filing_job = FilingJob.objects.get(id=job_id)
        filing_job.is_deleted = True
        filing_job.save()
        return redirect('filing_jobs')
    except FilingJob.DoesNotExist:
        return redirect('filing_jobs')

@login_required
@require_POST
def update_xbrl_format(request, job_id):
    job = get_object_or_404(FilingJob, id=job_id, is_deleted=False)

    xbrl_format_id = request.POST.get("xbrl_format_id")

    if not xbrl_format_id:
        messages.error(request, "XBRL filing type is required.")
        return redirect("filing_job_form", job_id=job.id)

    xbrl_format = get_object_or_404(XBRLFormat, id=xbrl_format_id)

    job.xbrl_format = xbrl_format
    job.save(update_fields=["xbrl_format"])

    messages.success(request, "XBRL filing type updated successfully.")
    return redirect("filing_job_form", job_id=job.id)

@login_required
@csrf_exempt
def save_filing_job_field(request):
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    job = get_object_or_404(
        FilingJob, id=request.POST.get("filing_job_id")
    )

    field_key = request.POST.get("field_key")
    field_value = request.POST.get("field_value", "")

    FilingJobFieldValue.objects.update_or_create(
        filing_job=job,
        field_key=field_key,
        defaults={"field_value": field_value}
    )

    if field_key in ("current_period_start", "current_period_end"):
        create_or_update_contexts(job)
        create_dimension_contexts(job)

    return JsonResponse({"status": "saved"})

def create_dimension_contexts(job):
    base_contexts = Context.objects.filter(
        job=job
    ).exclude(context_code__icontains="_SeparateMember")

    separate_member = DimensionMember.objects.filter(
        member_qname__iendswith="SeparateMember"
    ).select_related("dimension").first()

    if not separate_member:
        return

    dimension = separate_member.dimension

    for ctx in base_contexts:
        new_code = f"{ctx.context_code}_SeparateMember"

        new_ctx, _ = Context.objects.get_or_create(
            job=job,
            context_code=new_code,
            defaults={
                "entity_identifier": ctx.entity_identifier,
                "period_type": ctx.period_type,
                "start_date": ctx.start_date,
                "end_date": ctx.end_date,
                "instant_date": ctx.instant_date,
            }
        )

        ContextDimension.objects.get_or_create(
            context=new_ctx,
            dimension=dimension,
            member=separate_member
        )

def create_or_update_contexts(job):
    from django.utils.dateparse import parse_date
    from datetime import date

    def fmt(d):
        return d.strftime("%Y%m%d")

    def get_entity_identifier(job):
        if job.entity_identifier:
            return job.entity_identifier

        uen_val = FilingJobFieldValue.objects.filter(
            filing_job=job, field_key="uen"
        ).first()

        if uen_val and uen_val.field_value:
            return uen_val.field_value.strip()

        return f"entity_{job.id}"

    start_val = FilingJobFieldValue.objects.filter(
        filing_job=job, field_key="current_period_start"
    ).first()

    end_val = FilingJobFieldValue.objects.filter(
        filing_job=job, field_key="current_period_end"
    ).first()

    if not start_val or not end_val:
        return

    start_date_raw = parse_date((start_val.field_value or "").strip())
    end_date_raw = parse_date((end_val.field_value or "").strip())

    if not start_date_raw  or not end_date_raw:
        return

    end_date = date(end_date_raw.year, 12, 31)
    start_date = date(end_date.year, 1, 1)

    entity_identifier = get_entity_identifier(job)

    current_duration_code = f"fromto_{fmt(start_date)}_{fmt(end_date)}"
    print("current_duration_code",current_duration_code)
    Context.objects.update_or_create(
        job=job,
        context_code=current_duration_code,
        defaults={
            "entity_identifier": entity_identifier,
            "period_type": "duration",
            "start_date": start_date,
            "end_date": end_date,
            "instant_date": None,
        }
    )

    current_instant_code = f"asof_{fmt(end_date)}"

    Context.objects.update_or_create(
        job=job,
        context_code=current_instant_code,
        defaults={
            "entity_identifier": entity_identifier,
            "period_type": "instant",
            "start_date": None,
            "end_date": None,
            "instant_date": end_date,
        }
    )

    try:
        prev_start = date(end_date.year - 1, 12, 31)
        prev_end = date(prev_start.year, 1, 1)
    except ValueError:
        from datetime import timedelta
        prev_start = start_date - timedelta(days=365)
        prev_end = end_date - timedelta(days=365)

    prev_duration_code = f"fromto_{fmt(prev_start)}_{fmt(prev_end)}"

    Context.objects.update_or_create(
        job=job,
        context_code=prev_duration_code,
        defaults={
            "entity_identifier": entity_identifier,
            "period_type": "duration",
            "start_date": prev_start,
            "end_date": prev_end,
            "instant_date": None,
        }
    )

    prev_instant_code = f"asof_{fmt(prev_end)}"

    Context.objects.update_or_create(
        job=job,
        context_code=prev_instant_code,
        defaults={
            "entity_identifier": entity_identifier,
            "period_type": "instant",
            "start_date": None,
            "end_date": None,
            "instant_date": prev_end,
        }
    )
 
from django.db.models import Max, Min

def get_context_for_field(job, field_key, period_type):
    qs = Context.objects.filter(job=job, period_type=period_type)

    if not qs.exists():
        return None

    if period_type == "instant":
        dates = qs.values_list("instant_date", flat=True).distinct()
    else:
        dates = qs.values_list("end_date", flat=True).distinct()

    dates = sorted([d for d in dates if d and d.month == 12 and d.day == 31])

    if not dates:
        return None

    latest_date = dates[-1]
    prev_date = dates[-2] if len(dates) > 1 else None

    # 👉 Decide current vs previous
    if "current" in field_key:
        target_date = latest_date
    elif "prev" in field_key:
        target_date = prev_date
    else:
        target_date = latest_date  # fallback

    if not target_date:
        return None

    # 👉 Filter by date
    if period_type == "instant":
        qs = qs.filter(instant_date=target_date)
    else:
        qs = qs.filter(end_date=target_date)

    # 👉 Handle dimension (company vs group)
    if "company" in field_key:
        qs = qs.filter(context_code__endswith="_SeparateMember")
    elif "group" in field_key:
        qs = qs.exclude(context_code__endswith="_SeparateMember")

    context = qs.first()

    if not context:
        print(f"❌ Context not found for {field_key} | date={target_date}")

    return context

def _run_validation(job):
    create_or_update_contexts(job)
    create_dimension_contexts(job)
    errors = []
    warnings = []
 
    mandatory_rules = (
        XBRLValidationRule.objects
        .filter(
            xbrl_format=job.xbrl_format,
            is_mandatory=True
        )
        .select_related("taxonomy_concept")
    )
    rule_dict = {
        r.taxonomy_concept_id: r
        for r in mandatory_rules
    }
 
    concept_to_field = {
        f.taxonomy_concept_id: f
        for f in FormField.objects
        .filter(taxonomy_concept__in=rule_dict.keys())
    }
   
    # Fetch roles to categorize errors
    roles_mapping = {}
    nodes = PresentationNode.objects.filter(
        concept__in=rule_dict.keys()
    ).select_related('role')
    for node in nodes:
        if node.role and node.role.definition:
            roles_mapping[node.concept_id] = node.role.definition
 
    filled_field_keys = set()
 
    field_values = FilingJobFieldValue.objects.filter(filing_job=job)
 
    for field_value in field_values:
 
        raw_value = (field_value.field_value or "").strip()
 
        if raw_value:
            filled_field_keys.add(field_value.field_key)
 
        form_field = (
            FormField.objects
            .filter(input_key=field_value.field_key)
            .select_related("taxonomy_concept")
            .first()
        )
 
        if not form_field or not form_field.taxonomy_concept:
            continue
 
        concept = form_field.taxonomy_concept
 
        period_type = (
            "instant" if concept.period_type == "instant" else "duration"
        )
 
        context = get_context_for_field(job, field_value.field_key, period_type)
 
        # Try to determine section
        section = "Filing Information"
        if field_value.field_key.startswith('entity_') or field_value.field_key.startswith('company_') or field_value.field_key in FILING_FIELD_MAP.keys():
            section = "Filing Information"
        elif concept.taxonomy_prefix.startswith('sfrs') or concept.taxonomy_prefix.startswith('ifrs'):
            section = "Financial Statements"
           
        c_node = PresentationNode.objects.filter(concept=concept).select_related('role').first()
        if c_node and c_node.role and c_node.role.definition:
            section = c_node.role.definition
 
        if not context:
            errors.append({
                "field_key": field_value.field_key,
                "label": form_field.field_name,
                "message": "Missing context",
                "section": section,
                "severity": "error",
                "rule": f"Context generation failed for {concept.taxonomy_prefix}:{concept.taxonomy_code}"
            })
            continue
 
        unit = None
        datatype = normalize_xbrl_datatype(concept.data_type)
 
        if datatype == "monetaryitemtype":
            unit = Unit.objects.filter(unit_code="SGD").first()
            if not unit:
                errors.append({
                    "field_key": field_value.field_key,
                    "label": form_field.field_name,
                    "message": "Missing currency unit",
                    "section": section,
                    "severity": "error",
                    "rule": "Monetary items must have a currency unit"
                })
                continue
        elif datatype in ["sharesitemtype"]:
            unit = Unit.objects.filter(unit_code="shares").first()

        elif datatype in [
            "decimalitemtype",
            "integeritemtype",
            "floatitemtype",
            "doubleitemtype",
            "nonnegativeintegeritemtype",
            "positiveintegeritemtype"
            ]:
            unit = Unit.objects.filter(unit_code="pure").first()
 
        if raw_value == "":
            continue
 
        try:
            value_text = None
            value_numeric = None
            decimals = None

            if datatype in ["stringitemtype", "normalizedstringitemtype", "tokenitemtype"]:
                value_text = raw_value

            elif datatype in ["booleanitemtype"]:
                if raw_value.lower() not in ("true", "false", "1", "0", "yes", "no"):
                    raise ValueError("Invalid boolean value")
                value_text = raw_value.lower() in ("true", "1", "yes")

            elif datatype in ["dateitemtype"]:
                parsed = parse_date(raw_value)
                if not parsed:
                    raise ValueError("Invalid date format")
                value_text = parsed.isoformat()

            elif datatype in [
                "monetaryitemtype",
                "decimalitemtype",
                "integeritemtype",
                "floatitemtype",
                "doubleitemtype",
                "nonnegativeintegeritemtype",
                "positiveintegeritemtype"
            ]:
                cleaned = raw_value.replace(",", "").replace("(", "-").replace(")", "")
                value_numeric = Decimal(cleaned)
                if datatype == "monetaryitemtype":
                    decimals = -3
                else:
                    decimals = 0

            else:
                value_text = raw_value
 
        except Exception as e:
            errors.append({
                "field_key": field_value.field_key,
                "label": form_field.field_name,
                "message": str(e),
                "section": section,
                "severity": "error",
                "rule": "Datatype validation failed"
            })
            continue
        defaults_data = {
            "value_text": value_text,
            "value_numeric": value_numeric,
        }

        if decimals is not None:
            defaults_data["decimals"] = decimals
        XBRLFact.objects.update_or_create(
            job=job,
            taxonomy_concept=concept,
            context=context,
            unit=unit,
            defaults=defaults_data
        )
 
    for concept_id, rule in rule_dict.items():
 
        form_field = concept_to_field.get(concept_id)
        if not form_field:
            continue
 
        if form_field.input_key not in filled_field_keys:
            section = "Filing Information"
            if form_field.input_key.startswith('entity_') or form_field.input_key.startswith('company_') or form_field.input_key in FILING_FIELD_MAP.keys():
                section = "Filing Information"
            elif rule.taxonomy_concept.taxonomy_prefix.startswith('sfrs') or rule.taxonomy_concept.taxonomy_prefix.startswith('ifrs'):
                section = "Financial Statements"
               
            if concept_id in roles_mapping:
                section = roles_mapping[concept_id]
               
            msg = "This field is mandatory"
            rule_text = rule.reference_text or f"{rule.taxonomy_concept.taxonomy_prefix}:{rule.taxonomy_concept.taxonomy_code} [mandatory]"
           
            error_obj = {
                "field_key": form_field.input_key,
                "label": form_field.field_name,
                "message": msg,
                "section": section,
                "severity": rule.severity,
                "rule": rule_text
            }
            if rule.severity == 'warning':
                warnings.append(error_obj)
            else:
                errors.append(error_obj)
 
    return errors, warnings
 
 
@login_required
@csrf_exempt
def validate_filing_job(request):
    job = get_object_or_404(
        FilingJob, id=request.POST.get("filing_job_id")
    )
 
    errors, warnings = _run_validation(job)
 
    if errors:
        # print({"validation_errors": errors})
        return JsonResponse({
            "status": "error",
            "errors": errors,
            "warnings": warnings
        })
 
    job.status = "validated"
    job.save(update_fields=["status"])
 
    return JsonResponse({
        "status": "success",
        "message": "Validation successful"
    })
 
@login_required
def validation_report(request, job_id):
    job = get_object_or_404(FilingJob, id=job_id)
    errors, warnings = _run_validation(job)
   
    sections = {}
    total_checks = 120 # Arbitrary total for UI representation if we don't have exact checks
   
    def process_items(items):
        for item in items:
            sec = item['section']
            if sec not in sections:
                sections[sec] = {'errors': [], 'warnings': []}
            if item['severity'] == 'warning':
                sections[sec]['warnings'].append(item)
            else:
                sections[sec]['errors'].append(item)
               
    process_items(errors)
    process_items(warnings)
   
    section_stats = []
    for sec_name, sec_data in sections.items():
        err_count = len(sec_data['errors'])
        warn_count = len(sec_data['warnings'])
       
        # Calculate a mock progress just for UI
        # In reality, this would be computed by evaluating how many fields are filled vs total fields in section
        progress = 100
        if err_count > 0:
            progress = max(0, 100 - (err_count * 15))
        elif warn_count > 0:
            progress = 90
           
        section_stats.append({
            'name': sec_name,
            'errors': err_count,
            'warnings': warn_count,
            'progress': progress
        })
 
    context = {
        'filing_job': job,
        'errors': errors,
        'warnings': warnings,
        'section_stats': section_stats,
        'total_checks': total_checks,
        'passed_checks': total_checks - len(errors) - len(warnings)
    }
    return render(request, 'fintagapp/validation/report.html', context)
 
@login_required
@csrf_exempt
def save_filing_job(request):
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    filing_job_id = request.POST.get("filing_job_id")

    try:
        job = FilingJob.objects.get(id=filing_job_id)
    except FilingJob.DoesNotExist:
        return JsonResponse({"error": "Invalid filing_job_id"}, status=404)

    job.entity_identifier = request.POST.get("entity_identifier", job.entity_identifier)
    job.filing_type = request.POST.get("filing_type", job.filing_type)
    job.save()

    context = get_default_context(job)
    unit = get_na_unit()
    for html_key, field_label in FILING_FIELD_MAP.items():
        value = request.POST.get(html_key)
        if not value:
            continue

        form_field, _ = FormField.objects.get_or_create(
            field_name=field_label
        )

        FormFieldValue.objects.update_or_create(
            job=job,
            form_field=form_field,
            context=context,
            unit=unit,
            defaults={
                "value_text": value,
                "source": "manual"
            }
        )

    return JsonResponse({
        "status": "success",
        "message": "Filing information saved successfully"
    })

@require_http_methods(["GET"])
def get_calculations_for_job(request, job_id):
    try:
        job = FilingJob.objects.select_related('xbrl_format').get(id=job_id)
        
        if not job.xbrl_format:
            return JsonResponse({
                'status': 'error',
                'message': 'No XBRL format assigned to this job'
            }, status=400)
        
        formulas = CalculationFormula.objects.filter(
            xbrl_format=job.xbrl_format,
            is_active=True
        ).select_related('tab').order_by('calculation_order')
        
        calculations = []
        for formula in formulas:
            calculations.append({
                'id': formula.id,
                'target_field_key': formula.target_field_key,
                'formula_type': formula.formula_type,
                'formula_description': formula.formula_description,
                'source_fields': formula.source_fields,
                'calculation_order': formula.calculation_order,
                'tab_code': formula.tab.code if formula.tab else None
            })
        dependencies = {}

        for formula in formulas:
            for src in formula.source_fields:
                key = src["field_key"]

                if key not in dependencies:
                    dependencies[key] = []

                dependencies[key].append(formula.target_field_key)
        
        return JsonResponse({
            'status': 'success',
            'calculations': calculations,
            'dependencies': dependencies,
            'xbrl_format': job.xbrl_format.code
        })
        
    except FilingJob.DoesNotExist:
        return JsonResponse({
            'status': 'error',
            'message': 'Filing job not found'
        }, status=404)


@require_http_methods(["GET"])
def get_calculations_by_tab(request, job_id, tab_code):
    try:
        job = FilingJob.objects.select_related('xbrl_format').get(id=job_id)

        formulas = list(
            CalculationFormula.objects.filter(
                xbrl_format=job.xbrl_format,
                tab__code=tab_code,
                is_active=True
            ).select_related('tab')
        )
        # print('jobs',job.xbrl_format,tab_code)
        # print('formula',formulas)
        order = topological_sort(formulas)
        order_map = {k: i for i, k in enumerate(order)}

        formulas = sorted(
            formulas,
            key=lambda f: order_map.get(f.target_field_key, 9999)
        )

        calculations = []
        for formula in formulas:
            calculations.append({
                'id': formula.id,
                'target_field_key': formula.target_field_key,
                'formula_type': formula.formula_type,
                'source_fields': formula.source_fields,
                'formula_description': formula.formula_description,
                'calculation_order': order_map.get(formula.target_field_key, 9999),
                'tab_code': formula.tab.code if formula.tab else None
            })

        return JsonResponse({
            'status': 'success',
            'tab_code': tab_code,
            'calculations': calculations
        })

    except FilingJob.DoesNotExist:
        return JsonResponse({
            'status': 'error',
            'message': 'Filing job not found'
        }, status=404)

@csrf_exempt
@require_http_methods(["POST"])
def validate_calculations(request):
    try:
        job_id = request.POST.get('filing_job_id')
        job = FilingJob.objects.select_related('xbrl_format').get(id=job_id)
        
        field_values = {}
        for fv in FilingJobFieldValue.objects.filter(filing_job=job):
            try:
                field_values[fv.field_key] = Decimal(fv.field_value or '0')
            except (InvalidOperation, ValueError):
                field_values[fv.field_key] = Decimal('0')
        
        formulas = CalculationFormula.objects.filter(
            xbrl_format=job.xbrl_format,
            is_active=True
        ).order_by('calculation_order')
        
        errors = []
        warnings = []
        
        for formula in formulas:
            expected = Decimal('0')
            missing_fields = []
            
            for source in formula.source_fields:
                field_key = source['field_key']
                weight = Decimal(str(source['weight']))
                
                if field_key in field_values:
                    expected += field_values[field_key] * weight
                else:
                    missing_fields.append(field_key)
            
            actual = field_values.get(formula.target_field_key, Decimal('0'))
            
            difference = actual - expected
            is_valid = abs(difference) < Decimal('0.01')
            CalculationValidationResult.objects.update_or_create(
                job=job,
                formula=formula,
                defaults={
                    'expected_value': expected,
                    'actual_value': actual,
                    'is_valid': is_valid,
                    'difference': difference
                }
            )
            
            if not is_valid:
                errors.append({
                    'field_key': formula.target_field_key,
                    'expected': str(expected),
                    'actual': str(actual),
                    'difference': str(difference),
                    'formula': formula.formula_description,
                    'message': f"Calculation mismatch: Expected {expected}, got {actual}"
                })
            
            if missing_fields:
                warnings.append({
                    'field_key': formula.target_field_key,
                    'missing_fields': missing_fields,
                    'message': f"Missing source fields: {', '.join(missing_fields)}"
                })
        
        return JsonResponse({
            'status': 'success' if not errors else 'error',
            'errors': errors,
            'warnings': warnings,
            'total_formulas': len(formulas),
            'valid_count': len(formulas) - len(errors)
        })
        
    except FilingJob.DoesNotExist:
        return JsonResponse({
            'status': 'error',
            'message': 'Filing job not found'
        }, status=404)


@csrf_exempt
@require_http_methods(["POST"])
def calculate_field(request):
    try:
        job_id = request.POST.get('filing_job_id')
        target_field = request.POST.get('target_field_key')
        
        job = FilingJob.objects.select_related('xbrl_format').get(id=job_id)
        
        formula = CalculationFormula.objects.filter(
            xbrl_format=job.xbrl_format,
            target_field_key=target_field,
            is_active=True
        ).first()
        field_values = {}
        for fv in FilingJobFieldValue.objects.filter(filing_job=job):
            try:
                field_values[fv.field_key] = Decimal(fv.field_value or '0')
            except (InvalidOperation, ValueError):
                field_values[fv.field_key] = Decimal('0')

        result = Decimal('0')
        for source in formula.source_fields:
            field_key = source['field_key']
            weight = Decimal(str(source['weight']))
            value = field_values.get(field_key, Decimal('0'))
            result += value * weight
        
        return JsonResponse({
            'status': 'success',
            'target_field_key': target_field,
            'calculated_value': str(result),
            'formula': formula.formula_description
        })
        
    except (FilingJob.DoesNotExist, CalculationFormula.DoesNotExist) as e:
        return JsonResponse({
            'status': 'error',
            'message': str(e)
        }, status=404)


@require_http_methods(["GET"])
def get_calculation_tree(request, job_id):
    try:
        job = FilingJob.objects.select_related('xbrl_format').get(id=job_id)
        
        formulas = CalculationFormula.objects.filter(
            xbrl_format=job.xbrl_format,
            is_active=True
        ).order_by('calculation_order')
        tree = {}
        for formula in formulas:
            tree[formula.target_field_key] = {
                'label': formula.target_field_key.replace('_', ' ').title(),
                'formula': formula.formula_description,
                'sources': [
                    {
                        'field_key': s['field_key'],
                        'weight': s['weight'],
                        'label': s['field_key'].replace('_', ' ').title()
                    }
                    for s in formula.source_fields
                ]
            }
        
        return JsonResponse({
            'status': 'success',
            'tree': tree
        })
        
    except FilingJob.DoesNotExist:
        return JsonResponse({
            'status': 'error',
            'message': 'Filing job not found'
        }, status=404)

class DownloadXBRLPackageAPIView(APIView):

    def get(self, request, job_id):

        job = get_object_or_404(FilingJob, id=job_id)

        service = TaxonomyPackageService(job)

        buffer, zip_filename = service.generate()

        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/zip"
        )

        response["Content-Disposition"] = (
            f'attachment; filename="{zip_filename}"'
        )

        return response

import re

def extract_company_name(header_text):
    lines = [l.strip() for l in header_text.split("\n") if l.strip()]

    skip_patterns = [
        r"registration",
        r"incorporated",
        r"financial",
        r"statement",
        r"director",
        r"audited",
        r"year ended",
        r"review copy",
    ]

    company_keywords = [
        "pte", "ltd", "limited", "llp", "llc", "holdings", "group"
    ]

    reg_index = None
    for i, line in enumerate(lines):
        if re.search(r"registration\s*(number|no)", line, re.I):
            reg_index = i
            break

    if reg_index is not None:

        for j in range(reg_index - 1, -1, -1):
            candidate = lines[j]

            if re.match(r"and\s+its\s+subsidiar", candidate, re.I):
                continue

            if any(re.search(p, candidate, re.I) for p in skip_patterns):
                continue

            if any(k in candidate.lower() for k in company_keywords):
                return candidate

            if candidate.isupper():
                return candidate

        for j in range(reg_index + 1, min(reg_index + 5, len(lines))):
            candidate = lines[j]

            if any(re.search(p, candidate, re.I) for p in skip_patterns):
                continue

            if any(k in candidate.lower() for k in company_keywords):
                return candidate

            if candidate.isupper():
                return candidate

    for line in lines[:10]:
        if (
            any(k in line.lower() for k in company_keywords)
            and not any(re.search(p, line, re.I) for p in skip_patterns)
        ):
            return line

    return "Not found"

@login_required
@require_POST
def extract_pdf_info(request):
    try:
        uploaded_file = request.FILES.get("file")
        if not uploaded_file:
            return JsonResponse({"error": "No file uploaded"}, status=400)
           
        file_bytes = uploaded_file.read()
        try:
            doc = fitz.open(stream=file_bytes, filetype="pdf")
            text = ""
            for page_num in range(len(doc)):
                text += doc[page_num].get_text("text") + "\n"
            doc.close()
            
            if len(text.strip()) < 100:
                return JsonResponse({"status": "error", "message": "Scanned PDFs are not supported. Please upload a machine-readable text PDF."}, status=400)
                
        except Exception as e:
            print(f"Failed to read PDF text: {e}")
            return JsonResponse({"status": "error", "message": "Failed to read PDF file.", "details": str(e)}, status=400)
           
        uploaded_file.seek(0)
       
        company_name = "Not found"
        uen = "Not found"
        year_end = "Not found"
       
        xbrl_format = "Full XBRL"

        if text:
            lower_text = text.lower()
            if "financial statements highlights" in lower_text:
                ins_keywords = ["policy liabilities", "insurance contracts", "actuarial reserves", "reinsurance assets"]
                bfc_keywords = ["loans and advances", "deposits", "credit facilities", "mas capital adequacy ratios"]
                if any(k in lower_text for k in ins_keywords):
                    xbrl_format = "FSH-INS"

                elif any(k in lower_text for k in bfc_keywords):
                    xbrl_format = "FSH-BFC"
            elif (
                "statements of financial position" in lower_text
                or "statement of financial position, current and non-current" in lower_text
                or "property, plant and equipment" in lower_text
                or "intangible assets (excluding goodwill)" in lower_text
            ):
                if (
                    "property, plant and equipment" in lower_text
                    or "intangible assets (excluding goodwill)" in lower_text
                ):
                    xbrl_format = "Full XBRL"
                elif "statement of financial position, current and non-current" in lower_text:
                    if "property, plant and equipment" in lower_text:
                        xbrl_format = "Full XBRL"
                    else:
                        xbrl_format = "SIM XBRL"

                else:
                    xbrl_format = "Full XBRL"
            else:
                rev_val = 0
                assets_val = 0

                multiplier = 1000 if ("in thousands" in lower_text or "'000" in lower_text) else 1

                rev_match = re.search(r'\brevenue\b[^\d]*?([\d,\.]+)', lower_text)
                if rev_match:
                    try:
                        clean_rev = rev_match.group(1).replace(',', '')
                        rev_val = float(clean_rev) * multiplier
                    except ValueError:
                        pass

                assets_match = re.search(r'\btotal assets\b[^\d]*?([\d,\.]+)', lower_text)
                if assets_match:
                    try:
                        clean_assets = assets_match.group(1).replace(',', '')
                        assets_val = float(clean_assets) * multiplier
                    except ValueError:
                        pass

                if (
                    rev_match is not None and assets_match is not None
                    and rev_val > 0 and assets_val > 0
                    and rev_val <= 500000 and assets_val <= 500000
                ):
                    print(rev_val,assets_val)
                    xbrl_format = "SIM XBRL"
                else:
                    xbrl_format = "Full XBRL"

            uen_patterns = [
                r'\b([0-9]{8}[a-zA-Z])\b',
                r'\b([0-9]{9}[a-zA-Z])\b',
                r'\b(T[0-9]{2}[a-zA-Z][0-9]{4}[a-zA-Z])\b',
                r'\b([S|T][0-9]{2}[a-zA-Z][0-9]{4}[a-zA-Z])\b'
            ]
            
            header_text = text[:5000]

            for pattern in uen_patterns:
                match = re.search(pattern, header_text)
                if match:
                    uen = match.group(1).upper()
                    break
                   
            period_patterns = [
                r'(?i)Current period end date\s*[:\n\-]?\s*(?:[0-9]{1,2}\s+[a-zA-Z]+\s+)?([2][0-9]{3})\b',
                r'(?i)year ended\s*(?:(?:[0-9]{1,2}(?:st|nd|rd|th)?\s+)?[a-zA-Z]+\s+)?([2][0-9]{3})\b',
                r'(?i)financial year ended\s*(?:[0-9]{1,2}\s+[a-zA-Z]+\s+)?([2][0-9]{3})\b'
            ]
            for pattern in period_patterns:
                match = re.search(pattern, header_text)
                if match:
                    year_end = match.group(1)
                    break
           
            if year_end == "Not found":
                match = re.search(r'\b([2][0-9]{3})\b', header_text)
                if match:
                    year_end = match.group(1)
           
            company_name = extract_company_name(header_text)
            company_name = re.sub(
                r"\band its subsidiar(y|ies).*", 
                "", 
                company_name, 
                flags=re.I
            ).strip()
            company_name = re.sub(r"\(.*?\)", "", company_name).strip()
               
        return JsonResponse({
            "status": "success",
            "company_name": company_name,
            "uen": uen,
            "year_end": year_end,
            "xbrl_format": xbrl_format
        })
       
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)


@login_required
@csrf_exempt
def save_filing_job_fields_bulk(request):
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "POST required"}, status=405)
    
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"status": "error", "message": "Invalid JSON"}, status=400)
    
    filing_job_id = data.get("filing_job_id")
    fields = data.get("fields", [])
    
    if not filing_job_id:
        return JsonResponse({"status": "error", "message": "Missing filing_job_id"}, status=400)
    
    if not fields:
        return JsonResponse({"status": "success", "message": "No fields to save", "saved_count": 0})
    
    job = get_object_or_404(FilingJob, id=filing_job_id)
    
    
    saved_count = 0
    errors = []
    needs_context_update = False
    
    existing_values = {
        fv.field_key: fv 
        for fv in FilingJobFieldValue.objects.filter(filing_job=job)
    }
    
    fields_to_create = []
    fields_to_update = []
    
    for field_data in fields:
        field_key = field_data.get("fieldKey")
        value = field_data.get("value")
        
        if not field_key:
            continue
        
        if value is None or value == '' or value == 'NaN':
            continue
        
        field_value = str(value).strip()
        
        if field_key in ("current_period_start", "current_period_end"):
            needs_context_update = True
        
        try:
            if field_key in existing_values:
                existing = existing_values[field_key]
                if existing.field_value != field_value:
                    existing.field_value = field_value
                    fields_to_update.append(existing)
                    saved_count += 1
            else:
                fields_to_create.append(
                    FilingJobFieldValue(
                        filing_job=job,
                        field_key=field_key,
                        field_value=field_value
                    )
                )
                saved_count += 1
                
        except Exception as e:
            errors.append({"field_key": field_key, "error": str(e)})
    
    with transaction.atomic():
        if fields_to_create:
            FilingJobFieldValue.objects.bulk_create(
                fields_to_create,
                ignore_conflicts=True
            )
        
        if fields_to_update:
            FilingJobFieldValue.objects.bulk_update(
                fields_to_update,
                ['field_value'],
                batch_size=500
            )
        
        if needs_context_update:
            create_or_update_contexts(job)
            create_dimension_contexts(job)
    
    return JsonResponse({
        "status": "success",
        "message": f"Saved {saved_count} fields",
        "saved_count": saved_count,
        "created": len(fields_to_create),
        "updated": len(fields_to_update),
        "errors": errors if errors else None
    })


@login_required
def dashboard_data_api(request):
    PROCESSING_STATUSES = ['process', 'validating']
    ERROR_STATUS        = 'error'
    DRAFT_STATUS        = 'draft'
    SUBMITTED_STATUS    = 'submitted'
 
    base_qs = FilingJob.objects.filter(is_deleted=False)
 
    total_filings   = base_qs.count()
    draft_count     = base_qs.filter(status=DRAFT_STATUS).count()
    submitted_count = base_qs.filter(status=SUBMITTED_STATUS).count()
    error_count     = base_qs.filter(status=ERROR_STATUS).count()
    processing_count = base_qs.filter(status__in=PROCESSING_STATUSES).count()
 
    # Month-over-month change for "Total Filings" badge (filings created this calendar month)
    now = timezone.now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    week_start  = now - datetime.timedelta(days=7)
 
    filings_this_month = base_qs.filter(created_at__gte=month_start).count()
    submitted_this_week = base_qs.filter(
        status=SUBMITTED_STATUS,
        updated_at__gte=week_start
    ).count()
    need_action = base_qs.filter(status=DRAFT_STATUS).count()  
 
    six_months_ago = (now.replace(day=1) - datetime.timedelta(days=150)).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
 
    monthly_submitted = (
        base_qs
        .filter(status=SUBMITTED_STATUS, created_at__gte=six_months_ago)
        .annotate(month=TruncMonth('created_at'))
        .values('month')
        .annotate(count=Count('id'))
        .order_by('month')
    )
 
    monthly_draft = (
        base_qs
        .filter(status=DRAFT_STATUS, created_at__gte=six_months_ago)
        .annotate(month=TruncMonth('created_at'))
        .values('month')
        .annotate(count=Count('id'))
        .order_by('month')
    )
 
    month_labels = []
    for i in range(5, -1, -1):
        target = (now.replace(day=1) - datetime.timedelta(days=i * 30)).replace(day=1)
        month_labels.append(target.strftime('%b'))
 
    def build_monthly_series(queryset):
        """Map queryset results onto the 6-month label list."""
        lookup = {
            row['month'].strftime('%b'): row['count']
            for row in queryset
        }
        return [lookup.get(label, 0) for label in month_labels]
 
    submitted_series = build_monthly_series(monthly_submitted)
    draft_series     = build_monthly_series(monthly_draft)
 
    status_breakdown = {
        'draft':      draft_count,
        'submitted':  submitted_count,
        'processing': processing_count,
        'errors':     error_count,
    }
 
    recent_filings_qs = (
        base_qs
        .select_related('updated_by')
        .order_by('-updated_at')[:5]
    )
 
    def humanise_delta(dt):
        delta = now - dt
        seconds = int(delta.total_seconds())
        if seconds < 3600:
            return f"{seconds // 60}m ago"
        if seconds < 86400:
            return f"{seconds // 3600}h ago"
        return f"{seconds // 86400}d ago"
 
    def ui_status(status_raw):
        if status_raw in PROCESSING_STATUSES:
            return 'processing'
        return status_raw 
 
    recent_filings = [
        {
            'id':           job.id,
            'company_name': job.company_name or '—',
            'year':         job.financial_year,
            'status':       ui_status(job.status),
            'progress':     job.progress_percentage,
            'updated':      humanise_delta(job.updated_at),
        }
        for job in recent_filings_qs
    ]
    recent_activity_qs = (
        base_qs
        .select_related('updated_by')
        .order_by('-updated_at')[:5]
    )
 
    def activity_entry(job):
        status = job.status
        company = job.company_name or 'Unknown company'
        time_ago = humanise_delta(job.updated_at)
 
        if status == SUBMITTED_STATUS:
            return {
                'type':    'success',
                'icon':    'check',
                'message': f'{company} filing submitted successfully',
                'time':    time_ago,
            }
        elif status == ERROR_STATUS:
            return {
                'type':    'error',
                'icon':    'exclamation',
                'message': f'{company} has validation errors',
                'time':    time_ago,
            }
        elif status == DRAFT_STATUS:
            return {
                'type':    'draft',
                'icon':    'minus',
                'message': f'{company} created as draft',
                'time':    time_ago,
            }
        elif status in PROCESSING_STATUSES:
            return {
                'type':    'processing',
                'icon':    'spinner',
                'message': f'{company} is being processed ({job.progress_percentage}%)',
                'time':    time_ago,
            }
        else:
            return {
                'type':    'info',
                'icon':    'info',
                'message': f'{company} updated',
                'time':    time_ago,
            }
 
    recent_activity = [activity_entry(job) for job in recent_activity_qs]
 
    return JsonResponse({
        'stats': {
            'total_filings':        total_filings,
            'draft_count':          draft_count,
            'submitted_count':      submitted_count,
            'error_count':          error_count,
            'processing_count':     processing_count,
            'filings_this_month':   filings_this_month,
            'submitted_this_week':  submitted_this_week,
            'need_action':          need_action,
        },
        'bar_chart': {
            'labels':    month_labels,
            'submitted': submitted_series,
            'draft':     draft_series,
        },
        'donut_chart': status_breakdown,
        'recent_filings':  recent_filings,
        'recent_activity': recent_activity,
    })

def get_footnote(request):
    field_key = request.GET.get("field_key")
    job = get_current_job(request)

    concept = map_field_to_concept(field_key)

    footnote = XBRLFootnote.objects.filter(
        job=job,
        concept=concept
    ).first()

    if not footnote:
        return JsonResponse({"lines": []})

    lines = list(footnote.lines.values(
        "label",
        "group_current",
        "group_previous",
        "company_current",
        "company_previous",
    ))

    return JsonResponse({"lines": lines})

def get_base_field_key(field_key):
    return re.sub(r'_(company|group)_(current|prev)$', '', field_key)\
             .replace("_note", "")\
             .replace("_company_label", "")

def save_footnote(request):
    job = get_current_job(request)
    field_key = request.POST.get("field_key")
    rows = json.loads(request.POST.get("rows"))
    base_key = get_base_field_key(field_key)
    concept = map_field_to_concept(base_key)
    context = get_default_context(job)

    footnote, _ = XBRLFootnote.objects.get_or_create(
        job=job,
        concept=concept,
        context=context
    )

    footnote.lines.all().delete()

    totals = {
        "group_current": 0,
        "group_previous": 0,
        "company_current": 0,
        "company_previous": 0,
    }

    for i, r in enumerate(rows):
        gc = float(r.get("group_current") or 0)
        gp = float(r.get("group_previous") or 0)
        cc = float(r.get("company_current") or 0)
        cp = float(r.get("company_previous") or 0)

        totals["group_current"] += gc
        totals["group_previous"] += gp
        totals["company_current"] += cc
        totals["company_previous"] += cp

        FootnoteLineItem.objects.create(
            footnote=footnote,
            label=r["label"],
            group_current=gc,
            group_previous=gp,
            company_current=cc,
            company_previous=cp,
            order=i
        )
    
    return JsonResponse({
        "status": "success",
        "totals": totals
    })

def build_footnote_rtf(footnote):
    html = """
    <table border="1">
        <tr>
            <th>Label</th>
            <th>Group Current</th>
            <th>Group Prev</th>
            <th>Company Current</th>
            <th>Company Prev</th>
        </tr>
    """

    totals = {
        "gc": 0, "gp": 0, "cc": 0, "cp": 0
    }

    for line in footnote.lines.all():
        gc = line.group_current or 0
        gp = line.group_previous or 0
        cc = line.company_current or 0
        cp = line.company_previous or 0

        totals["gc"] += gc
        totals["gp"] += gp
        totals["cc"] += cc
        totals["cp"] += cp

        html += f"""
        <tr>
            <td>{line.label}</td>
            <td>{gc}</td>
            <td>{gp}</td>
            <td>{cc}</td>
            <td>{cp}</td>
        </tr>
        """

    html += f"""
    <tr>
        <td><b>Total</b></td>
        <td><b>{totals['gc']}</b></td>
        <td><b>{totals['gp']}</b></td>
        <td><b>{totals['cc']}</b></td>
        <td><b>{totals['cp']}</b></td>
    </tr>
    </table>
    """

    return html_to_rtf_ascii(html)

def map_field_to_concept(field_key):
    if not field_key:
        return None

    form_field = FormField.objects.filter(
        input_key=field_key
    ).select_related("taxonomy_concept").first()

    if form_field and form_field.taxonomy_concept:
        return form_field.taxonomy_concept

    suffixes = [
        "_group_current",
        "_group_prev",
        "_company_current",
        "_company_prev",
        "_note",
        "_label",
    ]

    base_key = field_key

    for suffix in suffixes:
        if field_key.endswith(suffix):
            base_key = field_key.replace(suffix, "")
            break

    form_field = FormField.objects.filter(
        input_key=base_key
    ).select_related("taxonomy_concept").first()

    if form_field and form_field.taxonomy_concept:
        return form_field.taxonomy_concept

    form_field = FormField.objects.filter(
        input_key__startswith=base_key
    ).select_related("taxonomy_concept").first()

    if form_field and form_field.taxonomy_concept:
        return form_field.taxonomy_concept

    normalized_code = base_key.replace("_", "").lower()

    concept = TaxonomyConcept.objects.filter(
        taxonomy_code__iexact=normalized_code
    ).first()

    if concept:
        return concept

    concept = TaxonomyConcept.objects.filter(
        taxonomy_code__icontains=normalized_code
    ).first()

    if concept:
        return concept

    print(f"⚠️ No concept mapping found for field_key: {field_key}")
    return None


def get_context_by_field_key(job, field_key, concept=None):
    from datetime import date
    is_prev = "_prev" in field_key
    is_curr = "_current" in field_key or not is_prev

    is_group = "_group_" in field_key
    is_company = "_company_" in field_key

    period_type = "instant"

    if concept and concept.period_type == "duration":
        period_type = "duration"
    contexts = Context.objects.filter(job=job)

    if period_type == "instant":
        contexts = contexts.filter(period_type="instant")
    else:
        contexts = contexts.filter(period_type="duration")
    selected_context = None

    if is_curr:
        selected_context = contexts.order_by(
            "-instant_date" if period_type == "instant" else "-end_date"
        ).first()

    elif is_prev:
        ordered = list(contexts.order_by(
            "-instant_date" if period_type == "instant" else "-end_date"
        ))
        if len(ordered) > 1:
            selected_context = ordered[1]

    if not selected_context:
        return None

    if is_company:
        separate_ctx = Context.objects.filter(
            job=job,
            context_code=selected_context.context_code + "_SeparateMember"
        ).first()

        if separate_ctx:
            return separate_ctx

    if is_group:
        return selected_context

    return selected_context

def create_footnote_from_rows(job, base_key, rows):
    if not rows:
        return
    concept = map_field_to_concept(base_key)
    if not concept:
        print(f"⚠️ create_footnote_from_rows: no concept for '{base_key}'")
        return
    context = get_context_by_field_key(
        job,
        base_key + "_group_current",
        concept
    )
    if not context:
        context = get_default_context(job)
    if not context:
        print(f"⚠️ create_footnote_from_rows: no context for '{base_key}'")
        return

    footnote, _ = XBRLFootnote.objects.get_or_create(
        job=job,
        concept=concept,
        context=context
    )

    footnote.lines.all().delete()

    for i, r in enumerate(rows):
        FootnoteLineItem.objects.create(
            footnote=footnote,
            label=r.get("label", ""),
            group_current=r.get("group_current") or None,
            group_previous=r.get("group_previous") or None,
            company_current=r.get("company_current") or None,
            company_previous=r.get("company_previous") or None,
            order=i
        )

@login_required
def serve_pdf(request, job_id):
    filing_job = get_object_or_404(FilingJob, id=job_id, is_deleted=False)
    doc = SourceDocument.objects.filter(
        job=filing_job,
        document_type='PDF'
    ).order_by('-created_at').first()

    if not doc:
        raise Http404("No PDF found")

    file_path = os.path.normpath(doc.file_path)

    if not os.path.isabs(file_path):
        from django.conf import settings
        file_path = os.path.join(settings.BASE_DIR, file_path)

    if not os.path.exists(file_path):
        raise Http404(f"PDF file not found at: {file_path}")

    return FileResponse(open(file_path, 'rb'), content_type='application/pdf')