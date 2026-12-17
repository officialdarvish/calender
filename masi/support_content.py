"""Owner-authored, plain-text support content stored in the backed-up schedule DB."""
import json
from django.views.decorators.http import require_GET
from . import support, web

LIMIT = 6

def read(schedule):
    with schedule.connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS support_content (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
        row = db.execute("SELECT payload FROM support_content WHERE id=1").fetchone()
    return json.loads(row[0]) if row else {}

def field(form, key, size):
    value = form.get(key, '').replace('\r\n', '\n').strip()
    if not value:
        return ''
    value = support.clean(value, size)
    if '<' in value or '>' in value:
        raise ValueError('plain_text_required')
    return value

def save(schedule, form):
    faq, replies = [], []
    hours = {lang: field(form, f'hours_{lang}', 1200) for lang in ('fa','en')}
    for i in range(LIMIT):
        item = {}
        for lang in ('fa','en'):
            q = field(form, f'question_{lang}_{i}', 150)
            a = field(form, f'answer_{lang}_{i}', 1200)
            if bool(q) != bool(a):
                raise ValueError('faq_pair_required')
            if q:
                item[lang] = {'question': q, 'answer': a}
        faq.append(item)
        replies.append(field(form, f'reply_{i}', 1000))
    read(schedule)
    with schedule.write() as db:
        db.execute("INSERT INTO support_content VALUES(1,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                   (json.dumps({'faq':faq,'hours':hours,'replies':replies}, ensure_ascii=False),))

def owner_form(schedule):
    data = read(schedule)
    faq, replies = data.get('faq', []), data.get('replies', [])
    return {'hours': data.get('hours', {}), 'rows': [
        {'index': i, 'faq': faq[i] if i < len(faq) else {}, 'reply': replies[i] if i < len(replies) else ''}
        for i in range(LIMIT)]}

@require_GET
def endpoint(request):
    if web.panel(request):
        return web.fail('not_found',404)
    lang = request.GET.get('lang') if request.GET.get('lang') in ('fa','en') else 'en'
    data = read(web.schedule())
    faq = [item.get(lang) or item.get('en') for item in data.get('faq', [])]
    hours = data.get('hours', {})
    return web.reply({'faq': [item for item in faq if item], 'hours': hours.get(lang) or hours.get('en') or ''})
