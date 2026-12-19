"""Server-rendered public content with canonical language URLs."""
import os
import re
from xml.etree import ElementTree as ET
from django.conf import settings
from django.http import Http404, HttpResponse, HttpResponsePermanentRedirect
from django.shortcuts import render
from django.views.decorators.http import require_GET,require_http_methods,require_POST,require_safe
from . import content,web
from .extras import LANGS
from .teacher_intro import introduction
from . import classroom, classroom_copy, contact_copy, page_access, public_info, rose_index

LANGUAGE_NAMES={'fa':'فارسی','en':'English','zh':'简体中文','tr':'Türkçe','ru':'Русский','uk':'Українська','ar':'العربية'}
CODES={'zh':'zh-Hans'}
COPY={
 'fa':('خانه','رزرو کلاس','مقاله‌ها','انگلیسی رو با تمرین یک‌به‌یک یاد بگیر','زمان مناسب خودت را انتخاب کن. ساعت‌ها به وقت محلی تو هستند.','درباره مدرس','تماس و پشتیبانی','اطلاعات معرفی هنوز وارد نشده است.','انتخاب زبان','مقاله‌ای منتشر نشده است.','ورود و کلاس‌های من'),
 'en':('Home','Book a class','Articles','Make English yours, one lesson at a time','Choose a time that works for you. Times are shown in your time zone.','About the teacher','Contact & support','Teacher information has not been added.','Choose your language','No published articles yet.','Sign in and my classes'),
 'zh':('首页','预约课程','文章','一对一，轻松学英语','选择适合你的时间，课程按你的当地时间显示。','关于教师','联系与支持','教师资料尚未填写。','选择语言','暂无已发布文章。','登录和我的课程'),
 'tr':('Ana sayfa','Ders ayırt','Makaleler','Bire bir derslerle İngilizce öğren','Sana uygun zamanı seç. Saatler yerel saatine göre gösterilir.','Öğretmen hakkında','İletişim ve destek','Öğretmen bilgileri henüz eklenmedi.','Dil seçin','Henüz yayınlanmış makale yok.','Giriş ve derslerim'),
 'ru':('Главная','Записаться','Статьи','Английский с индивидуальным подходом','Выбирайте удобное время. Часы в вашем часовом поясе.','О преподавателе','Контакты и поддержка','Информация о преподавателе пока не добавлена.','Выберите язык','Пока нет опубликованных статей.','Войти и мои уроки'),
 'uk':('Головна','Записатися','Статті','Англійська на індивідуальних заняттях','Обирайте зручний час. Години у вашому часовому поясі.','Про викладача','Контакти й підтримка','Інформацію про викладача ще не додано.','Оберіть мову','Опублікованих статей ще немає.','Увійти і мої уроки'),
 'ar':('الرئيسية','حجز درس','المقالات','تعلّم الإنجليزية درسًا بدَرس','اختر الوقت المناسب لك. الأوقات حسب منطقتك الزمنية.','عن المدرس','التواصل والدعم','لم تُضف معلومات المدرس بعد.','اختر اللغة','لا توجد مقالات منشورة بعد.','تسجيل الدخول ودروسي'),
}
ARTICLE_MISSING={
    'fa':'مقاله پیدا نشد', 'en':'Article not found', 'zh':'未找到文章',
    'tr':'Makale bulunamadı', 'ru':'Статья не найдена',
    'uk':'Статтю не знайдено', 'ar':'لم نتمكن من العثور على المقالة',
}
PAGE_MISSING={
    'fa':'صفحه پیدا نشد', 'en':'Page not found', 'zh':'未找到页面',
    'tr':'Sayfa bulunamadı', 'ru':'Страница не найдена',
    'uk':'Сторінку не знайдено', 'ar':'الصفحة غير موجودة',
}
KEYS=('home','book','articles','hero','sub','profile','contact','notset','choose','empty','signin')

def missing_page(request,lang,title):
    response=render(request, 'article-not-found.html', {
        'lang':lang, 'direction':'rtl' if lang in ('fa','ar') else 'ltr',
        'title':title, 'copy':dict(zip(KEYS,COPY[lang])),
    }, status=404)
    response['X-Robots-Tag']='noindex'
    return response

