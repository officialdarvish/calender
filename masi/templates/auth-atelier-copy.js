const atelierWords={
 signin:['Welcome back.','Enter your email and password to continue learning.','log-in','A little practice.','A lot of progress.','Pick up where you left off.','Sign in'],
 signup:['Create your account.','Set up your profile to book and manage your English lessons.','user-round-plus','Good things start','with a hello.','One-to-one English lessons, at your pace.','Create account'],
 verifycode:['Check your inbox.','Enter the verification code sent to your email address.','mail-check','One step closer','to your first lesson.','It only takes a moment to verify your email.','Verify email'],
 verified:['Your email is verified.','Your account is ready. Sign in to choose your first lesson.','circle-check','Make room','for your next chapter.','Your English journey starts here.','Go to sign in'],
 forgotpass:['Forgot your password?','Enter your account email and we’ll send a reset email if it’s registered.','lock-keyhole','A fresh start,','right where you are.','Get back to learning at your own pace.','Send reset link'],
 resetcode:['Choose a new password.','Use the reset link from your email to set a new password.','key-round','Back to what','you came to learn.','Finish resetting your password to sign in.','Save new password']
};
const atelierLabels={
 account:['حساب زبان‌آموز','Student account','学员账号','Öğrenci hesabı','Аккаунт ученика','Обліковий запис учня','حساب الطالب'],
 recovery:['بازیابی حساب','Account recovery','找回账号','Hesap kurtarma','Восстановление аккаунта','Відновлення облікового запису','استرداد الحساب'],
 visual:['انگلیسی را با ریتم خودت یاد بگیر.','Learn at your own pace.','按自己的节奏学英语。','Kendi hızında İngilizce öğren.','Учите английский в своём темпе.','Вивчайте англійську у своєму темпі.','تعلّم الإنجليزية على وتيرتك.'],
 details:['مشخصات','Details','资料','Bilgiler','Данные','Дані','البيانات'],
 code:['کد ایمیل','Email code','邮箱验证码','E-posta kodu','Код из письма','Код з листа','رمز البريد'],
 done:['تأیید','Done','完成','Tamamlandı','Готово','Готово','تم'],
 spam:['ایمیل نرسیده؟ قبل از درخواست دوباره، پوشهٔ Spam را بررسی کن.','No email yet? Check Spam before requesting another one.','没收到邮件？重新发送前请查看垃圾邮件。','E-posta gelmedi mi? Yeniden istemeden önce spam klasörünü kontrol edin.','Нет письма? Перед повторным запросом проверьте папку «Спам».','Не отримали листа? Перед повторним запитом перевірте папку «Спам».','لم تصلك الرسالة؟ تحقّق من مجلد الرسائل غير المرغوب فيها قبل إعادة الطلب.']
};
const atelierIntro={
 signin:['با ایمیل و رمز عبورت وارد شو.','','输入邮箱和密码登录。','E-posta ve şifrenizle giriş yapın.','Войдите с почтой и паролем.','Увійдіть за допомогою пошти й пароля.','سجّل الدخول بالبريد الإلكتروني وكلمة المرور.'],
 signup:['برای رزرو و مدیریت کلاس‌ها حساب بساز.','','创建账号以预订和管理课程。','Derslerinizi ayırtmak ve yönetmek için hesap açın.','Создайте аккаунт, чтобы записываться на уроки.','Створіть обліковий запис, щоб бронювати заняття.','أنشئ حسابًا لحجز الدروس وإدارتها.'],
 verifycode:['کد تأیید ارسال‌شده به ایمیلت را وارد کن.','','输入发送到邮箱的验证码。','E-postanıza gönderilen doğrulama kodunu girin.','Введите код подтверждения из письма.','Введіть код підтвердження з листа.','أدخل رمز التحقق المرسل إلى بريدك.'],
 verified:['حسابت آماده است. برای رزرو وارد شو.','','账号已就绪，可以登录预订课程。','Hesabınız hazır; ders ayırtmak için giriş yapın.','Аккаунт готов. Войдите для записи на урок.','Обліковий запис готовий. Увійдіть, щоб забронювати урок.','حسابك جاهز. سجّل الدخول لحجز درس.'],
 forgotpass:['ایمیلت را وارد کن تا در صورت ثبت بودن، لینک بازیابی ارسال شود.','','输入邮箱，接收重置邮件。','Şifre sıfırlama e-postası almak için adresinizi girin.','Укажите почту для восстановления пароля.','Укажіть пошту для відновлення пароля.','أدخل بريدك الإلكتروني لاستعادة كلمة المرور.'],
 resetcode:['با لینک ایمیل، رمز عبور جدیدت را تنظیم کن.','','使用邮件里的链接设置新密码。','E-postadaki bağlantıyla yeni bir şifre belirleyin.','Установите новый пароль по ссылке из письма.','Установіть новий пароль за посиланням з листа.','استخدم رابط البريد لتعيين كلمة مرور جديدة.']
};
function authIcon(name){return el('auth-icon-'+name).content.cloneNode(true)}
