"""Owner-only mail settings served on the teacher host."""
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods
from . import mail_transport, smtp_profile, web

_MESSAGES = {
    'saved': ('اتصال و ورود SMTP تأیید شد. فرستنده ذخیره شده است.', 'SMTP authentication passed. The sender is saved.'),
    'reset': ('تنظیمات فرستنده به تنظیمات سرور برگشت.', 'The mail sender now uses the server settings.'),
    'confirmation_failed': ('رمز ورود پنل صحیح نیست.', 'The panel password is incorrect.'),
    'invalid_request': ('آدرس ایمیل و رمز برنامهٔ 16 کاراکتری را بررسی کن.', 'Check the email address and 16-character app password.'),
    'smtp_authentication': ('گوگل ورود SMTP را نپذیرفت. ایمیل و رمز برنامه را بررسی کن.', 'Google rejected SMTP sign-in. Check the email and app password.'),
    'tls_certificate': ('بررسی گواهی اتصال امن ناموفق بود. تنظیم فعلی تغییر نکرد.', 'TLS certificate verification failed. The current sender was not changed.'),
    'connection_unavailable': ('اتصال به سرویس ایمیل برقرار نشد. تنظیم فعلی تغییر نکرد.', 'Could not connect to the mail service. The current sender was not changed.'),
    'save_failed': ('ذخیره تنظیمات ممکن نبود.', 'Could not save mail settings.'),
}


@require_http_methods(['GET', 'POST'])
@web.guard('teacher')
@csrf_protect
@never_cache
def settings_page(request):
    if not request.user.is_superuser:
        return web.fail('forbidden',403)
    result = request.session.pop('mail_sender_result','')
    code = 200
    if request.method == 'POST':
        action = request.POST.get('action')
        password = request.POST.get('panel_password','')
        if not password or len(password) > 1024 or not request.user.check_password(password):
            result,code = 'confirmation_failed',403
        elif action == 'reset':
            try:
                smtp_profile.reset()
            except OSError:
                result,code = 'save_failed',503
            else:
                request.session['mail_sender_result'] = 'reset'
                return redirect('/settings/email/')
        elif action == 'save':
            try:
                profile = smtp_profile.clean(request.POST.get('email',''), request.POST.get('app_password',''),
                                             request.POST.get('notifications') == 'on')
            except (ValidationError, ValueError):
                result,code = 'invalid_request',400
            else:
                result = mail_transport.probe(profile)
                if result:
                    code = 422
                else:
                    try:
                        smtp_profile.write(profile)
                    except OSError:
                        result,code = 'save_failed',503
                    else:
                        request.session['mail_sender_result'] = 'saved'
                        return redirect('/settings/email/')
        else:
            result,code = 'invalid_request',400
    response = render(request,'smtp-settings.html',{'sender':mail_transport.summary(),
                      'result':_MESSAGES.get(result), 'error': code >= 400},status=code)
    response['X-Robots-Tag'] = 'noindex, nofollow'
    return response
