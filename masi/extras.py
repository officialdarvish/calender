"""Private booking metadata stored with the booking in the same SQLite database."""
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from .scheduling import TEHRAN

DDL = """
CREATE TABLE IF NOT EXISTS booking_context(
 booking_id INTEGER PRIMARY KEY REFERENCES bookings(id),
 zone TEXT NOT NULL, language TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS booking_links(
 booking_id INTEGER PRIMARY KEY REFERENCES bookings(id),
 url TEXT NOT NULL);
"""
LANGS={'fa','en','zh','tr','ru','uk','ar'}

def validate_context(zone,language):
    if not isinstance(zone,str) or len(zone)>100 or language not in LANGS:
        raise ValueError('invalid booking preferences')
    ZoneInfo(zone)
    return zone,language

def save_context(db,pk,zone,language):
    db.execute("""INSERT INTO booking_context VALUES(?,?,?)
       ON CONFLICT(booking_id) DO UPDATE SET zone=excluded.zone, language=excluded.language""",
       (pk,zone,language))

def metadata(db,pk):
    c=db.execute('SELECT zone,language FROM booking_context WHERE booking_id=?',(pk,)).fetchone()
    l=db.execute('SELECT url FROM booking_links WHERE booking_id=?',(pk,)).fetchone()
    return {'zone':c['zone'] if c else None,'language':c['language'] if c else None,
            'meeting_url':l['url'] if l else None}

def set_link(db,pk,url):
    if type(pk) is not int or not db.execute('SELECT 1 FROM bookings WHERE id=?',(pk,)).fetchone():
        raise PermissionError('booking unavailable')
    if not url:
        db.execute('DELETE FROM booking_links WHERE booking_id=?',(pk,))
        return
    if not isinstance(url,str) or len(url)>2048 or any(ord(c)<33 or ord(c)==127 for c in url):
        raise ValueError('invalid link')
    p=urlsplit(url)
    if p.scheme.lower()!='https' or not p.hostname or p.username or p.password or '\\' in url:
        raise ValueError('HTTPS meeting link required')
    db.execute("""INSERT INTO booking_links VALUES(?,?)
        ON CONFLICT(booking_id) DO UPDATE SET url=excluded.url""",(pk,url))
