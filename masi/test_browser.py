"""Real HTTP browser tests, separate from the standalone design preview."""
import re, os
from unittest.mock import patch
from . import orders
from datetime import datetime,time,timedelta
from concurrent.futures import ThreadPoolExecutor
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
        # Unmanaged auth outboxes are not flushed by Django between live-server tests.
        from . import mail_queue,admin_mail
        from django.db import connection
        admin_mail.initialize()
        with connection.cursor() as c:
            for table in ("masi_auth_mail","masi_verification","masi_verified_address","masi_mail_preference","admin_events","admin_mail_config"):
                c.execute("DELETE FROM "+table)
        self.s=LifecycleSchedule(Path(self.temp.name)/"schedule.sqlite3")
        self.day=datetime.now(TEHRAN).date()+timedelta(days=1)
        self.start=datetime.combine(self.day,time(10),TEHRAN)
        self.s.set_window(self.start,self.start+timedelta(hours=2),True)
        self.day2=self.day+timedelta(days=2)
        self.start2=datetime.combine(self.day2,time(10),TEHRAN)
        self.s.set_window(self.start2,self.start2+timedelta(hours=2),True)
        self.prices("20")
        from . import packages
        with self.s.write() as db:
            vals={d:{k:None for k in g} for d,g in packages.prices(db).items()};vals['25'].update({'10':'125','custom':'12.50'});vals['50'].update({'10':'200','custom':'20'});packages.set_prices(db,vals)
        self.a=get_user_model().objects.create_user(username="a@example.test",email="a@example.test",password="test-password-123")
        self.b=get_user_model().objects.create_user(username="b@example.test",email="b@example.test",password="test-password-123")
    def prices(self,amount):
        return self.s.set_prices({"25":{"amount":"12.50","currency":"USD"},"50":{"amount":amount,"currency":"USD"}})
    def sign_in_student(self,page,email,password="test-password-123"):
        self.open_header_menu(page)
        page.locator("#loginNav").click()
        expect(page).to_have_url(re.compile(r"/login\?"))
        page.locator('#account input[name="email"]').fill(email)
        page.locator('#account input[name="password"]').fill(password)
        page.locator('#account form button[type="submit"]').click()
        expect(page).to_have_url(re.compile(r"/book\?lang="))
        expect(page.locator("html")).to_have_attribute("data-signed-in","1")
        page.wait_for_function("typeof slotsLoading !== 'undefined' && !slotsLoading")
    def open_header_menu(self,page):
        toggle=page.locator("#menuToggle")
        if toggle.is_visible() and toggle.get_attribute("aria-expanded")!="true":
            toggle.click()
    def open_classes(self,page):
        self.open_header_menu(page)
        page.locator("#mineNav").click()
        expect(page).to_have_url(re.compile(r"/classes\?"))
        expect(page.locator("#mine")).to_be_visible()
    def visit(self,context):
        page=context.new_page()
        page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
        page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
        page.goto(self.live_server_url+"/book?lang=en")
        page.locator('#planCards .plan-choice button').first.click()
        day=page.locator('[data-day="'+self.day.isoformat()+'"]')
        if not day.count():
            page.locator("#next").click()
        day.click()
        expect(page.locator('#slots .free').first).to_be_enabled()
        page.wait_for_function("typeof slotsLoading !== 'undefined' && !slotsLoading")
        return page
    @patch.dict("os.environ",{"MASI_ORDER_HOLDS_ENABLED":"1","MASI_PAYPAL_SANDBOX_ENABLED":"1","MASI_PAYPAL_CLIENT_ID":"fixture","MASI_PAYPAL_CLIENT_SECRET":"fixture","MASI_PAYPAL_MERCHANT_ID":"fixture","MASI_PAYPAL_WEBHOOK_ID":"fixture"})
    def test_real_price_confirmation_and_conflict(self):
        errors=[]
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            ctx=browser.new_context(viewport={"width":390,"height":844},timezone_id="Asia/Tehran")
            page=ctx.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.goto(self.live_server_url+"/book?lang=en")
            expect(page.locator('#title')).to_have_text('Lesson Packages')
            expect(page.locator('.plan-stepper input')).to_be_visible()
            for width in (320,390,768,1440):
                page.set_viewport_size({'width':width,'height':844})
                self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'),width)
                self.assertGreaterEqual(page.locator('.plan-stepper input').bounding_box()['width'], 72, width)
                if os.environ.get('MASI_SCREENSHOTS') and width in (390,1440):
                    target=Path(os.environ['MASI_SCREENSHOTS']);target.mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(target/f'package-plan-en-{width}.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.locator('#planDurations [data-duration="50"]').click()
            expect(page.locator('#planCards .plan-choice').first).to_contain_text('200.00 USD')
            expect(page.locator('.plan-custom')).to_contain_text('100.00 USD')
            page.locator('.plan-custom button').nth(1).click()
            expect(page.locator('.plan-custom')).to_contain_text('200.00 USD')
            page.locator('#planCards .plan-choice button').first.click()
            expect(page.locator('#packagePolicy > summary')).to_be_visible()
            page.locator('#packagePolicy > summary').click()
            expect(page.locator('#packagePolicy li').first).to_contain_text("12 hours")
            expect(page.locator('#packagePolicy')).to_contain_text('Two late reschedulings per package are free.')
            page.locator('#packagePolicy > summary').click()
            day=page.locator('[data-day="'+self.day.isoformat()+'"]')
            expect(page.locator('[data-day]').first).to_be_attached()
            if not day.count():page.locator('#next').click()
            day.click();expect(page.locator('#slots .free').first).to_be_enabled();page.wait_for_function("typeof slotsLoading !== 'undefined' && !slotsLoading")
            page.locator('#slots .free').first.click();page.locator('#addLesson').press("Enter")
            line_edit=page.locator('#cartRows [data-cart-action="edit"]').first
            expect(line_edit).to_be_focused()
            # A later summary redraw must not drop focus from the line.
            page.evaluate("summary()")
            expect(line_edit).to_be_focused()
            page.locator('#lang').select_option('fa');expect(page.locator('#cartRows .cartline')).to_have_count(1)
            page.locator('#lang').select_option('en');page.wait_for_function("typeof slotsLoading !== 'undefined' && !slotsLoading")
            self.sign_in_student(page,'a@example.test');expect(page.locator('#cartRows .cartline')).to_have_count(1)
            page.locator('#confirm').click();expect(page.locator('#orderInfo')).to_contain_text('Times held temporarily')
            expect(page.locator('#packagePolicy > summary')).to_be_visible()
            pk=page.evaluate('order.id');self.assertEqual(self.s.mine(str(self.a.pk)),[])
            orders.settle_verified(self.s,pk,'fixture','event','tx','200','USD',now=datetime.now(TEHRAN))
            page.reload()
            expect(page.locator('#packagePolicy')).to_be_visible()
            expect(page.locator('#packagePolicy')).to_have_attribute('open','')
            self.open_classes(page);expect(page.locator('#creditRows')).to_contain_text('9 / 10');expect(page.locator('#mineRows')).to_contain_text('50')
            expect(page.locator('#packagePolicy')).to_contain_text('Two late reschedulings per package are free.')
            for width in (320,390,1440):
                page.set_viewport_size({'width':width,'height':900});self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
            browser.close()
        self.assertEqual(errors,[])

    def test_keyboard_cart_edit_and_remove_keep_focus_in_booking_flow(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            ctx=browser.new_context(viewport={"width":390,"height":844},timezone_id="Asia/Tehran")
            page=self.visit(ctx)
            slots=page.locator("#slots .free")
            add=page.locator("#addLesson")
            for idx in (0,1):
                slots.nth(idx).click()
                add.press("Enter")
            edits=page.locator('#cartRows [data-cart-action="edit"]')
            removals=page.locator('#cartRows [data-cart-action="remove"]')
            expect(edits).to_have_count(2)
            edits.first.press("Enter")
            expect(slots.first).to_be_focused()
            expect(slots.first).to_have_attribute("aria-pressed","true")

            # A user who tabs away while the list loads must not be pulled back.
            page.wait_for_load_state("networkidle")
            held=[]
            page.route("**/api/slots?*", lambda route:held.append(route))
            with page.expect_request("**/api/slots?*"):
                edits.last.press("Enter")
            expect(page.locator("#slotsTitle")).to_be_focused()
            elsewhere=page.locator("#today")
            elsewhere.focus()
            for request in held:
                request.continue_()
            expect(slots.nth(1)).to_have_attribute("aria-pressed","true")
            expect(elsewhere).to_be_focused()
            page.unroute("**/api/slots?*")
            removals.first.press("Enter")
            expect(removals).to_have_count(1)
            expect(removals.first).to_be_focused()
            removals.first.press("Enter")
            expect(removals).to_have_count(0)
            expect(page.locator("#cartTitle")).to_be_focused()
            expect(page.locator("#cartTitle")).to_contain_text("0/10")
            browser.close()

    def test_package_picker_survives_reload_with_distinct_button_names(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(viewport={"width":390,"height":844})
            page.goto(self.live_server_url+"/book?lang=en")
            fixed=page.locator("#planCards .plan-choice:not(.plan-custom) button")
            expect(fixed).to_have_count(4)
            names=fixed.evaluate_all("(buttons) => buttons.map(b => b.getAttribute('aria-label'))")
            for n,name in zip((10,15,20,30),names):
                self.assertIn(f"Choose package: {n} lessons",name)
            self.assertEqual(len(set(names)),4)
            page.locator('#planDurations [data-duration="50"]').click()
            qty=page.locator(".plan-custom input")
            qty.fill("20")  # Still focused when the view reloads.
            page.reload()
            expect(qty).to_have_value("20")
            expect(page.locator('#planDurations [data-duration="50"]')).to_have_attribute("aria-pressed","true")
            expect(page.locator(".plan-custom .rose-index-price")).to_have_text("400.00 USD")
            page.locator('#siteHeader select').select_option("fa")
            page.reload()
            expect(qty).to_have_value("20")
            expect(page.locator('#planDurations [data-duration="50"]')).to_have_attribute("aria-pressed","true")
            browser.close()

    def test_unpriced_package_opens_prefilled_support_form_without_sending(self):
        from . import packages
        with self.s.write() as db:
            vals={d:{k:None for k in g} for d,g in packages.prices(db).items()}
            packages.set_prices(db,vals)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(viewport={"width":390,"height":844})
            support_posts=[]
            page.on("request",lambda req:support_posts.append(req.url) if req.method=="POST" and req.url.endswith("/api/support") else None)
            page.goto(self.live_server_url+"/book?lang=en")
            expect(page.locator("main h1")).to_have_text("Lesson Packages")
            expect(page).to_have_title("Lesson Packages · Masi English")
            page.get_by_role("button",name="50-minute lessons").click()
            custom=page.locator(".plan-custom")
            expect(custom.get_by_role("button",name="Remove 5 lessons")).to_be_disabled()
            custom.get_by_role("button",name="Add 5 lessons").click()
            quote=page.get_by_role("link",name="Ask the teacher for a quote")
            price=custom.get_by_role("status")
            expect(price).to_have_attribute("aria-atomic","true")
            expect(price).to_contain_text("Estimate at the standard rate: 200.00 USD")
            expect(price).to_contain_text("Final price confirmed by the teacher")
            expect(page.locator(".plan-custom button.primary")).to_have_count(0)
            expect(quote).to_have_attribute("href","/en/support/?quote=1&lessons=10&minutes=50")
            quote.click()
            expect(page.locator("main #masi-support.ms-help-inline #ms-help-form")).to_be_visible()
            expect(page.get_by_role("dialog")).to_have_count(0)
            expect(page.locator("#ms-help-form input[name=subject]")).to_have_value("Custom package quote")
            expect(page.locator("#ms-help-form textarea")).to_have_value("Hi! How much would 10 lessons of 50 minutes each cost?")
            self.assertEqual(support_posts,[])
            page.goto(self.live_server_url+"/en/support/?quote=1&lessons=10&minutes=99")
            expect(page.locator("#ms-help-form textarea")).to_have_value("")
            expect(page.locator("#ms-help-form input[name=subject]")).to_have_value("")
            self.assertEqual(support_posts,[])
            browser.close()

    @patch.dict("os.environ",{"MASI_ORDER_HOLDS_ENABLED":"1","MASI_PAYPAL_SANDBOX_ENABLED":"1","MASI_PAYPAL_CLIENT_ID":"fixture","MASI_PAYPAL_CLIENT_SECRET":"fixture","MASI_PAYPAL_MERCHANT_ID":"fixture","MASI_PAYPAL_WEBHOOK_ID":"fixture"})
    def test_four_same_day_and_two_accounts(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            ctx=browser.new_context(viewport={"width":390,"height":844},timezone_id="Asia/Tehran")
            page=self.visit(ctx)
            ctx2=browser.new_context(viewport={"width":390,"height":844},timezone_id="Asia/Tehran")
            other=self.visit(ctx2)
            for x in (page,other):
                x.locator('#slots .free').first.click()
                x.locator("#addLesson").click()
            for index in (1,2,3):
                page.locator('#slots .free').nth(index).click()
                page.locator("#addLesson").click()
            expect(page.locator("#cartRows .cartline")).to_have_count(4)
            expect(page.locator("#cartTotal")).to_contain_text("125.00 USD")
            for x,email in ((page,"a@example.test"),(other,"b@example.test")):
                self.sign_in_student(x,email)
            expect(page.locator("#cartRows .cartline")).to_have_count(4)
            page.locator("#confirm").click()
            expect(page.locator("#notice")).to_contain_text("Times held temporarily")
            other.locator("#confirm").click()
            expect(other.locator("#cartRows .conflict")).to_have_count(1)
            expect(other.locator("#cartRows .cartline")).to_have_count(1)
            order_id=page.evaluate("order.id")
            orders.settle_verified(self.s,order_id,"fixture","four-event","four-tx","125","USD",now=datetime.now(TEHRAN))
            self.open_classes(page)
            page.locator("#refreshMine").click()
            expect(page.locator("#mineRows .listrow")).to_have_count(4)
            self.assertEqual(len(self.s.mine(str(self.a.pk))),4)
            self.assertEqual(self.s.mine(str(self.b.pk)),[])
            original=self.s.mine(str(self.a.pk))[0]
            page.locator("#mineRows .listrow").first.get_by_role("button",name=re.compile("reschedule|move",re.I)).click()
            expect(page).to_have_url(re.compile("/book[?]"))
            page.wait_for_function("typeof moving !== 'undefined' && moving !== null")
            day2=page.locator('[data-day="'+self.day2.isoformat()+'"]')
            expect(page.locator('[data-day]').first).to_be_attached()
            if not day2.count():page.locator("#next").click()
            day2.click()
            expect(page.locator("#slots .free").first).to_be_enabled()
            page.wait_for_function("typeof slotsLoading !== 'undefined' && !slotsLoading")
            page.locator("#slots .free").first.click()
            page.locator("#confirm").click()
            expect(page).to_have_url(re.compile("/classes[?]"))
            moved=next(x for x in self.s.mine(str(self.a.pk)) if x["id"]==original["id"])
            self.assertEqual(moved["start"],int(self.start2.timestamp()))
            self.assertEqual(moved["price"],original["price"])
            browser.close()

    @patch.dict("os.environ",{"MASI_ORDER_HOLDS_ENABLED":"1","MASI_PAYPAL_SANDBOX_ENABLED":"0"})
    def test_disabled_checkout_disclosed_before_selection(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(timezone_id="Asia/Tehran")
            page.goto(self.live_server_url+"/book?lang=en")
            expect(page.locator("#checkoutNotice")).to_contain_text("no times will be held")
            page.locator('#planCards .plan-choice button').first.click()
            expect(page.locator("#confirm")).to_be_disabled()
            expect(page.locator("#skipPlan")).to_be_disabled()
            self.assertEqual(self.s.mine(str(self.a.pk)),[])
            browser.close()

    @patch.dict("os.environ",{"MASI_SMTP_ENABLED":"1","MASI_PAYPAL_SANDBOX_ENABLED":"0"})
    @override_settings(SMTP_CONFIGURED=True,EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_registration_recovery_and_private_student_features(self):
        from django.core import mail
        from . import mail_queue
        from urllib.parse import urlsplit,parse_qs
        from .extras import set_link
        from .chat import claim_mail
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            ctx=browser.new_context(viewport={"width":390,"height":844},timezone_id="Asia/Tehran")
            page=self.visit(ctx)
            self.open_header_menu(page)
            page.locator("#loginNav").click()
            page.locator("#account [data-auth-mode=signup]").click()
            art_before=page.locator('.auth-visual').evaluate("e => [e.offsetLeft,e.offsetTop,e.offsetWidth,e.offsetHeight,e.textContent]")
            page.locator('#account input[name="name"]').fill("Fixture Student")
            page.locator('#account input[name="email"]').fill("browser@example.test")
            expect(page.locator('#account input[name="password"]')).to_have_count(0)
            page.locator('#account form button[type="submit"]').click()
            expect(page.locator('#account input[name="token"]')).to_be_visible()
            expect(page.locator('#auth-resend')).to_be_disabled()
            expect(page.locator('#auth-resend-time')).to_have_text(re.compile(r'^(59|60)$'))
            with ThreadPoolExecutor(max_workers=1) as pool:
                self.assertEqual(pool.submit(mail_queue.run).result().get("accepted"),1)
            def age_limiter():
                with self.s.write() as db: db.execute("UPDATE mail_limits SET stamp=stamp-61")
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(age_limiter).result()
            retry=ctx.new_page()
            retry.route("https://**/*",lambda r:r.abort())
            retry.goto(self.live_server_url+"/login?lang=en&mode=signup")
            retry.locator('#auth-name').fill("Fixture Student")
            retry.locator('#auth-email').fill("browser@example.test")
            retry.locator('#account form button[type="submit"]').click()
            expect(retry.locator('#auth-token')).to_be_visible()
            with ThreadPoolExecutor(max_workers=1) as pool:
                with patch("masi.mail_queue.secrets.randbelow",return_value=12570942):
                    self.assertEqual(pool.submit(mail_queue.run).result().get("accepted"),1)
            code=mail.outbox[-1].body.strip().splitlines()[-1]
            self.assertEqual(code,"12570942")
            retry.close()
            page.locator('#account input[name="email"]').fill("browser@example.test")
            page.locator('#account input[name="token"]').fill(code)
            page.locator('#account input[name="password"]').fill("long-Secure-123!")
            page.locator('#account form button[type="submit"]').click()
            expect(page.locator('.auth-success')).to_be_visible()
            self.assertEqual(page.locator('.auth-visual').evaluate("e => [e.offsetLeft,e.offsetTop,e.offsetWidth,e.offsetHeight,e.textContent]"),art_before)
            page.get_by_role('button',name='Back to login',exact=True).click()
            expect(page.locator('#account input[name="password"]')).to_be_visible()
            with ThreadPoolExecutor(max_workers=1) as pool:
                u=pool.submit(lambda: get_user_model().objects.get(username="browser@example.test")).result()
            self.assertTrue(u.is_active)
            with self.s.write() as db:db.execute("DELETE FROM mail_limits")
            expect(page.locator('#account a[href*="mode=forgotpass"]')).to_have_count(0)
            page.goto(self.live_server_url+"/login?lang=en&next=book&mode=forgotpass")
            page.locator('#account input[name="email"]').fill(u.email)
            page.locator('#account form button[type="submit"]').click()
            expect(page.locator('#account input[name="token"]')).to_be_visible()
            with ThreadPoolExecutor(max_workers=1) as pool:
                self.assertEqual(pool.submit(mail_queue.run).result().get("accepted"),1)
            code=parse_qs(urlsplit(mail.outbox[-1].body.strip().splitlines()[-1]).fragment)["reset"][0]
            page.locator('#account input[name="token"]').fill(code)
            page.locator('#account input[name="password"]').fill("new-Secure-456!")
            page.locator('#account form button[type="submit"]').click()
            expect(page.locator('#account input[name="email"]')).to_be_visible()
            page.locator('#account input[name="email"]').fill(u.email)
            page.locator('#account input[name="password"]').fill("new-Secure-456!")
            page.locator('#account form button[type="submit"]').click()
            expect(page).to_have_url(re.compile("/book[?]"))
            expect(page.locator("html")).to_have_attribute("data-signed-in","1")
            # Existing bookings model elapsed and imminent lessons; no real messages.
            now=datetime.now(TEHRAN)
            with self.s.write() as db:
                old=db.execute("INSERT INTO bookings(student,start,duration) VALUES(?,?,?)",(str(u.pk),int((now-timedelta(hours=2)).timestamp()),25)).lastrowid
                soon=db.execute("INSERT INTO bookings(student,start,duration) VALUES(?,?,?)",(str(u.pk),int((now+timedelta(minutes=20)).timestamp()),25)).lastrowid
                set_link(db,soon,"https://example.test/fixture-meeting")
            self.open_classes(page)
            page.locator("#refreshMine").click()
            expect(page.locator('#mineRows a[href="https://example.test/fixture-meeting"]')).to_be_visible()
            expect(page.locator("#mineRows .notice")).to_have_count(1)
            page.locator("#mineRows .listrow").first.get_by_role("button",name="Took place",exact=True).click()
            expect(page.locator("#mineRows .listrow").first.get_by_role("button",name="Took place",exact=True)).to_have_count(0)
            self.assertEqual(self.s.attendance_for(str(u.pk),old),"held")
            self.open_header_menu(page)
            page.locator("#chatNav").click()
            page.wait_for_function("typeof agreementState !== 'undefined' && agreementState !== null")
            expect(page.locator("#send")).to_be_enabled()
            page.locator("#message").fill("Fixture private text")
            page.locator("#topic").select_option("lesson")
            page.locator("#send").click()
            expect(page.locator("#history")).to_contain_text("Fixture private text")
            page.once("dialog",lambda dialog:dialog.accept())
            page.locator("#end").click()
            # main already labels this operation "Conversation closed"; the
            # two recipients must still receive separate counts-only summaries.
            expect(page.locator("#notice")).to_have_text("Conversation closed.")
            first,second=claim_mail(self.s),claim_mail(self.s)
            self.assertIsNotNone(first)
            self.assertIsNotNone(second)
            self.assertEqual({first["recipient"],second["recipient"]},{"student","teacher"})
            self.assertEqual(first["id"],second["id"])
            for item in (first,second):
                self.assertEqual(item["topics"],[{"sender":"student","topic":"lesson","count":1}])
                self.assertIsNone(item["agreement"])
                self.assertNotIn("Fixture private text",str(item))
            self.assertIsNone(claim_mail(self.s))
            browser.close()

    @patch("masi.mail_transport.probe",return_value="")
    def test_owner_sender_settings_responsive(self, probe):
        from urllib.parse import urlsplit
        from django.test import Client
        from django.conf import settings
        owner=get_user_model().objects.create_superuser("mail-owner@example.test","mail-owner@example.test","test-password-123")
        client=Client()
        client.force_login(owner)
        cookie=client.cookies[settings.SESSION_COOKIE_NAME]
        panel=self.live_server_url
        with override_settings(DATA_DIR=Path(self.temp.name), SMTP_CONFIGURED=False, PANEL_HOST=urlsplit(panel).hostname), sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None,
                args=["--no-proxy-server"])
            ctx=browser.new_context()
            ctx.add_cookies([{"name":cookie.key,"value":cookie.value,"url":panel}])
            page=ctx.new_page()
            for width in (320,390,1440):
                page.set_viewport_size({"width":width,"height":864})
                self.assertEqual(page.goto(panel+"/settings/email/").status,200)
                page.locator("#panelLang").select_option("en")
                expect(page.get_by_role("heading",name="Outgoing email")).to_be_visible()
                expect(page.locator("#sender-app-password")).to_have_attribute("type","password")
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            page.locator("#sender-email").fill("sender@example.test")
            page.locator("#sender-app-password").fill("abcdefghijklmnop")
            page.locator("#sender-panel-password").fill("test-password-123")
            page.get_by_role("button",name="Verify and save sender").click()
            expect(page.locator("#sender-result")).to_contain_text("SMTP authentication passed")
            expect(page.locator("#sender-status")).to_contain_text("sender@example.test")
            expect(page.locator("#sender-app-password")).to_have_value("")
            self.assertNotIn("abcdefghijklmnop",page.content())
            probe.assert_called_once()
            browser.close()

    def test_article_editor_publication_and_sitemap(self):
        from urllib.parse import urlsplit
        teacher=get_user_model().objects.create_user(username="teacher@example.test",email="teacher@example.test",password="test-password-123",is_staff=True)
        port=urlsplit(self.live_server_url).port
        panel=f"http://panel.masienglish.ir:{port}"
        public=f"http://masienglish.ir:{port}"
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,args=["--no-proxy-server","--host-resolver-rules=MAP panel.masienglish.ir 127.0.0.1, MAP masienglish.ir 127.0.0.1"],executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            ctx=browser.new_context()
            page=ctx.new_page()
            page.goto(panel+"/")
            page.locator('#login input[name="email"]').fill(teacher.email)
            page.locator('#login input[name="password"]').fill("test-password-123")
            page.locator('#login button').click()
            expect(page.locator("#panelHeader")).to_have_attribute("data-signed","1")
            expect(page.locator("#priceFields")).to_be_enabled(timeout=15000)
            self.assertEqual(page.evaluate("async () => (await fetch('/api/teacher/prices')).status"),200)
            self.assertEqual(page.goto(panel+"/articles/manage").status,200)
            contact=page.locator("#publicContacts")
            expect(contact.locator("fieldset")).to_be_enabled()
            contact.locator("[name=email]").fill("panel-fixture@example.test")
            contact.locator("[name=telegram]").fill("@panel_fixture")
            contact.locator("[name=wechat]").fill("wxid_panel_fixture")
            contact.locator("button").click()
            expect(page.locator("#notice")).to_contain_text("اطلاعات تماس عمومی ذخیره شد")
            page.reload()
            expect(contact.locator("[name=email]")).to_have_value("panel-fixture@example.test")
            expect(contact.locator("[name=telegram]")).to_have_value("panel_fixture")
            expect(contact.locator("[name=wechat]")).to_have_value("wxid_panel_fixture")
            form=page.locator("#article")
            form.locator('[name="lang"]').select_option("en")
            form.locator('[name="slug"]').fill("browser-fixture")
            form.locator('[name="title"]').fill("Browser fixture")
            form.locator('[name="description"]').fill("Fixture description")
            form.locator('[name="body"]').fill("Fixture article body")
            form.locator('[data-publish="0"]').click()
            expect(page.locator("#preview")).to_be_visible()
            guest=browser.new_context().new_page()
            self.assertEqual(guest.goto(public+"/en/articles/browser-fixture/").status,404)
            guest.goto(public+"/sitemap.xml")
            expect(guest.locator("body")).not_to_contain_text("browser-fixture")
            form.locator('[data-publish="1"]').click()
            expect(page.locator("#list")).to_contain_text("منتشرشده")
            self.assertEqual(guest.goto(public+"/en/articles/browser-fixture/").status,200)
            expect(guest.locator("article")).to_contain_text("Fixture article body")
            guest.goto(public+"/sitemap.xml")
            expect(guest.locator("body")).to_contain_text("browser-fixture")
            browser.close()

    def test_rose_study_desk_live_lesson_credit_and_empty_account(self):
        from . import orders, packages
        with self.s.connect() as db:
            rev=packages.quote(db,25,10,'fixed')['revision']
        order=orders.create_package(self.s,str(self.a.pk),'desk-package',
            dict(duration=25,count=10,kind='fixed',revision=rev),[self.start.isoformat()],
            'Asia/Tehran','en')
        orders.settle_verified(self.s,order['id'],'fixture','desk-event','desk-receipt',
            order['total'],'USD',now=datetime.now(TEHRAN))
        lesson=self.s.mine(str(self.a.pk))[0]
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(viewport={"width":1440,"height":920},timezone_id="Europe/Helsinki")
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(self.live_server_url+"/book?lang=en")
            self.sign_in_student(page,self.a.email)
            self.open_classes(page)
            expect(page.locator("#deskNextTitle")).to_have_text("English lesson")
            expect(page.locator("#deskNextBody")).to_contain_text("Europe/Helsinki")
            expect(page.locator("#deskNextAction")).to_have_attribute("href",f"#lesson-{lesson['id']}")
            expect(page.locator("#deskNextMove")).to_have_attribute("href",re.compile(f"/book[?].*move_id={lesson['id']}"))
            expect(page.locator("#deskCreditSummary")).to_have_text("9 sessions left")
            expect(page.locator("#deskCreditProgress")).to_have_attribute("value","9")
            expect(page.locator("#deskCreditBook")).to_have_attribute("href",re.compile("/book[?].*credit="+order['id']))
            expect(page.locator("#cryptoHistory")).to_have_attribute("href","/crypto?lang=en")
            expect(page.locator(".desk-shortcut a[data-desk-route='/chat']")).to_have_attribute("href","/chat?lang=en")
            expect(page.locator("img.desk-hero-art")).to_be_visible()
            expect(page.locator("#deskPaymentCounts")).to_contain_text("No USDT invoices")
            expect(page.locator("#deskNoticeSettings")).to_have_attribute("href","/chat?lang=en#mailPrefs")
            expect(page.locator(".desk-nav")).to_be_hidden()
            self.assertTrue(page.locator(".student-desk").evaluate("(root)=>Math.abs(root.clientWidth-root.querySelector('.desk-main').clientWidth)<2"))
            page.set_viewport_size({"width":390,"height":920})
            expect(page.locator(".desk-nav")).to_be_visible()
            page.locator(".desk-nav a[href='#deskLessons']").click()
            expect(page).to_have_url(re.compile("#deskLessons$"))
            expect(page.locator(".desk-nav a[href='#deskLessons']")).to_have_attribute("aria-current","location")
            page.locator("#deskLessonFilters [data-filter=past]").click()
            expect(page.locator("#mineRows .listrow")).to_have_count(0)
            expect(page.locator("#mineRows")).to_contain_text("No past lessons.")
            page.locator("#deskLessonFilters [data-filter=future]").click()
            expect(page.locator("#mineRows .listrow")).to_have_count(1)
            page.locator("#deskZone").select_option("UTC")
            expect(page.locator("#deskNextBody")).to_contain_text("UTC")
            self.assertEqual(page.evaluate("localStorage.getItem('masi-zone')"),"UTC")
            page.evaluate("sessionStorage.removeItem('masi-zone')")
            page.reload()
            expect(page.locator("#deskNextBody")).to_contain_text("UTC")
            page.locator("#deskLanguage").select_option("fa")
            expect(page.locator("html")).to_have_attribute("dir","rtl")
            expect(page).to_have_url(re.compile("#deskLessons$"))
            page.goto(self.live_server_url+"/chat?lang=en#mailPrefs")
            expect(page.locator("main.chat-desk")).to_be_visible()
            expect(page.locator("#message")).to_be_visible()
            expect(page.locator("#mailPrefs")).to_be_visible()
            for locale in ("en","fa","ar","zh","tr","ru","uk"):
                page.goto(self.live_server_url+"/classes?lang="+locale)
                expect(page.locator("#deskNextAction")).to_be_visible()
                expect(page.locator("html")).to_have_attribute("dir",("rtl" if locale in ("fa","ar") else "ltr"))
                for width in (320,390,768,1024,1440):
                    page.set_viewport_size({"width":width,"height":920})
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(locale,width))
                    if width<=880:
                        nav=page.locator(".desk-nav").bounding_box()
                        support=page.locator(".ms-help-launch").bounding_box()
                        self.assertLessEqual(support["y"]+support["height"],nav["y"]+1,(locale,width))
                    else:
                        expect(page.locator(".desk-nav")).to_be_hidden()
            self.assertEqual(errors,[])
            empty=browser.new_page()
            empty.goto(self.live_server_url+"/book?lang=en")
            self.sign_in_student(empty,self.b.email)
            self.open_classes(empty)
            expect(empty.locator("#deskNextTitle")).to_have_text("No upcoming lesson")
            expect(empty.locator("#deskCreditSummary")).to_have_text("No active lesson package.")
            expect(empty.locator("#deskNextMove")).to_be_hidden()
            expect(empty.locator("#deskCreditProgress")).to_be_hidden()
            expect(empty.locator("#deskNextAction")).to_have_attribute("href","/book?lang=en")
            browser.close()

    def test_chat_history_survives_summary_failure_preferences_and_pagination(self):
        import time
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(viewport={"width":390,"height":844})
            page.goto(self.live_server_url+"/book?lang=en")
            self.sign_in_student(page,self.a.email)
            stamp=int(time.time())
            def messages(first,last):
                return [dict(id=i, sender="teacher", topic="general", stamp=stamp,
                             body=f"Message {i} " + "test line "*34) for i in range(first,last)]
            page.route("**/api/chat/agreement",lambda route:route.fulfill(status=503,json={"error":"agreement temporarily unavailable"}))
            page.route("**/api/chat/read",lambda route:route.fulfill(json={"ok":True}))
            page.route("**/api/mail/preferences",lambda route:route.fulfill(json={"lang":"en","verified":True,"enabled":False}))
            def history(route):
                before="before=" in route.request.url
                route.fulfill(json={"messages":messages(1,11) if before else messages(11,26),"has_older":not before})
            page.route(re.compile(r"/api/chat(?:[?].*)?$"),history)
            page.goto(self.live_server_url+"/chat?lang=en")
            expect(page.locator("#history .msg")).to_have_count(15)
            expect(page.locator("#mailOpt")).not_to_be_checked()
            page.locator("#mailOpt").check()
            page.locator("#refresh").click()
            expect(page.locator("#mailOpt")).to_be_checked()
            h=page.locator("#history")
            anchor=h.evaluate("""container=>{container.scrollTop=370;const top=container.getBoundingClientRect().top;
              const node=Array.from(container.children).find(row=>row.getBoundingClientRect().bottom>top);
              return {id:node.dataset.messageId,offset:node.getBoundingClientRect().top-top}}""")
            page.locator("#older").click()
            expect(h.locator(".msg")).to_have_count(25)
            offset=h.evaluate("""(container,id)=>container.querySelector('[data-message-id="'+id+'"]').getBoundingClientRect().top-container.getBoundingClientRect().top""",anchor["id"])
            self.assertAlmostEqual(offset,anchor["offset"],delta=2)
            expect(page.locator("#mailOpt")).to_be_checked()
            browser.close()

    def test_chat_email_verification_controls_follow_current_address_state(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            student=browser.new_page(viewport={"width":390,"height":844})
            student.goto(self.live_server_url+"/book?lang=en")
            self.sign_in_student(student,self.a.email)
            verified=False
            def mock(route):
                nonlocal verified
                if route.request.method=="POST":
                    verified=True
                route.fulfill(json={"verified":verified,"enabled":False,"lang":"en"})
            student.route("**/api/mail/preferences",mock)
            student.goto(self.live_server_url+"/chat?lang=en")
            expect(student.locator("#mailVerification")).to_be_visible()
            expect(student.locator("#mailRequest")).to_be_enabled()
            student.locator("#mailCode").fill("01234567")
            student.locator("#mailVerify").click()
            expect(student.locator("#mailVerification")).to_be_hidden()
            expect(student.locator("#mailCode")).to_have_value("")
            expect(student.locator("#mailSave")).to_be_enabled()
            expect(student.locator("#mailOpt")).to_be_visible()
            student.reload()
            expect(student.locator("#mailVerification")).to_be_hidden()
            expect(student.locator("#mailSave")).to_be_enabled()
            browser.close()

    def test_mutual_chat_agreement_in_both_roles(self):
        from urllib.parse import urlsplit
        from .chat import claim_mail
        from . import mail_queue
        from django.db import connection
        teacher=get_user_model().objects.create_user(username="agreement-teacher@example.test",email="agreement-teacher@example.test",password="test-password-123",is_staff=True)
        port=urlsplit(self.live_server_url).port
        panel=f"http://panel.masienglish.ir:{port}"
        public=f"http://masienglish.ir:{port}"
        mail_queue.initialize()
        for u in (self.a,teacher):
            with connection.cursor() as c:
                c.execute("INSERT OR REPLACE INTO masi_verified_address VALUES (%s,%s,%s)",[u.pk,mail_queue.address(u),mail_queue.now()])
            mail_queue.set_preference(u,"en",True)
        env=patch.dict("os.environ",{"MASI_TEACHER_EMAIL":teacher.email});env.start();self.addCleanup(env.stop)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,args=["--no-proxy-server","--host-resolver-rules=MAP panel.masienglish.ir 127.0.0.1, MAP masienglish.ir 127.0.0.1"],executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            student=browser.new_context(viewport={"width":390,"height":844}).new_page()
            student.goto(self.live_server_url+"/book?lang=en")
            self.sign_in_student(student,self.a.email)
            self.open_header_menu(student)
            student.locator("#chatNav").click()
            student.wait_for_function("agreementState !== null")
            student.locator("#message").fill("Private raw message")
            student.locator("#send").click()
            expect(student.locator("#history")).to_contain_text("Private raw message")
            student.locator("#summaryInput").fill("Review chapter 3")
            student.locator("#nextInput").fill("Practice tomorrow")
            student.once("dialog",lambda dialog:dialog.accept())
            student.locator("#propose").click()
            expect(student.locator("#agreementStatus")).to_contain_text("Waiting for the other party")
            expect(student.locator("#approve")).to_be_hidden()
            self.assertIsNone(claim_mail(self.s))
            t=browser.new_context(viewport={"width":390,"height":844}).new_page()
            t.goto(panel+"/")
            t.locator('#login input[name="email"]').fill(teacher.email)
            t.locator('#login input[name="password"]').fill("test-password-123")
            t.locator('#login button').click()
            expect(t.locator("#panelHeader")).to_have_attribute("data-signed","1")
            expect(t.locator("#priceFields")).to_be_enabled(timeout=15000)
            self.assertEqual(t.goto(panel+"/chat").status,200)
            t.locator("#panelLang").select_option("en")
            t.locator("#student").select_option(str(self.a.pk))
            expect(t.locator("#proposalText")).to_contain_text("Review chapter 3")
            expect(t.locator("#approve")).to_be_visible()
            t.locator("#nextInput").fill("Practice on Tuesday")
            expect(t.locator("#approve")).to_be_hidden()
            t.once("dialog",lambda dialog:dialog.accept())
            t.locator("#propose").click()
            expect(t.locator("#agreementStatus")).to_contain_text("Waiting for the other party")
            self.assertIsNone(claim_mail(self.s))
            student.locator("#refresh").click()
            expect(student.locator("#proposalText")).to_contain_text("Practice on Tuesday")
            expect(student.locator("#approve")).to_be_visible()
            student.once("dialog",lambda dialog:dialog.accept())
            student.locator("#approve").click()
            expect(student.locator("#agreementStatus")).to_contain_text("Both approved")
            one,two=claim_mail(self.s),claim_mail(self.s)
            self.assertEqual({one["recipient"],two["recipient"]},{"teacher","student"})
            for item in (one,two):
                self.assertEqual(item["agreement"],{"summary":"Review chapter 3","next_step":"Practice on Tuesday"})
                self.assertNotIn("Private raw message",str(item))
            self.assertIsNone(claim_mail(self.s))
            browser.close()

    def test_ribbon_does_not_move_with_classic_scrollbars(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,ignore_default_args=["--hide-scrollbars"],
                args=["--disable-features=OverlayScrollbar"],executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(viewport={"width":1363,"height":920})
            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            for lang in ("en","fa"):
                geometries=[]
                for path in (f"/{lang}/",f"/{lang}/meet-masi/",f"/{lang}/articles/",f"/book?lang={lang}",f"/login?lang={lang}"):
                    self.assertEqual(page.goto(self.live_server_url+path).status,200,path)
                    page.add_style_tag(content="html::-webkit-scrollbar{width:15px}")
                    self.assertEqual(page.locator("html").evaluate("el=>getComputedStyle(el).scrollbarGutter"),"stable both-edges")
                    before=page.locator(".r-shell").bounding_box()
                    page.add_style_tag(content="html{overflow-y:scroll}")
                    self.assertLess(page.evaluate("document.documentElement.clientWidth"),1363)
                    self.assertEqual(page.locator(".r-shell").bounding_box(),before,path)
                    brand=page.locator(".r-brand").bounding_box()
                    geometries.append((before,brand))
                self.assertTrue(all(x==geometries[0] for x in geometries), (lang,geometries))
            for width in (981,1024):
                page.set_viewport_size({"width":width,"height":920})
                for lang in ("ru","uk"):
                    page.goto(self.live_server_url+f"/{lang}/meet-masi/")
                    nav=page.locator(".r-nav").bounding_box()
                    brand=page.locator(".r-brand").bounding_box()
                    tools=page.locator(".r-tools").bounding_box()
                    self.assertLessEqual(brand["x"]+brand["width"],nav["x"])
                    self.assertLessEqual(nav["x"]+nav["width"],tools["x"])
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            page.locator('#lang').select_option('fa')
            expect(page).to_have_url(self.live_server_url+"/fa/meet-masi/")
            expect(page.locator("html")).to_have_attribute("dir","rtl")
            browser.close()

    def test_rose_index_archive_article_and_language_chooser(self):
        from . import content
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            guest=browser.new_page(viewport={"width":390,"height":864})
            guest.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            guest.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            base=self.live_server_url
            self.assertEqual(guest.goto(base+"/?choose=1").status,200)
            expect(guest.locator(".ri-language a")).to_have_count(7)
            guest.locator('.ri-language a[lang="fa"]').click()
            expect(guest).to_have_url(base+"/fa/")
            expect(guest.locator('html')).to_have_attribute('dir','rtl')
            self.assertEqual(guest.goto(base+"/en/articles/").status,200)
            expect(guest.locator(".ri-archive-empty")).to_be_visible()
            for lang in ("en","fa"):
                content.save_article(self.s,{"lang":lang,"slug":"rose-fixture","title":"Browser article fixture",
                    "body":"Fixture body for the live article template.","description":"Fixture summary","group_key":"layout-test","published":True})
            for lang in ("en","fa"):
                for width in (320,390,1440):
                    guest.set_viewport_size({"width":width,"height":864})
                    self.assertEqual(guest.goto(base+f"/{lang}/articles/").status,200)
                    expect(guest.locator(".ri-article-tile")).to_have_count(1)
                    guest.locator(".ri-article-tile a").click()
                    expect(guest).to_have_url(base+f"/{lang}/articles/rose-fixture/")
                    expect(guest.locator("main h1")).to_have_text("Browser article fixture")
                    expect(guest.locator(".ri-dark a")).to_have_attribute("href",f"/book?lang={lang}")
                    expect(guest.locator(".ri-reader .prose")).to_have_text("Fixture body for the live article template.")
                    self.assertTrue(guest.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            browser.close()

    def test_teacher_intro_all_languages_responsive(self):
        from .public import LANGUAGE_NAMES
        from .classroom_copy import labels as classroom_labels
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page()
            errors=[]
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            for lang in LANGUAGE_NAMES:
                self.assertEqual(page.goto(self.live_server_url+"/"+lang+"/meet-masi/").status,200)
                section=page.locator(".teacher-intro")
                expect(page.locator("main h1")).to_have_text(classroom_labels(lang)["meet"])
                expect(page.locator(".classroom-slide")).to_have_count(0)
                expect(page.locator("[data-classroom-upload], .classroom-intro-video, .classroom-gallery")).to_have_count(0)
                expect(section.locator(".teacher-approach-list").nth(0).locator("li")).to_have_count(4)
                expect(section.locator(".teacher-approach-list").nth(1).locator("li")).to_have_count(2)
                expect(section.locator(".teacher-closing")).to_be_visible()
                expect(section.locator(".teacher-intro-card svg")).to_have_count(4)
                main_cta=section.locator(".ri-actions .ri-btn").first
                expect(main_cta).to_have_attribute("href",f"/book?trial=1&lang={lang}")
                for width in (320,390,768,1024,1440):
                    with self.subTest(lang=lang,width=width):
                        page.set_viewport_size({"width":width,"height":900})
                        result=section.evaluate("""el=>{
                            const grid=el.querySelector('.ri-credentials'),cards=[...grid.children],
                                cta=el.querySelector('.ri-actions a'),title=document.querySelector('main h1'),
                                copy=el.querySelector('.teacher-intro-copy');
                            const css=e=>getComputedStyle(e),rect=e=>e.getBoundingClientRect();
                            const nodes=[el,title,...copy.querySelectorAll('p,h2'),...cards,...cards.flatMap(c=>[c.querySelector('strong'),c.querySelector('span')]),cta];
                            return {
                                cols:css(grid).gridTemplateColumns.split(' ').length,
                                direction:css(el).direction,
                                font:css(el).fontFamily===css(document.body).fontFamily,
                                overflow:nodes.some(n=>n.scrollWidth>n.clientWidth+1),
                                pageOverflow:document.documentElement.scrollWidth>innerWidth,
                                order:rect(title).bottom<=rect(copy).top+1&&(innerWidth<=820?rect(copy).bottom<=rect(grid).top+1:Math.abs(rect(copy).top-rect(grid).top)<=1),
                                paper:cards.every(c=>css(c).backgroundColor==='rgb(255, 250, 240)')
                            }
                        }""")
                        self.assertEqual(result["cols"],2)
                        self.assertEqual(result["direction"],"rtl" if lang in ("fa","ar") else "ltr")
                        self.assertTrue(result["font"] and result["order"] and result["paper"],result)
                        self.assertFalse(result["overflow"] or result["pageOverflow"],result)
                        self.assertGreaterEqual(main_cta.bounding_box()["height"],44)
                page.set_viewport_size({"width":390,"height":844})
                main_cta.focus()
                expect(main_cta).to_be_focused()
                main_cta.press("Enter")
                expect(page).to_have_url(self.live_server_url+f"/book?trial=1&lang={lang}")
            self.assertEqual(errors,[])
            browser.close()

    def test_empty_month_first_available_and_guest_chat(self):
        from .content import save_profile
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            ctx=browser.new_context(viewport={"width":390,"height":844},timezone_id="Asia/Tehran")
            page=ctx.new_page()
            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            page.goto(self.live_server_url+"/book?lang=en")
            page.locator('#planCards .plan-choice button').first.click()
            expect(page.locator(".day.sel")).to_have_count(0)
            today=datetime.now(TEHRAN).date().isoformat()
            expect(page.locator('[data-day="'+today+'"]')).to_be_disabled()
            expect(page.locator("#calendar .day.free").first).to_be_enabled()
            page.locator("#next").click()
            # If the fixture straddles the month end, skip one more month.
            page.wait_for_function("document.querySelector('#monthStatus').textContent!=='Checking availability…'")
            if page.locator(".day.free").count():
                page.locator("#next").click()
            expect(page.locator("#monthStatus")).to_contain_text("No available times this month")
            expect(page.locator(".day.closed").first).to_be_disabled()
            page.locator("#availabilityActions button").click()
            expect(page.locator(".day.sel")).to_have_count(1)
            expect(page.locator("#slots .free").first).to_be_enabled()
            page.wait_for_function("typeof slotsLoading !== 'undefined' && !slotsLoading")
            page.locator("#slots .free").first.click()
            page.locator("#addLesson").click()
            expect(page.locator("#cartRows .cartline")).to_have_count(1)
            page.locator(".atelier-zone summary").click()
            page.locator("#zoneSearch").fill("Berlin")
            expect(page.locator("#zone option")).to_have_count(2)
            page.locator("#zone").select_option("Europe/Berlin")
            expect(page.locator("#cartRows .cartline")).to_have_count(1)
            page.locator("#lang").select_option("fa")
            expect(page.locator("#lang")).to_have_attribute("aria-label","زبان")
            self.open_header_menu(page)
            page.locator("#loginNav").click()
            expect(page.locator('input[name="password"]')).to_be_visible()
            expect(page.get_by_text("رمز عبور",exact=True)).to_be_visible()
            page.locator('#account input[name="email"]').fill(self.a.email)
            page.locator('#account input[name="password"]').fill("test-password-123")
            page.locator('#account form button[type="submit"]').click()
            expect(page).to_have_url(self.live_server_url+"/book?lang=fa")
            expect(page.locator("#cartRows .cartline")).to_have_count(1)
            self.assertEqual(page.evaluate("zone"),"Europe/Berlin")
            for width in (320,390,1440):
                page.set_viewport_size({"width":width,"height":900})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            guest=browser.new_context().new_page()
            guest.goto(self.live_server_url+"/chat?lang=fa")
            expect(guest.locator("#form")).to_have_count(0)
            expect(guest.locator("#guestLogin")).to_have_attribute("href","/login?lang=fa&next=chat")
            guest.locator("#guestLogin").click()
            guest.locator('#account input[name="email"]').fill(self.b.email)
            guest.locator('#account input[name="password"]').fill("test-password-123")
            guest.locator('#account form button[type="submit"]').click()
            expect(guest).to_have_url(self.live_server_url+"/chat?lang=fa")
            expect(guest.locator("#send")).to_be_enabled()
            expect(guest.locator("#info")).to_be_hidden()
            browser.close()
        # Real availability endpoint returns only configured contact details.
        with self.s.write() as db:db.execute("DELETE FROM availability")
        save_profile(self.s,{"lang":"en","telegram":"https://t.me/fixture_teacher"})
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(timezone_id="Asia/Tehran")
            page.goto(self.live_server_url+"/book?lang=en")
            page.locator('#planCards .plan-choice button').first.click()
            expect(page.locator("#availabilityActions")).to_contain_text("No available time found")
            expect(page.locator("#availabilityActions a")).to_have_attribute("href","https://t.me/fixture_teacher")
            browser.close()

    def test_private_pages_all_languages(self):
        from .public import LANGUAGE_NAMES
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(timezone_id="Asia/Tehran")
            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            for lang in LANGUAGE_NAMES:
                for path,selector in (("/book","#plan"),("/login","#account"),("/chat","#guestLogin")):
                    page.goto(self.live_server_url+path+"?lang="+lang)
                    expect(page.locator(selector)).to_be_visible()
                    expect(page.locator("html")).to_have_attribute("dir","rtl" if lang in ("fa","ar") else "ltr")
                    for width in (320,1440):
                        page.set_viewport_size({"width":width,"height":900})
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(lang,path,width))
                    if path=="/book":
                        expect(page.locator("#account")).to_have_count(0)
                        expect(page.locator("#mine")).to_have_count(0)
                        self.assertLessEqual(page.locator("#zone option").count(),13)
            browser.close()

    def test_public_contact_display_all_languages(self):
        from .content import save_public_contact_settings
        from .public import LANGUAGE_NAMES
        from .contact_copy import labels
        save_public_contact_settings(self.s,{"email":"teacher-fixture@example.test","telegram":"fixture_teacher","wechat":"wxid_fixture123"})
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            ctx=browser.new_context()
            page=ctx.new_page()
            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            for lang in LANGUAGE_NAMES:
                page.goto(self.live_server_url+"/"+lang+"/")
                section=page.locator(".public-contacts")
                expect(section.locator("h2")).to_have_text(labels(lang)["title"])
                expect(section.locator('a[href="mailto:teacher-fixture@example.test"]')).to_be_visible()
                expect(section.locator('a[href="https://t.me/fixture_teacher"]')).to_be_visible()
                expect(section.locator(".contact-id")).to_have_attribute("dir","ltr")
                expect(section.locator(".contact-id")).to_have_text("wxid_fixture123")
                for width in (320,1440):
                    page.set_viewport_size({"width":width,"height":900})
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                section.locator(".contact-copy").click()
                expect(section.locator(".contact-copy-status")).not_to_be_empty()
            browser.close()

    def test_shared_header_and_account_modes(self):
        import os
        from .public import LANGUAGE_NAMES
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page()
            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            for lang in LANGUAGE_NAMES:
                for width in (320,390,768,1024,1440):
                    page.set_viewport_size({"width":width,"height":844})
                    page.goto(self.live_server_url+"/"+lang+"/")
                    expect(page.locator("header")).to_have_count(1)
                    expect(page.locator("header.ribbon")).to_have_count(1)
                    expect(page.locator(".r-account")).to_have_count(1)
                    expect(page.locator(".r-account")).to_have_attribute("href",f"/login?lang={lang}&next=classes&mode=signin")
                    expect(page.locator("[rel=canonical]")).to_have_attribute("href",re.compile(f"/{lang}/$"))
                    expect(page.locator("[rel=alternate][hreflang]")).to_have_count(8)
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(lang,width,"home"))
                    expect(page.locator("main h1")).to_have_count(1)
                    trial=page.locator(".trial-home-primary")
                    expect(trial).to_have_attribute("href",f"/book?trial=1&lang={lang}")
                    expect(page.locator(".trial-home-secondary")).to_have_attribute("href",f"/book?lang={lang}&packages=1")
                    expect(page.locator(".ri-home-paths article")).to_have_count(2)
                    expect(trial.locator('svg[data-icon="arrow-up-right"]')).to_be_visible()
                    expect(page.locator('.ri-home-paths svg[data-icon]')).to_have_count(2)
                    expect(page.locator(".classroom-home-paths article").first).to_have_css("background-color","rgb(255, 250, 240)")
                    expect(page.locator(".classroom-home-paths article").first.locator(".ri-stamp")).to_have_css("background-color","rgb(243, 227, 229)")
                    expect(page.locator(".ri-picture-caption")).to_have_count(0)
                    self.assertGreaterEqual(page.locator(".teacher-intro-cta").bounding_box()["height"],44)
                    self.assertTrue(page.evaluate("""()=>{const cap=document.querySelector('.classroom-home-caption').getBoundingClientRect(),photo=document.querySelector('.classroom-photo-frame').getBoundingClientRect();
                        return innerWidth<=680 ? cap.top>=photo.bottom : cap.top>=photo.top&&cap.bottom<photo.bottom;
                    }"""))
                    expect(trial).to_have_css("background-color","rgb(122, 72, 84)")
                    expect(page.locator(".teacher-intro-cta")).to_have_css("background-color","rgb(255, 251, 241)")
                    expect(page.locator('.teacher-intro-cta')).to_have_attribute('href',f'/{lang}/meet-masi/')
                    self.assertTrue(page.locator('svg').evaluate_all("""icons => icons.every(
                        icon => icon.getAttribute('viewBox') === '0 0 24 24' &&
                            icon.getAttribute('aria-hidden') === 'true' &&
                            icon.getAttribute('focusable') === 'false' &&
                            icon.childElementCount > 0)"""))
                    art=page.locator(".ri-picture img")
                    expect(art).to_be_visible()
                    page.wait_for_function("document.querySelector('.ri-picture img').naturalWidth > 0")
                    self.assertTrue(art.evaluate("(el) => el.currentSrc").endswith(("rose-studio-home-1080.webp", "rose-studio-home-560.webp")))
                    self.assertLessEqual(trial.bounding_box()["y"]+trial.bounding_box()["height"],844,(lang,width,"trial CTA below the first screen"))
                    self.assertGreaterEqual(trial.bounding_box()["height"],44,(lang,width,"trial target height"))
                    toggle=page.locator(".r-toggle")
                    home_link=page.locator(".r-nav a[aria-current=page]")
                    if width<=980:
                        expect(toggle).to_be_visible()
                        expect(page.locator(".r-account")).not_to_be_visible()
                        self.assertGreaterEqual(toggle.bounding_box()["height"],44)
                        before=page.locator(".atelier-hero").bounding_box()
                        toggle.focus()
                        page.keyboard.press("Enter")
                        expect(toggle).to_have_attribute("aria-expanded","true")
                        expect(home_link).to_be_focused()
                        self.assertEqual(page.locator(".atelier-hero").bounding_box(),before,(lang,width))
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                        page.keyboard.press("Tab")
                        expect(page.locator(".r-nav a[href^='/book']")).to_be_focused()
                        page.keyboard.press("Escape")
                        expect(toggle).to_be_focused()
                        expect(toggle).to_have_attribute("aria-expanded","false")
                        toggle.click()
                        page.mouse.click(1,180)
                        expect(toggle).to_have_attribute("aria-expanded","false")
                        toggle.click()
                    else:
                        expect(toggle).not_to_be_visible()
                        expect(home_link).to_be_visible()
                    shell=page.locator('.r-shell')
                    page.evaluate("window.scrollTo(0, 0)")
                    rectangle=shell.bounding_box()
                    page.locator("#meetNav").click()
                    expect(page).to_have_url(self.live_server_url+f"/{lang}/meet-masi/")
                    page.wait_for_load_state("load")
                    page.wait_for_function("getComputedStyle(document.body).marginTop === '0px'")
                    page.evaluate("window.scrollTo(0, 0)")
                    expect(page.locator("h1")).to_have_count(1)
                    expect(page.locator("#meetNav")).to_have_attribute("aria-current","page")
                    self.assertEqual(shell.bounding_box(),rectangle,(lang,width))
                    if width<=980:
                        expect(toggle).to_have_attribute("aria-expanded","false")
                        toggle.click()
                    self.assertGreaterEqual(page.locator(".r-account").bounding_box()["height"],44)
                    if os.environ.get("MASI_SCREENSHOTS") and width in (390,1440):
                        target=Path(os.environ["MASI_SCREENSHOTS"])
                        target.mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(target/f"home-{lang}-{width}.png"),full_page=True)
                    page.locator(".r-account").click()
                    expect(page.locator("#auth-email")).to_be_visible()
                    page.locator("#account [data-auth-mode=signup]").click()
                    expect(page.locator("#auth-name")).to_be_visible()
                    expect(page.locator("#loginNav,#signupNav")).to_have_count(0)
                    if width<=980:
                        expect(toggle).to_have_attribute("aria-expanded","false")
                        toggle.click()
                    for nav_id in ("homeNav","bookNav","meetNav","supportNav"):
                        expect(page.locator(f"header.ribbon[data-auth] #{nav_id}")).to_be_visible()
                    if width<=980:
                        toggle.click()
                    expect(page.locator("header.ribbon[data-auth] #lang")).to_be_visible()
                    page.reload()
                    expect(page.locator("#auth-name")).to_be_visible()
                    expect(page.locator("html")).to_have_attribute("dir","rtl" if lang in ("fa","ar") else "ltr")
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(lang,width,"signup"))
                    page.locator("#account [data-auth-mode=signin]").click()
                    expect(page.locator("#auth-name")).to_have_count(0)
                    page.go_back()
                    expect(page.locator("#auth-name")).to_be_visible()
                    page.locator("#account [data-auth-mode=signin]").click()
                    page.locator("#auth-email").focus()
                    page.keyboard.press("Tab")
                    expect(page.locator("#auth-password")).to_be_focused()
                    page.locator("#auth-password").fill("fixture-secret")
                    page.keyboard.press("Tab")
                    expect(page.locator(".password-row button")).to_be_focused()
                    page.keyboard.press("Space")
                    expect(page.locator("#auth-password")).to_have_attribute("type","text")
                    page.locator(".password-row button").click()
                    expect(page.locator("#auth-password")).to_have_attribute("type","password")
                    page.locator("#account form button[type=submit]").click()
                    expect(page.locator("#auth-email-error")).to_be_visible()
                    expect(page.locator("#account a[href*='mode=forgotpass']")).to_have_count(0)
                    page.goto(self.live_server_url+"/login?lang="+lang+"&next=book&mode=forgotpass")
                    expect(page.locator("#auth-email")).to_be_visible()
                    expect(page.locator("#auth-password")).to_have_count(0)
                    if os.environ.get("MASI_SCREENSHOTS") and width in (390,1440):
                        page.screenshot(path=str(target/f"reset-{lang}-{width}.png"),full_page=True)
                    page.locator("#lang").select_option("en" if lang!="en" else "fa")
                    expect(page).to_have_url(re.compile("mode=forgotpass"))
                    page.reload()
                    expect(page.locator("#auth-email")).to_be_visible()
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(lang,width,"reset"))
                    page.goto(self.live_server_url+"/login?lang="+lang+"&next=chat&mode=signin")
                    expect(page.locator("#auth-email")).to_be_visible()
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(lang,width,"signin"))
                    expect(page.locator("#account [data-auth-mode=signup]")).to_have_attribute("href",re.compile("next=chat"))
                    if width==320:
                        page.set_viewport_size({"width":320,"height":360})
                        page.locator("#account [data-auth-mode=signup]").click()
                        submit=page.locator("#account form button[type=submit]")
                        submit.focus()
                        expect(submit).to_be_focused()
                        submit.evaluate("(e) => e.scrollIntoView({block:'center',behavior:'instant'})")
                        bounds=submit.evaluate("(e) => {const r=e.getBoundingClientRect();return [r.top,r.bottom,innerHeight]}")
                        self.assertTrue(bounds[0]>=-1 and bounds[1]<=bounds[2]+1,(lang,width,bounds))
                        page.set_viewport_size({"width":width,"height":844})
                        page.locator("#account [data-auth-mode=signin]").click()
                    if os.environ.get("MASI_SCREENSHOTS") and width in (390,1440):
                        target=Path(os.environ["MASI_SCREENSHOTS"])
                        target.mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(target/f"signin-{lang}-{width}.png"),full_page=True)
                        page.locator("#account [data-auth-mode=signup]").click()
                        page.screenshot(path=str(target/f"signup-{lang}-{width}.png"),full_page=True)
            browser.close()
            self.assertEqual(errors,[])


    def test_rose_ribbon_guest_locale_and_signed_account_scope(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(viewport={"width":390,"height":844})
            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            for path in ("/?choose=1","/en/articles/","/login?lang=en&mode=signup","/book?lang=en","/chat?lang=en"):
                page.goto(self.live_server_url+path)
                expect(page.locator("header")).to_have_count(1)
                expect(page.locator("header.ribbon")).to_have_count(1)
            page.goto(self.live_server_url+"/en/")
            page.locator("#lang").select_option("ar")
            expect(page).to_have_url(self.live_server_url+"/ar/")
            page.wait_for_load_state("load")
            expect(page.locator("html")).to_have_attribute("dir","rtl")
            expect(page.locator("#lang")).to_have_value("ar")
            page.locator("#lang").select_option("en")
            expect(page).to_have_url(self.live_server_url+"/en/")
            page.locator(".r-toggle").click()
            page.locator(".r-account").click()
            expect(page.locator("header.ribbon[data-auth]")).to_have_count(1)
            page.locator("#auth-email").fill(self.a.email)
            page.locator("#auth-password").fill("test-password-123")
            page.locator("#account form button[type=submit]").click()
            expect(page).to_have_url(re.compile(r"/classes[?]lang=en$"))
            page.goto(self.live_server_url+"/en/")
            expect(page.locator("header.ribbon")).to_have_count(1)
            expect(page.locator(".r-account")).to_have_attribute("href","/classes?lang=en")
            page.locator(".r-toggle").click()
            page.locator(".r-account").click()
            expect(page).to_have_url(re.compile(r"/classes[?]lang=en"))
            expect(page.locator("#mine")).to_be_visible()
            self.assertEqual(errors,[])
            browser.close()

    def test_rose_index_owner_backup_cards_preserve_controls_and_download(self):
        from io import BytesIO
        from urllib.parse import urlsplit
        from . import backup_control
        owner=get_user_model().objects.create_superuser(username="rose-backup-owner",password="test-password-123")
        archive="masi-20261217T020000Z-abcdef.tar.gz.gpg"
        saved={"state":"remote_verified","archive_structure_verified":True,"export_ready":True,
               "archive":archive,"created_at":"2026-12-17T02:00:00Z","captured_at":"2026-12-17T02:00:00Z","sha256":"abcd"*16}
        report={"configured":True,"daily":False,"jobs":[saved],"last_restore":None,"last_verified":saved,"credential_ready":True}
        panel=self.live_server_url
        with override_settings(DATA_DIR=Path(self.temp.name),PANEL_HOST=urlsplit(panel).hostname), \
                patch.object(backup_control,"report",return_value=report), \
                patch.object(backup_control,"export_file",side_effect=lambda name:BytesIO(b"encrypted fixture")),sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(viewport={"width":390,"height":920},accept_downloads=True)
            page.route("https://**/*",lambda route:route.abort())
            page.goto(panel+"/login?lang=en")
            page.locator('#login input[name="email"]').fill(owner.username)
            page.locator('#login input[name="password"]').fill('test-password-123')
            page.locator('#login button').click()
            expect(page.locator('#panelHeader')).to_have_attribute('data-signed','1')
            screenshots=os.environ.get("MASI_SCREENSHOTS")
            for lang in ("fa","en"):
                page.goto(panel+"/backups/?lang="+lang)
                expect(page.locator("html")).to_have_attribute("dir","rtl" if lang=="fa" else "ltr")
                expect(page.locator(".rose-index-rail a[aria-current=page]")).to_have_attribute("href","/backups/?lang="+lang)
                expect(page.locator("#telegram-token")).to_have_attribute("type","password")
                expect(page.locator("#backup-panel-password")).to_have_attribute("type","password")
                expect(page.locator('#backup-recovery .backup-hash')).to_have_text("abcd"*16)
                for width in (320,390,1440):
                    page.set_viewport_size({"width":width,"height":920})
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    expect(page.locator('#backup-telegram')).to_be_visible()
                    expect(page.locator('#backup-recovery')).to_be_visible()
                    if screenshots and width in (390,1440):
                        target=Path(screenshots);target.mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(target/f"rose-owner-backup-{lang}-{width}.png"),full_page=True)
            expect(page.locator('button[value="test"]')).not_to_be_visible()
            page.get_by_text("Delivery controls",exact=True).click()
            expect(page.locator('button[value="test"]')).to_be_visible()
            expect(page.locator('button[value="daily-on"]')).to_be_visible()
            with page.expect_download() as downloaded:
                page.locator('#backup-recovery a[href^="/backups/download/"]').click()
            self.assertEqual(downloaded.value.suggested_filename,archive)
            with page.expect_response(lambda r:r.request.method=="POST" and "/backups/" in r.url) as manual:
                page.locator('button[value="manual"]').click()
            self.assertEqual(manual.value.status,302)
            browser.close()

    def test_owner_bsc_draft_responsive_and_separate_from_checkout(self):
        from urllib.parse import urlsplit
        owner=get_user_model().objects.create_superuser(username="draft-owner",email="draft@example.test",password="test-password-123")
        panel=self.live_server_url
        with override_settings(DATA_DIR=Path(self.temp.name),PANEL_HOST=urlsplit(panel).hostname), sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page=browser.new_page(viewport={"width":390,"height":844})
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            page.goto(panel+"/login?lang=en")
            page.locator('#login input[name="email"]').fill(owner.username)
            page.locator('#login input[name="password"]').fill('test-password-123')
            page.locator('#login button').click()
            expect(page.locator('#panelHeader')).to_have_attribute('data-signed','1')
            page.locator('#panelMenu').click()
            page.locator('[data-r-route="payments"]').click()
            expect(page.locator('#poolState')).to_contain_text('disabled')
            expect(page.locator('#liveReplenish')).not_to_be_visible()
            field=page.locator('#poolAdd textarea')
            address="0x"+"ab"*20
            field.fill(address+"\n0x"+"AB"*20)
            page.locator('#poolAdd button').click()
            expect(page.locator('#draftNotice')).to_contain_text('duplicate')
            field.fill(address)
            page.locator('#poolAdd button').click()
            expect(page.locator('#draftNotice')).to_contain_text('Checkout settings are unchanged.')
            expect(page.locator('#poolState')).to_contain_text('disabled')
            expect(page.locator('#poolSwitch input')).not_to_be_checked()
            page.reload()
            expect(field).to_have_value(address)
            for lang in ('en','fa'):
                page.locator('#panelLang').select_option(lang)
                expect(page.locator('html')).to_have_attribute('lang',lang)
                for width in (320,390,1440):
                    page.set_viewport_size({"width":width,"height":844})
                    expect(field).to_be_visible()
                    expect(field).to_have_attribute('dir','ltr')
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    screenshots=os.environ.get("MASI_SCREENSHOTS")
                    if screenshots and width in (390,1440):
                        target=Path(screenshots);target.mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(target/f"rose-owner-crypto-{lang}-{width}.png"),full_page=True)
            from . import bsc_pool, web
            s=web.schedule()
            with patch.dict("os.environ",{"MASI_BSC_RPC_URL":"https://fixture.invalid"}):
                bsc_pool.configure(s,owner.pk,{'operation':'add','addresses':['0x'+'45'*20],'revision':0,'enabled':False})
                with s.write() as db: db.execute("INSERT INTO bsc_monitor_health VALUES(1,?,100,100,'ok','')",(int(s._now(None)),))
                bsc_pool.configure(s,owner.pk,{'operation':'switch','addresses':[],'revision':1,'enabled':True})
                page.locator('#panelLang').select_option('en')
                page.reload()
                live=page.locator('#liveReplenish')
                expect(live).to_be_visible()
                live.locator('summary').click()
                live.locator('textarea').fill('0x'+'67'*20)
                page.once('dialog',lambda dialog: dialog.accept())
                live.locator('button').click()
                expect(page.locator('#poolCount')).to_contain_text('Free: 2')
                expect(field).to_have_value(address)
                self.assertEqual(len(bsc_pool.owner_status(s)['addresses']),2)
            self.assertEqual(errors,[])
            browser.close()

    def test_panel_navigation_without_storage_for_both_roles(self):
        from urllib.parse import urlsplit
        panel = self.live_server_url
        teacher = get_user_model().objects.create_user("header-teacher", password="test-password-123", is_staff=True)
        owner = get_user_model().objects.create_superuser("header-owner", "owner@example.test", "test-password-123")
        routes = ["/", "/chat", "/packages/manage", "/articles/manage"]
        restricted = ["/settings/email/", "/teacher/support/", "/payments/crypto", "/backups/"]
        with override_settings(DATA_DIR=Path(self.temp.name), PANEL_HOST=urlsplit(panel).hostname), sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            for user in (teacher, owner):
                page = browser.new_page(viewport={"width": 320, "height": 420})
                page.route("https://**/*", lambda r: r.abort())
                page.add_init_script("""Object.defineProperty(window,'localStorage',{
                    get(){throw new DOMException('Blocked','SecurityError')}
                })""")
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(panel + "/login?lang=en")
                page.locator("#login [name=email]").fill(user.username)
                page.locator("#login [name=password]").fill("test-password-123")
                page.locator("#login button").click()
                expect(page.locator("#panelHeader")).to_have_attribute("data-signed", "1")
                menu = page.locator("#panelMenu")
                paths = routes + (restricted if user.is_superuser else [])
                for lang in ("en", "fa"):
                    expect(page.locator("#priceFields")).to_be_enabled()
                    page.locator("#panelLang").select_option(lang)
                    expect(page.locator("html")).to_have_attribute("lang", lang)
                    expect(page.locator("#panelHome")).to_have_text("Dashboard" if lang=="en" else "داشبورد")
                    for width in (320, 390, 1024, 1181, 1440):
                        page.set_viewport_size({"width": width, "height": 420})
                        page.evaluate("document.fonts.ready.then(()=>true)")
                        locator = page.locator("header .r-brand")
                        self.assertTrue(locator.evaluate("""brand=>{
                            const name=brand.querySelector('strong').getBoundingClientRect();
                            const tools=document.querySelector('.r-tools').getBoundingClientRect();
                            return brand.scrollWidth<=brand.clientWidth+1 &&
                                (name.right<=tools.left || name.left>=tools.right)
                        }"""), (lang, width))
                        if width <= 1180:
                            menu.press("Enter")
                            expect(page.locator("#panelHome")).to_be_focused()
                            page.locator("#logout").focus()
                            page.keyboard.press("Escape")
                            expect(menu).to_be_focused()
                            menu.press("Enter")
                            expect(page.locator("#panelHome")).to_be_in_viewport()
                            page.keyboard.press("Escape")
                    for selector in ("#nav a", ".rose-index-rail a"):
                        self.assertEqual(page.locator(selector).evaluate_all(
                            "links=>links.map(a=>a.getAttribute('href'))"), [path + "?lang=" + lang for path in paths])
                    page.set_viewport_size({"width": 320, "height": 530})
                    menu.click()
                    with page.expect_navigation() as navigation:
                        page.locator("#nav a").last.click()
                    response = navigation.value
                    self.assertEqual(response.status, 200)
                    self.assertIn("no-store", response.headers["cache-control"])
                    direction = "rtl" if lang == "fa" else "ltr"
                    self.assertIn(f'<html lang="{lang}" dir="{direction}">', response.text())
                    expect(page).to_have_url(panel + paths[-1] + "?lang=" + lang)
                    expect(page.locator("html")).to_have_attribute("dir", direction)
                    active = page.locator(".rose-index-rail a[aria-current=page]")
                    expect(active).to_be_in_viewport(ratio=0.95)
                    self.assertLess(page.locator(".rose-index-rail").bounding_box()["height"], 100)
                    page.locator("#brandNav").click()
                    expect(page.locator("#dashboardArea")).to_be_visible()
                    expect(page.locator("html")).to_have_attribute("lang", lang)
                menu.click()
                page.locator("#logout").click()
                expect(page).to_have_url(panel + "/login?lang=fa")
                self.assertEqual(errors, [])
                page.close()
            browser.close()

    def test_panel_logout_confirms_before_ending_draft_session(self):
        from urllib.parse import urlsplit
        panel = self.live_server_url
        staff = get_user_model().objects.create_user("draft-teacher", password="test-password-123", is_staff=True)
        with override_settings(PANEL_HOST=urlsplit(panel).hostname), sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = browser.new_page(viewport={"width": 1440, "height": 880})
            page.route("https://**/*", lambda r: r.abort())
            page.goto(panel + "/login?lang=en")
            page.locator("#login [name=email]").fill(staff.username)
            page.locator("#login [name=password]").fill("test-password-123")
            page.locator("#login button").click()
            expect(page.locator("#dashboardArea")).to_be_visible()
            expect(page.locator("#priceFields")).to_be_enabled()
            expect(page.locator("#calendar [data-day]").first).to_be_attached()
            date = page.locator(f'#calendar [data-day="{self.day.isoformat()}"]')
            if not date.count():
                page.locator("#next").click()
            expect(date).to_be_enabled()
            date.click()
            cell = page.locator('#slots [data-index="22"]')
            expect(cell).to_have_attribute("data-state", "open")
            cell.click()
            save = page.locator("#saveSlots")
            expect(save).to_be_enabled()
            posts, dialogs = [], []
            page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
            def answer(dialog):
                dialogs.append(dialog.type)
                if len(dialogs) == 1:
                    dialog.dismiss()
                else:
                    dialog.accept()
            page.on("dialog", answer)
            logout = page.locator("#logout")
            logout.click()
            self.assertEqual(dialogs, ["confirm"])
            self.assertEqual(posts, [])
            expect(save).to_be_enabled()
            page.route("**/api/logout", lambda r: r.fulfill(status=503, json={}), times=1)
            logout.click()
            expect(logout).to_be_enabled()
            expect(save).to_be_enabled()
            logout.click()
            expect(page).to_have_url(panel + "/login?lang=en")
            self.assertEqual(dialogs, ["confirm", "confirm", "alert", "confirm"])
            self.assertEqual(posts, [panel + "/api/logout"] * 2)
            expect(page.locator("#dashboardArea")).to_be_hidden()
            browser.close()

    def test_global_ribbon_owner_menu_and_manual_availability(self):
        from urllib.parse import urlsplit
        owner=get_user_model().objects.create_superuser(username="ribbon-owner",email="ribbon-owner@example.test",password="test-password-123")
        panel=self.live_server_url
        with override_settings(DATA_DIR=Path(self.temp.name),PANEL_HOST=urlsplit(panel).hostname), sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None,args=["--no-proxy-server"])
            page=browser.new_page(viewport={"width":390,"height":844})
            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(panel+"/login?lang=en")
            expect(page.locator("header.ribbon")).to_have_count(1)
            expect(page.locator("#panelMenu,#logout")).to_have_count(0)
            page.locator('#login input[name="email"]').fill(owner.username)
            page.locator('#login input[name="password"]').fill('test-password-123')
            page.locator('#login button').click()
            expect(page.locator('#panelHeader')).to_have_attribute('data-signed','1')
            expect(page.locator('#priceFields')).to_be_enabled()
            page.wait_for_function("typeof bookingBusy !== 'undefined' && !bookingBusy && !priceBusy && slotState !== 'loading'")
            for lang in ('en','fa'):
                page.locator('#panelLang').select_option(lang)
                expect(page.locator('html')).to_have_attribute('lang',lang)
                expect(page.locator('#day')).to_contain_text("-")
                expect(page.locator('#dayAlt')).to_contain_text("شمسی:" if lang=="fa" else "Solar Hijri:")
                page.evaluate('document.fonts.ready.then(() => true)')
                for width in (320,390,768,1024,1440):
                    page.set_viewport_size({'width':width,'height':844})
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(lang,width))
                    if width<=1180:
                        before=page.locator('#dashboardArea').bounding_box()
                        toggle=page.locator('#panelMenu')
                        toggle.focus()
                        page.keyboard.press('Enter')
                        expect(page.locator('#panelHome')).to_be_focused()
                        self.assertEqual(page.locator('#dashboardArea').bounding_box(),before)
                        page.keyboard.press('Escape')
                        expect(toggle).to_be_focused()
                        expect(toggle).to_have_attribute('aria-expanded','false')
                    else:
                        expect(page.locator('#logout')).to_be_visible()
            page.locator('#panelLang').select_option('en')
            selected=page.locator('#calendar [data-day="'+self.day.isoformat()+'"]')
            if not selected.count():page.locator('#next').click()
            selected.click()
            cell=page.locator('#slots button[data-index="22"]')
            expect(cell).to_have_attribute('data-state','open')
            posts=[]
            page.on('request',lambda r:posts.append(r.url) if r.method=='POST' and '/api/teacher/window' in r.url else None)
            cell.focus()
            cell.press('Space')
            expect(cell).to_be_focused()
            expect(cell).to_have_attribute('data-state','closed')
            self.assertEqual(posts,[])
            with page.expect_response(lambda r:r.request.method=='POST' and '/api/teacher/window' in r.url) as saved:
                page.locator('#saveSlots').click()
            self.assertEqual(saved.value.status,200)
            expect(page.locator('#saveSlots')).to_be_disabled()
            self.assertEqual(len(posts),1)
            panel_routes=('/', '/chat', '/packages/manage', '/articles/manage', '/settings/email/', '/teacher/support/', '/payments/crypto', '/backups/')
            for path,heading,rose in (
                ('/','#priceFields',True),('/chat','#student',True),
                ('/articles/manage','#publicContactFields',True),('/packages/manage','#priceFields',True),
                ('/payments/crypto','#poolAdd',False),('/settings/email/','#sender-email',True),
                ('/backups/','main',False),
            ):
                for lang in ('fa','en'):
                    for width in ((320,390,480,481,768,1440) if rose else (320,390,1440)):
                        page.set_viewport_size({'width':width,'height':844})
                        response=page.goto(panel+path+'?lang='+lang)
                        self.assertEqual(response.status,200,path)
                        expect(page.locator('header.ribbon')).to_have_count(1)
                        expect(page.locator('.panel-page .panel-heading h1')).to_have_count(1)
                        expect(page.locator('.panel-page .panel-heading h1')).not_to_be_empty()
                        expect(page.locator(heading).first).to_be_visible()
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(path,lang,width))
                        if rose:
                            card=page.locator('.rose-index-panel .rose-index-content .card').first
                            expect(card).to_have_css('border-radius','18px' if width<=480 else '24px')
                            rail=page.locator('.rose-index-panel .rose-index-rail')
                            expect(rail).to_be_visible()
                            expect(rail).to_have_attribute('aria-label','بخش‌های پنل' if lang=='fa' else 'Panel sections')
                            expect(rail.locator('[aria-current="page"]')).to_have_attribute('href',path+'?lang='+lang)
                            self.assertEqual(rail.locator('a').evaluate_all("(links) => links.map(a => a.getAttribute('href'))"),[route+"?lang="+lang for route in panel_routes])
                            self.assertTrue(rail.locator('a').evaluate_all("(links) => links.every(a => a.getBoundingClientRect().height >= 43.5)"),(path,lang,width))
                        else:
                            expect(page.locator('.panel-page .card').first).to_have_css('border-radius','16px' if width<=480 else '20px')
                        expect(page.locator('html')).to_have_attribute('dir','rtl' if lang=='fa' else 'ltr')
                        self.assertTrue(page.evaluate("""[...document.querySelectorAll('.panel-page button,.ribbon button')]
                            .filter(e=>e.getClientRects().length&&!e.closest('[hidden]')).every(e=>e.getBoundingClientRect().height>=43.5)"""),(path,lang,width))
            for lang in ('fa','en'):
                page.set_viewport_size({'width':320,'height':650})
                page.goto(panel+'/packages/manage?lang='+lang)
                toggle=page.locator('#panelMenu')
                expect(toggle).to_be_enabled()
                self.assertTrue(page.evaluate("""
                    () => {
                        const brand = document.querySelector('#brandNav');
                        const tools = document.querySelector('#panelHeader .r-tools');
                        const b = brand.getBoundingClientRect(), t = tools.getBoundingClientRect();
                        return brand.scrollWidth <= brand.clientWidth + 1
                            && (b.right <= t.left + 1 || t.right <= b.left + 1);
                    }
                """),lang)
                toggle.focus()
                page.set_viewport_size({'width':1440,'height':844})
                current=page.locator('#nav a[aria-current="page"]')
                expect(current).to_have_attribute('href','/packages/manage?lang='+lang)
                expect(current).to_be_focused()
                page.set_viewport_size({'width':320,'height':650})
                expect(toggle).to_be_focused()
            page.set_viewport_size({'width':1440,'height':844})
            page.locator('#logout').click()
            expect(page).to_have_url(re.compile('/login[?]lang=en'))
            self.assertEqual(errors,[])
            browser.close()

    def test_soft_key_art_fixed_across_auth_modes(self):
        import json
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            for lang in ('en', 'fa', 'zh', 'tr', 'ru', 'uk', 'ar'):
                for width in ((320, 390, 1440) if lang in ('en', 'fa') else (390,)):
                    page = browser.new_page(viewport={'width': width, 'height': 844})
                    page_errors = []
                    page.on('pageerror', lambda error: page_errors.append(str(error)))
                    page.route('https://fonts.googleapis.com/**', lambda route: route.abort())
                    page.route('https://fonts.gstatic.com/**', lambda route: route.abort())
                    page.goto(self.live_server_url + '/login?lang=' + lang)
                    def art():
                        return page.locator('.auth-visual').evaluate("""art => {
                           const img=art.querySelector('img'), b=art.getBoundingClientRect();
                           return [b.x+scrollX,b.y+scrollY,b.width,b.height,getComputedStyle(img).objectFit,
                            getComputedStyle(img).objectPosition,img.getAttribute('src'),art.textContent];
                        }""")
                    initial = art()
                    def same(stage, expected=initial):
                        self.assertEqual(art(), expected, (lang, width, stage))
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                        if lang == 'en' and os.environ.get('MASI_SCREENSHOTS') and width in (390, 1440):
                            folder = Path(os.environ['MASI_SCREENSHOTS'])
                            folder.mkdir(parents=True, exist_ok=True)
                            page.screenshot(path=str(folder / f'after-{width}-{stage}.png'))
                    same('signin')
                    shell_box=page.locator('.auth-atelier').bounding_box()
                    header_height=page.locator('header.ribbon[data-auth]').bounding_box()['height']
                    self.assertLessEqual(abs((shell_box['y']-header_height)-(844-shell_box['y']-shell_box['height'])),6)
                    page.locator('#account [data-auth-mode="signup"]').click()
                    expect(page.locator('#auth-name')).to_be_visible()
                    expect(page.locator('#pageTitle')).to_be_focused()
                    same('signup')
                    page.locator('#account [data-auth-mode="verifycode"]').click()
                    expect(page.locator('#auth-token')).to_be_visible()
                    expect(page.locator('#auth-token')).to_have_attribute('inputmode','numeric')
                    expect(page.locator('#auth-intro')).to_be_hidden()
                    expect(page.locator('#auth-intro')).to_be_empty()
                    expect(page.locator('.auth-spam')).to_be_visible()
                    expect(page.locator('#account .auth-resend svg')).to_have_count(1)
                    if width<=700:
                        verify_art = art()
                        self.assertEqual(verify_art[3], 66)
                        self.assertEqual(verify_art[2], initial[2])
                        self.assertEqual(verify_art[4:7], initial[4:7])
                        expect(page.locator(".ms-help-launch")).to_be_hidden()
                        expect(page.locator("#auth-verify-help")).to_be_visible()
                        expect(page.locator("#auth-verify-help")).to_have_attribute("href",f"/{lang}/support/")
                        expect(page.locator("#auth-resend")).to_be_visible()
                    else:
                        verify_art = initial
                        expect(page.locator(".ms-help-launch")).to_be_visible()
                        expect(page.locator("#auth-verify-help")).to_be_hidden()
                    same('verifycode',verify_art)
                    page.locator('#notice').evaluate("(el) => {el.dataset.tone='warning';el.querySelector('#auth-notice-info').textContent = 'Tall validation notice. '.repeat(130)}")
                    same('tall-notice',verify_art)
                    page.locator('#account [data-auth-mode="signup"]').click()
                    page.locator('#account [data-auth-mode="signin"]').click()
                    expect(page.locator('#account [data-auth-mode="forgotpass"]')).to_have_count(0)
                    page.goto(self.live_server_url+"/login?lang="+lang+"&next=book&mode=forgotpass")
                    expect(page.locator('#auth-token')).to_have_count(0)
                    same('forgotpass')
                    page.locator('#account [data-auth-mode="resetcode"]').click()
                    expect(page.locator('#auth-token')).to_be_visible()
                    same('resetcode')
                    expect(page.locator('#auth-intro')).to_be_visible()
                    self.assertEqual(page_errors,[])
                    print(f'SOFT_KEY_ART {lang} {width} {json.dumps(initial[:7], ensure_ascii=False)}')
                    page.close()
            browser.close()

    def test_auth_resend_countdown_and_top_notice(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = browser.new_page(viewport={'width':390,'height':844})
            page.route('https://fonts.googleapis.com/**', lambda route: route.abort())
            page.route('https://fonts.gstatic.com/**', lambda route: route.abort())
            calls = []
            def resend(route):
                calls.append(route.request.method)
                route.fulfill(status=429 if len(calls)==1 else 202,json={'error':'try_again_later'} if len(calls)==1 else {'status':'check_email'})
            page.route('**/api/resend',resend)
            errors=[]
            page.on('pageerror',lambda error: errors.append(str(error)))
            page.clock.install()
            page.goto(self.live_server_url+'/login?lang=en&mode=verifycode')
            picture=page.locator('.auth-visual').bounding_box()
            page.locator('#auth-email').fill('browser@example.test')
            page.locator('#auth-resend').click()
            expect(page.locator('#auth-notice-error')).to_have_text('Too many code requests. Wait a minute before requesting a new code.')
            self.assertLess(page.locator('#notice').bounding_box()['y'],page.locator('#auth-email').bounding_box()['y'])
            self.assertEqual(page.locator('.auth-visual').bounding_box(),picture)
            expect(page.locator('#auth-resend')).to_be_disabled()
            expect(page.locator('#auth-resend-time')).to_have_text(re.compile(r'^(59|60)$'))
            self.assertEqual(page.evaluate("Object.entries(sessionStorage).filter(([k])=>k.includes('resend')).map(([k,v])=>[k,/^[0-9]+$/.test(v)])"),[['masi-resend-until',True]])
            page.locator('#lang').select_option('fa')
            expect(page.locator('#auth-resend')).to_be_disabled()
            page.reload()
            expect(page.locator('#auth-resend')).to_be_disabled()
            page.clock.fast_forward(59000)
            expect(page.locator('#auth-resend-time')).to_have_text(re.compile(r'^[12]$'))
            page.clock.fast_forward(1500)
            expect(page.locator('#auth-resend')).to_be_enabled()
            expect(page.locator('#auth-resend-time')).to_be_hidden()
            page.locator('#auth-email').fill('browser@example.test')
            page.locator('#auth-resend').click()
            expect(page.locator('#auth-resend')).to_be_disabled()
            expect(page.locator('#auth-resend-time')).to_have_text(re.compile(r'^(59|60)$'))
            expect(page.locator('#auth-notice-error')).to_be_empty()
            self.assertEqual(calls,['POST','POST'])
            page.set_viewport_size({'width':320,'height':360})
            submit=page.locator('#account button[type=submit]')
            submit.focus()
            expect(submit).to_be_focused()
            submit.evaluate("(e) => e.scrollIntoView({block:'center',behavior:'instant'})")
            self.assertTrue(submit.evaluate("(e) => {const r=e.getBoundingClientRect();return r.top>=-1&&r.bottom<=innerHeight+1}"))
            self.assertEqual(errors,[])
            browser.close()

    def test_teacher_panel_responsive_shared_shell(self):
        """Actual Django pages, native sign-in and existing browser suite; no new lab."""
        import os
        from urllib.parse import urlsplit
        owner=get_user_model().objects.create_superuser(username="panel_layout_teacher",email="panel-layout@example.test",password="test-password-123")
        port=urlsplit(self.live_server_url).port
        panel=f"http://panel.masienglish.ir:{port}"
        with self.s.write() as db:
            db.execute("INSERT INTO bookings(student,start,duration,cancelled) VALUES(?,?,?,0)",(str(self.a.pk),int(self.start.timestamp()),25))
        # Chromium's native tab zoom, not CSS zoom or pinch scaling.
        import json
        extension=Path(self.temp.name)/"zoom-extension"
        extension.mkdir()
        (extension/"manifest.json").write_text(json.dumps({"manifest_version":3,"name":"Fixture native zoom","version":"1.0","permissions":["tabs"],"host_permissions":["<all_urls>"],"background":{"service_worker":"worker.js"}}))
        (extension/"worker.js").write_text("chrome.runtime.onInstalled.addListener(()=>{});")
        with sync_playwright() as pw:
            ctx=pw.chromium.launch_persistent_context(str(Path(self.temp.name)/"zoom-profile"),channel="chromium",headless=True,viewport={"width":390,"height":844},timezone_id="Asia/Tehran",args=["--no-proxy-server","--host-resolver-rules=MAP panel.masienglish.ir 127.0.0.1, MAP masienglish.ir 127.0.0.1","--disable-extensions-except="+str(extension),"--load-extension="+str(extension)])
            worker=ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
            page=ctx.pages[0] if ctx.pages else ctx.new_page()
            def native_zoom(value):
                actual=worker.evaluate("""async ({url,value})=>{const tabs=await chrome.tabs.query({});const tab=tabs.find(t=>t.url===url);if(!tab)throw Error('tab not found');await chrome.tabs.setZoomSettings(tab.id,{mode:'automatic',scope:'per-tab'});await chrome.tabs.setZoom(tab.id,value);return await chrome.tabs.getZoom(tab.id)}""",{"url":page.url,"value":value})
                self.assertAlmostEqual(actual,value,places=2)
                if value==2:
                    page.wait_for_function('innerWidth <= 750')
                else:
                    page.wait_for_function('innerWidth >= 1400')

            page.route("https://fonts.googleapis.com/**",lambda r:r.abort())
            page.route("https://fonts.gstatic.com/**",lambda r:r.abort())
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            def check(label,lang,width):
                expect(page.locator("html")).to_have_attribute("lang",lang)
                expect(page.locator("html")).to_have_attribute("dir","rtl" if lang=="fa" else "ltr")
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(label,lang,width))
                self.assertTrue(page.evaluate("""Array.from(document.querySelectorAll('button, .ribbon nav a, .panel-jump a, #panelLang')).filter(e=>e.getClientRects().length&&!e.closest('[hidden]')).every(e=>e.getBoundingClientRect().height>=43.5)"""),(label,lang,width,"touch"))
                if os.environ.get("MASI_SCREENSHOTS"):
                    target=Path(os.environ["MASI_SCREENSHOTS"])
                    target.mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(target/f"panel-{label}-{lang}-{width}.png"),full_page=True)
            for lang in ("fa","en"):
                for width in (320,390,768,1024,1440):
                    page.set_viewport_size({"width":width,"height":844})
                    page.goto(panel+"/login?lang="+lang)
                    expect(page.locator("#login")).to_have_attribute("method","post")
                    expect(page.locator("#login input[name=csrfmiddlewaretoken]")).to_have_count(1)
                    expect(page.locator("#login")).to_be_visible()
                    check("login",lang,width)
                    if width==1440:
                        native_zoom(2)
                        check("login-native-zoom-200",lang,width)
                        native_zoom(1)
            page.locator('#login input[name="email"]').fill(owner.username)
            page.locator('#login input[name="password"]').fill("test-password-123")
            page.locator('#login button').click()
            expect(page.locator("#panelHeader")).to_have_attribute("data-signed","1")
            expect(page.locator("#dashboardArea")).to_be_visible()
            expect(page.locator("#priceFields")).to_be_enabled(timeout=15000)
            self.assertEqual(page.evaluate("async () => (await fetch('/api/teacher/bookings')).status"),200)
            expect(page.locator(".booking-row")).to_have_count(1,timeout=15000)
            # Exercise long strings and a real booking row rather than an empty shell.
            self.a.first_name="LongStudentName"*9
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(self.a.save,update_fields=["first_name"]).result()
            page.locator("#refreshBookings").click()
            expect(page.locator('[data-value="student"]')).to_have_text(self.a.first_name)
            # Toggle a free future cell; verify no POST, no DOM replacement and focus stays.
            selected=page.locator('#calendar [data-day="'+self.day.isoformat()+'"]')
            if not selected.count():
                page.locator("#next").click()
            selected.click()
            cell=page.locator('#slots button[data-index="22"]')
            expect(cell).to_have_attribute("data-state","open")
            posts=[]
            page.on("request",lambda r:posts.append(r.url) if r.method=="POST" and "/api/teacher/window" in r.url else None)
            cell.evaluate("(e)=>{e.dataset.fixtureIdentity='same-node'}")
            cell.focus()
            cell.press("Space")
            expect(cell).to_have_attribute("data-state","closed")
            expect(cell).to_have_attribute("data-fixture-identity","same-node")
            expect(cell).to_be_focused()
            self.assertEqual(posts,[])
            expect(page.locator("#saveSlots")).to_be_enabled()
            page.locator("#discardSlots").click()
            expect(cell).to_have_attribute("data-state","open")
            expect(page.locator("#saveSlots")).to_be_disabled()
            cell.click()
            with page.expect_response(lambda r:r.request.method=="POST" and "/api/teacher/window" in r.url) as saved:
                page.locator("#saveSlots").click()
            self.assertEqual(saved.value.status,200)
            expect(page.locator("#saveSlots")).to_be_disabled()
            self.assertEqual(len(posts),1)
            expect(cell).to_have_attribute("data-state","closed")

            for label,path,ready in (("dashboard","/","#priceFields"),("messages","/chat","#student"),("content","/articles/manage","#publicContactFields"),("backups","/backups/","main"),("package-settings","/packages/manage","#priceFields")):
                for lang in ("fa","en"):
                    for width in (320,390,768,1024,1440):
                        page.set_viewport_size({"width":width,"height":844})
                        if label=="dashboard":
                            with page.expect_response(lambda r:r.url==panel+"/api/teacher/bookings" and r.request.method=="GET") as booking_response:
                                page.goto(panel+path+"?lang="+lang)
                            self.assertEqual(booking_response.value.status,200,(label,lang,width))
                            self.assertEqual(len(booking_response.value.json()["bookings"]),1,(label,lang,width))
                        else:
                            page.goto(panel+path+"?lang="+lang)
                        expect(page.locator(ready)).to_be_visible()
                        if label=="dashboard":
                            expect(page.locator("#priceFields")).to_be_enabled()
                            expect(page.locator('#priceForm input')).to_have_count(2)
                            expect(page.locator('#priceForm')).to_contain_text('USD')
                            expect(page.locator(".booking-row")).to_have_count(1)
                            expect(page.locator("#slots .slot").first).to_be_visible()
                            page.locator("#amount25").fill("99")
                            page.locator(".booking-link input").fill("https://example.test/unsaved")
                            original=page.locator("#day").inner_text()
                            page.locator("#panelLang").select_option("en" if lang=="fa" else "fa")
                            expect(page.locator("#amount25")).to_have_value("99")
                            expect(page.locator(".booking-link input")).to_have_value("https://example.test/unsaved")
                            expect(page.locator("#day")).to_have_text(original)
                            page.locator("#panelLang").select_option(lang)
                        elif label=="content":
                            expect(page.locator("#publicContactFields")).to_be_enabled()
                        elif label=="package-settings":
                            expect(page.locator("#priceFields")).to_be_enabled()
                            expect(page.locator('#pricesForm input')).to_have_count(10)
                        check(label,lang,width)
                        if width==1440:
                            native_zoom(2)
                            check(label+"-native-zoom-200",lang,width)
                            native_zoom(1)
            ctx.close()
            self.assertEqual(errors,[])

    def test_rose_index_trial_duration_label_in_all_languages(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get('MASI_BROWSER_EXECUTABLE') or None)
            for lang in ('en', 'fa', 'zh', 'tr', 'ru', 'uk', 'ar'):
                with browser.new_context(viewport={'width': 390, 'height': 850}) as ctx:
                    page = ctx.new_page()
                    page.route('https://fonts.googleapis.com/**', lambda r: r.abort())
                    page.goto(self.live_server_url + '/book?trial=1&lang=' + lang)
                    expect(page.locator('#subtitle')).to_contain_text('20')
                    expect(page.locator('#planSelected')).to_be_empty()
                    expect(page.locator('#bookingSteps li:nth-child(1)')).to_have_attribute('aria-current', 'step')
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
            browser.close()

    def test_crypto_issues_without_dialog_and_upload_is_not_payment(self):
        from io import BytesIO
        from PIL import Image
        from . import crypto, crypto_chain as chain, orders
        contract,decimals=chain.TOKENS['tron']
        with patch.object(chain,'decimals',return_value=decimals):
            crypto.configure(self.s,1,dict(network='tron',enabled=True,
                destination=chain.from_raw('tron',bytes([4])*20),contract=contract,revision=0))
        order=orders.create(self.s,str(self.a.pk),'receipt-browser',
           [{'start':self.start.isoformat(),'duration':25,'price_revision':1}],'Asia/Tehran','en')
        pk=order['id']
        picture=BytesIO();Image.new('RGB',(16,16),(143,79,99)).save(picture,'PNG')
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get('MASI_BROWSER_EXECUTABLE') or None)
            page=browser.new_page(viewport={'width':390,'height':844})
            dialogs=[]
            page.on('dialog',lambda dialog:(dialogs.append(dialog.message),dialog.dismiss()))
            page.goto(self.live_server_url+'/book?lang=en')
            self.sign_in_student(page,self.a.email)
            page.goto(self.live_server_url+'/crypto?order='+pk+'&lang=en')
            with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/crypto')) as invoice:
                page.locator('.crypto-network-option[data-network=tron]').click()
            self.assertEqual(invoice.value.status,200)
            self.assertEqual(dialogs,[])
            expect(page.locator('.crypto-amount-copy button')).to_have_count(1)
            expect(page.get_by_role('button',name='Copy USD total')).to_have_count(0)
            expect(page.locator('.crypto-destination button')).to_have_count(1)
            section=page.locator('.crypto-receipt-upload')
            section.locator('input').set_input_files({'name':'test.png','mimeType':'image/png','buffer':picture.getvalue()})
            with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/receipt')) as upload:
                section.get_by_role('button',name='Upload payment receipt').click()
            self.assertEqual(upload.value.status,200)
            expect(section.get_by_role('link',name='Download uploaded receipt')).to_be_visible()
            expect(page.locator('#cryptoState')).to_contain_text('Payment status has not changed')
            page.reload()
            expect(section.get_by_role('link',name='Download uploaded receipt')).to_be_visible()
            self.assertEqual(orders.get(self.s,str(self.a.pk),pk)['payment_state'],'pending')
            self.assertEqual(self.s.mine(str(self.a.pk)),[])
            browser.close()

    def test_rose_index_progress_and_read_only_crypto_status(self):
        import time as clock
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get('MASI_BROWSER_EXECUTABLE') or None)
            for lang, width in (('en', 1440), ('fa', 320), ('ar', 390)):
                with browser.new_context(viewport={'width': width, 'height': 850}, timezone_id='Asia/Tehran') as ctx:
                    page = ctx.new_page()
                    page.route('https://fonts.googleapis.com/**', lambda r: r.abort())
                    page.goto(self.live_server_url + '/book?lang=' + lang)
                    expect(page.locator('#bookingSteps li:nth-child(1)')).to_have_attribute('aria-current', 'step')
                    page.locator('#planCards .plan-choice button').first.click()
                    expect(page.locator('#bookingSteps li:nth-child(2)')).to_have_attribute('aria-current', 'step')
                    expect(page.locator('#bookingIndexReview')).to_be_hidden()
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                    page.goto(self.live_server_url + '/login?lang=en')
                    page.locator('#auth-email').fill(self.a.email)
                    page.locator('#auth-password').fill('test-password-123')
                    page.locator('#account form button[type=submit]').click()
                    expect(page).not_to_have_url(re.compile('/login'))
                    expiry = int(clock.time()) + 3600
                    order = {'order': {'id': 'read-only-fixture', 'state': 'held', 'payment_state': '',
                                       'total': '125.00', 'expires': expiry, 'package': {'count': 10, 'duration': 25}},
                             'invoice': None, 'checks': [], 'rail': None}
                    fixture = {'orders': [order], 'networks': [], 'bsc_status': 'disabled'}
                    page.route('**/api/crypto', lambda r: r.fulfill(json=fixture))
                    page.goto(self.live_server_url + '/crypto?lang=' + lang)
                    expect(page.locator('#invoiceTracking')).to_be_visible()
                    expect(page.locator('#liveOrderStatus')).not_to_be_empty()
                    expect(page.locator('#invoice button')).to_have_count(0)
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
            browser.close()

    def test_rose_atelier_package_and_calendar_layout(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get('MASI_BROWSER_EXECUTABLE') or None)
            for lang in ('en','fa','ar','zh'):
                for width in (320,390,1440):
                    page=browser.new_page(viewport={'width':width,'height':844},timezone_id='Asia/Tehran')
                    page.route('https://fonts.googleapis.com/**',lambda r:r.abort())
                    page.goto(self.live_server_url+f'/book?lang={lang}')
                    expect(page.locator('#planCards .plan-choice')).to_have_count(5)
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(lang,width,'packages'))
                    page.locator('#planCards .plan-choice button').first.click()
                    expect(page.locator('.atelier-calendar .atelier-zone')).to_be_visible()
                    expect(page.locator('#prev svg[data-icon="chevron-left"]')).to_be_visible()
                    expect(page.locator('#next svg[data-icon="chevron-right"]')).to_be_visible()
                    self.assertEqual(page.locator('#prev svg').evaluate("(icon) => getComputedStyle(icon).transform"),
                                     'matrix(-1, 0, 0, 1, 0, 0)' if lang in ('fa','ar') else 'none')
                    zone=page.locator('.atelier-zone summary')
                    expect(page.locator('#zoneSearch')).to_be_hidden()
                    zone.press('Enter')
                    expect(page.locator('#zoneSearch')).to_be_visible()
                    zone.press('Enter')
                    expect(page.locator('#calendar .day')).not_to_have_count(0)
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(lang,width,'calendar'))
                    page.wait_for_function("document.querySelector('#calendar .day')?.getBoundingClientRect().height >= 43.5")
                    if os.environ.get("MASI_SCREENSHOTS") and width in (390,1440):
                        target=Path(os.environ["MASI_SCREENSHOTS"])
                        target.mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(target/f"atelier-calendar-{lang}-{width}.png"),full_page=True)
                    page.close()
            browser.close()

    @patch.dict('os.environ',{'MASI_ORDER_HOLDS_ENABLED':'1','MASI_PAYPAL_SANDBOX_ENABLED':'1','MASI_PAYPAL_CLIENT_ID':'fixture','MASI_PAYPAL_CLIENT_SECRET':'fixture','MASI_PAYPAL_MERCHANT_ID':'fixture','MASI_PAYPAL_WEBHOOK_ID':'fixture'})
    def test_free_trial_and_skip_then_book_credit(self):
        errors=[]
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,executable_path=os.environ.get('MASI_BROWSER_EXECUTABLE') or None)
            ctx=browser.new_context(viewport={'width':390,'height':844},timezone_id='Asia/Tehran');page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
            page.route('https://fonts.googleapis.com/**',lambda r:r.abort())
            page.goto(self.live_server_url+'/en/');page.get_by_role('link',name='Book a free 20-minute trial').click()
            day=page.locator('[data-day="'+self.day.isoformat()+'"]')
            expect(page.locator('[data-day]').first).to_be_attached()
            if not day.count():page.locator('#next').click()
            day.click();expect(page.locator('#slots .free').first).to_be_enabled();page.wait_for_function("typeof slotsLoading !== 'undefined' && !slotsLoading");page.locator('#slots .free').first.click();page.locator('#confirm').click()
            expect(page).to_have_url(re.compile('/login[?]'));page.locator('#auth-email').fill(self.a.email);page.locator('#auth-password').fill('test-password-123');page.locator('#account form button[type=submit]').click()
            expect(page).to_have_url(re.compile('/book[?]'));expect(page.locator('#confirm')).to_be_enabled();page.locator('#confirm').click();expect(page.locator('#trialQuestions')).to_be_visible()
            for field,value in [('goal','Conversation'),('level','B1'),('age','Adult')]:page.locator('#trialQuestions [name="'+field+'"]').fill(value)
            page.locator('#trialSubmit').click();expect(page).to_have_url(re.compile('/classes[?]'));expect(page.locator('#mineRows')).to_contain_text('Free')
            expect(page.locator('#mineRows time').first).to_contain_text('Solar Hijri:')
            self.assertEqual(len(self.s.mine(str(self.a.pk))),1)
            page.goto(self.live_server_url+'/en/');expect(page.get_by_role('link',name='Book a free 20-minute trial')).to_have_count(0)
            self.assertEqual(self.s.mine(str(self.a.pk))[0]["duration"],20)
            expect(page.locator(".ri-hero img")).to_be_visible()
            expect(page.locator(".ri-hero .trial-home-secondary")).to_have_attribute("href","/book?lang=en&packages=1")
            page.goto(self.live_server_url+'/book?lang=en');page.locator('#planCards .plan-choice button').first.click();expect(page.locator('#skipPlan')).to_be_enabled();page.locator('#skipPlan').click();expect(page.locator('#title')).to_have_text('Review order');page.locator('#skipReviewContinue').click();expect(page.locator('#orderInfo')).to_contain_text('Awaiting payment')
            pk=page.evaluate('order.id');self.assertEqual(orders.get(self.s,str(self.a.pk),pk)['lessons'],[])
            orders.settle_verified(self.s,pk,'fixture','skip-event','skip-tx','125','USD',now=datetime.now(TEHRAN))
            page.goto(self.live_server_url+'/classes?lang=en');expect(page.locator('#creditRows')).to_contain_text('10 / 10');page.locator('#creditsBox > summary').click();page.locator('#creditRows a').click()
            day=page.locator('[data-day="'+self.day2.isoformat()+'"]')
            expect(page.locator('[data-day]').first).to_be_attached()
            if not day.count():page.locator('#next').click()
            day.click();expect(page.locator('#slots .free').first).to_be_enabled();page.wait_for_function("typeof slotsLoading !== 'undefined' && !slotsLoading");page.locator('#slots .free').first.click();page.locator('#confirm').click();expect(page).to_have_url(re.compile('/classes[?]'));expect(page.locator('#creditRows')).to_contain_text('9 / 10');expect(page.locator('#mineRows .listrow')).to_have_count(2)
            browser.close()
        self.assertEqual(errors,[])


def load_tests(loader, standard_tests, pattern):
    """Include official booking regression scenarios in the existing browser job."""
    from .test_booking_review_browser import BookingReviewBrowserTests
    standard_tests.addTests(loader.loadTestsFromTestCase(BookingReviewBrowserTests))
    return standard_tests
