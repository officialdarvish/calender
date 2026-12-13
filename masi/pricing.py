"""Exact decimal prices; no payment processing or exchange conversion."""
import re
from decimal import Decimal
from .scheduling import Conflict

DDL = """
CREATE TABLE IF NOT EXISTS lesson_prices(
 duration INTEGER PRIMARY KEY CHECK(duration IN (25,50)),
 amount TEXT, currency TEXT, revision INTEGER NOT NULL,
 CHECK((amount IS NULL)=(currency IS NULL)));
CREATE TABLE IF NOT EXISTS booking_prices(
 booking_id INTEGER PRIMARY KEY REFERENCES bookings(id),
 amount TEXT NOT NULL, currency TEXT NOT NULL, revision INTEGER NOT NULL);
"""

class PriceChanged(Conflict):
    def __init__(self, quote):
        super().__init__('price_changed')
        self.quote = quote

def normalize(amount,currency):
    if amount is None and currency is None:
        return None,None
    if not isinstance(amount,str) or not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,6})?',amount):
        raise ValueError('invalid amount')
    if not isinstance(currency,str) or not re.fullmatch(r'[A-Z]{3}',currency):
        raise ValueError('invalid currency code')
    value=Decimal(amount)
    if value<=0:
        raise ValueError('price must be positive')
    return format(value.normalize(),'f'),currency

def quote(db,duration):
    if type(duration) is not int or duration not in (25,50):
        raise ValueError('invalid duration')
    row=db.execute('SELECT amount,currency,revision FROM lesson_prices WHERE duration=?',(duration,)).fetchone()
    return dict(row) if row else {'amount':None,'currency':None,'revision':0}

def saved(db,booking_id):
    row=db.execute('SELECT amount,currency,revision FROM booking_prices WHERE booking_id=?',(booking_id,)).fetchone()
    return dict(row) if row else {'amount':None,'currency':None,'revision':None}

def set_prices(db, values):
    if not isinstance(values,dict) or set(values)!={'25','50'}:
        raise ValueError('both duration prices required')
    normalized={}
    for k,v in values.items():
        if not isinstance(v,dict) or set(v)!={'amount','currency'}:
            raise ValueError('invalid price')
        normalized[int(k)]=normalize(v['amount'],v['currency'])
    for duration,(amount,currency) in normalized.items():
        old=quote(db,duration)
        if (amount,currency)==(old['amount'],old['currency']):
            continue
        db.execute("""INSERT INTO lesson_prices VALUES(?,?,?,?)
            ON CONFLICT(duration) DO UPDATE SET amount=excluded.amount,
            currency=excluded.currency,revision=excluded.revision""",
            (duration,amount,currency,old['revision']+1))
    return {str(d):quote(db,d) for d in (25,50)}

def snapshot(db,booking_id,q):
    db.execute('DELETE FROM booking_prices WHERE booking_id=?',(booking_id,))
    if q['amount'] is not None:
        db.execute('INSERT INTO booking_prices VALUES(?,?,?,?)',
                   (booking_id,q['amount'],q['currency'],q['revision']))
