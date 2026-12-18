const atelierWords={
 signin:['Welcome back.','Enter your email and password to continue learning.','log-in','Open my account'],
 signup:['Create your account.','Set up your profile to book and manage your English lessons.','user-round-plus','Continue to verification'],
 verifycode:['Enter your email code.','','mail-check','Verify email'],
 verified:['Your email is verified.','You can now log in and book your first lesson.','circle-check','Back to login'],
 forgotpass:['Reset your password.','Enter your account email. If it’s registered, we’ll email a reset link.','lock-keyhole','Send reset link'],
 resetcode:['Set a new password.','Choose a new password for your Masi English account.','key-round','Save new password']
};
const atelierLabels={
 sendReset:['ارسال لینک بازیابی','Send reset link','发送重置链接','Sıfırlama bağlantısı gönder','Отправить ссылку для сброса','Надіслати посилання для скидання','إرسال رابط إعادة التعيين'],
 account:['حساب زبان‌آموز','Student account','学员账号','Öğrenci hesabı','Аккаунт ученика','Обліковий запис учня','حساب الطالب'],
 recovery:['بازیابی حساب','Account recovery','找回账号','Hesap kurtarma','Восстановление аккаунта','Відновлення облікового запису','استرداد الحساب'],
 visual:['انگلیسی را با ریتم خودت یاد بگیر.','Learn at your own pace.','按自己的节奏学英语。','Kendi hızında İngilizce öğren.','Учите английский в своём темпе.','Вивчайте англійську у своєму темпі.','تعلّم الإنجليزية على وتيرتك.'],
 details:['مشخصات','Details','资料','Bilgiler','Данные','Дані','البيانات'],
 code:['کد ایمیل','Email code','邮箱验证码','E-posta kodu','Код из письма','Код з листа','رمز البريد'],
 done:['تأیید','Done','完成','Tamamlandı','Готово','Готово','تم'],
 codeThrottle:['درخواست کد بیش از حد بوده. یک دقیقه صبر کن و دوباره درخواست بده.','Too many code requests. Wait a minute before requesting a new code.','验证码请求过多。请等待一分钟后再试。','Çok fazla kod istendi. Yeni kod istemeden önce bir dakika bekleyin.','Слишком много запросов кода. Подождите минуту и запросите код снова.','Забагато запитів на код. Зачекайте хвилину й надішліть запит знову.','طلبات الرموز كثيرة. انتظر دقيقة قبل طلب رمز جديد.'],
 requestThrottle:['درخواست‌ها بیش از حد بوده. یک دقیقه صبر کن و دوباره تلاش کن.','Too many requests. Wait a minute and try again.','请求过多。请等待一分钟后再试。','Çok fazla istek yapıldı. Bir dakika bekleyip tekrar deneyin.','Слишком много запросов. Подождите минуту и повторите попытку.','Забагато запитів. Зачекайте хвилину й повторіть спробу.','طلبات كثيرة. انتظر دقيقة وحاول مرة أخرى.'],
 spam:['اگر ایمیل را در صندوق ورودی نمی‌بینی، پوشهٔ Spam را بررسی کن.','If you don’t see the email in your inbox, check your Spam folder.','如果收件箱中没有这封邮件，请检查垃圾邮件文件夹。','E-postayı gelen kutusunda görmüyorsanız spam klasörünü kontrol edin.','Если письма нет во входящих, проверьте папку «Спам».','Якщо листа немає у вхідних, перевірте папку «Спам».','إذا لم تجد الرسالة في بريدك الوارد، فتحقّق من مجلد الرسائل غير المرغوب فيها.'],
 back:['بازگشت','Back','返回','Geri','Назад','Назад','رجوع'],
 create:['ساخت حساب','Create an account','创建账号','Hesap oluştur','Создать аккаунт','Створити обліковий запис','إنشاء حساب'],
 hasCode:['کد تأیید داری؟','Already have a code?','已有验证码？','Kodunuz var mı?','Уже есть код?','Уже маєте код?','هل لديك رمز؟'],
 hasReset:['لینک بازیابی داری؟','I already have a reset link','已有重置链接','Zaten sıfırlama bağlantım var','У меня уже есть ссылка для сброса','Я вже маю посилання для відновлення','لديّ رابط لإعادة التعيين'],
 resendWait:['برای درخواست کد جدید صبر کن','Wait before requesting another code','请稍候再请求验证码','Yeni bir kod istemeden önce bekleyin','Подождите перед новым запросом кода','Зачекайте перед новим запитом коду','انتظر قبل طلب رمز جديد'],
 resend:['ارسال کد جدید','Send a new code','发送新验证码','Yeni bir kod gönder','Отправить новый код','Надіслати новий код','إرسال رمز جديد'],
 resetAgain:['درخواست لینک جدید','Request a new link','请求新链接','Yeni bağlantı iste','Запросить новую ссылку','Запросити нове посилання','اطلب رابطًا جديدًا'],
 visualNote:['کلاس‌های خصوصی، با ریتم خودت.','One-to-one lessons, at your pace.','一对一课程，按您的节奏开展。','Kendi hızınızda bire bir dersler.','Индивидуальные занятия в вашем темпе.','Індивідуальні заняття у вашому темпі.','دروس فردية بالوتيرة التي تناسبك.']
};
const atelierIntro={
 signin:['با ایمیل و رمز عبورت وارد شو.','','输入邮箱和密码登录。','E-posta ve şifrenizle giriş yapın.','Войдите с почтой и паролем.','Увійдіть за допомогою пошти й пароля.','سجّل الدخول بالبريد الإلكتروني وكلمة المرور.'],
 signup:['برای رزرو و مدیریت کلاس‌ها حساب بساز.','','创建账号以预订和管理课程。','Derslerinizi ayırtmak ve yönetmek için hesap açın.','Создайте аккаунт, чтобы записываться на уроки.','Створіть обліковий запис, щоб бронювати заняття.','أنشئ حسابًا لحجز الدروس وإدارتها.'],
 verified:['حسابت آماده است. برای رزرو وارد شو.','','账号已就绪，可以登录预订课程。','Hesabınız hazır; ders ayırtmak için giriş yapın.','Аккаунт готов. Войдите для записи на урок.','Обліковий запис готовий. Увійдіть, щоб забронювати урок.','حسابك جاهز. سجّل الدخول لحجز درس.'],
 forgotpass:['ایمیلت را وارد کن تا در صورت ثبت بودن، لینک بازیابی ارسال شود.','','输入邮箱，接收重置邮件。','Şifre sıfırlama e-postası almak için adresinizi girin.','Укажите почту для восстановления пароля.','Укажіть пошту для відновлення пароля.','أدخل بريدك الإلكتروني لاستعادة كلمة المرور.'],
 resetcode:['با لینک ایمیل، رمز عبور جدیدت را تنظیم کن.','','使用邮件里的链接设置新密码。','E-postadaki bağlantıyla yeni bir şifre belirleyin.','Установите новый пароль по ссылке из письма.','Установіть новий пароль за посиланням з листа.','استخدم رابط البريد لتعيين كلمة مرور جديدة.']
};
function authIcon(name){return el('auth-icon-'+name).content.cloneNode(true)}
