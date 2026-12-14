from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings, Client
from .lifecycle import LifecycleSchedule

@override_settings(ALLOWED_HOSTS=["masienglish.ir","panel.masienglish.ir"],SECURE_SSL_REDIRECT=False,SESSION_COOKIE_SECURE=False,CSRF_COOKIE_SECURE=False)
class BookingHTTPTests(TestCase):
    def setUp(self):
        env=patch.dict("os.environ",{"MASI_LEGACY_DIRECT_BOOKINGS_ENABLED":"1","MASI_ORDER_HOLDS_ENABLED":"0"})
        env.start()
        self.addCleanup(env.stop)
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.override=override_settings(SCHEDULE_DB=Path(self.temp.name)/"schedule.sqlite3")
        self.override.enable()
        self.addCleanup(self.override.disable)
        U=get_user_model()
        self.a=U.objects.create_user(username="a@example.test",password="test-password-123")
        self.b=U.objects.create_user(username="b@example.test",password="test-password-123")
        self.teacher=U.objects.create_user(username="t@example.test",password="test-password-123",is_staff=True)
        from .scheduling import TEHRAN
        self.start=datetime.combine(datetime.now(TEHRAN).date()+timedelta(days=2),datetime.min.time(),TEHRAN)+timedelta(hours=10)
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

    def test_resend_after_failed_registration_and_reset(self):
        from unittest.mock import patch
        from django.core import mail
        from .scheduling import Schedule
        import os
        with patch.dict(os.environ,{"MASI_SMTP_ENABLED":"1"}), override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            c=Client(HTTP_HOST="masienglish.ir")
            info={"email":"new@example.test","name":"New","password":"long-Secure-123!"}
            with patch("masi.web.send_mail",side_effect=RuntimeError("SMTP down")):
                self.assertEqual(c.post("/api/register",info,content_type="application/json").status_code,503)
            u=get_user_model().objects.get(username=info["email"])
            self.assertFalse(u.is_active)
            with Schedule(Path(self.temp.name)/"schedule.sqlite3").write() as db:
                db.execute("DELETE FROM mail_limits")
            self.assertEqual(c.post("/api/resend",{"email":info["email"]},content_type="application/json").status_code,202)
            code=mail.outbox[-1].body.split(": ",1)[1]
            self.assertEqual(c.post("/api/verify",{"token":code},content_type="application/json").status_code,200)
            with Schedule(Path(self.temp.name)/"schedule.sqlite3").write() as db:
                db.execute("DELETE FROM mail_limits")
            self.assertEqual(c.post("/api/forgot",{"email":info["email"]},content_type="application/json").status_code,202)
            code=mail.outbox[-1].body.split(": ",1)[1]
            values={"token":code,"password":"new-Secure-789!"}
            self.assertEqual(c.post("/api/reset-password",values,content_type="application/json").status_code,200)
            self.assertEqual(c.post("/api/reset-password",values,content_type="application/json").status_code,400)

    def test_calendar_month_and_own_move_exclusion(self):
        from .scheduling import TEHRAN
        a=self.client_as(self.a)
        b=self.client_as(self.b)
        day=self.start.astimezone(TEHRAN).date().isoformat()
        body={"start":self.start.isoformat(),"duration":50,"token":"own-move"}
        pk=a.post("/api/bookings",body,content_type="application/json").json()["id"]
        params={"day":day,"zone":"Asia/Tehran","duration":25}
        rows=b.get("/api/slots",params).json()["slots"]
        self.assertEqual(rows[0]["status"],"reserved")
        self.assertEqual(rows[1]["status"],"reserved")
        self.assertEqual(b.get("/api/slots",{**params,"move_id":pk}).status_code,404)
        own=a.get("/api/slots",{**params,"move_id":pk}).json()["slots"]
        self.assertEqual(own[0]["status"],"free")
        self.assertEqual(b.get("/api/month",{"from":day,"to":day,"zone":"Asia/Tehran","duration":25}).json()["days"][day],"free")

    def test_private_link_context_and_reminder(self):
        a,b=self.client_as(self.a),self.client_as(self.b)
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        body={"start":self.start.isoformat(),"duration":50,"token":"link","zone":"Asia/Shanghai","language":"zh"}
        pk=a.post("/api/bookings",body,content_type="application/json").json()["id"]
        endpoint=f"/api/teacher/bookings/{pk}/link"
        self.assertEqual(a.post(endpoint,{"url":"https://example.test/secret"},content_type="application/json").status_code,404)
        self.assertEqual(t.post(endpoint,{"url":"javascript:alert(1)"},content_type="application/json").status_code,400)
        self.assertEqual(t.post(endpoint,{"url":"https://example.test/secret"},content_type="application/json").status_code,200)
        row=a.get("/api/bookings").json()["bookings"][0]
        self.assertEqual(row["meeting_url"],"https://example.test/secret")
        self.assertEqual(row["zone"],"Asia/Shanghai")
        self.assertEqual(row["language"],"zh")
        self.assertEqual(b.get("/api/bookings").json()["bookings"],[])
        self.assertNotContains(b.get("/api/slots",{"day":self.start.date().isoformat(),"zone":"UTC"}),"secret")
        self.assertFalse(row["reminder_due"])
        self.assertEqual(a.post(f"/api/bookings/{pk}/cancel",{},content_type="application/json").status_code,200)
        self.assertIsNone(a.get("/api/bookings").json()["bookings"][0]["meeting_url"])

    def test_chat_is_private_and_close_is_idempotent(self):
        a,b=self.client_as(self.a),self.client_as(self.b)
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        m={"token":"one","body":"Private message A","topic":"schedule"}
        r=a.post("/api/chat",m,content_type="application/json")
        self.assertEqual(r.status_code,201)
        self.assertEqual(a.post("/api/chat",m,content_type="application/json").json()["id"],r.json()["id"])
        self.assertEqual(b.get("/api/chat").json()["messages"],[])
        self.assertEqual(b.get(f"/api/teacher/chat/{self.a.pk}").status_code,404)
        self.assertEqual(t.get(f"/api/teacher/chat/{self.a.pk}").json()["messages"][0]["body"],m["body"])
        first=a.post("/api/chat/close",{},content_type="application/json").json()["batch"]
        self.assertIsNotNone(first)
        self.assertIsNone(t.post(f"/api/teacher/chat/{self.a.pk}/close",{},content_type="application/json").json()["batch"])
        from .chat import claim_mail, finish_mail
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        one,two=claim_mail(s),claim_mail(s)
        self.assertEqual({one["recipient"],two["recipient"]},{"teacher","student"})
        self.assertNotIn(m["body"],str(one))
        finish_mail(s,first,one["recipient"],"uncertain")
        self.assertIsNone(claim_mail(s))
        a.post("/api/chat",{**m,"token":"two","body":"Next","topic":"next_step"},content_type="application/json")
        second=a.post("/api/chat/close",{},content_type="application/json").json()["batch"]
        self.assertNotEqual(first,second)
        self.assertEqual(claim_mail(s)["topics"],[{"sender":"student","topic":"next_step","count":1}])

    def test_public_articles_drafts_and_seo(self):
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        guest=Client(HTTP_HOST="masienglish.ir")
        panel_guest=Client(HTTP_HOST="panel.masienglish.ir")
        article={"lang":"en","slug":"test-lesson","group_key":"lesson-one","title":"Test article","description":"Example","body":"<script>unsafe</script>","image_url":"","alt":"","published":False}
        r=t.post("/api/teacher/articles",article,content_type="application/json")
        self.assertEqual(r.status_code,201)
        pk=r.json()["id"]
        self.assertEqual(guest.get("/en/articles/test-lesson/").status_code,404)
        self.assertNotContains(guest.get("/sitemap.xml"),"test-lesson")
        self.assertNotContains(guest.get("/sitemap.xml"),"/en/articles/")
        self.assertEqual(guest.get("/en/articles/")["X-Robots-Tag"],"noindex, follow")
        self.assertContains(guest.get("/en/articles/"),'rel="canonical" href="https://masienglish.ir/en/articles/"')
        self.assertEqual(panel_guest.get("/articles/manage/preview/"+str(pk)).status_code,401)
        self.assertEqual(t.get("/articles/manage/preview/"+str(pk)).status_code,200)
        article.update(id=pk,published=True)
        self.assertEqual(t.post("/api/teacher/articles",article,content_type="application/json").status_code,201)
        page=guest.get("/en/articles/test-lesson/")
        self.assertContains(page,"&lt;script&gt;unsafe&lt;/script&gt;")
        self.assertContains(page,'rel="canonical" href="https://masienglish.ir/en/articles/test-lesson/"')
        self.assertContains(guest.get("/sitemap.xml"),"/en/articles/test-lesson/")
        self.assertContains(guest.get("/sitemap.xml"),"https://masienglish.ir/en/articles/</loc>")
        self.assertNotIn("X-Robots-Tag",guest.get("/en/articles/"))
        for path in ("/login","/classes","/chat"):
            self.assertNotContains(guest.get("/sitemap.xml"),path)
            self.assertIn("noindex",guest.get(path)["X-Robots-Tag"])
        self.assertNotContains(guest.get("/sitemap.xml"),"/chat")
        self.assertEqual(guest.get("/en/").status_code,200)
        self.assertEqual(guest.get("/book").status_code,200)
        self.assertEqual(panel_guest.get("/en/").status_code,404)
        self.assertContains(panel_guest.get("/robots.txt"),"Disallow: /")
        article["slug"]="changed"
        self.assertEqual(t.post("/api/teacher/articles",article,content_type="application/json").status_code,400)
        article.pop("id")
        article.update(lang="fa",slug="test-fa",title="نمونه")
        self.assertEqual(t.post("/api/teacher/articles",article,content_type="application/json").status_code,201)
        self.assertContains(guest.get("/en/articles/test-lesson/"),'hreflang="fa" href="https://masienglish.ir/fa/articles/test-fa/"')
        self.assertContains(guest.get("/fa/articles/test-fa/"),'hreflang="en" href="https://masienglish.ir/en/articles/test-lesson/"')

    def test_new_checkout_default_closed_and_owner_only(self):
        a,b=self.client_as(self.a),self.client_as(self.b)
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        s.set_prices({"25":{"amount":"10","currency":"EUR"},"50":{"amount":"20","currency":"EUR"}})
        body={"start":self.start.isoformat(),"duration":50,"token":"legacy","price_revision":1}
        group={"token":"order","lessons":[{"start":self.start.isoformat(),"duration":50,"price_revision":1}],"zone":"Asia/Tehran","language":"fa"}
        with patch.dict("os.environ",{"MASI_ORDER_HOLDS_ENABLED":"0","MASI_LEGACY_DIRECT_BOOKINGS_ENABLED":"0"}):
            self.assertEqual(a.post("/api/bookings",body,content_type="application/json").status_code,409)
            self.assertEqual(a.post("/api/orders",group,content_type="application/json").status_code,503)
        with patch.dict("os.environ",{"MASI_ORDER_HOLDS_ENABLED":"1","MASI_PAYPAL_SANDBOX_ENABLED":"0"}):
            self.assertEqual(a.post("/api/orders",group,content_type="application/json").status_code,503)
            self.assertEqual(s.state(self.start,25),"free")
        with patch.dict("os.environ",{"MASI_ORDER_HOLDS_ENABLED":"1","MASI_PAYPAL_SANDBOX_ENABLED":"1","MASI_PAYPAL_CLIENT_ID":"fixture","MASI_PAYPAL_CLIENT_SECRET":"fixture","MASI_PAYPAL_MERCHANT_ID":"fixture","MASI_PAYPAL_WEBHOOK_ID":"fixture"}):
            self.assertEqual(a.post("/api/bookings",body,content_type="application/json").status_code,409)
            r=a.post("/api/orders",group,content_type="application/json")
            self.assertEqual(r.status_code,201)
            pk=r.json()["id"]
            self.assertEqual(b.get("/api/orders/"+pk).status_code,404)
            self.assertEqual(b.post("/api/orders/"+pk+"/cancel",{},content_type="application/json").status_code,404)
            with patch.dict("os.environ",{"MASI_PAYPAL_SANDBOX_ENABLED":"0"}):
                self.assertEqual(a.post("/api/orders/"+pk+"/paypal",{},content_type="application/json").status_code,503)
            self.assertEqual(a.get("/api/bookings").json()["bookings"],[])

    def test_agreement_dual_consent_and_real_locmem_mail(self):
        import os
        from django.core import mail
        from .chat_mailer import run
        from .chat import claim_mail
        for u in (self.a,self.b,self.teacher):
            u.email=u.username
            u.save(update_fields=["email"])
        a,b=self.client_as(self.a),self.client_as(self.b)
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        ep=f"/api/teacher/chat/{self.a.pk}/agreement"
        def post(c,path,body):
            return c.post(path,body,content_type="application/json")
        m=post(a,"/api/chat",{"token":"private","body":"RAW PRIVATE CHAT NOT FOR EMAIL","topic":"homework"}).json()["id"]
        draft={"action":"propose","expected":None,"through":m,"summary":"Review unit 4","next_step":"Send exercise on Tuesday"}
        first=post(a,"/api/chat/agreement",draft).json()["proposal"]
        self.assertEqual(post(a,"/api/chat/agreement",draft).json()["proposal"]["id"],first["id"])
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        self.assertIsNone(claim_mail(s))
        self.assertEqual(post(a,"/api/chat/agreement",{"action":"approve","id":first["id"]}).status_code,409)
        self.assertEqual(post(a,"/api/chat/close",{}).status_code,409)
        self.assertEqual(post(b,"/api/chat/agreement",{"action":"approve","id":first["id"]}).status_code,404)
        self.assertIsNone(b.get("/api/chat/agreement").json()["proposal"])
        revised=post(t,ep,{**draft,"expected":first["id"],"next_step":"Send exercise on Wednesday"}).json()["proposal"]
        self.assertEqual(post(t,ep,{"action":"approve","id":first["id"]}).status_code,409)
        latest=post(a,"/api/chat",{"token":"new","body":"another private message","topic":"lesson"}).json()["id"]
        self.assertEqual(post(a,"/api/chat/agreement",{"action":"approve","id":revised["id"]}).status_code,409)
        final=post(t,ep,{**draft,"expected":revised["id"],"through":latest,"next_step":"Send exercise on Wednesday"}).json()["proposal"]
        payload={"action":"approve","id":final["id"]}
        batch=post(a,"/api/chat/agreement",payload).json()["batch"]
        self.assertEqual(post(a,"/api/chat/agreement",payload).json()["batch"],batch)
        self.assertIsNone(post(a,"/api/chat/close",{}).json()["batch"])
        with patch.dict(os.environ,{"MASI_NOTIFICATIONS_ENABLED":"1","MASI_SMTP_ENABLED":"1","MASI_SMTP_HOST":"fixture.invalid","MASI_TEACHER_EMAIL":self.teacher.email}),override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            self.assertEqual(run(s,send=True)["sent"],2)
            self.assertEqual(run(s,send=True)["sent"],0)
            self.assertEqual(len(mail.outbox),2)
            self.assertEqual({tuple(m.to) for m in mail.outbox},{(self.a.email,),(self.teacher.email,)})
            for msg in mail.outbox:
                self.assertIn("Review unit 4",msg.body)
                self.assertIn("Send exercise on Wednesday",msg.body)
                self.assertNotIn("RAW PRIVATE CHAT",msg.body)
                self.assertNotIn("another private message",msg.body)
                self.assertNotIn("Tuesday",msg.body)

    def test_reject_agreement_without_email(self):
        from .chat import claim_mail
        a=self.client_as(self.a)
        t=self.client_as(self.teacher,"panel.masienglish.ir")
        m=a.post("/api/chat",{"token":"m","body":"private","topic":"lesson"},content_type="application/json").json()["id"]
        body={"action":"propose","expected":None,"through":m,"summary":"not agreed","next_step":"not agreed"}
        p=a.post("/api/chat/agreement",body,content_type="application/json").json()["proposal"]
        ep=f"/api/teacher/chat/{self.a.pk}/agreement"
        self.assertEqual(t.post(ep,{"action":"reject","id":p["id"]},content_type="application/json").status_code,200)
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        self.assertIsNone(claim_mail(s))
        self.assertEqual(t.post(ep,{"action":"approve","id":p["id"]},content_type="application/json").status_code,409)
        self.assertIsNone(a.get("/api/chat/agreement").json()["proposal"])

    def test_backup_owner_only_and_queue(self):
        from . import backup_control
        from django.contrib.auth import get_user_model
        owner=get_user_model().objects.create_superuser(username="owner@example.test",password="test-owner-password-123")
        admin=self.client_as(owner,"panel.masienglish.ir")
        self.assertEqual(self.client_as(self.a,"panel.masienglish.ir").get("/backups/").status_code,403)
        self.assertEqual(self.client_as(self.teacher,"panel.masienglish.ir").get("/backups/").status_code,403)
        self.assertEqual(self.client_as(owner).get("/backups/").status_code,404)
        self.assertEqual(Client(HTTP_HOST="panel.masienglish.ir").get("/backups/").status_code,401)
        with override_settings(DATA_DIR=Path(self.temp.name)), patch.object(backup_control,"report",return_value={"configured":True,"daily":False,"jobs":[],"last_restore":None}):
            self.assertContains(admin.get("/backups/"),"بکاپ و بازیابی")
            self.assertEqual(admin.get("/api/teacher/backup-status").status_code,200)
            self.assertEqual(admin.get("/backups/")["Cache-Control"],"private, no-store")
            self.assertEqual(admin.post("/backups/",{"action":"manual"}).status_code,302)
            self.assertEqual(admin.post("/backups/",{"action":"manual"}).status_code,302)
            self.assertEqual(len(backup_control.pending(Path(self.temp.name))),1)
            self.assertEqual(admin.post("/backups/",{"action":"untrusted-path"}).status_code,400)
            csrf=Client(enforce_csrf_checks=True,HTTP_HOST="panel.masienglish.ir")
            csrf.force_login(owner)
            self.assertEqual(csrf.post("/backups/",{"action":"manual"}).status_code,403)

    def test_localized_teacher_intro_only_on_language_homes(self):
        from .teacher_intro import introduction
        from .public import LANGUAGE_NAMES, CODES
        from . import content, web
        from xml.etree import ElementTree as ET
        guest=Client(HTTP_HOST="masienglish.ir")
        panel=Client(HTTP_HOST="panel.masienglish.ir")
        before=guest.get("/sitemap.xml").content
        expected={"/"}|{"/"+l+"/" for l in LANGUAGE_NAMES}
        self.assertEqual({e.text.removeprefix("https://masienglish.ir") for e in ET.fromstring(before).iter() if e.tag.endswith("}loc")},expected)
        for lang in LANGUAGE_NAMES:
            with self.subTest(lang=lang):
                page=guest.get("/"+lang+"/")
                copy=introduction(lang)
                self.assertContains(page,'id="teacher-intro-title"')
                self.assertContains(page,copy["title"])
                self.assertContains(page,copy["intro"])
                self.assertContains(page,copy["detail"])
                self.assertContains(page,'class="teacher-intro-card"',count=4)
                for card in copy["cards"]:
                    self.assertContains(page,card["value"])
                    self.assertContains(page,card["label"])
                self.assertContains(page,'class="teacher-intro-cta" href="/book?lang='+lang+'"')
                self.assertContains(page,'rel="canonical" href="https://masienglish.ir/'+lang+'/"')
                self.assertContains(page,'<html lang="'+lang+'" dir="'+('rtl' if lang in ('fa','ar') else 'ltr')+'"')
                for other in LANGUAGE_NAMES:
                    self.assertContains(page,'rel="alternate" hreflang="'+CODES.get(other,other)+'" href="https://masienglish.ir/'+other+'/"')
                self.assertNotContains(guest.get("/"+lang+"/articles/"),'id="teacher-intro-title"')
        self.assertContains(guest.get("/fa/"),"من مدرس زبان انگلیسی هستم و ۷ سال سابقهٔ تدریس به زبان‌آموزانی با پیشینه‌های فرهنگی گوناگون دارم.")
        self.assertContains(guest.get("/fa/"),"تا امروز با بیش از ۱۰۰ زبان‌آموز کار کرده‌ام. اگر می‌خواهید انگلیسی را برای مکالمه، کار یا تحصیل تمرین کنید، زمان‌های آزاد کلاس‌های ۲۵ یا ۵۰ دقیقه‌ای را در تقویم بررسی کنید.")
        self.assertNotContains(guest.get("/"),'id="teacher-intro-title"')
        self.assertNotContains(guest.get("/book?lang=fa"),'id="teacher-intro-title"')
        self.assertNotContains(panel.get("/"),'id="teacher-intro-title"')
        content.save_profile(web.schedule(),{"lang":"en","intro":"Existing teacher profile text","telegram":"https://t.me/example"})
        custom=guest.get("/en/")
        self.assertContains(custom,"Existing teacher profile text")
        self.assertContains(custom,"https://t.me/example")
        self.assertContains(custom,'class="teacher-intro-card"',count=4)
        self.assertEqual(guest.get("/sitemap.xml").content,before)

    def test_student_navigation_and_first_available(self):
        from . import content,web
        from urllib.parse import urlsplit
        guest=Client(HTTP_HOST="masienglish.ir")
        panel=Client(HTTP_HOST="panel.masienglish.ir")
        self.assertEqual(panel.get("/login").status_code,404)
        self.assertEqual(panel.get("/classes").status_code,404)
        self.assertEqual(guest.get("/classes?lang=fa").url,"/login?next=classes&lang=fa")
        login=guest.get("/login?next=https://example.test&lang=fa")
        self.assertContains(login,'data-next="book"')
        self.assertEqual(login["Cache-Control"],"private, no-store")
        self.assertNotContains(guest.get("/book"),'id="account"')
        self.assertNotContains(guest.get("/chat"),'id="form"')
        self.assertContains(guest.get("/chat"),'id="guestLogin"')
        student=self.client_as(self.a)
        self.assertEqual(student.get("/login?next=chat&lang=fa").url,"/chat?lang=fa")
        self.assertContains(student.get("/chat"),'id="form"')
        self.assertContains(student.get("/classes"),'id="mineRows"')
        d=guest.get("/api/first-available",{"duration":50,"zone":"Asia/Tehran","lang":"fa"}).json()
        self.assertEqual(d["first"]["day"],self.start.date().isoformat())
        self.assertEqual(d["search_days"],366)
        self.assertEqual(d["contacts"],[])
        s=web.schedule()
        with s.write() as db:db.execute("DELETE FROM availability")
        content.save_profile(s,{"lang":"fa","telegram":"https://example.test/not-telegram","whatsapp":"https://wa.me/123456789"})
        d=guest.get("/api/first-available",{"duration":25,"zone":"Asia/Tehran","lang":"fa"}).json()
        self.assertIsNone(d["first"])
        self.assertEqual(d["contacts"],[{"kind":"whatsapp","url":"https://wa.me/123456789"}])
        self.assertNotContains(guest.get("/fa/"),"https://example.test/not-telegram")
        self.assertContains(guest.get("/fa/"),"https://wa.me/123456789")
        self.assertNotContains(guest.get("/en/"),"Contact &amp; support")
        self.assertContains(guest.get("/en/articles/"),"No published articles yet.")
        self.assertNotContains(guest.get("/en/articles/"),"Choose a time that works for you.")

    def test_public_contacts_edit_once_all_languages_and_no_system_sender_change(self):
        from .public import LANGUAGE_NAMES
        from django.conf import settings
        from . import content,web
        student=self.client_as(self.a)
        teacher=self.client_as(self.teacher,"panel.masienglish.ir")
        guest=Client(HTTP_HOST="masienglish.ir")
        endpoint="/api/teacher/public-contacts"
        values={"email":"public-fixture@example.test","telegram":"@fixture_teacher","wechat":"wxid_fixture123"}
        before=settings.DEFAULT_FROM_EMAIL
        self.assertEqual(student.post(endpoint,values,content_type="application/json").status_code,404)
        self.assertEqual(teacher.post(endpoint,{**values,"email":"test@example.test?subject=bad"},content_type="application/json").status_code,400)
        self.assertEqual(teacher.post(endpoint,values,content_type="application/json").status_code,200)
        self.assertEqual(teacher.get(endpoint).json()["contacts"],{**values,"telegram":"fixture_teacher"})
        for lang in LANGUAGE_NAMES:
            page=guest.get("/"+lang+"/")
            self.assertContains(page,'href="mailto:public-fixture@example.test"')
            self.assertContains(page,'href="https://t.me/fixture_teacher"')
            self.assertContains(page,'dir="ltr" tabindex="0">wxid_fixture123</bdi>')
            self.assertNotContains(page,'href="wxid_fixture123"')
        self.assertEqual(settings.DEFAULT_FROM_EMAIL,before)
        self.assertEqual(teacher.post(endpoint,{"email":"","telegram":"","wechat":""},content_type="application/json").status_code,200)
        self.assertNotContains(guest.get("/fa/"),'id="public-contact-title"')

    def test_teacher_window_and_price_visible_to_guest_without_same_day_booking(self):
        from .scheduling import TEHRAN
        from datetime import time
        s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        with s.write() as db:
            db.execute("DELETE FROM availability")
        teacher=self.client_as(self.teacher,"panel.masienglish.ir")
        guest=Client(HTTP_HOST="masienglish.ir")
        today=datetime.now(TEHRAN).date()
        tomorrow=today+timedelta(days=1)
        for day in (today,tomorrow):
            response=teacher.post("/api/teacher/window",{"day":day.isoformat(),"start_index":20,"end_index":24,"opened":True},content_type="application/json")
            self.assertEqual(response.status_code,200)
        for minutes in (25,50):
            self.assertIsNone(guest.get("/api/prices").json()["prices"][str(minutes)]["amount"])
        values={"25":{"amount":"13.75","currency":"EUR"},"50":{"amount":"24","currency":"EUR"}}
        self.assertEqual(teacher.post("/api/teacher/prices",values,content_type="application/json").status_code,200)
        slots=guest.get("/api/slots",{"day":tomorrow.isoformat(),"zone":"Asia/Tehran","duration":50}).json()
        self.assertEqual(slots["prices"]["50"]["amount"],"24")
        self.assertEqual(slots["prices"]["25"]["currency"],"EUR")
        self.assertTrue(any(x["status"]=="free" for x in slots["slots"]))
        same=guest.get("/api/slots",{"day":today.isoformat(),"zone":"Asia/Tehran","duration":25}).json()
        self.assertFalse(any(x["status"]=="free" for x in same["slots"]))
        body={"start":datetime.combine(today,time(10),TEHRAN).isoformat(),"duration":25,"token":"same-day-fixture"}
        self.assertNotEqual(self.client_as(self.a).post("/api/bookings",body,content_type="application/json").status_code,201)
        self.assertEqual(s.mine(str(self.a.pk)),[])
