"""Only authenticated active superusers on the teacher host may control backups."""
from django.conf import settings
from django.http import FileResponse
from django.shortcuts import render,redirect
from django.views.decorators.http import require_GET,require_http_methods
from . import web,backup_control as control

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

@require_http_methods(["GET","POST"])
@web.guard("teacher")
def page(request):
    if not request.user.is_superuser:
        return web.fail("forbidden",403)
    report=control.report()
    if request.method=="POST":
        if not report["configured"] or report.get("paused"):
            return web.fail("backup_not_configured_or_paused",503)
        control.submit(settings.DATA_DIR,request.POST.get("action"))
        return private(redirect("/backups/"))
    report["pending"]=control.pending(settings.DATA_DIR)
    return private(render(request,"backups.html",{"report":report}))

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
