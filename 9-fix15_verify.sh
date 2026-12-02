set -e
python3 - <<'PYS'
import os
def sz(p): return os.path.getsize(p)
expect = {
 'customer.html': 11660,
 'customer-app.js': 110524,
 'sw.js': 3672,
 'common.js': 36877,
 'courier.html': 303554,
 'admin.html': 350825,
 'restaurant.html': 84116,
 'server.py': 426428,
}
for f, s in expect.items():
    assert sz(f) == s, 'fix15 verify: %s size %s != %s' % (f, sz(f), s)
srv = open('server.py', encoding='utf-8').read()
assert 'cats' in srv and 'rest_late_guard' in srv, 'server143 markers missing'
assert '__getRetry' in open('common.js', encoding='utf-8').read(), 'auto-retry marker missing'
print('fix15 verify ok')
PYS
