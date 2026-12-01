#!/usr/bin/env python3
"""3mak money-model build (TEST): turns the published files into the new-model files.
Each entry: source file in the repo, target file, and a gzip+base64 unified diff (zero-context).
Fails loudly if any source file does not match exactly, so a broken build never ships."""
import base64, gzip, os, sys

SPEC = [
    ('server91.py', 'server92.py',
     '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'
     '1pbh7Ma5u5rJoIG0JxGDsw/+F3p9pMZBZAAA'
    ),
    ('admin_d91.html', 'admin_d92.html',
     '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'
    ),
    ('courier_c72.html', 'courier_c73.html',
     'H4sIAP9tDmsC/+1XTU/bWBTd91e8YRa2FWICqGUakoA0U6mbbrIdVZETGxHJsZHtQJl2FoUEquzmNyCUkJZhUKhm0tn1Vzz/mzn3'
     'PTt2IC6hQvMlFmDHeb4f595z7s3mJsuvLa8srrAcXVbZ5uajPGtuqbWG4W9r9Vf6TtvfVn9UeD/shF0+CDv8ExMfOmGPhcd8yM/5'
     'R3w4ZmE3PBJf8TFue2FHWWy5jrWvunrgBoatvdTWYdyyfet1yvDv/BKHD/iZfPcifMvHyqICZ7gN3/ExU3IwsWPs11pWsO2a5bKy'
     '65rGFmwrG4o4c4FXcYX/8JD3+ZVSVPhpeMRHCK/P+ABf9xQtpzAVZmXEv8DXVXRcUxaXEVwqqFP+ASf7IklxeYtzQ3i65Gc30/r5'
     'UY4wc3V/t1EzWkGlkEbuko8QWlem9yuy6qZtRK8IcHIJ8mmEhhIUJkDvArAxWRsjvwtptE+J0hXPVdyP+aX84iQ8DDsiSVSko8Ve'
     'yW27LqJ/86ag5emB2fQbbtsJavV9AOxZfmC0PcMJFG2jRt8VC5r2cvHeGoEg+/91QoJPVKRB2MNxFJ0hqg7eGk3hc0rxSkvL1Eab'
     'oOPTwhOWe1pYk1TczpWVktncZQ3b8P1yw/DMSuqz5+5VSv6O4VRk/IyCi7NCL8gGyDER8UeqhVZaEudL9YqSe2EE27qHsptqVae+'
     'o3YAOMj5CIePS0v1SmkJ7mb7TKwSsgAYSR8CWWCFq8j3HLU7zPa5ZVn+HX1ST70DdlGXDAH1gNom1YxdMKBPkYiohgC9Azy6FNER'
     '738BAbfVumM0/WnzqZJmevGtILAtc05HzA/2bau8gCYP8n7zJ6u4/N3Oq4XIPwiBsD3LbAYggMQ9rQxJg4EH4/jAJGRiQjYa0mx8'
     'U6zqplUPMmIW/xWSsHvvWPow0dBIP++zi4mOYCV/n/BSBqFKCUIkx1Pa+4V2dl3zP0ihSQh/A2FmTcOEukJsBeJQ67tGg1GaGYwg'
     'iuvYTceqORYm9IaS0QxiVJxDT+IaiK44EYp/gT+0a6w858gEsE0CirnacG3XK3678mzth9WVhethJlFkhFpUBC8f9GYOvaGJuVx4'
     'LDZYXFdxpbm51XYaQdN12J5h21bwXNVeN1zHD1i1XH32/TrWrG+qmmcFbc9hWIWeq/HcPgfj/6B5fEPD+AfKLNoCRPHFbqPrehSM'
     'ti5doLDllBDlo/taTFRagud2jfgBfQtZXKNOSjfo9SNijOjQM6jHYfR4um2JOcKSwF6uLmn9mNkSC5Q822ssZPD5xn4Uq3rM6JS8'
     'p0sfu0/0+qtlWj74hFXrkmWApN10Lfk3t1yl8U4tjsNoccxKrXYLvLe4mpadZBMmzTyhNVds/T3krybKhS+pDrP2TG1WnJEgzR/p'
     'GOYuYh6MBMu7FGDauEr0tZu7lhdLz62TEHZ/oxJObBLjpyxuGU17hrmIH6IlQNED8UMIUPXk2O5JWAd8pNNT9NAITduJZzoN3YGA'
     'FMjGOUHYCWMxgEhqBZRXVGk8/vw++YFCeX/+k9b7qP8PREFoqoXHNK/0CeuiQeRZjaq756sa/W78NwtVXs7UWnyAtrsH4bpH4Zpn'
     'v/wqsUr2qjmlKl3mOfiftT9er+gsV2ayND6I74P4/oPi+xc1hG6//RQAAA=='
    ),
    ('3-restaurant_c77.html', '3-restaurant_c78.html',
     'H4sIAP9tDmsC/+1Y3W4TRxS+5ykGh2Z3cbJxfiDIzpq0EFVI9IreIRQmu+N4yu7MancccB1LTUJChHpD28tKVVWhhBSK0kCBXvYp'
     'dm95gj5Cz8ysf2OHgKgoFCGc9ezM+fnO+c454/l5ND5dGJtGeficQfPzJ8YRrZiffXrZalTzjjHn0RXk+jiOHRdHXnluqZw8Sg6S'
     'nWQ33UDpZvICJTvp7eR+8hjW9pMHcxNL5a5DEb9ZnotDzMrpFhzbTR7o/S/SzXQb/sJ+9RbkGnnQaoeuyBufKCkTIGawLJD0ItnX'
     'kn5JN9LbyJTP8O8uLCZ7yQE83ks3rW7pQUG6ZVc496y88SoNQ43MxLg8CGgcU85eLQxgOgCjHqXrSJqYbgyQx2+SY5klnQOsHw+X'
     'FGJ6lCQUi7pPnFyFMzEe069JcaoQ3sp1+70Ln+sAZZ+K1kmX+zwqjkwtzF6cnsp1FEckwJRRttyrXX0aJUgsmVmZifV4dfXqNcv2'
     'CVsWVWtYqvUGtcfvdsKALDvAoRk6ZS0jM3OJRx6JxgUPi5PhLRRzn3pohBBSCrHngZnFs7BcyB1COsMytHHAa0y0vIkD7PvwipGb'
     '6CIWBDaI+PRkoVCwbMEvcxf75IqIQLBp4Gh84XNjrFHltahosFpAIuoaYwFlNUGKxtS4R5epMMY8XO9+DSGpFo24yiNhNJVerbQH'
     'Scv+ilNmGobacBhc5fax4FXMAQJtA3EfJ/sdTLUIhSp/e6iOGHluUy+DM0OZ24yI3oTRPmfEzjZlrEUvt79DHV4iKVFXDGRmO3uI'
     'afUiOAi75ol8u+Kt4Agtgj1OXiEJT6urBWts0auRbMnFcVV+1esiypZFtCgJLFdLIA/9r0tnJzyd3JKildJ0Ax6fgNIXmsiSz10Y'
     'WMOqzYWzU+emzmXVRkbgDcougJ5uDTJK7dqGLbePVewg7sfsIG2/kK5eoE9CMKRqLwp+DLmP0zUI4V4fcMNEViIevHE3MPKmpMNc'
     '4bzR0xhawTOKxoCGock1EMcugVlEQUQGrjyWAfwFFlUbL8VqszWgOrSkejQOfaihSz53b5QCHC1TpmoTFKGSTxkZrxK6XBXFSXs2'
     'Vx6ajkWdBc/SuxJMBAS9q2FW0UKHOSOPQTLdTr5FILKV8HtA1B04DekECZU8lRsh49IN++ik0+rTNfi/nRwoAWDAQw0oiNRaduFR'
     'HrgnxQ4xa0sGInnaVyjsviqoStSb9GJVHrYVSnvvsAPDC49GjmPI5F6MSCwMSNDBvGil6BAmyqRDfz1D/9G2nn8v2zp04TAYHZWf'
     'Jx1DtkzjfFerb5WJYk9n10w0/r1RYLBdKvodKkK6yIVuY149QMzDJWoGrlAz+gJVqTFXgFIUEFa7JEhgUqsBYVy4eOlLx6GAlRUR'
     'UYsYun4oepSFNYGo5xCGVrAPc0fuVIPErklthgNiNXPde8LOHmqHkGykmUPqdcA94njEpWB89wm3X6oLKb/MozpIRlBKXVLlPmSC'
     'k1MlaR34vplDPo0FGChiiG9NCHCNM9en7g0nF+MVsuBRYUoTqNe0oMw+AiY+hyiqre0j2k3si85hhUihFBEGKk159D7E8k/A/ufO'
     'cYXydeDCO8IVeBsuKnBXVzso92LVqcQwdDySQxVAt6srctfotpc8k70lXbc+3DApMswCGc4pMuC4zlzUDl3bDghWw+UsFihy8E1M'
     'BcIhNY2gPkEhsovEk3W0Qb0xGZ7iKdMYIQzYp2AZU0HQi2F7sQWRXndb602rBDkSWY3MC8FxLEwDWuymDoqCwbBK2gqfY8+02r42'
     '4Xrwnrig6tYdaM7P0zt6iPkGiqIZ2VnuqpqFYKzYggy8c4TDMoJnJlH+zNSgCEI7UNxr+V5xpLGsYlijo60nu0J9El8tXCv5RCDP'
     'YTXfly5UrIaI6g0vgws6N0yclwK8TMzK2NmZgtUEBNyqSWBf5qN076lqZQ/knemJmqgg8xSrYDCCx9+AV2psa+2T36WX0P2lY7Ik'
     'NJvDIwVBakeIDYoQGxIhdjhC8NnOirBPV1jlgquMKEbAQZgSBC56+ujJ0Or1eCtd0/exP2BhTc6EB6gfDPl6X089yROJxUP4ei/Z'
     'Rcnvas7cR3//9P2zNi4ABvFjgrrSR46i97WKVo3SqjvX0/bh5qDDerTKBLwGiT5m0VFZlJn9Wmz+mHnDq9ksVLNZXc3UbzMwHwAC'
     'sl3Kbqs65qmG/KNmY9cpX5/jocrTnjbsyjHhemcEbELTy+SUB92YuvxTvqnBtt3kGevv5LKLd0HRPZKw8HDb11PH0ZMEcG7IuAAj'
     'ymbyK0jZKeoL7x7EbsfqmSJ8vESOvGvrW0Gp8+vB5DRcvHmIXSrqRfscjAptOnVCbGq66dt2eteam1CKWvoqPHJYJQOz4pd1Kg1g'
     '6FA52n1RD4kjawjCrktC4eSoLBITp3MKmUq/Y4wzkpNTTxWzZVgXVRoD3cgK5bV4wScwdoordMmH25AtyC1xAbyGJcd4+eMPKGvG'
     'HXt6czhXzn4W/ABS7y0Pux9T9D+Tov8AjbOasQ4cAAA='
    ),
    ('customer-app_c83.js', 'customer-app_c84.js',
     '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'
    ),
    ('customer_c71.html', 'customer_c72.html',
     'H4sIAP9tDmsC/82OPQrCQBCF+5xi2CZKiMFCREjiNp4jyBpRURNm1V5JQMVLiIU/GDGVeJPZ2ziYA9haPN6Dbx7zpAS32QGHJaXl'
     '+lrhOF2ARhUITy31IpnF6PbTtDHR3VWgmi0Bg3gYIyTzGDHBQESRTqd9PWpU3R5izaYbvelJJXAoTG72JgO2zKzpTDegs8mYvOjC'
     'ZEMHoAuVdGd2/DKTU8G+5asr95hdgU70oNLs7LoIfa/6FVrO78Xt/1r8AeMOVtByAQAA'
    ),
]

