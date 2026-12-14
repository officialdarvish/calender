# بازبینی v0.1.17
مبنای سورس: 91ba8520eb330027408b0d301bb87558f16fad3a (v0.1.16).
شواهد CI قبلی:
- Python 3.12: https://github.com/officialdarvish/calender/actions/runs/49379589159/job/151974280703
- Python 3.14: https://github.com/officialdarvish/calender/actions/runs/49379589159/job/151974280762
  قرارداد قدیمی ارسال هم‌زمان: mock حذف‌شده send_mail و کلید sent به جای accepted، عدم تنظیم SMTP_CONFIGURED و نبود رضایت/تأیید آدرس در fixture.
- مرورگر: https://github.com/officialdarvish/calender/actions/runs/49379589159/job/151974280777
  ثبت نام: fixture تنها env زمان اجرا را تغییر می‌داد در حالی که SMTP_CONFIGURED هنگام بارگذاری settings تعیین می‌شود. بازیابی باید worker و لینک reset را مصرف کند.
  چت: #lang قدیمی. محتوا: authentication_required. داشبورد: booking-row صفر. منشأ دقیق دو مورد نشست/داشبورد از لاگ پیشین ثابت نیست؛ ورود native قبل از redirect نشست را ذخیره می‌کند؛ تست حضور نشست و پاسخ API را جدا کنترل می‌کند.
- Ubuntu 24.04: https://github.com/officialdarvish/calender/actions/runs/49379589159/job/151974280766
- Ubuntu 26.04: https://github.com/officialdarvish/calender/actions/runs/49379589159/job/151974280286
  نصب اولیه PASS، قطع در seed بکاپ؛ fixture تعرفه EUR داشت، اکنون USD است. آزمون تاریخی مستقل tests/test_pricing.py محفوظ است.
بررسی چیدمان: تست موجود ورود، تقویم/رزرو، پیام‌ها، محتوا، بکاپ در دو زبان و 320/390/768/1024/1440 و zoom واقعی tab در 1440 با افزونهٔ موقت Chromium. افزونه فقط fixture است و وارد محصول نمی‌شود. نتیجهٔ اجرای تست را باید از CI جدید بخوانید؛ این فایل نتیجهٔ موفقیت زنده نیست.
تعرفه USD و عدم فعال‌سازی درگاه تازه حفظ شده است. هیچ مبلغ واقعی حدس زده نشده. قیمت اعلام‌نشده از وضعیت باز بودن تقویم مستقل است.
