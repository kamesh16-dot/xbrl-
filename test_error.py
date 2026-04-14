import os
import django

print("Setting up Django...")
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fintag_project.settings')
django.setup()
print("Django setup complete.")

from fintagapp.models import FilingJob, SourceDocument
print("Models imported.")

job = FilingJob.objects.filter(status="error").order_by('-created_at').first()
if job:
    print(f"Testing Job {job.id}")
    # Import views inside here to see if it hangs
    print("Importing process_filing_background...")
    from fintagapp.views import process_filing_background
    print("Import complete.")
    pdf_doc = SourceDocument.objects.filter(job=job, document_type="PDF").first()
    xhtml_doc = SourceDocument.objects.filter(job=job, document_type="XHTML").first()
    
    if pdf_doc:
        print(f"Processing PDF: {pdf_doc.file_path}")
        xhtml_path = xhtml_doc.file_path if xhtml_doc else pdf_doc.file_path.replace(".pdf", ".xhtml")
        xhtml_filename = os.path.basename(xhtml_path)
        
        # Test the process_filing_background synchronously
        try:
            process_filing_background(job.id, pdf_doc.file_path, xhtml_path, xhtml_filename)
            print("Processing finished successfully.")
        except Exception as e:
            import traceback
            traceback.print_exc()
else:
    print("No jobs with error status found.")
