#!/bin/bash
# 3mak LIVE deploy step: admin + courier + restaurant skins, money-unit, sw cache v5.
# Idempotent. Exits non-zero on any doubt so the Render build fails and the
# previous live deploy keeps serving.
set -eu
SHA=8ab3a3de73bf550f75823ac5e0fee1f7c6bbb46f
B="https://raw.githubusercontent.com/meshwark-app-at752/3mac-delivery/$SHA"

for f in admin.html courier.html restaurant.html sw.js customer.html common.js 3mak-ui.css; do
  [ -f "$f" ] || { echo "fix5: missing $f"; exit 1; }
done

CUST_BEFORE=$(md5sum customer.html common.js 3mak-ui.css customer-app.js 2>/dev/null | awk '{print $1}' | tr '\n' ' ')

curl -fsSLo /tmp/f4.zip "$B/2-3mak_fix4.zip" || { echo "fix5: fetch f4 failed"; exit 1; }
curl -fsSLo /tmp/sk2.zip "$B/1-3mak_skins2.zip" || { echo "fix5: fetch sk2 failed"; exit 1; }
curl -fsSLo /tmp/fx2.zip "$B/1-3mak_fix2.zip" || { echo "fix5: fetch fx2 failed"; exit 1; }

python3 - <<'PY' || exit 1
import zipfile, gzip, shutil, re, sys, os

def ex(zip_path, names):
    zf = zipfile.ZipFile(zip_path)
    have = set(zf.namelist())
    for n in names:
        if n not in have:
            print("fix5: %s missing in %s" % (n, zip_path)); sys.exit(1)
        zf.extract(n)

ex('/tmp/f4.zip', ['money-unit.js', 'admin_skin4_d114.html.gz', 'courier_skin4_c94.html.gz'])
ex('/tmp/sk2.zip', ['admin-ui.css', 'courier-ui.css'])
ex('/tmp/fx2.zip', ['restaurant_skin_c97.html.gz'])

for src, dst in [('admin_skin4_d114.html.gz', 'admin.html'),
                 ('courier_skin4_c94.html.gz', 'courier.html'),
                 ('restaurant_skin_c97.html.gz', 'restaurant.html')]:
    with gzip.open(src, 'rb') as i, open(dst, 'wb') as o:
        shutil.copyfileobj(i, o)

if not os.path.exists('3-jsqr.min.js'):
    print('fix5: 3-jsqr.min.js missing'); sys.exit(1)
shutil.copyfile('3-jsqr.min.js', 'jsqr.min.js')
if os.path.getsize('jsqr.min.js') < 100000:
    print('fix5: jsqr.min.js too small'); sys.exit(1)
print('fix5: jsqr.min.js', os.path.getsize('jsqr.min.js'))

s = open('courier.html', encoding='utf-8').read()
m = re.search(r'<script src=/money-unit\.js[^>]*></script>', s)
if not m:
    print('fix5: money-unit tag not found in courier.html'); sys.exit(1)
tag = m.group(0)
inline = s.find('money=function(')
if inline != -1 and s.rfind(tag) < inline:
    s = s.replace(tag, '', 1)
    i = s.rfind('</body>')
    if i < 0:
        print('fix5: no </body> in courier.html'); sys.exit(1)
    s = s[:i] + tag + '\n' + s[i:]
    open('courier.html', 'w', encoding='utf-8').write(s)
print('fix5: courier tag after inline money=', s.rfind(tag) > inline)

w = open('sw.js', encoding='utf-8').read()
w = w.replace('3mak-pages-v4', '3mak-pages-v5').replace('3mak-api-v3', '3mak-api-v4')
if '3mak-pages-v5' not in w:
    print('fix5: sw.js cache name not found'); sys.exit(1)
open('sw.js', 'w', encoding='utf-8').write(w)
print('fix5: sw cache v5 ok')

r = open('restaurant.html', encoding='utf-8').read()
print('fix5: restaurant keeps the #cb/#nv clearance rules (parity with TEST)', '#cb{' in r, '#nv{' in r)
PY

CUST_AFTER=$(md5sum customer.html common.js 3mak-ui.css customer-app.js 2>/dev/null | awk '{print $1}' | tr '\n' ' ')
if [ "$CUST_BEFORE" != "$CUST_AFTER" ]; then
  echo "fix5: customer/shared files changed - aborting"; exit 1
fi


# --- v2: bring admin-ui.css / courier-ui.css up to the verified TEST versions ---
if ! grep -q 'sectcard{position:relative' admin-ui.css; then
cat >> admin-ui.css <<'CSSADM'

