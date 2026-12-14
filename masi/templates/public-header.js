(function(){
 const header=document.querySelector('.masi-header');if(!header)return;
 const codes=['fa','en','zh','tr','ru','uk','ar'],names=['فارسی','English','简体中文','Türkçe','Русский','Українська','العربية'];
 const labels={
 homeNav:['خانه','Home','首页','Ana sayfa','Главная','Головна','الرئيسية'],
 bookNav:['رزرو کلاس','Book a class','预约课程','Ders ayırt','Записаться','Записатися','حجز درس'],
 chatNav:['گفت‌وگو','Chat','私信','Sohbet','Чат','Чат','المحادثة'],
 articlesNav:['مقاله‌ها','Articles','文章','Makaleler','Статьи','Статті','المقالات'],
 mineNav:['کلاس‌های من','My classes','我的课程','Derslerim','Мои уроки','Мої уроки','دروسي'],
 loginNav:['ورود','Sign in','登录','Giriş','Войти','Увійти','تسجيل الدخول'],
 signupNav:['ثبت‌نام','Sign up','注册','Kayıt','Регистрация','Реєстрація','التسجيل'],
 menuText:['منو','Menu','菜单','Menü','Меню','Меню','القائمة'],
 language:['زبان','Language','语言','Dil','Язык','Мова','اللغة'],
 navigation:['منوی اصلی','Main navigation','主导航','Ana menü','Главное меню','Головне меню','القائمة الرئيسية']
 };
 const by=id=>document.getElementById(id), select=by('lang'), nav=by('nav'), toggle=by('menuToggle');
 const path=location.pathname, isAccount=/^\/login\/?$/.test(path), publicPage=!/^(\/book|\/chat|\/classes|\/crypto)\/?$/.test(path)&&!isAccount;
 const signed=header.dataset.signed==='1'||document.documentElement.dataset.signedIn==='1';
 function update(){
 const lang=codes.includes(document.documentElement.lang)?document.documentElement.lang:'en', i=codes.indexOf(lang), params=new URLSearchParams(location.search);
 const next=isAccount?document.documentElement.dataset.next:(path==='/chat'?'chat':/^\/classes\/?$/.test(path)?'classes':'book');
 const auth=mode=>'/login?'+new URLSearchParams({lang,next,mode});
 const links={homeNav:'/'+lang+'/',bookNav:'/book?lang='+lang,chatNav:'/chat?lang='+lang,articlesNav:'/'+lang+'/articles/',mineNav:'/classes?lang='+lang,loginNav:auth('signin'),signupNav:auth('signup')};
 for(const [id,href] of Object.entries(links)){const a=by(id);a.textContent=labels[id][i];a.href=href;a.removeAttribute('aria-current');if(!id.endsWith('Nav')||id==='loginNav'||id==='signupNav')continue;if(new URL(href,location.origin).pathname===path)a.setAttribute('aria-current','page')}
 by('brandNav').href=links.homeNav;by('menuText').textContent=labels.menuText[i];nav.setAttribute('aria-label',labels.navigation[i]);select.setAttribute('aria-label',labels.language[i]);select.value=lang;
 by('loginNav').hidden=signed;by('signupNav').hidden=signed;
 if(isAccount){const mode=params.get('mode')||'signin';if(mode==='signin'||mode==='signup')by(mode==='signin'?'loginNav':'signupNav').setAttribute('aria-current','page')}
 }
 if(!select.options.length)codes.forEach((code,i)=>select.add(new Option(names[i],code)));
 function close(){toggle.setAttribute('aria-expanded','false');nav.classList.remove('is-open')}
 toggle.addEventListener('click',()=>{const open=toggle.getAttribute('aria-expanded')!=='true';toggle.setAttribute('aria-expanded',String(open));nav.classList.toggle('is-open',open)});
 header.addEventListener('keydown',e=>{if(e.key==='Escape'&&toggle.getAttribute('aria-expanded')==='true'){close();toggle.focus()}});
 select.addEventListener('change',()=>{if(publicPage){const lang=select.value, alternate=[...document.querySelectorAll('link[rel="alternate"]')].find(a=>a.hreflang===(lang==='zh'?'zh-Hans':lang));const fallback='/'+lang+(path.includes('/articles/')?'/articles/':'/');location.assign(alternate?alternate.href:fallback)}else update()});
 window.addEventListener('popstate',update);document.addEventListener('masi-auth-mode',update);
 new MutationObserver(update).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});update();
})();