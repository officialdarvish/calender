# آزمون پذیرش روی دو ماشین موقت (اجرا نشده)

وضعیت این سند: دستور آزمون، نه گزارش موفقیت. تا وقتی نسخهٔ پایدارِ مجاز و دو میزبان مستقل فراهم نشده، تمام مسیرهای نصب کامل، آپدیت و بازیابی کامل SKIP هستند. نسخهٔ 0.1.0-dev عمداً نصب نمی‌شود. VERSION را تغییر نده، Release آزمایشی عمومی نساز، و محافظ نصب‌کننده را غیرفعال نکن.

## پیش‌نیازها (فقط ماشین‌های قابل حذف)
- A و B: Ubuntu 24.04 با systemd، IP و DNS موقت تحت کنترل خودت. چهار نام مجزا برای سایت/پنل؛ هیچ‌کدام دامنهٔ اصلی Masi English یا زیر دامنهٔ آن نباشد. پورت‌های 80 و 443 فقط در محیط آزمایش در دسترس باشند.
- دو بستهٔ پایدارِ تأییدشدهٔ جداگانه (نسخهٔ اول و نسخهٔ بالاتر) با SHA-256 مستقل. برای ms update باید نسخهٔ بالاتر به‌طور مجاز در مخزن به‌صورت Release پایدار در دسترس باشد؛ اگر نیست، آپدیت را SKIP ثبت کن، نه اینکه نسخهٔ dev را عددی کنی.
- داده‌ها فقط آزمایشی، حساب‌ها با دامنهٔ example.test؛ ارسال ایمیل/تلگرام و پرداخت خاموش. بعد از هر مرحله، فرمان‌های زیر را روی همان VM اجرا کن. مقدارهای LAB_PUBLIC، LAB_PANEL، LAB_IP، LAB_EMAIL، ARCHIVE، SHA و STABLE_TREE را با مقادیر واقعی **آزمایشگاه** تنظیم کن؛ STABLE_TREE پوشهٔ استخراج‌شدهٔ همان آرشیو تأییدشده است، نه شاخهٔ متغیر.

## گواهی صرفاً آزمایشی
در هر دو VM تازه، certbot و curl را نصب کن. فایل cli.ini صرفاً در VM موقت باید به ACME staging اشاره کند:
```bash
sudo apt-get update
sudo apt-get install -y certbot curl ca-certificates
printf '%s\n' 'server = https://acme-staging-v02.api.letsencrypt.org/directory' | sudo tee /etc/letsencrypt/cli.ini >/dev/null
sudo install -m 600 /dev/null /root/masi-disposable-lab
printf '%s\n' 'MASI DISPOSABLE TEST ONLY' | sudo tee /root/masi-disposable-lab >/dev/null
```
ریشه‌های فعال staging را فقط از https://letsencrypt.org/docs/staging-environment/ بگیر و پس از بررسی مشخصات، در فایل /root/masi-staging-ca.pem جمع کن؛ این فایل را به trust store عمومی یا مرورگر روزمره اضافه نکن. curl را فقط برای health test با CURL_CA_BUNDLE یا --cacert به این فایل هدایت کن؛ از -k استفاده نکن. صدور staging با TLS تولیدی عمومی یکی نیست.

## VM A: نصب تمیز
ابتدا صحت آرشیو را بررسی کن و تنها پس از تطبیق SHA و نسخهٔ پایدار تأییدشده ادامه بده.
```bash
printf '%s  %s\n' "$SHA" "$ARCHIVE" | sha256sum --check
cd "$STABLE_TREE"
sudo env CURL_CA_BUNDLE=/root/masi-staging-ca.pem bash install.sh --archive "$ARCHIVE" --sha256 "$SHA" --public "$LAB_PUBLIC" --panel "$LAB_PANEL" --email "$LAB_EMAIL" --ip "$LAB_IP" --check
sudo env CURL_CA_BUNDLE=/root/masi-staging-ca.pem bash install.sh --archive "$ARCHIVE" --sha256 "$SHA" --public "$LAB_PUBLIC" --panel "$LAB_PANEL" --email "$LAB_EMAIL" --ip "$LAB_IP"
sudo ms status
sudo systemctl is-active masi-english.socket masi-english.service
sudo nginx -t
sudo curl --cacert /root/masi-staging-ca.pem --resolve "$LAB_PUBLIC:443:127.0.0.1" "https://$LAB_PUBLIC/healthz"
sudo curl --cacert /root/masi-staging-ca.pem --resolve "$LAB_PANEL:443:127.0.0.1" "https://$LAB_PANEL/healthz"
sudo ms teacher
```
خروجی مورد انتظار: preflight ok؛ نصب active؛ پاسخ JSON status=ok برای دو میزبان؛ پورت داخلی 18080 در صورت آزاد بودن؛ حساب مدرس با username/email آزمایشی مانند labteacher@example.test. رمز را در گزارش یا shell history نگذار. در صورت شکست توقف کن و فقط گزارش خطا را ثبت کن. نصب اولیهٔ dev باید همچنان رد شود.

