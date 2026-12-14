"""Interactive root-operated teacher account management; never print passwords."""
import os
import sys
import getpass
os.environ.setdefault("DJANGO_SETTINGS_MODULE","masi.settings")
import django
django.setup()
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db import transaction, IntegrityError, OperationalError
from .teacher_identity import matches

def details(existing=None):
    U=get_user_model()
    username=input("Username" + (" (blank = keep)" if existing else "") + ": ").strip()
    email=input("Email" + (" (blank = keep)" if existing else "") + ": ").strip()
    username=U.normalize_username(username or (existing.username if existing else ""))
    email=U.objects.normalize_email(email or (existing.email if existing else ""))
    if not username or len(username)>150 or len(email)>150:
        raise ValueError("Invalid username or email")
    U._meta.get_field("username").run_validators(username)
    validate_email(email)
    exclude=existing.pk if existing else None
    if matches(username,exclude) or matches(email,exclude):
        raise ValueError("Identifier is already used by another account. Resolve the collision first.")
    return username,email

def main():
    U=get_user_model()
    if len(sys.argv)!=2 or sys.argv[1] not in ("create","repair"):
        raise ValueError("Invalid operation")
    if sys.argv[1]=="repair":
        print("Existing teacher IDs (passwords are never displayed):")
        for u in U.objects.filter(is_staff=True).order_by("pk"):
            print(f"{u.pk} | {u.username} | {u.email} | active={u.is_active}")
        pk=int(input("Teacher account ID to repair: "))
        with transaction.atomic():
            u=U.objects.get(pk=pk,is_staff=True)
            username,email=details(u)
            U.objects.filter(pk=u.pk,is_staff=True).update(username=username,email=email)
        print("Identifiers updated; account ID, password and role preserved.")
    else:
        with transaction.atomic():
            username,email=details()
            password=getpass.getpass("Password: ")
            if password!=getpass.getpass("Repeat password: "):
                raise ValueError("Passwords differ")
            validate_password(password,U(username=username,email=email))
            U.objects.create_superuser(username=username,email=email,password=password)
        print("Teacher account created.")
if __name__=="__main__":
    try:
        main()
    except (ValueError,ValidationError,IntegrityError,OperationalError,get_user_model().DoesNotExist,EOFError):
        raise SystemExit("Teacher operation rejected: invalid or conflicting identifiers, password, or database state. No account was selected by guess.")
