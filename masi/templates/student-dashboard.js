const deskCopy={
 dash:['داشبورد','Dashboard','控制台','Pano','Главная','Огляд','لوحة التحكم'],
 lessons:['جلسه‌های من','My lessons','我的课程','Derslerim','Мои занятия','Мої заняття','دروسي'],
 packages:['بسته‌ها','Packages','套餐','Paketler','Пакеты','Пакети','الباقات'],
 payments:['پرداخت‌ها','Payments','付款','Ödemeler','Платежи','Платежі','المدفوعات'],
 messages:['پیام‌ها','Messages','消息','Mesajlar','Сообщения','Повідомлення','الرسائل'],
 settings:['تنظیمات','Settings','设置','Ayarlar','Настройки','Налаштування','الإعدادات'],
 home:['خانه','Home','首页','Ana sayfa','Главная','Головна','الرئيسية'],
 profile:['حساب من','My account','我的账户','Hesabım','Аккаунт','Обліковий запис','حسابي'],
 next:['جلسهٔ بعدی','Next lesson','下一节课','Sonraki ders','Следующее занятие','Наступне заняття','الدرس التالي'],
 session:['جلسهٔ انگلیسی','English lesson','英语课','İngilizce dersi','Урок английского','Урок англійської','درس الإنجليزية'],
 trial:['جلسهٔ آزمایشی','Trial lesson','试听课','Deneme dersi','Пробный урок','Пробний урок','درس تجريبي'],
 noNext:['جلسهٔ آینده‌ای رزرو نشده','No upcoming lesson','没有即将开始的课程','Yaklaşan ders yok','Нет предстоящих занятий','Немає запланованих уроків','لا يوجد درس قادم'],
 pickTime:['از تقویم زمان مناسب را پیدا کنید.','Find a time on the lesson calendar.','请在课程日历中选择合适的时间。','Ders takviminden uygun bir saat seç.','Выберите время в календаре занятий.','Оберіть час у календарі занять.','اختر وقتًا مناسبًا من تقويم الدروس.'],
 viewLesson:['جزئیات جلسه','View lesson','查看课程','Dersi görüntüle','Открыть занятие','Переглянути заняття','عرض الدرس'],
 reschedule:['جابه‌جایی','Reschedule','改期','Yeniden planla','Перенести','Перенести','إعادة الجدولة'],
 zone:['منطقهٔ زمانی نمایش','Display time zone','显示时区','Görüntülenen saat dilimi','Часовой пояс','Часовий пояс','المنطقة الزمنية للعرض'],
 buy:['مشاهدهٔ بسته‌ها','View packages','查看套餐','Paketleri gör','Посмотреть пакеты','Переглянути пакети','عرض الباقات'],
 book:['رزرو جلسه','Book a lesson','预约课程','Ders ayırt','Записаться на урок','Записатися на урок','احجز درسًا'],
 invoices:['مشاهدهٔ فاکتورها','View invoices','查看账单','Faturaları gör','Счета','Рахунки','عرض الفواتير'],
 messageTeacher:['پیام به مدرس','Message your teacher','联系老师','Öğretmenine yaz','Написать преподавателю','Написати викладачу','راسل معلمك'],
 upcoming:['جلسه‌ها و سوابق','Lessons and history','课程与记录','Dersler ve geçmiş','Занятия и история','Заняття й історія','الدروس والسجل'],
 none:['بستهٔ فعالی ندارید.','No active lesson package.','没有可用套餐。','Etkin ders paketi yok.','Нет активного пакета.','Немає активного пакета.','لا توجد باقة فعالة.'],
 unavailable:['دریافت اطلاعات انجام نشد. دوباره تلاش کنید.','Could not load. Please try again.','加载失败，请重试。','Yüklenemedi. Tekrar deneyin.','Не удалось загрузить. Повторите попытку.','Не вдалося завантажити. Спробуйте ще раз.','تعذّر التحميل. حاول مرة أخرى.'],
 loading:['در حال دریافت اطلاعات…','Loading…','正在加载…','Yükleniyor…','Загрузка…','Завантаження…','جارٍ التحميل…']
};
const desk=k=>deskCopy[k]?.[langs.indexOf(lang)]??deskCopy[k]?.[1]??'';
function deskURL(path,params={}){return path+'?'+new URLSearchParams({lang,...params})}
function paintDeskStatic(){
 el('pageTitle').textContent=desk('profile');document.querySelector('.desk-nav').setAttribute('aria-label',desk('profile'));
 document.querySelectorAll('[data-desk]').forEach(n=>{const t=desk(n.dataset.desk);if(t)n.textContent=t});
 for(const n of document.querySelectorAll('[data-desk-route]')){
  const path=n.dataset.deskRoute;
  if(['/','/book','/classes','/chat','/crypto'].includes(path))n.href=deskURL(path);
 }
}
function paintNextLesson(next,{loading=false,error=false}={}){
 const root=el('deskNextCard');if(!root)return;
 root.hidden=false;
 const title=el('deskNextTitle'),body=el('deskNextBody'),view=el('deskNextAction'),move=el('deskNextMove');
 if(el('deskNextLabel'))el('deskNextLabel').textContent=desk('next');
 const available=next&&Number.isInteger(next.id);
 title.textContent=loading?desk('loading'):error?desk('unavailable'):available?desk(next.trial?'trial':'session'):desk('noNext');
 body.textContent=available?format(next.start*1000)+' · '+next.duration+' '+tr('minute')+' · '+desk('zone')+': '+zone:loading||error?'':desk('pickTime');
 view.hidden=loading||error;
 view.textContent=desk(available?'viewLesson':'book');view.href=available?'#lesson-'+next.id:deskURL('/book');
 move.hidden=!available;move.textContent=desk('reschedule');
 move.href=available?deskURL('/book',{move_id:String(next.id)}):deskURL('/book');
}
function paintDeskCredits(data,{loading=false,error=false}={}){
 const summary=el('deskCreditSummary'),link=el('deskCreditBook');if(!summary||!link)return;
 const packages=Array.isArray(data?.packages)?data.packages:[];
 const remaining=packages.reduce((sum,p)=>sum+Math.max(0,Number(p.remaining)||0),0);
 const candidate=packages.find(p=>p.remaining>0);
 const progress=el('deskCreditProgress'), total=packages.reduce((sum,p)=>sum+Math.max(0,Number(p.count)||0),0);
 if(progress){progress.hidden=loading||error||!total;progress.max=Math.max(1,total);progress.value=remaining;progress.setAttribute('aria-label',desk('packages')+': '+remaining+' / '+total)}
 const phrase=label('جلسه باقی‌مانده','sessions left','节课剩余','ders kaldı','занятий осталось','занять залишилося','جلسة متبقية');
 summary.textContent=loading?desk('loading'):error?desk('unavailable'):remaining?remaining+' '+phrase:desk('none');
 link.hidden=loading||error;
 link.textContent=desk(candidate?'book':'buy');link.href=deskURL('/book',candidate?{credit:candidate.order_id}:{});
}
