import struct
import zlib

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase

from . import classroom


def png():
    def chunk(name, data):
        return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data))
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR', struct.pack('>IIBBBBB',1,1,8,2,0,0,0))+
            chunk(b'IDAT',zlib.compress(b'\x00\xfd\x9c\xab'))+chunk(b'IEND',b''))


def mp4_fixture():
    def atom(name, body): return struct.pack('>I',len(body)+8)+name+body
    return (atom(b'ftyp',b'isom\0\0\0\0')+
            atom(b'moov',atom(b'trak',atom(b'mdia',atom(b'hdlr',bytes(8)+b'vide'))))+
            atom(b'mdat',b'\1'*(classroom.CHUNK+9)))


class ClassroomMedia(TestCase):
    def setUp(self):
        for slot in classroom.SLOTS:
            classroom.live_path(slot).unlink(missing_ok=True)
        self.addCleanup(lambda: [classroom.live_path(slot).unlink(missing_ok=True) for slot in classroom.SLOTS])
        self.teacher=get_user_model().objects.create_user('t-demo',email='test-teacher@example.org',password='not-a-real-password',is_staff=True)
        self.student=get_user_model().objects.create_user('s-demo',email='test-student@example.org',password='not-a-real-password')
        self.client=Client(enforce_csrf_checks=True,HTTP_HOST=settings.PUBLIC_HOST,REMOTE_ADDR='192.0.2.50')
        self.signin='/teacher/public-editor/'
        self.upload='/teacher/public-media/'
        self.chunk='/teacher/public-media/chunk/'

    def csrf(self):
        return self.client.cookies[settings.CSRF_COOKIE_NAME].value

    def sign(self, user):
        self.assertEqual(self.client.get(self.signin).status_code,200)
        return self.client.post(self.signin,{'email':user.email,'password':'not-a-real-password','page':'meet','csrfmiddlewaretoken':self.csrf()})

    def post(self,url,data):
        return self.client.post(url,dict(data,csrfmiddlewaretoken=self.csrf()))

    def photo(self, b):
        return self.post(self.upload,{'slot':'portrait','file':SimpleUploadedFile('ignored.png',b),'page':'home'})

    def test_staff_upload_restore_and_revoke(self):
        self.client.get(self.signin)
        self.assertEqual(self.client.post(self.upload).status_code,403)
        self.assertEqual(self.photo(png()).status_code,403)
        self.assertEqual(self.sign(self.student).status_code,401)
        self.assertEqual(self.sign(self.teacher).headers['Location'],'/en/meet-masi/')
        self.assertNotIn('_auth_user_id',self.client.session)
        f=classroom.live_path('portrait')
        f.parent.mkdir(exist_ok=True,mode=0o755)
        f.parent.chmod(0o755)
        self.assertTrue(self.photo(png()).headers['Location'].endswith('?media=saved'))
        self.assertEqual(f.parent.stat().st_mode & 0o777, 0o700)
        self.assertTrue(self.photo(b'<svg>not a photo</svg>').headers['Location'].endswith('?media=invalid'))
        public=self.client.get('/classroom-media/portrait/')
        self.assertEqual(public.status_code,200)
        self.assertEqual(public['Content-Type'],'image/png')
        self.assertEqual(public['X-Content-Type-Options'],'nosniff')
        self.assertEqual(b''.join(public.streaming_content),png())
        self.teacher.is_staff=False
        self.teacher.save(update_fields=['is_staff'])
        self.assertEqual(self.photo(png()).status_code,403)

    def test_public_page_skips_empty_media_but_editor_keeps_slots(self):
        guest=Client(HTTP_HOST=settings.PUBLIC_HOST)
        page='/en/meet-masi/'
        response=guest.get(page)
        self.assertNotContains(response,'class="ri-card classroom-intro-video"')
        self.assertNotContains(response,'class="ri-card classroom-gallery"')
        self.assertEqual(self.sign(self.teacher).status_code,302)
        edit=self.client.get(page)
        self.assertContains(edit,'data-classroom-upload data-upload-failure',count=5)
        self.assertIn('private',edit.headers['Cache-Control'])
        saved=self.post(self.upload,{'slot':'slide-3','file':SimpleUploadedFile('slide.png',png()),'page':'meet'})
        self.assertTrue(saved.headers['Location'].endswith('?media=saved'))
        public=guest.get(page)
        self.assertContains(public,'id="classroom-slide-3"',count=1)
        self.assertContains(public,'href="#classroom-slide-3"',count=1)
        self.assertNotContains(public,'id="classroom-slide-1"')
        self.assertNotContains(public,'Classroom moments are coming soon.')
        self.assertNotContains(public,'data-classroom-upload data-upload-failure')
        self.assertNotContains(public,'class="ri-card classroom-intro-video"')

    def test_chunk_video_and_ranges(self):
        self.client.defaults['REMOTE_ADDR']='192.0.2.51'
        self.assertEqual(self.sign(self.teacher).status_code,302)
        b=mp4_fixture()
        def step(offset,data,ident=''):
            return self.post(self.chunk,{'slot':'intro','offset':offset,'total':len(b),'id':ident,'file':SimpleUploadedFile('video.mp4',data)})
        n=700*1024
        start=step(0,b[:n])
        self.assertEqual(start.status_code,200)
        key=start.json()['id']
        self.assertEqual(self.client.get('/classroom-media/intro/').status_code,404)
        self.assertEqual(step(n+1,b[n+1:],key).json()['error'],'interrupted')
        self.assertTrue(step(n,b[n:],key).json()['done'])
        res=self.client.get('/classroom-media/intro/',HTTP_RANGE='bytes=4-11')
        self.assertEqual(res.status_code,206)
        self.assertEqual(res['Content-Range'], f'bytes 4-11/{len(b)}')
        self.assertEqual(b''.join(res.streaming_content),b[4:12])
        self.assertEqual(self.client.get('/classroom-media/intro/',HTTP_RANGE='bytes=1-2,4-6').status_code,416)
