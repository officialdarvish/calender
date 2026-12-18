(function(){
"use strict";
const $=id=>document.getElementById(id),header=$("panelHeader"),select=$("panelLang"),nav=$("nav");
const requestedLang=new URLSearchParams(location.search).get("lang")||document.body.dataset.initialLang;
let lang=["fa","en"].includes(requestedLang)?requestedLang:"fa";
if(!["fa","en"].includes(requestedLang))try{if(localStorage.getItem("masi-panel-lang")==="en")lang="en"}catch{}
try{localStorage.setItem("masi-panel-lang",lang)}catch{}
const translations=new Map(), listeners=[];
for(const e of document.querySelectorAll("[data-panel-en]"))translations.set(e,e.dataset.panelFa??e.textContent);
const t=(fa,en)=>lang==="en"?en:fa;
const errors={csrf_failed:["بررسی امنیتی درخواست ناموفق بود؛ صفحه را تازه‌سازی کنید.","Security check failed; refresh the page."],service_unavailable:["سرویس موقتاً در دسترس نیست.","Service temporarily unavailable."],invalid_credentials:["نام کاربری، ایمیل یا رمز عبور صحیح نیست.","Invalid username, email or password."],authentication_required:["ابتدا وارد حساب مدرس شوید.","Please sign in as a teacher."],forbidden:["دسترسی مجاز نیست.","Access denied."],invalid_request:["اطلاعات واردشده را بررسی کنید.","Check the submitted information."],not_found:["مورد یافت نشد.","Not found."],email_unavailable:["ارسال ایمیل در دسترس نیست.","Email is unavailable."],invalid_token:["کد معتبر نیست.","Invalid code."],try_again_later:["بعداً دوباره تلاش کنید.","Try again later."]};
function error(code){return t(...(errors[code]||["درخواست انجام نشد؛ دوباره تلاش کنید.","Request failed. Please try again."]))}
// Keep the chosen UI language even on browsers that cannot remember it.
const links=document.querySelectorAll('#panelHeader a,.rose-index-rail a,[data-panel-link]');
const rail=document.querySelector('.rose-index-rail');
function revealSection(){
 if(!rail||rail.scrollWidth<=rail.clientWidth)return;
 const active=rail.querySelector('[aria-current="page"]');
 if(!active)return;
 const outer=rail.getBoundingClientRect(),item=active.getBoundingClientRect();
 if(item.left<outer.left||item.right>outer.right){
  rail.scrollLeft+=(item.left+item.right-outer.left-outer.right)/2;
 }
}
if(rail){
 // Loading a font can change link widths without resizing the rail.
 document.fonts?.ready.then(revealSection);
 if(window.ResizeObserver){
  const observer=new ResizeObserver(revealSection);
  observer.observe(rail);
  for(const link of rail.querySelectorAll('a'))observer.observe(link);
 }
}
function draw(){
 if(header.dataset.preview==="1"){header.lang=lang;header.dir=lang==="fa"?"rtl":"ltr"}
 else{document.documentElement.lang=lang;document.documentElement.dir=lang==="fa"?"rtl":"ltr"}select.value=lang;
 for(const [e,fa] of translations)e.textContent=t(fa,e.dataset.panelEn);
 for(const e of document.querySelectorAll("[data-panel-placeholder-en]")){e.placeholder=t(e.dataset.panelPlaceholderFa,e.dataset.panelPlaceholderEn)}
 for(const e of document.querySelectorAll("[data-panel-aria-en]"))e.setAttribute("aria-label",t(e.dataset.panelAriaFa,e.dataset.panelAriaEn));
 select.setAttribute("aria-label",t("زبان پنل","Panel language"));nav.setAttribute("aria-label",t("منوی پنل","Panel navigation"));
 if(header.dataset.preview!=="1")document.title="Masi English · "+t(document.body.dataset.titleFa||"پنل مدرس",document.body.dataset.titleEn||"Teacher panel");
 for(const link of links){
  const url=new URL(link.href);
  url.searchParams.set("lang",lang);
  link.href=url.pathname+url.search+url.hash;
 }
 revealSection();
 for(const cb of listeners)cb();
}
select.onchange=()=>{lang=select.value;try{localStorage.setItem("masi-panel-lang",lang)}catch{}const u=new URL(location.href);u.searchParams.set("lang",lang);history.replaceState(null,"",u.pathname+u.search+u.hash);draw()};
const logout=$("logout");
let signedOut=false;
if(logout)logout.onclick=async()=>{
 if(logout.disabled||!window.dispatchEvent(new Event("panel-before-logout",{cancelable:true})))return;
 logout.disabled=true;
 try{
  const r=await fetch("/api/csrf",{credentials:"same-origin",cache:"no-store"});
  if(!r.ok)throw Error();
  const d=await r.json();
  const out=await fetch("/api/logout",{method:"POST",credentials:"same-origin",cache:"no-store",
   headers:{"Content-Type":"application/json","X-CSRFToken":d.csrf},body:"{}"});
  if(!out.ok)throw Error();
 }catch{
  logout.disabled=false;
  window.alert(error(""));
  return;
 }
 signedOut=true;
 document.body.hidden=true;
 location.replace("/login?lang="+lang);
};
window.panelUI={t,error,get signedOut(){return signedOut},get lang(){return lang},onChange(cb){listeners.push(cb)},draw};draw();
select.disabled=false;
if(logout)logout.disabled=false;
})();
