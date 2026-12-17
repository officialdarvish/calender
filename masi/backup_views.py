"""Only authenticated active superusers on the teacher host may control backups."""
import re
from django.conf import settings
from django.http import FileResponse
from django.shortcuts import render,redirect
from django.views.decorators.http import require_GET,require_http_methods
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from . import web,backup_control as control,backup_credentials as credentials

def private(response):
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response

@require_GET
@web.guard("teacher")
def status(request):
    if not request.user.is_superuser:
        return web.fail("forbidden",403)
    return web.reply(control.report())

@sensitive_post_parameters("telegram_token","telegram_chat","panel_password")
@require_http_methods(["GET","POST"])
@web.guard("teacher")
@csrf_protect
def page(request):
    if not request.user.is_superuser:
        return web.fail("forbidden",403)
    report=control.report()
    result=None
    status=200
    if request.method=="POST":
        action=request.POST.get("action")
        if report.get("paused") or (not report["configured"] and action!="telegram-credentials"):
            return web.fail("backup_not_configured_or_paused",503)
        if action=="telegram-credentials":
            password=request.POST.get("panel_password","")
            if not report.get("credential_ready"):
                result,status="unavailable",503
            elif not password or len(password)>1024 or not request.user.check_password(password):
                result,status="password",403
            else:
                token=request.POST.get("telegram_token","").strip()
                chat=request.POST.get("telegram_chat","").strip()
                try:
                    if not re.fullmatch(r"[1-9][0-9]{0,15}",chat):
                        raise ValueError("invalid private chat")
                    sealed,stamp=credentials.seal(token,int(chat))
                    if not credentials.enqueue(settings.DATA_DIR,sealed,stamp):
                        result,status="busy",409
                    else:
                        return private(redirect("/backups/"))
                except (OSError,ValueError):
                    result,status="rejected",400
        else:
            control.submit(settings.DATA_DIR,action)
            return private(redirect("/backups/"))
    report["pending"]=control.pending(settings.DATA_DIR)
    queued=bool(report.get("credential_ready") and credentials.pending(settings.DATA_DIR))
    return private(render(request,"backups.html",{
        "report":report,"credential_error":result,"credential_pending":queued,
    },status=status))

@require_GET
@web.guard("teacher")
def download(request,name):
    if not request.user.is_superuser:
        return web.fail("forbidden",403)
    try:
        f=control.export_file(name)
    except FileNotFoundError:
        return web.fail("not_found",404)
    return private(FileResponse(f,as_attachment=True,filename=name,content_type="application/octet-stream"))
