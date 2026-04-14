import os
import django

print("Setting up Django...")
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fintag_project.settings')
django.setup()
print("Django setup complete.")

from fintagapp.models import FilingJob, SourceDocument
from fintagapp.views import process_filing_background

# Find an error job that has a valid existing PDF file
jobs = FilingJob.objects.filter(status="error").order_by('-created_at')
valid_job = None
valid_pdf_path = None

for job in jobs:
    pdf_doc = SourceDocument.objects.filter(job=job, document_type="PDF").first()
    if pdf_doc and os.path.exists(pdf_doc.file_path):
        valid_job = job
        valid_pdf_path = pdf_doc.file_path
        break

if valid_job:
    print(f"Testing Job {valid_job.id}")
    print(f"Processing PDF: {valid_pdf_path}")
    
    xhtml_doc = SourceDocument.objects.filter(job=valid_job, document_type="XHTML").first()
    xhtml_path = xhtml_doc.file_path if xhtml_doc else valid_pdf_path.replace(".pdf", ".xhtml")
    xhtml_filename = os.path.basename(xhtml_path)
    
    try:
        process_filing_background(valid_job.id, valid_pdf_path, xhtml_path, xhtml_filename)
        print("Processing finished successfully.")
    except Exception as e:
        import traceback
        traceback.print_exc()
else:
    print("No jobs with error status and existing PDF files found.")
