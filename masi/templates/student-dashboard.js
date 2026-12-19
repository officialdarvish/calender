{% include "lesson-calendar-date.js" %}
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
function deskLessonWhen(start){
 const calendar=lang==='fa'?'persian':'gregory';
 const value=new Date(start);
 const primary=new Intl.DateTimeFormat(locales[lang],{calendar,timeZone:zone,year:'numeric',month:'long',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23',numberingSystem:'latn'}).format(value);
 return primary+' · '+lessonDateNote(value,null,zone,lang,locales[lang],calendar);
}
function paintNextLesson(next,{loading=false,error=false}={}){
 const root=el('deskNextCard');if(!root)return;
 root.hidden=false;
 const title=el('deskNextTitle'),body=el('deskNextBody'),view=el('deskNextAction'),move=el('deskNextMove');
 if(el('deskNextLabel'))el('deskNextLabel').textContent=desk('next');
 const available=next&&Number.isInteger(next.id);
 title.textContent=loading?desk('loading'):error?desk('unavailable'):available?desk(next.trial?'trial':'session'):desk('noNext');
 body.textContent=available?deskLessonWhen(next.start*1000)+' · '+next.duration+' '+tr('minute')+' · '+desk('zone')+': '+zone:loading||error?'':desk('pickTime');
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
Object.assign(deskCopy,{
 paymentIntro:['وضعیت فاکتورهای اخیر تتر را دنبال کنید.','Track your recent USDT invoices.','跟踪近期 USDT 账单。','Son USDT faturalarını takip et.','Следите за последними счетами USDT.','Відстежуйте останні рахунки USDT.','تابع فواتير USDT الأخيرة.'],
 messageIntro:['گفت‌وگوی خصوصی با مدرس و تنظیمات اعلان.','Your private conversation and notification preferences.','与老师的私聊和通知设置。','Özel görüşmen ve bildirim ayarların.','Личная беседа с преподавателем и настройки уведомлений.','Приватна розмова з викладачем і налаштування сповіщень.','محادثتك الخاصة وإعدادات التنبيهات.'],
 lessonsIntro:['جلسه‌های آینده و سابقهٔ کلاس‌ها.','Upcoming lessons and class history.','即将开始的课程及历史。','Yaklaşan dersler ve ders geçmişi.','Предстоящие уроки и история занятий.','Майбутні уроки та історія занять.','الدروس القادمة وسجل الدروس.'],
 packagesIntro:['اعتبار و جزئیات بسته‌های خریداری‌شده.','Booking credits and details of your purchased packages.','购买的套餐详情与预约次数。','Satın aldığın paketlerin ayrıntıları ve ders hakların.','Остаток занятий и детали купленных пакетов.','Залишок занять і деталі придбаних пакетів.','رصيد الدروس وتفاصيل الباقات المشتراة.'],
 settingsIntro:['زبان، ساعت نمایش و اعلان‌ها را تنظیم کنید.','Choose your language, display time zone and notifications.','设置语言、显示时区和通知。','Dil, saat dilimi ve bildirimlerini ayarla.','Выберите язык, часовой пояс и уведомления.','Оберіть мову, часовий пояс і сповіщення.','اختر اللغة والمنطقة الزمنية والتنبيهات.'],
 settingsLanguage:['زبان','Language','语言','Dil','Язык','Мова','اللغة'],
 notificationSettings:['تنظیمات اعلان ایمیلی','Email notification settings','邮件通知设置','E-posta bildirim ayarları','Настройки уведомлений по почте','Налаштування сповіщень поштою','إعدادات تنبيهات البريد'],
 filterAll:['همه','All','全部','Tümü','Все','Усі','الكل'],
 filterNext:['آینده','Upcoming','即将开始','Yaklaşan','Предстоящие','Майбутні','القادمة'],
 filterPast:['گذشته','Past','已结束','Geçmiş','Прошедшие','Минулі','السابقة'],
 emptyFuture:['کلاس آینده‌ای ندارید.','No upcoming lessons.','没有即将开始的课程。','Yaklaşan dersiniz yok.','Нет предстоящих уроков.','Немає майбутніх занять.','لا توجد دروس قادمة.'],
 emptyPast:['کلاس پایان‌یافته‌ای ندارید.','No past lessons.','没有已结束的课程。','Geçmiş dersiniz yok.','Нет прошедших уроков.','Немає минулих занять.','لا توجد دروس سابقة.'],
 emptyCancelled:['کلاس لغوشده‌ای ندارید.','No cancelled lessons.','没有已取消的课程。','İptal edilmiş dersiniz yok.','Нет отменённых уроков.','Немає скасованих занять.','لا توجد دروس ملغاة.'],
 inProgress:['در حال برگزاری','In progress','进行中','Devam ediyor','Идёт урок','Заняття триває','جارٍ الآن'],
 zoneDefault:['منطقهٔ زمانی پیش‌فرض','Default time zone','默认时区','Varsayılan saat dilimi','Часовой пояс по умолчанию','Часовий пояс за замовчуванням','المنطقة الزمنية الافتراضية'],
 zoneTab:['فقط در این زبانه ذخیره شد.','Saved only in this tab.','仅保存在此标签页中。','Yalnızca bu sekmede kaydedildi.','Сохранено только в этой вкладке.','Збережено лише в цій вкладці.','حُفظ في علامة التبويب هذه فقط.'],
 zonePage:['ذخیره نشد. فقط در همین صفحه اعمال می‌شود.','Not saved. Applies only to this page.','未保存。仅适用于当前页面。','Kaydedilmedi. Yalnızca bu sayfada geçerli.','Не сохранено. Только для этой страницы.','Не збережено. Лише для цієї сторінки.','لم يتم الحفظ. يسري على هذه الصفحة فقط.'],
 zoneLocal:['روی همین مرورگر ذخیره می‌شود.','Saved in this browser.','保存在此浏览器中。','Bu tarayıcıya kaydedilir.','Сохраняется в этом браузере.','Зберігається в цьому браузері.','يُحفظ في هذا المتصفح.'],
 filterCancelled:['لغوشده','Cancelled','已取消','İptal','Отменённые','Скасовані','الملغاة'],
 paymentPending:['در انتظار یا بررسی','Pending or in review','待支付或审核','Bekliyor veya inceleniyor','Ожидают или на проверке','Очікують або перевіряються','قيد الانتظار أو المراجعة'],
 paymentPaid:['تأییدشده','Confirmed','已确认','Onaylandı','Подтверждённые','Підтверджені','المؤكدة'],
 noInvoices:['فاکتور تتر ندارید.','No USDT invoices yet.','暂无 USDT 账单。','Henüz USDT faturası yok.','Счетов USDT пока нет.','Рахунків USDT ще немає.','لا توجد فواتير USDT بعد.']
});
let deskLessonRows=[],deskLessonFilter='all',deskLessonLoaded=false,deskPaymentRows=null,deskPaymentFailed=false,deskPaymentPromise=null;
function deskNode(tag,value){const n=document.createElement(tag);if(value!==undefined)n.textContent=value;return n}
function setDeskFilter(filter){
 if(!['all','future','past','cancelled'].includes(filter))return;
 deskLessonFilter=filter;
 for(const n of el('deskLessonFilters').querySelectorAll('[data-filter]'))n.setAttribute('aria-pressed',String(n.dataset.filter===filter));
 if(deskLessonLoaded)renderDeskLessons();
}
function deskLessonState(item,now){
 if(item.cancelled)return 'cancelled';
 const start=item.start*1000;
 if(start>now)return 'future';
 return start+item.duration*60000<=now?'past':'in-progress';
}
function renderDeskLessons(){
 const root=el('mineRows'),now=Date.now();
 root.replaceChildren();
 const sorted=[...deskLessonRows].sort((a,b)=>a.start-b.start);
 const next=sorted.find(item=>!item.cancelled&&item.start*1000>now);
 paintNextLesson(next);
 const visible=sorted.filter(item=>deskLessonFilter==='all'||deskLessonState(item,now)===deskLessonFilter);
 const emptyKey={future:'emptyFuture',past:'emptyPast',cancelled:'emptyCancelled'}[deskLessonFilter];
 if(!visible.length){root.append(deskNode('p',emptyKey?desk(emptyKey):tr('emptyMine')));return}
 for(const item of visible){
  const row=deskNode('article');row.id='lesson-'+item.id;row.tabIndex=-1;row.className='listrow ri-class-row';
  if(item===next)row.classList.add('ri-class-next');
  const detail=deskNode('div');detail.className='desk-class-detail';
  const date=deskNode('time',deskLessonWhen(item.start*1000));date.dateTime=new Date(item.start*1000).toISOString();
  detail.append(date,deskNode('span',item.duration+' '+tr('minute')+' · '+(item.trial?pt('free'):priceText(item.price))+' · '+tr(item.attendance)));
  const state=deskNode('span',deskLessonState(item,now)==='in-progress'?desk('inProgress'):tr(item.cancelled?'cancelled':'confirmedStatus'));
  state.className='desk-lesson-status';state.dataset.cancelled=String(Boolean(item.cancelled));row.append(detail,state);
  if(item.reminder_due){const note=deskNode('p',tr('reminder')+' · '+format(item.start*1000));note.className='notice';row.append(note)}
  if(item.meeting_url&&!item.cancelled){const link=deskNode('a',label('لینک خصوصی جلسه','Private meeting link','私人会议链接','Özel toplantı bağlantısı','Личная ссылка на урок','Приватне посилання на урок','رابط الاجتماع الخاص'));link.href=item.meeting_url;link.target='_blank';link.rel='noopener noreferrer';row.append(link)}
  if(!item.cancelled&&item.start*1000>now){
   row.append(button(tr('cancel'),async()=>{if(!confirm(tr('cancel')+'?'))return;try{await api('/api/bookings/'+item.id+'/cancel',{});await loadMine()}catch(e){notice(authError(e))}}));
   row.append(button(tr('move'),()=>{location.assign(deskURL('/book',{move_id:String(item.id)}))}));
  }
  if(item.attendance==='pending')for(const answer of ['held','notheld'])row.append(button(tr(answer),async()=>{try{await api('/api/bookings/'+item.id+'/attendance',{answer});await loadMine()}catch(e){notice(authError(e))}}));
  root.append(row);
 }
}
function paintDeskPayments(){
 const root=el('deskPaymentCounts');root.replaceChildren();
 if(deskPaymentRows===null||!deskPaymentRows.length){
  root.append(deskNode('p',desk(deskPaymentFailed?'unavailable':deskPaymentRows===null?'loading':'noInvoices')));return;
 }
 const pending=deskPaymentRows.filter(x=>x.order?.payment_state==='review'||x.order?.state==='held').length;
 const confirmed=deskPaymentRows.filter(x=>x.order?.state==='confirmed'&&x.order?.payment_state==='paid').length;
 for(const [key, count] of [['paymentPending',pending],['paymentPaid',confirmed]]){
  const metric=deskNode('div');metric.append(deskNode('strong',String(count)),deskNode('span',desk(key)));root.append(metric);
 }
}
function loadDeskPayments(refresh=false){
 if(refresh)deskPaymentPromise=null;
 if(!deskPaymentPromise){
  const req=api('/api/crypto');
  deskPaymentPromise=req;
  req.then(data=>{if(deskPaymentPromise!==req)return;deskPaymentRows=(data.orders||[]).filter(x=>x.invoice);deskPaymentFailed=false;paintDeskPayments()})
     .catch(()=>{if(deskPaymentPromise!==req)return;deskPaymentRows=null;deskPaymentFailed=true;paintDeskPayments()});
 }
}
function markDeskSection(){
 const target=location.hash;
 for(const link of document.querySelectorAll('.desk-nav a[href^="#"]')){
  const current=link.hash===target||(!target&&link.hash==='#deskHome');
  if(current)link.setAttribute('aria-current',target?'location':'page');else link.removeAttribute('aria-current');
 }
}
function paintDeskSettings(){
 const language=el('deskLanguage'),zones=el('deskZone');
 language.value=lang;language.setAttribute('aria-label',desk('settingsLanguage'));
 zones.replaceChildren();zones.setAttribute('aria-label',desk('zone'));
 const local=Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC';
 for(const item of new Set([zone,local,'Asia/Tehran','Europe/Helsinki','UTC',...(Intl.supportedValuesOf?.('timeZone')||[])])){
  zones.add(new Option(item,item));
 }
 zones.value=zone;
 el('deskZoneLocal').textContent=desk(zoneStorage);
 el('deskNoticeSettings').href=deskURL('/chat')+'#mailPrefs';
 el('deskLessonFilters').setAttribute('aria-label',desk('lessons'));
 markDeskSection();
}
el('deskLanguage').onchange=()=>{
 el('lang').value=el('deskLanguage').value;
 el('lang').dispatchEvent(new Event('change'));
};
el('deskZone').onchange=()=>{
 try{
  const next=el('deskZone').value;new Intl.DateTimeFormat('en',{timeZone:next});zone=next;
  zoneStorage='zonePage';
  for(const storage of ['sessionStorage','localStorage'])try{
   window[storage].setItem('masi-zone',zone);
   if(window[storage].getItem('masi-zone')===zone)zoneStorage=storage==='localStorage'?'zoneLocal':'zoneTab';
  }catch{}
  el('deskZoneLocal').textContent=desk(zoneStorage);
 }catch{}
 if(deskLessonLoaded)renderDeskLessons();
 loadCredits(deskRequest).catch(()=>{});
};
el('deskLessonFilters').addEventListener('click',event=>{const target=event.target.closest('button[data-filter]');if(target)setDeskFilter(target.dataset.filter)});
el('deskNextAction').addEventListener('click',()=>{if(deskLessonFilter!=='all')setDeskFilter('all')});
window.addEventListener('hashchange',markDeskSection);
