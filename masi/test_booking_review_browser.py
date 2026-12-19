"""Public booking checks for explicit post-login review and pending/error status."""
import os
import re
from unittest.mock import patch
from django.test import LiveServerTestCase, override_settings
from playwright.sync_api import sync_playwright, expect
from . import test_browser


@override_settings(ALLOWED_HOSTS=["localhost","127.0.0.1","testserver","masienglish.ir","panel.masienglish.ir"],
                   SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class BookingReviewBrowserTests(LiveServerTestCase):
    setUp = test_browser.BookingBrowserTests.setUp
    prices = test_browser.BookingBrowserTests.prices

    def new_page(self, browser):
        page = browser.new_page(viewport={"width":390, "height":844}, timezone_id="Asia/Tehran")
        page.route("https://fonts.googleapis.com/**", lambda route: route.abort())
        page.route("https://fonts.gstatic.com/**", lambda route: route.abort())
        return page

    @patch.dict("os.environ", {"MASI_ORDER_HOLDS_ENABLED":"1","MASI_PAYPAL_SANDBOX_ENABLED":"1",
                "MASI_PAYPAL_CLIENT_ID":"fixture","MASI_PAYPAL_CLIENT_SECRET":"fixture",
                "MASI_PAYPAL_MERCHANT_ID":"fixture","MASI_PAYPAL_WEBHOOK_ID":"fixture"})
    def test_guest_skip_returns_to_review_but_does_not_create_order(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            order_posts = []
            page.on("request", lambda r:order_posts.append(r.url) if r.method == "POST" and r.url.endswith("/api/orders") else None)
            page.goto(self.live_server_url+"/book?lang=en")
            quantity = page.locator(".plan-stepper input")
            expect(quantity).to_have_value("5")
            page.locator(".plan-stepper button").last.click()
            expect(quantity).to_have_value("10")
            page.locator("#planCards .plan-choice button").first.click()
            expect(page.locator("#skipPlan")).to_be_enabled()
            page.locator("#skipPlan").click()
            expect(page.locator("#bookingIndexLines")).to_contain_text("125.00 USD")
            expect(page.locator("#bookingIndexLines")).to_contain_text("Schedule later")
            expect(page.locator("#title")).to_have_text("Review order")
            expect(page.locator("#subtitle")).to_be_hidden()
            expect(page.locator("#accountLink")).to_be_hidden()
            expect(page.locator("#reviewPolicySlot #packagePolicy > summary")).to_be_visible()
            page.locator("#packagePolicy > summary").click()
            expect(page.locator("#packagePolicy li").nth(1)).to_contain_text("Two late reschedulings")
            page.locator("#lang").select_option("fa")
            expect(page.locator("#title")).to_have_text("مرور سفارش")
            expect(page.locator("#packagePolicy div")).to_have_attribute("dir", "rtl")
            expect(page.locator("#packagePolicy li").last).to_contain_text("پکیج جدید")
            page.locator("#lang").select_option("en")
            expect(page.locator("#skipReviewContinue")).to_have_text("Sign in or create an account to continue")
            self.assertEqual(order_posts, [])
            page.locator("#skipReviewContinue").click()
            expect(page).to_have_url(re.compile("/login[?]"))
            expect(page.locator("#auth-booking-context")).to_contain_text("10 lessons")
            expect(page.locator("#auth-booking-context")).to_contain_text("125.00 USD")
            page.get_by_role("link",name="Create an account").click()
            expect(page.locator("#auth-booking-context")).to_contain_text("125.00 USD")
            page.locator("#account").get_by_role("link",name="Back",exact=True).click()
            page.locator('#account input[name="email"]').fill("a@example.test")
            page.locator('#account input[name="password"]').fill("test-password-123")
            page.locator('#account form button[type="submit"]').click()
            expect(page).to_have_url(re.compile("/book[?]"))
            expect(page.locator("#bookingIndexLines")).to_contain_text("Schedule later")
            expect(page.locator("#bookingIndexLines")).to_contain_text("125.00 USD")
            expect(page.locator("#skipReviewContinue")).to_be_enabled()
            expect(page.locator("#calendar")).not_to_be_visible()
            self.assertEqual(order_posts, [])
            page.locator("#skipReviewBack").click()
            expect(page.locator("#calendar")).to_be_visible()
            expect(page.locator("#skipPlan")).to_be_visible()
            self.assertEqual(order_posts, [])
            browser.close()

    def test_trial_exit_returns_to_localized_home(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            page.goto(self.live_server_url+"/fa/")
            page.locator(".trial-home-primary").click()
            expect(page.locator("#changePlan")).to_have_text("بازگشت به خانه")
            expect(page.locator("#packagePolicy")).to_be_hidden()
            page.locator("#changePlan").click()
            expect(page).to_have_url(self.live_server_url+"/fa/")
            page.locator(".trial-home-secondary").click()
            expect(page.locator("#planCards .plan-choice").first).to_be_visible()
            browser.close()

    def test_guest_trial_restores_selection_and_rechecks_when_returning(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            page.goto(self.live_server_url+"/book?trial=1&lang=en")
            date=page.locator(f'[data-day="{self.day.isoformat()}"]')
            expect(page.locator("[data-day]").first).to_be_attached()
            if not date.count():
                page.locator("#next").click()
            expect(date).to_be_enabled()
            expect(page.locator("#slotStatus")).to_have_text("Choose a date on the calendar to see available times.")
            # A single lesson crosses midnight in Tehran but stays on the same day in Berlin.
            expression = """z => lessonDateNote('2026-12-20T20:20:00Z','2026-12-20T20:40:00Z',z,'fa','fa-IR','persian')"""
            self.assertRegex(page.evaluate(expression,"Asia/Tehran"), r"میلادی: 20 .*2026 – 21 .*2026")
            self.assertRegex(page.evaluate(expression,"Europe/Berlin"), r"^میلادی: 20 .*2026$")
            date.click()
            choice=page.locator("#slots .free").first
            expect(choice).to_be_enabled()
            choice.click()
            expect(page.locator("#confirm")).to_have_text("Sign in or create an account to continue")
            expect(page.locator("#summary")).to_contain_text("Solar Hijri:")
            expect(page.locator("#slotStatus")).to_contain_text("Available times:")
            summary=page.locator("#summary").text_content()
            page.locator("#confirm").click()
            expect(page.locator("#auth-booking-context")).to_contain_text("continue your free trial")
            page.go_back()
            expect(choice).to_have_attribute("aria-pressed","true")
            expect(page.locator("#summary")).to_have_text(summary)
            page.locator("#confirm").click()
            expect(page.locator("#auth-booking-context")).to_be_visible()
            page.route("**/api/slots?*", lambda route: route.fulfill(json={"slots":[],"prices":{}}))
            page.locator("#auth-booking-back").click()
            expect(page.locator("#trialTimeUnavailable")).to_be_visible()
            expect(page.locator("#confirm")).to_be_disabled()
            expect(page.locator("#summary")).to_have_text("—")
            browser.close()

    @staticmethod
    def block_storage(page, *names):
        for name in names:
            page.add_init_script(f"""Object.defineProperty(window, '{name}', {{
                get() {{throw new DOMException('Blocked', 'SecurityError')}}
            }})""")

    def student_login(self, page):
        page.goto(self.live_server_url + "/login?lang=en")
        page.locator("#auth-email").fill(self.a.email)
        page.locator("#auth-password").fill("test-password-123")
        page.locator("#account form [type=submit]").click()
        expect(page.locator("#mineRows")).to_be_visible()

    def choose_trial(self, page, lang):
        page.goto(self.live_server_url + "/book?trial=1&lang=" + lang)
        date = page.locator(f'[data-day="{self.day.isoformat()}"]')
        expect(page.locator("[data-day]").first).to_be_attached()
        if not date.count():
            page.locator("#next").click()
        date.click()
        page.locator("#slots .free").first.click()

    def test_trial_retry_then_explicit_packages_and_keyboard_focus(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            for width, lang in [(320, "en"), (390, "fa"), (1440, "en")]:
                page = self.new_page(browser)
                page.set_viewport_size({"width": width, "height": 880})
                page.route("**/api/trial?*", lambda r: r.fulfill(status=503, json={}), times=1)
                self.choose_trial(page, lang)
                expect(page.locator("#trialRetry")).to_be_visible()
                expect(page.locator("#trialStatus")).to_contain_text("دوباره" if lang == "fa" else "try again")
                expect(page.locator("#confirm")).to_be_disabled()
                before = page.locator("#summary").text_content()
                page.locator("#trialRetry").click()
                expect(page.locator("#confirm")).to_be_enabled()
                expect(page.locator("#summary")).to_have_text(before)
                page.locator("#confirm").click()
                expect(page.locator("#auth-booking-context")).to_be_visible()
                page.locator("#brandNav").click()
                calls = []
                page.on("request", lambda r: calls.append(r.url) if "/api/month?" in r.url else None)
                page.locator(".trial-home-secondary").click()
                choice = page.locator("#planCards .plan-choice button").first
                expect(choice).to_be_visible()
                expect(page.locator("#calendar")).to_be_hidden()
                self.assertEqual(calls, [])
                with page.expect_response("**/api/month?*"):
                    choice.press("Enter")
                    expect(page.locator("#title")).to_be_focused()
                    page.keyboard.press("Tab")
                expect(page.locator("#changePlan")).to_be_focused()
                self.assertEqual(len(calls), 1)
                page.close()
            browser.close()

    def test_trial_questions_retry_language_and_real_denial(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            self.student_login(page)
            posts = []
            page.on("request", lambda r: posts.append(r.url.split("?")[0]) if r.method == "POST" else None)
            self.choose_trial(page, "en")
            expect(page.locator("#confirm")).to_be_enabled()
            page.route("**/api/trial?*", lambda r: r.fulfill(status=503, json={}), times=1)
            page.locator("#confirm").click()
            page.locator("#trialRetry").click()
            answers = {"goal": "Conversation", "level": "B1", "age": "Adult"}
            for name, value in answers.items():
                page.locator(f"#trialQuestions [name={name}]").fill(value)
            for lang, width in [("fa", 320), ("en", 1440)]:
                page.set_viewport_size({"width": width, "height": 880})
                page.locator("#lang").select_option(lang)
                for name, value in answers.items():
                    field = page.locator(f"#trialQuestions [name={name}]")
                    expect(field).to_be_visible()
                    expect(field).to_have_value(value)
                expect(page.locator("#slots .free").first).to_have_attribute("aria-pressed", "true")
            page.route("**/api/trial?*", lambda r: r.fulfill(json={"eligible": True, "questions": [
                {"id": "goal", "label": "هدف", "options": ["الف", "ب"]}]}), times=1)
            page.locator("#lang").select_option("fa")
            expect(page.locator("#trialQuestions select")).to_have_value("")
            expect(page.locator("#trialQuestions small")).to_be_visible()
            self.assertFalse(page.locator("#trialQuestions").evaluate("form=>form.checkValidity()"))
            page.route("**/api/trial?*", lambda r: r.fulfill(json={"eligible": False}))
            page.locator("#lang").select_option("en")
            expect(page.locator("#planSelected")).to_contain_text("new students")
            expect(page.locator("#trialRetry")).to_be_hidden()
            expect(page.locator("#confirm")).to_be_disabled()
            self.assertEqual(posts, [])
            browser.close()

    def test_restricted_storage_dashboard_chat_invoices_and_logout(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            for width, blocked, hint in [
                (320, ["localStorage", "sessionStorage"], "Not saved. Applies only to this page."),
                (390, [], "Saved in this browser."),
                (390, ["localStorage"], "Saved only in this tab."),
                (1440, ["sessionStorage"], "Saved in this browser."),
            ]:
                page = self.new_page(browser)
                page.set_viewport_size({"width": width, "height": 880})
                self.block_storage(page, *blocked)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                self.student_login(page)
                for path, heading in [("/chat", "Private chat"), ("/crypto", "Payment orders")]:
                    page.goto(self.live_server_url + path)
                    expect(page.locator("h1").first).to_have_text(re.compile(r"\S"))
                    page.goto(self.live_server_url + path + "?lang=en")
                    expect(page.locator("h1").first).to_have_text(heading)
                    page.locator("#lang").select_option("fa", force=True)
                    expect(page.locator("html")).to_have_attribute("dir", "rtl")
                    expect(page).to_have_url(re.compile("lang=fa"))
                page.goto(self.live_server_url + "/classes?lang=en#deskSettings")
                page.locator("#deskZone").select_option("UTC")
                expect(page.locator("#deskZoneLocal")).to_have_text(hint)
                page.reload()
                expect(page.locator("#deskZone")).to_have_value("Asia/Tehran" if len(blocked) == 2 else "UTC")
                page.route("**/api/logout", lambda r: r.fulfill(status=503, json={}), times=1)
                page.locator("#signout").click()
                expect(page.locator("#notice")).to_have_text(re.compile(r"\S"))
                expect(page.locator("#signout")).to_be_enabled()
                expect(page.locator("#deskHome")).to_be_visible()
                page.locator("#signout").click()
                expect(page).to_have_url(re.compile("/login[?]lang=en&next=classes"))
                expect(page.locator("#deskHome")).to_have_count(0)
                page.goto(self.live_server_url + "/classes")
                expect(page).to_have_url(re.compile("/login[?]"))
                self.assertEqual(errors, [])
                page.close()
            browser.close()

    def test_localized_missing_article_and_reset_link(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            for lang, word in zip(["fa", "en", "zh", "tr", "ru", "uk", "ar"],
                                  ["لینک", "link", "链接", "bağlantı", "ссылку", "посилання", "رابط"]):
                response = page.goto(self.live_server_url + f"/{lang}/articles/no-such-article/")
                self.assertEqual(response.status, 404)
                expect(page.locator("html")).to_have_attribute("lang", lang)
                expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang in ("fa", "ar") else "ltr")
                expect(page.locator("meta[name=robots]")).to_have_attribute("content", "noindex")
                for width in (320, 390, 1440):
                    page.set_viewport_size({"width": width, "height": 880})
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                for suffix in ("", "support/"):
                    page.keyboard.press("Tab")
                    expect(page.locator(f'a[href="/{lang}/{suffix}"]')).to_be_focused()
                page.goto(self.live_server_url + f"/login?lang={lang}&mode=forgotpass")
                expect(page.locator("#account form [type=submit]")).to_contain_text(word)
            browser.close()

    def test_guest_teacher_skip_focuses_sign_in(self):
        from urllib.parse import urlsplit
        with override_settings(PANEL_HOST=urlsplit(self.live_server_url).hostname), sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            for lang,text in (("en","Skip to sign-in form"),("fa","رفتن به فرم ورود")):
                page=self.new_page(browser)
                self.block_storage(page, "localStorage")
                page.goto(self.live_server_url+"/login?lang="+lang)
                expect(page.locator("html")).to_have_attribute("lang", lang)
                expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang=="fa" else "ltr")
                expect(page.locator("#loginArea h1")).to_have_text("Teacher sign in" if lang=="en" else "ورود مدرس")
                page.keyboard.press("Tab")
                expect(page.locator(".masi-skip")).to_be_focused()
                expect(page.locator(".masi-skip")).to_have_text(text)
                page.keyboard.press("Enter")
                expect(page.locator("#loginArea")).to_be_focused()
                page.keyboard.press("Tab")
                expect(page.locator("#login input[name=email]")).to_be_focused()
                page.close()
            browser.close()

    def test_compact_trial_calendar_keeps_booking_controls(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            for width in (320, 390):
                page = self.new_page(browser)
                page.set_viewport_size({"width":width,"height":844})
                page.goto(self.live_server_url+"/book?trial=1&lang=en")
                expect(page.locator("#title")).to_have_text("Choose a trial time")
                expect(page.locator("#subtitle")).to_have_text("20 minutes · No payment required")
                expect(page.locator("#bookingEyebrow")).to_contain_text("Step 1 of 3")
                expect(page.locator(".atelier-month #today")).to_be_visible()
                expect(page.locator("#planSelected")).to_be_empty()
                expect(page.locator("#teacherDayRule")).to_contain_text("Tehran")
                self.assertLess(page.locator("#calendar").bounding_box()["y"],440)
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                page.locator("#next").click()
                page.locator("#today").click()
                expect(page.locator("#trialReturn #changePlan")).to_be_visible()
                page.locator("#changePlan").click()
                expect(page).to_have_url(self.live_server_url+"/en/")
                expect(page.locator(".trial-home-primary")).to_be_visible()
                page.close()
            browser.close()

    def test_keyboard_date_focus_survives_slot_and_month_updates(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            page.goto(self.live_server_url+"/book?trial=1&lang=en")
            date=page.locator(f'[data-day="{self.day.isoformat()}"]')
            if not date.count():
                page.locator("#next").click()
            # Let the initial trial eligibility and month rendering finish before attempting
            # to scroll a date node; later test refreshes are deliberately intercepted.
            page.wait_for_load_state("networkidle")
            expect(date).to_be_enabled()
            month_pattern="**/api/month?*"
            pending=[]
            hold_refresh=False

            def intercept_month(route):
                if hold_refresh:
                    pending.append(route)
                else:
                    route.continue_()

            def select_date():
                nonlocal hold_refresh
                hold_refresh=True
                # A selected date must refresh the month even while slots load.
                with page.expect_request(month_pattern):
                    date.press("Enter")

            def finish_refresh(old_day=None):
                nonlocal hold_refresh
                # Bootstrap or a stale refresh can overlap the selected-date request.
                # Stop intercepting before draining every held response, then require
                # the month to settle and the formerly focused day to be replaced.
                hold_refresh=False
                self.assertTrue(pending,"No deferred calendar response to test")
                while pending:
                    pending.pop(0).continue_()
                expect(page.locator("#monthStatus")).to_be_empty()
                if old_day is not None:
                    self.assertFalse(old_day.evaluate("(el) => el.isConnected"))

            page.route(month_pattern, intercept_month)
            status=page.locator("#slotStatus")
            date.scroll_into_view_if_needed()
            date.focus()
            y=page.evaluate("window.scrollY")
            select_date()
            expect(date).to_be_focused()
            self.assertEqual(page.evaluate("window.scrollY"),y)
            expect(status).to_have_text(re.compile(r"^Available times: [1-9]"))
            expect(status).to_have_attribute("role","status")
            expect(status).to_have_attribute("aria-atomic","true")
            same_day=date.element_handle()
            finish_refresh(same_day)
            expect(date).to_be_focused()

            select_date()
            expect(date).to_be_focused()
            expect(status).to_have_text(re.compile(r"^Available times: [1-9]"))
            same_day=date.element_handle()
            today=page.locator("#today")
            today.focus()
            finish_refresh(same_day)
            expect(today).to_be_focused()

            # An enabled date from the monthly view can run out of times before selection.
            page.route("**/api/slots?*", lambda route: route.fulfill(json={"slots":[],"prices":{}}))
            select_date()
            expect(status).to_have_text("No available times for this date.")
            expect(page.locator("#confirm")).to_be_disabled()
            finish_refresh()
            page.unroute("**/api/slots?*")
            page.route("**/api/slots?*", lambda route: route.fulfill(status=503, json={"error":"unavailable"}))
            select_date()
            expect(status).to_contain_text("Could not load available times.")
            expect(page.locator("#confirm")).to_be_disabled()
            finish_refresh()
            expect(date).to_be_focused()
            browser.close()

    def test_catalog_promotes_prices_without_early_crypto_notice(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            page.set_viewport_size({"width":1100,"height":760})
            page.route("**/api/checkout-options", lambda route: route.fulfill(json={"holds":True,"crypto":["trc20"]}))
            page.goto(self.live_server_url+"/book?lang=en")
            expect(page.locator("#title")).to_have_text("Lesson Packages")
            expect(page.locator("#checkoutNotice")).to_be_empty()
            cards=page.locator("#planCards .plan-choice")
            expect(cards.first.locator(".has-amount")).to_have_text("125.00 USD")
            self.assertLess(cards.first.bounding_box()["y"],410)
            page.locator("#planDurations button[data-duration='50']").click()
            expect(cards.first.locator(".has-amount")).to_have_text("200.00 USD")
            expect(page.locator("#checkoutNotice")).to_be_empty()
            browser.close()

    def test_initial_loading_then_real_errors_and_retries(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            paused = []
            def hold(route):
                paused.append(route)
            page.route("**/api/packages", hold)
            page.route("**/api/checkout-options", hold)
            page.goto(self.live_server_url+"/book?lang=en")
            expect(page.locator("#planError")).to_have_text("Loading…")
            expect(page.locator("#checkoutNotice")).to_have_text("Loading…")
            expect(page.locator("#catalogRetry")).not_to_be_visible()
            expect(page.locator("#checkoutRetry")).not_to_be_visible()
            # Releasing both held requests as explicit server errors must show independent retry controls.
            deadline = 100
            while len(paused) < 2 and deadline:
                page.wait_for_timeout(20)
                deadline -= 1
            self.assertEqual(len(paused), 2)
            for route in paused:
                route.fulfill(status=503, content_type="application/json", body='{"error":"unavailable"}')
            expect(page.locator("#catalogRetry")).to_be_visible()
            expect(page.locator("#checkoutRetry")).to_be_visible()
            page.unroute("**/api/packages", hold)
            page.unroute("**/api/checkout-options", hold)
            page.locator("#catalogRetry").click()
            page.locator("#checkoutRetry").click()
            expect(page.locator("#planCards .plan-choice").first).to_be_visible()
            expect(page.locator("#catalogRetry")).not_to_be_visible()
            expect(page.locator("#checkoutRetry")).not_to_be_visible()
            browser.close()

    def test_booking_with_storage_denied_and_explicit_locale(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            errors, warnings = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("""for (const name of ['localStorage','sessionStorage']) {
                Object.defineProperty(window, name, {get(){throw new DOMException('Denied','SecurityError')}});
            }""")
            page.goto(self.live_server_url+"/book")
            expect(page.locator("#title")).to_have_text("Lesson Packages")
            expect(page.locator(".plan-choice")).to_have_count(5)
            page.goto(self.live_server_url+"/book?lang=fa")
            expect(page.locator("html")).to_have_attribute("dir", "rtl")
            expect(page.locator("header #lang")).to_have_count(1)
            page.locator("#lang").select_option("en", force=True)
            expect(page.locator("#title")).to_have_text("Lesson Packages")
            page.goto(self.live_server_url+"/book?trial=1&lang=en")
            date = page.locator(f'[data-day="{self.day.isoformat()}"]')
            if not date.count():
                page.locator("#next").click()
            date.click()
            page.locator("#slots .free").first.click()
            page.once("dialog", lambda d: (warnings.append(d.message), d.dismiss()))
            page.locator("#confirm").click()
            self.assertIn("could not save", warnings[0])
            expect(page.locator("#confirm")).to_be_enabled()
            page.once("dialog", lambda d: d.accept())
            page.locator("#confirm").click()
            expect(page).to_have_url(re.compile("/login[?]"))
            expect(page.locator("#auth-booking-context")).to_be_hidden()
            self.assertEqual(errors, [])
            browser.close()

    def test_month_only_for_visible_calendar_and_refresh_on_changes(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            months = []
            page.on("request", lambda r: months.append(r.url) if "/api/month?" in r.url else None)
            page.route("**/api/checkout-options", lambda r: r.fulfill(json={"holds":True, "paypal_sandbox":True}))
            page.goto(self.live_server_url+"/book?lang=en", wait_until="networkidle")
            self.assertEqual(months, [])
            choose = page.locator("#planCards .plan-choice button").first
            with page.expect_response("**/api/month?*"):
                choose.click()
            page.wait_for_load_state("networkidle")
            self.assertEqual(len(months), 1)
            self.assertIn("duration=25", months[0])
            page.locator("#skipPlan").click()
            with page.expect_response("**/api/month?*"):
                page.locator("#skipReviewBack").click()
            page.wait_for_load_state("networkidle")
            self.assertEqual(months, [months[0]]*2)
            page.locator("#changePlan").click()
            page.locator('#planDurations [data-duration="50"]').click()
            with page.expect_response("**/api/month?*"):
                choose.click()
            page.wait_for_load_state("networkidle")
            self.assertEqual(len(months), 3)
            self.assertIn("duration=50", months[-1])
            page.locator(".atelier-zone summary").click()
            with page.expect_response("**/api/month?*"):
                page.locator("#zone").select_option("UTC")
            page.wait_for_load_state("networkidle")
            self.assertEqual(len(months), 4)
            self.assertIn("zone=UTC", months[-1])
            browser.close()

    def test_trial_month_retry_and_stale_response(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = self.new_page(browser)
            months, pending = [], []
            def intercept(route):
                months.append(route.request.url)
                if len(months) == 1:
                    route.fulfill(status=503, json={"error":"unavailable"})
                elif len(months) == 3:
                    pending.append(route)
                else:
                    route.continue_()
            page.route("**/api/month?*", intercept)
            page.goto(self.live_server_url+"/book?trial=1&lang=en", wait_until="networkidle")
            self.assertEqual(len(months), 1)
            self.assertIn("duration=20", months[0])
            expect(page.locator("#confirm")).to_be_disabled()
            page.locator("#availabilityActions button").click()
            page.wait_for_load_state("networkidle")
            self.assertEqual(months, [months[0]]*2)
            expect(page.locator("#month")).to_be_focused()
            with page.expect_request("**/api/month?*"):
                page.locator("#next").click()
            with page.expect_response("**/api/month?*"):
                page.locator("#prev").click()
            self.assertNotEqual(months[2], months[0])
            self.assertEqual(months[3], months[0])
            pending.pop().fulfill(status=503, json={"error":"unavailable"})
            page.wait_for_load_state("networkidle")
            expect(page.locator("#availabilityActions").get_by_role("button", name="Try again")).to_have_count(0)
            expect(page.locator("#prev")).to_be_focused()
            date = page.locator(f'[data-day="{self.day.isoformat()}"]')
            if not date.count():
                page.locator("#next").click()
            expect(date).to_be_enabled()
            browser.close()
