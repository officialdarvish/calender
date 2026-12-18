// Answers never leave this page until the student explicitly submits the form.
const trialAnswers=new Map();
let trialRequest=0, resumeQuestions=false;

function paintTrialStatus(){
 const trial=flow==='trial', failed=trial&&trialState==='error';
 const status=el('trialStatus'), again=el('trialRetry');
 status.textContent=failed?label(
  'بررسی امکان رزرو تریال انجام نشد. دوباره تلاش کن.',
  'We could not check your trial eligibility. Please try again.',
  '无法确认试听资格，请重试。','Deneme dersi uygunluğu kontrol edilemedi. Tekrar dene.',
  'Не удалось проверить доступность пробного урока. Повторите попытку.',
  'Не вдалося перевірити доступність пробного заняття. Спробуйте ще раз.',
  'تعذّر التحقق من إمكانية حجز الدرس التجريبي. حاول مجددًا.'
 ):trial&&trialState==='loading'?waiting():'';
 status.hidden=!status.textContent; again.hidden=!failed;
 again.textContent=retry();
}

function showQuestions(questions){
 const root=el('questionsFields');
 root.replaceChildren();
 for(const q of questions){
  const labelNode=document.createElement('label');
  labelNode.textContent=q.label;
  const field=document.createElement(q.options.length?'select':'input');
  field.name=q.id;field.required=true;
  if(q.options.length){
   field.append(new Option('—',''));
   for(const option of q.options)field.append(new Option(option,option));
  }else{field.maxLength=500;field.type='text'}
  const value=trialAnswers.get(q.id);
  if(value&&q.options.length&&!q.options.includes(value)){
   const hint=document.createElement('small');
   hint.textContent=label('گزینهٔ قبلی در این زبان نیست. دوباره انتخاب کن.',
    'The previous option is unavailable in this language. Choose again.',
    '此语言没有原选项，请重新选择。','Önceki seçenek bu dilde yok. Yeniden seç.',
    'В этом языке нет прежнего варианта. Выберите снова.',
    'Попереднього варіанта немає цією мовою. Виберіть знову.',
    'الخيار السابق غير متاح بهذه اللغة. اختر من جديد.');
   field.setAttribute('aria-invalid','true');
   labelNode.append(hint);
   field.addEventListener('change',()=>{hint.remove();field.removeAttribute('aria-invalid')},{once:true});
  }else if(value)field.value=value;
  field.addEventListener('input',()=>trialAnswers.set(q.id,field.value));
  labelNode.append(field);
  root.append(labelNode);
 }
 el('questionTitle').textContent=trialLabel()+' · '+pt('questions');
 el('trialSubmit').textContent=tr('confirm');
 el('trialQuestions').hidden=false;
 root.querySelector('input,select')?.focus();
}

async function checkTrial(questions=false, slotsReady=Promise.resolve()){
 const request=++trialRequest, start=selected;
 resumeQuestions=questions;
 trialState='loading';
 paintTrialStatus();summary();
 try{
  const [data]=await Promise.all([api('/api/trial?'+new URLSearchParams({lang})),slotsReady]);
  if(request!==trialRequest||flow!=='trial')return;
  if(typeof data.eligible!=='boolean'||(questions&&data.eligible&&!Array.isArray(data.questions)))throw Error('invalid_trial');
  trialState=data.eligible?'eligible':'ineligible';
  if(data.eligible&&questions&&resumeQuestions&&selected&&selected===start)showQuestions(data.questions);
 }catch{
  if(request!==trialRequest||flow!=='trial')return;
  trialState='error';
 }
 drawFlow();summary();
}

el('trialRetry').onclick=async()=>{
 if(flow!=='trial'||trialState!=='error'||priceBusy)return;
 await checkTrial(resumeQuestions&&!!selected);
 if(flow==='trial'&&document.activeElement===document.body){
  const next=trialState==='error'?el('trialRetry'):el('confirm').disabled?el('title'):el('confirm');
  next.focus();
 }
};

function trialForm(){
 if(!selected||trialState!=='eligible'||priceBusy||slotsLoading)return;
 if(!signedIn){goLogin();return}
 return checkTrial(true);
}
