set -e
python3 - <<'PYS'
s=open('customer-app.js',encoding='utf-8').read()
old="if(view=='home'){band(1);h="
new="if(view=='home'){band(1);var _ob=document.getElementById('band');if(_ob)_ob.remove();h="
assert s.count(old)==1, 'home anchor not found or not unique'
s2=s.replace(old,new)
assert len(s2)-len(s)==len(new)-len(old), 'length delta mismatch'
for m in ['ج.م','typeList','hdrow','function band(on)','money(','💵']:
    assert s2.count(m)==s.count(m), 'marker changed: '+m
open('customer-app.js','w',encoding='utf-8').write(s2)
PYS
echo "fix14: remove orange band from customer home ok"
