"""Public student account, class and chat responsive checks against a real server."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.test import LiveServerTestCase, override_settings
from playwright.sync_api import expect, sync_playwright

from .lifecycle import LifecycleSchedule


@override_settings(
    ALLOWED_HOSTS=["localhost", "127.0.0.1", "testserver"],
    SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False,
)
class RoseIndexAccountBrowserTests(LiveServerTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = Path(temp.name) / "schedule.sqlite3"
        self.override = override_settings(SCHEDULE_DB=db)
        self.override.enable()
        self.addCleanup(self.override.disable)
        LifecycleSchedule(db)
        get_user_model().objects.create_user(
            username="student@example.test", email="student@example.test", password="test-pass-12345"
        )

    def test_auth_classes_and_private_chat_reflow_and_locale(self):
        errors = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("https://fonts.googleapis.com/**", lambda r: r.abort())
            page.route("https://fonts.gstatic.com/**", lambda r: r.abort())
            page.set_viewport_size({"width":1440, "height":844})
            page.goto(self.live_server_url + "/en/meet-masi/")
            expect(page.locator(".r-account")).to_have_attribute("href", "/login?lang=en&next=classes&mode=signin")
            page.locator(".r-account").click()
            expect(page.locator("html")).to_have_attribute("data-next", "classes")
            expect(page.locator(".auth-visual img")).to_be_visible()
            page.wait_for_function("document.querySelector('.auth-visual img').naturalWidth > 0")
            for width in (320, 390, 768, 1440):
                page.set_viewport_size({"width":width, "height":844})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                art = page.locator(".auth-visual").bounding_box()
                form = page.locator(".auth-card").bounding_box()
                if width <= 700:
                    self.assertLess(art["y"], form["y"])
                else:
                    self.assertLess(form["x"], art["x"])
            page.locator("#auth-email").fill("student@example.test")
            page.locator("#auth-password").fill("test-pass-12345")
            page.locator("#account [type=submit]").click()
            expect(page.locator("#pageTitle")).to_have_text("My account")
            expect(page.locator("#mineRows")).not_to_be_empty()
            for path, selector in (("/classes", "#mineRows"), ("/chat", "#history")):
                page.goto(self.live_server_url + path + "?lang=en")
                expect(page.locator(selector)).to_be_visible()
                for lang, direction in (("en", "ltr"), ("fa", "rtl"), ("ru", "ltr"), ("ar", "rtl")):
                    page.locator("#lang").select_option(lang)
                    expect(page.locator("html")).to_have_attribute("dir", direction)
                    for width in (320, 390, 768, 1440):
                        page.set_viewport_size({"width":width, "height":844})
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(path,lang,width))
                        if path == "/chat":
                            expect(page.locator("#message")).to_be_visible()
                            main = page.locator(".ri-columns > section").bounding_box()
                            aside = page.locator(".ri-chat-side").bounding_box()
                            if width <= 850:
                                self.assertLess(main["y"], aside["y"])
                            elif direction == "ltr":
                                self.assertLess(main["x"], aside["x"])
                            else:
                                self.assertGreater(main["x"], aside["x"])
            self.assertEqual(errors, [])
            browser.close()

    def test_public_skip_link_and_auth_startup_fallback(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("MASI_BROWSER_EXECUTABLE") or None)
            for width, lang in ((320, "fa"), (1440, "en")):
                page = browser.new_page(viewport={"width": width, "height": 844}, java_script_enabled=False)
                for url, target in ((f"/{lang}/support/", "#masi-main"), (f"/book?lang={lang}", "#bookingIndex"), (f"/login?lang={lang}&mode=signup", "#masi-main")):
                    page.goto(self.live_server_url + url)
                    page.keyboard.press("Tab")
                    expect(page.locator(".masi-skip")).to_be_focused()
                    page.keyboard.press("Enter")
                    expect(page.locator(target)).to_be_focused()
                expect(page.locator("#pageTitle")).not_to_be_empty()
                expect(page.locator("#auth-startup a")).to_have_attribute("href", f"/{lang}/support/")
                page.close()
            page = browser.new_page()
            page.goto(self.live_server_url + "/book?lang=en")
            page.locator("#lang").select_option("fa")
            expect(page.locator(".masi-skip")).to_have_text("رفتن به محتوای اصلی")
            expect(page.locator("html")).to_have_attribute("dir", "rtl")
            page.route("**/brand/assets/student-copy.js?*",lambda route:route.abort())
            page.goto(self.live_server_url + "/login?lang=en")
            expect(page.locator("#auth-startup")).to_be_visible()
            page.unroute("**/brand/assets/student-copy.js?*")
            page.reload()
            expect(page.locator("#auth-email")).to_be_visible()
            expect(page.locator("#auth-startup")).to_have_count(0)
            browser.close()
