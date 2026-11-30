import os, re, json, sqlite3, hashlib, secrets, time, threading, mimetypes, base64, ssl, traceback
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    CAIRO = ZoneInfo("Africa/Cairo")
except Exception:
    CAIRO = timezone(timedelta(hours=2))

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
PG = DATABASE_URL.startswith("postgres")
SQLITE_PATH = os.environ.get("DB_PATH", "food.db")
HERE = os.path.dirname(os.path.abspath(__file__))


def _build_id():
    try:
        import hashlib
        h = hashlib.md5()
        for fn in sorted(os.listdir(HERE)):
            if fn.endswith((".html", ".js")):
                with open(os.path.join(HERE, fn), "rb") as fh:
                    h.update(fn.encode() + fh.read())
        return h.hexdigest()[:10]
    except Exception:
        return "0"


BUILD_ID = _build_id()
lock = threading.RLock()
VER = [int(time.time() * 1000)]


# ---------------------------------------------------------------- database
class DB:
    def __init__(self):
        self.c = None
        self.last_count = 0

    def connect(self):
        if PG:
            import pg8000.dbapi
            u = urlparse(DATABASE_URL)
            ctx = None if u.hostname in ("localhost", "127.0.0.1") else ssl.create_default_context()
            self.c = pg8000.dbapi.connect(user=unquote(u.username or ""), password=unquote(u.password or ""),
                                          host=u.hostname, port=u.port or 5432,
                                          database=(u.path or "/").lstrip("/"), ssl_context=ctx, timeout=30)
        else:
            self.c = sqlite3.connect(SQLITE_PATH, timeout=10, check_same_thread=False)
        return self.c

    def conn(self):
        return self.c or self.connect()

    def reset(self):
        try:
            if self.c:
                self.c.close()
        except Exception:
            pass
        self.c = None

    def q(self, sql, params=()):
        if PG:
            sql = sql.replace("?", "%s")
        cur = self.conn().cursor()
        cur.execute(sql, tuple(params))
        if cur.description:
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        else:
            rows = []
        self.last_count = cur.rowcount
        cur.close()
        return rows

    def one(self, sql, params=()):
        r = self.q(sql, params)
        return r[0] if r else None

    def insert(self, sql, params=()):
        r = self.q(sql + " returning id", params)
        return r[0]["id"]

    def commit(self):
        if self.c:
            self.c.commit()

    def rollback(self):
        try:
            if self.c:
                self.c.rollback()
        except Exception:
            self.reset()


db = DB()

SCHEMA = """
create table if not exists users(id AUTOID, phone text unique, pw text, salt text, role text, name text, token text, active integer default 1, contact text default '', created bigint default 0);
create table if not exists restaurants(id AUTOID, owner_id integer, name text, is_open integer default 1, fee double precision default 0, hours_from text default '', hours_to text default '', featured integer default 0);
create table if not exists items(id AUTOID, rest_id integer, name text, price double precision, avail integer default 1, category text default '', pv integer default 0, sold integer default 0);
create table if not exists photos(item_id integer primary key, data text);
create table if not exists orders(id AUTOID, customer_id integer, rest_id integer, name text, phone text, address text, lat double precision, lng double precision, note text default '', items text, subtotal double precision default 0, fee double precision default 0, discount double precision default 0, discount_code text default '', discount_by text default '', total double precision default 0, status text, reject_reason text default '', fail_reason text default '', prep_min integer default 0, courier_id integer, created bigint, accepted_at bigint default 0, picked_at bigint default 0, delivered_at bigint default 0);
create table if not exists discounts(id AUTOID, code text unique, amount double precision, borne_by text, max_uses integer default 0, uses integer default 0, active integer default 1, created bigint default 0);
create table if not exists settings(k text primary key, v text);
create table if not exists rest_photos(rest_id integer primary key, data text, pv integer default 0);
create table if not exists sections(id AUTOID, name text, hidden integer default 0, sort integer default 0, pv integer default 0, data text);
create table if not exists ads(id AUTOID, data text, rest_id integer default 0, hidden integer default 0, sort integer default 0, pv integer default 0);
create table if not exists shifts(id AUTOID, uid integer, day text, shift integer, chosen_at bigint default 0, alerts integer default 0, last_alert bigint default 0);
create table if not exists rem_sent(order_id integer, stage integer, ts bigint default 0, primary key(order_id, stage));
create table if not exists duty(uid integer primary key, on_at bigint default 0, off_at bigint default 0, off_by text default '');
create table if not exists courier_loc(uid integer primary key, lat double precision, lng double precision, acc double precision, ts bigint default 0, seen bigint default 0);
create table if not exists device_tokens(token text primary key, user_id integer, role text default '', ts bigint default 0);
create table if not exists courier_issues(id AUTOID, kind text, order_id integer, courier_id integer, created bigint default 0, offline_since bigint default 0, data text default '', notified integer default 0, resolved_at bigint default 0, resolution text default '');
create table if not exists violations(id AUTOID, courier_id integer, order_id integer default 0, kind text, ts bigint default 0, text text default '');
create table if not exists order_offers(id AUTOID, order_id integer, courier_id integer, round integer default 1, offered_at bigint default 0, state text default 'offered', dist double precision);
create table if not exists order_events(id AUTOID, order_id integer, kind text, actor_uid integer default 0, actor_role text default '', actor_name text default '', note text default '', prev text default '', courier_id integer default 0, courier_name text default '', prep integer default 0, ts bigint default 0)
"""


# ================= unified status vocabulary: ONE central place =================
VOC = {
    "placed": "تم إرسال الطلب #{n}",
    "payreq": "تم إرسال الطلب #{n}، في انتظار تأكيد الدفع",
    "paid": "تم تأكيد استلام الدفع للطلب #{n}",
    "accepted": "المطعم قبل الطلب #{n}، مدة التجهيز {prep} دقيقة",
    "ready": "الطلب جاهز، جاري البحث عن طيار",
    "ready_taken": "الطلب جاهز، الطيار {c} في الطريق لاستلامه",
    "picked": "الطيار {c} في طريقه الآن إلى المطعم لاستلام الطلب #{n}",
    "collected": "الطيار {c} استلم الطلب وفي الطريق إلى العميل",
    "collected_cust": "الطيار {c} استلم طلبك وفي الطريق إليك",
    "delivered": "تم تسليم الطلب #{n}",
    "rejected": "المطعم رفض الطلب #{n}، السبب: {note}",
    "cancelled": "تم إلغاء الطلب #{n} من {who}",
    "cancelled_why": "، السبب: {note}",
    "released": "تم سحب الطلب من الطيار {c}، جاري البحث عن طيار آخر",
    "released_why": ". السبب: {note}",
    "released_you": "الأوردر اتسحب منك",
    "failed": "تعذر التوصيل، السبب: {note}",
}
WHO_AR = {"customer": "العميل", "restaurant": "المطعم", "admin": "الإدارة", "courier": "الطيار"}
# what the reader must do (empty = nothing)
NEED = {
    "customer": "برجاء الانتظار",
    "restaurant_new": "اقبل الطلب",
    "admin_pay": "تأكد من وصول الفلوس في المحفظة ثم اضغط تم استلام الدفع",
    "customer_pay": "برجاء الانتظار، سيتم تأكيد الدفع قريبا",
    "restaurant_accepted": "جهز الطلب واضغط جاهز",
    "courier_free": "اقبل الأوردر",
    "courier_to_rest": "توجه إلى المطعم الآن",
    "courier_assigned": "توجه إلى المطعم الآن، الأوردر اتسند لك",
    "courier_to_cust": "توجه إلى العميل لتسليم الطلب",
}
PROB = {  # admin problem lines, {m} = minutes (filled in the page)
    "new": "تدخل الآن: مستني قبول المطعم من {m} دقيقة",
    "nocourier": "الأوردر واقف من {m} دقيقة من غير طيار",
    "failed": "تدخل الآن: تعذر التوصيل، السبب: {note}",
    "held": "الأوردر مع الطيار من {m} دقيقة ولسه متسلّمش",
    "released": "تدخل الآن: الأوردر مستني طيار جديد",
}
STUCK_S, HELD_S = 120, 2400
KINDS = ("placed", "payreq", "paid", "accepted", "ready", "picked", "collected", "delivered", "rejected", "cancelled", "released", "failed", "offer", "adminmsg")
EVRING, EVSEQ, EVC, EVINIT = [], [0], threading.Condition(), [False]


def vsay(e, role=None):
    k = e["kind"]
    if k == "ready" and e.get("courier_name"):
        k = "ready_taken"
    t = VOC[k].format(n=e["order_id"], prep=e.get("prep") or "", c=e.get("courier_name") or "", note=e.get("note") or "", who=WHO_AR.get(e.get("actor_role"), ""))
    if k == "cancelled" and e.get("note"):
        t += VOC["cancelled_why"].format(note=e["note"])
    if k == "collected" and role == "customer":
        t = VOC["collected_cust"].format(c=e.get("courier_name") or "")
    if k == "released" and role == "customer":
        t = "بندور على طيار تاني لطلبك"
    elif k == "released" and e.get("note"):
        t += VOC["released_why"].format(note=e["note"])
    if role == "courier" and k == "released" and e.get("courier_id") == (e.get("_viewer") or -1):
        t = VOC["released_you"] + ((VOC["released_why"].format(note=e["note"])) if e.get("note") else "")
    nm = e.get("courier_name") or ""
    if k == "placed":
        if role == "customer":
            t = "طلبك وصل لينا وجاري تأكيده من المطعم. رقم الطلب #%d" % e["order_id"]
        elif role == "restaurant":
            t = "طلب جديد #%d مستني قبولك" % e["order_id"]
    elif k == "accepted" and role == "customer":
        t = "المطعم أكد طلبك وبدأ يحضّره" + ((". هيكون جاهز في حدود %d دقيقة" % e["prep"]) if e.get("prep") else "")
    elif k == "rejected" and role == "customer":
        t = "المطعم اعتذر عن طلبك #%d" % e["order_id"] + ((". السبب: %s" % e["note"]) if e.get("note") else "")
    elif k == "cancelled":
        _w = e.get("actor_role")
        if role == "customer":
            t = "%s %s طلبك #%d" % (WHO_AR.get(_w, "المطعم"), "لغت" if _w == "admin" else "لغى", e["order_id"]) + ((". السبب: %s" % e["note"]) if e.get("note") else "")
        elif role == "restaurant":
            t = "%s %s طلب #%d" % (WHO_AR.get(_w, "العميل"), "لغت" if _w == "admin" else "لغى", e["order_id"]) + ((". السبب: %s" % e["note"]) if e.get("note") else "")
        elif role == "courier":
            t = "الطلب #%d اتلغى من %s" % (e["order_id"], WHO_AR.get(_w, "العميل"))
    elif k == "released" and role == "restaurant":
        t = "الطيار %s اتسحب من الطلب #%d، بندور على طيار تاني" % (nm, e["order_id"])
    if k == "picked":
        if role == "customer":
            t = ("تم تعيين الطيار %s، وهو في طريقه الآن إلى المطعم لاستلام الطلب" % nm) if nm else "تم تعيين طيار لطلبك، وهو في طريقه الآن إلى المطعم لاستلام الطلب"
        elif role == "courier":
            t = "تم قبول طلب من (%s) توجه إلى المطعم الآن لاستلام الطلب" % (e.get("rest") or "المطعم")
        elif role == "admin":
            t = "تم تعيين الطيار %s للطلب #%d، وهو في طريقه الآن إلى المطعم لاستلام الطلب" % (nm, e["order_id"])
    elif k in ("ready", "ready_taken"):
        if role == "customer":
            t = "طلبك جاهز، الطيار في طريقه الآن إلى المطعم لاستلام الطلب" if nm else "طلبك جاهز، جاري البحث عن طيار"
        elif role == "restaurant":
            t = ("الطلب جاهز، الطيار %s في الطريق لاستلامه" % nm) if nm else "الطلب جاهز، بانتظار تعيين طيار"
        elif role == "courier":
            t = "الأكل جاهز عند المطعم. استلمه وراجع رقم الطلب"
    elif k == "delivered":
        if role == "customer":
            t = "طلبك #%d اتسلّم، بالهنا والشفا. وتقدر تقيّم التجربة من طلباتي" % e["order_id"]
        elif role == "restaurant":
            t = "تم تسليم الطلب #%d للعميل" % e["order_id"]
    if "#" not in VOC[k] and "#" not in t:
        t = "طلب #%d، %s" % (e["order_id"], t)
    return t


def state_line(o, role):
    """one sentence for an open order, built from its CURRENT state (so old orders read the same way as new ones)."""
    st = o["status"]
    rd = bool(o.get("ready_at")) or st == "ready"
    co = bool(o.get("collected_at"))
    hc = bool(o.get("has_c") or o.get("courier_id"))
    c = o.get("courier_name") or ""
    prep = o.get("prep_min") or 0
    pp = (" (%s)" % o["courier_phone"]) if (c and o.get("courier_phone")) else ""
    if role == "customer":
        if co:
            return "الطيار %s استلم طلبك وفي الطريق إليك%s" % (c, pp)
        if rd:
            return "طلبك جاهز، الطيار في طريقه الآن إلى المطعم لاستلام الطلب" if hc else "طلبك جاهز، جاري البحث عن طيار"
        return "المطعم بيجهز طلبك" + ((" ومدة التجهيز %d دقيقة" % prep) if prep else "")
    if role == "restaurant":
        if co:
            return "الطيار استلم الطلب وفي الطريق إلى العميل"
        if hc:
            return "الطيار في طريقه إليك الآن لاستلام الطلب، " + ("الطلب جاهز" if rd else "جهز الطلب بسرعة")
        if rd:
            return "الطلب جاهز، بانتظار تعيين طيار"
        return "جهز الطلب" + ((" خلال %d دقيقة" % prep) if prep else "")
    if role == "courier":
        if co:
            return "توجه إلى العميل لتسليم الطلب"
        return "الأكل جاهز عند المطعم. استلمه وراجع رقم الطلب" if rd else "توجه إلى المطعم، الأكل لسه بيجهز"
    if co:
        return "الطيار %s استلم الطلب%s وفي الطريق إلى العميل" % (c, pp)
    if hc:
        return "الطيار %s%s في طريقه الآن إلى المطعم لاستلام الطلب، %s" % (c, pp, "والأكل جاهز" if rd else "والأكل لسه بيجهز")
    if rd:
        return "الطلب جاهز ولسه مفيش طيار معيّن (جاري التعيين)"
    return "المطعم بيجهز الطلب" + ((" (%d دقيقة)" % prep) if prep else "") + "، ولسه مفيش طيار معيّن"


def was_withdrawn(oid, cid):
    return bool(db.one("select 1 as x from order_events where order_id=? and kind='released' and courier_id=?", (oid, cid)))


def ev(o, kind, u, note="", prep=0, cid_=0, cname_=""):
    """record an order event (DB history + in-memory ring for instant delivery). o = order row before the change."""
    cid, cname = 0, ""
    if kind in ("picked", "collected", "delivered", "failed") and u["role"] == "courier":
        cid, cname = u["id"], u["name"]
    elif kind in ("ready", "cancelled", "released") and o.get("courier_id"):
        cid = o["courier_id"]
        r = db.one("select name from users where id=?", (cid,))
        cname = r["name"] if r else ""
    if cid_:
        cid, cname = cid_, cname_
    an = u["name"]
    if u["role"] == "restaurant":
        r = db.one("select name from restaurants where id=?", (o["rest_id"],))
        an = r["name"] if r else an
    ts = now()
    eid = db.insert("insert into order_events(order_id,kind,actor_uid,actor_role,actor_name,note,prev,courier_id,courier_name,prep,ts) values(?,?,?,?,?,?,?,?,?,?,?)",
                    (o["id"], kind, u["id"], u["role"], an, note, o["status"], cid, cname, prep, ts))
    r = db.one("select r.name as rname, r.owner_id from restaurants r where r.id=?", (o["rest_id"],))
    e = {"id": eid, "ts": ts, "order_id": o["id"], "kind": kind, "actor_uid": u["id"], "actor_role": u["role"], "actor_name": an,
         "note": note, "prev": o["status"], "courier_id": cid, "courier_name": cname, "prep": prep,
         "cust_id": o["customer_id"], "owner_id": r["owner_id"] if r else 0, "rest": r["rname"] if r else "", "cust_name": o.get("name") or ""}
    with EVC:
        EVRING.append(e)
        del EVRING[:-500]
        EVSEQ[0] = max(EVSEQ[0], eid)
        EVC.notify_all()
    try:
        threading.Thread(target=push_event, args=(e,), daemon=True).start()
    except Exception:
        pass


# ================= FCM push (free Firebase Cloud Messaging, HTTP v1) =================
_FCM = {"tok": "", "exp": 0, "sa": None, "err_at": 0}


def _fcm_sa():
    if _FCM["sa"] is None:
        raw = os.environ.get("FCM_SA_JSON", "")
        try:
            _FCM["sa"] = json.loads(raw) if raw else {}
        except Exception:
            _FCM["sa"] = {}
    return _FCM["sa"]


