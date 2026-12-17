"""Public classroom media and isolated, host-only teacher editor authentication."""
import fcntl
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import RequestDataTooBig, SuspiciousOperation
from django.middleware.csrf import rotate_token
from django.http import FileResponse, Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from .ribbon_header import LANGUAGES
from .teacher_identity import authenticate_teacher

SLOTS = ('portrait', 'intro', 'slide-1', 'slide-2', 'slide-3', 'slide-4')
IMAGES = 4 * 1024**2
VIDEOS = 20 * 1024**2
CHUNK = 768 * 1024
TTL = 2 * 3600
SESSION = 'classroom_editor'
STATUS = frozenset(('saved', 'invalid', 'too_large', 'interrupted'))
MIME = {'jpeg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp', 'mp4': 'video/mp4'}

def public(request):
    if request.get_host().split(':')[0].lower() != settings.PUBLIC_HOST.lower():
        raise Http404

def language(value):
    return value if value in LANGUAGES else 'en'

def destination(lang, page):
    return f'/{lang}/meet-masi/' if page == 'meet' else f'/{lang}/'

def editor(request):
    auth = request.session.get(SESSION)
    if not isinstance(auth, dict) or type(auth.get('until')) is not int or auth['until'] <= int(time.time()):
        return None
    if type(auth.get('pk')) is not int or not isinstance(auth.get('hash'), str) or not re.fullmatch(r'[A-Za-z0-9_-]{32}',str(auth.get('id',''))):
        return None
    u = get_user_model().objects.filter(pk=auth['pk'], is_staff=True, is_active=True).first()
    if not u or not hmac.compare_digest(auth['hash'], u.get_session_auth_hash()):
        return None
    return u

def private_dir(path, restored=False):
    path.mkdir(mode=0o700, exist_ok=True)
    s = path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & (0o022 if restored else 0o077):
        raise OSError('unsafe classroom media directory')
    if restored and s.st_mode & 0o077:
        path.chmod(0o700)
    return path

def live_path(slot):
    return Path(settings.DATA_DIR) / 'classroom-media' / slot

def limit(slot):
    return IMAGES if slot == 'portrait' else VIDEOS

def head_kind(f):
    b = f.read(16)
    f.seek(0)
    if b.startswith(b'\x89PNG\r\n\x1a\n'): return 'png'
    if b.startswith(b'\xff\xd8\xff'): return 'jpeg'
    if b[:4] == b'RIFF' and b[8:12] == b'WEBP': return 'webp'
    if b[4:8] == b'ftyp': return 'mp4'
    return None

def dimensions(w,h):
    return 0 < w <= 8192 and 0 < h <= 8192 and w*h <= 32_000_000

def validate_image(f, kind, size):
    if kind == 'png':
        f.seek(8)
        b = f.read(16)
        f.seek(-12, os.SEEK_END)
        return b[:8] == b'\x00\x00\x00\x0dIHDR' and dimensions(int.from_bytes(b[8:12],'big'), int.from_bytes(b[12:16],'big')) and f.read(12)==b'\x00\x00\x00\x00IEND\xaeB\x60\x82'
    if kind == 'webp':
        f.seek(0)
        b = f.read(32)
        if int.from_bytes(b[4:8],'little')+8 != size: return False
        if b[12:16] == b'VP8X':
            if len(b)<30: return False
            # Profile portraits and classroom photos are still images, not animation.
            if b[20] & 2: return False
            return dimensions(1+int.from_bytes(b[24:27],'little'),1+int.from_bytes(b[27:30],'little'))
        if b[12:16] == b'VP8L':
            if len(b)<25 or b[20]!=0x2f: return False
            bits=int.from_bytes(b[21:25],'little')
            return dimensions(1+(bits&0x3fff),1+((bits>>14)&0x3fff))
        return len(b)>=30 and b[12:16]==b'VP8 ' and b[23:26]==b'\x9d\x01\x2a' and dimensions(int.from_bytes(b[26:28],'little')&0x3fff,int.from_bytes(b[28:30],'little')&0x3fff)
    f.seek(-2, os.SEEK_END)
    if f.read(2)!=b'\xff\xd9': return False
    f.seek(2)
    for _ in range(512):
        if f.read(1)!=b'\xff': return False
        marker=f.read(1)
        if marker==b'\xff': return False  # accept ordinary camera encodings
        n=int.from_bytes(f.read(2),'big')
        if n<2 or f.tell()+n-2>size: return False
        if marker in (b'\xc0', b'\xc1', b'\xc2'):
            b=f.read(5)
            if len(b)!=5 or n<8: return False
            return dimensions(int.from_bytes(b[3:5],'big'),int.from_bytes(b[1:3],'big'))
        if marker in (b'\xda',b'\xd9'): return False
        f.seek(n-2, os.SEEK_CUR)
    return False