def apply_patch(text, patch):
    src = text.splitlines(keepends=True)
    out, i = [], 0
    pl = patch.splitlines(keepends=True)
    n = 0
    while n < len(pl):
        ln = pl[n]
        if ln.startswith('@@'):
            head = ln.split('@@')[1].strip()
            parts = head.split(' ')[0].lstrip('-').split(',')
            old_start = int(parts[0])
            old_count = int(parts[1]) if len(parts) > 1 else 1
            target = old_start if old_count == 0 else old_start - 1
            n += 1
            while i < target:
                out.append(src[i]); i += 1
            while n < len(pl) and not pl[n].startswith('@@'):
                l2 = pl[n]
                if l2.startswith(' '):
                    if i >= len(src) or src[i] != l2[1:]:
                        raise SystemExit('context mismatch at line %d' % (i + 1))
                    out.append(src[i]); i += 1
                elif l2.startswith('-'):
                    if i >= len(src) or src[i] != l2[1:]:
                        raise SystemExit('remove mismatch at line %d' % (i + 1))
                    i += 1
                elif l2.startswith('+'):
                    out.append(l2[1:])
                n += 1
            continue
        n += 1
    out.extend(src[i:])
    return ''.join(out)

here = os.path.dirname(os.path.abspath(__file__))
for src, dst, blob in SPEC:
    p = os.path.join(here, src)
    if not os.path.exists(p):
        raise SystemExit('missing source: ' + src)
    text = open(p, encoding='utf-8').read()
    patch = gzip.decompress(base64.b64decode(blob)).decode('utf-8')
    res = apply_patch(text, patch)
    open(os.path.join(here, dst), 'w', encoding='utf-8').write(res)
    print('built', dst, len(res))
print('money-model build OK')
