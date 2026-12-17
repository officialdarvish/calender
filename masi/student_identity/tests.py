from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from masi import mail_queue
from .models import GoogleIdentity, GoogleIntent
from . import google

CLIENT_ID = "1234-fixture.apps.googleusercontent.com"
PUBLIC = "masienglish.ir"
ORIGIN = "https://" + PUBLIC
PANEL = "panel.masienglish.ir"
INTENT = "/api/auth/google/intent"
COMPLETE = "/api/auth/google/complete"


@override_settings(ALLOWED_HOSTS=[PUBLIC, PANEL], GOOGLE_STUDENT_ENABLED=True,
                   GOOGLE_STUDENT_BRAND_READY=True, GOOGLE_STUDENT_CLIENT_ID=CLIENT_ID,
                   SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class StudentGoogleTests(TestCase):
    def make_client(self, host=PUBLIC):
        c = Client(enforce_csrf_checks=True, HTTP_HOST=host)
        c.get("/api/csrf", secure=True)
        return c

    def post(self, c, path, body, origin=ORIGIN, csrf=True):
        token = c.cookies.get("csrftoken")
        return c.post(path, body, secure=True, content_type="application/json",
                      HTTP_ORIGIN=origin, **({"HTTP_X_CSRFTOKEN": token.value} if csrf and token else {}))

    def issue(self, c, lang="fa", destination="classes"):
        result = self.post(c, INTENT, {"lang": lang, "next": destination})
        self.assertEqual(result.status_code, 200)
        return result.json()["nonce"]

    def claims(self, expected_nonce, **more):
        return {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "nonce": expected_nonce,
                "sub": "google-test-user", "email": "new-gmail-user@gmail.com",
                "email_verified": True, "name": "  Test   Student  ", **more}

    def complete(self, c, nonce, lang=""):
        return self.post(c, COMPLETE, {"credential": "offline-test-fixture", "nonce": nonce, "lang":lang})

    def test_explicit_config_and_brand_off_by_default_no_panel_access(self):
        c = self.make_client()
        html = c.get("/login?mode=signup", secure=True)
        self.assertContains(html, "google-student-button")
        self.assertEqual(html["Cross-Origin-Opener-Policy"], "same-origin-allow-popups")
        for settings in (dict(GOOGLE_STUDENT_ENABLED=False), dict(GOOGLE_STUDENT_BRAND_READY=False),
                         dict(GOOGLE_STUDENT_CLIENT_ID="invalid")):
            with override_settings(**settings):
                self.assertNotContains(c.get("/login?mode=signup", secure=True), "google-student-button")
                self.assertEqual(self.post(c, INTENT, {"lang":"en","next":"book"}).status_code, 404)
        self.assertEqual(self.post(self.make_client(PANEL), INTENT, {"lang":"en","next":"book"},
                                   origin="https://"+PANEL).status_code, 404)

    def test_session_origin_csrf_and_single_use_nonce(self):
        a,b = self.make_client(),self.make_client()
        body={"lang":"de","next":"https://evil.example/checkout"}
        self.assertEqual(self.post(a, INTENT, body, csrf=False).status_code, 403)
        self.assertEqual(self.post(a, INTENT, body, origin="https://evil.example").status_code, 403)
        nonce=self.issue(a, "de", "https://evil.example/checkout")
        self.assertFalse(GoogleIntent.objects.filter(nonce_hash=nonce).exists())
        with patch.object(google, "verified_token", return_value=self.claims(nonce)) as verifier:
            self.assertEqual(self.complete(b, nonce).status_code, 403)
            verifier.assert_not_called()
            self.assertEqual(self.complete(a, nonce).json(), {"next":"/book?lang=en"})
            self.assertEqual(self.complete(a, nonce).status_code, 403)
            self.assertEqual(self.complete(b, nonce).status_code, 403)
            self.assertEqual(verifier.call_count, 1)
        self.assertEqual(GoogleIntent.objects.filter(consumed=False).count(), 0)
        self.assertEqual(GoogleIntent.objects.filter(consumed=True).count(), 1)
        user=GoogleIdentity.objects.get().user
        self.assertEqual(user.first_name, "Test Student")
        self.assertFalse(user.has_usable_password())
        self.assertTrue(mail_queue.verified(user))
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(a.session["_auth_user_id"], str(user.pk))
        nonce=self.issue(b, "fa", "classes")
        with patch.object(google, "verified_token", return_value=self.claims(nonce)):
            self.assertEqual(self.complete(b, nonce, lang="tr").json(), {"next":"/classes?lang=tr"})
        self.assertEqual(GoogleIdentity.objects.count(), 1)

    def test_invalid_claims_and_expiry_fail_closed(self):
        cases=[
            {"iss":"https://evil.example"}, {"aud":"wrong"}, {"azp":"wrong"},
            {"nonce":"wrong"}, {"email_verified":"true"}, {"email":"external@example.com"},
            {"email":"external@example.com","hd":"other.example"}, {"sub":""},
        ]
        for change in cases:
            with self.subTest(change=change):
                c=self.make_client()
                nonce=self.issue(c)
                with patch.object(google, "verified_token", return_value=self.claims(nonce, **change)):
                    self.assertEqual(self.complete(c, nonce).status_code, 403)
                    self.assertNotIn("_auth_user_id",c.session)
        c=self.make_client()
        nonce=self.issue(c)
        GoogleIntent.objects.update(expires=timezone.now()-timedelta(seconds=1))
        with patch.object(google, "verified_token") as verifier:
            self.assertEqual(self.complete(c, nonce).status_code,403)
            verifier.assert_not_called()
        self.assertFalse(GoogleIdentity.objects.exists())

    def test_existing_email_is_never_linked_and_workspace_can_create(self):
        User=get_user_model()
        for index, flags in enumerate(({}, {"is_active":False},{"is_staff":True}, {"is_superuser":True})):
            email=f"existing-{index}@gmail.com"
            User.objects.create_user(username=f"user-{index}",email=email,password="fixture-password",**flags)
            c=self.make_client()
            nonce=self.issue(c)
            with patch.object(google,"verified_token",return_value=self.claims(nonce, email=email)):
                self.assertEqual(self.complete(c, nonce).status_code,403)
            self.assertNotIn("_auth_user_id", c.session)
        self.assertFalse(GoogleIdentity.objects.exists())
        c=self.make_client()
        nonce=self.issue(c,"zh","chat")
        with patch.object(google,"verified_token",return_value=self.claims(nonce,email="new@school.test",hd="school.test")):
            self.assertEqual(self.complete(c,nonce).json(),{"next":"/chat?lang=zh"})
        self.assertEqual(GoogleIdentity.objects.get().verified_email,"new@school.test")

    def test_provider_failure_consumes_nonce_and_leaks_no_data(self):
        c=self.make_client()
        nonce=self.issue(c)
        with patch.object(google,"verified_token",side_effect=ValueError("private-debug-value")) as verifier:
            result=self.complete(c,nonce)
            self.assertEqual(result.status_code,403)
            self.assertNotIn(b"private-debug-value",result.content)
            self.assertNotIn(b"offline-test-fixture",result.content)
            self.assertEqual(self.complete(c,nonce).status_code,403)
            self.assertEqual(verifier.call_count,1)
        self.assertFalse(GoogleIdentity.objects.exists())

    def test_prepared_tabs_remain_independent_with_bounded_active_slots(self):
        c = self.make_client()
        a = self.issue(c)
        self.assertEqual(self.post(c, INTENT, {"lang":"en","next":"book"}).status_code,429)
        for _ in range(2):
            for row in GoogleIntent.objects.all():
                GoogleIntent.objects.filter(pk=row.pk).update(created=row.created - timedelta(seconds=6))
            self.issue(c)
        for row in GoogleIntent.objects.all():
            GoogleIntent.objects.filter(pk=row.pk).update(created=row.created - timedelta(seconds=6))
        self.assertEqual(self.post(c, INTENT, {"lang":"en","next":"book"}).status_code,429)
        self.assertEqual(GoogleIntent.objects.filter(consumed=False).count(),3)
        with patch.object(google, "verified_token", return_value=self.claims(a)):
            self.assertEqual(self.complete(c,a).status_code,200)

    def test_consumed_nonces_count_toward_global_capacity_until_expired(self):
        c=self.make_client()
        nonce=self.issue(c)
        with patch.object(google,"verified_token",return_value=self.claims(nonce)):
            self.assertEqual(self.complete(c,nonce).status_code,200)
        c=self.make_client()
        with patch.object(google,"INTENT_CAPACITY",1):
            self.assertEqual(self.post(c,INTENT,{"lang":"en","next":"book"}).status_code,429)
            GoogleIntent.objects.update(expires=timezone.now()-timedelta(seconds=1))
            self.assertEqual(self.post(c,INTENT,{"lang":"en","next":"book"}).status_code,200)

    def test_signed_jwt_verifier_offline(self):
        import json
        import time
        from types import SimpleNamespace
        from Crypto.PublicKey import RSA
        from google.auth import crypt, jwt
        from google.auth.transport.requests import Request

        good_key=RSA.generate(2048)
        bad_key=RSA.generate(2048)
        key_id="local-synthetic-key"
        good_signer=crypt.RSASigner.from_string(good_key.export_key(), key_id=key_id)
        bad_signer=crypt.RSASigner.from_string(bad_key.export_key(), key_id=key_id)

        def certificates(_request, url, method="GET", **kwargs):
            self.assertEqual(url,"https://www.googleapis.com/oauth2/v1/certs")
            self.assertEqual(method,"GET")
            self.assertEqual(kwargs.get("timeout"),5)
            return SimpleNamespace(status=200, data=json.dumps({
                key_id:good_key.publickey().export_key().decode("ascii"),
            }).encode("utf-8"))

        now=int(time.time())
        for fields,signer,expected in [
            ({},good_signer,200),
            ({"iss":"https://untrusted.example"},good_signer,403),
            ({"aud":"not-the-right-client"},good_signer,403),
            ({"iat":now-600,"exp":now-300},good_signer,403),
            ({},bad_signer,403),
        ]:
            with self.subTest(fields=fields, expected=expected):
                c=self.make_client()
                nonce=self.issue(c)
                claims=self.claims(nonce, **{"iat":now-5,"exp":now+120,**fields})
                token=jwt.encode(signer,claims).decode("ascii")
                # Mock only the canonical cert retrieval, not token verification.
                with patch.object(Request,"__call__",new=certificates):
                    result=self.post(c,COMPLETE,{"credential":token,"nonce":nonce,"lang":"en"})
                self.assertEqual(result.status_code,expected)
                self.assertNotIn(token.encode("ascii"),result.content)
        self.assertEqual(GoogleIdentity.objects.count(),1)

    @override_settings(SMTP_CONFIGURED=True,EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_google_created_student_can_set_password_using_existing_verified_email_reset(self):
        from django.core import mail
        from urllib.parse import parse_qs,urlsplit
        c=self.make_client()
        nonce=self.issue(c)
        with patch.object(google,"verified_token",return_value=self.claims(nonce)):
            self.assertEqual(self.complete(c,nonce).status_code,200)
        user=GoogleIdentity.objects.get().user
        self.assertFalse(user.has_usable_password())
        browser=self.make_client()
        self.assertEqual(self.post(browser,"/api/forgot",{"email":user.email,"lang":"en"}).status_code,202)
        self.assertEqual(mail_queue.run(),{"accepted":1})
        link=mail.outbox[-1].body.strip().splitlines()[-1]
        token=parse_qs(urlsplit(link).fragment)["reset"][0]
        password="a-Long-New-Password-Fixture-82!"
        self.assertEqual(self.post(browser,"/api/reset-password",{"token":token,"password":password}).status_code,200)
        self.assertEqual(self.post(browser,"/api/login",{"email":user.email,"password":password}).status_code,200)
        self.assertEqual(browser.session["_auth_user_id"],str(user.pk))
        self.assertEqual(GoogleIdentity.objects.count(),1)