def _b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _fcm_access():
    """OAuth access token for the service account (RS256 JWT signed with the openssl CLI; stdlib has no RSA)."""
    sa = _fcm_sa()
    if not sa.get("private_key") or not sa.get("client_email"):
        return ""
    if _FCM["tok"] and time.time() < _FCM["exp"] - 120:
        return _FCM["tok"]
    import subprocess, tempfile, urllib.request, urllib.parse
    t = int(time.time())
    hd = _b64u(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    cl = _b64u(json.dumps({"iss": sa["client_email"], "scope": "https://www.googleapis.com/auth/firebase.messaging",
                           "aud": "https://oauth2.googleapis.com/token", "iat": t, "exp": t + 3000}).encode())
    kf = tempfile.NamedTemporaryFile("w", delete=False, suffix=".pem")
    try:
        os.chmod(kf.name, 0o600)
        kf.write(sa["private_key"])
        kf.close()
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", kf.name], input=(hd + "." + cl).encode(), capture_output=True, timeout=15).stdout
    finally:
        try:
            os.unlink(kf.name)
        except Exception:
            pass
    if not sig:
        return ""
    body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": hd + "." + cl + "." + _b64u(sig)}).encode()
    r = json.loads(urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/token", data=body), timeout=15).read())
    _FCM["tok"], _FCM["exp"] = r.get("access_token", ""), time.time() + int(r.get("expires_in", 3000))
    return _FCM["tok"]


def fcm_send(token, data, validate_only=False):
    """send one high-priority data message. Returns (ok, reason). 'UNREGISTERED'/'INVALID_ARGUMENT' means the token is dead."""
    import urllib.request, urllib.error
    sa = _fcm_sa()
    try:
        at = _fcm_access()
    except Exception as ex:
        return False, "auth:" + type(ex).__name__
    if not at:
        return False, "nokey"
    msg = {"message": {"token": token, "android": {"priority": "HIGH", "ttl": "120s"}, "data": {k: str(v) for k, v in data.items()}}}
    if validate_only:
        msg["validate_only"] = True
    req = urllib.request.Request("https://fcm.googleapis.com/v1/projects/%s/messages:send" % sa.get("project_id", ""), data=json.dumps(msg).encode(),
                                 headers={"Authorization": "Bearer " + at, "Content-Type": "application/json; charset=UTF-8"})
    try:
        urllib.request.urlopen(req, timeout=15).read()
        return True, "ok"
    except urllib.error.HTTPError as ex:
        try:
            body = json.loads(ex.read())
            det = body.get("error", {})
            code = ""
            for x in det.get("details", []):
                code = x.get("errorCode") or code
            return False, code or det.get("status", str(ex.code))
        except Exception:
            return False, str(ex.code)
    except Exception as ex:
        return False, type(ex).__name__


def push_event(e):
    """push one order event to every involved person's phones (the same text and sound flag the in-app polling gets)."""
    if not _fcm_sa().get("private_key"):
        return
    try:
        ids = set([e.get("cust_id") or 0, e.get("owner_id") or 0, e.get("courier_id") or 0])
        _n = str(e.get("note") or "")
        if e.get("kind") in ("adminmsg", "shift", "shiftend") and "|" in _n:
            try:
                ids.add(int(_n.split("|")[0]))
            except Exception:
                pass
        with lock:
            try:
                rows = db.q("select t.token as token, u.id as id, u.role as role, u.name as name from device_tokens t join users u on u.id=t.user_id where u.active=1 and (u.role='admin' or u.id in (%s))" % ",".join(str(int(i)) for i in ids if i))
                db.commit()
            except Exception:
                db.rollback()
                db.reset()
                rows = []
        for r in rows:
            try:
                x = ev_for(r["role"], {"id": r["id"], "role": r["role"], "name": r["name"]}, e)
                if not x or not x.get("text"):
                    continue
                ok, why = fcm_send(r["token"], {"text": x["text"], "need": x.get("need", ""), "snd": "1" if x.get("snd") else "0", "oid": x.get("oid", 0), "k": x.get("k", ""), "role": r["role"]})
                if not ok and why in ("UNREGISTERED", "INVALID_ARGUMENT", "SENDER_ID_MISMATCH"):
                    with lock:
                        try:
                            db.q("delete from device_tokens where token=?", (r["token"],))
                            db.commit()
                        except Exception:
                            db.rollback()
                            db.reset()
            except Exception:
                pass
    except Exception:
        pass


def ev_for(role, u, e):
    """None or {text,snd,warn,oid} for this reader (everyone involved except the actor)."""
    if e["actor_uid"] == u["id"]:
        return None
    if e["kind"] == "offer":
        return None
        if role != "courier" or str(u["id"]) != str(e.get("note")):
            return None
        if now() - e["ts"] > PRI_S + 5:
            return None
        return {"text": "أوردر جديد متاح (%s)" % e["rest"], "need": NEED["courier_free"], "snd": True, "warn": False, "oid": e["order_id"], "k": "widen"}
    if e["kind"] == "adminmsg":
        _uid, _, _tx = str(e.get("note") or "").partition("|")
        if role != "courier" or str(u["id"]) != _uid:
            return None
        return {"text": _tx or "تذكير من الإدارة: افتح التطبيق", "need": "رسالة من الأدمن", "snd": True, "warn": True, "oid": 0, "k": "adminmsg"}
    if e["kind"] == "shiftend":
        _uid, _, _mn = str(e.get("note") or "").partition("|")
        if role != "courier" or str(u["id"]) != _uid:
            return None
        return {"text": "وردتك هتخلص بعد %s دقيقة" % _mn, "need": "كمّل أوردراتك. بعد الميعاد مش هتستلم أوردرات جديدة", "snd": True, "warn": False, "oid": 0, "k": "shiftend"}
    if e["kind"] == "shift":
        _uid, _, _lb = str(e.get("note") or "").partition("|")
        if role != "courier" or str(u["id"]) != _uid:
            return None
        return {"text": "ابدأ الشغل: وردية %s بدأت ولسه ما ضغطتش زرار ابدأ الشغل" % _lb, "need": "اضغط ابدأ الشغل الآن علشان تستلم أوردرات", "snd": True, "warn": True, "oid": 0, "k": "shift"}
    if e["kind"] == "picked" and e.get("note") == "auto":
        if role == "courier" and e.get("courier_id") == u["id"]:
            return {"text": "تم قبول طلب من (%s) توجه إلى المطعم الآن لاستلام الطلب" % e["rest"], "need": NEED["courier_assigned"], "snd": True, "warn": False, "oid": e["order_id"], "k": "picked"}
        if role == "courier":
            return None
    if role == "admin" and e.get("actor_role") == "system":
        return None
    k = e["kind"]
    ok, snd = False, True
    if k == "cancelled":
        free = e["prev"] in ("accepted", "ready") and not e["courier_id"]
    elif k in ("ready", "accepted"):
        free = not e["courier_id"]
    else:
        free = k == "released"
    if role == "customer":
        ok = e["cust_id"] == u["id"]
    elif role == "restaurant":
        ok = e["owner_id"] == u["id"] and k not in ("accepted", "rejected", "ready", "payreq")
    elif role == "courier":
        if k in ("ready", "released"):
            ok = e["courier_id"] == u["id"]
        elif k == "cancelled":
            ok = e["courier_id"] == u["id"]
        else:
            ok = False
    elif role == "admin":
        ok = True
        snd = k in ("failed", "cancelled", "released", "payreq")
    if ok and role == "courier" and k in ("accepted", "ready") and free and e.get("order_id") and was_withdrawn(e["order_id"], u["id"]):
        ok = False
    if ok and role == "courier" and k in ("accepted", "ready", "released") and free and e.get("order_id"):
        with lock:
            try:
                _o = db.one("select * from orders where id=?", (e["order_id"],))
                _pb = bool(_o) and priority_block(_o, u["id"])
                db.commit()
            except Exception:
                db.rollback()
                db.reset()
                _pb = False
        if _pb:
            ok = False
    if not ok:
        return None
    mine_rel = role == "courier" and k == "released" and e["courier_id"] == u["id"]
    if mine_rel:
        free = False
    t = vsay(dict(e, _viewer=u["id"]), role)
    if role in ("courier", "admin"):
        t += " (%s)" % e["rest"]
    need = ""
    if role == "customer" and k not in ("delivered", "rejected", "cancelled", "failed"):
        need = NEED["customer"]
    elif role == "customer" and k == "payreq":
        need = NEED["customer_pay"]
    elif role == "admin" and k == "payreq":
        need = NEED["admin_pay"]
    elif role == "restaurant" and k in ("placed", "paid"):
        need = NEED["restaurant_new"]
    elif role == "courier" and k in ("accepted", "ready", "released") and free:
        need = NEED["courier_free"]
    elif role == "admin" and k == "released":
        need = PROB["released"]
    elif role == "admin" and k == "failed":
        need = PROB["failed"].replace("{note}", e.get("note") or "")
    return {"text": t, "need": need, "snd": snd, "warn": k in ("rejected", "cancelled", "released", "failed"), "oid": e["order_id"], "k": k}


TOKC = {}


def tok_ok(t):
    return bool(t) and len(t) == 32 and all(c in "0123456789abcdef" for c in t)


def ev_user(tok):
    c = TOKC.get(tok)
    if c and time.time() - c[0] < 60:
        return c[1]
    u = None
    with lock:
        try:
            u = db.one("select id,role,name from users where (' '||token||' ') like ? and active=1", ("% " + tok + " %",)) if tok_ok(tok) else None
        except Exception:
            db.rollback()
            db.reset()
    TOKC[tok] = (time.time(), u)
    if len(TOKC) > 500:
        TOKC.clear()
    return u


def order_extras(rows, role):
    """adds line / need / stage / tl / prob / ages to each order dict (rows are order_out dicts)."""
    ids = [o["id"] for o in rows]
    byo = {}
    if ids:
        for e in db.q("select * from order_events where order_id in (%s) and kind<>'offer' order by id" % ",".join(str(int(i)) for i in ids)):
            byo.setdefault(e["order_id"], []).append(dict(e))
    t_now = now()
    for o in rows:
        evs = byo.get(o["id"], [])
        if not evs:  # old order from before events existed: rebuild from stored timestamps
            cn = o.get("courier_name") or ""
            for kind, ts in (("placed", o.get("created")), ("accepted", o.get("accepted_at")), ("ready", o.get("ready_at")), ("picked", o.get("picked_at")), ("collected", o.get("collected_at")), ("delivered", o.get("delivered_at"))):
                if ts:
                    evs.append({"order_id": o["id"], "kind": kind, "ts": ts, "actor_role": "", "actor_name": "", "note": "", "prep": o.get("prep_min") or 0,
                                "courier_name": cn if kind in ("picked", "collected", "delivered") else ""})
        tl = []
        for ei, e in enumerate(evs):
            anon = role == "customer" and e["kind"] == "picked" and any(x["kind"] == "released" and x.get("courier_id") == e.get("courier_id") for x in evs[ei + 1:])
            who = e.get("actor_name") or ""
            if e.get("actor_role") == "courier":
                who = "" if (role == "customer" and e["kind"] == "picked" and any(x["kind"] == "released" and x.get("courier_id") == e.get("courier_id") for x in evs[ei + 1:])) else "الطيار " + who
            elif e.get("actor_role") == "customer":
                who = "العميل " + who
            elif e.get("actor_role") == "admin":
                who = "الإدارة"
            hide = role == "customer" and e["kind"] == "released"
            tl.append({"ts": e["ts"], "k": e["kind"], "who": "" if hide else who, "text": ("طلب #%d، تم تعيين طيار لطلبك" % e["order_id"]) if anon else vsay(e, role), "note": "" if hide else (e.get("note") or ""), "prep": e.get("prep") or 0, "c": "" if (hide or anon) else (e.get("courier_name") or ""), "r": e.get("actor_role") or ""})
        o["tl"] = tl
        st = o["status"]
        last = evs[-1] if evs else None
        if st in ("delivered", "rejected", "cancelled", "failed") or not last:
            if st == "rejected":
                o["line"] = VOC["rejected"].format(n=o["id"], note=o.get("reject_reason") or "")
            elif st == "failed":
                o["line"] = VOC["failed"].format(note=o.get("fail_reason") or "")
            elif st == "delivered":
                o["line"] = vsay({"kind": "delivered", "order_id": o["id"]}, role)
            elif st == "cancelled":
                o["line"] = VOC["cancelled"].format(n=o["id"], who="الإدارة") if not last else vsay(last, role)
            else:
                o["line"] = VOC["placed"].format(n=o["id"])
        else:
            o["line"] = vsay(last, role)
        o["stage"] = {"pay": 0, "new": 0, "accepted": 1, "ready": 2, "picked": 3, "delivered": 4}.get(st, -1)
        if st in ("accepted", "ready", "picked"):
            _co, _rd = bool(o.get("collected_at")), bool(o.get("ready_at")) or st == "ready"
            o["stage"] = 3 if _co else (2 if _rd else 1)
            o["line"] = state_line(o, role)
            o["st2"] = "طلبك جاهز" if (o.get("has_c") or o.get("courier_id")) else "جاري البحث عن طيار"
        need = ""
        if role == "customer":
            need = (NEED["customer_pay"] if st == "pay" else NEED["customer"]) if st in OPEN_STATES else ""
        elif role == "admin" and st == "pay":
            need = NEED["admin_pay"]
        elif role == "restaurant":
            need = NEED["restaurant_new"] if st == "new" else (NEED["restaurant_accepted"] if st == "accepted" or (st == "picked" and not o.get("ready_at")) else "")
        elif role == "courier":
            if st == "picked":
                need = NEED["courier_to_cust"] if o.get("collected_at") else NEED["courier_to_rest"]
        o["need"] = need
        # when it became available to couriers (first alert for the 2/5/10 min reminders)
        av = 0
        if st in ("accepted", "ready") and not o.get("courier_id"):
            for e in evs:
                if e["kind"] in ("accepted", "released"):
                    av = e["ts"]
            av = av or o.get("accepted_at") or o.get("created") or t_now
        o["avail_age"] = (t_now - av) if av else None
        o["created_age"] = t_now - (o.get("created") or t_now)
        o["held_age"] = (t_now - o["collected_at"]) if st == "picked" and o.get("collected_at") else None
        o["rel_n"] = sum(1 for e in evs if e["kind"] == "released")
    if role == "admin" and rows:
        rows[0]["pt"] = {"tpl": PROB, "stuck": STUCK_S, "held": HELD_S}
    return rows


def h(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 50000).hex()


TOFF = int(os.environ.get("T_OFFSET", 0))  # test-only clock shift (seconds); 0 in production


def now():
    return int(time.time()) + TOFF


def mk(role, code, name, contact=""):
    salt = secrets.token_hex(8)
    return db.insert("insert into users(phone,pw,salt,role,name,token,contact,created) values(?,?,?,?,?,?,?,?)",
                     (code, h(code, salt), salt, role, name, secrets.token_hex(16), contact, now()))


def new_code():
    while True:
        c = str(secrets.randbelow(900000) + 100000)
        if not db.one("select 1 as x from users where phone=?", (c,)):
            return c


def init():
    with lock:
        ddl = SCHEMA.replace("AUTOID", "serial primary key" if PG else "integer primary key")
        for s in ddl.split(";\n"):
            if s.strip():
                db.q(s.strip().rstrip(";"))
        db.commit()
        try:
            db.q("alter table orders add column rating integer default 0")
            db.commit()
        except Exception:
            db.rollback()
        try:
            db.q("alter table orders add column rest_rating integer default 0")
            db.commit()
        except Exception:
            db.rollback()
        try:
            db.q("alter table orders add column rest_rating_note text default ''")
            db.commit()
        except Exception:
            db.rollback()
        try:
            db.q("alter table orders add column rating_note text default ''")
            db.commit()
        except Exception:
            db.rollback()
        for _col in ("end_at", "al30", "al15"):
            try:
                db.q("alter table duty add column %s bigint default 0" % _col)
                db.commit()
            except Exception:
                db.rollback()
        try:
            db.q("alter table orders add column ready_at bigint default 0")
            db.commit()
        except Exception:
            db.rollback()
        try:
            db.q("alter table orders add column collected_at bigint default 0")
            db.commit()
            db.q("update orders set collected_at=picked_at where picked_at>0 and (status in ('delivered','failed') or (status='picked' and ready_at>0))")
            db.commit()
        except Exception:
            db.rollback()
        try:
            db.q("alter table restaurants add column promo text default ''")
            db.commit()
        except Exception:
            db.rollback()
        try:
            db.q("alter table restaurants add column cat text default 'rest'")
            db.commit()
        except Exception:
            db.rollback()
        try:
            db.q("alter table orders add column loc_acc double precision")
            db.commit()
        except Exception:
            db.rollback()
        try:
            db.q("alter table restaurants add column show_fee integer default 1")
            db.commit()
        except Exception:
            db.rollback()
        for _c in ("lat", "lng"):
            try:
                db.q("alter table restaurants add column %s double precision" % _c)
                db.commit()
            except Exception:
                db.rollback()
        try:
            db.q("alter table orders add column loc_note text default ''")
            db.commit()
        except Exception:
            db.rollback()
        for _col in ("pay_method text default 'cash'", "pay_ref text default ''", "pay_img text default ''"):
            try:
                db.q("alter table orders add column " + _col)
                db.commit()
            except Exception:
                db.rollback()
        _ac = os.environ.get("ADMIN_CODE")
        _ad = db.one("select * from users where role='admin' order by id limit 1")
        if _ac and _ad and _ad["phone"] != _ac and not db.one("select 1 as x from users where phone=? and id<>?", (_ac, _ad["id"])):
            _sl = secrets.token_hex(8)
            db.q("update users set phone=?, pw=?, salt=?, token=? where id=?", (_ac, h(_ac, _sl), _sl, secrets.token_hex(16), _ad["id"]))
            db.commit()
            print("ADMIN code updated from ADMIN_CODE", flush=True)
        if not db.one("select 1 as x from users where role='admin'"):
            code = os.environ.get("ADMIN_CODE") or new_code()
            mk("admin", code, "المدير")
            print("ADMIN created", flush=True)
            if not os.environ.get("ADMIN_CODE"):
                open("admin_login.txt", "w").write(code)
        for k, v in (("banner", ""), ("welcome", "يسعدنا خدمتك. اختر المطعم الذي تفضله وسنوصل طلبك في أسرع وقت."), ("contact_phone", "01002992233"), ("pay_on", "1"), ("pay_vf", "01002992233"), ("pay_ip", "atta752@instapay"), ("pay_link", "https://ipn.eg/S/atta752/instapay/15bdnp"), ("pay_name", "محمود أحمد عطا")):
            if not db.one("select 1 as x from settings where k=?", (k,)):
                db.q("insert into settings(k,v) values(?,?)", (k, v))
        db.commit()


# ---------------------------------------------------------------- helpers
STATUS_GEN = {"pay": "في انتظار الدفع", "new": "جديد", "accepted": "تم القبول", "ready": "الأوردر جاهز", "picked": "الطيار في الطريق", "delivered": "تم التسليم", "rejected": "مرفوض", "cancelled": "ملغي", "failed": "تعذر التوصيل"}
STATUS_CUST = {"pay": "في انتظار تأكيد الدفع", "new": "في انتظار قبول المطعم", "accepted": "المطعم بيجهز طلبك", "ready": "جاهز وفي انتظار الطيار", "picked": "الطيار في الطريق إليك", "delivered": "تم التسليم", "rejected": "المطعم رفض الطلب", "cancelled": "تم الإلغاء", "failed": "تعذر التوصيل"}
OPEN_STATES = ("pay", "new", "accepted", "ready", "picked")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def cairo_now():
    return datetime.now(CAIRO) + timedelta(seconds=TOFF)


def day_start(days_back=0):
    d = cairo_now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_back)
    return int(d.timestamp())


def open_now(r):
    if not r["is_open"]:
        return False
    a, b = r.get("hours_from") or "", r.get("hours_to") or ""
    if not a or not b:
        return True
    t = cairo_now().strftime("%H:%M")
    if a <= b:
        return a <= t < b
    return t >= a or t < b


def setting(k):
    r = db.one("select v from settings where k=?", (k,))
    return r["v"] if r else ""


def fnum(v, lo=0, hi=100000, nd=2):
    try:
        x = float(v)
    except Exception:
        return None
    if x != x or x < lo or x > hi:
        return None
    return round(x, nd)


def release_discount(o):
    if o.get("discount_code"):
        db.q("update discounts set uses=case when uses>0 then uses-1 else 0 end where code=?", (o["discount_code"],))


def release_items(o):
    try:
        for it in json.loads(o.get("items") or "[]"):
            db.q("update items set sold=case when sold>=? then sold-? else 0 end where id=?", (it["qty"], it["qty"], it["id"]))
    except Exception:
        pass


def courier_score(cid):
    """5-star rating from the last 30 days of real work: speed 40%, completed on time 35%, shift attendance 25%; customer stars (when there are any) count 30% of the final. None until 3 orders."""
    t0 = now() - 30 * 86400
    rows = db.q("select status,collected_at,delivered_at,rating from orders where courier_id=? and status in ('delivered','failed') and picked_at>=?", (cid, t0))
    dl = [r for r in rows if r["status"] == "delivered"]
    fl = [r for r in rows if r["status"] == "failed"]
    n = len(dl) + len(fl)
    cr = [r["rating"] for r in dl if (r.get("rating") or 0) > 0]
    cavg = round(sum(cr) / len(cr), 1) if cr else None
    out = {"stars": None, "n": n, "cust_avg": cavg, "cust_n": len(cr), "parts": None}
    if n < 3:
        return out
    tt = [(r["delivered_at"] - r["collected_at"]) / 60.0 for r in dl if r["collected_at"] and r["delivered_at"] > r["collected_at"]]
    avg = sum(tt) / len(tt) if tt else None
    sp = 5.0 if avg is None else max(1.0, min(5.0, 5 - (avg - 20) * 4.0 / 30))
    late = sum(1 for x in tt if x > 40)
    cp = 1 + 4.0 * max(0, len(dl) - late) / n
    miss = (db.one("select count(*) as n from courier_issues where kind='missed_shift' and courier_id=? and created>=?", (cid, t0)) or {}).get("n") or 0
    sf = max(1.0, 5 - 1.0 * miss)
    auto = 0.4 * sp + 0.35 * cp + 0.25 * sf
    fin = auto if cavg is None else 0.7 * auto + 0.3 * cavg
    out["stars"] = round(max(1.0, min(5.0, fin)), 1)
    out["parts"] = {"speed": round(sp, 1), "done": round(cp, 1), "shift": round(sf, 1), "avg_min": (round(avg, 1) if avg is not None else None), "late": late, "failed": len(fl), "missed": miss}
    return out


def order_out(o, role):
    o = dict(o)
    if role not in ("customer", "admin"):
        o.pop("rating", None)
        o.pop("rating_note", None)
        o.pop("rest_rating", None)
        o.pop("rest_rating_note", None)
    o["items"] = json.loads(o["items"] or "[]")
    o["has_img"] = 1 if o.get("pay_img") else 0
    o.pop("pay_img", None)
    st = o["status"]
    s = (STATUS_CUST if role == "customer" else STATUS_GEN).get(st, st)
    if st == "accepted" and o.get("prep_min"):
        s = ("جاري التجهيز" if role == "courier" else s) + " (حوالي %d دقيقة)" % o["prep_min"]
    if st == "picked" and not o.get("collected_at"):
        if not o.get("ready_at"):
            s = "مندوب التوصيل في طريقه الآن إلى المطعم لاستلام الطلب، وطلبك لسه بيتجهز." if role == "customer" else "جاري التجهيز، توجه إلى المطعم الآن"
        else:
            s = "مندوب التوصيل في طريقه الآن إلى المطعم لاستلام الطلب." if role == "customer" else "الأوردر جاهز"
    if st == "picked" and role in ("admin", "restaurant"):
        s = "في الطريق للعميل" if o.get("collected_at") else ("الطيار في طريقه الآن إلى المطعم لاستلام الطلب" if o.get("ready_at") else "بيتجهز (الطيار في طريقه الآن إلى المطعم لاستلام الطلب)")
        if role == "restaurant" and not o.get("collected_at"):
            s = "الطيار في طريقه إليك الآن لاستلام الطلب"
    o["status_ar"] = s
    return o


def sum_orders(rows):
    d = {"count": 0, "subtotal": 0.0, "fees": 0.0, "discount_owner": 0.0, "discount_rest": 0.0, "total": 0.0}
    for o in rows:
        d["count"] += 1
        d["subtotal"] += o["subtotal"] or 0
        d["fees"] += o["fee"] or 0
        d["total"] += o["total"] or 0
        if o["discount_by"] == "restaurant":
            d["discount_rest"] += o["discount"] or 0
        elif o["discount_by"] == "owner":
            d["discount_owner"] += o["discount"] or 0
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in d.items()}


