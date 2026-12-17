from django.conf import settings
from django.db import models


class GoogleIdentity(models.Model):
    """Stable Google subject, independent of email as a sign-in identifier."""

    subject = models.CharField(max_length=255, primary_key=True, serialize=False)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    verified_email = models.EmailField(max_length=150)


class GoogleIntent(models.Model):
    nonce_hash = models.CharField(max_length=64, primary_key=True, serialize=False)
    session_hash = models.CharField(max_length=64, db_index=True)
    created = models.DateTimeField(db_index=True)
    expires = models.DateTimeField(db_index=True)
    consumed = models.BooleanField(default=False)
    lang = models.CharField(max_length=2)
    destination = models.CharField(max_length=7)
