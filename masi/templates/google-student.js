const googleBox=el('google-student'),googleButton=el('google-student-button'),googleRetry=el('google-student-retry');
const googleID=googleBox.dataset.clientId;
const googleRetryText=['بارگذاری دوباره','Reload to try again','重新加载以重试','Tekrar denemek için yenileyin','Обновить для повтора','Оновіть, щоб спробувати знову','أعد التحميل للمحاولة مجددًا'];
const googleRejectText=['ورود با گوگل انجام نشد. اگر حساب داری، با ایمیل وارد شو.','Google sign-in did not finish. If you already have an account, sign in with email.','Google 登录未完成。如已有账户，请使用邮箱登录。','Google ile oturum açılamadı. Hesabınız varsa e-posta ile oturum açın.','Вход через Google не завершён. Если у вас есть аккаунт, войдите по почте.','Вхід через Google не завершено. Якщо маєте акаунт, увійдіть за поштою.','لم يكتمل تسجيل الدخول باستخدام Google. إذا كان لديك حساب، فسجّل الدخول بالبريد الإلكتروني.'];
const googleOr=['یا','or','或','veya','или','або','أو'];
let googleLoad=null,googleInitialized=false,googleTerminal=false,googlePending=false,googleLocale='',googleNonce='',googleExpires=0,googleTimer=0;
function googleFailure(report=false){
 googleTerminal=true;clearTimeout(googleTimer);googleButton.replaceChildren();
 if(!googleBox.hidden){googleRetry.hidden=false;if(!report)return;const message=()=>googleRejectText[langs.indexOf(lang)];notice(message(),'error',message)}
}
function googleLibrary(){
 return new Promise((resolve,reject)=>{
  const script=document.createElement('script');script.async=true;script.src='https://accounts.google.com/gsi/client';script.referrerPolicy='no-referrer';
  const timer=setTimeout(()=>reject(new Error('google_load_timeout')),10000);
  script.onload=()=>{clearTimeout(timer);if(window.google?.accounts?.id)resolve();else reject(new Error('google_unavailable'))};
  script.onerror=()=>{clearTimeout(timer);reject(new Error('google_unavailable'))};
  document.head.append(script);
 });
}
async function googleCredential(result){
 if(googlePending||googleTerminal||googleBox.hidden||authBusy||typeof result?.credential!=='string')return;
 googlePending=true;googleButton.replaceChildren();clearTimeout(googleTimer);
 try{
  const {next}=await api('/api/auth/google/complete',{credential:result.credential,nonce:googleNonce,lang});
  const u=new URL(next,location.origin);
  if(u.origin!==location.origin||!['/book','/classes','/chat'].includes(u.pathname))throw new Error('google_bad_return');
  location.replace(u.pathname+u.search);
 }catch(_err){googleFailure(true)}finally{googlePending=false}
}
function syncGoogle(current,verified){
 googleBox.hidden=verified||!['signin','signup'].includes(current);
 if(googleBox.hidden)return;
 const i=langs.indexOf(lang);el('google-student-or').textContent=googleOr[i];googleRetry.textContent=googleRetryText[i];
 if(googleTerminal){googleRetry.hidden=false;return}
 if(!googleLoad)googleLoad=Promise.all([googleLibrary(),api('/api/auth/google/intent',{lang,next:destination})]).then(([,flow])=>{
  googleNonce=flow.nonce;googleExpires=Date.now()+285000;
  window.google.accounts.id.initialize({client_id:googleID,nonce:googleNonce,callback:googleCredential,ux_mode:'popup',auto_select:false});
  googleInitialized=true;googleTimer=setTimeout(googleFailure,285000);
 }).catch(()=>googleFailure());
 googleLoad.then(()=>{
  if(googleBox.hidden||googleTerminal||googlePending||!googleInitialized||googleLocale===lang)return;
  if(Date.now()>googleExpires){googleFailure();return}
  googleLocale=lang;googleButton.replaceChildren();
  window.google.accounts.id.renderButton(googleButton,{type:'standard',theme:'outline',size:'large',text:'continue_with',shape:'rectangular',locale:lang==='zh'?'zh-CN':lang,width:240});
 }).catch(()=>googleFailure());
}
