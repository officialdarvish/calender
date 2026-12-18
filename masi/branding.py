"""Serve the approved logo's optimized web asset as a first-party public asset."""
from hashlib import sha256
from pathlib import Path
from django.conf import settings
from django.http import FileResponse, Http404
from django.views.decorators.http import require_safe

LOGO = Path(__file__).parent / "templates" / "masi-logo.webp"

def context(request):
    return {"brand_logo_available": LOGO.is_file(), "brand_asset_revision": ASSET_REVISION}

@require_safe
def logo(request):
    if not LOGO.is_file():
        raise Http404
    response = FileResponse(LOGO.open("rb"), content_type="image/webp")
    response["Cache-Control"] = "public, max-age=3600"
    response["X-Content-Type-Options"] = "nosniff"
    return response

ATELIER_WIDTHS = (560, 1080)

def atelier_path(width):
    return LOGO.parent / f"rose-atelier-{width}.webp"

@require_safe
def atelier_hero(request, width):
    if width not in ATELIER_WIDTHS:
        raise Http404
    asset = atelier_path(width)
    if not asset.is_file():
        raise Http404
    response = FileResponse(asset.open("rb"), content_type="image/webp")
    response["Cache-Control"] = "public, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_safe
def atelier_auth(request):
    asset = LOGO.parent / "rose-auth.webp"
    if not asset.is_file():
        raise Http404
    response = FileResponse(asset.open("rb"), content_type="image/webp")
    response["Cache-Control"] = "public, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_safe
def rose_letter_art(request):
    if request.get_host().lower() != settings.PUBLIC_HOST.lower():
        raise Http404
    asset = LOGO.parent / "mail" / "rose-letter-v1.jpg"
    if not asset.is_file():
        raise Http404
    response = FileResponse(asset.open("rb"), content_type="image/jpeg")
    response["Cache-Control"] = "public, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    return response


# Only these reviewed presentation files are public. Never serve a user-supplied path.
SHARED_ASSETS = {
    **{f"rose-studio-{scene}-{width}.webp": (f"rose-studio-{scene}-{width}.webp", "image/webp")
       for scene, widths in (("home", (560, 1080)), ("login", (560, 1080)), ("desk", (800,)))
       for width in widths},
    "study-desk-v1.svg": ("study-desk-v1.svg", "image/svg+xml"),
    "teacher-reference-v1.webp": ("teacher-reference-v1.webp", "image/webp"),
    "teacher-reference-v1-small.webp": ("teacher-reference-v1-small.webp", "image/webp"),
    "support-widget.css": ("support-widget.css", "text/css; charset=utf-8"),
    "support-widget.js": ("support-widget.js", "text/javascript; charset=utf-8"),
    "site.css": ("site-style.css", "text/css; charset=utf-8"),
    "student-copy.js": ("student-copy.html", "text/javascript; charset=utf-8"),
    **{f"lora-{part}-v37.woff2": (f"fonts/lora-{part}-v37.woff2", "font/woff2")
       for part in ("latin", "latin-ext", "cyrillic", "cyrillic-ext")},
}


def presentation_revision():
    """Fingerprint exactly the shared CSS/JS bundle, once per running release."""
    digest = sha256()
    for name in sorted(SHARED_ASSETS):
        if name.endswith((".css", ".js")):
            filename, _ = SHARED_ASSETS[name]
            digest.update(name.encode("ascii") + b"\0")
            digest.update(sha256((LOGO.parent / filename).read_bytes()).digest())
    return digest.hexdigest()[:16]


ASSET_REVISION = presentation_revision()


@require_safe
def shared_asset(request, name):
    if name not in SHARED_ASSETS:
        raise Http404
    filename, content_type = SHARED_ASSETS[name]
    asset = LOGO.parent / filename
    if not asset.is_file():
        raise Http404
    response = FileResponse(asset.open("rb"), content_type=content_type)
    response["Cache-Control"] = "public, max-age=86400" if name.endswith(".woff2") else "public, max-age=3600"
    response["X-Content-Type-Options"] = "nosniff"
    return response
