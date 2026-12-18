(function(){
 const header=document.querySelector('.ribbon');
 if(!header)return;
 const toggle=header.querySelector('.r-toggle'),panel=header.querySelector('.r-panel'),nav=panel.querySelector('.r-nav');
 const slot=header.querySelector('.r-account-slot'),account=slot.querySelector('.r-account');
 const locale=header.querySelector('select'),isPanel=header.dataset.role==='panel';
 const compact=matchMedia(isPanel?'(max-width: 1180px)':'(max-width: 980px)');
 const words=JSON.parse(document.getElementById('ribbon-labels').textContent);
 const nativeClick=(e)=>!e.button&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey;
 let lastHeaderFocus=null;
 if(isPanel&&toggle){
  document.addEventListener('focusin',e=>{lastHeaderFocus=header.contains(e.target)?e.target:null});
  document.addEventListener('pointerdown',e=>{if(!header.contains(e.target))lastHeaderFocus=null},true);
 }
 function isOpen(){return toggle?.getAttribute('aria-expanded')==='true'}
 function close(restore=false){
  if(!isOpen())return;
  toggle.setAttribute('aria-expanded','false');
  panel.removeAttribute('data-open');
  if(restore)toggle.focus({preventScroll:true});
 }
 function layout(){
  if(!toggle)return;
  const active=document.activeElement;
  // A breakpoint can hide the focused control before matchMedia's callback.
  const focused=isPanel&&active===document.body?(lastHeaderFocus||active):active;
  const wasInPanel=panel.contains(focused);
  close();
  if(account)(compact.matches?panel:slot).append(account);
  if(compact.matches&&(wasInPanel||focused===account))toggle.focus({preventScroll:true});
  if(!compact.matches&&account&&focused===account)account.focus({preventScroll:true});
  if(isPanel&&!compact.matches&&focused===toggle){
   const destination=nav.querySelector('a[aria-current="page"]:not([hidden])')
    ||nav.querySelector('a:not([hidden])');
   destination?.focus({preventScroll:true});
  }
 }
 const normalize=path=>path.replace(/\/$/,'');
 function update(){
  const lang=header.dataset.preview==="1"?header.lang:document.documentElement.lang;
  const text=words[lang];if(!text)return;
  locale.value=lang;locale.setAttribute('aria-label',text.language);nav.setAttribute('aria-label',text.navigation);
  for(const node of header.querySelectorAll('[data-r-copy]')){const value=text[node.dataset.rCopy];if(value)node.textContent=value}
  if(!isPanel){
   const home='/'+lang+'/';
   const routes={home,lessons:'/book?lang='+lang,meet:home+'meet-masi/',articles:home+'articles/',chat:'/chat?lang='+lang,support:home+'support/'};
   header.querySelector('#brandNav').href=home;
   const published=(header.dataset.articles||'').split(' ');
   for(const link of nav.querySelectorAll('[data-r-route]')){
    link.href=routes[link.dataset.rRoute];
    if(link.dataset.rRoute==='articles')link.hidden=!published.includes(lang);
   }
   if(account)account.href=header.dataset.signed==='1'?'/classes?lang='+lang:'/login?'+new URLSearchParams({lang,next:header.dataset.next||'classes',mode:'signin'});
  }
  for(const link of nav.querySelectorAll('a')){
   const url=new URL(link.href),path=normalize(location.pathname),dest=normalize(url.pathname);
   const current=(!url.hash&&path===dest)||(link.dataset.rRoute==='articles'&&location.pathname.startsWith(url.pathname));
   if(current)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');
  }
  if(account?.tagName==='A'){
   const url=new URL(account.href);
   if(normalize(url.pathname)===normalize(location.pathname))account.setAttribute('aria-current','page');else account.removeAttribute('aria-current');
  }
 }
 if(toggle){
  toggle.addEventListener('click',()=>{
   if(isOpen()){close();return}
   toggle.setAttribute('aria-expanded','true');
   panel.setAttribute('data-open','true');
   panel.scrollTop=0;
   panel.querySelector('a:not([hidden])')?.focus({preventScroll:true});
  });
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&isOpen()){e.preventDefault();close(true)}});
  document.addEventListener('click',e=>{if(!header.contains(e.target))close(panel.contains(document.activeElement))});
  document.addEventListener('focusin',e=>{if(isOpen()&&!panel.contains(e.target)&&e.target!==toggle)close()});
  panel.addEventListener('click',e=>{
   const ctrl=e.target.closest('a,button');if(!ctrl||!nativeClick(e))return;
   close(isPanel&&ctrl===account);
  });
  compact.addEventListener('change',layout);
  layout();
  if(isPanel)toggle.disabled=false;
 }
 if(header.dataset.languageMode==='redirect')locale.addEventListener('change',()=>{
  const lang=locale.value;if(!Object.hasOwn(words,lang))return;
  const alternate=[...document.querySelectorAll('link[rel="alternate"]')].find(a=>a.hreflang===(lang==='zh'?'zh-Hans':lang));
  const suffix=location.pathname.match(/\/(articles|support|privacy)(?:\/|$)/)?.[1];
  const fallback='/'+lang+(suffix?'/'+suffix+'/':'/');
  const target=new URL(location.origin);
  target.pathname=alternate?new URL(alternate.href).pathname:fallback;
  const inlineSupport=document.querySelector('#masi-support[data-inline="1"]');
  if(suffix==='support'&&inlineSupport&&target.pathname==='/'+lang+'/support/'){
   const source=new URLSearchParams(location.search),lessons=source.get('lessons')||'',minutes=source.get('minutes')||'';
   if(source.get('quote')==='1'&&/^[1-9]\d{0,2}$/.test(lessons)&&Number(lessons)<=100&&Number(lessons)%5===0&&['25','50'].includes(minutes)){
    target.search=new URLSearchParams({quote:'1',lessons,minutes});
   }
   const detail={destination:target.pathname+target.search,keepQuote:true};
   if(!inlineSupport.dispatchEvent(new CustomEvent('masi:support-language',{detail,cancelable:true}))){
    locale.value=document.documentElement.lang;return;
   }
   if(!detail.keepQuote)target.search='';
  }
  location.assign(target.href);
 });
 new MutationObserver(update).observe(document.documentElement,{attributes:true,attributeFilter:['lang','dir']});
 new MutationObserver(update).observe(header,{attributes:true,attributeFilter:['lang','dir']});
 window.addEventListener('popstate',update);update();
})();