def boxes(f,start,end):
    pos=start
    count=0
    while pos<end:
        count+=1
        if count>4096 or end-pos<8: raise ValueError('bad MP4 atoms')
        f.seek(pos)
        b=f.read(8)
        size=int.from_bytes(b[:4],'big')
        header=8
        if size==1:
            size=int.from_bytes(f.read(8),'big');header=16
        elif size==0: size=end-pos
        if size<header or pos+size>end: raise ValueError('bad MP4 atom')
        yield b[4:8],pos+header,pos+size
        pos+=size

def validate_mp4(f,size):
    vid=False;mdat=False;brand=False
    for typ, start, end in boxes(f,0,size):
        if typ==b'ftyp' and start==8 and 8<=end-start<=1024:
            f.seek(start)
            b=f.read(4)
            brand=b in (b'isom',b'iso2',b'iso4',b'iso5',b'iso6',b'mp41',b'mp42',b'avc1',b'M4V ',b'dash')
        elif typ==b'mdat' and end-start>1: mdat=True
        elif typ==b'moov':
            for t,a,b in boxes(f,start,end):
                if t!=b'trak': continue
                for tt,aa,bb in boxes(f,a,b):
                    if tt!=b'mdia': continue
                    for ttt,aaa,bbb in boxes(f,aa,bb):
                        if ttt==b'hdlr' and bbb-aaa>=12:
                            f.seek(aaa+8)
                            vid |= f.read(4)==b'vide'
    return brand and mdat and vid

def validate(path,slot):
    size=path.stat().st_size
    if not 16<=size<=limit(slot): raise ValueError('too_large' if size>limit(slot) else 'invalid')
    with path.open('rb') as f:
        kind=head_kind(f)
        if slot=='portrait' and kind not in ('png','jpeg','webp') or slot=='intro' and kind!='mp4':
            raise ValueError('invalid')
        if kind in ('png','jpeg','webp') and size>IMAGES: raise ValueError('too_large')
        if not kind or not (validate_mp4(f,size) if kind=='mp4' else validate_image(f,kind,size)):
            raise ValueError('invalid')

def open_live(slot):
    fd=os.open(live_path(slot),os.O_RDONLY|os.O_NOFOLLOW)
    f=os.fdopen(fd,'rb')
    if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
        f.close()
        raise OSError('unsafe classroom media')
    return f

def media_record(slot):
    try:
        with open_live(slot) as f:
            kind=head_kind(f)
            st=os.fstat(f.fileno())
            if kind:
                return {'kind':'video' if kind=='mp4' else 'image','url':f'/classroom-media/{slot}/?v={st.st_mtime_ns}'}
    except OSError:
        pass
    return None

def context(request,lang):
    can_edit=bool(editor(request))
    page='meet' if request.path.endswith('/meet-masi/') else 'home'
    link='/teacher/public-editor/?'+urlencode({'lang':lang,'page':page})
    status=request.GET.get('media')
    slides=[{'slot':slot,'item':media_record(slot)} for slot in SLOTS[2:]]
    return {'photo':media_record('portrait'),'intro':media_record('intro'),
            'slides':slides if can_edit else [row for row in slides if row['item']],
            'editable':can_edit,'login_url':link,'logout_url':link,
            'status':status if can_edit and status in STATUS else ''}

def _state(slot):
    key=hashlib.sha256(str(settings.DATA_DIR).encode()).hexdigest()[:16]
    p=private_dir(Path(tempfile.gettempdir())/f'masi-classroom-{os.getuid()}-{key}')
    return p/slot,p/(slot+'.json'),p/(slot+'.lock')

