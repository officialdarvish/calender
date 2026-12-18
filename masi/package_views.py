"""Public catalog and authenticated package / trial endpoints."""
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from django.shortcuts import render
from django.http import Http404
from . import web, packages, orders
from .student_views import student_session

@require_GET
def catalog(request):
    if web.panel(request): return web.fail('not_found',404)
    from .pricing import quote as standard_lesson_quote
    with web.schedule().connect() as db:
        db.execute('BEGIN')
        return web.reply({'prices':packages.prices(db),'max_count':packages.MAX_COUNT,
                          'standard_lesson_rates':{str(d):standard_lesson_quote(db,d)['amount'] for d in (25,50)}})

@require_GET
def trial_info(request):
    if web.panel(request): return web.fail('not_found',404)
    try:
        s=web.schedule()
        with s.write() as db:
            from .orders import expire
            expire(db,int(s._now(None)))
            return web.reply({'eligible':not request.user.is_authenticated or (student_session(request) and packages.eligible(db,web.student(request))), 'duration':packages.TRIAL_DURATION, 'questions':packages.questions(db,request.GET.get('lang','en'))})
    except ValueError: return web.fail('invalid_request',400)

@require_POST
@web.guard('student')
def trial_book(request):
    d=web.data(request)
    return web.reply({'id':packages.trial(web.schedule(),web.student(request),web.start(d['start']),d['zone'],d['language'],d['answers'])},201)

@require_GET
@web.guard('student')
def wallet(request):
    with web.schedule().connect() as db:
        return web.reply({'packages':packages.credits(db,web.student(request)), 'late_moves':packages.late_move_requests(db,web.student(request))})

@require_POST
@web.guard('student')
def credit_book(request):
    d=web.data(request)
    return web.reply({'id':packages.reserve(web.schedule(),web.student(request),d['order_id'],d['token'],web.start(d['start']),d['zone'],d['language'])},201)

@require_http_methods(['GET','POST'])
@web.guard('teacher')
def teacher_settings(request):
    s=web.schedule()
    with s.write() as db:
        if request.method=='POST':
            d=web.data(request)
            if set(d)=={'prices'}: packages.set_prices(db,d['prices'])
            elif set(d)=={'language','questions'}: packages.set_questions(db,d['language'],d['questions'])
            else: raise ValueError('invalid settings')
        return web.reply({'prices':packages.prices(db),'questions':{lang:packages.questions(db,lang) for lang in packages.LANGS}})

@require_POST
@web.guard('teacher')
def no_show(request,pk):
    packages.mark_no_show(web.schedule(),pk)
    return web.reply({'ok':True})

@require_GET
@web.guard('teacher')
def settings_page(request):
    response=render(request,'package-settings.html')
    response['Cache-Control']='no-store'
    response['X-Robots-Tag']='noindex, nofollow'
    return response

@require_POST
@web.guard('student')
def late_move(request,pk):
    d=web.data(request)
    return web.reply(packages.request_late_move(web.schedule(),web.student(request),pk,web.start(d['start']),d['zone'],d['language']))

@require_http_methods(['GET','POST'])
@web.guard('teacher')
def late_moves(request):
    s=web.schedule()
    if request.method=='POST':
        d=web.data(request)
        packages.decide_late_move(s,web.student(request),d['id'],d['approve'],fee_received=d.get('fee_received',False))
    with s.connect() as db:
        return web.reply({'requests':packages.late_move_requests(db)})
