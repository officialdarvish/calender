"""Synthetic only; called by the isolated native installation lab, never on a VPS."""
import json,sys
from datetime import datetime,timedelta
from pathlib import Path
from django.conf import settings
from django.contrib.auth import get_user_model,authenticate
from masi import chat,content
from masi.lifecycle import LifecycleSchedule
from masi.scheduling import TEHRAN

def seed():
    u=get_user_model().objects.create_user(username="backup-fixture@example.test",email="backup-fixture@example.test",password="Synthetic-Only-Fixture-Password-1")
    get_user_model().objects.create_superuser(username="teacher-fixture@example.test",email="teacher-fixture@example.test",password="Synthetic-Only-Fixture-Password-2")
    s=LifecycleSchedule(settings.SCHEDULE_DB)
    start=datetime.combine(datetime.now(TEHRAN).date()+timedelta(days=3),datetime.min.time(),TEHRAN)+timedelta(hours=10)
    s.set_window(start,start+timedelta(hours=2),True)
    s.set_prices({"25":{"amount":"12.50","currency":"EUR"},"50":{"amount":"20","currency":"EUR"}})
    s.reserve(str(u.pk),"backup-fixture-order",start,50,price_revision=s.prices()["50"]["revision"],student_zone="Europe/Helsinki",language="en")
    chat.send(s,str(u.pk),"student","backup-fixture-chat","Fixture message","general")
    content.save_profile(s,{"lang":"en","intro":"Fixture teacher profile"})
    content.save_article(s,{"lang":"en","slug":"backup-fixture","title":"Fixture article","description":"Example","body":"Fixture article text","published":True})
    uploads=settings.DATA_DIR/"uploads";uploads.mkdir()
    (uploads/"fixture.bin").write_bytes(b"synthetic upload bytes")
    return verify()

def verify():
    u=authenticate(username="backup-fixture@example.test",password="Synthetic-Only-Fixture-Password-1")
    teacher=authenticate(username="teacher-fixture@example.test",password="Synthetic-Only-Fixture-Password-2")
    assert u and teacher and teacher.is_superuser
    s=LifecycleSchedule(settings.SCHEDULE_DB)
    assert len(s.mine(str(u.pk)))==1
    assert (settings.DATA_DIR/"uploads"/"fixture.bin").read_bytes()==b"synthetic upload bytes"
    return {"accounts":[u.pk,teacher.pk],"bookings":s.mine(str(u.pk)),"prices":s.prices(),
            "chat":chat.history(s,str(u.pk),"student"),"article":content.get_article(s,"en","backup-fixture"),
            "profile":content.profile(s,"en"),"upload":"synthetic upload bytes"}

def main():
    report=seed() if sys.argv[-1]=="seed" else verify()
    print("FIXTURE="+json.dumps(report,sort_keys=True,default=str))
if __name__=="__main__":main()
