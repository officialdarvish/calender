"""Exact decimal prices; no payment processing or exchange conversion."""
import re
from decimal import Decimal
from .scheduling import Conflict

DDL = """
CREATE TABLE IF NOT EXISTS lesson_prices(
 duration INTEGER PRIMARY KEY CHECK(duration IN (25,50)),
 amount TEXT, currency TEXT, revision INTEGER NOT NULL,
 CHECK((amount IS NULL)=(currency IS NULL)));
CREATE TABLE IF NOT EXISTS legacy_lesson_prices(
 duration INTEGER NOT NULL, amount TEXT NOT NULL, currency TEXT NOT NULL,
 revision INTEGER NOT NULL, PRIMARY KEY(duration,revision));
CREATE TABLE IF NOT EXISTS booking_prices(
 booking_id INTEGER PRIMARY KEY REFERENCES bookings(id),
 amount TEXT NOT NULL, currency TEXT NOT NULL, revision INTEGER NOT NULL);
"""

class PriceChanged(Conflict):
    def __init__(self, quote):
        super().__init__('price_changed')
        self.quote = quote

CURRENT_CURRENCY='USD'

def normalize(amount,currency=CURRENT_CURRENCY):
    if amount is None and currency in (None,CURRENT_CURRENCY):
        return None,None
    if not isinstance(amount,str) or not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,2})?',amount):
        raise ValueError('invalid amount')
    if currency!=CURRENT_CURRENCY:
        raise ValueError('only USD is accepted for current prices')
    value=Decimal(amount)
    if value<=0:
        raise ValueError('price must be positive')
    return format(value.normalize(),'f'),currency

def raw_quote(db,duration):
    if type(duration) is not int or duration not in (25,50):
        raise ValueError('invalid duration')
    row=db.execute('SELECT amount,currency,revision FROM lesson_prices WHERE duration=?',(duration,)).fetchone()
    return dict(row) if row else {'amount':None,'currency':None,'revision':0}

def legacy(q):
    if q['amount'] is None:
        return False
    try:
        normalize(q['amount'],q['currency'])
        return False
    except ValueError:
        return True

def quote(db,duration):
    q=raw_quote(db,duration)
    if legacy(q):
        return {'amount':None,'currency':None,'revision':q['revision'],'legacy':True}
    return q

def teacher_quote(db,duration):
    q=quote(db,duration)
    if q.get('legacy'):
        q['legacy_price']=raw_quote(db,duration)
    return q

def saved(db,booking_id):
    row=db.execute('SELECT amount,currency,revision FROM booking_prices WHERE booking_id=?',(booking_id,)).fetchone()
    return dict(row) if row else {'amount':None,'currency':None,'revision':None}

def set_prices(db, values):
    if not isinstance(values,dict) or set(values)!={'25','50'}:
        raise ValueError('both duration prices required')
    normalized={}
    for k,v in values.items():
        if not isinstance(v,dict) or set(v) not in ({'amount'},{'amount','currency'}):
            raise ValueError('invalid price')
        normalized[int(k)]=normalize(v['amount'],v.get('currency',CURRENT_CURRENCY))
    for duration,(amount,currency) in normalized.items():
        old=raw_quote(db,duration)
        # A blank input beside a legacy tariff is not consent to erase it.
        # It stays inactive until an explicit, valid USD replacement is entered.
        if legacy(old):
            if amount is None:
                continue
            db.execute("INSERT OR IGNORE INTO legacy_lesson_prices VALUES(?,?,?,?)",
                       (duration,old['amount'],old['currency'],old['revision']))
        if (amount,currency)==(old['amount'],old['currency']):
            continue
        db.execute("""INSERT INTO lesson_prices VALUES(?,?,?,?)
            ON CONFLICT(duration) DO UPDATE SET amount=excluded.amount,
            currency=excluded.currency,revision=excluded.revision""",
            (duration,amount,currency,old['revision']+1))
    return {str(d):teacher_quote(db,d) for d in (25,50)}

def snapshot(db,booking_id,q):
    db.execute('DELETE FROM booking_prices WHERE booking_id=?',(booking_id,))
    if q['amount'] is not None:
        db.execute('INSERT INTO booking_prices VALUES(?,?,?,?)',
                   (booking_id,q['amount'],q['currency'],q['revision']))