@contextmanager
def _locked(slot):
    partial,meta,lock=_state(slot)
    fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        yield partial,meta
    finally:
        os.close(fd)

def _publish(source,slot):
    try: validate(source,slot)
    except ValueError as exc:
        return str(exc) if str(exc) in ('invalid','too_large') else 'invalid'
    d=private_dir(live_path(slot).parent, restored=True)
    fd,tmp=tempfile.mkstemp(prefix='.incoming-',dir=d)
    try:
        with os.fdopen(fd,'wb') as out,source.open('rb') as src:
            shutil.copyfileobj(src,out)
            out.flush();os.fsync(out.fileno())
        os.replace(tmp,live_path(slot))
    finally:
        Path(tmp).unlink(missing_ok=True)
    return 'saved'

def _allow_signin(request):
    from .web import schedule
    now=int(time.time())
    remote=request.META.get('REMOTE_ADDR','')
    # Nginx overwrites X-Real-IP on its local backend connection.
    if remote in ('127.0.0.1','::1'):
        remote=request.META.get('HTTP_X_REAL_IP',remote)
    try: remote=str(ipaddress.ip_address(remote))
    except ValueError: remote='unknown'
    key=hmac.new(settings.SECRET_KEY.encode(),('classroom-rate:'+remote).encode(),hashlib.sha256).hexdigest()
    with schedule().write() as db:
        db.execute('CREATE TABLE IF NOT EXISTS classroom_login_limits(bucket TEXT,stamp INTEGER)')
        db.execute('DELETE FROM classroom_login_limits WHERE stamp < ?',(now-300,))
        n=db.execute('SELECT COUNT(*) FROM classroom_login_limits WHERE bucket=?',(key,)).fetchone()[0]
        all_n=db.execute('SELECT COUNT(*) FROM classroom_login_limits').fetchone()[0]
        if n>=8 or all_n>=40: return False
        db.execute('INSERT INTO classroom_login_limits VALUES (?,?)',(key,now))
    return True


@never_cache
@sensitive_post_parameters('password')
@require_http_methods(['GET','POST'])
@csrf_protect
def signin(request):
    public(request)
    lang=language(request.POST.get('lang') or request.GET.get('lang'))
    page=request.POST.get('page') or request.GET.get('page')
    target=destination(lang,page)
    error=''
    if request.method=='POST':
        if request.POST.get('action')=='logout':
            request.session.pop(SESSION,None)
            request.session.cycle_key()
            return redirect(target)
        identifier=request.POST.get('email','').strip()
        password=request.POST.get('password','')
        ready=_allow_signin(request)
        user=authenticate_teacher(request,identifier,password) if ready and 0<len(identifier)<=254 and 0<len(password)<=4096 else None
        if user:
            request.session.cycle_key()
            rotate_token(request)
            request.session[SESSION]={'pk':user.pk,'hash':user.get_session_auth_hash(),'until':int(time.time())+TTL,'id':secrets.token_urlsafe(24)}
            return redirect(target)
        error='invalid' if ready else 'rate'
    response=render(request,'classroom-signin.html',{'editor_lang':lang,'editor_page':page if page=='meet' else 'home','editor_back':target,'editor_error':error},status=429 if error=='rate' else 401 if error else 200)
    response['X-Robots-Tag']='noindex, nofollow'
    return response

def _upload_args(request):
    slot=request.POST.get('slot')
    if slot not in SLOTS: raise ValueError('invalid')
    upload=request.FILES.get('file')
    if not upload or upload.size>CHUNK: raise ValueError('too_large' if upload else 'invalid')
    return slot,upload

@never_cache
@require_POST
@csrf_protect
def upload(request):
    public(request)
    if not editor(request): return JsonResponse({'error':'authentication_required'},status=403)
    status='invalid'
    try:
        slot,file=_upload_args(request)
        with tempfile.NamedTemporaryFile() as temp:
            for data in file.chunks(): temp.write(data)
            temp.flush()
            status=_publish(Path(temp.name),slot)
    except (ValueError,RequestDataTooBig,SuspiciousOperation) as exc:
        if str(exc)=='too_large' or isinstance(exc,RequestDataTooBig): status='too_large'
    except OSError:
        status='interrupted'
    lang=language(request.POST.get('lang'))
    return redirect(destination(lang,request.POST.get('page'))+'?media='+status)