## VM B: Nginx موجود و پورت اشغال
قبل از نصب روی B:
```bash
sudo apt-get install -y nginx
sudo systemctl enable --now nginx
printf '%s\n' 'server { listen 80; server_name unrelated.example.test; return 200 "fixture-unrelated"; }' | sudo tee /etc/nginx/conf.d/lab-unrelated.conf >/dev/null
sudo nginx -t && sudo systemctl reload nginx
sudo systemd-run --unit=masi-lab-busy-port /usr/bin/python3 -m http.server 18080 --bind 127.0.0.1
curl -fsS -H 'Host: unrelated.example.test' http://127.0.0.1/
curl -fsS http://127.0.0.1:18080/ >/dev/null
```
فرمان نصب A را با IP و DNS مستقل B تکرار کن. انتظار: انتخاب 18081 یا پورت آزاد بعدی، حفظ listener پورت 18080 و میزبان unrelated، سلامت هر دو میزبان B. این VM را برای بازیابی نگه دار.

## شکست عمدی مهاجرت (فقط A، دادهٔ fixture)
```bash
sudo env CURL_CA_BUNDLE=/root/masi-staging-ca.pem /usr/bin/python3 /opt/masi-english/current/scripts/vps-lab-rollback.py --public "$LAB_PUBLIC" --panel "$LAB_PANEL" --confirm 'MASI DISPOSABLE TEST ONLY'
sudo ms status
```
انتظار: vm_migration_rollback=PASS، دادهٔ marker به fixture-before برگردد، نسخه/مسیر فعال بدون تغییر، سلامت هر دو میزبان. این تزریق شکست در transaction واقعی است، نه تست دریافت Release از اینترنت. اگر فایل تست در نسخهٔ پایدار نصب‌شده وجود ندارد، آن مرحله SKIP است.

## آپدیت، نصب مجدد و بازیابی
برای آپدیت، TAG_NEXT و SHA_NEXT باید متعلق به یک Release پایدار بالاتر و مجاز باشند:
```bash
sudo env CURL_CA_BUNDLE=/root/masi-staging-ca.pem ms update --tag "$TAG_NEXT" --sha256 "$SHA_NEXT"
sudo ms status
sudo sqlite3 /var/lib/masi-english/schedule.sqlite3 'SELECT value FROM masi_lab_probe;'
```
اگر sqlite3 CLI نصب نیست، sudo apt-get install -y sqlite3. انتظار: نسخهٔ جدید active و marker همچنان fixture-before. نصب مجدد با بستهٔ همان نسخهٔ فعال و همان دامنه‌ها باید وضعیت را گزارش کند و marker را حفظ کند. برای آزمون تغییر دامنه با DNS نادرست، دو نام جدید اختصاصی آزمایشگاه که به IP اشتباه می‌رسند را به ms domain بده؛ انتظار: رد پیش از تغییر تنظیمات، سلامت میزبان‌های قبلی.

روی A:
```bash
sudo env CURL_CA_BUNDLE=/root/masi-staging-ca.pem ms backup
```
مسیر، اندازه و SHA-256 را ثبت کن؛ فایل gpg را به روش امن به B منتقل کن. رمز را جدا و خارج از چت/GitHub نگه دار. روی B (B_ARCHIVE مسیر فایل انتقال‌یافته و B_SHA هش مستقل گزارش A):
```bash
printf '%s  %s\n' "$B_SHA" "$B_ARCHIVE" | sha256sum --check
sudo env CURL_CA_BUNDLE=/root/masi-staging-ca.pem ms restore "$B_ARCHIVE" --sha256 "$B_SHA"
sudo ms status
sudo sqlite3 /var/lib/masi-english/schedule.sqlite3 'PRAGMA integrity_check; SELECT value FROM masi_lab_probe;'
sudo sqlite3 /var/lib/masi-english/auth.sqlite3 'PRAGMA integrity_check; SELECT username FROM auth_user;'
curl -fsS -H 'Host: unrelated.example.test' http://127.0.0.1/
```
در پیام تأیید restore عبارت RESTORE MASI ENGLISH را فقط روی B موقت وارد کن. انتظار: integrity_check=ok برای هر دو DB؛ fixture-before، حساب آزمایشی A، نسخهٔ منطبق با بکاپ و دامنه‌های B حفظ شوند؛ سرویس‌های مشترک B سالم بمانند. سلامت HTTPS هر دو نام B را با CA staging بررسی کن. نتیجهٔ واقعی را با خروجی پالایش‌شده، بدون رمز و توکن، ثبت کن.
