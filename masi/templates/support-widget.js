(() => {
  const box=document.querySelector('#masi-support');
  if(!box)return;
  const words={
    en:['Student support','How can we help?','Start a conversation','Send us a question','Help and contact','Back','Name','Email','Subject','Message','Support messages may be relayed via Telegram. Don’t include passwords or payment details.','Send message','Close','Message sent. Replies appear here.','Could not connect. Your draft is still here.','Support','Conversation closed','Try again'],
    fa:['پشتیبانی زبان‌آموزان','چطور می‌تونیم کمک کنیم؟','شروع گفت‌وگو','ارسال سؤال','راهنما و تماس','بازگشت','نام','ایمیل','موضوع','پیام','ممکن است پیام پشتیبانی از طریق تلگرام به مدیر برسد. رمز عبور یا اطلاعات پرداخت را نفرستید.','ارسال پیام','بستن','پیام ثبت شد. پاسخ همین‌جا نمایش داده می‌شود.','ارتباط برقرار نشد. متن شما هنوز اینجاست.','پشتیبانی','گفت‌وگو بسته شده','تلاش دوباره'],
    ar:['دعم الطلاب','كيف يمكننا مساعدتك؟','ابدأ محادثة','أرسل سؤالاً','المساعدة والتواصل','رجوع','الاسم','البريد الإلكتروني','الموضوع','الرسالة','قد تُرسل رسالة الدعم إلى المسؤول عبر تيليغرام. لا ترسل كلمات المرور أو بيانات الدفع.','إرسال الرسالة','إغلاق','تم الإرسال. ستظهر الردود هنا.','تعذر الاتصال. مسودتك ما زالت هنا.','الدعم','المحادثة مغلقة','حاول مرة أخرى'],
    zh:['学员支持','需要什么帮助？','开始对话','提交问题','帮助与联系','返回','姓名','电子邮箱','主题','消息','客服消息可能通过 Telegram 转发。请勿发送密码或付款信息。','发送消息','关闭','消息已发送，回复将显示在这里。','连接失败，草稿已保留。','客服','对话已关闭','重试'],
    tr:['Öğrenci desteği','Nasıl yardımcı olabiliriz?','Sohbet başlat','Soru gönder','Yardım ve iletişim','Geri','Ad','E-posta','Konu','Mesaj','Destek mesajı Telegram üzerinden yöneticiye iletilebilir. Şifre veya ödeme bilgisi göndermeyin.','Mesaj gönder','Kapat','Mesaj gönderildi. Yanıtlar burada görünür.','Bağlantı kurulamadı. Taslağınız burada.','Destek','Sohbet kapatıldı','Tekrar dene'],
    ru:['Поддержка учащихся','Чем мы можем помочь?','Начать беседу','Задать вопрос','Помощь и контакты','Назад','Имя','Эл. почта','Тема','Сообщение','Сообщение может быть передано через Telegram. Не отправляйте пароли или платёжные данные.','Отправить','Закрыть','Сообщение отправлено. Ответы появятся здесь.','Нет связи. Черновик сохранён здесь.','Поддержка','Беседа закрыта','Повторить'],
    uk:['Підтримка учнів','Як ми можемо допомогти?','Почати розмову','Поставити запитання','Допомога й контакти','Назад','Ім’я','Ел. пошта','Тема','Повідомлення','Повідомлення можуть пересилатися через Telegram. Не надсилайте паролі чи платіжні дані.','Надіслати','Закрити','Повідомлення надіслано. Відповіді з’являться тут.','Немає зв’язку. Чернетка залишилася.','Підтримка','Розмову закрито','Спробувати знову']
  };
  const labels=['support','hello','chat','question','faq','back','name','email','subject','message','notice','send','close','sent','error','launch','closed','retry'];
  const q=(id)=>box.querySelector('#ms-help-'+id), dialog=q('dialog'), launcher=box.querySelector('button.ms-help-launch'), form=q('form');
  let view='',lang='en',t={},ticket=null,tickets=[],pending=false,loading=false,timer,token=null,retryKey=null,lastDraft=null,rendered='';
  const getLang=()=>{const l=document.documentElement.lang||box.dataset.locale;return words[l]?l:box.dataset.locale||'en';};
  function localize(){
    lang=getLang();
    t=Object.fromEntries(labels.map((label,i)=>[label,(words[lang]||words.en)[i]]));
    box.dir=['fa','ar'].includes(lang)?'rtl':'ltr';
    launcher.setAttribute('aria-label',t.launch);
    q('close').setAttribute('aria-label',t.close);
    q('faq').href='/'+lang+'/support/';
    box.querySelectorAll('[data-help]').forEach(node=>node.textContent=t[node.dataset.help]);
    if(view)q('section').textContent=t[view];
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
    });
    if(current)q('history').scrollTop=q('history').scrollHeight;
    q('details').hidden=Boolean(current);
    const closed=current?.status==='closed'||current?.closed===true;
    form.hidden=Boolean(closed);
    if(closed)q('status').textContent=t.closed;
    const unread=tickets.reduce((n,row)=>n+Math.max(0,Number(row.unread)||0),0);
    q('unread').hidden=unread===0;
    q('unread').textContent=unread>99?'99+':String(unread);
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
    if(!view||!dialog.open||!token||!current?.unread||marking)return;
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
  localize();
  new MutationObserver(localize).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  if(used())loadTickets(false);
  launcher.addEventListener('click',()=>{
    localize();markUsed();dialog.showModal();launcher.setAttribute('aria-expanded','true');
    loadTickets(Boolean(view));timer=setInterval(()=>loadTickets(false),12000);
  });
  q('close').addEventListener('click',()=>dialog.close());
  dialog.addEventListener('close',()=>{clearInterval(timer);launcher.setAttribute('aria-expanded','false');launcher.focus();});
  box.querySelectorAll('[data-view]').forEach(button=>button.addEventListener('click',()=>select(button.dataset.view)));
  q('back').addEventListener('click',()=>{view='';q('home').hidden=false;q('inbox').hidden=true;box.querySelector('[data-view=chat]').focus();});
  q('retry').addEventListener('click',()=>loadTickets(true));
  form.addEventListener('submit',async e=>{
    e.preventDefault();
    if(pending)return;
    const data=new FormData(form), text=String(data.get('text')||'').trim();
    if(!text)return;
    const body=ticket===null?{subject:String(data.get('subject')||'').trim()||t[view],text,name:String(data.get('name')||''),email:String(data.get('email')||''),locale:lang,path:window.location.pathname}:{ticket_id:ticket,text};
    const draft=JSON.stringify(body);
    if(draft!==lastDraft){retryKey=globalThis.crypto?.randomUUID?.()||null;lastDraft=draft;}
    if(retryKey)body.request_id=retryKey;
    pending=true;form.querySelector('[type=submit]').disabled=true;
    q('status').textContent='';
    try{
      if(!token)token=(await json('/api/csrf')).csrf;
      const result=await json('/api/support',{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':token},body:JSON.stringify(body)});
      ticket=result.ticket_id??result.ticket?.id??result.id??ticket;
      if(Array.isArray(result.tickets)){tickets=result.tickets;refreshView();}
      form.elements.text.value='';lastDraft=retryKey=null;
      q('status').textContent=t.sent;
      await loadTickets(false);
    }catch(_){token=null;q('status').textContent=t.error;}
    finally{pending=false;form.querySelector('[type=submit]').disabled=false;}
  });
})();