def not_found(request,exception):
    # Keep API and teacher-host failures out of the public recovery navigation.
    from django.views.defaults import page_not_found
    if web.panel(request) or request.path_info.startswith('/api/'):
        return page_not_found(request,exception)
    prefix=request.path_info.split('/',2)[1]
    lang=prefix if prefix in LANGUAGE_NAMES else 'en'
    return missing_page(request,lang,PAGE_MISSING[lang])

def absolute(path):
    return 'https://'+settings.PUBLIC_HOST+path
def ensure_public(request,lang=None):
    if web.panel(request) or (lang is not None and lang not in LANGS):
        raise Http404
def alternates(kind,rows=None):
    if kind=='article':
        return [{'code':CODES.get(r['lang'],r['lang']),'name':LANGUAGE_NAMES[r['lang']],
                 'url':absolute('/'+r['lang']+'/articles/'+r['slug']+'/')} for r in rows]
    suffix={'articles':'/articles/','meet':'/meet-masi/','support':'/support/','privacy':'/privacy/'}.get(kind,'/')
    return [{'code':CODES.get(l,l),'name':n,'url':absolute('/'+l+suffix)} for l,n in LANGUAGE_NAMES.items()]
def context(lang,kind,canonical,**extra):
    return dict(lang=lang,access=page_access.labels(lang),share_image=absolute('/brand/logo.webp'),direction='rtl' if lang in ('fa','ar') else 'ltr',
                copy=dict(zip(KEYS,COPY[lang])),index_copy=dict(zip(rose_index.KEYS,rose_index.COPY[lang])),info=public_info.labels(lang),contact_labels=contact_copy.labels(lang),chat_label=dict(zip(LANGUAGE_NAMES,('گفت‌وگو','Chat','私信','Sohbet','Чат','Чат','المحادثة')))[lang],kind=kind,canonical=absolute(canonical),
                languages=LANGUAGE_NAMES.items(),alternates=alternates(kind) if kind!='article' else [],**extra)
TRIAL_COPY={
 'en':('Want a free trial lesson?','Book a free {minutes}-minute trial'), 'fa':('کلاس آزمایشی رایگان می‌خواهید؟','رزرو آزمایشی رایگان {minutes} دقیقه‌ای'),
 'zh':('想免费试听吗？','预约{minutes}分钟免费试听'), 'tr':('Ücretsiz deneme dersi ister misiniz?','Ücretsiz {minutes} dakikalık deneme dersi ayırt'),
 'ru':('Хотите бесплатный пробный урок?','Записаться на бесплатный урок {minutes} минут'), 'uk':('Хочете безкоштовне пробне заняття?','Записатися на безкоштовне заняття {minutes} хвилин'),
 'ar':('هل تريد درسًا تجريبيًا مجانيًا؟','احجز درسًا تجريبيًا مجانيًا لمدة {minutes} دقيقة'),
}
# Homepage trial hero: keep all navigation and onboarding copy localized.
TRIAL_HOME_COPY={
 'en':('New students','A free {minutes}-minute lesson to meet your teacher.','See lesson packages','Choose a time','Tell us your goals','Meet your teacher'),
 'fa':('زبان‌آموزان جدید','در یک جلسهٔ رایگان {minutes} دقیقه‌ای با مدرس آشنا شو.','دیدن پکیج‌های کلاس','یک زمان انتخاب کن','هدفت را بگو','با مدرس آشنا شو'),
 'zh':('新学员','通过一节{minutes}分钟的免费试听课认识你的老师。','查看课程套餐','选择时间','告诉我们你的目标','认识你的老师'),
 'tr':('Yeni öğrenciler','Öğretmeninle tanışmak için {minutes} dakikalık ücretsiz bir ders.','Ders paketlerini gör','Bir saat seç','Hedeflerini paylaş','Öğretmeninle tanış'),
 'ru':('Для новых учеников','Бесплатный {minutes}-минутный урок, чтобы познакомиться с преподавателем.','Посмотреть пакеты занятий','Выберите время','Расскажите о своих целях','Познакомьтесь с преподавателем'),
 'uk':('Для нових учнів','Безкоштовне {minutes}-хвилинне заняття, щоб познайомитися з викладачем.','Переглянути пакети занять','Оберіть час','Розкажіть про свої цілі','Познайомтеся з викладачем'),
 'ar':('للطلاب الجدد','درس مجاني مدته {minutes} دقيقة للتعرّف على مدرّسك.','عرض باقات الدروس','اختر وقتًا','أخبرنا بأهدافك','تعرّف على مدرّسك'),
}

