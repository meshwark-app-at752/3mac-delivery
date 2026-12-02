(function(){try{var r=ROLE,o=location.origin,h=document.head,l=document.createElement('link');l.rel='apple-touch-icon';l.href='/icon-'+r+'.png';h.appendChild(l);var nm={admin:'3mak Admin',courier:'3mak Driver',restaurant:'3mak Partner'}[r]||'3mak';var mf={name:nm,short_name:nm,lang:'ar',dir:'rtl',start_url:'/'+r,scope:'/',display:'standalone',orientation:'portrait',background_color:'#F55906',theme_color:'#F55906',icons:[{src:o+'/icon-'+r+'.png',sizes:'512x512',type:'image/png',purpose:'any maskable'}]};var m=document.createElement('link');m.rel='manifest';m.href=URL.createObjectURL(new Blob([JSON.stringify(mf)],{type:'application/manifest+json'}));h.appendChild(m)}catch(e){}})();
const $=s=>document.querySelector(s);
let TOKEN=localStorage.getItem('tk_'+ROLE)||'';
const SOUND_ROLES=['restaurant','courier'];
const _inf={};
async function api(p,d){const _k=d!==undefined?p+JSON.stringify(d):'';if(_k){if(_inf[_k])return null;_inf[_k]=1}try{return await api0(p,d)}finally{if(_k)setTimeout(()=>{delete _inf[_k]},600)}}
const NEEDNET='مفيش إنترنت، اتأكد من الاتصال وحاول تاني';
function LOGIN_SCREEN(){try{return !!(document.getElementById('go')&&document.getElementById('pin'))}catch(e){return false}}
function loginMsg(t){if(LOGIN_SCREEN()){window.__loginMsg=t;return true}return false}
function offBar(on){if(on&&LOGIN_SCREEN())return;let b=document.getElementById('offb');if(!on){if(b)b.remove();if(document.body)document.body.style.paddingTop='';return}if(!b&&document.body){b=document.createElement('div');b.id='offb';b.style.cssText='position:fixed;top:0;left:0;right:0;z-index:99997;background:#424242;color:#fff;font-weight:800;font-size:15px;padding:7px 10px;text-align:center;direction:rtl';b.textContent=ROLE=='customer'?'لا يوجد اتصال بالإنترنت: تُعرض آخر بيانات محمّلة':'مفيش نت: بتشوف آخر بيانات اتحملت';document.body.appendChild(b);document.body.style.paddingTop='36px'}}
window.addEventListener('offline',()=>offBar(1));window.addEventListener('online',()=>{offBar(0);try{window.__refresh&&window.__refresh()}catch(e){}});
setInterval(()=>{if(navigator.onLine===false)offBar(1);else if(!window.__cachedSeen)offBar(0);else if(Date.now()-(window.__cachedAt||0)>20000){window.__cachedSeen=0;window.__cc=0;offBar(0)}},2000);
try{if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js?r='+ROLE).catch(()=>{})}catch(e){}
function _LK(p){return 'ac3_'+p+'_'+String(TOKEN||'').slice(0,8)}
function devId(){try{var v=localStorage.getItem('3mak_did');if(!v){v='d'+(window.crypto&&crypto.randomUUID?crypto.randomUUID().replace(/-/g,''):(Date.now().toString(36)+Math.random().toString(36).slice(2)+Math.random().toString(36).slice(2)));localStorage.setItem('3mak_did',v)}return v}catch(e){return ''}}
async function api0(p,d){if(d!==undefined&&navigator.onLine===false){if(!loginMsg('مفيش إنترنت، اتأكد من الاتصال وحاول تاني'))toast(NEEDNET);return null}
 if(!TOKEN&&ROLE!='customer'&&p!='login'&&String(p).indexOf('settings')<0){needLogin();return null}
 const o={headers:{'X-Token':TOKEN,'Content-Type':'application/json','X-Device':devId()}};if(d!==undefined){o.method='POST';o.body=JSON.stringify(d)}
 var _lp=/wait|poll|stream/.test(String(p));var _ac=(typeof AbortController!=='undefined'&&!_lp)?new AbortController():null;var _tm=_ac?setTimeout(function(){try{_ac.abort()}catch(e){}},d!==undefined?40000:35000):0;if(_ac)o.signal=_ac.signal;
 try{let r=await fetch('/api/'+p,o);if(_tm)clearTimeout(_tm);if(d===undefined&&(r.status==520||r.status==502||r.status==503||r.status==504)){await new Promise(function(z){setTimeout(z,1200)});try{r=await fetch('/api/'+p,{headers:o.headers})}catch(e3){}}let j=null;try{j=await r.json()}catch(e){}
  if(r.headers.get('X-3mak-Cached')){window.__cachedSeen=1;window.__cachedAt=Date.now();window.__cs=1;window.__cc=(window.__cc||0)+1;if(window.__cc>=2||navigator.onLine===false)offBar(1)}else{window.__cc=0;if(window.__cachedSeen){window.__cachedSeen=0;offBar(0)}}
  if(r.status==401&&TOKEN){var _e=(j&&j.error)||'';if(_e.indexOf('جهاز تاني')>-1){window._km='حسابك اتفتح من جهاز تاني، سجّل الدخول تاني';if(ROLE!='customer'){logout();window._kt=Date.now()+4100;toast(window._km,4000);return null}try{localStorage.setItem('kicked','1')}catch(e){}}try{localStorage.setItem('sessout','1')}catch(e){}logout();return null}
  if(!r.ok){window.__apiErr=(j&&j.error)||'';if(!window.__quiet){var _em=window.__apiErr||'حصلت مشكلة، أعد المحاولة بعد شوية';if(!loginMsg(_em))toast(_em)}return null}if(d===undefined&&j!==null&&p.indexOf('pay_img')<0){try{const z=JSON.stringify(j);if(z.length<400000)localStorage.setItem(_LK(p),z)}catch(e){}}return j}catch(e){if(_tm)clearTimeout(_tm);if(d!==undefined&&d&&d.idem&&!window.__idemRetry){window.__idemRetry=1;try{await new Promise(function(z){setTimeout(z,1500)});return await api0(p,d)}finally{window.__idemRetry=0}}if(d===undefined&&!_lp&&!window.__getRetry){window.__getRetry=1;try{await new Promise(function(z){setTimeout(z,1500)});return await api0(p)}finally{window.__getRetry=0}}if(e&&e.name=='AbortError'){if(!loginMsg('الشبكة ضعيفة، أعد المحاولة'))toast('الشبكة ضعيفة، أعد المحاولة');return null}if(d===undefined&&!/^(orders|order\/track|my\/orders)/.test(String(p))){try{const z=localStorage.getItem(_LK(p));if(z){window.__cachedSeen=1;window.__cs=1;offBar(1);return JSON.parse(z)}}catch(e2){}}if(!loginMsg('مفيش إنترنت، اتأكد من الاتصال وحاول تاني'))toast('مفيش إنترنت، اتأكد من الاتصال وحاول تاني');return null}}
function apiMsg(fb){var e=window.__apiErr||'';window.__apiErr='';return e||fb}
function kk(r){try{r.clone().json().then(function(j){if(((j&&j.error)||'').indexOf('جهاز تاني')>-1&&Date.now()>(window._kt||0)){window._km='حسابك اتفتح من جهاز تاني، سجّل الدخول تاني';window._kt=Date.now()+4100;toast(window._km,4000)}}).catch(function(){})}catch(e){}}
function toast(t,ms){if(window._kt&&Date.now()<window._kt){if(t!=window._km)return;ms=4000}if(!TOKEN&&ROLE!='customer'&&String(t).indexOf('تسجيل الدخول')>-1&&t!=window._km)return;const e=$('#toast');e.textContent=t;e.style.display='block';clearTimeout(window._tt);window._tt=setTimeout(()=>e.style.display='none',ms||3000)}
function needLogin(){if(window.__nl)return;window.__nl=1;try{if(!document.querySelector('header'))shell(TITLE);loginView();window.__nlo=new MutationObserver(function(){if(!TOKEN&&!document.querySelector('#pw')){try{loginView()}catch(e){}}});window.__nlo.observe(document.getElementById('app'),{childList:true,subtree:false})}catch(e){location.reload()}}
function logout(){try{caches.delete('3mak-api-v3');caches.delete('3mak-api-v2');caches.delete('3mak-api-v1')}catch(e){}localStorage.removeItem('tk_'+ROLE);TOKEN='';try{MENU=0;document.querySelectorAll('.mbg,.mnu').forEach(function(e){e.remove()})}catch(e){}window.__nl=0;try{if(window.__nlo)window.__nlo.disconnect()}catch(e){}if(ROLE!='customer'){needLogin();return}location.reload()}
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function plainTiles(o){var G=L.GridLayer.extend({createTile:function(c){var t=document.createElement('canvas'),s=this.getTileSize();t.width=s.x;t.height=s.y;var x=t.getContext('2d');x.fillStyle='#F1EFE9';x.fillRect(0,0,s.x,s.y);x.strokeStyle='#E2DFD6';x.strokeRect(0,0,s.x,s.y);return t}});if(!window.__pt){window.__pt=1;try{toast('الخريطة التفصيلية غير متاحة الآن. الدبوس والمسار شغالين على خلفية بسيطة')}catch(e){}}return new G(o||{})}
function phfix(x){var s=String(x==null?"":x).replace(/[\u0660-\u0669]/g,function(c){return c.charCodeAt(0)-1632}).replace(/[\u06F0-\u06F9]/g,function(c){return c.charCodeAt(0)-1776}).replace(/[\s\-().\u200e\u200f\u202a-\u202e]/g,"");if(/^(\+|00)?201[0125][0-9]{8}$/.test(s))s="0"+s.replace(/^(\+|00)?20/,"");return s}
function phok(x){return /^01[0125][0-9]{8}$/.test(phfix(x))}
function money(n){return '\u2067'+Math.round(+n||0)+'\u00a0ج.م\u2069'}
function ordItems(a){return '<div class=oits>'+(a||[]).map(function(i){var q=+i.qty||1,u='/photo/'+(+i.id||0)+'?s=1';return '<div style="display:flex;align-items:center;gap:10px;padding:8px;margin:6px 0;background:#fff;border:1px solid #E3E3E3;border-radius:14px;box-shadow:0 1px 6px rgba(0,0,0,.07);color:#000"><span style="flex:none;width:52px;height:52px;border-radius:10px;background:#F2F2F2;overflow:hidden;display:flex;align-items:center;justify-content:center;font-size:22px"><img src="'+u+'" alt="" loading=lazy onerror="this.remove()" style="width:100%;height:100%;object-fit:cover"></span><span style="flex:1;min-width:0"><span style="display:block;font-weight:900;font-size:16px;line-height:1.35;overflow-wrap:anywhere">'+q+' × '+esc(i.name)+'</span><span style="display:flex;justify-content:space-between;gap:8px;margin-top:4px;font-size:15px;font-weight:700"><span style="color:#444">'+money(i.price)+'</span><b style="color:#F55906;white-space:nowrap">'+money(q*(+i.price||0))+'</b></span></span></div>'}).join('')+'</div>'}
function t12(ts,sec){try{var d=new Date(ts*1000),f=new Intl.DateTimeFormat('en-GB',{timeZone:'Africa/Cairo',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).formatToParts(d),o={};f.forEach(function(x){o[x.type]=x.value});var h=+o.hour,h12=h%12||12;return h12+':'+o.minute+(sec?':'+o.second:'')+' '+(h<12?'صباحا':'مساء')}catch(e){return ''}}
function hh12(v){var m=/^(\d{1,2}):(\d{2})/.exec(String(v||''));if(!m)return String(v||'');var h=+m[1];return (h%12||12)+':'+m[2]+' '+(h<12?'صباحا':'مساء')}
function dt12(ts){try{var d=new Date(ts*1000),f=new Intl.DateTimeFormat('en-GB',{timeZone:'Africa/Cairo',day:'numeric',month:'numeric'}).format(d);return f+' · '+t12(ts)}catch(e){return ''}}
function arU(n,o,t,f,m){n=Math.floor(n);return n==1?o:n==2?t:(n>=3&&n<=10)?n+' '+f:n+' '+m} function arMin(n){return arU(n,'دقيقة','دقيقتين','دقائق','دقيقة')} function arHr(n){return arU(n,'ساعة','ساعتين','ساعات','ساعة')} function timeAgo(ts){const m=Math.floor((Date.now()/1000-ts)/60);return m<1?'الآن':m<60?'من '+arMin(m):'من '+arHr(Math.floor(m/60))}
/* theme */
function applyTheme(){document.documentElement.setAttribute('data-theme',localStorage.getItem('theme')||'light')}
function toggleTheme(){localStorage.setItem('theme',(localStorage.getItem('theme')||'light')=='light'?'dark':'light');applyTheme()}
applyTheme();
/* sound */
let AC=null;
function unlockAudio(){try{AC=AC||new (window.AudioContext||window.webkitAudioContext)();if(AC.state==='suspended')AC.resume()}catch(e){}}
document.addEventListener('click',unlockAudio);document.addEventListener('touchstart',unlockAudio);
function beep(n){try{unlockAudio();if(!AC)return;n=n||3;for(let i=0;i<n;i++){const o=AC.createOscillator(),g=AC.createGain();o.connect(g);g.connect(AC.destination);o.frequency.value=880;g.gain.value=0.4;const t=AC.currentTime+i*0.5;o.start(t);o.stop(t+0.3)}}catch(e){}
 try{if(navigator.vibrate&&(!navigator.userActivation||navigator.userActivation.hasBeenActive))navigator.vibrate([300,150,300])}catch(e){}}
/* polling on version counter */
function watch(fn,ms){let last=null,busy=false;const tick=async()=>{if(busy||document.hidden)return;busy=true;try{const r=await fetch('/api/ver');const j=await r.json();bchk(j.b);if(j.v!==last){last=j.v;window.__cs=0;await fn();if(window.__cs)last=null}}catch(e){}busy=false};
 tick();setInterval(tick,ms||4000);document.addEventListener('visibilitychange',()=>{if(!document.hidden){last=null;tick()}})}
/* image resize to jpeg dataURL */
function resizeImage(file,max){return new Promise((res,rej)=>{const fr=new FileReader();fr.onerror=rej;fr.onload=()=>{const im=new Image();im.onerror=rej;im.onload=()=>{let w=im.width,h=im.height;const s=Math.min(1,(max||400)/Math.max(w,h));w=Math.round(w*s);h=Math.round(h*s);const c=document.createElement('canvas');c.width=w;c.height=h;const x=c.getContext('2d');x.fillStyle='#fff';x.fillRect(0,0,w,h);x.drawImage(im,0,0,w,h);res(c.toDataURL('image/jpeg',0.6))};im.src=fr.result};fr.readAsDataURL(file)})}
/* shell */
const CSS=`:root{--bg:#111;--card:#1d1d1d;--fg:#eee;--mut:#aaa;--gold:#d4af37;--inp:#000;--btn2:#444}
[data-theme=light]{--bg:#f4f1e8;--card:#fff;--fg:#222;--mut:#666;--gold:#8a6d00;--inp:#fff;--btn2:#e6e0cc}
body{font-family:system-ui,-apple-system,"Segoe UI","Noto Sans Arabic",Roboto,Tahoma,Arial,sans-serif;line-height:1.55;margin:0;background:var(--bg);color:var(--fg);direction:rtl}
header{background:#000;color:#d4af37;border-bottom:2px solid #d4af37;padding:10px 12px;display:flex;justify-content:space-between;align-items:center;position:sticky;top:0;z-index:5}
header b{font-size:18px}#app{padding:10px;max-width:640px;margin:auto}
.card{background:var(--card);color:var(--fg);border-radius:10px;padding:12px;margin:8px 0;box-shadow:0 1px 3px #0003}
input,select,textarea{width:100%;box-sizing:border-box;padding:10px;margin:5px 0;font-size:16px;border:1px solid var(--gold);background:var(--inp);color:var(--fg);border-radius:6px;font-family:inherit}
button{background:#d4af37;color:#000;font-weight:bold;border:0;padding:10px 14px;border-radius:6px;font-size:16px;margin:3px;font-family:inherit}
button.alt{background:var(--btn2);color:var(--gold)}button.red{background:#c62828;color:#fff}button.sm{padding:5px 10px;font-size:14px}
header button{margin:0 2px;padding:6px 10px;font-size:15px}
.st{font-weight:bold;color:var(--gold)}#toast{display:none;position:fixed;bottom:20px;left:8%;right:8%;background:#333;color:#fff;padding:10px;border-radius:8px;text-align:center;z-index:50}
small,.mut{color:var(--mut)}h2,h3{color:var(--gold)}a{color:var(--gold)}.row{display:flex;justify-content:space-between;align-items:center;gap:6px}.row>small{white-space:nowrap;flex-shrink:0}
.tabs{display:flex;gap:4px;flex-wrap:wrap}.tabs button{flex:1;min-width:70px}.tabs button.on{background:#d4af37;color:#000}.tabs button:not(.on){background:var(--btn2);color:var(--gold)}
img.food{width:64px;height:64px;object-fit:cover;border-radius:8px;margin-inline-end:8px}
.chip{display:inline-block;background:var(--btn2);color:var(--gold);border-radius:12px;padding:3px 10px;margin:2px;font-size:13px}
.banner{background:#d4af37;color:#000;font-weight:bold;text-align:center;border-radius:10px;padding:10px;margin:8px 0}
.ov{position:fixed;inset:0;background:#000c;z-index:40;display:flex;align-items:center;justify-content:center;padding:20px}
footer{text-align:center;padding:14px;color:var(--mut);font-size:14px}
.big .card{font-size:20px}.big button{font-size:20px;padding:14px 18px}.new{border:2px solid #d4af37}
@media print{header,button,footer,.noprint{display:none!important}body{background:#fff;color:#000}.card{box-shadow:none;border:1px solid #000}}`;
var BK3D='.bk i,.bk b{animation:none!important;transform:none!important}.bk i::after,.bk b::after{display:none!important}.bk{color:#FFF;text-shadow:0 -0.006em 0 #FFD9C2,0.006em 0.012em 0 #E04A00,0.012em 0.024em 0 #D24300,0.018em 0.036em 0 #C53D00,0.024em 0.048em 0 #B73800,0.030em 0.060em 0 #A93300,0.036em 0.072em 0 #9B2E00,0.042em 0.084em 0 #8C2900,0.048em 0.096em 0 #7E2400,0.05em 0.115em 0.03em #5A1A00,0.07em 0.15em 0.09em rgba(60,15,0,.45);font-weight:900;font-size:inherit;line-height:1;text-align:center;direction:ltr;white-space:nowrap;overflow:visible;padding-bottom:.17em;font-family:Arial Black,Helvetica Neue,Arial,Roboto,sans-serif}.bk span{display:inline-block}.bk i,.bk b{position:relative;display:inline-block;font-style:normal;font-weight:inherit}.bk i{will-change:transform;transform-origin:15% 65%;z-index:1;animation:k3s 6.5s infinite}.bk i::after,.bk b::after{content:attr(data-t);position:absolute;left:0;top:0;text-shadow:none;color:transparent;-webkit-text-fill-color:transparent;pointer-events:none;background-image:linear-gradient(105deg,transparent 28%,rgba(255,170,0,.9) 37%,#FFD23F 43%,#FFF4C2 47.5%,#FFFFFF 50%,#FFF4C2 52.5%,#FFD23F 57%,rgba(255,170,0,.9) 63%,transparent 72%);background-size:260% 100%;background-repeat:no-repeat;-webkit-background-clip:text;background-clip:text;background-position:120% 0;filter:drop-shadow(0 0 .045em rgba(255,185,30,.95));animation:k3sh 6.5s infinite}.bk b{will-change:transform;transform-origin:80% 65%;z-index:2;animation:k3m 6.5s infinite}.bk b::after{animation-delay:.22s}@keyframes k3s{0.00%{transform:perspective(520px) translateX(.27em) rotateY(0deg) translateX(-.27em) translateZ(0px);animation-timing-function:cubic-bezier(.5,0,.25,1)}15.38%{transform:perspective(520px) translateX(.27em) rotateY(360deg) translateX(-.27em) translateZ(0px)}56.92%{z-index:3;transform:perspective(520px) translateX(.27em) rotateY(360deg) translateX(-.27em) translateZ(0px);animation-timing-function:cubic-bezier(.15,.7,.2,1)}60.77%{transform:perspective(520px) translateX(.27em) rotateY(360deg) translateX(-.27em) translateZ(200px)}62.31%{transform:perspective(520px) translateX(.27em) rotateY(360deg) translateX(-.27em) translateZ(200px);animation-timing-function:cubic-bezier(.5,0,.3,1.4)}68.46%{z-index:3;transform:perspective(520px) translateX(.27em) rotateY(360deg) translateX(-.27em) translateZ(0px)}68.47%{z-index:1}75.38%{opacity:1}78.77%{opacity:.25}80.00%{opacity:.25}86.15%{opacity:1}100.00%{transform:perspective(520px) translateX(.27em) rotateY(360deg) translateX(-.27em) translateZ(0px)}}@keyframes k3m{0.00%{transform:perspective(520px) translateZ(0px)}75.38%{z-index:2;transform:perspective(520px) translateZ(0px);animation-timing-function:cubic-bezier(.15,.7,.2,1)}78.77%{transform:perspective(520px) translateZ(145px)}80.00%{transform:perspective(520px) translateZ(145px);animation-timing-function:cubic-bezier(.5,0,.3,1.4)}86.15%{z-index:5;transform:perspective(520px) translateZ(0px)}86.16%{z-index:2}100.00%{transform:perspective(520px) translateZ(0px)}}@keyframes k3sh{0%{background-position:120% 0}18.46%{background-position:120% 0;animation-timing-function:cubic-bezier(.4,0,.6,1)}32.31%{background-position:-20% 0}33.85%{background-position:120% 0}35.38%{background-position:120% 0;animation-timing-function:cubic-bezier(.4,0,.6,1)}49.23%{background-position:-20% 0}50.77%,100%{background-position:120% 0}}.bk b::before{content:"";position:absolute;right:-.02em;top:.02em;width:.3em;height:.3em;pointer-events:none;opacity:0;background:linear-gradient(90deg,transparent,#fff 50%,transparent) center/100% 7% no-repeat,linear-gradient(0deg,transparent,#fff 50%,transparent) center/7% 100% no-repeat,radial-gradient(circle,#fff 0,rgba(255,225,110,.85) 22%,transparent 62%);animation:k3sp 6.5s infinite;animation-delay:.22s}@keyframes k3sp{0%,26.92%{transform:scale(0) rotate(0);opacity:0}32.31%{transform:scale(1.15) rotate(45deg);opacity:1}36.92%{transform:scale(0) rotate(90deg);opacity:0}43.08%{transform:scale(0) rotate(0);opacity:0}49.23%{transform:scale(1.15) rotate(45deg);opacity:1}53.08%,100%{transform:scale(0) rotate(90deg);opacity:0}}@media(prefers-reduced-motion:reduce){.bk i,.bk b,.bk i::after,.bk b::after,.bk b::before{animation:none}}header .ht{display:block;line-height:1.1}header .bk b{font-size:inherit;font-weight:inherit}.bk .sf{animation:none;margin-inline-start:.22em;font-size:.55em}.bk{margin:6px 0}';function t3d(t,sz){var m=/^3mak(?: (.*))?$/.exec(t||'');if(!m)return esc(t);return '<div class=bk data-fit="'+sz+'" style="font-size:'+sz+'px"><span><i data-t=3>3</i><b data-t=mak>mak</b></span>'+(m[1]?'<span class=sf>'+esc(m[1])+'</span>':'')+'</div>'}
function fit3d(){document.querySelectorAll('.bk[data-fit]').forEach(function(e){var mx=+e.dataset.fit,h=e.closest('header'),w;if(h){var sib=h.children[1];w=h.clientWidth-(sib?sib.offsetWidth:0)-30}else{var cd=e.closest('.card');w=(cd?cd.clientWidth-36:e.parentElement.clientWidth)-4};var s=mx;e.style.fontSize=s+'px';e.style.display='inline-block';while(e.offsetWidth>w&&s>16){s-=1;e.style.fontSize=s+'px'}e.style.display='';e.dataset.fs=s})}window.addEventListener('resize',fit3d);
function shell(title,extraHdr){
 document.title=title;document.head.insertAdjacentHTML('beforeend','<meta name=viewport content="width=device-width,initial-scale=1"><style>'+CSS+BK3D+'</style>');
 document.body.dir='rtl';
 document.body.innerHTML=`<header><span class=ht>${/^3mak/.test(title)?t3d(title,46):'🍔 '+esc(title)}</span><span>${extraHdr||''}<button class=alt id=thm>🌓</button>${TOKEN?'<button class=alt id=lo>خروج</button>':''}</span></header><div id=app></div><footer id=ft></footer><div id=toast></div>`;
 $('#thm').onclick=toggleTheme;fit3d();setTimeout(fit3d,400);if($('#lo'))$('#lo').onclick=logout;
 fetch('/api/settings').then(r=>r.json()).then(s=>{window.SET=s;const p=s.contact_phone;if(p)$('#ft').innerHTML='تواصل معنا: '+telA(p);if(window.onSettings)window.onSettings(s)}).catch(()=>{})}
function loginView(){
 $('#app').innerHTML=`<div class=card><img src=/logo-${ROLE}.png style="width:120px;display:block;margin:auto">${ROLE=='courier'?'<input id=cph placeholder="رقم التليفون" inputmode=tel autocomplete=off>':''}<input id=pw placeholder="اكتب الكود" inputmode=numeric autocomplete=off><div id=lerr role=alert style="display:none;color:#C62828;font-weight:800;font-size:15px;margin:2px 2px 6px;line-height:1.5"></div><button id=go>دخول</button></div>`;
 try{['#lo','#alb','#nb','#bn'].forEach(function(_s){var _e=$(_s);if(_e)_e.style.display='none'})}catch(e){}
 fit3d();setTimeout(fit3d,400);var le=function(t){var e=$('#lerr');if(e){e.textContent=t||'';e.style.display=t?'block':'none'}};$('#pw').addEventListener('input',function(){le('')});var AR=function(x){return String(x||'').replace(/[\u0660-\u0669]/g,function(d){return d.charCodeAt(0)-1632}).replace(/[\u06F0-\u06F9]/g,function(d){return d.charCodeAt(0)-1776})};$('#go').onclick=async()=>{const k=AR($('#pw').value).trim();var _ph=AR(($('#cph')||{}).value).replace(/[^0-9+]/g,'');if(ROLE=='courier'&&!_ph){le('اكتب رقم التليفون');$('#cph').focus();return}if(!k){le('اكتب الكود الأول');$('#pw').focus();return}le('');window.__quiet=1;window.__apiErr='';var r;try{r=await api('login',{phone:k,password:k,role:ROLE,cphone:_ph})}finally{window.__quiet=0}if(r&&r.token){localStorage.setItem('tk_'+ROLE,r.token);TOKEN=r.token;location.reload()}else le(window.__apiErr||'تعذر الدخول، اتأكد من النت وجرب تاني')}}
function start(main){shell(TITLE);if(!TOKEN)return loginView();try{var _a=$('#app');if(_a&&!_a.innerHTML.trim()){_a.innerHTML='<div id=skl class=card style="text-align:center;font-weight:800"><div style="height:14px;width:60%;margin:8px auto;border-radius:7px;background:#E3E3E3"></div><div style="height:14px;width:80%;margin:8px auto;border-radius:7px;background:#EEE"></div>جاري التحميل...</div>';setTimeout(function(){var k=document.getElementById('skl');if(k)k.insertAdjacentHTML('beforeend','<div style="font-weight:600;font-size:14px;margin-top:6px">السيرفر بيصحى، ثواني ويشتغل</div>')},6000)}}catch(e){}main()}

(function(){var pushed=false,ign=0;function deep(){try{return !!(window.isDeep&&window.isDeep())}catch(e){return false}}
function sync(){if(document.hidden)return;if(deep()&&!pushed){try{history.pushState({n:1},'');pushed=true}catch(e){}}else if(!deep()&&pushed){pushed=false;ign=1;try{history.back()}catch(e){ign=0}}}
setInterval(sync,400);
/* exit guard: first Back on the main screen shows a hint, a second Back within 2.5 s leaves the app */
(function(){var armed=false,hint=0,t=0;function arm(){if(armed)return;try{if(history.state&&history.state.s){armed=true;return}history.pushState({s:1},'');armed=true}catch(e){}}
setTimeout(arm,600);
window.addEventListener('popstate',function(e){try{if(ign||pushed||deep())return;if(e.state&&e.state.s)return;if(!armed)return;armed=false;try{toast('اضغط رجوع مرة أخرى للخروج')}catch(x){}clearTimeout(t);t=setTimeout(arm,2500)}catch(x){}})})();
window.__navSync=sync;window.addEventListener('popstate',function(){if(ign){ign=0;return}if(!pushed)return;pushed=false;try{window.onBack&&window.onBack()}catch(e){}sync()})})();

/* pull-down-to-refresh: drag the page down from the top, release, and the app reloads with the newest files. Login and cart live in localStorage so they survive. */
(function(){var sy=null,dy=0,busy=false,el=null,TH=55;
try{document.documentElement.style.overscrollBehaviorY='contain'}catch(e){}
function mk(){if(el)return el;el=document.createElement('div');el.style.cssText='position:fixed;top:0;left:50%;margin-left:-20px;width:40px;height:40px;transform:translateY(-60px);z-index:2147483000;background:#F55906;color:#fff;font:900 22px/40px sans-serif;text-align:center;border-radius:50%;box-shadow:0 2px 8px rgba(0,0,0,.25);pointer-events:none;will-change:transform;transition:none';el.textContent='↓';document.body.appendChild(el);return el}
function hide(){if(el){el.style.transition='none';el.style.transform='translateY(-60px)'}}
var bar=null;function barOn(on){if(!bar){bar=document.createElement('div');bar.style.cssText='position:fixed;top:0;left:0;right:0;height:3px;background:#F55906;z-index:2147483000;pointer-events:none;transform-origin:right;transition:none';document.body.appendChild(bar)}bar.style.display=on?'block':'none'}
function atTop(){return(window.pageYOffset||document.documentElement.scrollTop||document.body.scrollTop||0)<=0}
function blocked(t){try{for(var n=t;n&&n!==document.body&&n.nodeType===1;n=n.parentNode){var c=n.className;if(typeof c==='string'&&c.indexOf('leaflet')>=0)return true;var g=n.tagName;if(g==='INPUT'||g==='TEXTAREA'||g==='SELECT')return true;var cs=getComputedStyle(n);if((cs.overflowY==='auto'||cs.overflowY==='scroll')&&n.scrollHeight>n.clientHeight&&n.scrollTop>0)return true}
var f=document.querySelectorAll('textarea,input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=search]):not([type=file])');for(var i=0;i<f.length;i++){if(f[i].value&&f[i].offsetParent)return true}}catch(e){}return false}
function go(){busy=true;hide();barOn(true);var done=function(){barOn(false);busy=false};
if(navigator.onLine===false){done();return}
try{Promise.resolve(window.__ptr?window.__ptr():0).then(done,done)}catch(e){done()}}
var raf=0;
document.addEventListener('touchstart',function(e){if(busy||e.touches.length!==1){sy=null;return}if(!atTop()||blocked(e.target)){sy=null;return}sy=e.touches[0].clientY;dy=0},{passive:true});
document.addEventListener('touchmove',function(e){if(sy===null||busy)return;dy=e.touches[0].clientY-sy;if(dy<=6||!atTop()){hide();return}if(raf)return;raf=requestAnimationFrame(function(){raf=0;if(sy===null)return;var b=mk();b.style.transform='translateY('+(Math.min(dy,100)-50)+'px)';b.textContent=dy>TH?'↻':'↓'})},{passive:true});
document.addEventListener('touchend',function(){if(sy!==null&&!busy&&dy>TH)go();else hide();sy=null;dy=0},{passive:true});
document.addEventListener('touchcancel',function(){hide();sy=null;dy=0},{passive:true})})();

function telA(p){var d=String(p||'').replace(/[^0-9+]/g,'');if(!d)return '';return '<a href="tel:'+d+'" data-u="tel:'+d+'" onclick="event.stopPropagation();if(window.Android&&Android.openUrl){Android.openUrl(this.dataset.u);return false}" style="font-weight:800;color:#1976D2;text-decoration:none">📞 '+esc(String(p))+'</a>'}

var __b0=null,__bnew=false;window.__so=(navigator.onLine===false);
function bchk(b){if(!b)return;if(__b0===null){var _pv=null;try{_pv=localStorage.getItem('bid_'+ROLE)}catch(e){}__b0=(window.__so&&_pv)?_pv:b;try{localStorage.setItem('bid_'+ROLE,__b0)}catch(e){}if(__b0===b)return}if(b!==__b0&&!__bnew){__bnew=true;if(document.hidden){location.reload();return}var d=document.createElement('div');d.id='updbar';d.setAttribute('style','position:fixed;left:12px;right:12px;bottom:76px;z-index:99999;background:#fff;color:#000;border:1px solid #F55906;border-radius:14px;padding:12px;box-shadow:0 4px 18px rgba(0,0,0,.25);display:flex;align-items:center;justify-content:space-between;gap:10px;font-weight:800');d.innerHTML='<span>فيه تحديث جديد للتطبيق</span><button onclick="location.reload()" style="background:#F55906;color:#fff;border:0;border-radius:10px;padding:10px 16px;font-weight:900;font-size:16px">حدّث الآن</button>';document.body.appendChild(d)}}
document.addEventListener('visibilitychange',function(){if(!document.hidden&&__bnew)location.reload()});
try{if(localStorage.getItem('kicked')){localStorage.removeItem('kicked');window._km='حسابك اتفتح من جهاز تاني، سجّل الدخول تاني';setTimeout(function(){try{window._kt=Date.now()+4100;toast(window._km,4000)}catch(e){}},900)}}catch(e){}
(function(){var s=document.createElement('style');s.id='tyU';s.textContent='html body,html body button,html body input,html body select,html body textarea{font-family:system-ui,-apple-system,"Segoe UI","Noto Sans Arabic",Roboto,Tahoma,Arial,sans-serif!important}html body{line-height:1.55;overflow-wrap:break-word;font-variant-numeric:lining-nums tabular-nums;-webkit-text-size-adjust:100%;text-size-adjust:100%}html body button{line-height:1.35}html body [style*="font-size:10px"]{font-size:12px!important}html body [style*="font-size:11px"],html body [style*="font-size:12px"],html body [style*="font-size:12.5px"],html body [style*="font-size: 12px"]{font-size:13px!important}html body [style*="font-weight:500"],html body [style*="font-weight:600"]{font-weight:700!important}html body ::placeholder{opacity:1;color:#767676}';(document.head||document.documentElement).appendChild(s)})();

/* ===== 3mak one palette =====
   Every colour in the customer, partner, driver and admin apps comes from this one block.
   Change a value here and all four apps follow. Values are chosen for sunlight contrast
   on cheap phones (white text needs >=4.5:1 on a fill, body text >=4.5:1 on white). */
var THM_CSS=`/* ==== 3mak one palette: the single place every colour in all four apps is defined ==== */
:root{color-scheme:light;
--c-brand:#F55906;--c-brand-btn:#CE4403;--c-brand-ink:#B23C00;--c-brand-soft:#FFF3EC;--c-on-brand:#FFFFFF;
--c-bg:#FFFFFF;--c-surface:#FFFFFF;--c-surface-2:#F5F5F5;
--c-text:#111111;--c-text-2:#222222;--c-muted:#3A3A3A;--c-muted-2:#5A5A5A;
--c-line:#D5D5D5;--c-input-line:#949494;
--c-danger:#C62828;--c-danger-bg:#FDECEC;--c-danger-line:#E8AFAF;
--c-ok:#2E7D32;--c-ok-ink:#1B5E20;--c-ok-bg:#E6F4E8;
--c-warn:#A94F00;--c-warn-ink:#8A4B00;--c-warn-bg:#FFF3E0;--c-warn-line:#F0B36B;
--c-info:#1565C0;--c-toast:#1F1F1F;
--st-pay:#7B1FA2;--st-new:#1565C0;--st-accepted:#5E35B1;--st-ready:#8A5A00;--st-picked:#00695C;--st-delivered:#2E7D32;--st-failed:#C62828;--st-cancelled:#5F6368;
--st-pay-bg:#F6E9FA;--st-new-bg:#E7EFFC;--st-accepted-bg:#ECE8FA;--st-ready-bg:#FFF3D6;--st-picked-bg:#E0F2EF;--st-delivered-bg:#E6F4E8;--st-failed-bg:#FDECEA;--st-cancelled-bg:#EFEFEF;
--bg:var(--c-bg)!important;--card:var(--c-surface)!important;--fg:var(--c-text)!important;--mut:var(--c-muted)!important;--gold:var(--c-brand-ink)!important;--inp:var(--c-surface)!important;--btn2:var(--c-surface-2)!important}
/* page, text, cards */
html,body{background:var(--c-bg)!important;color:var(--c-text)!important}
body{color:var(--c-text)}
h2,h3,.rn,.on,.why,.ln,.tlw summary b,.mp,.mph,.stgnow,.pzpt,.pzpl,.pzpn,.mflock{color:var(--c-text)}
small,.mut,.row small,.card small,.oc small,.oh small,.hint,.mpa,.stl,.bx small,.tlw summary,.tlw .ev time,.tlw .ot,#fab .fl,footer{color:var(--c-muted)!important}
a,.st,.tlw .ev a{color:var(--c-brand-ink)}
.card,.oc,.oh,.bx,.cinf,.pzpbx,.pzpo{background:var(--c-surface);color:var(--c-text);border-color:var(--c-line)}
input,select,textarea{background:var(--c-surface)!important;color:var(--c-text)!important;border-color:var(--c-input-line)!important}
input::placeholder,textarea::placeholder{color:var(--c-muted-2)!important;opacity:1}
input:focus,select:focus,textarea:focus{border-color:var(--c-brand)!important}
/* header */
header{background:var(--c-brand)!important;color:var(--c-on-brand)!important}
header b,header .ht,header small,header .sb,header .sbi{color:var(--c-on-brand)!important}
header button,header button.alt{background:var(--c-surface)!important;color:var(--c-brand-ink)!important;border:0!important}
/* buttons */
button{background:var(--c-brand-btn);color:var(--c-on-brand)}
button.alt{background:var(--c-surface);color:var(--c-brand-ink);border:1.5px solid var(--c-brand)}
button.red,button.danger,.red{background:var(--c-danger);color:var(--c-on-brand)}
button:disabled{opacity:.5}
.tabs button.on,.nav button.on,.pills button.on,.sht button.on,.mchip.on,.mi.on{background:var(--c-brand-btn);color:var(--c-on-brand)}
.tabs button:not(.on),.nav button:not(.on),.pills button:not(.on),.sht button:not(.on),.mchip{background:var(--c-surface);color:var(--c-brand-ink);border-color:var(--c-brand)}
.mi{background:var(--c-surface)!important;color:var(--c-text)!important;border-bottom-color:var(--c-line)!important}
.mi.on{background:var(--c-brand-soft)!important;color:var(--c-brand-ink)!important}
.hb{background:var(--c-surface)!important;color:var(--c-brand-ink)!important}
.colb{background:var(--c-ok)!important;color:var(--c-on-brand)!important}
.sectcard{background:var(--c-brand-btn)!important;color:var(--c-on-brand)!important}
.navb,.nfr{background:var(--c-info);color:var(--c-on-brand)}
.nfb{background:var(--c-surface);color:var(--c-info)}
#nb button{background:var(--c-brand-btn);color:var(--c-on-brand)}
.mflock.on{background:var(--c-brand-btn);color:var(--c-on-brand)}
.fl{border-color:var(--c-brand)!important;color:var(--c-brand-ink)!important}
.chip{background:var(--c-surface);color:var(--c-brand-ink);border:1px solid var(--c-brand)}
.banner{background:var(--c-brand-btn);color:var(--c-on-brand)}
.bkb{background:var(--c-surface)!important;color:var(--c-text)!important;border-color:var(--c-input-line)!important}
#toast{background:var(--c-toast);color:var(--c-on-brand)}
.ov,.mbg{background:rgba(0,0,0,.55)}
#offb{background:#333333;color:var(--c-on-brand)}
/* one status colour set for every app */
.sbar{color:var(--c-on-brand)}
.sbar.ok,.sbar.st-delivered{background:var(--st-delivered)}
.sbar.no,.sbar.st-failed{background:var(--st-failed)}
.sbar.pr{background:var(--c-brand-btn)}
.sbar.st-pay{background:var(--st-pay)}
.sbar.st-new{background:var(--st-new)}
.sbar.st-accepted{background:var(--st-accepted)}
.sbar.st-ready{background:var(--st-ready)}
.sbar.st-picked{background:var(--st-picked)}
.sbar.st-cancelled,.sbar.st-rejected,.sbar.st-released{background:var(--st-cancelled)}
.sc,.bd{color:var(--c-on-brand)}
.bd{background:var(--c-danger)}
/* notices, warnings, ok/danger text */
.nd:not([style*="background"]){background:var(--c-warn-bg)!important}
.nd:not([style*="color"]){color:var(--c-warn-ink)!important}
.nd:not([style*="border"]){border:1px solid var(--c-warn-line)!important}
.nd.w:not([style*="background"]),.warnb:not([style*="background"]){background:var(--c-danger-bg)!important}
.nd.w:not([style*="color"]),.warnb:not([style*="color"]){color:var(--c-danger)!important}
.tlw .ev.x span{color:var(--c-danger)}
.hpill i{background:var(--c-ok)}
.hpill.off i{background:var(--c-danger)}
.mlpin{background:var(--c-danger);border-color:var(--c-surface)}
.me{background:var(--c-info);border-color:var(--c-surface)}
.stt div{background:var(--c-brand-soft)}
.stt b,.stt small{color:var(--c-text)}
.sum .sx{background:var(--c-surface);border-color:var(--c-line)}
.wal,.mh{background:var(--c-brand);color:var(--c-on-brand)}
.wal b,.wal small,.mh b,.mh small{color:var(--c-on-brand)}
.sheet,.mnu,.sub,#fab{background:var(--c-surface)}
.grip,.stg i,.stg u{background:var(--c-line)}
.pn{background:var(--c-brand);border-color:var(--c-surface)}
.stg i.d,.stg u.d{background:var(--c-brand)}
.stg i.c{background:var(--c-brand);box-shadow:0 0 0 4px var(--c-brand-soft)}
/* splash */
#splash{background:var(--c-bg)}
.splogo{color:var(--c-brand)}
.spin{border-color:var(--c-brand-soft);border-top-color:var(--c-brand)}
.spbtn{background:var(--c-brand-btn);color:var(--c-on-brand)}
.spmsg{color:var(--c-muted)}`;
window.THM={status:function(s){s=String(s||'');if(s=='rejected')s='cancelled';return 'var(--st-'+s+')'},
 statusBg:function(s){s=String(s||'');if(s=='rejected')s='cancelled';return 'var(--st-'+s+'-bg)'},
 colors:function(n){return 'var(--c-'+n+')'}};
(function(){var s=document.createElement('style');s.id='pal3';s.textContent=THM_CSS;
 function put(){try{(document.documentElement||document.head).appendChild(s)}catch(e){}}
 put();
 if(document.readyState==='loading'){document.addEventListener('DOMContentLoaded',put)}else{setTimeout(put,0)}
 window.addEventListener('load',put)})();
