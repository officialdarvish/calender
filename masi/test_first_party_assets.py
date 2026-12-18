from django.test import SimpleTestCase
from django.conf import settings

class SharedPresentationAssetTests(SimpleTestCase):
    def test_styles_scripts_and_fonts_are_first_party_and_cacheable(self):
        for name, kind in (
            ("assets/site.css", "text/css"),
            ("assets/student-copy.js", "text/javascript"),
            ("fonts/lora-latin-v37.woff2", "font/woff2"),
        ):
            with self.subTest(asset=name):
                response = self.client.get("/brand/" + name, HTTP_HOST=settings.PUBLIC_HOST, secure=True)
                self.assertEqual(response.status_code, 200)
                try:
                    self.assertTrue(response["Content-Type"].startswith(kind))
                    self.assertIn("public", response["Cache-Control"])
                    self.assertEqual(response["X-Content-Type-Options"], "nosniff")
                    self.assertTrue(b"".join(response.streaming_content))
                finally:
                    response.close()
        self.assertEqual(self.client.get("/brand/assets/student-account.html",HTTP_HOST=settings.PUBLIC_HOST, secure=True).status_code,404)

    def test_public_and_booking_use_one_asset_bundle_revision(self):
        from .branding import ASSET_REVISION
        self.assertRegex(ASSET_REVISION, r"^[a-f0-9]{16}$")
        for path in ("/en/", "/en/support/", "/book?lang=en", "/login?lang=en", "/chat?lang=en"):
            response = self.client.get(path, HTTP_HOST=settings.PUBLIC_HOST, secure=True)
            self.assertContains(response, f"/brand/assets/site.css?v={ASSET_REVISION}")
            if "/brand/assets/student-copy.js" in response.content.decode():
                self.assertContains(response, f"/brand/assets/student-copy.js?v={ASSET_REVISION}")
            if "/brand/assets/support-widget.js" in response.content.decode():
                self.assertContains(response, f"/brand/assets/support-widget.js?v={ASSET_REVISION}")
                self.assertContains(response, f"/brand/assets/support-widget.css?v={ASSET_REVISION}")
