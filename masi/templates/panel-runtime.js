(function(){
"use strict";
const $=id=>document.getElementById(id),header=$("panelHeader"),select=$("panelLang"),nav=$("nav"),menu=$("panelMenu");
let lang="fa";try{const q=new URLSearchParams(location.search).get("lang")||document.body.dataset.initialLang;const saved=localStorage.getItem("masi-panel-lang");lang=["fa","en"].includes(q)?q:saved==="en"?"en":"fa";localStorage.setItem("masi-panel-lang",lang)}catch(e){}
const translations=new Map(), listeners=[];
for(const e of document.querySelectorAll("[data-panel-en]"))translations.set(e,e.textContent);
const t=(fa,en)=>lang==="en"?en:fa;
const errors={csrf_failed:["بررسی امنیتی درخواست ناموفق بود؛ صفحه را تازه‌سازی کنید.","Security check failed; refresh the page."],service_unavailable:["سرویس موقتاً در دسترس نیست.","Service temporarily unavailable."],invalid_credentials:["نام کاربری، ایمیل یا رمز عبور صحیح نیست.","Invalid username, email or password."],authentication_required:["ابتدا وارد حساب مدرس شوید.","Please sign in as a teacher."],forbidden:["دسترسی مجاز نیست.","Access denied."],invalid_request:["اطلاعات واردشده را بررسی کنید.","Check the submitted information."],not_found:["مورد یافت نشد.","Not found."],email_unavailable:["ارسال ایمیل در دسترس نیست.","Email is unavailable."],invalid_token:["کد معتبر نیست.","Invalid code."],try_again_later:["بعداً دوباره تلاش کنید.","Try again later."]};
function error(code){return t(...(errors[code]||["درخواست انجام نشد؛ دوباره تلاش کنید.","Request failed. Please try again."]))}
function draw(){
 document.documentElement.lang=lang;document.documentElement.dir=lang==="fa"?"rtl":"ltr";select.value=lang;
 for(const [e,fa] of translations)e.textContent=t(fa,e.dataset.panelEn);
 for(const e of document.querySelectorAll("[data-panel-placeholder-en]")){e.placeholder=t(e.dataset.panelPlaceholderFa,e.dataset.panelPlaceholderEn)}
 for(const e of document.querySelectorAll("[data-panel-aria-en]"))e.setAttribute("aria-label",t(e.dataset.panelAriaFa,e.dataset.panelAriaEn));
 select.setAttribute("aria-label",t("زبان پنل","Panel language"));nav.setAttribute("aria-label",t("منوی پنل","Panel navigation"));
 const font=$("panelLora");if(lang==="en"&&!font){const l=document.createElement("link");l.id="panelLora";l.rel="stylesheet";l.href="https://fonts.googleapis.com/css2?family=Lora:wght@400;500;600;700&display=swap";document.head.append(l)}else if(lang==="fa"&&font)font.remove();
 document.title="Masi English · "+t(document.body.dataset.titleFa||"پنل مدرس",document.body.dataset.titleEn||"Teacher panel");
 for(const a of nav.querySelectorAll("a")){const match=new URL(a.href).pathname.replace(/\/$/,"")===location.pathname.replace(/\/$/,"");if(match||(a.id==="panelHome"&&/^\/login\/?$/.test(location.pathname)))a.setAttribute("aria-current","page");else a.removeAttribute("aria-current")}
 for(const cb of listeners)cb();
}
function close(){menu.setAttribute("aria-expanded","false");nav.classList.remove("is-open")}
menu.onclick=()=>{const open=menu.getAttribute("aria-expanded")!=="true";menu.setAttribute("aria-expanded",String(open));nav.classList.toggle("is-open",open)};
header.addEventListener("keydown",e=>{if(e.key==="Escape"&&menu.getAttribute("aria-expanded")==="true"){close();menu.focus()}});
select.onchange=()=>{lang=select.value;try{localStorage.setItem("masi-panel-lang",lang);const u=new URL(location.href);u.searchParams.set("lang",lang);history.replaceState(null,"",u.pathname+u.search+u.hash)}catch(e){}draw()};
$("logout").onclick=async()=>{try{const r=await fetch("/api/csrf",{credentials:"same-origin",cache:"no-store"});const d=await r.json();const out=await fetch("/api/logout",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-CSRFToken":d.csrf},body:"{}"});if(!out.ok)throw Error();location.replace("/login?lang="+lang)}catch(e){window.alert(error(""))}};
window.panelUI={t,error,get lang(){return lang},onChange(cb){listeners.push(cb)},draw};draw();
})();
