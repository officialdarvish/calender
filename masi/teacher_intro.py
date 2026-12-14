"""Localized, shared public teacher introduction. No new credential claims."""
_COPY = {
  "fa": [
    "با مدرس آشنا شوید",
    "من مدرس زبان انگلیسی هستم و ۷ سال سابقهٔ تدریس به زبان‌آموزانی با پیشینه‌های فرهنگی گوناگون دارم.",
    "تا امروز با بیش از ۱۰۰ زبان‌آموز کار کرده‌ام. اگر می‌خواهید انگلیسی را برای مکالمه، کار یا تحصیل تمرین کنید، زمان‌های آزاد کلاس‌های ۲۵ یا ۵۰ دقیقه‌ای را در تقویم بررسی کنید.",
    "۷ سال",
    "سابقهٔ تدریس",
    "۱۰۰+",
    "زبان‌آموز از فرهنگ‌های گوناگون",
    "TESOL و TEFL",
    "گواهی‌های تدریس",
    "کارشناسی ارشد",
    "پیشینهٔ دانشگاهی در آموزش زبان انگلیسی",
    "مشاهدهٔ زمان‌های آزاد"
  ],
  "en": [
    "Meet your teacher",
    "I am an English teacher with 7 years of experience teaching learners from diverse cultural backgrounds.",
    "I have worked with more than 100 learners. If you want to practice English for conversation, work, or study, view available times for 25- or 50-minute lessons on the calendar.",
    "7 years",
    "Teaching experience",
    "100+",
    "Learners from diverse cultures",
    "TESOL and TEFL",
    "Teaching certifications",
    "Master’s",
    "Academic background in English language teaching",
    "View available times"
  ],
  "zh": [
    "认识你的老师",
    "我是一名英语教师，有7年教授不同文化背景学习者的经验。",
    "迄今为止，我已教授过100多名学习者。如果你想为日常交流、工作或学习练习英语，可以在日历上查看25分钟或50分钟课程的空闲时段。",
    "7年",
    "教学经验",
    "100+",
    "来自不同文化背景的学习者",
    "TESOL 和 TEFL",
    "教学资格证书",
    "硕士",
    "英语语言教学的学术背景",
    "查看空闲时段"
  ],
  "tr": [
    "Öğretmeninizle tanışın",
    "İngilizce öğretmeniyim ve farklı kültürel geçmişlerden gelen öğrencilere ders verme konusunda 7 yıllık deneyimim var.",
    "Bugüne kadar 100’den fazla öğrenciyle çalıştım. Konuşma, iş veya eğitim için İngilizce pratiği yapmak istiyorsanız takvimde 25 veya 50 dakikalık dersler için uygun saatlere göz atın.",
    "7 yıl",
    "Öğretmenlik deneyimi",
    "100+",
    "Farklı kültürlerden öğrenciler",
    "TESOL ve TEFL",
    "Öğretmenlik sertifikaları",
    "Yüksek lisans",
    "İngilizce öğretimi alanında akademik geçmiş",
    "Uygun saatleri görüntüle"
  ],
  "ru": [
    "Познакомьтесь с преподавателем",
    "Я преподаю английский язык уже 7 лет и работаю с учащимися из разных культур.",
    "За это время на моих занятиях побывали более 100 учащихся. Если вы хотите практиковать английский для общения, работы или учёбы, посмотрите в календаре свободное время для занятий продолжительностью 25 или 50 минут.",
    "7 лет",
    "Опыт преподавания",
    "100+",
    "Учащиеся из разных культур",
    "TESOL и TEFL",
    "Преподавательские сертификаты",
    "Степень магистра",
    "Академическая подготовка в области преподавания английского языка",
    "Посмотреть свободное время"
  ],
  "uk": [
    "Познайомтеся з викладачем",
    "Я викладаю англійську мову вже 7 років і працюю з учнями з різним культурним досвідом.",
    "За цей час мої заняття відвідали понад 100 учнів. Якщо ви хочете практикувати англійську для спілкування, роботи чи навчання, перегляньте в календарі вільний час для занять тривалістю 25 або 50 хвилин.",
    "7 років",
    "Досвід викладання",
    "100+",
    "Учні з різних культур",
    "TESOL і TEFL",
    "Сертифікати з викладання",
    "Магістерський ступінь",
    "Академічна підготовка з викладання англійської мови",
    "Переглянути вільний час"
  ],
  "ar": [
    "تعرّف على المدرّس",
    "أُدرّس اللغة الإنجليزية منذ ٧ سنوات، ولدي خبرة في تعليم متعلمين من خلفيات ثقافية متنوعة.",
    "عملت حتى اليوم مع أكثر من ١٠٠ متعلم. إذا أردت ممارسة الإنجليزية للمحادثة أو العمل أو الدراسة، فاطّلع في التقويم على الأوقات المتاحة لدروس مدتها ٢٥ أو ٥٠ دقيقة.",
    "٧ سنوات",
    "خبرة في التدريس",
    "١٠٠+",
    "متعلمون من ثقافات متنوعة",
    "TESOL و TEFL",
    "شهادات التدريس",
    "ماجستير",
    "خلفية أكاديمية في تعليم اللغة الإنجليزية",
    "عرض الأوقات المتاحة"
  ]
}

def introduction(lang):
    title, intro, detail, *items = _COPY[lang]
    cards = [
        {"icon": icon, "value": items[i*2], "label": items[i*2+1]}
        for i, icon in enumerate(("clock", "people", "certificate", "graduation"))
    ]
    return {"title": title, "intro": intro, "detail": detail, "cards": cards, "cta": items[-1]}
