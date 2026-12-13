from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings, Client
from .lifecycle import LifecycleSchedule

@override_settings(ALLOWED_HOSTS=["masienglish.ir","panel.masienglish.ir"],SECURE_SSL_REDIRECT=False,SESSION_COOKIE_SECURE=False,CSRF_COOKIE_SECURE=False)
class BookingHTTPTests(TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.override=override_settings(SCHEDULE_DB=Path(self.temp.name)/"schedule.sqlite3")
        self.override.enable()
        self.addCleanup(self.override.disable)
        U=get_user_model()
        self.a=U.objects.create_user(username="a@example.test",password="test-password-123")
        self.b=U.objects.create_user(username="b@example.test",password="test-password-123")
        self.teacher=U.objects.create_user(username="t@example.test",password="test-password-123",is_staff=True)
        self.start=(datetime.now(timezone.utc)+timedelta(days=2)).replace(minute=30,second=0,microsecond=0)
        LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3").set_window(self.start,self.start+timedelta(hours=2),True)
    def client_as(self,user,host="masienglish.ir"):
        c=Client(HTTP_HOST=host)
        c.force_login(user)
        return c
    def test_booking_conflict_and_owner(self):
        a,b=self.client_as(self.a),self.client_as(self.b)
        body={"start":self.start.isoformat(),"duration":50,"token":"first"}
        res=a.post("/api/bookings",body,content_type="application/json")
        self.assertEqual(res.status_code,201)
        pk=res.json()["id"]
        self.assertEqual(b.post("/api/bookings",{**body,"token":"second"},content_type="application/json").status_code,409)
        self.assertEqual(b.get("/api/bookings").json()["bookings"],[])
        self.assertEqual(b.post(f"/api/bookings/{pk}/cancel",{},content_type="application/json").status_code,404)
        self.assertEqual(a.post("/api/bookings",body,content_type="application/json").json()["id"],pk)
    def test_role_host(self):
        self.assertEqual(self.client_as(self.a,"panel.masienglish.ir").get("/api/teacher/bookings").status_code,403)
        self.assertEqual(self.client_as(self.teacher).get("/api/teacher/bookings").status_code,404)
        self.assertEqual(self.client_as(self.teacher,"panel.masienglish.ir").get("/api/teacher/bookings").status_code,200)
    def test_csrf(self):
        c=Client(enforce_csrf_checks=True,HTTP_HOST="masienglish.ir")
        c.force_login(self.a)
        self.assertEqual(c.post("/api/bookings",{},content_type="application/json").status_code,403)

    def test_teacher_midnight_end(self):
        from .scheduling import TEHRAN
        day=(datetime.now(TEHRAN)+timedelta(days=3)).date()
        c=self.client_as(self.teacher,"panel.masienglish.ir")
        res=c.post("/api/teacher/window",{"day":day.isoformat(),"start_index":47,"end_index":48,"opened":True},content_type="application/json")
        self.assertEqual(res.status_code,200)
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        start=datetime.combine(day,datetime.min.time(),TEHRAN)+timedelta(hours=23,minutes=30)
        self.assertEqual(s.state(start,25),"free")
        self.assertEqual(s.state(start,50),"short")

    def test_prices_public_teacher_and_snapshot(self):
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        a=self.client_as(self.a)
        values={"25":{"amount":"12.50","currency":"EUR"},"50":{"amount":"20","currency":"EUR"}}
        self.assertEqual(a.post("/api/teacher/prices",values,content_type="application/json").status_code,404)
        self.assertEqual(self.client_as(self.a,"panel.masienglish.ir").post("/api/teacher/prices",values,content_type="application/json").status_code,403)
        self.assertEqual(t.post("/api/teacher/prices",values,content_type="application/json").status_code,200)
        q=Client(HTTP_HOST="masienglish.ir").get("/api/prices").json()["prices"]
        self.assertEqual(q["25"]["amount"],"12.5")
        body={"start":self.start.isoformat(),"duration":50,"token":"price-test","price_revision":q["50"]["revision"]}
        values["50"]["amount"]="21"
        t.post("/api/teacher/prices",values,content_type="application/json")
        r=a.post("/api/bookings",body,content_type="application/json")
        self.assertEqual(r.status_code,409)
        self.assertEqual(r.json()["price"]["amount"],"21")
        body["price_revision"]=r.json()["price"]["revision"]
        self.assertEqual(a.post("/api/bookings",body,content_type="application/json").status_code,201)
        values["50"]["amount"]="22"
        t.post("/api/teacher/prices",values,content_type="application/json")
        self.assertEqual(a.get("/api/bookings").json()["bookings"][0]["price"]["amount"],"21")
