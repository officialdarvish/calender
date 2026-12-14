"""Serve the approved logo's optimized web asset as a first-party public asset."""
from pathlib import Path
from django.http import FileResponse, Http404
from django.views.decorators.http import require_safe

LOGO = Path(__file__).parent / "templates" / "masi-logo.webp"

def context(request):
    return {"brand_logo_available": LOGO.is_file()}

@require_safe
def logo(request):
    from . import web
    if web.panel(request) or not LOGO.is_file():
        raise Http404
    response = FileResponse(LOGO.open("rb"), content_type="image/webp")
    response["Cache-Control"] = "public, max-age=3600"
    response["X-Content-Type-Options"] = "nosniff"
    return response
