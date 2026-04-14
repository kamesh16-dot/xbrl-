from django.utils.text import slugify
from fintagapp.models import XBRLTabsByFormat

def run():
    updated = 0

    for tab in XBRLTabsByFormat.objects.select_related("xbrl_format"):
        # format-safe prefix (important for duplicates like 11000000)
        format_slug = slugify(tab.xbrl_format.name)

        # final unique slug
        slug = f"{format_slug}-{tab.code}-{slugify(tab.label)}"

        if tab.slug != slug:
            tab.slug = slug
            tab.save(update_fields=["slug"])
            updated += 1

    print(f"✅ Updated {updated} tab slugs")