BACKUP_TOKENS = {}


# ---------------------------------------------------------------- routes
class Err(Exception):
    def __init__(self, code, msg):
        self.code, self.msg = code, msg


def bad(msg, code=400):
    raise Err(code, msg)


FAILS = {}
LOCK_N, LOCK_WIN, LOCK_S = 5, 600, 300
# guessing protection that does not depend on the guessed code: per network address and overall
IP_N, IP_WIN, IP_LOCK = int(os.environ.get("IP_N", 15)), int(os.environ.get("IP_WIN", 600)), int(os.environ.get("IP_LOCK", 900))
IPFAIL = {}
PV_LAST = [0]


def new_pv(old=0):
    # image version: always bigger than every version handed out before, so a URL is never reused
    v = max((old or 0) + 1, int(time.time()), PV_LAST[0] + 1)
    PV_LAST[0] = v
    return v
TL = threading.local()


def client_ip(handler):
    h = handler.headers
    ip = (h.get("CF-Connecting-IP") or "").strip()
    if not ip:
        xf = [x.strip() for x in (h.get("X-Forwarded-For") or "").split(",") if x.strip()]
        ip = xf[-1] if xf else ""
    return (ip or handler.client_address[0])[:64]


def phone_norm(x):
    return re.sub(r"\D", "", str(x or ""))[-10:]


