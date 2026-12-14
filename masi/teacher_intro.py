"""Localized public teacher introduction with supplied teaching philosophy and existing credential cards."""
_COPY = {
  "fa": [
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

_INTRO = {
  "en": [
    "A Little About Me",
    "Hi there🤗",
    "I'm Masi. A certified English teacher.",
    "Teaching English is more than just a profession to me. I'm passionate about helping you become confident, independent English speakers and making your learning practical and enjoyable.",
    "You will",
    [
      "Learn meaningful and practical English",
      "Learn real-life English",
      "Feel free to make mistakes",
      "Feel proud of your progress"
    ],
    "You won't",
    [
      "Memorize endless lists of vocabulary",
      "Passively listen to explanations"
    ],
    "Let's start today.",
    "There will always be another tomorrow."
  ],
  "fa": [
    "کمی درباره من",
    "سلام 🤗",
    "من مسی هستم؛ مدرس زبان انگلیسی با مدرک معتبر تدریس.",
    "تدریس زبان انگلیسی برای من فراتر از یک حرفه است. با اشتیاق به شما کمک می‌کنم تا با اعتمادبه‌نفس و مستقل به انگلیسی صحبت کنید و یادگیری‌تان کاربردی و لذت‌بخش باشد.",
    "در کلاس‌های من",
    [
      "انگلیسی معنادار و کاربردی یاد می‌گیرید",
      "انگلیسی مورد استفاده در زندگی واقعی را یاد می‌گیرید",
      "بدون نگرانی اشتباه می‌کنید",
      "به پیشرفت خود افتخار می‌کنید"
    ],
    "قرار نیست",
    [
      "فهرست‌های بی‌پایان واژگان را حفظ کنید",
      "فقط به توضیحات گوش دهید، بدون اینکه مشارکت کنید"
    ],
    "بیایید از همین امروز شروع کنیم.",
    "همیشه فردای دیگری وجود خواهد داشت."
  ],
  "zh": [
    "关于我的一点介绍",
    "你好🤗",
    "我是 Masi，一名持有教学资格证书的英语教师。",
    "对我来说，英语教学不仅仅是一份职业。我热衷于帮助你成为自信、独立的英语使用者，让你的学习实用而愉快。",
    "你将",
    [
      "学习有意义且实用的英语",
      "学习真实生活中的英语",
      "不怕犯错",
      "为自己的进步感到自豪"
    ],
    "你不需要",
    [
      "背诵无穷无尽的单词表",
      "被动地听讲解"
    ],
    "让我们今天就开始吧。",
    "明天总还会有另一个明天。"
  ],
  "tr": [
    "Biraz Kendimden Bahsedeyim",
    "Merhaba 🤗",
    "Ben Masi, sertifikalı bir İngilizce öğretmeniyim.",
    "İngilizce öğretmek benim için bir meslekten çok daha fazlası. Kendine güvenen, bağımsız İngilizce konuşan bireyler olmanıza yardımcı olmak ve öğrenme sürecinizi pratik ve keyifli hâle getirmek benim tutkum.",
    "Sizi neler bekliyor?",
    [
      "Anlamlı ve pratik İngilizce öğreneceksiniz",
      "Gerçek hayatta kullanılan İngilizceyi öğreneceksiniz",
      "Hata yapmaktan çekinmeyeceksiniz",
      "İlerlemenizle gurur duyacaksınız"
    ],
    "Neler yapmayacaksınız?",
    [
      "Bitmek bilmeyen kelime listelerini ezberlemeyeceksiniz",
      "Açıklamaları pasif bir şekilde dinlemeyeceksiniz"
    ],
    "Bugün başlayalım.",
    "Her zaman bir başka yarın olacak."
  ],
  "ru": [
    "Немного обо мне",
    "Привет 🤗",
    "Я Маси, сертифицированный преподаватель английского языка.",
    "Преподавание английского для меня больше, чем просто профессия. Я с увлечением помогаю вам уверенно и самостоятельно говорить по-английски и делаю обучение практичным и увлекательным.",
    "Вы будете",
    [
      "Изучать осмысленный и практичный английский",
      "Изучать английский для реальной жизни",
      "Не бояться ошибок",
      "Гордиться своими успехами"
    ],
    "Вам не придётся",
    [
      "Заучивать бесконечные списки слов",
      "Пассивно слушать объяснения"
    ],
    "Давайте начнём сегодня.",
    "Всегда найдётся ещё одно завтра."
  ],
  "uk": [
    "Трохи про мене",
    "Привіт 🤗",
    "Я Масі, сертифікована викладачка англійської мови.",
    "Викладання англійської для мене — більше, ніж просто професія. Я з ентузіазмом допомагаю вам упевнено й самостійно спілкуватися англійською та роблю навчання практичним і приємним.",
    "Ви будете",
    [
      "Вивчати змістовну й практичну англійську",
      "Вивчати англійську для реального життя",
      "Не боятися помилок",
      "Пишатися своїм прогресом"
    ],
    "Вам не доведеться",
    [
      "Заучувати нескінченні списки слів",
      "Пасивно слухати пояснення"
    ],
    "Почнімо сьогодні.",
    "Завжди буде ще одне завтра."
  ],
  "ar": [
    "نبذة قصيرة عني",
    "مرحبًا 🤗",
    "أنا ماسي، معلّمة لغة إنجليزية معتمدة.",
    "تدريس اللغة الإنجليزية بالنسبة إليّ أكثر من مجرد مهنة. يملؤني الشغف بمساعدتك على التحدث بالإنجليزية بثقة واستقلالية، وجعل تعلّمك عمليًا وممتعًا.",
    "سوف",
    [
      "تتعلّم الإنجليزية الهادفة والعملية",
      "تتعلّم الإنجليزية المستخدمة في الحياة اليومية",
      "تشعر بالراحة عند ارتكاب الأخطاء",
      "تشعر بالفخر بتقدّمك"
    ],
    "لن تضطر إلى",
    [
      "حفظ قوائم لا تنتهي من المفردات",
      "الاستماع إلى الشروحات بشكل سلبي"
    ],
    "لنبدأ اليوم.",
    "سيكون هناك دائمًا غدٌ آخر."
  ]
}

def introduction(lang):
    title, greeting, intro, detail, will_title, will, wont_title, wont, closing, closing_detail = _INTRO[lang]
    items = _COPY[lang]
    cards = [
        {"icon": icon, "value": items[i*2], "label": items[i*2+1]}
        for i, icon in enumerate(("clock", "people", "certificate", "graduation"))
    ]
    return {"title": title, "greeting": greeting, "intro": intro, "detail": detail,
            "will_title": will_title, "will": will, "wont_title": wont_title, "wont": wont,
            "closing": closing, "closing_detail": closing_detail, "cards": cards, "cta": items[-1]}