def trial_context(request,lang):
    from .student_views import student_session
    from .packages import eligible
    from .orders import expire
    u=request.user
    ok=not u.is_authenticated
    if student_session(request):
        s=web.schedule()
        with s.write() as db:
            expire(db,int(s._now(None)))
            ok=eligible(db,web.student(request))
    from .scheduling import TRIAL_DURATION
    return dict(signed_in=student_session(request),trial_eligible=ok,trial_title=TRIAL_COPY[lang][0],
                trial_button=TRIAL_COPY[lang][1].format(minutes=TRIAL_DURATION))

@require_GET
def root(request):
    if web.panel(request):
        return web.landing(request)
    c=context('en','choose','/',title='Masi English',description='Private English lessons')
    c['xdefault']=absolute('/')
    c.update(trial_context(request,c['lang']))
    response=render(request,'public.html',c)
    if request.user.is_authenticated: response['Cache-Control']='private, no-store'
    return response
@require_safe
def localized_home_redirect(request,lang):
    ensure_public(request,lang)
    query=request.META.get('QUERY_STRING','')
    return HttpResponsePermanentRedirect(f'/{lang}/'+('?' + query if query else ''))

@require_GET
def home(request,lang):
    ensure_public(request,lang)
    from . import atelier, branding
    c=context(lang,'home','/'+lang+'/',title='Masi English · '+classroom_copy.labels(lang)['heading']+' '+classroom_copy.labels(lang)['accent'],description=atelier.COPY[lang][3],
              contacts=contact_copy.display_contacts(lang,content.public_contacts(web.schedule(),lang)),teacher_intro=introduction(lang))
    c['xdefault']=absolute('/')
    c.update(trial_context(request,lang))
    from .scheduling import TRIAL_DURATION
    c['trial_home']=dict(zip(('badge','subtitle','packages','time','goals','meet'),
                             (line.format(minutes=TRIAL_DURATION) for line in TRIAL_HOME_COPY[lang])))
    c['trial_explainer']=c['info']['trial_note'].format(minutes=TRIAL_DURATION)
    c['atelier']=dict(zip(atelier.KEYS,atelier.COPY[lang]))
    c['classroom_copy']=classroom_copy.labels(lang)
    c['classroom_media']=classroom.context(request,lang)
    c['atelier_art_available']=all(branding.atelier_path(width).is_file() for width in branding.ATELIER_WIDTHS)
    response=render(request,'public.html',c)
    if request.user.is_authenticated or c['classroom_media']['editable']: response['Cache-Control']='private, no-store'
    return response
@require_GET
def meet_masi(request,lang):
    ensure_public(request,lang)
    from .ribbon_header import public_labels
    s=web.schedule()
    intro=introduction(lang)
    c=context(lang,'meet',f'/{lang}/meet-masi/',title=public_labels(lang)['meet']+' · Masi English',
              description=intro['intro'],profile=content.profile(s,lang),teacher_intro=intro,
              contacts=contact_copy.display_contacts(lang,content.public_contacts(s,lang,include_site_defaults=True)))
    c['xdefault']=absolute('/en/meet-masi/')
    c['classroom_copy']=classroom_copy.labels(lang)
    c['classroom_media']=classroom.context(request,lang)
    c.update(trial_context(request,lang))
    response=render(request,'public.html',c)
    if request.user.is_authenticated or c['classroom_media']['editable']: response['Cache-Control']='private, no-store'
    return response
@require_GET
def info_page(request,lang,kind):
    ensure_public(request,lang)
    info=public_info.labels(lang)
    contacts=contact_copy.display_contacts(lang,content.public_contacts(web.schedule(),lang,include_site_defaults=True)) if kind=='support' else []
    c=context(lang,kind,f'/{lang}/{kind}/',title=info[kind]+' · Masi English',
              description=info['support_note'] if kind=='support' else info['provided'],contacts=contacts)
    c['xdefault']=absolute(f'/en/{kind}/')
    response=render(request,'public.html',c)
    if request.user.is_authenticated: response['Cache-Control']='private, no-store'
    return response

@require_GET
def book(request):
    ensure_public(request)
    return web.landing(request)
