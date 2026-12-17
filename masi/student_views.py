"""Private student navigation with allowlisted return destinations."""
from django.conf import settings
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import render,redirect
from django.views.decorators.http import require_GET, require_http_methods
from urllib.parse import urlencode
from . import web
from .extras import LANGS

def student_session(request):
    u=request.user
    return u.is_authenticated and u.is_active and not u.is_staff

def page(request,mode):
    if web.panel(request):
        raise Http404
    lang=request.GET.get("lang","")
    if lang not in LANGS:
        lang=""
    destination=request.GET.get("next","book")
    if destination not in ("book","classes","chat"):
        destination="book"
    signed=student_session(request)
    if mode=="classes" and not signed:
        response=redirect("/login?"+urlencode({"next":"classes","lang":lang}))
    elif mode=="login" and signed:
        response=redirect("/"+destination+"?"+urlencode({"lang":lang}))
    else:
        from .student_identity import google
        google_id=settings.GOOGLE_STUDENT_CLIENT_ID if mode=="login" and google.available(request) else ""
        response=render(request,"booking.html" if mode=="book" else "student-account.html",
            {"page_mode":mode,"initial_lang":lang,"signed_in":signed,"destination":destination, "google_student_id":google_id})
        if google_id:
            response["Cross-Origin-Opener-Policy"]="same-origin-allow-popups"
    response["Referrer-Policy"]="no-referrer"
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response

@require_http_methods(["GET","POST"])
def login(request):
    if web.panel(request):
        from .teacher_login import signin
        return signin(request)
    if request.method!="GET":
        return HttpResponseNotAllowed(["GET"])
    return page(request,"login")

@require_GET
def classes(request):
    return page(request,"classes")
