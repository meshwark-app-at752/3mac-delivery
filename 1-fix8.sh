#!/bin/bash
# 3mak: courier duty — an expired 8h shift must close itself, so the next start is a real new shift
# (with the face check) instead of a stale open row that keeps duty=true and assigns no orders.
set -eu
GZ="$(ls -v ./*server141*.py.gz 2>/dev/null | tail -1)"
[ -n "$GZ" ] || { echo "fix8: server gz not found"; exit 1; }
gunzip -c "$GZ" > server.py.new
python3 - <<'PY' || exit 1
import sys, ast
s = open('server.py.new', encoding='utf-8').read()
if 'off_by=\'auto\' where uid=? and on_at>off_at", (now(), uid))' not in s:
    print('fix8: duty auto-close missing'); sys.exit(1)
if 'مش محتاج تبدأ تاني' not in s:
    print('fix8: already-on-duty message missing'); sys.exit(1)
if 'settings_role_' not in s:
    print('fix8: fix6 regression - role-keyed settings cache missing'); sys.exit(1)
ast.parse(s)
print('fix8: duty auto-close ok')
PY
mv server.py.new server.py
echo "fix8: server.py $(wc -c < server.py)"
