#!/bin/bash
# 3mak: /api/settings cache must be keyed per role (customer vs courier were sharing one entry).
set -eu
GZ="$(ls -v ./*server140c.py.gz 2>/dev/null | tail -1)"
[ -n "$GZ" ] || { echo "fix6: server gz not found"; exit 1; }
gunzip -c "$GZ" > server.py.new
python3 - <<'PY'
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