@never_cache
@require_POST
@csrf_protect
def chunk(request):
    public(request)
    if not editor(request): return JsonResponse({'error':'authentication_required'},status=403)
    try:
        slot,upload=_upload_args(request)
        total=int(request.POST.get('total',''))
        offset=int(request.POST.get('offset',''))
        ident=request.POST.get('id','')
        if not 0<total<=limit(slot): raise ValueError('too_large')
        if offset<0 or offset+upload.size>total or (offset and not re.fullmatch(r'[A-Za-z0-9_-]{32}',ident)):
            raise ValueError('invalid')
        who=request.session[SESSION]['id']
        with _locked(slot) as (partial,meta):
            try: state=json.loads(meta.read_text())
            except (OSError,ValueError): state={}
            if not offset:
                if ident: raise ValueError('invalid')
                # One capped temporary upload per slot; starting again atomically abandons it.
                partial.unlink(missing_ok=True);meta.unlink(missing_ok=True)
                ident=secrets.token_urlsafe(24)
                state={'id':ident,'owner':who,'total':total,'until':int(time.time())+1800}
                meta.write_text(json.dumps(state),encoding='utf-8')
                partial.touch(mode=0o600)
            if state.get('id')!=ident or state.get('owner')!=who or state.get('total')!=total or state.get('until',0)<int(time.time()) or partial.stat().st_size!=offset:
                raise ValueError('interrupted')
            with partial.open('ab') as out:
                for data in upload.chunks(): out.write(data)
            size=offset+upload.size
            if size==total:
                try: verdict=_publish(partial,slot)
                finally: partial.unlink(missing_ok=True);meta.unlink(missing_ok=True)
                if verdict!='saved': raise ValueError(verdict)
                lang=language(request.POST.get('lang'))
                return JsonResponse({'done':True,'redirect':destination(lang,request.POST.get('page'))+'?media=saved'})
        return JsonResponse({'id':ident,'offset':size})
    except (ValueError,RequestDataTooBig,SuspiciousOperation,OSError) as exc:
        reason=str(exc)
        if isinstance(exc,RequestDataTooBig):reason='too_large'
        if isinstance(exc,OSError):reason='interrupted'
        if reason not in STATUS or reason=='saved': reason='invalid'
        return JsonResponse({'error':reason},status=413 if reason=='too_large' else 400)

def _range(value,size):
    m=re.fullmatch(r'bytes=(\d{0,16})-(\d{0,16})',value)
    if not m or not any(m.groups()): raise ValueError
    start,end=m.groups()
    if not start:
        end=int(end)
        if end<1: raise ValueError
        return max(0,size-end),size-1
    a=int(start);b=min(int(end),size-1) if end else size-1
    if a>b: raise ValueError
    return a,b

def _read_range(f,a,n):
    with f:
        f.seek(a)
        while n:
            block=f.read(min(64*1024,n))
            if not block: break
            n-=len(block)
            yield block

@require_safe
def media(request,slot):
    public(request)
    if slot not in SLOTS: raise Http404
    try: f=open_live(slot)
    except OSError: raise Http404
    st=os.fstat(f.fileno())
    kind=head_kind(f)
    if not kind:
        f.close()
        raise Http404
    h=request.headers.get('Range','')
    if h and kind=='mp4':
        try: a,b=_range(h,st.st_size)
        except ValueError:
            f.close()
            return HttpResponse(status=416,headers={'Content-Range':f'bytes */{st.st_size}'})
        response=StreamingHttpResponse(_read_range(f,a,b-a+1),status=206,content_type=MIME[kind])
        response._resource_closers.append(f.close)
        response['Content-Range']=f'bytes {a}-{b}/{st.st_size}'
        response['Content-Length']=str(b-a+1)
    else:
        response=FileResponse(f,content_type=MIME[kind])
    if kind=='mp4':response['Accept-Ranges']='bytes'
    response['Cache-Control']='public, max-age=300' if request.GET.get('v')==str(st.st_mtime_ns) else 'no-cache'
    response['X-Content-Type-Options']='nosniff'
    response['Content-Security-Policy']="default-src 'none'; sandbox"
    return response
