"""Teacher identifiers are resolved without guessing; existing account IDs are preserved."""
import unicodedata
from django.contrib.auth import get_user_model, authenticate
from django.contrib.auth.hashers import make_password

def normalized(value):
    return unicodedata.normalize("NFKC", value.strip()).casefold()

def matches(identifier, exclude=None):
    key=normalized(identifier)
    if not key:
        return []
    found=[]
    for pk,username,email in get_user_model().objects.values_list("pk","username","email").iterator():
        if pk!=exclude and (normalized(username)==key or (email and normalized(email)==key)):
            found.append(pk)
            if len(found)>1:
                break
    return found

def authenticate_teacher(request, identifier, password):
    if not isinstance(identifier,str) or not isinstance(password,str):
        raise ValueError("invalid credentials")
    ids=matches(identifier)
    if len(ids)!=1:
        make_password(password)
        return None
    u=get_user_model().objects.filter(pk=ids[0],is_staff=True,is_active=True).first()
    if not u:
        make_password(password)
        return None
    result=authenticate(request,username=u.username,password=password)
    return result if result and result.pk==u.pk and result.is_staff and result.is_active else None