/* ---- fix1 (builder, TEST only): money glyph must come from EmojiLocal even where the app's own !important font rule wins ---- */
html body:not(#k3) *:not(#k3),html body:not(#k3) *:not(#k3)::before,html body:not(#k3) *:not(#k3)::after{font-family:'IBM Plex Sans Arabic','EmojiLocal',system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif!important}
/* fix1b: give the long cart placeholder room (customer only, harmless elsewhere) */
html body:not(#k3) #lm::placeholder{font-size:11px!important;letter-spacing:0!important;opacity:.85}

/* ---- fix2 (builder, TEST only): cart bar clearance + 2-line name clamp ---- */
#cb{bottom:calc(76px + env(safe-area-inset-bottom))!important}
#nv{height:calc(74px + env(safe-area-inset-bottom))!important}
html body:not(#k3) #list .card>div>div:first-child>div:first-child,
html body:not(#k3) #list .card .nm,
html body:not(#k3) #tiles .tile .tn,
html body:not(#k3) #tiles .tile b,
html body:not(#k3) #clist .card b,
html body:not(#k3) #items .card .nm,
html body:not(#k3) #items .it b,
html body:not(#k3) .oits .nm,
html body:not(#k3) .card>div>b:first-child,
html body:not(#k3) .row>b{display:-webkit-box!important;-webkit-line-clamp:2!important;-webkit-box-orient:vertical!important;overflow:hidden!important;text-overflow:ellipsis!important;overflow-wrap:anywhere!important}
/* restaurant tab bar: stop the labels being clipped at 390/360/320 */
.d3bar .tabs button{height:auto!important;min-height:60px!important;padding:5px 1px 7px!important;overflow:visible!important}
.d3bar .tabs button span:not(.d3ic){line-height:1.15!important;white-space:nowrap!important}
.d3bar{overflow:visible!important}

/* fix: numeric badges (.bd) were absolutely positioned inside .sectcard buttons that had no
   positioning context, so they landed at the page corner and pushed 5px of horizontal scroll.
   Anchoring them to their card keeps them inside the viewport. */
.sectcard{position:relative}

CSSADM
fi
if ! grep -q 'restaurant tab bar: stop the labels being clipped' courier-ui.css; then
cat >> courier-ui.css <<'CSSCOU'

/* ---- fix1 (builder, TEST only): money glyph must come from EmojiLocal even where the app's own !important font rule wins ---- */
html body:not(#k3) *:not(#k3),html body:not(#k3) *:not(#k3)::before,html body:not(#k3) *:not(#k3)::after{font-family:'IBM Plex Sans Arabic','EmojiLocal',system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif!important}
/* fix1b: give the long cart placeholder room (customer only, harmless elsewhere) */
html body:not(#k3) #lm::placeholder{font-size:11px!important;letter-spacing:0!important;opacity:.85}

/* ---- fix2 (builder, TEST only): cart bar clearance + 2-line name clamp ---- */
#cb{bottom:calc(76px + env(safe-area-inset-bottom))!important}
#nv{height:calc(74px + env(safe-area-inset-bottom))!important}
html body:not(#k3) #list .card>div>div:first-child>div:first-child,
html body:not(#k3) #list .card .nm,
html body:not(#k3) #tiles .tile .tn,
html body:not(#k3) #tiles .tile b,
html body:not(#k3) #clist .card b,
html body:not(#k3) #items .card .nm,
html body:not(#k3) #items .it b,
html body:not(#k3) .oits .nm,
html body:not(#k3) .card>div>b:first-child,
html body:not(#k3) .row>b{display:-webkit-box!important;-webkit-line-clamp:2!important;-webkit-box-orient:vertical!important;overflow:hidden!important;text-overflow:ellipsis!important;overflow-wrap:anywhere!important}
/* restaurant tab bar: stop the labels being clipped at 390/360/320 */
.d3bar .tabs button{height:auto!important;min-height:60px!important;padding:5px 1px 7px!important;overflow:visible!important}
.d3bar .tabs button span:not(.d3ic){line-height:1.15!important;white-space:nowrap!important}
.d3bar{overflow:visible!important}

CSSCOU
fi
echo "fix5v2: css admin=$(wc -c < admin-ui.css) courier=$(wc -c < courier-ui.css)"

for f in money-unit.js admin-ui.css courier-ui.css jsqr.min.js; do
  [ -s "$f" ] || { echo "fix5: $f not produced"; exit 1; }
done
echo "fix5: done; admin=$(wc -c < admin.html) courier=$(wc -c < courier.html) restaurant=$(wc -c < restaurant.html) sw=$(wc -c < sw.js) money=$(wc -c < money-unit.js)"

# --- fix6: /api/settings cache must be keyed per role (customer vs courier shared one entry) ---
GZ="$(ls -v ./*server140*.py.gz 2>/dev/null | tail -1)"
[ -n "$GZ" ] || { echo "fix6: server gz not found"; exit 1; }
gunzip -c "$GZ" > server.py.new
python3 - <<'PY' || exit 1
import sys, ast
s = open('server.py.new', encoding='utf-8').read()
if 'settings_role_' not in s:
    print('fix6: role-keyed settings cache missing'); sys.exit(1)
if 'settings_auth' in s:
    print('fix6: old shared settings_auth key still present'); sys.exit(1)
ast.parse(s)
print('fix6: settings cache keyed by role ok')
PY
mv server.py.new server.py
echo "fix6: server.py $(wc -c < server.py)"

echo "fix7: ALL STEPS OK"