def login_ok(phone, pw, role, cphone=""):
    tn = time.time()
    ip = getattr(TL, "ip", "") or "?"
    ipl = [x for x in IPFAIL.get(ip, []) if tn - x < max(IP_WIN, IP_LOCK)]
    if len([x for x in ipl if tn - x < IP_WIN]) >= IP_N and tn - ipl[-1] < IP_LOCK:
        IPFAIL[ip] = ipl
        bad("محاولات كثيرة غير صحيحة. برجاء المحاولة بعد %d دقيقة" % max(1, int((IP_LOCK - (tn - ipl[-1])) // 60) + 1), 429)
    fl = [x for x in FAILS.get(phone, []) if tn - x < LOCK_WIN]
    if len(fl) >= LOCK_N and tn - fl[-1] < LOCK_S:
        FAILS[phone] = fl
        bad("محاولات كثيرة غير صحيحة. برجاء المحاولة بعد %d دقائق" % max(1, int((LOCK_S - (tn - fl[-1])) // 60) + 1), 429)
    u = db.one("select * from users where phone=?", (phone,))
    if not u or u["pw"] != h(pw, u["salt"]) or not u["active"] or (role and u["role"] != role):
        fl.append(tn)
        FAILS[phone] = fl[-LOCK_N:]
        ipl.append(tn)
        IPFAIL[ip] = ipl[-IP_N:]
        if len(IPFAIL) > 5000:
            IPFAIL.clear()
        if len(FAILS) > 5000:
            FAILS.clear()
        bad("الكود غلط أو الحساب موقوف", 401)
    if u["role"] == "courier" and phone_norm(u.get("contact")) and phone_norm(cphone) != phone_norm(u.get("contact")):
        fl.append(tn)
        FAILS[phone] = fl[-LOCK_N:]
        bad("اكتب رقم التليفون المسجل مع الكود", 401)
    FAILS.pop(phone, None)
    t = secrets.token_hex(16)
    keep = {"restaurant": 3, "admin": 2}.get(u["role"], 1)
    old = [x for x in (u["token"] or "").split() if tok_ok(x)]
    db.q("update users set token=? where id=?", (" ".join((old + [t])[-keep:]), u["id"]))
    return {"token": t, "name": u["name"], "role": u["role"]}


def rest_pv():
    return {x["rest_id"]: x["pv"] for x in db.q("select rest_id, pv from rest_photos")}


def clean_promo(v):
    t = re.sub(r"[\x00-\x1f\x7f<>]", " ", str(v or ""))
    return re.sub(r"\s+", " ", t).strip()[:40]


CATS = ("rest", "groc", "pharm", "shop")


def cat_ok(c):
    c = str(c or "")
    if c in CATS:
        return True
    return bool(re.fullmatch(r"s\d+", c)) and bool(db.one("select 1 as x from sections where id=?", (int(c[1:]),)))


def rest_row(rid):
    return db.one("select r.*, u.active as uactive from restaurants r join users u on u.id=r.owner_id where r.id=?", (rid,))



# ================= courier location, nearest-courier priority, disconnect guard =================
MSGT = {}
MAXACT = int(os.environ.get("T_MAXACT", 2))
RETRY_S = int(os.environ.get("T_RETRY", 600))
PRI_S, FRESH_S, CUT_S, LONG_S = [int(os.environ.get(k, v)) for k, v in (("T_PRI", 45), ("T_FRESH", 120), ("T_CUT", 300), ("T_LONG", 1200))]
STILL = {}  # uid -> [lat, lng, since]: where a courier has been standing (in memory, resets on restart)
STILL_S = int(os.environ.get("T_STILL", 600))
STILL_R_KM = 0.075
SYSTEM = {"id": 0, "role": "system", "name": "النظام"}


def hav(a, b, c, d):
    import math
    r = 6371.0
    p1, p2 = math.radians(a), math.radians(c)
    dp, dl = p2 - p1, math.radians(d - b)
    x = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(x))


def avail_since(o):
    r = db.one("select max(ts) as t from order_events where order_id=? and kind in ('accepted','released')", (o["id"],))
    return (r and r["t"]) or o.get("accepted_at") or o.get("created") or now()


def cur_offer(o):
    return db.one("select * from order_offers where order_id=? and state='offered' and offered_at>? order by id desc limit 1", (o["id"], now() - PRI_S))


def priority_block(o, cid):
    """A free order is visible/takeable only for the courier it is currently offered to."""
    if o["status"] not in ("accepted", "ready") or o.get("courier_id"):
        return False
    c = cur_offer(o)
    return not (c and c["courier_id"] == cid)


def active_count(cid):
    r = db.one("select count(*) as n from orders where courier_id=? and status='picked'", (cid,))
    return (r and r["n"]) or 0


def pick_next(o, rnd):
    """next courier for this round: nearest by straight line; couriers with a heartbeat but no fresh fix come last."""
    r = db.one("select lat,lng from restaurants where id=?", (o["rest_id"],))
    has = bool(r and r["lat"] is not None and r["lng"] is not None)
    done = set(x["courier_id"] for x in db.q("select courier_id from order_offers where order_id=? and round=?", (o["id"], rnd)))
    cands = []
    wd = set(x["courier_id"] for x in db.q("select courier_id from order_events where order_id=? and kind='released'", (o["id"],)))
    act = {x["courier_id"]: x["n"] for x in db.q("select courier_id, count(*) as n from orders where status='picked' and courier_id is not null group by courier_id")}
    for c in db.q("select l.uid,l.lat,l.lng,l.ts from courier_loc l join users u on u.id=l.uid where u.active=1 and u.role='courier' and l.seen>=?", (now() - FRESH_S,)):
        if c["uid"] in done or c["uid"] in wd:
            continue
        if act.get(c["uid"], 0) >= MAXACT:
            continue
        fix = has and c["lat"] is not None and c["ts"] >= now() - FRESH_S
        d = hav(r["lat"], r["lng"], c["lat"], c["lng"]) if fix else None
        cands.append((0 if fix else 1, d if d is not None else 0, c["uid"], d))
    cands.sort()
    return cands[0] if cands else None


SHIFTS = ["12 بالليل لـ 8 الصبح", "8 الصبح لـ 4 العصر", "4 العصر لـ 12 بالليل"]


def cur_shift():
    return cairo_now().hour // 8


def today_str():
    return cairo_now().strftime("%Y-%m-%d")


def shift_start_ts(sh):
    return day_start() + sh * 8 * 3600


def courier_shift(uid):
    r = db.one("select shift from shifts where uid=? and day=?", (uid, today_str()))
    return r["shift"] if r else None


def in_shift(uid):
    """a courier who never picked a shift is treated as in-shift (nothing is blocked); otherwise today's pick must be the current shift."""
    if not db.one("select 1 as x from shifts where uid=?", (uid,)):
        return True
    return courier_shift(uid) == cur_shift()


def duty_row(uid):
    return db.one("select on_at,off_at,off_by,end_at,al30,al15 from duty where uid=?", (uid,))


def shift_end_after(ts):
    """end (unix ts) of the 8-hour Cairo shift that contains ts."""
    d = datetime.fromtimestamp(ts, CAIRO)
    base = d.replace(hour=0, minute=0, second=0, microsecond=0)
    return int((base + timedelta(hours=(d.hour // 8 + 1) * 8)).timestamp())


SHIFT_EARLY_S = 1800


def duty_end_for_start(uid, t):
    """end of the shift this start belongs to: the shift containing t; when t is within 30 min before the next shift and the courier picked that next shift, the next shift."""
    e = shift_end_after(t)
    if e - t <= SHIFT_EARLY_S:
        d = datetime.fromtimestamp(e, CAIRO)
        pk = db.one("select shift from shifts where uid=? and day=?", (uid, d.strftime("%Y-%m-%d")))
        if pk and pk["shift"] == d.hour // 8:
            return shift_end_after(e)
    return e


def duty_end(uid):
    """0 = no end (legacy / not on duty). existing open rows without end_at get it computed from the start time."""
    r = duty_row(uid)
    if not r or (r["on_at"] or 0) <= (r["off_at"] or 0):
        return 0
    return r["end_at"] or shift_end_after(r["on_at"])


def can_take(uid):
    """on duty AND the shift has not ended: only then new orders are assigned."""
    if not is_on_duty(uid):
        return False
    e = duty_end(uid)
    return e == 0 or now() < e


def duty_guard(t):
    """auto close at shift end once no active order is left; courier alerts 30 and 15 minutes before the end."""
    for r in db.q("select uid,on_at,off_at,end_at,al30,al15 from duty where on_at>off_at"):
        e = r["end_at"] or shift_end_after(r["on_at"])
        if t >= e:
            if active_count(r["uid"]) == 0:
                db.q("update duty set off_at=?, off_by='auto' where uid=? and on_at>off_at", (t, r["uid"]))
                VER[0] = int(time.time() * 1000)
            continue
        for mins, col in ((30, "al30"), (15, "al15")):
            if t >= e - mins * 60 and not r[col]:
                db.q("update duty set %s=? where uid=?" % col, (t, r["uid"]))
                if r["on_at"] < e - mins * 60:  # started after this threshold: no alert for it
                    ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "shiftend", SYSTEM, note="%d|%d" % (r["uid"], mins))


def is_on_duty(uid):
    """the courier opened the shift with the start button and the admin has not closed it. a courier who is already carrying an order when this rule ships counts as on duty until the admin closes."""
    r = duty_row(uid)
    if r:
        return (r["on_at"] or 0) > (r["off_at"] or 0)
    return active_count(uid) > 0


def duty_since(uid):
    r = duty_row(uid)
    return (r["on_at"] if r and (r["on_at"] or 0) > (r["off_at"] or 0) else 0)


def pick_courier(o):
    """nearest ONLINE courier (ping within FRESH_S) with fewer than MAXACT active orders, never one the order was pulled from.
    couriers inside their shift come first; if nobody is in shift, the nearest online one is used and flagged. returns (uid, dist, name, outside) or None."""
    r = db.one("select lat,lng from restaurants where id=?", (o["rest_id"],))
    has = bool(r and r["lat"] is not None and r["lng"] is not None)
    wd = set(x["courier_id"] for x in db.q("select courier_id from order_events where order_id=? and kind='released'", (o["id"],)))
    act = {x["courier_id"]: x["n"] for x in db.q("select courier_id, count(*) as n from orders where status='picked' and courier_id is not null group by courier_id")}
    cands = []
    for c in db.q("select l.uid,l.lat,l.lng,l.ts,u.name from courier_loc l join users u on u.id=l.uid where u.active=1 and u.role='courier' and l.seen>=?", (now() - FRESH_S,)):
        if c["uid"] in wd or act.get(c["uid"], 0) >= MAXACT or not can_take(c["uid"]):
            continue
        if c["lat"] is None or c["lng"] is None or (c["ts"] or 0) < now() - FIXFRESH_S:
            continue  # location not working / last valid fix older than 60 s: skip this courier, the order goes to another one or waits
        fix = has and c["lat"] is not None and c["ts"] >= now() - FRESH_S
        d = hav(r["lat"], r["lng"], c["lat"], c["lng"]) if fix else None
        ins = (courier_shift(c["uid"]) == cur_shift())
        cands.append((0 if ins else 1, 0 if fix else 1, d if d is not None else 0, act.get(c["uid"], 0), c["uid"], d, c["name"]))
    cands.sort()
    if not cands:
        return None
    b = cands[0]
    return (b[4], b[5], b[6], b[0] == 1)


def auto_assign(o):
    """give a free accepted/ready order to the nearest courier right away (no offer, no accept step). True when assigned."""
    nx = pick_courier(o)
    if nx is None:
        return False
    db.q("update orders set status='picked', courier_id=?, picked_at=? where id=? and status in ('accepted','ready') and courier_id is null", (nx[0], now(), o["id"]))
    if db.last_count != 1:
        return False
    ev(o, "picked", SYSTEM, note="auto", cid_=nx[0], cname_=nx[2])
    VER[0] = int(time.time() * 1000)
    return True


FIXFRESH_S = int(os.environ.get("T_FIXFRESH", 60))
NOCOUR_S = int(os.environ.get("T_NOCOUR", 300))
PICK_WARN_S = int(os.environ.get("T_PICK_WARN", 1200))
PICK_AUTO_S = int(os.environ.get("T_PICK_AUTO", 1800))
LATE_S = int(os.environ.get("T_LATE", 2400))
LOCOFF_S = int(os.environ.get("T_LOCOFF", 90))
LOCOFF_V_S = int(os.environ.get("T_LOCOFF_V", 150))
GATE_M = float(os.environ.get("T_GATE_M", 300))
VIOL_AR = {"late": "تأخير", "ignored": "تجاهل أوردر", "disconnect": "قطع الاتصال وهو شايل أوردر", "absent": "غياب عن الوردية", "location_off": "قفل الموقع وهو شايل أوردر"}


def violate(cid, oid, kind, text):
    """one violation per (courier, order, kind) (per day for order-less ones); the courier is told at once. no fines, no suspension."""
    if not cid:
        return
    q = "select 1 as x from violations where courier_id=? and order_id=? and kind=?" + ("" if oid else " and ts>=%d" % day_start())
    if db.one(q, (cid, oid or 0, kind)):
        return
    db.insert("insert into violations(courier_id,order_id,kind,ts,text) values(?,?,?,?,?)", (cid, oid or 0, kind, now(), text))
    ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "adminmsg", SYSTEM, note="%d|%s" % (cid, ("⚠️ مخالفة: " + text)[:120].replace("|", " ")))


def viol_stats(cid):
    d0, w0, m0 = day_start(), day_start(6), now() - 30 * 86400
    rows = db.q("select * from violations where courier_id=? and ts>=? order by ts desc", (cid, m0))
    return {"today": sum(1 for r in rows if r["ts"] >= d0), "week": sum(1 for r in rows if r["ts"] >= w0), "month": len(rows),
            "list": [{"id": r["id"], "kind": r["kind"], "label": VIOL_AR.get(r["kind"], r["kind"]), "order_id": r["order_id"], "ts": r["ts"], "text": r["text"]} for r in rows[:30]]}


def gate_info(o, cid, kind):
    """kind 'rest' or 'cust': is the courier close enough? returns (ok|None, meters|None, why). None = cannot tell (no coordinates for that place): not blocked."""
    t = now()
    if kind == "rest":
        r = db.one("select lat,lng from restaurants where id=?", (o["rest_id"],)) or {}
        tl, tg = r.get("lat"), r.get("lng")
    else:
        tl, tg = o.get("lat"), o.get("lng")
    if tl is None or tg is None:
        return None, None, "nopt"
    l = db.one("select lat,lng,acc,ts from courier_loc where uid=?", (cid,)) or {}
    if l.get("lat") is None or not l.get("ts") or l["ts"] < t - FRESH_S:
        return False, None, "noloc"
    m = hav(l["lat"], l["lng"], tl, tg) * 1000
    slack = min(max(l.get("acc") or 0, 0), 200)
    return (m <= GATE_M + slack), int(round(m)), "far"


def pickup_guard(t):
    """order sits with a courier who has not collected it: 20 min -> alert (admin + courier) + violation, 30 min -> back to the other couriers. counted from the later of assignment and food ready, before pickup only."""
    for o in db.q("select * from orders where status='picked' and (collected_at is null or collected_at=0) and courier_id is not null"):
        if not o.get("ready_at"):
            continue  # food not ready yet: the delay is the restaurant's, not the courier's
        st0 = max(o.get("picked_at") or 0, o["ready_at"])
        w = t - st0
        if w >= PICK_WARN_S and not db.one("select 1 as x from courier_issues where order_id=? and kind='slow_pickup' and courier_id=?", (o["id"], o["courier_id"])):
            add_issue("slow_pickup", o, o["courier_id"], st0, {"rule": "الأوردر مع الطيار من %d دقيقة ولسه ما استلمهوش من المطعم" % (w // 60)})
            violate(o["courier_id"], o["id"], "ignored", "الأوردر #%d متأخر %d دقيقة ولسه مستلمتهوش" % (o["id"], w // 60))
            VER[0] = int(time.time() * 1000)
        if w >= PICK_AUTO_S:
            db.q("update orders set status=(case when ready_at>0 then 'ready' else 'accepted' end), courier_id=null, picked_at=0 where id=? and status='picked' and courier_id=? and (collected_at is null or collected_at=0)", (o["id"], o["courier_id"]))
            if db.last_count == 1:
                add_issue("released_slow", o, o["courier_id"], st0, {"rule": "الطيار ما استلمش الأوردر خلال %d دقيقة، فالأوردر اتسحب منه ورجع لباقي الطيارين" % (w // 60)})
                ev(o, "released", SYSTEM, note="تأخير الاستلام أكتر من %d دقيقة" % (PICK_AUTO_S // 60))
                VER[0] = int(time.time() * 1000)


def late_guard(t):
    for o in db.q("select id,courier_id,collected_at from orders where status='picked' and collected_at>0 and courier_id is not null and collected_at<?", (t - LATE_S,)):
        violate(o["courier_id"], o["id"], "late", "الأوردر #%d عدّى %d دقيقة من الاستلام ولسه متسلّمش" % (o["id"], LATE_S // 60))


def locoff_guard(t):
    """app alive (pings) but no location fix while he holds an order: loud alert every 45 s, violation + admin issue after LOCOFF_V_S."""
    for o in db.q("select * from orders where status='picked' and courier_id is not null"):
        l = db.one("select ts,seen from courier_loc where uid=?", (o["courier_id"],)) or {}
        if not l.get("seen") or l["seen"] < t - FRESH_S:
            continue
        off = t - max(l.get("ts") or 0, o.get("picked_at") or 0)
        if off < LOCOFF_S:
            continue
        lk = "loc:%d" % o["courier_id"]
        if t - MSGT.get(lk, 0) >= 45:
            MSGT[lk] = t
            ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "adminmsg", SYSTEM, note="%d|%s" % (o["courier_id"], "الموقع مقفول وإنت شايل أوردر. شغّل الموقع حالًا"))
        if off >= LOCOFF_V_S and not db.one("select 1 as x from violations where courier_id=? and order_id=? and kind='location_off'", (o["courier_id"], o["id"])):
            add_issue("location_off", o, o["courier_id"], max(l.get("ts") or 0, o.get("picked_at") or 0), {"rule": "الموقع مقفول عند الطيار من %d ثانية وهو شايل أوردر" % off})
            violate(o["courier_id"], o["id"], "location_off", "قفلت الموقع وإنت شايل أوردر #%d" % o["id"])
            VER[0] = int(time.time() * 1000)


def still_guard(t):
    """a courier who collected an order and has stood still STILL_S seconds: log it once for the admin (resolved when the order ends or he moves)."""
    live = set()
    for o in db.q("select * from orders where status='picked' and collected_at>0 and courier_id is not null"):
        a = STILL.get(o["courier_id"])
        l = db.one("select seen from courier_loc where uid=?", (o["courier_id"],))
        _s0 = max(a[2], o["collected_at"]) if a else 0
        if a and l and l["seen"] and l["seen"] >= t - FRESH_S and t - _s0 >= STILL_S:
            live.add(o["id"])
            if not db.one("select 1 as x from courier_issues where order_id=? and kind='still_with_order' and resolved_at=0", (o["id"],)):
                add_issue("still_with_order", o, o["courier_id"], _s0, {"rule": "الطيار شايل الأوردر وواقف في مكانه من %d دقيقة" % ((t - _s0) // 60)})
    for i in db.q("select id, order_id from courier_issues where kind='still_with_order' and resolved_at=0"):
        if i["order_id"] not in live:
            db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "اتحرك أو الأوردر خلص", i["id"]))


def notstarted_online(t):
    """couriers online with a fresh fix whose picked shift is the current one but who never pressed start."""
    out = []
    for r in db.q("select l.uid,l.ts,l.lat,u.name from courier_loc l join users u on u.id=l.uid where u.active=1 and u.role='courier' and l.seen>=? and l.lat is not null and l.ts>=?", (t - FRESH_S, t - FIXFRESH_S)):
        if courier_shift(r["uid"]) == cur_shift() and not can_take(r["uid"]):
            out.append(r)
    return out


def shift_guard(t):
    """missed shift: picked a shift today, no ping since its start -> alert the courier every 10 min for 1 hour (6 alerts) and log it for the admin."""
    for r in db.q("select * from shifts where day=?", (today_str(),)):
        st0 = shift_start_ts(r["shift"])
        if t < st0:
            continue
        l = db.one("select seen from courier_loc where uid=?", (r["uid"],))
        seen = (l and l["seen"]) or 0
        if t >= shift_start_ts(r["shift"] + 1) and r["shift"] < 2:
            continue  # this shift is over
        if seen >= st0 and is_on_duty(r["uid"]) and duty_since(r["uid"]) >= st0 - SHIFT_EARLY_S:
            for i in db.q("select id from courier_issues where kind='missed_shift' and courier_id=? and resolved_at=0 and offline_since=?", (r["uid"], st0)):
                db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "الطيار بدأ الشغل", i["id"]))
            continue
        if t < st0 + int(os.environ.get("T_SHIFTWIN", 3600)) and r["alerts"] < 6 and (r["alerts"] == 0 or t - r["last_alert"] >= int(os.environ.get("T_SHIFTGAP", 600))):
            db.q("update shifts set alerts=alerts+1, last_alert=? where id=?", (t, r["id"]))
            ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "shift", SYSTEM, note="%d|%s" % (r["uid"], SHIFTS[r["shift"]]))
            if r["alerts"] == 0:
                if seen < st0:
                    violate(r["uid"], 0, "absent", "اخترت وردية %s وماظهرتش في الميعاد" % SHIFTS[r["shift"]])
                u = db.one("select name,contact from users where id=?", (r["uid"],)) or {}
                db.insert("insert into courier_issues(kind,order_id,courier_id,created,offline_since,data) values(?,?,?,?,?,?)",
                          ("missed_shift", 0, r["uid"], t, st0, json.dumps({"courier": {"id": r["uid"], "name": u.get("name", ""), "contact": u.get("contact", ""), "last_seen_at": seen}, "order": {}, "extra": {"rule": "اختار وردية %s ولسه ما بدأش الشغل" % SHIFTS[r["shift"]]}}, ensure_ascii=False)))


def log_once(kind, o, why):
    if not db.one("select 1 as x from courier_issues where order_id=? and kind=? and resolved_at=0", (o["id"], kind)):
        add_issue(kind, o, 0, 0, {"rule": why})


def order_snapshot(o):
    o = dict(o)
    for k in ("pay_img",):
        o.pop(k, None)
    try:
        o["items"] = json.loads(o.get("items") or "[]")
    except Exception:
        pass
    o["events"] = [{"ts": e["ts"], "kind": e["kind"], "who": e.get("actor_name") or "", "courier": e.get("courier_name") or "", "note": e.get("note") or ""}
                   for e in db.q("select * from order_events where order_id=? and kind<>'offer' order by id", (o["id"],))]
    rr = db.one("select name,lat,lng from restaurants where id=?", (o["rest_id"],))
    o["restaurant"] = dict(rr) if rr else {}
    return o


def add_issue(kind, o, cid, offline_since, extra=None):
    c = (db.one("select id,name,contact from users where id=?", (cid,)) if cid else None) or {}
    l = (db.one("select lat,lng,acc,ts,seen from courier_loc where uid=?", (cid,)) if cid else None) or {}
    cj = {"id": cid, "name": c.get("name", ""), "contact": c.get("contact", ""), "last_lat": l.get("lat"), "last_lng": l.get("lng"), "last_fix_at": l.get("ts"), "last_seen_at": l.get("seen")}
    data = {"courier": cj, "order": order_snapshot(o), "extra": extra or {}}
    db.insert("insert into courier_issues(kind,order_id,courier_id,created,offline_since,data) values(?,?,?,?,?,?)",
              (kind, o["id"], cid, now(), offline_since, json.dumps(data, ensure_ascii=False, default=str)))
    if kind == "released_offline":
        violate(cid, o["id"], "disconnect", "انقطع اتصالك قبل ما تستلم أوردر #%d فاتسحب منك" % o["id"])
    elif kind == "offline_after_pickup":
        violate(cid, o["id"], "disconnect", "انقطع اتصالك وإنت شايل أوردر #%d" % o["id"])


SUSP = {}


SUSC = {}


def sus(o, u, a, why, need=1):
    """silently log a suspicious courier request (throttled: one per courier/order/action per minute); never raises."""
    try:
        k = (o["id"], u["id"], a)
        if need > 1:  # a stale button press is normal: only repeated attempts count
            SUSC[k] = [x for x in SUSC.get(k, []) if now() - x < 600] + [now()]
            if len(SUSC[k]) < need:
                return
        if now() - SUSP.get(k, 0) < 60:
            return
        SUSP[k] = now()
        if len(SUSP) > 5000:
            SUSP.clear()
        add_issue("suspicious_action", o, u["id"], 0, {"rule": "محاولة مش مسموحة من الطيار: " + why, "action": str(a)[:30]})
        db.commit()
    except Exception:
        traceback.print_exc()
        try:
            db.rollback()
            db.reset()
        except Exception:
            pass


REM_AT = [int(x) for x in os.environ.get("T_REM", "120,300,600").split(",")]
REM_TXT = ["⏰ تذكير: اقبل الطلب #%s، لسه مستني ردك", "⏰ تذكير تاني: الطلب #%s لسه مستني ردك", "⚠️ الطلب #%s بقاله أكتر من 10 دقايق من غير رد"]


def rem_scan(t):
    """restaurant reminders for orders still 'new': after 2, 5 and 10 minutes. runs inside guard_once (lock held). returns [(owner_id, order_id, stage)]."""
    out = []
    for o in db.q("select o.id as id, o.created as created, r.owner_id as owner_id from orders o join restaurants r on r.id=o.rest_id where o.status='new' and o.created>?", (t - 3600,)):
        age = t - (o["created"] or t)
        for i, a in enumerate(REM_AT):
            if age >= a and not db.one("select 1 as x from rem_sent where order_id=? and stage=?", (o["id"], i + 1)):
                db.q("insert into rem_sent(order_id,stage,ts) values(?,?,?)", (o["id"], i + 1, t))
                if age < a + 60:
                    out.append((o["owner_id"], o["id"], i + 1))
                break
    return out


def push_rem(items):
    log = os.environ.get("T_REMLOG")
    for owner, oid, st in items:
        txt = REM_TXT[st - 1] % oid
        if log:
            with open(log, "a") as f:
                f.write("%s %s %s\n" % (owner, oid, st))
            continue
        if not _fcm_sa().get("private_key"):
            return
        try:
            with lock:
                rows = db.q("select token from device_tokens where user_id=?", (owner,))
                db.commit()
        except Exception:
            rows = []
        for r in rows:
            fcm_send(r["token"], {"text": txt, "need": "طلب جديد", "snd": "1", "oid": oid, "k": "rem", "role": "restaurant"})


LOC_HOSTS = ("goo.gl", "google.com", "google.com.eg", "g.page", "g.co")


def _loc_pair(a, b):
    la, ln = fnum(a, -90, 90, 6), fnum(b, -180, 180, 6)
    if la is None or ln is None or not (21 <= la <= 32 and 24 <= ln <= 37):
        return None
    return (la, ln)


def _loc_from_text(t):
    t = unquote(unquote(t or ""))
    for rx in (r"!3d(-?\d{1,3}\.\d+)!4d(-?\d{1,3}\.\d+)", r"@(-?\d{1,3}\.\d+),(-?\d{1,3}\.\d+)", r"[?&](?:q|ll|query|center|destination|daddr)=(?:loc:)?\+?(-?\d{1,3}\.\d+)[, +](-?\d{1,3}\.\d+)"):
        m = re.search(rx, t)
        if m:
            r = _loc_pair(m.group(1), m.group(2))
            if r:
                return r
    return None


def parse_loc(text):
    """admin location field: plain numbers (lat, lng), a Google Maps link, or a short maps.app.goo.gl link (redirects followed, free, no API)."""
    import urllib.request, urllib.error, urllib.parse
    _l = str(text or "").strip()
    m = re.fullmatch(r"(-?\d{1,3}\.\d+)\s*[, ]\s*(-?\d{1,3}\.\d+)", _l)
    if m:
        r = _loc_pair(m.group(1), m.group(2))
        if not r:
            bad("الأرقام دي مش جوه مصر. اكتبها كده: 30.123456, 31.123456 (خط العرض أولا)")
        return r
    mu = re.search(r"https?://[^\s]+", _l)
    if not mu:
        bad("اكتب الموقع أرقام (30.123456, 31.123456) أو الصق رابط من خرائط جوجل")
    url = mu.group(0).rstrip(").,")
    class _NoRed(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    op = urllib.request.build_opener(_NoRed)
    for _ in range(6):
        host = (urlparse(url).hostname or "").lower()
        if not any(host == h or host.endswith("." + h) for h in LOC_HOSTS):
            bad("الرابط ده مش من خرائط جوجل")
        r = _loc_from_text(url)
        if r:
            return r
        try:
            rq = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Linux; Android 13) Chrome/120 Mobile Safari/537.36"})
            resp = op.open(rq, timeout=8)
            break
        except urllib.error.HTTPError as ex:
            nxt = ex.headers.get("Location") if ex.code in (301, 302, 303, 307, 308) else None
            if not nxt:
                break
            url = urllib.parse.urljoin(url, nxt)
        except Exception:
            bad("معرفتش أفتح الرابط دلوقتي. جرب تاني أو اكتب الأرقام")
    bad("الرابط ده لمكان من غير إحداثيات جواه. افتحه في خرائط جوجل، اضغط مطولا على المكان على الخريطة، وانسخ الأرقام اللي بتظهر (زي 30.123456, 31.123456) والصقها هنا")


NAV_CACHE = {}
NAV_LOCK = threading.Lock()
NAV_LAST = [0.0]
NAV_UA = "3mak-delivery/1.0 (courier navigation for a small delivery app; https://threemac-delivery.onrender.com)"


def _poly6(sh):
    out, i, la, ln = [], 0, 0, 0
    while i < len(sh):
        for k in (0, 1):
            r, v = 0, 0
            while True:
                b = ord(sh[i]) - 63
                i += 1
                v |= (b & 31) << r
                r += 5
                if b < 32:
                    break
            d = ~(v >> 1) if v & 1 else v >> 1
            if k == 0:
                la += d
            else:
                ln += d
        out.append([round(la / 1e6, 5), round(ln / 1e6, 5)])
    return out


def _nav_text(t, names, ex=0):
    st = (" على " + names[0]) if names else ""
    if t in (1, 2, 3):
        return "ابدأ ومشي" + st
    if t in (4, 5, 6):
        return "وصلت الوجهة"
    if t in (7, 8, 22):
        return "كمّل عدل" + st
    if t == 9:
        return "خد يمين خفيف" + st
    if t == 16:
        return "خد يسار خفيف" + st
    if t == 10:
        return "لف يمين" + st
    if t == 15:
        return "لف يسار" + st
    if t == 11:
        return "لف يمين بحدة" + st
    if t == 14:
        return "لف يسار بحدة" + st
    if t in (12, 13):
        return "اعمل لفة رجوع"
    if t in (18, 20, 23):
        return ("اخرج يمين" if t != 23 else "خليك يمين") + st
    if t in (19, 21, 24):
        return ("اخرج يسار" if t != 24 else "خليك يسار") + st
    if t == 17:
        return "خد المنحدر عدل" + st
    if t in (25, 37, 38):
        return "ادخل على الطريق" + st
    if t == 26:
        return "ادخل الدوار"
    if t == 27:
        return ("اخرج من الدوار المخرج رقم %d" % ex if ex else "اخرج من الدوار") + st
    return "كمّل" + st


def _hav(a, b):
    import math
    p = math.pi / 180
    x = math.sin((b[0] - a[0]) * p / 2) ** 2 + math.cos(a[0] * p) * math.cos(b[0] * p) * math.sin((b[1] - a[1]) * p / 2) ** 2
    return 12742000 * math.asin(math.sqrt(x))


def _nav_valhalla(a, b):
    import urllib.request
    body = json.dumps({"locations": [{"lat": a[0], "lon": a[1]}, {"lat": b[0], "lon": b[1]}], "costing": "auto", "directions_options": {"language": "ar", "units": "kilometers"}}).encode()
    rq = urllib.request.Request("https://valhalla1.openstreetmap.de/route", data=body, headers={"Content-Type": "application/json", "User-Agent": NAV_UA, "Referer": "https://threemac-delivery.onrender.com/"})
    j = json.loads(urllib.request.urlopen(rq, timeout=9).read())
    lg = j["trip"]["legs"][0]
    shape = _poly6(lg["shape"])
    steps = [{"t": _nav_text(m.get("type", 0), m.get("street_names") or [], m.get("roundabout_exit_count") or 0), "d": int(round((m.get("length") or 0) * 1000)), "i": m.get("begin_shape_index", 0)} for m in lg["maneuvers"]]
    sm = j["trip"]["summary"]
    return {"shape": shape, "steps": steps, "dist": int(sm["length"] * 1000), "time": int(sm["time"]), "src": "valhalla"}


def _nav_osrm(a, b):
    import urllib.request
    u = "https://router.project-osrm.org/route/v1/driving/%s,%s;%s,%s?overview=full&geometries=geojson&steps=true" % (a[1], a[0], b[1], b[0])
    j = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": NAV_UA}), timeout=9).read())
    rt = j["routes"][0]
    shape = [[round(c[1], 5), round(c[0], 5)] for c in rt["geometry"]["coordinates"]]
    steps = []
    for st in rt["legs"][0]["steps"]:
        mv = st["maneuver"]
        lc = [mv["location"][1], mv["location"][0]]
        i = min(range(len(shape)), key=lambda k: _hav(shape[k], lc))
        md, ty = mv.get("modifier", ""), mv.get("type", "")
        nm = [st["name"]] if st.get("name") else []
        t = {"depart": 1, "arrive": 4, "roundabout": 26, "rotary": 26}.get(ty)
        if t is None:
            t = {"right": 10, "left": 15, "slight right": 9, "slight left": 16, "sharp right": 11, "sharp left": 14, "uturn": 12, "straight": 8}.get(md, 8)
        steps.append({"t": _nav_text(t, nm), "d": int(st["distance"]), "i": i})
    return {"shape": shape, "steps": steps, "dist": int(rt["distance"]), "time": int(rt["duration"]), "src": "osrm"}


def nav_route(a, b):
    """driving route between two points, free: OpenStreetMap-based Valhalla/OSRM public servers called from here (one request per second, cached)."""
    key = (round(a[0], 3), round(a[1], 3), round(b[0], 4), round(b[1], 4))
    c = NAV_CACHE.get(key)
    if c and time.time() - c[0] < 90:
        return c[1]
    res = None
    with NAV_LOCK:
        w = 1.1 - (time.time() - NAV_LAST[0])
        if w > 0:
            time.sleep(w)
        NAV_LAST[0] = time.time()
        for fn in (_nav_valhalla, _nav_osrm):
            try:
                res = fn(a, b)
                break
            except Exception:
                NAV_LAST[0] = time.time()
    if res is None:
        d = int(_hav(a, b))
        res = {"shape": [[a[0], a[1]], [b[0], b[1]]], "steps": [{"t": "امشي ناحية الوجهة", "d": d, "i": 0}, {"t": "وصلت الوجهة", "d": 0, "i": 1}], "dist": d, "time": int(d / 8), "src": "line"}
    if len(NAV_CACHE) > 300:
        NAV_CACHE.clear()
    NAV_CACHE[key] = (time.time(), res)
    return res


def guard_once():
    t = now()
    _rem = []
    with lock:
        try:
            # 1) courier took the order, restaurant pressed ready, courier not collected, offline >= CUT_S: back to every courier
            for o in db.q("select * from orders where status='picked' and (collected_at is null or collected_at=0) and courier_id is not null"):
                l = db.one("select seen from courier_loc where uid=?", (o["courier_id"],))
                seen = (l and l["seen"]) or 0
                if t - max(seen, o.get("picked_at") or 0) > CUT_S:
                    db.q("update orders set status=(case when ready_at>0 then 'ready' else 'accepted' end), courier_id=null, picked_at=0 where id=? and status='picked' and courier_id=? and (collected_at is null or collected_at=0)", (o["id"], o["courier_id"]))
                    if db.last_count == 1:
                        add_issue("released_offline", o, o["courier_id"], seen, {"rule": "الطيار قبل الأوردر وانقطع 5 دقايق قبل ما يستلم، فالأوردر اتسحب منه واتعرض على الأقرب التالي"})
                        ev(o, "released", SYSTEM, note="انقطاع اتصال الطيار")
                        VER[0] = int(time.time() * 1000)
            # 2) picked up the food and offline >= LONG_S: keep going, only log
            for o in db.q("select * from orders where status='picked' and collected_at>0 and courier_id is not null"):
                l = db.one("select seen from courier_loc where uid=?", (o["courier_id"],))
                seen = (l and l["seen"]) or 0
                if t - max(seen, o["collected_at"]) > LONG_S and not db.one("select 1 as x from courier_issues where order_id=? and kind='offline_after_pickup'", (o["id"],)):
                    add_issue("offline_after_pickup", o, o["courier_id"], max(seen, o["collected_at"]), {"rule": "الطيار استلم الأكل وانقطع 20 دقيقة. الأوردر فاضل معاه ومفيش تدخل، والتسليم هيتسجل أول ما النت يرجع"})
            # resolve open logs when the order is closed
            for i in db.q("select i.id, o.status, o.delivered_at from courier_issues i join orders o on o.id=i.order_id where i.resolved_at=0 and i.kind='offline_after_pickup' and o.status in ('delivered','failed')"):
                db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "اتسلم بعد رجوع الاتصال" if i["status"] == "delivered" else "اتسجل تعذر التوصيل", i["id"]))
            # 3) auto-assign: nearest online courier, no offer / accept / timeout. orders that still have a live old-style offer finish that way first.
            for o in db.q("select * from orders where status in ('accepted','ready') and courier_id is null and not exists (select 1 from order_offers f where f.order_id=orders.id and f.state='offered' and f.offered_at>?)", (now() - PRI_S,)):
                if auto_assign(o):
                    continue
                if t - (o.get("accepted_at") or o.get("created") or t) >= NOCOUR_S:  # admin is alerted only after 5 min without a qualified courier
                    _ns = notstarted_online(t)
                    if _ns and not db.one("select 1 as x from courier_issues where order_id=? and kind='no_courier_available' and resolved_at=0", (o["id"],)):
                        add_issue("no_courier_available", o, 0, 0, {"rule": "الأوردر مستني بقاله أكتر من 5 دقايق وفي طيار في ورديته أونلاين بس ما ضغطش ابدأ الشغل: %s. اتبعتله تنبيه. ممكن تقفل الأوردر من عندك أو تسنده." % "، ".join(x["name"] for x in _ns)})
                        for x in _ns:
                            ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "shift", SYSTEM, note="%d|%s" % (x["uid"], SHIFTS[cur_shift()]))
                    if not db.one("select 1 as x from courier_loc where seen>=? and lat is not null and ts>=?", (t - FRESH_S, t - FIXFRESH_S)):
                        log_once("no_courier_available", o, "بقاله أكتر من 5 دقايق مفيش طيار شغال وموقعه ظاهر. الأوردر مستني وهيتسند أول ما يظهر واحد")
                    else:
                        log_once("no_courier_available", o, "كل الطيارين المتصلين معاهم أوردرين شغالين أو اتسحب منهم الأوردر. هيتسند أول ما يفضى واحد")
                if not db.one("select 1 as x from restaurants where id=? and lat is not null", (o["rest_id"],)):
                    log_once("restaurant_no_location", o, "المطعم من غير موقع متسجل، الترتيب مش بالأقرب")
            duty_guard(t)
            shift_guard(t)
            still_guard(t)
            pickup_guard(t)
            late_guard(t)
            locoff_guard(t)
            _rem = rem_scan(t)
            for i in db.q("select i.id from courier_issues i join orders o on o.id=i.order_id where i.resolved_at=0 and i.kind='released_offline' and (o.status in ('delivered','failed','cancelled') or (o.courier_id is not null and o.courier_id<>i.courier_id))"):
                db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "الأوردر اتاخد من طيار تاني", i["id"]))
            for i in db.q("select i.id from courier_issues i join orders o on o.id=i.order_id where i.resolved_at=0 and i.kind in ('no_courier_available','restaurant_no_location') and (o.courier_id is not null or o.status not in ('accepted','ready'))"):
                db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "اتحلت", i["id"]))
            db.commit()
        except Exception:
            traceback.print_exc()
            db.rollback()
            db.reset()
            _rem = []
    if _rem:
        threading.Thread(target=push_rem, args=(_rem,), daemon=True).start()


def guard_loop():
    time.sleep(2)
    while True:
        try:
            guard_once()
        except Exception:
            traceback.print_exc()
        time.sleep(int(os.environ.get("T_TICK", 3)))


def route(m, p, d, qs, tok):
    # ---------- public
    if p == "/api/settings" and m == "GET":
        return {"banner": setting("banner"), "welcome": setting("welcome"), "contact_phone": setting("contact_phone"),
                "pay_on": setting("pay_on"), "pay_vf": setting("pay_vf"), "pay_ip": setting("pay_ip"), "pay_link": setting("pay_link"), "pay_name": setting("pay_name"),
                "ads": [{"id": x["id"], "pv": x["pv"], "rest_id": x["rest_id"]} for x in db.q("select id, pv, rest_id from ads where hidden=0 order by sort, id")],
                "sections": [{"key": "s%d" % x["id"], "id": x["id"], "name": x["name"], "pv": x["pv"]} for x in db.q("select id, name, pv from sections where hidden=0 order by sort, id")]}
    if p == "/api/guest" and m == "POST":
        nm = str(d.get("name", "")).strip()[:60]
        ph = re.sub(r"[^0-9+]", "", str(d.get("phone", "")))[:20]
        if not nm or len(ph) < 6:
            bad("برجاء كتابة الاسم ورقم الموبايل")
        uid = mk("customer", "g" + secrets.token_hex(6), nm, ph)
        t = db.one("select token from users where id=?", (uid,))["token"]
        return {"token": t, "name": nm, "role": "customer"}
    if p == "/api/login" and m == "POST":
        return login_ok(str(d.get("phone", "")).strip(), str(d.get("password", "")), d.get("role"), d.get("cphone", ""))
    mm = re.match(r"^/api/backup/([0-9a-f]{32})$", p)
    if mm and m == "GET":
        exp = BACKUP_TOKENS.get(mm.group(1), 0)
        if exp < time.time():
            bad("انتهت صلاحية الرابط، برجاء طلبه مرة أخرى", 403)
        return ("BACKUP", None)

    u = db.one("select * from users where (' '||token||' ') like ? and active=1", ("% " + tok + " %",)) if tok_ok(tok) else None
    if not u:
        bad("برجاء تسجيل الدخول", 401)
    role = u["role"]
    if p == "/api/push/register" and m == "POST":
        ft = str(d.get("fcm", "")).strip()
        if len(ft) < 20 or len(ft) > 400 or not re.match(r"^[A-Za-z0-9:_\-]+$", ft):
            bad("طلب غير صحيح")
        db.q("delete from device_tokens where token=?", (ft,))
        db.q("insert into device_tokens(token,user_id,role,ts) values(?,?,?,?)", (ft, u["id"], role, now()))
        db.q("delete from device_tokens where user_id=? and token<>? and ts<?", (u["id"], ft, now() - 90 * 86400))
        return {"ok": True}

    # ---------- shared / customer reads
    if p == "/api/restaurants" and m == "GET":
        rows = db.q("select r.*, u.active as uactive from restaurants r join users u on u.id=r.owner_id where u.active=1")
        out = []
        pv = rest_pv()
        for r in rows:
            out.append({"id": r["id"], "name": r["name"], "fee": r["fee"], "open": open_now(r), "featured": r["featured"], "hours_from": r["hours_from"], "hours_to": r["hours_to"], "promo": r.get("promo") or "", "show_fee": 0 if r.get("show_fee") == 0 else 1, "cat": r.get("cat") or "rest", "has_photo": 1 if r["id"] in pv else 0, "pv": pv.get(r["id"], 0)})
        out.sort(key=lambda x: (-x["featured"], not x["open"], x["name"]))
        return out
    if p == "/api/search" and m == "GET":
        qq = re.sub(r"[%_\\]", "", (qs.get("q") or [""])[0].strip().lower())[:40]
        if not qq:
            return []
        pat = "%" + qq + "%"
        rows = db.q("select r.*, u.active as uactive from restaurants r join users u on u.id=r.owner_id where u.active=1")
        its = db.q("select rest_id, name from items where avail=1 and lower(name) like ?", (pat,))
        by = {}
        for i in its:
            by.setdefault(i["rest_id"], []).append(i["name"])
        out = []
        pv = rest_pv()
        for r in rows:
            nm = qq in (r["name"] or "").lower()
            if nm or r["id"] in by:
                out.append({"id": r["id"], "name": r["name"], "fee": r["fee"], "open": open_now(r), "featured": r["featured"], "matches": by.get(r["id"], [])[:3], "promo": r.get("promo") or "", "show_fee": 0 if r.get("show_fee") == 0 else 1, "cat": r.get("cat") or "rest", "has_photo": 1 if r["id"] in pv else 0, "pv": pv.get(r["id"], 0)})
        out.sort(key=lambda x: (-x["featured"], not x["open"], x["name"]))
        return out
    mm = re.match(r"^/api/menu/(\d+)$", p)
    if mm and m == "GET":
        r = rest_row(int(mm.group(1)))
        if not r or not r["uactive"]:
            bad("المطعم غير متاح حاليًا", 404)
        items = db.q("select id,name,price,category,pv,sold from items where rest_id=? and avail=1 order by category, id", (r["id"],))
        _rpv = rest_pv().get(r["id"])
        return {"restaurant": {"lat": (round(r["lat"], 3) if r.get("lat") else None), "lng": (round(r["lng"], 3) if r.get("lng") else None), "id": r["id"], "name": r["name"], "fee": r["fee"], "open": open_now(r), "hours_from": r["hours_from"], "hours_to": r["hours_to"], "show_fee": 0 if r.get("show_fee") == 0 else 1, "has_photo": 1 if _rpv is not None else 0, "pv": _rpv or 0}, "items": items}
    if p == "/api/discount_check" and m == "POST":
        dc = db.one("select * from discounts where code=? and active=1", (str(d.get("code", "")).strip().upper(),))
        if not dc or (dc["max_uses"] and dc["uses"] >= dc["max_uses"]):
            bad("كود الخصم غير صحيح أو انتهى")
        return {"amount": dc["amount"]}

    # ---------- orders
    if p == "/api/order" and m == "POST":
        if role != "customer":
            bad("غير مسموح", 403)
        r = rest_row(int(d.get("rest_id", 0) or 0))
        if not r or not r["uactive"]:
            bad("المطعم غير متاح حاليًا")
        if not open_now(r):
            bad("المطعم مغلق حاليًا")
        addr = str(d.get("address", "")).strip()[:300]
        if len(addr) < 3:
            bad("برجاء كتابة العنوان")
        ph = re.sub(r"[^0-9+]", "", str(d.get("phone", "")))[:20] or u["contact"]
        if len(ph) < 6:
            bad("برجاء كتابة رقم موبايل صحيح")
        note = str(d.get("note", "")).strip()[:200]
        lat = lng = None
        if d.get("lat") not in (None, "") and d.get("lng") not in (None, ""):
            lat, lng = fnum(d["lat"], -90, 90, 6), fnum(d["lng"], -180, 180, 6)
            if lat is None or lng is None:
                lat = lng = None
        lnote = str(d.get("landmark", "")).strip()[:200]
        if len(lnote) < 3:
            bad("برجاء كتابة علامة مميزة قريبة من العنوان")
        lacc = None
        if lat is not None:
            lacc = fnum(d.get("acc"), 0, 100000) if d.get("acc") not in (None, "") else None
        its, sub = [], 0.0
        raw_items = d.get("items", [])
        if not isinstance(raw_items, list):
            raw_items = []
        for it in raw_items[:40]:
            try:
                iid, q = int(it["id"]), int(it.get("qty", 1))
            except Exception:
                continue
            row = db.one("select * from items where id=? and rest_id=? and avail=1", (iid, r["id"]))
            if row and 0 < q < 50:
                its.append({"id": row["id"], "name": row["name"], "price": row["price"], "qty": q})
                sub += row["price"] * q
        if not its:
            bad("برجاء اختيار الأصناف")
        if db.one("select count(*) as n from orders where customer_id=? and status in ('pay','new','accepted','ready','picked')", (u["id"],))["n"] >= 3:
            bad("لديك 3 طلبات قيد التنفيذ، برجاء الانتظار حتى يكتمل أحدها")
        fee = r["fee"] or 0
        disc, dcode, dby = 0.0, "", ""
        code = str(d.get("discount_code", "")).strip().upper()
        if code:
            dc = db.one("select * from discounts where code=? and active=1", (code,))
            if not dc or (dc["max_uses"] and dc["uses"] >= dc["max_uses"]):
                bad("كود الخصم غير صحيح أو انتهى")
            disc = min(dc["amount"], sub + fee)
            dcode, dby = dc["code"], dc["borne_by"]
            db.q("update discounts set uses=uses+1 where id=?", (dc["id"],))
        total = round(sub + fee - disc, 2)
        dup = db.one("select id, total from orders where customer_id=? and rest_id=? and address=? and total=? and status='new' and created>=? order by id desc limit 1", (u["id"], r["id"], addr, total, now() - 15))
        if dup:
            if code:
                db.q("update discounts set uses=case when uses>0 then uses-1 else 0 end where code=?", (code,))
            return {"id": dup["id"], "total": dup["total"]}
        pm = str(d.get("pay_method") or "cash")
        pref, pimg = "", ""
        if pm not in ("cash", "vodafone", "instapay"):
            pm = "cash"
        if pm != "cash" and setting("pay_on") != "1":
            bad("الدفع الإلكتروني متوقف حاليا، اختار كاش")
        if pm != "cash":
            pref = re.sub(r"[^0-9]", "", str(d.get("pay_ref", "")))
            if len(pref) != 4:
                bad("برجاء كتابة آخر 4 أرقام من رقم عملية التحويل")
            pimg = str(d.get("pay_img") or "")
            if not pimg.startswith("data:image/") or len(pimg) > 300000:
                bad("برجاء رفع صورة إيصال التحويل (صورة واضحة وصغيرة الحجم)")
            if db.one("select 1 as x from orders where pay_method=? and pay_ref=? and total=? and status<>'cancelled' and created>=?", (pm, pref, total, now() - 172800)):
                db.q("update discounts set uses=case when uses>0 then uses-1 else 0 end where code=?", (code,)) if code else None
                bad("رقم العملية هذا مستخدم من قبل في طلب آخر، برجاء مراجعته")
        oid = db.insert("insert into orders(customer_id,rest_id,name,phone,address,lat,lng,loc_acc,loc_note,note,items,subtotal,fee,discount,discount_code,discount_by,total,status,created,pay_method,pay_ref,pay_img) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (u["id"], r["id"], u["name"], ph, addr, lat, lng, lacc, lnote, note, json.dumps(its, ensure_ascii=False), round(sub, 2), fee, disc, dcode, dby, total, "new" if pm == "cash" else "pay", now(), pm, pref, pimg))
        for it in its:
            db.q("update items set sold=sold+? where id=?", (it["qty"], it["id"]))
        ev(db.one("select * from orders where id=?", (oid,)), "placed" if pm == "cash" else "payreq", u)
        return {"id": oid, "total": total}

    if p == "/api/orders" and m == "GET":
        base = "select o.*, r.name as rest_name, (select x.name from users x where x.id=o.courier_id) as courier_name, (select x.contact from users x where x.id=o.courier_id) as courier_phone from orders o join restaurants r on r.id=o.rest_id "
        if role == "customer":
            rows = db.q(base + "where o.customer_id=? order by o.id desc limit 60", (u["id"],))
        elif role == "restaurant":
            rows = db.q(base + "where r.owner_id=? and o.status<>'pay' order by o.id desc limit 80", (u["id"],))
        elif role == "courier":
            rows = db.q(base + "where (o.status in ('accepted','ready') and o.courier_id is null and not exists(select 1 from order_events w where w.order_id=o.id and w.kind='released' and w.courier_id=?)) or (o.courier_id=? and o.status in ('picked','delivered','failed') and (o.status='picked' or o.picked_at>=?)) order by o.id desc limit 80", (u["id"], u["id"], day_start()))
        else:
            st = (qs.get("status") or [""])[0]
            day = (qs.get("day") or [""])[0]
            cond, par = [], []
            if (qs.get("view") or [""])[0] == "board":
                rows = db.q(base + "where o.status in ('pay','new','accepted','ready','picked') or o.created>=? order by o.id desc limit 300", (day_start(),))
                st = "__board__"
                day = ""
            if st == "p_rest":
                cond.append("o.status='picked' and coalesce(o.collected_at,0)=0")
            elif st == "p_cust":
                cond.append("o.status='picked' and coalesce(o.collected_at,0)>0")
            elif st in STATUS_GEN:
                cond.append("o.status=?")
                par.append(st)
            if day == "today":
                cond.append("o.created>=?")
                par.append(day_start())
            if st != "__board__":
                rows = db.q(base + ("where " + " and ".join(cond) + " " if cond else "") + "order by o.id desc limit 200", par)
        out = []
        _live = {}
        if role == "courier":
            _live = {x["order_id"]: x["courier_id"] for x in db.q("select order_id, courier_id from order_offers where state='offered' and offered_at>? order by id", (now() - PRI_S,))}
        for o in rows:
            o = order_out(o, role)
            if role == "restaurant":
                for k in ("phone", "address", "lat", "lng", "loc_acc", "loc_note"):
                    o.pop(k, None)
            if role == "courier" and o["status"] in ("accepted", "ready") and not o.get("courier_id") and _live.get(o["id"]) != u["id"]:
                continue
            if role == "courier" and o["status"] == "picked" and o.get("courier_id") == u["id"]:
                _g = gate_info(o, u["id"], "cust" if o.get("collected_at") else "rest")
                _lf = db.one("select ts,lat from courier_loc where uid=?", (u["id"],)) or {}
                o["gate"] = {"ok": _g[0], "m": _g[1], "why": _g[2], "lim": int(GATE_M), "loc": bool(_lf.get("lat") is not None and (_lf.get("ts") or 0) >= now() - FRESH_S)}
            if role == "courier" and o["status"] == "picked" and o.get("courier_id") == u["id"] and not o.get("collected_at"):
                _rr = db.one("select lat,lng from restaurants where id=?", (o["rest_id"],)) or {}
                if _rr.get("lat") is not None and _rr.get("lng") is not None:
                    o["rest_lat"], o["rest_lng"] = round(_rr["lat"], 6), round(_rr["lng"], 6)
            if role == "courier" and (o["status"] in ("accepted", "ready") or (o["status"] == "picked" and not o.get("collected_at"))):
                for k in ("phone", "address", "lat", "lng", "name", "loc_acc", "loc_note"):
                    o.pop(k, None)
            o["has_c"] = 1 if o.get("courier_id") else 0
            if role == "customer":
                o.pop("courier_id", None)
                if not o.get("collected_at"):
                    o["courier_name"] = ""
                    o["courier_phone"] = ""
                else:
                    o["courier_phone"] = o.get("courier_phone") or ""
            elif role == "restaurant":
                if o.get("collected_at"):
                    o["courier_phone"] = ""
            elif role == "courier":
                o.pop("courier_phone", None)
            out.append(o)
        return order_extras(out, role)

    if p == "/api/order/rate" and role == "customer" and m == "POST":
        o = db.one("select * from orders where id=? and customer_id=?", (int(d.get("id") or 0), u["id"]))
        st_ = int(fnum(d.get("stars"), 1, 5, 0) or 0)
        _rest = str(d.get("target") or "") == "rest"
        if not o or o["status"] != "delivered" or (not _rest and not o["courier_id"]):
            bad("الأوردر مش متاح للتقييم")
        if st_ < 1 or st_ > 5:
            bad("التقييم من 1 لـ 5")
        if ((o.get("rest_rating") if _rest else o.get("rating")) or 0) > 0:
            bad("اتقيّم قبل كده")
        if now() - (o["delivered_at"] or 0) > 3 * 86400:
            bad("وقت التقييم خلص")
        _note = re.sub(r"\s+", " ", str(d.get("note") or "")).strip()[:200]
        if _rest:
            db.q("update orders set rest_rating=?, rest_rating_note=? where id=?", (st_, _note, o["id"]))
        else:
            db.q("update orders set rating=?, rating_note=? where id=?", (st_, _note, o["id"]))
        db.commit()
        return {"ok": True, "rating": st_}

    if p == "/api/order_action" and m == "POST":
        o = db.one("select o.*, r.owner_id from orders o join restaurants r on r.id=o.rest_id where o.id=?", (int(d.get("id", 0) or 0),))
        if not o:
            bad("الطلب غير موجود", 404)
        a, st = d.get("action"), o["status"]
        if role == "restaurant" and o["owner_id"] == u["id"]:
            if a == "accept" and st == "new":
                pm = int(d.get("prep_min", 0) or 0)
                if not 5 <= pm <= 180:
                    bad("اختار وقت التحضير")
                db.q("update orders set status='accepted', prep_min=?, accepted_at=? where id=? and status='new'", (pm, now(), o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                ev(o, "accepted", u, prep=pm)
                try:
                    auto_assign(db.one("select * from orders where id=?", (o["id"],)))
                except Exception:
                    traceback.print_exc()
            elif a == "reject" and st == "new":
                reason = str(d.get("reason", "")).strip()[:100]
                if not reason:
                    bad("اختار سبب الرفض")
                db.q("update orders set status='rejected', reject_reason=? where id=? and status='new'", (reason, o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                release_discount(o)
                release_items(o)
                ev(o, "rejected", u, note=reason)
            elif a == "ready" and st == "accepted":
                db.q("update orders set status='ready', ready_at=? where id=? and status='accepted'", (now(), o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                ev(o, "ready", u)
            elif a == "ready" and st == "picked" and not o.get("ready_at"):
                db.q("update orders set ready_at=? where id=? and status='picked' and (ready_at is null or ready_at=0)", (now(), o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                ev(o, "ready", u)
            elif a == "cancel" and st in ("accepted", "ready", "picked") and not o.get("collected_at"):
                reason = str(d.get("reason", "")).strip()[:100]
                if not reason:
                    bad("اختار سبب الإلغاء")
                db.q("update orders set status='cancelled', reject_reason=? where id=? and status in ('accepted','ready','picked') and (collected_at is null or collected_at=0)", (reason, o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                release_discount(o)
                release_items(o)
                ev(o, "cancelled", u, note=reason)
            else:
                bad("إجراء غير مناسب")
        elif role == "courier":
            if a == "decline" and st in ("accepted", "ready") and o["courier_id"] is None:
                c = cur_offer(o)
                if c and c["courier_id"] == u["id"]:
                    db.q("update order_offers set state='declined' where id=?", (c["id"],))
                return {"ok": True}
            if a == "take" and st in ("accepted", "ready") and o["courier_id"] is None:
                if was_withdrawn(o["id"], u["id"]):
                    sus(o, u, "take", "حاول ياخد أوردر اتسحب منه")
                    bad("تم سحب هذا الطلب منك ولا يمكن استلامه مرة أخرى", 403)
                if priority_block(o, u["id"]):
                    sus(o, u, "take", "حاول ياخد أوردر مش معروض عليه (3 مرات أو أكتر)", 3)
                    bad("الأوردر مش معروض عليك دلوقتي", 409)
                if active_count(u["id"]) >= MAXACT:
                    sus(o, u, "take", "تعدى الحد الأقصى للأوردرات الشغالة", 2)
                    bad("معاك %d أوردرات شغالة، خلّص واحد الأول" % MAXACT, 409)
                db.q("update orders set status='picked', courier_id=?, picked_at=? where id=? and status in ('accepted','ready') and courier_id is null", (u["id"], now(), o["id"]))
                if db.last_count != 1:
                    bad("الأوردر اتاخد")
                ev(o, "picked", u)
            elif a == "take":
                bad("الأوردر معاك بالفعل" if o["courier_id"] == u["id"] else "الأوردر اتسند لطيار تاني أو اتغيرت حالته", 409)
            elif a == "collect" and st == "picked" and o["courier_id"] == u["id"] and o.get("ready_at") and not o.get("collected_at"):
                _g = gate_info(o, u["id"], "rest")
                if _g[0] is False:
                    bad("شغّل الموقع واستنى لحد ما يتحدد، محتاج أعرف إنك عند المطعم" if _g[2] == "noloc" else "لازم تكون عند المطعم عشان تأكد الاستلام. إنت بعيد حوالي %d متر" % _g[1], 409)
                db.q("update orders set collected_at=? where id=? and status='picked' and (collected_at is null or collected_at=0)", (now(), o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                ev(o, "collected", u)
            elif a == "deliver" and st == "picked" and o["courier_id"] == u["id"] and o.get("collected_at"):
                _g = gate_info(o, u["id"], "cust") if not d.get("at") else (None, None, "offline_sync")
                if _g[0] is False:
                    bad("شغّل الموقع واستنى لحد ما يتحدد، محتاج أعرف إنك عند العميل" if _g[2] == "noloc" else "لازم تكون عند العميل عشان تأكد التسليم. إنت بعيد حوالي %d متر" % _g[1], 409)
                _at = now()
                try:
                    _a = int(d.get("at") or 0)
                    if o.get("collected_at") and o["collected_at"] <= _a <= _at:
                        _at = _a
                except Exception:
                    pass
                db.q("update orders set status='delivered', delivered_at=? where id=? and status='picked'", (_at, o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                ev(o, "delivered", u)
            elif a == "fail" and st == "picked" and o["courier_id"] == u["id"] and o.get("collected_at"):
                reason = str(d.get("reason", "")).strip()[:100]
                if not reason:
                    bad("اختار سبب تعذر التوصيل")
                db.q("update orders set status='failed', fail_reason=? where id=? and status='picked'", (reason, o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                ev(o, "failed", u, note=reason)
            else:
                if a in ("collect", "deliver", "fail", "take"):
                    sus(o, u, a, "إجراء %s في حالة غلط أو على أوردر مش بتاعه (الحالة: %s)" % (a, st))
                bad("إجراء غير مناسب")
        elif role == "customer" and o["customer_id"] == u["id"] and a == "cancel":
            if st not in ("new", "pay"):
                bad("المطعم بدأ يحضّر طلبك فمش ممكن يتلغى دلوقتي. برجاء التواصل معنا لو في مشكلة")
            db.q("update orders set status='cancelled' where id=? and status in ('new','pay')", (o["id"],))
            if db.last_count != 1:
                bad("إجراء غير مناسب")
            release_discount(o)
            release_items(o)
            ev(o, "cancelled", u, note="بطلب العميل قبل قبول المطعم")
        elif role == "admin" and a == "release" and st == "picked" and o["courier_id"] and not o.get("collected_at"):
            wreason = str(d.get("reason", "")).strip()[:100]
            if not wreason:
                bad("اختار سبب السحب")
            db.q("update orders set status=?, courier_id=null, picked_at=0 where id=? and status='picked' and (collected_at is null or collected_at=0)", ("ready" if o.get("ready_at") else "accepted", o["id"]))
            if db.last_count != 1:
                bad("إجراء غير مناسب")
            ev(o, "released", u, note=wreason)
        elif role == "admin" and a == "confirm_pay" and st == "pay":
            db.q("update orders set status='new' where id=? and status='pay'", (o["id"],))
            if db.last_count != 1:
                bad("إجراء غير مناسب")
            ev(o, "paid", u, note="")
        elif role == "admin" and a == "cancel" and st in OPEN_STATES:
            reason = str(d.get("reason", "")).strip()[:100]
            if not reason:
                bad("اختار سبب الإلغاء")
            db.q("update orders set status='cancelled', reject_reason=? where id=? and status in ('pay','new','accepted','ready','picked')", (reason, o["id"]))
            if db.last_count != 1:
                bad("إجراء غير مناسب")
            release_discount(o)
            release_items(o)
            ev(o, "cancelled", u, note=reason)
        else:
            bad("غير مسموح", 403)
        return {"ok": True}

    # ---------- courier
    if p == "/api/courier/shift" and role == "courier":
        if m == "POST":
            try:
                sh = int(d.get("shift"))
            except Exception:
                bad("اختار الوردية")
            if not 0 <= sh <= 2:
                bad("اختار الوردية")
            if sh < cur_shift():
                bad("الوردية دي خلصت النهاردة")
            ex = db.one("select id from shifts where uid=? and day=?", (u["id"], today_str()))
            if ex:
                db.q("update shifts set shift=?, chosen_at=?, alerts=0, last_alert=0 where id=?", (sh, now(), ex["id"]))
            else:
                db.insert("insert into shifts(uid,day,shift,chosen_at) values(?,?,?,?)", (u["id"], today_str(), sh, now()))
        return {"day": today_str(), "now": cur_shift(), "picked": courier_shift(u["id"]), "labels": SHIFTS, "ever": bool(db.one("select 1 as x from shifts where uid=?", (u["id"],))), "duty": bool(is_on_duty(u["id"])), "duty_since": duty_since(u["id"]), "duty_end": duty_end(u["id"]), "srv_t": now(), "orders": active_count(u["id"])}
    if p == "/api/courier/duty" and role == "courier":
        if m == "POST":
            if not is_on_duty(u["id"]) or not duty_row(u["id"]):
                _t = now()
                _e = duty_end_for_start(u["id"], _t)
                if duty_row(u["id"]):
                    db.q("update duty set on_at=?, off_by='', end_at=?, al30=0, al15=0 where uid=?", (_t, _e, u["id"]))
                else:
                    db.q("insert into duty(uid,on_at,off_at,off_by,end_at) values(?,?,?,?,?)", (u["id"], _t, 0, "", _e))
                VER[0] = int(time.time() * 1000)
        return {"duty": bool(is_on_duty(u["id"])), "duty_since": duty_since(u["id"]), "duty_end": duty_end(u["id"]), "srv_t": now(), "orders": active_count(u["id"])}
    if p == "/api/courier/ping" and role == "courier" and m == "POST":
        t = now()
        lat, lng = fnum(d.get("lat"), -90, 90, 6), fnum(d.get("lng"), -180, 180, 6)
        acc = fnum(d.get("acc"), 0, 100000, 1)
        if lat is not None and lng is not None and not (21 <= lat <= 32 and 24 <= lng <= 37):
            lat = lng = None
        if lat is not None and lng is not None:
            _pl = db.one("select lat,lng,ts from courier_loc where uid=?", (u["id"],))
            if _pl and _pl["lat"] is not None and t - _pl["ts"] < 600:
                _dt = max(t - _pl["ts"], 1)
                if hav(_pl["lat"], _pl["lng"], lat, lng) / _dt * 3600 > 250:  # more than 250 km/h: fake or glitch
                    lat = lng = None
        if lat is not None and lng is not None:
            _an = STILL.get(u["id"])
            if _an is None or hav(_an[0], _an[1], lat, lng) > STILL_R_KM:
                STILL[u["id"]] = [lat, lng, t]
            db.q("update courier_loc set lat=?, lng=?, acc=?, ts=?, seen=? where uid=?", (lat, lng, acc, t, t, u["id"]))
            if db.last_count != 1:
                db.q("insert into courier_loc(uid,lat,lng,acc,ts,seen) values(?,?,?,?,?,?)", (u["id"], lat, lng, acc, t, t))
        else:
            db.q("update courier_loc set seen=? where uid=?", (t, u["id"]))
            if db.last_count != 1:
                db.q("insert into courier_loc(uid,seen) values(?,?)", (u["id"], t))
        notes = db.q("select id, order_id from courier_issues where courier_id=? and kind='released_offline' and notified=0", (u["id"],))
        for n in notes:
            db.q("update courier_issues set notified=1 where id=?", (n["id"],))
        return {"ok": True, "withdrawn": [n["order_id"] for n in notes]}
    if p == "/api/my/record" and role == "courier" and m == "GET":
        rows = db.q("select * from orders where courier_id=? and status='delivered' and delivered_at>=? order by delivered_at desc", (u["id"], day_start()))
        failed = db.one("select count(*) as n from orders where courier_id=? and status='failed' and picked_at>=?", (u["id"], day_start()))["n"]
        s = sum_orders(rows)
        return {"viol": viol_stats(u["id"]), "rating": courier_score(u["id"]), "delivered": s["count"], "cash": s["total"], "fees": s["fees"], "failed": failed,
                "orders": [{"id": o["id"], "total": o["total"], "fee": o["fee"], "at": o["delivered_at"]} for o in rows],
                "failed_orders": [{"id": o["id"], "total": o["total"], "at": o["picked_at"], "why": o.get("fail_reason") or ""} for o in db.q("select id,total,picked_at,fail_reason from orders where courier_id=? and status='failed' and picked_at>=? order by picked_at desc", (u["id"], day_start()))]}

    # ---------- restaurant
    if role == "restaurant":
        r = db.one("select * from restaurants where owner_id=?", (u["id"],))
        if not r:
            bad("لا يوجد مطعم", 404)
        if p == "/api/my/info" and m == "GET":
            return {"has_loc": r.get("lat") is not None and r.get("lng") is not None, "id": r["id"], "name": r["name"], "is_open": r["is_open"], "open_now": open_now(r), "fee": r["fee"], "hours_from": r["hours_from"], "hours_to": r["hours_to"], "promo": r.get("promo") or ""}
        if p == "/api/my/location" and m == "POST":
            lat, lng = fnum(d.get("lat"), -90, 90, 6), fnum(d.get("lng"), -180, 180, 6)
            if lat is None or lng is None:
                bad("الموقع غير صحيح")
            if not (21 <= lat <= 32 and 24 <= lng <= 37):
                bad("الموقع ده برة مصر، اتأكد من الموقع")
            db.q("update restaurants set lat=?, lng=? where id=?", (lat, lng, r["id"]))
            return {"ok": True}
        if p == "/api/my/menu" and m == "GET":
            return db.q("select id,name,price,avail,category,pv from items where rest_id=? order by category, id", (r["id"],))
        if p == "/api/my/toggle" and m == "POST":
            db.q("update restaurants set is_open=1-is_open where id=?", (r["id"],))
            return {"ok": True}
        if p == "/api/my/hours" and m == "POST":
            a, b = str(d.get("from", "")).strip(), str(d.get("to", "")).strip()
            if (a or b) and not (HHMM.match(a) and HHMM.match(b)):
                bad("اكتب الوقت بالشكل 09:00")
            db.q("update restaurants set hours_from=?, hours_to=? where id=?", (a, b, r["id"]))
            return {"ok": True}
        if p == "/api/my/promo" and m == "POST":
            db.q("update restaurants set promo=? where id=?", (clean_promo(d.get("text", "")), r["id"]))
            return {"ok": True}
        if p == "/api/my/item" and m == "POST":
            nm = str(d.get("name", "")).strip()[:80]
            pr = fnum(d.get("price"), 0.01, 100000)
            if not nm or pr is None:
                bad("اكتب الاسم والسعر")
            iid = db.insert("insert into items(rest_id,name,price,category) values(?,?,?,?)", (r["id"], nm, pr, str(d.get("category", "")).strip()[:40]))
            return {"id": iid}
        if p in ("/api/my/item_edit", "/api/my/item_toggle", "/api/my/item_delete", "/api/my/photo", "/api/my/photo_delete") and m == "POST":
            mine = db.one("select * from items where id=? and rest_id=?", (int(d.get("id", 0) or 0), r["id"]))
            if not mine:
                bad("الصنف مش موجود", 404)
            if p == "/api/my/item_edit":
                nm = str(d.get("name", "")).strip()[:80]
                pr = fnum(d.get("price"), 0.01, 100000)
                if not nm or pr is None:
                    bad("اكتب الاسم والسعر")
                db.q("update items set name=?, price=?, category=? where id=?", (nm, pr, str(d.get("category", "")).strip()[:40], mine["id"]))
            elif p == "/api/my/item_toggle":
                db.q("update items set avail=1-avail where id=?", (mine["id"],))
            elif p == "/api/my/item_delete":
                db.q("delete from photos where item_id=?", (mine["id"],))
                db.q("delete from items where id=?", (mine["id"],))
            elif p == "/api/my/photo":
                data = str(d.get("data", ""))
                pre = "data:image/jpeg;base64,"
                if not data.startswith(pre) or len(data) > 250000:
                    bad("الصورة غير مناسبة")
                try:
                    raw = base64.b64decode(data[len(pre):], validate=True)
                except Exception:
                    bad("الصورة غير مناسبة")
                if raw[:3] != b"\xff\xd8\xff":
                    bad("الصورة غير مناسبة")
                db.q("delete from photos where item_id=?", (mine["id"],))
                db.q("insert into photos(item_id,data) values(?,?)", (mine["id"], data[len(pre):]))
                db.q("update items set pv=? where id=?", (new_pv(mine.get("pv")), mine["id"]))
            else:
                db.q("delete from photos where item_id=?", (mine["id"],))
                db.q("update items set pv=0 where id=?", (mine["id"],))
            return {"ok": True}

    # ---------- admin
    if role == "admin":
        if p == "/api/admin/add_restaurant" and m == "POST":
            nm = str(d.get("name", "")).strip()[:60]
            fee = fnum(d.get("fee", 0), 0, 1000)
            if not nm or fee is None:
                bad("اكتب الاسم ورسوم التوصيل")
            code = new_code()
            uid = mk("restaurant", code, nm)
            cat = d.get("cat") if cat_ok(d.get("cat")) else "rest"
            db.q("insert into restaurants(owner_id,name,fee,cat) values(?,?,?,?)", (uid, nm, fee, cat))
            return {"code": code}
        if p == "/api/admin/rest_photo" and m == "POST":
            rid = int(d.get("id", 0) or 0)
            if not db.one("select 1 as x from restaurants where id=?", (rid,)):
                bad("المطعم غير موجود", 404)
            data = str(d.get("data", ""))
            pre = "data:image/jpeg;base64,"
            if not data.startswith(pre) or len(data) > 250000:
                bad("الصورة غير مناسبة")
            try:
                raw = base64.b64decode(data[len(pre):], validate=True)
            except Exception:
                bad("الصورة غير مناسبة")
            if raw[:3] != b"\xff\xd8\xff":
                bad("الصورة غير مناسبة")
            old = db.one("select pv from rest_photos where rest_id=?", (rid,))
            nv = new_pv(old["pv"] if old else 0)
            db.q("delete from rest_photos where rest_id=?", (rid,))
            db.q("insert into rest_photos(rest_id,data,pv) values(?,?,?)", (rid, data[len(pre):], nv))
            return {"ok": True}
        if p == "/api/admin/rest_photo_delete" and m == "POST":
            db.q("delete from rest_photos where rest_id=?", (int(d.get("id", 0) or 0),))
            return {"ok": True}
        if p == "/api/admin/add_courier" and m == "POST":
            nm = str(d.get("name", "")).strip()[:60]
            if not nm:
                bad("اكتب الاسم")
            ph = re.sub(r"[^0-9+]", "", str(d.get("phone", "")))[:20]
            if ph and len(phone_norm(ph)) < 10:
                bad("رقم التليفون غير صحيح")
            code = new_code()
            mk("courier", code, nm, ph)
            return {"code": code}
        if p == "/api/admin/courier_phone" and m == "POST":
            ph = re.sub(r"[^0-9+]", "", str(d.get("phone", "")))[:20]
            if ph and len(phone_norm(ph)) < 10:
                bad("رقم التليفون غير صحيح")
            db.q("update users set contact=? where id=? and role='courier'", (ph, int(d.get("id", 0) or 0)))
            return {"ok": True}
        if p == "/api/admin/violations" and m == "GET":
            return [{"id": r["id"], "courier_id": r["courier_id"], "name": r["name"], "kind": r["kind"], "label": VIOL_AR.get(r["kind"], r["kind"]), "order_id": r["order_id"], "ts": r["ts"], "text": r["text"]}
                    for r in db.q("select v.*, (select x.name from users x where x.id=v.courier_id) as name from violations v order by v.id desc limit 100")]
        if p == "/api/admin/courier_msg" and m == "POST":
            _cid = int(d.get("id", 0) or 0)
            _c = db.one("select id,name from users where id=? and role='courier' and active=1", (_cid,))
            if not _c:
                bad("الطيار مش موجود")
            _lk = "msg:%d" % _cid
            if now() - MSGT.get(_lk, 0) < 20:
                bad("استنى شوية قبل التذكير التاني")
            MSGT[_lk] = now()
            _tx = str(d.get("text", "") or "").strip()[:120].replace("|", " ") or "تذكير من الإدارة: افتح التطبيق وراجع أوردراتك"
            ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "adminmsg", u, note="%d|%s" % (_cid, _tx))
            return {"ok": True}
        if p == "/api/admin/reassign" and m == "POST":
            _oid, _cid = int(d.get("id", 0) or 0), int(d.get("courier_id", 0) or 0)
            _o = db.one("select * from orders where id=?", (_oid,))
            _c = db.one("select u.id,u.name from users u where u.id=? and u.role='courier' and u.active=1", (_cid,))
            if not _o or not _c:
                bad("الأوردر أو الطيار مش موجود")
            _isfree = _o["status"] in ("accepted", "ready") and not _o.get("courier_id")
            _isrest = _o["status"] == "picked" and _o.get("courier_id") and not _o.get("collected_at")
            if not (_isfree or _isrest):
                bad("التحويل متاح قبل استلام الطيار للأوردر بس")
            if _o.get("courier_id") == _cid:
                bad("الطيار ده هو اللي معاه الأوردر")
            _n = db.one("select count(*) as n from orders where status='picked' and courier_id=?", (_cid,))["n"]
            if _n >= MAXACT:
                bad("الطيار ده معاه %d أوردر شغالين" % MAXACT)
            if _isrest:
                db.q("update orders set courier_id=?, picked_at=? where id=? and status='picked' and courier_id=? and (collected_at is null or collected_at=0)", (_cid, now(), _oid, _o["courier_id"]))
            else:
                db.q("update orders set status='picked', courier_id=?, picked_at=? where id=? and status in ('accepted','ready') and courier_id is null", (_cid, now(), _oid))
            if db.last_count != 1:
                bad("إجراء غير مناسب")
            if _isrest:
                ev(_o, "released", u, note="تحويل من الأدمن لطيار تاني")
            ev(_o, "picked", SYSTEM, note="auto", cid_=_cid, cname_=_c["name"])
            VER[0] = int(time.time() * 1000)
            return {"ok": True}
        if p == "/api/admin/courier_perf" and m == "GET":
            _t = now()
            _d0 = day_start()
            _w0 = day_start(6)
            _res = {}
            for c in db.q("select id,name from users where role='courier' and active=1"):
                _res[c["id"]] = {"id": c["id"], "name": c["name"], "today": {"delivered": 0, "failed": 0, "cash": 0, "avg_min": None}, "week": {"delivered": 0, "avg_min": None, "failed": 0}, "late40": 0, "days": [0] * 7, "all_delivered": 0, "hand": 0}
            _tm, _wm = {}, {}
            for o in db.q("select courier_id,status,total,picked_at,collected_at,delivered_at from orders where courier_id is not null and ((status='delivered' and delivered_at>=?) or (status='failed' and picked_at>=?) or status='picked')", (_w0, _w0)):
                r = _res.get(o["courier_id"])
                if not r:
                    continue
                if o["status"] == "picked":
                    if o.get("collected_at"):
                        r["hand"] = round(r["hand"] + (o["total"] or 0), 2)
                    continue
                if o["status"] == "failed":
                    r["week"]["failed"] += 1
                    if o["picked_at"] >= _d0:
                        r["today"]["failed"] += 1
                    continue
                r["week"]["delivered"] += 1
                _di = 0 if o["delivered_at"] >= _d0 else min(6, int((_d0 - o["delivered_at"] + 86399) // 86400))
                r["days"][_di] += 1
                _dur = (o["delivered_at"] - o["collected_at"]) if o.get("collected_at") and o["delivered_at"] > o["collected_at"] else None
                if _dur is not None:
                    _wm.setdefault(o["courier_id"], []).append(_dur)
                    if _dur > HELD_S:
                        r["late40"] += 1
                if o["delivered_at"] >= _d0:
                    r["today"]["delivered"] += 1
                    r["today"]["cash"] = round(r["today"]["cash"] + (o["total"] or 0), 2)
                    if _dur is not None:
                        _tm.setdefault(o["courier_id"], []).append(_dur)
            for k, r in _res.items():
                if _tm.get(k):
                    r["today"]["avg_min"] = round(sum(_tm[k]) / len(_tm[k]) / 60, 1)
                if _wm.get(k):
                    r["week"]["avg_min"] = round(sum(_wm[k]) / len(_wm[k]) / 60, 1)
                r["all_delivered"] = (db.one("select count(*) as n from orders where courier_id=? and status='delivered'", (k,)) or {}).get("n") or 0
                r["score"] = courier_score(k)
                r["viol"] = viol_stats(k)
            return list(_res.values())
        if p == "/api/admin/couriers_live" and m == "GET":
            out = []
            act = {x["courier_id"]: x["n"] for x in db.q("select courier_id, count(*) as n from orders where status='picked' and courier_id is not null group by courier_id")}
            for c in db.q("select u.id,u.name,u.contact,l.lat,l.lng,l.ts,l.seen from users u left join courier_loc l on l.uid=u.id where u.role='courier' and u.active=1"):
                sh = courier_shift(c["id"])
                _t = now()
                _jobs = []
                for _o in db.q("select o.id,o.name,o.address,o.phone,o.lat as olat,o.lng as olng,r.lat as rlat,r.lng as rlng,o.status,o.picked_at,o.ready_at,o.collected_at,o.accepted_at,r.name as rest_name from orders o left join restaurants r on r.id=o.rest_id where o.status='picked' and o.courier_id=? order by o.id", (c["id"],)):
                    _co = bool(_o.get("collected_at"))
                    _jobs.append({"id": _o["id"], "rest": _o["rest_name"] or "", "cust": _o["name"] or "", "address": _o["address"] or "", "cphone": _o["phone"] or "",
                                  "stage": "to_cust" if _co else "to_rest", "since": (_o.get("collected_at") if _co else _o.get("picked_at")) or 0,
                                  "late": bool(_co and _t - _o["collected_at"] > HELD_S), "ready": bool(_o.get("ready_at")),
                                  "dist_km": (round(hav(c["lat"], c["lng"], (_o["olat"] if _co else _o["rlat"]), (_o["olng"] if _co else _o["rlng"])), 2)
                                             if c["lat"] is not None and c["ts"] and c["ts"] >= _t - FRESH_S and (_o["olat"] if _co else _o["rlat"]) is not None and (_o["olng"] if _co else _o["rlng"]) is not None else None)})
                _dn = db.one("select count(*) as n, max(delivered_at) as last, sum(total) as cash from orders where courier_id=? and status='delivered' and delivered_at>=?", (c["id"], day_start()))
                _hand = (db.one("select sum(total) as s from orders where courier_id=? and status='picked' and collected_at>0", (c["id"],)) or {}).get("s") or 0
                _tt = [x["d"] for x in db.q("select (delivered_at-collected_at) as d from orders where courier_id=? and status='delivered' and delivered_at>=? and collected_at>0 and delivered_at>collected_at", (c["id"], day_start()))]
                _an = STILL.get(c["id"])
                _sf = (_t - _an[2]) if (_an and c["seen"] and c["seen"] >= _t - FRESH_S) else 0
                _cs = max([j["since"] for j in _jobs if j["stage"] == "to_cust"] or [0])
                if _sf and _cs: _sf = min(_sf, max(0, _t - _cs))
                out.append({"viol": viol_stats(c["id"]), "score": courier_score(c["id"]), "cash_today": round((_dn or {}).get("cash") or 0, 2), "cash_hand": round(_hand, 2), "avg_min": (round(sum(_tt) / len(_tt) / 60, 1) if _tt else None),
                            "still_for": _sf, "still_alert": bool(_sf >= STILL_S and any(j["stage"] == "to_cust" for j in _jobs)), "jobs": _jobs, "delivered_today": (_dn or {}).get("n") or 0, "last_done": (_dn or {}).get("last") or 0, "id": c["id"], "name": c["name"], "phone": c["contact"] or "", "lat": c["lat"], "lng": c["lng"], "fix_at": c["ts"], "seen": c["seen"],
                            "online": bool(c["seen"] and c["seen"] >= now() - FRESH_S), "orders": act.get(c["id"], 0), "shift": sh,
                            "in_shift": in_shift(c["id"]), "duty": bool(is_on_duty(c["id"])), "duty_since": duty_since(c["id"]), "duty_end": duty_end(c["id"]), "outside": bool(is_on_duty(c["id"]) and courier_shift(c["id"]) != cur_shift()), "shift_label": SHIFTS[sh] if sh is not None else ""})
            return {"now": now(), "cur_shift": SHIFTS[cur_shift()], "couriers": out}
        if p == "/api/admin/courier/duty_close" and m == "POST":
            _cid = int(d.get("uid") or 0)
            if not db.one("select id from users where id=? and role='courier'", (_cid,)):
                bad("الطيار مش موجود")
            if duty_row(_cid):
                db.q("update duty set off_at=?, off_by='admin' where uid=?", (now(), _cid))
            else:
                db.q("insert into duty(uid,on_at,off_at,off_by) values(?,?,?,?)", (_cid, 0, now(), "admin"))
            VER[0] = int(time.time() * 1000)
            return {"ok": True, "duty": bool(is_on_duty(_cid)), "orders_kept": active_count(_cid)}
        if p == "/api/admin/users" and m == "GET":
            _rows = db.q("select u.id,u.phone as code,u.name,u.role,u.active,u.contact as cphone,r.id as rid,r.fee,r.featured,r.promo,r.cat,r.lat,r.lng,r.show_fee,(select count(*) from rest_photos p where p.rest_id=r.id) as hasp,(select seen from courier_loc cl where cl.uid=u.id) as seen from users u left join restaurants r on r.owner_id=u.id where u.role in ('restaurant','courier') order by u.id desc")
            for _r in _rows:
                if _r["role"] == "courier":
                    _sh = courier_shift(_r["id"])
                    _r["shift"] = _sh
                    _r["shift_label"] = SHIFTS[_sh] if _sh is not None else ""
                    _r["missed"] = bool(db.one("select 1 as x from courier_issues where kind='missed_shift' and courier_id=? and resolved_at=0", (_r["id"],)))
            return _rows
        if p == "/api/admin/customers" and m == "GET":
            _by = {}
            for _r in db.q("select u.id,u.name,u.contact as phone,u.created,(select count(*) from orders o where o.customer_id=u.id) as n from users u where u.role='customer' and u.contact<>'' order by u.id"):
                _k = phone_norm(_r["phone"])
                if len(_k) < 6:
                    continue
                _c = _by.get(_k)
                if not _c:
                    _by[_k] = {"name": _r["name"], "phone": _r["phone"], "since": _r["created"], "orders": _r["n"]}
                else:
                    _c["name"] = _r["name"]
                    _c["orders"] += _r["n"]
            return sorted(_by.values(), key=lambda x: -x["since"])
        if p == "/api/admin/courier_issues" and m == "GET":
            out = []
            for i in db.q("select * from courier_issues order by id desc limit 100"):
                try:
                    dd = json.loads(i["data"] or "{}")
                except Exception:
                    dd = {}
                cur = db.one("select status, courier_id from orders where id=?", (i["order_id"],))
                lc = db.one("select lat,lng,ts,seen from courier_loc where uid=?", (i["courier_id"],))
                out.append({"id": i["id"], "kind": i["kind"], "order_id": i["order_id"], "created": i["created"], "offline_since": i["offline_since"], "resolved_at": i["resolved_at"], "resolution": i["resolution"],
                            "courier": dd.get("courier", {}), "order": dd.get("order", {}), "extra": dd.get("extra", {}), "order_status_now": cur["status"] if cur else "", "courier_seen_now": lc["seen"] if lc else 0})
            return out
        if p == "/api/admin/user_toggle" and m == "POST":
            db.q("update users set active=1-active, token=? where id=? and role in ('restaurant','courier')", (secrets.token_hex(16), int(d.get("id", 0) or 0)))
            return {"ok": True}
        if p == "/api/admin/user_delete" and m == "POST":
            # permanent delete of a restaurant/courier account; the admin code is checked here, against the admin's own stored hash
            tn = time.time()
            fk = "del:%d" % u["id"]
            fl = [x for x in FAILS.get(fk, []) if tn - x < LOCK_WIN]
            if len(fl) >= LOCK_N and tn - fl[-1] < LOCK_S:
                FAILS[fk] = fl
                bad("محاولات كثيرة غير صحيحة. برجاء المحاولة بعد %d دقائق" % max(1, int((LOCK_S - (tn - fl[-1])) // 60) + 1), 429)
            if not u["pw"] or str(d.get("password", "")).strip() == "" or u["pw"] != h(str(d.get("password", "")).strip(), u["salt"]):
                fl.append(tn)
                FAILS[fk] = fl[-LOCK_N:]
                bad("الباسوورد غلط", 403)
            FAILS.pop(fk, None)
            tid = int(d.get("id", 0) or 0)
            tu = db.one("select id,role,name from users where id=? and role in ('restaurant','courier')", (tid,))
            if not tu:
                bad("الحساب غير موجود", 404)
            wipe = bool(d.get("orders"))
            OPEN = "('pay','new','accepted','ready','picked')"
            if tu["role"] == "restaurant":
                rr = db.one("select id from restaurants where owner_id=?", (tid,))
                rid = rr["id"] if rr else 0
                if rid and db.one("select 1 as x from orders where rest_id=? and status in " + OPEN, (rid,)):
                    bad("في أوردرات شغالة على المطعم ده. استنى لما تخلص أو اقفلها الأول", 409)
                if rid:
                    if wipe:
                        for o in db.q("select id from orders where rest_id=?", (rid,)):
                            for t in ("order_events", "order_offers", "courier_issues"):
                                db.q("delete from %s where order_id=?" % t, (o["id"],))
                        db.q("delete from orders where rest_id=?", (rid,))
                    db.q("delete from photos where item_id in (select id from items where rest_id=?)", (rid,))
                    db.q("delete from items where rest_id=?", (rid,))
                    db.q("delete from rest_photos where rest_id=?", (rid,))
                    db.q("delete from restaurants where id=?", (rid,))
            else:
                if db.one("select 1 as x from orders where courier_id=? and status in " + OPEN, (tid,)):
                    bad("الطيار معاه أوردر شغال دلوقتي. استنى لما يخلص", 409)
                db.q("delete from order_offers where courier_id=?", (tid,))
                db.q("delete from courier_loc where uid=?", (tid,))
            db.q("delete from users where id=? and role in ('restaurant','courier')", (tid,))
            return {"ok": True}
        if p == "/api/admin/loc_parse" and m == "POST":
            _la, _ln = parse_loc(d.get("text"))
            return {"lat": _la, "lng": _ln}
        if p == "/api/admin/restaurant_set" and m == "POST":
            fee = fnum(d.get("fee"), 0, 1000)
            if fee is None:
                bad("رسوم غير صحيحة")
            db.q("update restaurants set fee=?, featured=? where id=?", (fee, 1 if d.get("featured") else 0, int(d.get("id", 0) or 0)))
            if cat_ok(d.get("cat")):
                db.q("update restaurants set cat=? where id=?", (d["cat"], int(d.get("id", 0) or 0)))
            if "show_fee" in d:
                db.q("update restaurants set show_fee=? where id=?", (1 if d.get("show_fee") else 0, int(d.get("id", 0) or 0)))
            if "loc" in d:
                _l = str(d.get("loc") or "").strip()
                if _l == "":
                    db.q("update restaurants set lat=null, lng=null where id=?", (int(d.get("id", 0) or 0),))
                else:
                    _la, _ln = parse_loc(_l)
                    db.q("update restaurants set lat=?, lng=? where id=?", (_la, _ln, int(d.get("id", 0) or 0)))
            return {"ok": True}
        if p == "/api/admin/settings" and m == "POST":
            for k, mx in (("banner", 200), ("welcome", 300), ("contact_phone", 20), ("pay_on", 1), ("pay_vf", 20), ("pay_ip", 60), ("pay_link", 200), ("pay_name", 60)):
                if k in d:
                    db.q("update settings set v=? where k=?", (str(d[k]).strip()[:mx], k))
            return {"ok": True}
        if p == "/api/admin/sections" and m == "GET":
            return db.q("select s.id, s.name, s.hidden, s.pv, (select count(*) from restaurants r where r.cat = 's' || cast(s.id as text)) as shops from sections s order by s.sort, s.id")
        if p == "/api/admin/section_add" and m == "POST":
            nm = re.sub(r"[\x00-\x1f\x7f<>]", " ", str(d.get("name", ""))).strip()[:30]
            if not nm:
                bad("اكتب اسم القسم")
            data = str(d.get("data", ""))
            pre = "data:image/jpeg;base64,"
            if not data.startswith(pre) or len(data) > 200000:
                bad("الصورة غير مناسبة")
            try:
                raw = base64.b64decode(data[len(pre):], validate=True)
            except Exception:
                bad("الصورة غير مناسبة")
            if raw[:3] != b"\xff\xd8\xff":
                bad("الصورة غير مناسبة")
            if db.one("select count(*) as c from sections")["c"] >= 12:
                bad("وصلت للحد الأقصى: 12 قسم")
            sid = db.insert("insert into sections(name,hidden,sort,pv,data) values(?,0,0,?,?)", (nm, new_pv(0), data[len(pre):]))
            return {"ok": True, "key": "s%d" % sid}
        if p == "/api/admin/section_hide" and m == "POST":
            db.q("update sections set hidden=? where id=?", (1 if d.get("hidden") else 0, int(d.get("id", 0) or 0)))
            return {"ok": True}
        if p == "/api/admin/section_delete" and m == "POST":
            sid = int(d.get("id", 0) or 0)
            if db.one("select 1 as x from restaurants where cat=?", ("s%d" % sid,)):
                bad("في شركاء جوه القسم ده. انقلهم لقسم تاني الأول، أو اخفي القسم بدل المسح")
            db.q("delete from sections where id=?", (sid,))
            return {"ok": True}
        if p == "/api/admin/ads" and m == "GET":
            return db.q("select a.id, a.rest_id, a.hidden, a.pv, r.name as rest_name from ads a left join restaurants r on r.id=a.rest_id order by a.sort, a.id")
        if p == "/api/admin/ad_add" and m == "POST":
            rid = int(d.get("rest_id", 0) or 0)
            if rid and not db.one("select 1 as x from restaurants where id=?", (rid,)):
                bad("المطعم غير موجود", 404)
            data = str(d.get("data", ""))
            pre = "data:image/jpeg;base64,"
            if not data.startswith(pre) or len(data) > 450000:
                bad("الصورة غير مناسبة")
            try:
                raw = base64.b64decode(data[len(pre):], validate=True)
            except Exception:
                bad("الصورة غير مناسبة")
            if raw[:3] != b"\xff\xd8\xff":
                bad("الصورة غير مناسبة")
            if db.one("select count(*) as c from ads")["c"] >= 20:
                bad("وصلت للحد الأقصى: 20 إعلان")
            db.insert("insert into ads(data,rest_id,hidden,sort,pv) values(?,?,0,0,?)", (data[len(pre):], rid, new_pv(0)))
            return {"ok": True}
        if p == "/api/admin/ad_hide" and m == "POST":
            db.q("update ads set hidden=? where id=?", (1 if d.get("hidden") else 0, int(d.get("id", 0) or 0)))
            return {"ok": True}
        if p == "/api/admin/ad_delete" and m == "POST":
            db.q("delete from ads where id=?", (int(d.get("id", 0) or 0),))
            return {"ok": True}
        if p == "/api/admin/pay_img" and m == "GET":
            r = db.one("select pay_img from orders where id=?", (int((qs.get("id") or ["0"])[0] or 0),))
            return {"img": (r["pay_img"] if r else "") or ""}
        if p == "/api/admin/discounts" and m == "GET":
            return db.q("select * from discounts order by id desc")
        if p == "/api/admin/discount_add" and m == "POST":
            code = re.sub(r"[^A-Z0-9\u0600-\u06FF]", "", str(d.get("code", "")).strip().upper())[:20]
            amt = fnum(d.get("amount"), 1, 10000)
            by = d.get("borne_by")
            mu = int(d.get("max_uses", 0) or 0)
            if not code or amt is None or by not in ("owner", "restaurant") or mu < 0:
                bad("بيانات الكود ناقصة")
            if db.one("select 1 as x from discounts where code=?", (code,)):
                bad("الكود موجود قبل كده")
            db.q("insert into discounts(code,amount,borne_by,max_uses,created) values(?,?,?,?,?)", (code, amt, by, mu, now()))
            return {"ok": True}
        if p == "/api/admin/discount_toggle" and m == "POST":
            db.q("update discounts set active=1-active where id=?", (int(d.get("id", 0) or 0),))
            return {"ok": True}
        if p == "/api/admin/report" and m == "GET":
            def win(since):
                return db.q("select * from orders where status='delivered' and delivered_at>=?", (since,))
            td, wk, al = win(day_start()), win(day_start(6)), win(0)
            today_orders = db.q("select status from orders where created>=?", (day_start(),))
            bystatus = {}
            for o in today_orders:
                bystatus[o["status"]] = bystatus.get(o["status"], 0) + 1
            per_r = []
            for r in db.q("select id,name from restaurants"):
                rs = [o for o in td if o["rest_id"] == r["id"]]
                per_r.append({"name": r["name"], "delivered": len(rs), "subtotal": round(sum(o["subtotal"] for o in rs), 2)})
            per_c = []
            for c in db.q("select id,name from users where role='courier'"):
                cs = [o for o in td if o["courier_id"] == c["id"]]
                fl = db.one("select count(*) as n from orders where courier_id=? and status='failed' and picked_at>=?", (c["id"], day_start()))["n"]
                per_c.append({"name": c["name"], "delivered": len(cs), "failed": fl, "cash": round(sum(o["total"] for o in cs), 2)})
            return {"today": sum_orders(td), "week": sum_orders(wk), "all": sum_orders(al), "status_today": bystatus, "restaurants": per_r, "couriers": per_c}
        if p == "/api/admin/backup_link" and m == "GET":
            t = secrets.token_hex(16)
            BACKUP_TOKENS[t] = time.time() + 120
            return {"url": "/api/backup/" + t}
    bad("غير موجود", 404)


def backup_data():
    out = {"exported_at": now()}
    for t in ("users", "restaurants", "items", "orders", "discounts", "settings", "photos", "rest_photos", "ads", "sections"):
        rows = db.q("select * from " + t)
        if t == "users":
            for r in rows:
                r.pop("token", None)
                r.pop("pw", None)
                r.pop("salt", None)
        out[t] = rows
    return out


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        try:
            self.wfile.write(b)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def empty(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def events(self, qs):
        usr = ev_user(self.headers.get("X-Token", ""))
        if not usr:
            return self.send_json(401, {"error": "سجّل دخول"})
        try:
            since = int((qs.get("since") or ["-1"])[0])
            wait = max(0, min(25, int((qs.get("wait") or ["0"])[0])))
        except Exception:
            return self.send_json(400, {"error": "طلب غير صحيح"})
        if not EVINIT[0]:
            with lock:
                try:
                    EVSEQ[0] = max(EVSEQ[0], db.one("select coalesce(max(id),0) as n from order_events")["n"])
                    EVINIT[0] = True
                except Exception:
                    db.rollback()
                    db.reset()
        if since < 0:
            return self.send_json(200, {"events": [], "last": EVSEQ[0]})
        end = time.time() + wait
        out = []
        while True:
            with EVC:
                new = [e for e in EVRING if e["id"] > since]
                if not new and wait > 0 and end - time.time() > 0:
                    EVC.wait(end - time.time())
                    new = [e for e in EVRING if e["id"] > since]
            if new:
                since = new[-1]["id"]
                for e in new:
                    r = ev_for(usr["role"], usr, e)
                    if r:
                        out.append(r)
            if out or time.time() >= end:
                break
        return self.send_json(200, {"events": out, "last": since})

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p == "/api/ver":
            return self.send_json(200, {"v": VER[0], "b": BUILD_ID})
        if p == "/api/events":
            return self.events(parse_qs(u.query))
        if p.startswith("/api/"):
            return self.api("GET", p, parse_qs(u.query))
        msc = re.match(r"^/secpic/(\d+)$", p)
        if msc:
            r = None
            with lock:
                try:
                    r = db.one("select data from sections where id=?", (int(msc.group(1)),))
                    db.commit()
                except Exception:
                    db.rollback()
                    db.reset()
            if not r:
                return self.empty(404)
            b = base64.b64decode(r["data"])
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        ma = re.match(r"^/adpic/(\d+)$", p)
        if ma:
            r = None
            with lock:
                try:
                    r = db.one("select data from ads where id=?", (int(ma.group(1)),))
                    db.commit()
                except Exception:
                    db.rollback()
                    db.reset()
            if not r:
                return self.empty(404)
            b = base64.b64decode(r["data"])
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        mr = re.match(r"^/rpic/(\d+)$", p)
        if mr:
            r = None
            with lock:
                try:
                    r = db.one("select data from rest_photos where rest_id=?", (int(mr.group(1)),))
                    db.commit()
                except Exception:
                    db.rollback()
                    db.reset()
            if not r:
                return self.empty(404)
            b = base64.b64decode(r["data"])
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        mm = re.match(r"^/photo/(\d+)$", p)
        if mm:
            r = None
            with lock:
                try:
                    r = db.one("select data from photos where item_id=?", (int(mm.group(1)),))
                    db.commit()
                except Exception:
                    db.rollback()
                    db.reset()
            if not r:
                return self.empty(404)
            b = base64.b64decode(r["data"])
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        if p == "/favicon.ico":
            return self.empty(204)
        if p == "/":
            p = "/index.html"
        if p in ("/customer", "/restaurant", "/courier", "/admin"):
            p += ".html"
        f = os.path.normpath(os.path.join(HERE, p.lstrip("/")))
        if not f.startswith(HERE) or not f.endswith((".html", ".js", ".png", ".mp3")) or not os.path.isfile(f):
            return self.empty(404)
        b = open(f, "rb").read()
        etag = '"' + hashlib.md5(b).hexdigest()[:16] + '"'
        if (self.headers.get("If-None-Match") or "").replace("W/", "", 1) == etag.replace("W/", "", 1):
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", (mimetypes.guess_type(f)[0] or "text/plain") + ("; charset=utf-8" if not f.endswith((".png", ".mp3")) else ""))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("ETag", etag)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_HEAD(self):
        w = self.wfile

        class _HeadOnly:
            n = 0

            def write(self, b):
                _HeadOnly.n += 1
                if _HeadOnly.n == 1:
                    w.write(b)
                return len(b)

            def flush(self):
                w.flush()
        self.wfile = _HeadOnly()
        try:
            self.do_GET()
        finally:
            self.wfile = w

    def do_POST(self):
        u = urlparse(self.path)
        self.api("POST", u.path, parse_qs(u.query))

    def api(self, m, p, qs):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 400000:
                return self.send_json(413, {"error": "الحجم كبير"})
            raw = self.rfile.read(n) if n else b""
            d = json.loads(raw or b"{}") if m == "POST" else {}
            if not isinstance(d, dict):
                return self.send_json(400, {"error": "طلب غير صحيح"})
        except Exception:
            return self.send_json(400, {"error": "طلب غير صحيح"})
        tok = self.headers.get("X-Token", "")
        TL.ip = client_ip(self)
        if p == "/api/route" and m == "POST":
            usr = ev_user(tok)
            if not usr or usr.get("role") not in ("courier", "admin"):
                return self.send_json(401, {"error": "سجّل دخول"})
            try:
                a = [float(d["from"][0]), float(d["from"][1])]
                b = [float(d["to"][0]), float(d["to"][1])]
                if not all(21 <= q[0] <= 32 and 24 <= q[1] <= 37 for q in (a, b)):
                    raise ValueError
            except Exception:
                return self.send_json(400, {"error": "إحداثيات غير صحيحة"})
            return self.send_json(200, nav_route(a, b))
        for attempt in (0, 1):
            with lock:
                try:
                    r = route(m, p, d, qs, tok)
                    if isinstance(r, tuple) and r[0] == "BACKUP":
                        data = backup_data()
                        db.commit()
                        b = json.dumps(data, ensure_ascii=False).encode()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json; charset=utf-8")
                        self.send_header("Content-Disposition", 'attachment; filename="3mak-backup-%s.json"' % cairo_now().strftime("%Y%m%d"))
                        self.send_header("Content-Length", str(len(b)))
                        self.end_headers()
                        self.wfile.write(b)
                        return
                    db.commit()
                    if m == "POST" and p not in ("/api/login", "/api/guest", "/api/discount_check", "/api/courier/ping"):
                        VER[0] = int(time.time() * 1000)
                    return self.send_json(200, r)
                except Err as e:
                    db.rollback()
                    return self.send_json(e.code, {"error": e.msg})
                except (ValueError, TypeError, KeyError):
                    db.rollback()
                    traceback.print_exc()
                    return self.send_json(400, {"error": "بيانات غير صحيحة"})
                except Exception:
                    db.rollback()
                    traceback.print_exc()
                    db.reset()
                    if attempt == 1:
                        return self.send_json(500, {"error": "خطأ مؤقت، جرّب تاني"})


if __name__ == "__main__":
    for i in range(6):
        try:
            init()
            break
        except Exception:
            traceback.print_exc()
            db.reset()
            time.sleep(3)
    port = int(os.environ.get("PORT", "8000"))
    print("serving", port, "pg" if PG else "sqlite", flush=True)
    threading.Thread(target=guard_loop, daemon=True).start()
    class _S(ThreadingHTTPServer):
        request_queue_size = 512  # default 5 drops bursts of connections (1s retry delay)
        daemon_threads = True
    _S(("0.0.0.0", port), H).serve_forever()
