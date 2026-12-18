"""Browser coverage for anonymous support; no external Telegram requests."""
import os
from django.test import LiveServerTestCase, override_settings
from playwright.sync_api import sync_playwright, expect
from . import test_browser


@override_settings(ALLOWED_HOSTS=["localhost","127.0.0.1","testserver","masienglish.ir","panel.masienglish.ir"],
                   SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class SupportWidgetBrowserTests(LiveServerTestCase):
    setUp = test_browser.BookingBrowserTests.setUp
    prices = test_browser.BookingBrowserTests.prices

    def test_guest_support_is_localized_and_preserves_retry_and_history(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            for locale,width,direction in (("en",1440,"ltr"),("fa",320,"rtl"),("zh",768,"ltr")):
                with self.subTest(locale=locale,width=width):
                    page = browser.new_page(viewport={"width":width,"height":720})
                    written = []
                    handler = []
                    def dispatch(route):
                        status = 200
                        if route.request.method == "POST":
                            written.append(route.request.post_data_json)
                            status = 503 if len(written) == 1 else 200
                            if status == 200:
                                handler.append({"id":4,"subject":"Class",
                                    "messages":[{"role":"visitor","text":"<img src=x onerror=alert(1)>"}]})
                            data = {"ticket_id":4}
                        else:
                            data = {"tickets":handler}
                        route.fulfill(status=status,json=data)
                    page.route("**/api/support",dispatch)
                    page.goto(self.live_server_url+f"/{locale}/")
                    launcher = page.locator(".ms-help-launch")
                    expect(launcher).to_be_visible()
                    self.assertFalse(any("api/support" in row["name"] for row in page.evaluate("performance.getEntriesByType('resource').map(e=>({name:e.name}))")))
                    launcher.click()
                    expect(page.locator("#masi-support")).to_have_attribute("dir",direction)
                    expect(page.locator("#ms-help-dialog")).to_be_visible()
                    self.assertTrue(page.locator("#ms-help-dialog").evaluate("(d)=>d.getBoundingClientRect().width <= innerWidth && d.getBoundingClientRect().height <= innerHeight"))
                    page.locator("#masi-support [data-view=question]").click()
                    back=page.locator("#ms-help-back")
                    self.assertLess(back.bounding_box()['width'],page.locator("#ms-help-dialog").bounding_box()['width']/2)
                    self.assertGreaterEqual(back.bounding_box()['height'],44)
                    message = page.locator("#ms-help-form textarea")
                    message.fill("<img src=x onerror=alert(1)>")
                    send = page.locator("#ms-help-form button[type=submit]")
                    send.click()
                    expect(page.locator("#ms-help-status")).not_to_be_empty()
                    expect(message).to_have_value("<img src=x onerror=alert(1)>")
                    send.click()
                    expect(page.locator("#ms-help-history")).to_contain_text("<img src=x onerror=alert(1)>")
                    self.assertEqual(page.locator("#ms-help-history img").count(),0)
                    self.assertEqual(written[0]["request_id"],written[1]["request_id"])
                    self.assertEqual(written[1]["locale"],locale)
                    page.keyboard.press("Escape")
                    expect(launcher).to_be_focused()
                    page.goto(self.live_server_url+f"/{locale}/meet-masi/")
                    launcher.click()
                    page.locator("#masi-support [data-view=chat]").click()
                    expect(page.locator("#ms-help-history")).to_contain_text("<img src=x onerror=alert(1)>")
                    page.close()
            browser.close()

    def test_guest_support_composer_is_inline_and_controls_are_reachable(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            for locale,direction in (("en","ltr"),("fa","rtl")):
                with self.subTest(locale=locale):
                    page = browser.new_page(viewport={"width":320,"height":700})
                    written=[]
                    page.route("**/api/support",lambda r: (
                        written.append(r.request.post_data_json) or r.fulfill(json={"ticket_id":4,"tickets":[]})
                        if r.request.method=="POST" else r.fulfill(json={"tickets":[]})))
                    page.goto(self.live_server_url+f"/{locale}/support/")
                    expect(page.locator("main #masi-support")).to_have_attribute("dir",direction)
                    expect(page.locator("#ms-help-dialog")).to_have_count(0)
                    expect(page.locator(".ms-help-launch")).to_have_count(0)
                    form=page.locator("main #ms-help-form")
                    expect(form).to_be_visible()
                    expect(form.locator("input[name=attachment]")).to_be_hidden()
                    form.locator("summary").click()
                    expect(form.locator("input[name=attachment]")).to_be_visible()
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    expect(page.locator(f'main a[href="/chat?lang={locale}"]')).to_be_visible()
                    self.assertEqual(written,[])
                    form.locator("textarea").fill("Classroom fixture question")
                    form.locator("button[type=submit]").click()
                    expect(page.locator("#ms-help-status")).not_to_be_empty()
                    self.assertEqual(len(written),1)
                    self.assertEqual(written[0]["text"],"Classroom fixture question")
                    self.assertEqual(written[0]["locale"],locale)
                    page.close()
            browser.close()

    def test_quote_retranslates_and_manual_draft_survives_language_navigation(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = browser.new_page(viewport={"width":390,"height":820})
            posts=[]
            page.on("request", lambda r: posts.append(r.url) if r.method=="POST" else None)
            b=self.live_server_url
            safe="?quote=1&lessons=10&minutes=50"
            msg=page.locator("#ms-help-form textarea")
            subject=page.locator("#ms-help-form input[name=subject]")
            picker=page.locator("#siteHeader select")
            page.goto(b+"/en/support/"+safe+"&reference=unrelated")
            expect(msg).to_have_value("Hi! How much would 10 lessons of 50 minutes each cost?")
            picker.select_option("fa")
            expect(page).to_have_url(b+"/fa/support/"+safe)
            expect(msg).to_have_value("سلام! هزینهٔ 10 جلسهٔ 50 دقیقه‌ای چقدر می‌شود؟")
            expect(subject).to_have_value("استعلام قیمت پکیج سفارشی")
            msg.fill("ساعت عصر را ترجیح می‌دهم.")
            picker.select_option("tr")
            expect(page).to_have_url(b+"/tr/support/"+safe)
            expect(msg).to_have_value("ساعت عصر را ترجیح می‌دهم.")
            expect(page.locator("html")).to_have_attribute("lang","tr")
            self.assertIsNone(page.evaluate("sessionStorage.getItem('masi-support-language-draft-v1')"))
            msg.fill("")
            picker.select_option("en")
            expect(page).to_have_url(b+"/en/support/"+safe)
            expect(msg).to_have_value("")
            expect(subject).to_have_value("Custom package quote")
            page.goto(b+"/en/support/")
            msg.fill("Ordinary unsent question")
            picker.select_option("fa")
            expect(page).to_have_url(b+"/fa/support/")
            expect(msg).to_have_value("Ordinary unsent question")
            self.assertIsNone(page.evaluate("sessionStorage.getItem('masi-support-language-draft-v1')"))
            self.assertEqual(posts,[])
            browser.close()
