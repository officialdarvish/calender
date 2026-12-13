"""Real HTTP browser tests, separate from the standalone design preview."""
import re
from datetime import datetime,time,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.test import LiveServerTestCase,override_settings
from playwright.sync_api import sync_playwright,expect
from .lifecycle import LifecycleSchedule
from .scheduling import TEHRAN

@override_settings(ALLOWED_HOSTS=["localhost","127.0.0.1","testserver","masienglish.ir","panel.masienglish.ir"],SECURE_SSL_REDIRECT=False,SESSION_COOKIE_SECURE=False,CSRF_COOKIE_SECURE=False)
class BookingBrowserTests(LiveServerTestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.override=override_settings(SCHEDULE_DB=Path(self.temp.name)/"schedule.sqlite3")
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        self.day=datetime.now(TEHRAN).date()+timedelta(days=1)
        self.start=datetime.combine(self.day,time(10),TEHRAN)
        self.s.set_window(self.start,self.start+timedelta(hours=2),True)
        self.prices("20")
        self.a=get_user_model().objects.create_user(username="a@example.test",email="a@example.test",password="test-password-123")
        self.b=get_user_model().objects.create_user(username="b@example.test",email="b@example.test",password="test-password-123")
    def prices(self,amount):
        return self.s.set_prices({"25":{"amount":"12.50","currency":"EUR"},"50":{"amount":amount,"currency":"EUR"}})
    def visit(self,context):
        page=context.new_page()
        page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
        page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
        page.goto(self.live_server_url+"/book?lang=en")
        day=page.locator('[data-day="'+self.day.isoformat()+'"]')
        if not day.count():
            page.locator("#next").click()
        day.click()
        expect(page.locator('#slots .free').first).to_be_enabled()
        page.wait_for_function("!slotsLoading")
        return page
    def test_real_price_confirmation_and_conflict(self):
        errors=[]
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True)
            ctx=browser.new_context(viewport={"width":390,"height":844},timezone_id="Asia/Tehran")
            page=self.visit(ctx)
            page.on("pageerror",lambda e:errors.append(str(e)))
            expect(page.locator('[data-duration="25"]')).to_contain_text("12.5 EUR")
            page.locator('[data-duration="50"]').click()
            expect(page.locator('#slots .free').first).to_contain_text("20 EUR")
            page.wait_for_function("!slotsLoading")
            page.locator('#slots .free').first.click()
            expect(page.locator("#summary")).to_contain_text("20 EUR")
            page.locator('#account input[name="email"]').fill("a@example.test")
            page.locator('#account input[name="password"]').fill("test-password-123")
            page.locator('#account form button[type="submit"]').click()
            expect(page.locator("#notice")).to_contain_text("Signed in")
            expect(page.locator("#summary")).to_contain_text("20 EUR")
            self.prices("22")
            page.locator("#confirm").click()
            expect(page.locator("#notice")).to_contain_text("The price has changed")
            expect(page.locator("#summary")).to_contain_text("22 EUR")
            self.assertEqual(self.s.mine(str(self.a.pk)),[])
            page.locator("#confirm").click()
            expect(page.locator("#notice")).to_contain_text("Booking confirmed")
            expect(page.locator("#mineRows")).to_contain_text("22 EUR")
            self.prices("30")
            self.assertEqual(self.s.mine(str(self.a.pk))[0]["price"]["amount"],"22")
            for width in (320,390,1440):
                page.set_viewport_size({"width":width,"height":900})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            ctx2=browser.new_context(viewport={"width":390,"height":844},timezone_id="Asia/Tehran")
            second=self.visit(ctx2)
            expect(second.locator("#slots .reserved")).to_have_count(2)
            self.assertTrue(all(x.is_disabled() for x in second.locator("#slots .reserved").all()))
            expect(second.locator("#slots")).not_to_contain_text("a@example.test")
            expect(second.locator('[data-duration="50"]')).to_contain_text("30 EUR")
            second.locator("#lang").select_option("fa")
            expect(second.locator("html")).to_have_attribute("dir","rtl")
            self.assertTrue(second.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            browser.close()
        self.assertEqual(errors,[])
