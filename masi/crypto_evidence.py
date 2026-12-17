"""Private payment screenshot evidence; never verifies or changes an order."""
import time

from django.http import HttpResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods
from . import support_image, web


from .crypto_store import evidence_metadata as metadata

def invoice(db,pk,student=None):
    if student is None:
        return db.execute("""SELECT o.state,o.payment_state FROM class_orders o
            JOIN crypto_invoices i ON i.order_id=o.id WHERE o.id=?""",(pk,)).fetchone()
    return db.execute("""SELECT o.state,o.payment_state FROM class_orders o
        JOIN crypto_invoices i ON i.order_id=o.id WHERE o.id=? AND o.student=?""",(pk,student)).fetchone()


def eligible(row):
    # Expired held payments may still need reconciliation, and paid invoices
    # may need proof. Cancellation without payment is intentionally excluded.
    return row['state'] in ('held','confirmed','expired') or row['payment_state'] in ('paid','review')


@require_http_methods(['GET','POST'])
@csrf_protect
@web.guard('student')
def receipt(request,pk):
    s=web.schedule()
    student=web.student(request)
    with s.connect() as db:
        row=invoice(db,pk,student)
        if not row:
            return web.fail('not_found',404)
        if request.method=='GET':
            return web.reply({'receipt':metadata(db,pk)})
        if not eligible(row):
            return web.fail('crypto_receipt_unavailable',409)
    payload=web.data(request,limit=16384+support_image.MAX_B64)
    if set(payload)!={'attachment'}:
        return web.fail('invalid_support_attachment',400)
    try:
        mime,content=support_image.normalize(payload['attachment'])
    except ValueError:
        return web.fail('invalid_support_attachment',400)
    with s.write() as db:
        row=invoice(db,pk,student)
        if not row:
            return web.fail('not_found',404)
        if not eligible(row):
            return web.fail('crypto_receipt_unavailable',409)
        db.execute("""INSERT INTO crypto_payment_evidence VALUES(?,?,?,?)
            ON CONFLICT(order_id) DO UPDATE SET mime=excluded.mime,content=excluded.content,created=excluded.created
            WHERE mime<>excluded.mime OR content<>excluded.content""",
            (pk,mime,content,int(time.time())))
        return web.reply({'receipt':metadata(db,pk)})


@require_GET
def download(request,pk):
    user=request.user
    panel=web.panel(request)
    if not (user.is_authenticated and user.is_active
            and (user.is_superuser and user.is_staff if panel else not user.is_staff)):
        return web.fail('not_found',404)
    with web.schedule().connect() as db:
        if not invoice(db,pk,None if panel else web.student(request)):
            return web.fail('not_found',404)
        row=db.execute('SELECT mime,content FROM crypto_payment_evidence WHERE order_id=?',(pk,)).fetchone()
    if not row or row['mime'] not in support_image.EXTENSIONS:
        return web.fail('not_found',404)
    response=HttpResponse(row['content'],content_type=row['mime'])
    response['Content-Disposition']='attachment; filename="payment-receipt.'+support_image.EXTENSIONS[row['mime']]+'"'
    response['X-Content-Type-Options']='nosniff'
    response['Cache-Control']='private, no-store'
    response['X-Robots-Tag']='noindex, nofollow'
    response['Referrer-Policy']='no-referrer'
    return response
