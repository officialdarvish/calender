"""Native teacher sign-in form; keep browser CSRF and host-only session protection."""
from django.contrib.auth import login
from django.http import Http404
from django.shortcuts import render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods
from django.views.csrf import csrf_failure as default_csrf_failure
from .teacher_identity import authenticate_teacher

def language(request):
    value=request.GET.get("lang") or request.POST.get("lang")
    return value if value in ("fa","en") else ""

def page(request, *, error="", status=200, identifier=""):
    from .web import panel
    if not panel(request):
        raise Http404
    u=request.user
    signed=u.is_authenticated and u.is_active and u.is_staff
    if not signed and not error and request.GET.get("signed")=="1":
        error="session_unavailable"
    response=render(request,"teacher.html",{
        "panel_initial_lang":language(request),
        "panel_login_error":error,
        "panel_identifier":identifier,
    },status=status)
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    response["Referrer-Policy"]="same-origin"
    return response

@never_cache
@sensitive_post_parameters("password")
@require_http_methods(["GET","POST"])
@csrf_protect
def signin(request):
    from .web import panel
    if not panel(request):
        raise Http404
    if request.method=="GET":
        return page(request)
    identifier=request.POST.get("email","").strip()
    password=request.POST.get("password","")
    u=authenticate_teacher(request,identifier,password) if identifier and password and len(identifier)<=254 and len(password)<=4096 else None
    if not u:
        return page(request,error="invalid_credentials",status=401,identifier=identifier[:254])
    login(request,u)
    # Persist before the redirect; the middleware still owns the host-only cookie.
    request.session.save()
    # A same-host redirect confirms the browser actually retained its session.
    return redirect("/?signed=1"+("&lang="+language(request) if language(request) else ""))

def csrf_failure(request, reason=""):
    from .web import panel
    if panel(request) and request.path in ("/login","/login/") and request.method=="POST":
        return page(request,error="csrf_failed",status=403)
    return default_csrf_failure(request,reason=reason)
