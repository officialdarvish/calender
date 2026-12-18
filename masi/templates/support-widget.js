(() => {
  const box=document.querySelector('#masi-support');
  if(!box)return;
  const words={
    en:['Student support','How can we help?','Start a conversation','Send us a question','Help and contact','Back','Name','Email','Subject','Message','Support messages may be relayed via Telegram. Don’t include passwords or payment details.','Send message','Close','Message sent. Replies appear here.','Could not connect. Your draft is still here.','Support','Conversation closed','Try again','Screenshot, optional (max 512 KB)','Download screenshot','Choose a PNG, JPEG or WebP up to 512 KB.','Email me about an unread reply (verified email only)'],
    fa:['پشتیبانی زبان‌آموزان','چطور می‌تونیم کمک کنیم؟','شروع گفت‌وگو','ارسال سؤال','راهنما و تماس','بازگشت','نام','ایمیل','موضوع','پیام','ممکن است پیام پشتیبانی از طریق تلگرام به مدیر برسد. رمز عبور یا اطلاعات پرداخت را نفرستید.','ارسال پیام','بستن','پیام ثبت شد. پاسخ همین‌جا نمایش داده می‌شود.','ارتباط برقرار نشد. متن شما هنوز اینجاست.','پشتیبانی','گفت‌وگو بسته شده','تلاش دوباره','تصویر یا اسکرین‌شات (اختیاری، تا ۵۱۲ کیلوبایت)','دانلود اسکرین‌شات','یک تصویر PNG، JPEG یا WebP تا ۵۱۲ کیلوبایت انتخاب کنید.','پاسخ خوانده‌نشده را ایمیل کن (فقط ایمیل تأییدشده)'],
    ar:['دعم الطلاب','كيف يمكننا مساعدتك؟','ابدأ محادثة','أرسل سؤالاً','المساعدة والتواصل','رجوع','الاسم','البريد الإلكتروني','الموضوع','الرسالة','قد تُرسل رسالة الدعم إلى المسؤول عبر تيليغرام. لا ترسل كلمات المرور أو بيانات الدفع.','إرسال الرسالة','إغلاق','تم الإرسال. ستظهر الردود هنا.','تعذر الاتصال. مسودتك ما زالت هنا.','الدعم','المحادثة مغلقة','حاول مرة أخرى','لقطة شاشة اختيارية (حد أقصى 512 كيلوبايت)','تنزيل لقطة الشاشة','اختر صورة PNG أو JPEG أو WebP حتى 512 كيلوبايت.','أرسل تنبيهاً عن الرد غير المقروء (لبريد موثّق فقط)'],
    zh:['学员支持','需要什么帮助？','开始对话','提交问题','帮助与联系','返回','姓名','电子邮箱','主题','消息','客服消息可能通过 Telegram 转发。请勿发送密码或付款信息。','发送消息','关闭','消息已发送，回复将显示在这里。','连接失败，草稿已保留。','客服','对话已关闭','重试','截图（可选，最多 512 KB）','下载截图','请选择不超过 512 KB 的 PNG、JPEG 或 WebP 图片。','邮件通知未读回复（仅限已验证邮箱）'],
    tr:['Öğrenci desteği','Nasıl yardımcı olabiliriz?','Sohbet başlat','Soru gönder','Yardım ve iletişim','Geri','Ad','E-posta','Konu','Mesaj','Destek mesajı Telegram üzerinden yöneticiye iletilebilir. Şifre veya ödeme bilgisi göndermeyin.','Mesaj gönder','Kapat','Mesaj gönderildi. Yanıtlar burada görünür.','Bağlantı kurulamadı. Taslağınız burada.','Destek','Sohbet kapatıldı','Tekrar dene','Ekran görüntüsü, isteğe bağlı (en fazla 512 KB)','Ekran görüntüsünü indir','512 KB’a kadar PNG, JPEG veya WebP seçin.','Okunmamış yanıtı e-postayla bildir (yalnızca doğrulanmış adres)'],
    ru:['Поддержка учащихся','Чем мы можем помочь?','Начать беседу','Задать вопрос','Помощь и контакты','Назад','Имя','Эл. почта','Тема','Сообщение','Сообщение может быть передано через Telegram. Не отправляйте пароли или платёжные данные.','Отправить','Закрыть','Сообщение отправлено. Ответы появятся здесь.','Нет связи. Черновик сохранён здесь.','Поддержка','Беседа закрыта','Повторить','Снимок экрана, необязательно (до 512 КБ)','Скачать снимок','Выберите PNG, JPEG или WebP до 512 КБ.','Сообщить о непрочитанном ответе (только на проверенный адрес)'],
    uk:['Підтримка учнів','Як ми можемо допомогти?','Почати розмову','Поставити запитання','Допомога й контакти','Назад','Ім’я','Ел. пошта','Тема','Повідомлення','Повідомлення можуть пересилатися через Telegram. Не надсилайте паролі чи платіжні дані.','Надіслати','Закрити','Повідомлення надіслано. Відповіді з’являться тут.','Немає зв’язку. Чернетка залишилася.','Підтримка','Розмову закрито','Спробувати знову','Знімок екрана, необов’язково (до 512 КБ)','Завантажити знімок','Виберіть PNG, JPEG або WebP до 512 КБ.','Сповістити про непрочитану відповідь (лише на перевірену адресу)']
  };
  const labels=['support','hello','chat','question','faq','back','name','email','subject','message','notice','send','close','sent','error','launch','closed','retry','attachment','download','badfile','alert'];
  const inlineWords={
    en:['Send us a message','For questions about lessons and packages.','Add a screenshot','Optional','New message'],
    fa:['برای ما پیام بفرست','برای سؤال‌های مربوط به کلاس‌ها و پکیج‌ها.','افزودن اسکرین‌شات','اختیاری','پیام جدید'],
    ar:['أرسل إلينا رسالة','للأسئلة حول الدروس والباقات.','أضف لقطة شاشة','اختياري','رسالة جديدة'],
    zh:['给我们留言','欢迎咨询课程和套餐。','添加截图','可选','新消息'],
    tr:['Bize mesaj gönder','Dersler ve paketlerle ilgili sorular için.','Ekran görüntüsü ekle','İsteğe bağlı','Yeni mesaj'],
    ru:['Напишите нам','Для вопросов об уроках и пакетах.','Добавить снимок экрана','Необязательно','Новое сообщение'],
    uk:['Напишіть нам','Для запитань про заняття й пакети.','Додати знімок екрана','Необов’язково','Нове повідомлення']
  };
  const inline=box.dataset.inline==='1';
  const q=(id)=>box.querySelector('#ms-help-'+id), dialog=q('dialog'), launcher=box.querySelector('button.ms-help-launch'), form=q('form');
  let view='',lang='en',t={},ticket=null,tickets=[],pending=false,loading=false,timer,token=null,retryKey=null,lastDraft=null,rendered='';
  const getLang=()=>{const l=document.documentElement.lang||box.dataset.locale;return words[l]?l:box.dataset.locale||'en';};
  function localize(){
    lang=getLang();
    t=Object.fromEntries(labels.map((label,i)=>[label,(words[lang]||words.en)[i]]));
    [t.inlineTitle,t.inlineNote,t.addAttachment,t.optional,t.newMessage]=inlineWords[lang]||inlineWords.en;
    box.dir=['fa','ar'].includes(lang)?'rtl':'ltr';
    launcher?.setAttribute('aria-label',t.launch);
    q('close')?.setAttribute('aria-label',t.close);
    if(q('contact'))q('contact').href='/'+lang+'/support/';
    if(inline)q('back').querySelector('[data-help]').dataset.help='newMessage';
    box.querySelectorAll('[data-help]').forEach(node=>node.textContent=t[node.dataset.help]);
    if(inline||view)q('section').textContent=inline?t.inlineTitle:t[view];
  }
  async function json(path,opts){
    const res=await fetch(path,{credentials:'same-origin',cache:'no-store',...opts});
    if(!res.ok)throw Error('request');
    return await res.json();
  }
  function markUsed(){try{localStorage.setItem('masi-help-used','1');}catch(_){}}
  function used(){try{return localStorage.getItem('masi-help-used')==='1';}catch(_){return false;}}
  function refreshView(){
    const current=tickets.find(row=>String(row.id)===String(ticket));
    const signature=JSON.stringify([lang,ticket,tickets]);
    if(signature===rendered)return;
    rendered=signature;
    q('threads').replaceChildren();
    tickets.forEach(row=>{
      const button=document.createElement('button');
      button.type='button';
      button.textContent=row.subject||('#'+row.id);
      if(String(row.id)===String(ticket))button.setAttribute('aria-current','true');
      button.addEventListener('click',()=>{ticket=row.id;q('status').textContent='';refreshView();markRead();});
      q('threads').append(button);
    });
    q('history').replaceChildren();
    (current?.messages||[]).forEach(message=>{
      const p=document.createElement('p');p.dir='auto';p.dataset.role=message.role;
      p.textContent=message.text;q('history').append(p);
      if(/^\/api\/support\/attachment\/[a-f0-9]{24,64}$/.test(message.attachment?.url||'')){
        const download=document.createElement('a');download.href=message.attachment.url;download.download='';
        download.textContent=t.download;q('history').append(download);
      }
    });
    if(current)q('history').scrollTop=q('history').scrollHeight;
    q('details').hidden=Boolean(current);
    if(inline)q('back').hidden=!current;
    const closed=current?.status==='closed'||current?.closed===true;
    form.hidden=Boolean(closed);
    if(closed)q('status').textContent=t.closed;
    const unread=tickets.reduce((n,row)=>n+Math.max(0,Number(row.unread)||0),0);
    if(q('unread')){q('unread').hidden=unread===0;q('unread').textContent=unread>99?'99+':String(unread);}
  }
  async function loadTickets(showError){
    if(loading||document.hidden)return;
    loading=true;
    try {
      const result=await json('/api/support');
      if(result.csrf)token=result.csrf;
      tickets=Array.isArray(result.tickets)?result.tickets:[];
      if(view==='chat'&&ticket===null&&tickets.length)ticket=tickets[0].id;
      refreshView();q('retry').hidden=true;
      await markRead();
      if(q('status').textContent===t.error)q('status').textContent='';
    }catch(_){if(showError&&view){q('status').textContent=t.error;q('retry').hidden=false;}}
    finally{loading=false;}
  }
  let marking=false;
  async function markRead(){
    const current=tickets.find(row=>String(row.id)===String(ticket));
    if(!view||(!inline&&!dialog?.open)||!token||!current?.unread||marking)return;
    marking=true;
    try{
      const data=await json('/api/support',{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':token},body:JSON.stringify({read_ticket_id:String(ticket)})});
      if(Array.isArray(data.tickets)){tickets=data.tickets;refreshView();}
    }catch(_){}finally{marking=false;}
  }
  function select(kind){
    view=kind;ticket=kind==='chat'?tickets[0]?.id??null:null;
    q('home').hidden=true;q('inbox').hidden=false;q('status').textContent='';
    q('section').textContent=t[kind];q('back').focus();rendered='';
    refreshView();loadTickets(true);
  }
  const quotes={
    en:['Custom package quote','Hi! How much would {n} lessons of {m} minutes each cost?'],
    fa:['استعلام قیمت پکیج سفارشی','سلام! هزینهٔ {n} جلسهٔ {m} دقیقه‌ای چقدر می‌شود؟'],
    ar:['سعر باقة مخصّصة','مرحبًا! كم تبلغ تكلفة {n} دروس مدة كل منها {m} دقيقة؟'],
    zh:['定制套餐询价','您好！{n} 节课、每节 {m} 分钟的套餐多少钱？'],
    tr:['Özel ders paketi fiyatı','Merhaba! Her biri {m} dakika süren {n} dersin ücreti ne kadar?'],
    ru:['Цена индивидуального пакета','Здравствуйте! Сколько будут стоить {n} занятий по {m} минут?'],
    uk:['Ціна індивідуального пакета','Вітаю! Скільки коштуватимуть {n} занять по {m} хвилин?']
  };
  localize();
  new MutationObserver(localize).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  if(inline)view='question';
  if(used()){loadTickets(false);if(inline)timer=setInterval(()=>loadTickets(false),12000);}
  launcher?.addEventListener('click',()=>{
    localize();markUsed();dialog.showModal();launcher.setAttribute('aria-expanded','true');
    loadTickets(Boolean(view));timer=setInterval(()=>loadTickets(false),12000);
  });
  q('close')?.addEventListener('click',()=>dialog.close());
  dialog?.addEventListener('close',()=>{clearInterval(timer);launcher.setAttribute('aria-expanded','false');launcher.focus();});
  box.querySelectorAll('[data-view]').forEach(button=>button.addEventListener('click',()=>select(button.dataset.view)));
  q('back').addEventListener('click',()=>{
    if(inline){ticket=null;q('status').textContent='';form.elements.subject.value='';refreshView();form.elements.text.focus();return;}
    view='';q('home').hidden=false;q('inbox').hidden=true;box.querySelector('[data-view=chat]').focus();
  });
  q('faq')?.addEventListener('click',async ()=>{
    q('home').hidden=true;q('questions').hidden=false;q('faq-back').focus();
    q('hours').hidden=true;q('faq-list').replaceChildren();
    try{
      const data=await json('/api/support/content?lang='+encodeURIComponent(lang));
      if(q('questions').hidden)return;
      if(data.hours){q('hours').textContent=data.hours;q('hours').hidden=false;}
      (data.faq||[]).forEach(item=>{
        const details=document.createElement('details'), summary=document.createElement('summary'), description=document.createElement('p');
        summary.textContent=item.question;description.textContent=item.answer;
        details.append(summary,description);q('faq-list').append(details);
      });
    }catch(_){}
  });
  q('faq-back')?.addEventListener('click',()=>{q('questions').hidden=true;q('home').hidden=false;q('faq').focus();});
  const readFile=file=>new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(String(reader.result).split(',',2)[1]);
    reader.onerror=reject;reader.readAsDataURL(file);
  });
  q('retry').addEventListener('click',()=>loadTickets(true));
  form.addEventListener('submit',async e=>{
    e.preventDefault();
    if(pending)return;
    const data=new FormData(form), text=String(data.get('text')||'').trim();
    if(!text)return;
    const body=ticket===null?{subject:String(data.get('subject')||'').trim()||t[view],text,name:String(data.get('name')||''),email:String(data.get('email')||''),locale:lang,path:window.location.pathname,email_alert:data.has('email_alert')}:{ticket_id:ticket,text};
    const file=form.elements.attachment.files?.[0];
    if(file&&(file.size>524288||!['image/png','image/jpeg','image/webp'].includes(file.type))){q('status').textContent=t.badfile;return;}
    if(inline){markUsed();if(!timer)timer=setInterval(()=>loadTickets(false),12000);}
    pending=true;form.querySelector('[type=submit]').disabled=true;
    q('status').textContent='';
    try{
      if(file)body.attachment={data:await readFile(file)};
      const draft=JSON.stringify(body);
      if(draft!==lastDraft){retryKey=globalThis.crypto?.randomUUID?.()||null;lastDraft=draft;}
      if(retryKey)body.request_id=retryKey;
      if(!token)token=(await json('/api/csrf')).csrf;
      const result=await json('/api/support',{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':token},body:JSON.stringify(body)});
      ticket=result.ticket_id??result.ticket?.id??result.id??ticket;
      if(Array.isArray(result.tickets)){tickets=result.tickets;refreshView();}
      form.elements.text.value='';form.elements.attachment.value='';lastDraft=retryKey=null;draftEdited=false;
      if(inline&&baseDraft.text){
        const clean=new URL(location.href);
        for(const name of ['quote','lessons','minutes'])clean.searchParams.delete(name);
        history.replaceState(history.state,'',clean.pathname+clean.search+clean.hash);
        baseDraft.text='';
      }
      q('status').textContent=t.sent;
      await loadTickets(false);
    }catch(_){token=null;q('status').textContent=t.error;}
    finally{pending=false;form.querySelector('[type=submit]').disabled=false;}
  });
  form.querySelector('[type=submit]').disabled=false;
  const draftKey='masi-support-language-draft-v1';
  let draftEdited=false;
  const baseDraft={text:''};
  const params=new URLSearchParams(location.search);
  const lessons=params.get('lessons')||'',minutes=params.get('minutes')||'';
  if(location.pathname==='/'+lang+'/support/'&&params.get('quote')==='1'&&
     /^[1-9]\d{0,2}$/.test(lessons)&&Number(lessons)<=100&&Number(lessons)%5===0&&['25','50'].includes(minutes)){
    if(!inline){if(!dialog.open)launcher.click();select('question');}
    const [subject,message]=quotes[lang]||quotes.en;
    baseDraft.text=message.replace('{n}',lessons).replace('{m}',minutes);
    if(!form.elements.subject.value)form.elements.subject.value=subject;
    if(!form.elements.text.value)form.elements.text.value=baseDraft.text;
    if(!inline)form.elements.text.focus();
  }
  if(inline){
    form.elements.text.addEventListener('input',()=>{draftEdited=true;});
    // One-use, short-lived, and bound to the exact localized destination.
    // Keep only manually changed message fields; never put the draft in the URL.
    try{
      const raw=sessionStorage.getItem(draftKey);
      sessionStorage.removeItem(draftKey);
      const saved=raw&&JSON.parse(raw);
      if(saved?.destination===location.pathname+location.search&&Number.isFinite(saved.at)&&Date.now()>=saved.at&&Date.now()-saved.at<=120000){
        if(typeof saved.text==='string'){form.elements.text.value=saved.text.slice(0,2000);draftEdited=true;}
      }
    }catch(_){}
    box.addEventListener('masi:support-language',event=>{
      if(pending){event.preventDefault();return;}
      if(ticket!==null){event.detail.keepQuote=false;return;}
      const text=form.elements.text.value;
      const edited=draftEdited||text!==baseDraft.text;
      try{
        if(edited)sessionStorage.setItem(draftKey,JSON.stringify({destination:event.detail.destination,at:Date.now(),text:text.slice(0,2000)}));
        else sessionStorage.removeItem(draftKey);
      }catch(_){
        if(!edited)return;
        // Don't navigate if a browser restriction would discard the draft.
        event.preventDefault();
        q('status').textContent=({
          en:'Language not changed. Your message is still here; send or copy it first.',
          fa:'زبان تغییر نکرد. متن هنوز اینجاست؛ اول آن را بفرست یا کپی کن.',
          zh:'未切换语言。消息仍在此处，请先发送或复制。',
          tr:'Dil değişmedi. Mesajın burada; önce gönder veya kopyala.',
          ru:'Язык не изменён. Сообщение осталось здесь; сначала отправьте или скопируйте его.',
          uk:'Мову не змінено. Повідомлення залишилось тут; спершу надішліть або скопіюйте його.',
          ar:'لم تتغيّر اللغة. رسالتك ما زالت هنا؛ أرسلها أو انسخها أولًا.'
        })[lang]||'Language not changed. Your message is still here; send or copy it first.';
      }
    });
  }
})();