@require_GET
def articles(request,lang):
    ensure_public(request,lang)
    schedule=web.schedule()
    rows=content.list_articles(schedule,lang)
    ctx=context(lang,'articles','/'+lang+'/articles/',
                title='Masi English · '+COPY[lang][2],description=COPY[lang][2],articles=rows)
    published={CODES.get(code,code) for code in content.published_article_languages(schedule)} if rows else set()
    ctx['alternates']=[alt for alt in ctx['alternates'] if alt['code'] in published]
    response=render(request,'public.html',ctx)
    if not rows:
        response['X-Robots-Tag']='noindex, follow'
    return response
@require_GET
def article(request,lang,slug):
    ensure_public(request,lang)
    s=web.schedule()
    row=content.get_article(s,lang,slug)
    if not row:
        return missing_page(request,lang,ARTICLE_MISSING[lang])
    c=context(lang,'article','/'+lang+'/articles/'+slug+'/',title=row['title'],description=row['description'],article=row)
    c['alternates']=alternates('article',content.translations(s,row))
    if row['image_url']:
        c['share_image']=row['image_url']
    return render(request,'public.html',c)
@require_GET
def robots(request):
    if web.panel(request):
        return HttpResponse('User-agent: *\nDisallow: /\n',content_type='text/plain')
    return HttpResponse('User-agent: *\nDisallow: /api/\nDisallow: /articles/manage\nSitemap: '+absolute('/sitemap.xml')+'\n',content_type='text/plain')
@require_GET
def sitemap(request):
    ensure_public(request)
    root=ET.Element('urlset',xmlns='http://www.sitemaps.org/schemas/sitemap/0.9')
    paths=['/']
    rows=content.list_articles(web.schedule())
    published={r['lang'] for r in rows}
    for lang in LANGUAGE_NAMES:
        paths.extend(('/'+lang+'/', '/'+lang+'/meet-masi/', '/'+lang+'/support/', '/'+lang+'/privacy/'))
        if lang in published:
            paths.append('/'+lang+'/articles/')
    paths.extend('/'+r['lang']+'/articles/'+r['slug']+'/' for r in rows)
    for path in paths:
        ET.SubElement(ET.SubElement(root,'url'),'loc').text=absolute(path)
    return HttpResponse(ET.tostring(root,encoding='utf-8',xml_declaration=True),content_type='application/xml')
@require_GET
def verification(request,filename):
    ensure_public(request)
    configured=os.environ.get('MASI_GOOGLE_VERIFICATION_FILE','')
    if filename!=configured or not re.fullmatch(r'google[A-Za-z0-9_-]+\.html',filename):
        raise Http404
    return HttpResponse('google-site-verification: '+filename,content_type='text/plain')
@require_http_methods(['GET','POST'])
@web.guard('teacher')
def teacher_articles(request):
    s=web.schedule()
    if request.method=='GET':
        return web.reply({'articles':content.list_articles(s,published=False)})
    return web.reply({'id':content.save_article(s,web.data(request,limit=250000))},201)
@require_http_methods(['GET','POST'])
@web.guard('teacher')
def teacher_profile(request):
    s=web.schedule()
    if request.method=='GET':
        return web.reply({'profile':content.profile(s,content.lang_ok(request.GET['lang']))})
    content.save_profile(s,web.data(request))
    return web.reply({'ok':True})
@require_GET
@web.guard('teacher')
def manage(request):
    response=render(request,'content-editor.html',{'classroom_editor_url': absolute('/teacher/public-editor/?lang=fa&page=meet')})
    response['X-Robots-Tag']='noindex, nofollow'
    response['Cache-Control']='no-store'
    return response
@require_GET
@web.guard('teacher')
def preview(request,pk):
    row=content.get_by_id(web.schedule(),pk)
    if not row:
        raise Http404
    c=context(row['lang'],'article','/'+row['lang']+'/articles/'+row['slug']+'/',title=row['title'],description=row['description'],article=row,private_preview=True)
    response=render(request,'public.html',c)
    response['X-Robots-Tag']='noindex, nofollow'
    response['Cache-Control']='no-store'
    return response

@require_http_methods(['GET','POST'])
@web.guard('teacher')
def teacher_public_contacts(request):
    s=web.schedule()
    if request.method=='GET':
        return web.reply({"contacts":content.public_contact_settings(s)})
    content.save_public_contact_settings(s,web.data(request))
    return web.reply({"ok":True})
