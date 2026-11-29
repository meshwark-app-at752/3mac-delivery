window.__CFG={role:'cust',first:0,tasks:function(){return []},refresh:function(){try{refresh()}catch(e){}}};
(function(){
var CFG=window.__CFG,ROLE=CFG.role,au=new Audio('/snd-HV2.mp3'),unl=false,q=0,lock=false;au.preload='auto';
window.beep=function(){};
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function hm(ts,sec){return typeof t12=='function'?t12(ts,sec):''}
var st=document.createElement('style');st.textContent='.ln{font-weight:900;font-size:19px;margin:8px 0 6px;color:#000000;line-height:1.4}.nd{background:#F55906;color:#fff;font-weight:900;font-size:17px;border-radius:12px;padding:9px 12px;margin:4px 0 8px}.nd.w{background:#D32F2F}.stg{display:flex;align-items:center;margin:8px 4px 2px}.stg i{width:14px;height:14px;border-radius:50%;background:#DDD;display:block}.stg i.d{background:#F55906}.stg i.c{background:#F55906;box-shadow:0 0 0 4px #FBD3BC}.stg u{flex:1;height:3px;background:#DDD}.stg u.d{background:#F55906}.stl{display:flex;justify-content:space-between;font-size:14px;color:#3A3A3A;margin-bottom:8px}.bxs{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin:6px 0}.bx{background:#fff;border:1.5px solid #E5E5E5;border-radius:12px;padding:8px 12px;min-width:0}.bx.f{grid-column:1/3}.bx small{display:block;color:#3A3A3A;font-size:13px}.bx b{font-size:14px;word-break:break-word}.tlw{margin-top:6px;border-top:1px solid #EEE;padding-top:4px}.tlw summary{color:#3A3A3A;font-size:15px;cursor:pointer;padding:4px 0}.tlw .ot{display:none}.tlw[open] .ot{display:inline}.tlw[open] .lt{display:none}.tlw summary b{color:#000000}.tlw .ev{display:flex;gap:10px;font-size:15px;padding:2px 0}.tlw .ev time{color:#3A3A3A;min-width:44px}.tlw .ev.x span{color:#D32F2F;font-weight:700}';document.head.appendChild(st);var s2=document.createElement("style");s2.textContent=".oc{background:#fff;border:1px solid #CFCFCF;border-radius:14px;padding:12px;margin:10px 0;color:#000}.oh{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:8px}.rn{font-size:19px;font-weight:900;color:#000}.on{font-size:16px;font-weight:900;color:#000}.sbar{color:#fff;font-weight:900;font-size:17px;border-radius:10px;padding:10px 12px;text-align:center;line-height:1.4}.sbar.ok{background:#2E7D32}.sbar.no{background:#C62828}.sbar.pr{background:#F55906}.why{font-size:16px;font-weight:900;color:#000;margin:8px 2px 0;line-height:1.5}.oc .nd{margin-top:8px}.oi{display:flex;justify-content:space-between;gap:10px;align-items:baseline;padding:8px 2px;border-top:1px solid #E3E3E3;color:#000}.oi span{font-size:15px;font-weight:900;color:#000;white-space:nowrap}.oi b{font-size:16px;font-weight:900;color:#000;text-align:left;word-break:break-word}.nc{font-size:14px;font-weight:700;color:#000;margin-top:8px}.oc .tlw{border-top:1px solid #E3E3E3}.oc .tlw summary{color:#000;font-size:14px;font-weight:700}.oc .tlw .ev{color:#000;font-size:14px;font-weight:700}.oc .tlw .ev time{color:#000}.stg2{display:flex;margin:14px 0 8px}.sg{flex:1;text-align:center;position:relative;min-width:0}.sg+.sg:before{content:\"\";position:absolute;top:14px;left:50%;width:100%;height:4px;background:#D5D5D5;z-index:0}.sg.r+.sg:before{}.sg.r:before{background:#2E7D32}.sg.c:before{background:#2E7D32}.cr{position:relative;z-index:1;display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:50%;background:#D5D5D5;color:#fff;font-style:normal;font-weight:900;font-size:16px}.sg.d .cr{background:#2E7D32}.sg.c .cr{background:#F55906;width:38px;height:38px;margin:-5px 0 -5px;box-shadow:0 0 0 4px #FBD3BC}.sg span{display:block;margin-top:6px;font-size:13px;line-height:1.3;font-weight:900;color:#555;padding:0 1px}.sg.d span{color:#000}.sg.c span{color:#F55906;font-size:14px}";document.head.appendChild(s2);
var WHOA={customer:'العميل',restaurant:'المطعم',admin:'الإدارة',courier:'الطيار'};
function sh(e){var k=e.k,n=e.note?': '+e.note:'';return k=='placed'?'تم إرسال الطلب':k=='accepted'?'المطعم قبل'+(e.prep?' (تجهيز '+e.prep+' دقيقة)':''):k=='ready'?'الطلب جاهز':k=='picked'?'تم تعيين طيار لطلبك':k=='collected'?'الطيار استلم الطلب':k=='delivered'?'تم التسليم':k=='rejected'?'المطعم رفض'+n:k=='cancelled'?'تم الإلغاء من '+(e.r=='courier'?'الطيار':(WHOA[e.r]||'الإدارة'))+n:k=='released'?(e.c?'تم سحب الطلب من الطيار '+e.c+n:'جاري البحث عن طيار آخر'):k=='failed'?'تعذر التوصيل'+n:(e.text||'')}
window.OUI={esc:esc,hm:hm,
 line:function(o){var t=String(o.line||'').replace(/^طلب #\d+،\s*/,'').replace(/\s?#\d+/g,'');var w=/^(rejected|cancelled|failed|released)$/.test((o.tl&&o.tl.length?o.tl[o.tl.length-1].k:''));return '<div class=ln'+(w?' style="color:#C62828"':'')+'>'+esc(t)+'</div>'+(o.need?'<div class=nd>'+esc(o.need)+'</div>':'')},
 stage:function(o){if(o.stage==null||o.stage<0)return '';var L=['تم إرسال الطلب','المطعم بيجهز طلبك',o.st2||'الطلب جاهز','الطيار في الطريق إليك','تم التسليم'],h='<div class=stg2>';for(var i=0;i<5;i++){var d=i<o.stage||o.stage==4,cu=i==o.stage&&o.stage<4;h+='<div class="sg'+(i<=o.stage?' r':'')+(d?' d':cu?' c':'')+'"><i class=cr>'+(d?'\u2713':'')+'</i><span>'+L[i]+'</span></div>'}return h+'</div>'},
 boxes:function(a){return '<div class=bxs>'+a.filter(function(x){return x&&x[1]!==''&&x[1]!=null}).map(function(x){return '<div class="bx'+(x[2]?' f':'')+'"><small>'+x[0]+'</small><b>'+x[1]+'</b></div>'}).join('')+'</div>'},
 tl:function(o,open){var t=o.tl||[];if(!t.length)return '';var l=t[t.length-1];return '<details class=tlw'+(open?' open':'')+'><summary><span class=lt><b>'+hm(l.ts)+'</b> '+esc(sh(l))+'</span><span class=ot><b>الخط الزمني</b></span></summary>'+t.map(function(e){var bad=/^(rejected|cancelled|released|failed)$/.test(e.k);return '<div class="ev'+(bad?' x':'')+'"><time>'+hm(e.ts)+'</time><span>'+esc(sh(e))+'</span></div>'}).join('')+'</details>'}};
function unlock(){if(unl)return;unl=true;try{au.muted=true;var p=au.play();var done=function(){au.pause();au.currentTime=0;au.muted=false};if(p&&p.then)p.then(done).catch(function(){unl=false});else done()}catch(e){unl=false}}
document.addEventListener('click',unlock);document.addEventListener('touchstart',unlock);
function play(){q=1;next()}
function next(){if(!q||(!au.paused&&!au.ended))return;q=0;try{au.muted=false;au.currentTime=0;var p=au.play();if(p&&p.then)p.then(function(){lock=false}).catch(function(){lock=true})}catch(e){lock=true}try{navigator.vibrate&&navigator.vibrate([300,150,300])}catch(e){}}
setInterval(next,700);
window.ALERT={play:play,dis:function(i){var m=MSG[i];if(!m)return;if(m.task){var t=T[m.key];if(t)t.d=t.s}else m.until=0;m.hide=1;draw()}};
var box=document.createElement('div');box.id='alb';box.style.cssText='position:fixed;top:0;left:0;right:0;z-index:99999;direction:rtl;pointer-events:none';
var MSG=[];
function line(c,t,i){return '<div onclick="ALERT.dis('+i+')" style="pointer-events:auto;background:'+c+';color:#fff;font-weight:900;font-size:17px;padding:11px 14px;border-bottom:2px solid #fff;text-align:center">'+t+'</div>'}
function draw(){if(document.body&&!box.parentNode)document.body.appendChild(box);var now=Date.now(),h='';if(lock)h+='<div onclick="document.getElementById(\'alb\').dispatchEvent(new Event(\'unl\'))" style="pointer-events:auto;background:#1F1F1F;color:#fff;font-weight:900;font-size:17px;padding:12px;text-align:center">🔔 اضغط هنا لتفعيل صوت التنبيه</div>';MSG=MSG.filter(function(m){return !m.hide&&(m.keep||m.until>now)});var ev=MSG.filter(function(m){return !m.task}),tk=MSG.filter(function(m){return m.task});[ev,tk].forEach(function(g){if(!g.length)return;var m=g[g.length-1];h+=line(m.c,m.t+'',MSG.indexOf(m))});box.innerHTML=h}
box.addEventListener('unl',function(){unlock();lock=false;play();draw()});
window.__refresh=function(){try{CFG.refresh&&CFG.refresh()}catch(e){}};
/* ---- escalation 2/5/10 min for tasks that need an action ---- */
var KEY='al3_'+ROLE;function ld(){try{return JSON.parse(localStorage.getItem(KEY)||'{}')}catch(e){return{}}}
var T=ld(),inited=false;
function J(x){return esc(x.what)+(x.tail?'، '+esc(x.tail):'')}
function tick(){var ts;try{ts=CFG.tasks()}catch(e){return}if(!ts)return;var now=Date.now(),set={},bump=false,fresh=false;MSG=MSG.filter(function(m){return!m.task});
 ts.forEach(function(x){set[x.key]=1;var t=T[x.key];if(!t){t={t0:x.t0,s:0};T[x.key]=t;if(!inited&&CFG.first&&x.t0>now-120000){fresh=true;t.f=now}}
  var el=(now-t.t0)/1000,s=el>=600?3:el>=300?2:el>=120?1:0;if(s>t.s){t.s=s;bump=true}
  if(t.s==3){if(t.d!==t.s)MSG.push({task:1,key:x.key,keep:1,c:'#B00020',t:'⚠️ '+J(x)+' بقاله أكتر من 10 دقايق'})}
  else if(t.s>=1){if(t.d!==t.s)MSG.push({task:1,key:x.key,keep:1,c:'#F55906',t:'⏰ تذكير: '+J(x)})}
  else if(t.f&&now-t.f<12000)MSG.push({task:1,until:t.f+12000,c:'#F55906',t:'🔔 '+esc(x.what)})});
 for(var k in T)if(!set[k])delete T[k];
 try{localStorage.setItem(KEY,JSON.stringify(T))}catch(e){}
 inited=true;if(bump||fresh)play();draw()}
setInterval(tick,2000);setTimeout(tick,1500);
/* ---- instant events: long-poll (server holds the request up to 20s and answers the moment something happens) ---- */
var since=-1,fails=0;
function sleep(ms){return new Promise(function(r){setTimeout(r,ms)})}
async function loop(){while(true){if(document.hidden||typeof TOKEN==='undefined'||!TOKEN){await sleep(1500);continue}
 try{var ac=new AbortController(),to=setTimeout(function(){ac.abort()},30000);var r=await fetch('/api/events?since='+since+(since>=0?'&wait=20':''),{headers:{'X-Token':TOKEN},signal:ac.signal});clearTimeout(to);
  if(r.status==401){await sleep(5000);continue}var j=await r.json();if(since<0){since=j.last;continue}since=j.last;fails=0;
  if(j.events&&j.events.length){var snd=false,now=Date.now();j.events.forEach(function(e){MSG.push({until:now+12000,c:e.warn?'#B00020':'#F55906',t:'🔔 '+esc(e.text)+(e.need?'<br><small style="color:#fff;opacity:.92">👉 '+esc(e.need)+'</small>':'')});if(e.snd)snd=true});if(snd)play();draw();window.__refresh()}
 }catch(e){fails++;await sleep(Math.min(3000*fails,10000))}}}
loop();document.addEventListener('visibilitychange',function(){if(!document.hidden){window.__refresh()}});
})();

