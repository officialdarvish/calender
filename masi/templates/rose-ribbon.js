(function(){
 const header=document.querySelector('.ribbon');
 const toggle=header.querySelector('.r-toggle'),panel=header.querySelector('.r-panel');
 const slot=header.querySelector('.r-account-slot'),account=slot.querySelector('.r-account');
 const locale=header.querySelector('#ribbon-language'),compact=matchMedia('(max-width: 980px)');
 const nativeClick=(e)=>!e.button&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey;
 function isOpen(){return toggle.getAttribute('aria-expanded')==='true'}
 function close(restore=false){
  if(!isOpen())return;
  toggle.setAttribute('aria-expanded','false');
  panel.removeAttribute('data-open');
  if(restore)toggle.focus({preventScroll:true});
 }
 function layout(){
  const focused=document.activeElement,wasInPanel=panel.contains(focused);
  close();
  (compact.matches?panel:slot).append(account);
  if(compact.matches&&(wasInPanel||focused===account))toggle.focus({preventScroll:true});
  if(!compact.matches&&focused===account)account.focus({preventScroll:true});
 }
 toggle.addEventListener('click',()=>{
  if(isOpen()){close();return}
  toggle.setAttribute('aria-expanded','true');
  panel.setAttribute('data-open','true');
  panel.querySelector('a').focus({preventScroll:true});
 });
 document.addEventListener('keydown',e=>{if(e.key==='Escape'&&isOpen()){e.preventDefault();close(true)}});
 document.addEventListener('click',e=>{if(!header.contains(e.target))close(panel.contains(document.activeElement))});
 document.addEventListener('focusin',e=>{if(isOpen()&&!panel.contains(e.target)&&e.target!==toggle)close()});
 panel.addEventListener('click',e=>{
  const link=e.target.closest('a');if(!link||!nativeClick(e))return;
  close();
  if(link.hash==='#teacher-intro-title'){
   const heading=document.getElementById('teacher-intro-title');
   if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true})}
  }
 });
 locale.addEventListener('change',()=>{
  const lang=locale.value;
  const local=['fa','en','zh','tr','ru','uk','ar'];
  if(local.includes(lang))location.assign('/'+lang+'/');
 });
 compact.addEventListener('change',layout);
 layout();
})();
