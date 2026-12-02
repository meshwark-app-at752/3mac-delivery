/* 3mak offline view: cache pages + last loaded data (read only). Writes are blocked by common.js when offline. */
var P='3mak-pages-v6',A='3mak-api-v5';
var R=(new URL(location.href).searchParams.get('r')||'customer').replace(/[^a-z]/g,'');
self.addEventListener('install',function(e){self.skipWaiting();e.waitUntil(caches.open(P).then(function(c){return fetch('/'+R).then(function(r){if(r.status!==200)return [];var cp=r.clone();return c.put('/'+R,r).then(function(){return cp.text()}).then(function(t){var u=['/logo.png','/logo3.png'],m,re=/(?:src|href)=["']?(\/[A-Za-z0-9_.\-]+\.js(?:\?[A-Za-z0-9_=.\-]*)?)/g;while((m=re.exec(t)))if(u.indexOf(m[1])<0&&m[1].indexOf('face-api')<0)u.push(m[1]);return u})}).catch(function(){return ['/common.js']}).then(function(L){return Promise.all(L.map(function(u){return fetch(u).then(function(r){if(r.status===200)return c.put(u,r)}).catch(function(){})}))})}))});
self.addEventListener('activate',function(e){e.waitUntil(caches.keys().then(function(ks){return Promise.all(ks.filter(function(k){return (k.indexOf('3mak-pages-')===0&&k!==P)||(k.indexOf('3mak-api-')===0&&k!==A)}).map(function(k){return caches.delete(k)}))}).then(function(){return clients.claim()}))});
function tmo(p,ms){return new Promise(function(res,rej){var t=setTimeout(function(){rej(new Error('t'))},ms);p.then(function(r){clearTimeout(t);res(r)},function(x){clearTimeout(t);rej(x)})})}
function trim(c,re,n){c.keys().then(function(ks){ks=ks.filter(function(k){return re.test(new URL(k.url).pathname+new URL(k.url).search)});for(var i=0;i<ks.length-n;i++)c.delete(ks[i])}).catch(function(){})}
function mark(r){var h=new Headers(r.headers);h.set('X-3mak-Cached','1');return new Response(r.body,{status:r.status,statusText:r.statusText,headers:h})}
self.addEventListener('fetch',function(e){var q=e.request;if(q.method!=='GET')return;var u=new URL(q.url);if(u.origin!==location.origin)return;
 if(u.pathname==='/api/ver'){e.respondWith(fetch(q).catch(function(){return new Response('{"v":"offline"}',{headers:{'Content-Type':'application/json','X-3mak-Cached':'1'}})}));return}
 if(u.pathname==='/api/events'||u.pathname==='/sw.js')return;
 if(/^\/api\/(orders|order\/track)(\/|$)/.test(u.pathname)){e.respondWith(fetch(q).catch(function(){return new Response('{"error":"لا يوجد اتصال بالإنترنت. برجاء الاتصال بالشبكة لعرض حالة الطلب","offline":true}',{status:503,headers:{'Content-Type':'application/json','Cache-Control':'no-store'}})}));return}
 if(/\.(png|mp3|webp|jpg|bin)$/.test(u.pathname)||/^\/(rpic|adpic|secpic|models)\//.test(u.pathname)){e.respondWith(caches.open(P).then(function(c){return c.match(q).then(function(hit){
  var net=function(){return fetch(q).then(function(r){if(r&&r.status===200){c.put(q,r.clone()).then(function(){return c.keys()}).then(function(ks){if(ks.length>250)for(var i=0;i<60;i++)c.delete(ks[i])}).catch(function(){})}return r})};
  if(hit){if(u.search.indexOf('v=')<0)net().catch(function(){});return hit}
  return net().catch(function(){return Response.error()})})}));return}
 var api=u.pathname.indexOf('/api/')===0,store=api?A:P,key=q;
 if(api){var t=(q.headers.get('X-Token')||'').slice(0,8);key=new Request(u.pathname+u.search+(u.search?'&':'?')+'__u='+t)}
 e.respondWith(caches.open(store).then(function(c){return c.match(key).then(function(hit){
  var net=fetch(q).then(function(r){if(r&&r.status===200){try{c.put(key,r.clone()).then(function(){trim(c,api?/^\/api\//:/^\/(photo|rpic|adpic|secpic)\//,api?150:250)},function(){})}catch(x){}}return r});
  return (hit?tmo(net,4000):net).catch(function(){return hit?(api?mark(hit):hit):Response.error()})})}))});
