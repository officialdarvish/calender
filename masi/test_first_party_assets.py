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
