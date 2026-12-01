import math, queue, contextlib, os, re, json, sqlite3, hashlib, secrets, time, threading, mimetypes, base64, ssl, traceback
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote
from datetime import datetime, timedelta, timezone

# ---- 3mak menu import (free, stdlib only) ----
# Fetches a public web page / PDF from a QR link and returns draft menu items. Nothing is saved here.
import socket, ipaddress, http.client, ssl, zlib, json, re, base64, html as _html, time, threading
from html.parser import HTMLParser
from urllib.parse import urlparse, urljoin

MI_LAST = {}
MI_SEM = threading.BoundedSemaphore(3)
MI_MAX_BYTES = 2 * 1024 * 1024
MI_MAX_ITEMS = 150
MI_IMG_MAX = 200 * 1024
MI_IMG_TOTAL = 3 * 1024 * 1024
MI_IMG_COUNT = 30


class MIErr(Exception):
    def __init__(self, code, msg):
        self.code, self.msg = code, msg


def mi_check_url(url):
    """http/https only, normal ports only, host must resolve ONLY to public addresses. Returns (scheme, host, port, path, ip)."""
    u = str(url or "").strip()
    if len(u) > 1000 or any(c in u for c in "\r\n\t "):
        raise MIErr("bad_url", "اللينك غير صالح")
    p = urlparse(u)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise MIErr("bad_url", "اللينك لازم يبدأ بـ http أو https")
    if p.username or p.password:
        raise MIErr("bad_url", "اللينك غير صالح")
    host = p.hostname.strip(".").lower()
    try:
        port = p.port or (443 if p.scheme == "https" else 80)
    except ValueError:
        raise MIErr("bad_url", "اللينك غير صالح")
    if port not in (80, 443, 8080, 8443):
        raise MIErr("bad_url", "اللينك غير مسموح")
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost", ".lan", ".home")):
        raise MIErr("blocked", "اللينك غير مسموح")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except Exception:
        raise MIErr("dns", "مقدرتش أفتح اللينك ده")
    ips = []
    for inf in infos:
        ip = ipaddress.ip_address(inf[4][0].split("%")[0])
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast:
            raise MIErr("blocked", "اللينك غير مسموح")
        ips.append(str(ip))
    if not ips:
        raise MIErr("dns", "مقدرتش أفتح اللينك ده")
    path = p.path or "/"
    if p.query:
        path += "?" + p.query
    return p.scheme, host, port, path, ips[0]


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, ip, port, timeout):
        super().__init__(ip, port, timeout=timeout, context=ssl.create_default_context())
        self._sni = host

    def connect(self):
        sock = socket.create_connection((self.host, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self._sni)


def mi_fetch(url, max_bytes=MI_MAX_BYTES, timeout=7, deadline=None):
    """GET with manual redirects; every hop is re-validated; connects to the validated IP (no DNS rebinding)."""
    cur = url
    for hop in range(5):
        if deadline and time.time() > deadline:
            raise MIErr("timeout", "اللينك اتأخر")
        scheme, host, port, path, ip = mi_check_url(cur)
        try:
            if scheme == "https":
                c = _PinnedHTTPS(host, ip, port, timeout)
            else:
                c = http.client.HTTPConnection(ip, port, timeout=timeout)
            hdr = {"Host": host if port in (80, 443) else "%s:%d" % (host, port),
                   "User-Agent": "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36",
                   "Accept": "text/html,application/xhtml+xml,application/json,application/pdf,image/*;q=0.8,*/*;q=0.5",
                   "Accept-Language": "ar,en;q=0.8", "Accept-Encoding": "identity", "Connection": "close"}
            c.request("GET", path, headers=hdr)
            r = c.getresponse()
            if r.status in (301, 302, 303, 307, 308):
                loc = r.getheader("Location") or ""
                c.close()
                if not loc:
                    raise MIErr("fail", "مقدرتش أفتح اللينك ده")
                cur = urljoin(cur, loc)
                continue
            if r.status >= 400:
                c.close()
                raise MIErr("http_%d" % r.status, "مقدرتش أفتح اللينك ده")
            body = b""
            while len(body) <= max_bytes:
                ch = r.read(65536)
                if not ch:
                    break
                body += ch
                if deadline and time.time() > deadline:
                    break
            ctype = (r.getheader("Content-Type") or "").lower()
            c.close()
            return {"url": cur, "status": r.status, "ctype": ctype, "body": body[:max_bytes], "truncated": len(body) > max_bytes}
        except MIErr:
            raise
        except Exception:
            raise MIErr("fail", "مقدرتش أفتح اللينك ده")
    raise MIErr("fail", "اللينك بيحوّل كتير")


_AR = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").translate(_AR)).strip()


def _price(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        x = float(v)
    else:
        m = re.search(r"\d+(?:[.,]\d{1,2})?", _norm(str(v)).replace(",", "."))
        if not m:
            return None
        x = float(m.group(0))
    x = int(round(x))
    return x if 1 <= x <= 100000 else None


def _clean_name(s):
    s = _html.unescape(_norm(s))
    s = re.sub(r"^[\-\u2013\u2022\*\.\d]+[\)\.\-]?\s+(?=\D)", "", s) if re.match(r"^[\-\u2013\u2022\*]\s", s) else s
    return s.strip(" -\u2013:|\u2022.،,")[:80]


# ---------- JSON-LD / schema.org ----------
def _walk(node, section, out, depth=0):
    if depth > 12:
        return
    if isinstance(node, list):
        for x in node:
            _walk(x, section, out, depth + 1)
        return
    if not isinstance(node, dict):
        return
    t = node.get("@type")
    ts = [t] if isinstance(t, str) else (t if isinstance(t, list) else [])
    ts = [str(x).split("/")[-1] for x in ts]
    sec = section
    if "MenuSection" in ts and node.get("name"):
        sec = str(node.get("name"))[:40]
    is_item = "MenuItem" in ts or (("Product" in ts or "FoodEstablishmentItem" in ts) and node.get("offers"))
    if is_item and node.get("name"):
        off = node.get("offers")
        if isinstance(off, list):
            off = off[0] if off else None
        pr = None
        if isinstance(off, dict):
            pr = _price(off.get("price") if off.get("price") is not None else off.get("lowPrice"))
            if pr is None:
                sp = off.get("priceSpecification")
                if isinstance(sp, list):
                    sp = sp[0] if sp else None
                if isinstance(sp, dict):
                    pr = _price(sp.get("price") if sp.get("price") is not None else sp.get("minPrice"))
        if pr is None and node.get("price") is not None:
            pr = _price(node.get("price"))
        img = node.get("image")
        if isinstance(img, list):
            img = img[0] if img else None
        if isinstance(img, dict):
            img = img.get("url")
        out.append({"name": _clean_name(str(node.get("name"))), "price": pr, "image": img if isinstance(img, str) else "", "category": sec or ""})
    for k, v in node.items():
        if k in ("offers", "image"):
            continue
        if isinstance(v, (dict, list)):
            _walk(v, sec, out, depth + 1)


def mi_jsonld(doc):
    out = []
    for m in re.finditer(r"<script[^>]+type=[\"']?application/ld\+json[\"']?[^>]*>(.*?)</script>", doc, re.S | re.I):
        try:
            _walk(json.loads(_html.unescape(m.group(1)) if "&quot;" in m.group(1) else m.group(1)), "", out)
        except Exception:
            continue
    return out


# ---------- microdata (itemtype MenuItem) ----------
class _MD(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items, self.cur, self.stack, self.prop = [], None, [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        it = a.get("itemtype") or ""
        self.stack.append((tag, self.cur is not None and it.endswith("MenuItem")))
        if it.endswith("MenuItem"):
            self.cur = {"name": "", "price": None, "image": "", "category": "", "_d": len(self.stack)}
            self.items.append(self.cur)
        if self.cur is not None:
            ip = a.get("itemprop")
            if ip == "image":
                self.cur["image"] = a.get("src") or a.get("content") or self.cur["image"]
            if ip in ("price", "name") and a.get("content"):
                if ip == "price":
                    self.cur["price"] = _price(a["content"])
                else:
                    self.cur["name"] = a["content"]
            elif ip in ("price", "name"):
                self.prop = ip

    def handle_data(self, d):
        if self.cur is not None and self.prop:
            if self.prop == "name" and not self.cur["name"]:
                self.cur["name"] = d
            elif self.prop == "price" and self.cur["price"] is None:
                self.cur["price"] = _price(d)

    def handle_endtag(self, tag):
        self.prop = None
        if self.stack:
            self.stack.pop()
        if self.cur is not None and len(self.stack) < self.cur["_d"]:
            self.cur = None


# ---------- visible text blocks ----------
class _Blocks(HTMLParser):
    BLOCK = {"li", "tr", "p", "div", "h1", "h2", "h3", "h4", "h5", "dt", "dd", "section", "article", "br", "td", "th", "span", "ul", "ol", "table", "tbody"}
    LINE = {"li", "tr", "p", "div", "h1", "h2", "h3", "h4", "h5", "dt", "dd", "section", "article", "br", "ul", "ol", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.buf, self.skip, self.chars, self.heads, self.imgs = [], [], 0, 0, [], []
        self.scripts = 0
        self.intr = False
        self.cells = []
        self.lastimg = ""

    def flush(self):
        t = _norm(" ".join(self.buf))
        self.buf = []
        if t:
            self.lines.append(("tr" if self.intr else "x", t, self.lastimg))
            self.lastimg = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "noscript", "svg", "head"):
            self.skip += 1
            if tag == "script":
                self.scripts += 1
            return
        if tag == "img" and not self.skip:
            src = a.get("data-src") or a.get("src") or ""
            if src and not src.startswith("data:"):
                self.lastimg = src
        if tag in ("td", "th"):
            self.buf.append(" | ")
        if tag == "tr":
            self.flush()
            self.intr = True
        elif tag in self.LINE:
            self.flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg", "head"):
            self.skip = max(0, self.skip - 1)
            return
        if tag == "tr":
            self.flush()
            self.intr = False
        elif tag in self.LINE:
            self.flush()
        if tag in ("h1", "h2", "h3", "h4") and self.lines:
            pass

    def handle_data(self, d):
        if self.skip:
            return
        self.chars += len(d.strip())
        self.buf.append(d)


_CUR = r"(?:ج\.?م?\.?|جنيه(?:ا?ً?)?|EGP|LE|L\.E\.?|£|le|egp|pounds?)"
_NUM = r"\d{1,4}(?:[.,]\d{1,2})?"
_RE_END = re.compile(r"^(?P<n>.{2,90}?)[\s\.\-\u2013:|\u2026_·•،,]*(?P<p>" + _NUM + r")\s*(?P<c>" + _CUR + r")?\s*$", re.I)
_RE_START = re.compile(r"^(?P<p>" + _NUM + r")\s*(?P<c>" + _CUR + r")\s*[\-\u2013:|]*\s*(?P<n>.{2,90})$", re.I)
_RE_CURFIRST = re.compile(r"^(?P<n>.{2,90}?)[\s\.\-\u2013:|]*(?P<c>" + _CUR + r")\s*(?P<p>" + _NUM + r")\s*$", re.I)


_RE_PONLY = re.compile(r"^(?:" + _CUR + r")\s*(?P<p>" + _NUM + r")$|^(?P<p2>" + _NUM + r")\s*(?:" + _CUR + r")$", re.I)


def mi_lines(lines, bare=False):
    """lines: list of (kind, text, img). Returns items parsed from plain text lines."""
    out, cat, prev = [], "", []
    for kind, t, img in lines:
        t = _norm(t).strip(" |")
        if len(t) < 1 or len(t) > 140:
            continue
        po = _RE_PONLY.match(t)
        if bare and not po and re.match(r"^" + _NUM + r"$", _norm(t)) and prev and 5 <= (_price(t) or 0) <= 5000 and len(prev[-1][1]) >= 4:
            po = re.match(r"^(?P<p>" + _NUM + r")$", _norm(t))
            po = type("P", (), {"group": lambda self, k, _m=po: _m.group("p") if k == "p" else None})()
            prev = prev[-1:]
        if po and prev:
            pr = _price((po.group("p") or po.group("p2")))
            cand = prev[-2:]
            withimg = [c for c in prev[-3:] if c[2]]
            pick = withimg[-1] if withimg else (min(cand, key=lambda c: len(c[1])) if cand else None)
            if pick and pr is not None and re.search(r"[A-Za-z\u0600-\u06FF]{2}", pick[1]) and len(pick[1]) <= 80:
                out.append({"name": _clean_name(pick[1]), "price": pr, "image": pick[2] or "", "category": cat})
            prev = []
            continue
        if len(t) < 3:
            continue
        if not (_RE_CURFIRST.match(t) or _RE_START.match(t) or _RE_END.match(t)):
            prev.append((kind, t, img, cat))
            prev = prev[-4:]
        m = _RE_CURFIRST.match(t) or _RE_START.match(t) or _RE_END.match(t)
        if not m:
            # short text with no price might be a section title
            if len(t) <= 30 and not re.search(r"\d|@|http|©|\|", t) and not re.search(r"[.!؟?]$", t):
                cat = t
            continue
        d = m.groupdict()
        has_cur = bool(d.get("c"))
        nm = _clean_name(d["n"].replace("|", " "))
        # a '|' separated table row or list line: price may lack a currency word, plain prose may not
        if not has_cur and not (kind == "tr" or "|" in t):
            if not re.search(r"[\-\u2013:.\u2026]\s*\d{1,4}$", t):
                continue
        if not re.search(r"[A-Za-z\u0600-\u06FF]{2}", nm) or re.search(r"^\d+$", nm):
            continue
        if re.match(r"^(?:" + _CUR + r")\s*[\d.,]+$", nm, re.I) or re.match(r"^[\d.,]+\s*(?:" + _CUR + r")$", nm, re.I):
            continue  # a bare price/currency line is not a dish name
        if re.search(r"(tel|phone|هاتف|تليفون|موبايل|واتس|whats|call|اتصل|رقم|عنوان|address|©|copyright|ساعات|دقيقة|min)", nm, re.I):
            continue
        pr = _price(d["p"])
        if pr is None or (not has_cur and pr < 5):
            continue
        out.append({"name": nm, "price": pr, "image": img or "", "category": cat})
    return out


def mi_html(doc):
    """Every source is read and merged: a page can keep part of the menu in schema.org, part in
    microdata and part as plain lines (an extras / drinks / offers block), so a source that found
    something must not stop the others from adding the rest. _fin() drops the repeats."""
    blocks = _Blocks()
    try:
        blocks.feed(doc)
        blocks.flush()
    except Exception:
        pass
    p = _MD()
    try:
        p.feed(doc)
    except Exception:
        pass
    md = [{k: v for k, v in i.items() if k != "_d"} for i in p.items if i.get("name")]
    jl = mi_jsonld(doc)
    txt = mi_lines(blocks.lines)
    items, srcs = [], set()
    for part, name in ((jl, "schema"), (md, "schema"), (txt, "text")):
        if any(i.get("price") for i in part):
            srcs.add(name)
        items.extend(part)
    src = "schema" if "schema" in srcs else ("text" if "text" in srcs else "")
    info = {"chars": blocks.chars, "scripts": blocks.scripts}
    return items, src, info


# ---------- PDF (text PDFs only; scanned PDFs are reported, not OCR'd) ----------
def _pdf_streams(b):
    for m in re.finditer(rb"<<(?:(?!>>\s*stream).)*?>>\s*stream\r?\n", b, re.S):
        s = m.end()
        e = b.find(b"endstream", s)
        if e < 0:
            continue
        d = b[s:e]
        hd = m.group(0)
        if b"FlateDecode" in hd:
            try:
                d = zlib.decompress(d.rstrip(b"\r\n"))
            except Exception:
                try:
                    d = zlib.decompressobj().decompress(d)
                except Exception:
                    continue
        yield hd, d


def _cmap(d):
    mp = {}
    t = d.decode("latin-1", "ignore")
    for blk in re.findall(r"beginbfchar(.*?)endbfchar", t, re.S):
        for a, b in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk):
            try:
                mp[int(a, 16)] = bytes.fromhex(b).decode("utf-16-be", "ignore")
            except Exception:
                pass
    for blk in re.findall(r"beginbfrange(.*?)endbfrange", t, re.S):
        for a, b, c in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk):
            try:
                lo, hi, st = int(a, 16), int(b, 16), int(c, 16)
                for k in range(lo, min(hi, lo + 4096) + 1):
                    mp[k] = chr(st + k - lo)
            except Exception:
                pass
    return mp


def mi_pdf_text(b):
    """Very small PDF text extractor: Flate streams, Tj/TJ, hex strings with ToUnicode maps. Returns text lines."""
    maps = []
    contents = []
    for hd, d in _pdf_streams(b):
        if b"begincmap" in d:
            mp = _cmap(d)
            if mp:
                maps.append(mp)
        elif b"BT" in d and (b"Tj" in d or b"TJ" in d):
            contents.append(d)
    allmap = {}
    for mp in maps:
        for k, v in mp.items():
            allmap.setdefault(k, v)
    lines = []
    for d in contents:
        t = d.decode("latin-1")
        cur = []
        for m in re.finditer(r"\[(.*?)\]\s*TJ|(\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>)\s*Tj|(T\*|Td|TD|Tm|ET)|('|\")", t, re.S):
            if m.group(3) or m.group(4):
                if cur:
                    lines.append("".join(cur))
                    cur = []
                continue
            seg = m.group(1) if m.group(1) is not None else m.group(2)
            for s in re.finditer(r"\(((?:\\.|[^\\)])*)\)|<([0-9A-Fa-f\s]*)>|(-?\d+(?:\.\d+)?)", seg, re.S):
                if s.group(1) is not None:
                    raw = s.group(1)
                    raw = re.sub(r"\\([nrtbf()\\])", lambda x: {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f"}.get(x.group(1), x.group(1)), raw)
                    raw = re.sub(r"\\([0-7]{1,3})", lambda x: chr(int(x.group(1), 8)), raw)
                    if allmap:
                        cur.append("".join(allmap.get(ord(ch), "") if ord(ch) in allmap else ch for ch in raw))
                    else:
                        cur.append(raw)
                elif s.group(2) is not None:
                    hx = re.sub(r"\s", "", s.group(2))
                    if len(hx) % 2:
                        hx += "0"
                    bs = bytes.fromhex(hx) if hx else b""
                    if allmap and max(allmap) > 255 and len(bs) % 2 == 0:
                        cur.append("".join(allmap.get(int.from_bytes(bs[i:i + 2], "big"), "") for i in range(0, len(bs), 2)))
                    elif allmap:
                        cur.append("".join(allmap.get(x, chr(x)) for x in bs))
                    else:
                        cur.append(bs.decode("latin-1"))
                elif s.group(3) is not None and float(s.group(3)) < -200:
                    cur.append(" ")
        if cur:
            lines.append("".join(cur))
    return [_norm(x) for x in lines if _norm(x)]


# ---------- main entry ----------
def _fix_arabic_visual(t):
    return t


def mi_images(items, deadline):
    """Fetch up to MI_IMG_COUNT item images (jpeg/png/webp, <=200KB each, 3MB total) in parallel; sets item['image'] to a data URL or ''."""
    jobs = [i for i in items if i.get("image")][:MI_IMG_COUNT]
    for i in items:
        if i not in jobs:
            i["image"] = ""
    total = [0]
    lock = threading.Lock()

    def work(i, base):
        try:
            u = urljoin(base, i["image"]) if not str(i["image"]).startswith("http") else i["image"]
            r = mi_fetch(u, max_bytes=MI_IMG_MAX + 1, timeout=5, deadline=deadline)
            b = r["body"]
            mime = "image/jpeg" if b[:3] == b"\xff\xd8\xff" else "image/png" if b[:8] == b"\x89PNG\r\n\x1a\n" else "image/webp" if b[:4] == b"RIFF" and b[8:12] == b"WEBP" else ""
            if not mime or len(b) > MI_IMG_MAX or r.get("truncated"):
                i["image"] = ""
                return
            with lock:
                if total[0] + len(b) > MI_IMG_TOTAL:
                    i["image"] = ""
                    return
                total[0] += len(b)
            i["image"] = "data:%s;base64,%s" % (mime, base64.b64encode(b).decode())
        except Exception:
            i["image"] = ""
    return jobs, work


def menu_import(url):
    """Returns {"items":[...], "reason": "", "source": "schema|text|pdf"} or raises MIErr."""
    deadline = time.time() + 14
    r = mi_fetch(url, deadline=deadline)
    host = (urlparse(r["url"]).hostname or "").lower()
    ct = r["ctype"]
    body = r["body"]
    is_fb = host.endswith(("facebook.com", "fb.com", "fb.me", "instagram.com", "fbcdn.net"))
    if body[:5] == b"%PDF-" or "pdf" in ct:
        lines = mi_pdf_text(body)
        if sum(len(x) for x in lines) < 40:
            return {"items": [], "reason": "pdf_image", "source": "pdf"}
        items = mi_lines([("x", x, "") for x in lines], bare=True)
        if not items:
            # visual-order Arabic PDFs may come reversed: try again with reversed word order
            items = mi_lines([("x", " ".join(reversed(x.split())), "") for x in lines], bare=True)
        return {"items": _fin(items), "reason": "" if items else "empty", "source": "pdf"}
    if "json" in ct:
        try:
            items = []
            _walk(json.loads(body.decode("utf-8", "ignore")), "", items)
        except Exception:
            items = []
        return {"items": _fin(items), "reason": "" if items else "empty", "source": "schema"}
    if not ("html" in ct or "text" in ct or ct == "" or "xml" in ct):
        return {"items": [], "reason": "type", "source": ""}
    doc = body.decode("utf-8", "ignore")
    if "\ufffd" in doc[:5000] or "charset=windows-1256" in doc[:2000].lower():
        try:
            doc = body.decode("windows-1256", "ignore")
        except Exception:
            pass
    items, src, info = mi_html(doc)
    items = _fin(items)
    reason = ""
    if not items:
        low = doc.lower()
        if is_fb and (("login" in low and "password" in low) or "log in to facebook" in low or "/login" in r["url"] or info["chars"] < 300):
            reason = "facebook_closed"
        elif info["chars"] < 200 and (info["scripts"] >= 3 or re.search(r"id=[\"']?(root|app|__next|__nuxt|wix-|app-root)", doc, re.I) or "ng-app" in low or "wixsite" in low or "wix.com" in low):
            reason = "js_only"
        else:
            reason = "empty"
    if items:
        jobs, work = mi_images(items, deadline + 6)
        ths = [threading.Thread(target=work, args=(i, r["url"]), daemon=True) for i in jobs]
        for t in ths:
            t.start()
        for t in ths:
            t.join(max(0.1, deadline + 6 - time.time()))
        for i in items:
            if not str(i.get("image", "")).startswith("data:"):
                i["image"] = ""
    return {"items": items, "reason": reason, "source": src}


def _fin(items):
    seen, out = set(), []
    for i in items:
        nm = _clean_name(i.get("name") or "")
        pr = i.get("price")
        if not nm or pr is None:
            continue
        k = (nm.lower(), pr)
        if k in seen:
            continue
        seen.add(k)
        out.append({"name": nm, "price": pr, "image": i.get("image") or "", "category": (i.get("category") or "")[:40]})
        if len(out) >= MI_MAX_ITEMS:
            break
    return out
# ---- end menu import ----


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
                st = os.stat(os.path.join(HERE, fn))
                h.update(("%s:%d:%d;" % (fn, st.st_size, st.st_mtime_ns)).encode())
        return h.hexdigest()[:10]
    except Exception:
        return "0"


BUILD_ID = _build_id()
lock = threading.RLock()
VER = [int(time.time() * 1000)]


# ---------------------------------------------------------------- database
RO = threading.local()  # Phase 2a: a GET request running on its own read-only connection (no global lock)
PARFALL = set()
PAR_READ = os.environ.get("NO_PAR_READ", "") == ""
READERS = int(os.environ.get("READERS", "8"))
WRITERS = int(os.environ.get("WRITERS", "3"))  # Phase 2b: parallel write connections (pooled)
WR = threading.local()  # Phase 2b: a striped write request running on its own pooled connection (no global lock)


class ROWrite(BaseException):
    """a parallel read tried to write (or reset): the request is redone the normal way, under the global lock"""


class DB:
    def __init__(self):
        self.c = None
        self.pool = queue.Queue()
        self.nread = 0
        self.plock = threading.Lock()
        self.wpool = queue.Queue()
        self.nwr = 0
        self.wplock = threading.Lock()

    @property
    def last_count(self):  # Phase 2b: per connection (thread), not global
        return getattr(TL, "lc", 0)

    @last_count.setter
    def last_count(self, v):
        TL.lc = v

    def _new_conn(self, ro=False):
        if PG:
            import pg8000.dbapi
            u = urlparse(DATABASE_URL)
            ctx = None if u.hostname in ("localhost", "127.0.0.1") else ssl.create_default_context()
            c = pg8000.dbapi.connect(user=unquote(u.username or ""), password=unquote(u.password or ""),
                                     host=u.hostname, port=u.port or 5432,
                                     database=(u.path or "/").lstrip("/"), ssl_context=ctx, timeout=30)
            if ro:
                cur = c.cursor()
                cur.execute("set default_transaction_read_only = on")
                cur.close()
                c.commit()
            return c
        return sqlite3.connect(SQLITE_PATH, timeout=10, check_same_thread=False)

    def connect(self):
        self.c = self._new_conn()
        return self.c

    def conn(self):
        rc = getattr(RO, "c", None)
        if rc is not None:
            return rc
        wc = getattr(WR, "c", None)
        if wc is not None:
            return wc
        return self.c or self.connect()

    @contextlib.contextmanager
    def ro(self):
        c = None
        try:
            c = self.pool.get_nowait()
        except queue.Empty:
            with self.plock:
                if self.nread < READERS:
                    self.nread += 1
                    mk = True
                else:
                    mk = False
            if mk:
                try:
                    c = self._new_conn(ro=True)
                except Exception:
                    with self.plock:
                        self.nread -= 1
                    raise
            else:
                c = self.pool.get(timeout=30)
        RO.c = c
        ok = True
        try:
            yield
        except BaseException:
            ok = False
            raise
        finally:
            RO.c = None
            try:
                c.rollback()
            except Exception:
                ok = False
            if ok:
                self.pool.put(c)
            else:
                try:
                    c.close()
                except Exception:
                    pass
                with self.plock:
                    self.nread -= 1

    @contextlib.contextmanager
    def wr(self):
        """Phase 2b: one pooled read-write connection for a striped write request; on SQLite the transaction starts IMMEDIATE so writers queue instead of deadlocking."""
        c = None
        try:
            c = self.wpool.get_nowait()
        except queue.Empty:
            with self.wplock:
                if self.nwr < WRITERS:
                    self.nwr += 1
                    mk = True
                else:
                    mk = False
            if mk:
                try:
                    c = self._new_conn()
                except Exception:
                    with self.wplock:
                        self.nwr -= 1
                    raise
            else:
                c = self.wpool.get(timeout=60)
        if not PG:
            cur = c.cursor()
            cur.execute("BEGIN IMMEDIATE")
            cur.close()
        WR.c = c
        WR.gone = False
        ok = True
        try:
            yield
        except BaseException:
            ok = False
            raise
        finally:
            cur = getattr(WR, "c", None)
            WR.c = None
            WR.gone = False
            if cur is not None:
                try:
                    cur.rollback()
                except Exception:
                    ok = False
                if ok:
                    self.wpool.put(cur)
                else:
                    try:
                        cur.close()
                    except Exception:
                        pass
                    with self.wplock:
                        self.nwr -= 1

    def reset(self):
        if getattr(RO, "c", None) is not None:
            raise ROWrite()
        wc = getattr(WR, "c", None)
        if wc is not None:
            WR.c = None
            WR.gone = True  # the striped connection was closed: later commit/rollback in this request are no-ops
            try:
                wc.close()
            except Exception:
                pass
            with self.wplock:
                self.nwr -= 1
            return
        try:
            if self.c:
                self.c.close()
        except Exception:
            pass
        self.c = None

    def q(self, sql, params=()):
        _ro = getattr(RO, "c", None) is not None
        if _ro and not sql.lstrip()[:6].lower() in ("select", "with  ") and not sql.lstrip()[:4].lower() == "with":
            raise ROWrite()
        if PG:
            sql = sql.replace("?", "%s")
        cur = self.conn().cursor()
        _t0 = time.perf_counter()
        cur.execute(sql, tuple(params))
        if cur.description:
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        else:
            rows = []
        TL.qn = getattr(TL, "qn", 0) + 1
        TL.qt = getattr(TL, "qt", 0.0) + (time.perf_counter() - _t0)
        if not _ro:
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
        if getattr(RO, "c", None) is not None:
            return
        wc = getattr(WR, "c", None)
        if wc is not None:
            wc.commit()
            return
        if getattr(WR, "gone", False):
            return
        if self.c:
            self.c.commit()

    def rollback(self):
        if getattr(RO, "c", None) is not None:
            raise ROWrite()
        setc_clear()
        RC.clear()
        wc = getattr(WR, "c", None)
        if wc is not None:
            try:
                wc.rollback()
            except Exception:
                self.reset()
            return
        if getattr(WR, "gone", False):
            return
        try:
            if self.c:
                self.c.rollback()
        except Exception:
            self.reset()


db = DB()
RC = {}  # Phase 1 read cache: key -> (ver, bucket, value); dropped when VER changes or on rollback

# ---------------------------------------------------------------- Phase 2b: striped entity locks for parallel writes
# A request takes the stripes for the entities it changes and keeps them until its commit (release_holds),
# so a check-then-write sequence on one entity is still atomic, exactly like the old global lock made it.
# Stripe order (deadlock rule): the global lock first, then "order", then "courier"; never the other way round.
_STRIPE_N = 128
_STRIPE_KINDS = ("ph", "user", "cust", "order", "courier", "rest", "other")
# one stripe array per kind: two different keys of different kinds can never share a lock, so a request that holds
# an order and a courier can never block on itself (the old shared array did that for ~1 in 128 pairs)
_STRIPES = {k: [threading.Lock() for _ in range(_STRIPE_N)] for k in _STRIPE_KINDS}


def _slock(kind, ident):
    return _STRIPES.get(kind, _STRIPES["other"])[hash(ident) % _STRIPE_N]


def hold(kind, ident):
    hs = getattr(TL, "holds", None)
    if hs is None:
        hs = TL.holds = []
    lk = _slock(kind, ident)
    # same thread, same stripe (two different ids that hash alike, e.g. two couriers in the guard loop): already held
    if any(x is lk for x in hs):
        return
    lk.acquire()
    hs.append(lk)


def release_holds():
    hs = getattr(TL, "holds", None)
    TL.holds = []
    if hs:
        for lk in reversed(hs):
            try:
                lk.release()
            except Exception:
                pass


# hot write endpoints that run on their own pooled connection + stripes instead of the global lock
WPOST = {
    "/api/guest", "/api/login", "/api/push/register",
    "/api/order", "/api/order/rate", "/api/order_action",
    "/api/courier/ping", "/api/courier/notes_read", "/api/courier/pay", "/api/my/dues_pay",
    "/api/my/location", "/api/my/open_now", "/api/my/toggle", "/api/my/hours", "/api/my/promo", "/api/my/item", "/api/my/menu_import",
}
# POST endpoints that change nothing: they can use the parallel read-only connections like GETs
RO_POST = {"/api/order/track", "/api/discount_check"}
NOVERBUMP = ("/api/login", "/api/guest", "/api/discount_check", "/api/courier/ping", "/api/my/menu_import")


# ---------------------------------------------------------------- Phase 2b: per-request perf counters (step-zero measurement)
PERF = os.environ.get("PERF", "1") != "0"
PSTATS = {}
PLOCK = threading.Lock()


def perf_rec(m, p, wait, tot):
    if not PERF:
        return
    k = m + " " + p
    qn, qt = getattr(TL, "qn", 0), getattr(TL, "qt", 0.0)
    with PLOCK:
        s = PSTATS.get(k)
        if s is None:
            s = PSTATS[k] = [0, 0.0, 0.0, 0.0, 0, 0.0]
        s[0] += 1
        s[1] += tot
        s[2] += wait
        s[3] += qt
        s[4] += qn
        if tot > s[5]:
            s[5] = tot

SCHEMA = """
create table if not exists users(id AUTOID, phone text unique, pw text, salt text, role text, name text, token text, active integer default 1, contact text default '', created bigint default 0);
create table if not exists restaurants(id AUTOID, owner_id integer, name text, is_open integer default 1, fee double precision default 0, hours_from text default '', hours_to text default '', featured integer default 0, hours_set integer default 0);
create table if not exists items(id AUTOID, rest_id integer, name text, price double precision, avail integer default 1, category text default '', pv integer default 0, sold integer default 0);
create table if not exists photos(item_id integer primary key, data text);
create table if not exists photos_s(item_id integer primary key, data text);
create table if not exists orders(id AUTOID, customer_id integer, rest_id integer, name text, phone text, address text, lat double precision, lng double precision, note text default '', items text, subtotal double precision default 0, fee double precision default 0, discount double precision default 0, discount_code text default '', discount_by text default '', total double precision default 0, status text, reject_reason text default '', fail_reason text default '', prep_min integer default 0, courier_id integer, created bigint, accepted_at bigint default 0, picked_at bigint default 0, delivered_at bigint default 0);
create table if not exists discounts(id AUTOID, code text unique, amount double precision, borne_by text, max_uses integer default 0, uses integer default 0, active integer default 1, created bigint default 0);
create table if not exists settings(k text primary key, v text);
create table if not exists rest_photos(rest_id integer primary key, data text, pv integer default 0);
create table if not exists sections(id AUTOID, name text, hidden integer default 0, sort integer default 0, pv integer default 0, data text);
create table if not exists ads(id AUTOID, data text, rest_id integer default 0, hidden integer default 0, sort integer default 0, pv integer default 0);
create table if not exists face(id AUTOID, uid integer, vec text default '', enrolled bigint default 0, updated bigint default 0);
create table if not exists face_set(id AUTOID, uid integer, vec text default '', ts bigint default 0);
create table if not exists face_try(id AUTOID, uid integer, ts bigint default 0, dist double precision default 0, ok integer default 0, kind text default '', device text default '', ms integer default 0);
create table if not exists shift_defs(id AUTOID, start_h integer, end_h integer, label text default '', active integer default 1, updated bigint default 0);
create table if not exists shifts(id AUTOID, uid integer, day text, shift integer, chosen_at bigint default 0, alerts integer default 0, last_alert bigint default 0, def_id integer default 0, soon integer default 0);
create table if not exists rem_sent(order_id integer, stage integer, ts bigint default 0, primary key(order_id, stage));
create table if not exists duty(uid integer primary key, on_at bigint default 0, off_at bigint default 0, off_by text default '', end_at bigint default 0, al30 bigint default 0, al15 bigint default 0, face_ok_at bigint default 0);
create table if not exists courier_loc(uid integer primary key, lat double precision, lng double precision, acc double precision, ts bigint default 0, seen bigint default 0);
create table if not exists device_tokens(token text primary key, user_id integer, role text default '', ts bigint default 0);
create table if not exists courier_issues(id AUTOID, kind text, order_id integer, courier_id integer, created bigint default 0, offline_since bigint default 0, data text default '', notified integer default 0, resolved_at bigint default 0, resolution text default '');
create table if not exists violations(id AUTOID, courier_id integer, order_id integer default 0, kind text, ts bigint default 0, text text default '');
create table if not exists order_offers(id AUTOID, order_id integer, courier_id integer, round integer default 1, offered_at bigint default 0, state text default 'offered', dist double precision);
create table if not exists order_events(id AUTOID, order_id integer, kind text, actor_uid integer default 0, actor_role text default '', actor_name text default '', note text default '', prev text default '', courier_id integer default 0, courier_name text default '', prep integer default 0, ts bigint default 0);
create table if not exists cnotes(id AUTOID, uid integer, text text, ts bigint default 0, is_read integer default 0, kind text default 'msg');
create table if not exists cpay(id AUTOID, uid integer, amount double precision default 0, img text default '', ts bigint default 0, state text default 'pending', done_at bigint default 0, note text default '');
create table if not exists wallets(uid integer primary key, bal double precision default 0);
create table if not exists wallet_tx(id AUTOID, uid integer, kind text default '', amount double precision default 0, bal_after double precision default 0, ts bigint default 0, reason text default '', ref text, actor text default '');
create table if not exists wtopup(id AUTOID, uid integer, amount double precision default 0, method text default '', img text default '', img_hash text default '', ts bigint default 0, state text default 'pending', done_at bigint default 0, note text default '');
create table if not exists rpay_req(id AUTOID, rid integer, amount double precision default 0, img text default '', ts bigint default 0, state text default 'pending', done_at bigint default 0, note text default '', method text default '', h text default '');
create table if not exists rpay(id AUTOID, rid integer, amount double precision default 0, ts bigint default 0, note text default '');
create table if not exists cdebt(uid integer primary key, locked integer default 0, warned integer default 0, locked_at bigint default 0, lifted_at bigint default 0);
create table if not exists money_audit(id AUTOID, ts bigint default 0, by_uid integer default 0, by_name text default '', action text default '', target text default '', tid integer default 0, field text default '', old_v text default '', new_v text default '', note text default '');
create table if not exists admin_msgs(id AUTOID, ts bigint default 0, kind text default '', target text default '', text text default '', pushed integer default 0);
create table if not exists sess(token text primary key, uid integer, seen bigint default 0);
"""


# ================= unified status vocabulary: ONE central place =================
VOC = {
    "placed": "تم إرسال الطلب #{n}",
    "payreq": "تم إرسال الطلب #{n}، في انتظار تأكيد الدفع",
    "paid": "تم تأكيد استلام الدفع للطلب #{n}",
    "accepted": "المطعم قبل الطلب #{n}، مدة التجهيز {prep} دقيقة",
    "ready": "الطلب جاهز",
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
WHO_AR = {"customer": "العميل", "restaurant": "المطعم", "admin": "الإدارة", "courier": "الطيار", "system": "النظام"}
NEW_EXPIRE_S = int(os.environ.get("T_NEWEXPIRE", 1200))  # an order the restaurant neither accepted nor rejected for this long (20 min) is cancelled automatically
# what the reader must do (empty = nothing)
NEED = {
    "customer": "",
    "restaurant_new": "اقبل الطلب",
    "admin_pay": "تأكد من وصول الفلوس في المحفظة ثم اضغط تم استلام الدفع",
    "customer_pay": "برجاء الانتظار، سيتم تأكيد الدفع قريبا",
    "restaurant_accepted": "الأوردر مقبول، جهّز الأكل",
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
KINDS = ("placed", "payreq", "paid", "accepted", "ready", "picked", "collected", "delivered", "rejected", "cancelled", "released", "failed", "offer", "adminmsg", "cmsg", "rmsg")
EVRING, EVSEQ, EVC, EVINIT = [], [0], threading.Condition(), [False]


def vsay(e, role=None):
    k = e["kind"]
    if k == "ready" and e.get("courier_name"):
        k = "ready_taken"
    t = VOC[k].format(n=e["order_id"], prep=e.get("prep") or "", c=e.get("courier_name") or "", note=e.get("note") or "", who=WHO_AR.get(e.get("actor_role"), ""))
    if k == "cancelled" and e.get("note"):
        t += VOC["cancelled_why"].format(note=e["note"])
    if k == "cancelled" and e.get("actor_role") == "system":
        t = "الطلب #%d اتلغى تلقائيًا لأن المطعم مردّش خلال %d دقيقة" % (e["order_id"], NEW_EXPIRE_S // 60)
    if k == "collected" and role == "customer":
        t = VOC["collected_cust"].format(c=e.get("courier_name") or "")
    if k == "released" and role == "customer":
        t = "جاري تعيين طيار آخر لطلبك"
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
            if _w == "system":
                t = "نعتذر منك، طلبك #%d اتلغى لأن المطعم مردّش في الوقت المناسب. %s" % (e["order_id"], (e.get("note") or "").split("|")[-1] if "|" in (e.get("note") or "") else "متخصمش منك أي مبلغ. يسعدنا خدمتك في طلب تاني")
            elif _w == "customer":
                t = "أنت لغيت طلبك #%d" % e["order_id"]
            elif _w == "admin":
                t = "تم إلغاء طلبك من الإدارة." + ((" السبب: %s" % e["note"]) if e.get("note") else "")
            else:
                t = "%s %s طلبك #%d" % (WHO_AR.get(_w, "المطعم"), "لغت" if _w == "admin" else "لغى", e["order_id"]) + ((". السبب: %s" % e["note"]) if e.get("note") else "")
        elif role == "restaurant" and _w == "system":
            t = "الطلب #%d اتلغى تلقائيًا لأنه فضل مستني ردك أكتر من %d دقيقة" % (e["order_id"], NEW_EXPIRE_S // 60)
        elif role == "restaurant" and _w == "admin":
            t = "تم إلغاء الطلب #%d من الإدارة." % e["order_id"] + ((" السبب: %s" % e["note"]) if e.get("note") else "")
        elif role == "restaurant":
            t = "%s %s الطلب #%d" % (WHO_AR.get(_w, "العميل"), "لغت" if _w == "admin" else "لغى", e["order_id"]) + ((". السبب: %s" % e["note"]) if e.get("note") else "")
        elif role == "courier":
            t = ("تم إلغاء الطلب #%d من الإدارة." % e["order_id"] + ((" السبب: %s" % e["note"]) if e.get("note") else "")) if _w == "admin" else "الطلب #%d اتلغى من %s" % (e["order_id"], WHO_AR.get(_w, "العميل"))
    elif k == "released" and role == "restaurant":
        t = "الطيار %s اتسحب من الطلب #%d، بندور على طيار تاني" % (nm, e["order_id"])
    if k == "picked":
        if role == "customer":
            t = ("تم تعيين الطيار %s، وهو في طريقه إليك الآن لاستلام الطلب" % nm) if nm else "تم تعيين طيار لطلبك، وهو في طريقه إليك الآن لاستلام الطلب"
        elif role == "courier":
            t = "تم قبول طلب من (%s) توجه إلى المطعم الآن لاستلام الطلب" % (e.get("rest") or "المطعم")
        elif role == "admin":
            t = "تم تعيين الطيار %s للطلب #%d، وهو في طريقه الآن إلى المطعم لاستلام الطلب" % (nm, e["order_id"])
    elif k in ("ready", "ready_taken"):
        if role == "customer":
            t = "طلبك جاهز، الطيار في طريقه إليك الآن لاستلام الطلب" if nm else "طلبك جاهز"
        elif role == "restaurant":
            t = ("الطلب جاهز، الطيار %s في الطريق لاستلامه" % nm) if nm else "الطلب جاهز، بانتظار تعيين طيار"
        elif role == "courier":
            t = "الأكل جاهز عند المطعم. استلمه وراجع رقم الطلب #%d" % e["order_id"]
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
            return ("طلبك جاهز. تم تعيين الطيار %s وهو في طريقه إليك الآن لاستلام الطلب%s" % (c, pp)) if (hc and c) else ("طلبك جاهز. تم تعيين طيار وهو في طريقه إليك الآن لاستلام الطلب" if hc else "طلبك جاهز")
        return "المطعم بيجهز طلبك" + ((" ومدة التجهيز %d دقيقة" % prep) if prep else "") + (". تم تعيين طيار لطلبك" if hc else "")
    if role == "restaurant":
        if co:
            return "الطيار استلم الطلب وفي الطريق إلى العميل"
        if hc:
            return ("الطيار %s جاي ياخد الأوردر من عندكم. " % c if c else "الطيار جاي ياخد الأوردر من عندكم. ") + ("الأوردر جاهز، سلّمه له" if rd else "جهّز الأوردر بسرعة")
        if rd:
            return "الطلب جاهز، بانتظار تعيين طيار"
        return "جهز الطلب" + ((" خلال %d دقيقة" % prep) if prep else "")
    if role == "courier":
        if co:
            return "توجه إلى العميل لتسليم الطلب"
        return ("الأكل جاهز عند المطعم. استلمه وراجع رقم الطلب #%d" % o["id"]) if rd else "توجه إلى المطعم، الأكل لسه بيجهز"
    if co:
        return "الطيار %s استلم الطلب%s وفي الطريق إلى العميل" % (c, pp)
    if hc:
        return "الطيار %s%s في طريقه الآن إلى المطعم لاستلام الطلب، %s" % (c, pp, "والأكل جاهز" if rd else "والأكل لسه بيجهز")
    if rd:
        return "الطلب جاهز ولسه مفيش طيار معيّن (جاري التعيين)"
    return "المطعم بيجهز الطلب" + ((" (%d دقيقة)" % prep) if prep else "") + "، ولسه مفيش طيار معيّن"


def was_withdrawn(oid, cid):
    return bool(db.one("select 1 as x from order_events where order_id=? and kind='released' and courier_id=?", (oid, cid)))


def ev(o, kind, u, note="", prep=0, cid_=0, cname_="", _rname=None, _rowner=None):
    """record an order event (DB history + in-memory ring for instant delivery). o = order row before the change. _rname/_rowner: caller already has the restaurant row (Phase 2b: skip the re-select)."""
    if _rname is None and o.get("rname") is not None:
        _rname = o.get("rname")
    if _rowner is None and o.get("owner_id") is not None:
        _rowner = o.get("owner_id")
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
        if _rname is not None:
            an = _rname
        else:
            r = db.one("select name from restaurants where id=?", (o["rest_id"],))
            an = r["name"] if r else an
    ts = now()
    eid = db.insert("insert into order_events(order_id,kind,actor_uid,actor_role,actor_name,note,prev,courier_id,courier_name,prep,ts) values(?,?,?,?,?,?,?,?,?,?,?)",
                    (o["id"], kind, u["id"], u["role"], an, note, o["status"], cid, cname, prep, ts))
    if _rname is None or _rowner is None:
        r = db.one("select r.name as rname, r.owner_id from restaurants r where r.id=?", (o["rest_id"],))
        _rname, _rowner = (r["rname"], r["owner_id"]) if r else ("", 0)
    e = {"id": eid, "ts": ts, "order_id": o["id"], "kind": kind, "actor_uid": u["id"], "actor_role": u["role"], "actor_name": an,
         "note": note, "prev": o["status"], "courier_id": cid, "courier_name": cname, "prep": prep,
         "cust_id": o["customer_id"], "owner_id": _rowner, "rest": _rname, "cust_name": o.get("name") or ""}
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
        _bcast = None
        if e.get("kind") in ("adminmsg", "shift", "shiftend", "shiftsoon", "cmsg", "rmsg") and "|" in _n:
            _nu = _n.split("|")[0]
            if e.get("kind") == "cmsg" and _nu == "all":
                _bcast = "customer"
            elif e.get("kind") == "rmsg" and _nu == "all":
                _bcast = "restaurant"
            else:
                try:
                    ids.add(int(_nu))
                except Exception:
                    pass
        with lock:
            try:
                if _bcast:
                    rows = db.q("select t.token as token, u.id as id, u.role as role, u.name as name from device_tokens t join users u on u.id=t.user_id where u.active=1 and (u.role='admin' or u.role=?)", (_bcast,))
                else:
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


ALERTS = {}


def admin_alert(text, ref=""):
    """one admin-only phone push per money operation (a new wallet topup, a restaurant or courier payment proof).
    deduped by ref so a retried request never alerts twice; there is no order attached, so it goes to the admins only.
    use this from every new payment/receipt path, not just the ones that exist today."""
    try:
        if ref:
            if ALERTS.get(ref):
                return
            ALERTS[ref] = 1
            if len(ALERTS) > 2000:
                ALERTS.clear()
        push_event({"id": 0, "kind": "adminalert", "actor_uid": 0, "actor_role": "system", "note": str(text)[:120],
                    "order_id": 0, "cust_id": 0, "owner_id": 0, "courier_id": 0, "ts": now(), "prev": "", "rest": ""})
    except Exception:
        traceback.print_exc()


def ev_for(role, u, e):
    """None or {text,snd,warn,oid} for this reader (everyone involved except the actor)."""
    if e["actor_uid"] == u["id"]:
        return None
    if e["kind"] == "adminalert":
        if role != "admin":
            return None
        return {"text": str(e.get("note") or "فلوس مستنية تأكيد"), "need": "فلوس مستنية تأكيدك", "snd": True, "warn": True, "oid": 0, "k": "adminalert"}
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
        return {"text": _tx or "تذكير من الإدارة: افتح التطبيق", "need": "رسالة من الإدارة", "snd": True, "warn": True, "oid": 0, "k": "adminmsg"}
    if e["kind"] == "cmsg":
        _uid, _, _tx = str(e.get("note") or "").partition("|")
        if role != "customer" or (_uid != "all" and str(u["id"]) != _uid):
            return None
        return {"text": _tx or "رسالة من الإدارة", "need": "رسالة من الإدارة", "snd": True, "warn": False, "oid": 0, "k": "cmsg"}
    if e["kind"] == "rmsg":
        _uid, _, _tx = str(e.get("note") or "").partition("|")
        if role != "restaurant" or (_uid != "all" and str(u["id"]) != _uid):
            return None
        return {"text": _tx or "رسالة من الإدارة", "need": "رسالة من الإدارة", "snd": True, "warn": False, "oid": 0, "k": "rmsg"}
    if e["kind"] == "shiftend":
        _uid, _, _mn = str(e.get("note") or "").partition("|")
        if role != "courier" or str(u["id"]) != _uid:
            return None
        return {"text": "نوبتك هتخلص بعد %s دقيقة" % _mn, "need": "كمّل أوردراتك. بعد الميعاد مش هتستلم أوردرات جديدة", "snd": True, "warn": False, "oid": 0, "k": "shiftend"}
    if e["kind"] == "shiftsoon":
        _uid, _, _lb = str(e.get("note") or "").partition("|")
        if role != "courier" or str(u["id"]) != _uid:
            return None
        return {"text": "نوبتك %s هتبدأ بعد نص ساعة" % _lb, "need": "افتح الشغل في الميعاد علشان تستلم أوردرات", "snd": True, "warn": True, "oid": 0, "k": "shiftsoon"}
    if e["kind"] == "shift":
        _uid, _, _lb = str(e.get("note") or "").partition("|")
        if role != "courier" or str(u["id"]) != _uid:
            return None
        return {"text": "ابدأ الشغل: نوبة عمل %s بدأت ولسه ما ضغطتش زرار ابدأ الشغل" % _lb, "need": "اضغط ابدأ الشغل الآن علشان تستلم أوردرات", "snd": True, "warn": True, "oid": 0, "k": "shift"}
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


TOKU = {}


def tok_user(tok):
    """the full user row for a token, cached for a few seconds: the lookup is a leading-wildcard
    LIKE over the whole users table, so it used to scan every account on every single request."""
    if not tok_ok(tok):
        return None
    c = TOKU.get(tok)
    if c and time.time() - c[0] < 5:
        return c[1]
    u = db.one("select * from users where (' '||token||' ') like ? and active=1", ("% " + tok + " %",))
    TOKU[tok] = (time.time(), u)
    if len(TOKU) > 1000:
        TOKU.clear()
    return u


def ev_user(tok):
    c = TOKC.get(tok)
    if c and time.time() - c[0] < 60:
        return c[1]
    u = None
    with lock:
        try:
            u = db.one("select id,role,name from users where (' '||token||' ') like ? and active=1", ("% " + tok + " %",)) if tok_ok(tok) else None
            if u and not sess_touch(tok, u["id"]):
                u = None
        except Exception:
            db.rollback()
            db.reset()
    TOKC[tok] = (time.time(), u)
    if len(TOKC) > 500:
        TOKC.clear()
    return u


def stage_labels(o, role):
    """per-role progress steps and the current step. returns (labels, index) or (None, -1) when the order is not on the normal path.
    the courier is assigned (status picked, no collected_at) and the courier collects (collected_at) are two separate steps; collect moves both at once."""
    st = o["status"]
    if st not in ("pay", "new", "accepted", "ready", "picked", "delivered"):
        return None, -1
    co = bool(o.get("collected_at"))
    cn = (o.get("courier_name") or "") if o.get("has_c") else ""
    nm = ("الطيار " + cn) if cn else "الطيار"
    if role == "customer":
        lb = ["تم استلام طلبك وفي انتظار قبول المطعم", "المطعم قبل طلبك وجاري التجهيز", nm + " في طريقه إلى المطعم", nm + " استلم الطلب وفي طريقه إليك", "تم توصيل طلبك"]
        ix = {"pay": 0, "new": 0, "accepted": 1, "ready": 1, "delivered": 4}.get(st, 3 if co else 2)
    elif role == "restaurant":
        lb = ["طلب جديد", "جهّز الطلب", nm + " في طريقه إلى المطعم", nm + " استلم الطلب وفي طريقه إلى العميل", "تم توصيل الطلب"]
        ix = {"pay": 0, "new": 0, "accepted": 1, "ready": 1, "delivered": 4}.get(st, 3 if co else 2)
    elif role == "courier":
        lb = ["طلب جديد توجه إلى المطعم الآن", "استلم الطلب من المطعم", "توجه إلى العميل", "سلم الطلب للعميل", "تم توصيل الطلب"]
        ix = {"pay": 0, "new": 0, "accepted": 0, "ready": 0, "delivered": 4}.get(st, 2 if co else 0)
    elif role == "admin":
        rn = o.get("rest_name") or ""
        lb = [("طلب جديد من " + rn) if rn else "طلب جديد", "المطعم بيجهز الطلب دلوقتي", nm + " في طريقه إلى المطعم الآن", nm + " استلم الطلب", nm + " في طريقه إلى العميل", "تم التوصيل"]
        ix = {"pay": 0, "new": 0, "accepted": 1, "ready": 1, "delivered": 5}.get(st, 4 if co else 2)
    else:
        return None, -1
    return lb, ix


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
            _hc = bool(o.get("has_c") or o.get("courier_id"))
            if role == "customer" and _hc:
                o["stage"] = 3  # a courier is assigned: that step is done
            o["line"] = state_line(o, role)
            if role == "customer":
                o["st2"] = "تم تعيين طيار" if _hc else ("الطلب جاهز" if _rd else "المطعم قبل طلبك وجاري التجهيز")
                o["st3"] = "الطيار في الطريق إليك" if _co else "الطيار في طريقه إليك لاستلام الطلب"
            else:
                o["st2"] = "الطلب جاهز" if _hc else "بندور على طيار"
        _lb, _ix = stage_labels(o, role)
        if _lb is not None:
            o["stg"], o["stg_i"] = _lb, _ix
            if st != "pay":
                o["line"] = _lb[_ix]
        need = ""
        if role == "customer":
            need = (NEED["customer_pay"] if st == "pay" else NEED["customer"]) if st in ("pay", "new") else ""
        elif role == "admin" and st == "pay":
            need = NEED["admin_pay"]
        elif role == "restaurant":
            need = NEED["restaurant_new"] if st == "new" else (NEED["restaurant_accepted"] if st == "accepted" or (st == "picked" and not o.get("ready_at")) else "")
        elif role == "courier":
            if st == "picked":
                need = ""  # the step line already says it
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


_IMG_OK = re.compile(r"data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+")


def mk(role, code, name, contact=""):
    salt = secrets.token_hex(8)
    return db.insert("insert into users(phone,pw,salt,role,name,token,contact,created) values(?,?,?,?,?,?,?,?)",
                     (code, h(code, salt), salt, role, name, secrets.token_hex(16), contact, now()))


def new_code():
    while True:
        c = str(secrets.randbelow(9 * 10**9) + 10**9)  # 10 digits: online guessing is impractical
        if not db.one("select 1 as x from users where phone=?", (c,)):
            return c


def init():
    with lock:
        ddl = SCHEMA.replace("AUTOID", "serial primary key" if PG else "integer primary key")
        for s in ddl.split(";\n"):
            if s.strip():
                db.q(s.strip().rstrip(";"))
        db.commit()
        debt_from()
        for _c in ("alter table shifts add column def_id integer default 0", "alter table shifts add column soon integer default 0", "alter table users add column area text default 'بني سويف'", "alter table restaurants add column area text default 'بني سويف'", "alter table orders add column area text default ''", "alter table orders add column returned_at bigint default 0"):
            try:
                db.q(_c)
                db.commit()
            except Exception:
                db.rollback()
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
        for _col in ("end_at", "al30", "al15", "face_ok_at"):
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
        for _c, _d in (("cust_arrived_at", "bigint default 0"), ("rest_arrived_at", "bigint default 0"), ("proof_code", "text default ''"), ("admin_cancelled", "integer default 0")):
            try:
                db.q("alter table orders add column %s %s" % (_c, _d))
                db.commit()
            except Exception:
                db.rollback()
        try:
            db.q("alter table restaurants add column open_day text default ''")
        except Exception:
            db.reset()
        try:
            db.q("alter table restaurants add column hours_24 integer default 0")
            db.commit()
        except Exception:
            db.rollback()
        try:
            for _c in ("alter table restaurants add column hours_set integer default 0",):
                try:
                    db.q(_c)
                    db.commit()
                except Exception:
                    db.rollback()
            if not db.one("select 1 as x from settings where k='mig_hours24'"):
                db.q("update restaurants set hours_24=1, hours_set=1 where coalesce(hours_from,'')='' and coalesce(hours_to,'')=''")
                db.q("insert into settings(k,v) values('mig_hours24','1')")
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
        # ==== COMMISSION BLOCK (additive columns) ====
        for _t, _col in (("restaurants", "commission_pct double precision default 0"), ("orders", "commission_pct double precision default 0"), ("orders", "commission_amt double precision default 0"), ("face_try", "shots integer default 0"), ("face_try", "passed integer default 0"), ("face_try", "why text default ''"),
                         ("orders", "paid_at bigint default 0"), ("orders", "refunded_at bigint default 0"), ("orders", "food_loss_by text default ''"), ("orders", "food_loss_amt double precision default 0"), ("orders", "food_loss_ts bigint default 0"), ("orders", "svc_pct double precision default 0"), ("orders", "svc_amt double precision default 0"), ("orders", "delv_comm_pct double precision default 0"), ("orders", "delv_comm_amt double precision default 0"), ("orders", "markup_incl integer default 0"), ("orders", "shop_subtotal double precision default 0"), ("items", "shop_price double precision"), ("rpay", "dir text default 'to_rest'")):
            try:
                db.q("alter table %s add column %s" % (_t, _col))
                db.commit()
            except Exception:
                db.rollback()
        # ==== END COMMISSION BLOCK ====
        for _col in ("pay_method text default 'cash'", "pay_ref text default ''", "pay_img text default ''"):
            try:
                db.q("alter table orders add column " + _col)
                db.commit()
            except Exception:
                db.rollback()
        for _c in ("alter table users add column pin text default ''", "alter table users add column pin_salt text default ''"):
            try:
                db.q(_c)
                db.commit()
            except Exception:
                db.rollback()
        for _ix in ("create index if not exists ix_orders_status on orders(status)",
                    "create index if not exists ix_orders_cust on orders(customer_id,id)",
                    "create index if not exists ix_orders_rest on orders(rest_id,id)",
                    "create index if not exists ix_orders_courier on orders(courier_id,status)",
                    "create index if not exists ix_orders_created on orders(created)",
                    "create index if not exists ix_oev_order on order_events(order_id)",
                    "create index if not exists ix_oof_order on order_offers(order_id,state)",
                    "create index if not exists ix_face_try on face_try(uid,kind,ts)",
                    "create index if not exists ix_shifts_uid on shifts(uid,day)",
                    "create index if not exists ix_devtok_user on device_tokens(user_id)",
                    "create index if not exists ix_cpay_uid on cpay(uid)",
                    "create unique index if not exists ux_wtx_ref on wallet_tx(ref)",
                    "create index if not exists ix_wtx_uid on wallet_tx(uid,id)",
                    "create index if not exists ix_wtop_uid on wtopup(uid,id)",
                    "create index if not exists ix_wtop_state on wtopup(state,id)"):
            try:
                db.q(_ix)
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
                _fd = os.open("admin_login.txt", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(_fd, "w") as _fh:
                    _fh.write(code)
        for k, v in (("banner", ""), ("welcome", "يسعدنا خدمتك. اختر المطعم الذي تفضله وسنوصل طلبك في أسرع وقت."), ("contact_phone", "01002992233"), ("pay_on", "1"), ("pay_vf", "01002992233"), ("pay_ip", "atta752@instapay"), ("pay_link", "https://ipn.eg/S/atta752/instapay/15bdnp"), ("pay_name", "محمود أحمد عطا")):
            if not db.one("select 1 as x from settings where k=?", (k,)):
                db.q("insert into settings(k,v) values(?,?)", (k, v))
        db.commit()
        if not db.one("select 1 as x from settings where k='delpw_salt'"):
            _sl = secrets.token_hex(8)
            db.q("insert into settings(k,v) values('delpw_salt',?)", (_sl,))
            db.q("insert into settings(k,v) values('delpw_hash',?)", (h(os.environ.get("DELPW") or secrets.token_hex(8), _sl),))
            db.commit()


# ---------------------------------------------------------------- helpers
STATUS_GEN = {"pay": "في انتظار الدفع", "new": "جديد", "accepted": "تم القبول", "ready": "الأوردر جاهز", "picked": "الطيار في الطريق", "delivered": "تم التسليم", "rejected": "مرفوض", "cancelled": "ملغي", "failed": "تعذر التوصيل"}
STATUS_CUST = {"pay": "في انتظار تأكيد الدفع", "new": "في انتظار قبول المطعم", "accepted": "المطعم بيجهز طلبك", "ready": "جاهز وفي انتظار الطيار", "picked": "الطيار في الطريق إليك", "delivered": "تم التسليم", "rejected": "المطعم رفض الطلب", "cancelled": "تم الإلغاء", "failed": "تعذر التوصيل"}
ACT_AR = {"take": "أخد الأوردر", "collect": "استلام من المطعم", "deliver": "تسليم للعميل", "fail": "تعذر التوصيل"}
OPEN_STATES = ("pay", "new", "accepted", "ready", "picked")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def cairo_now():
    return datetime.now(CAIRO) + timedelta(seconds=TOFF)


def day_start(days_back=0):
    d = cairo_now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_back)
    return int(d.timestamp())


def rest_missing(r):
    """what a restaurant still needs: 'loc', 'hours' or both. empty list = complete."""
    miss = []
    if r.get("lat") is None or r.get("lng") is None:
        miss.append("loc")
    if not (r.get("hours_from") and r.get("hours_to")) and not r.get("hours_set") and not r.get("hours_24"):
        miss.append("hours")
    return miss


def rest_complete(r):
    return not rest_missing(r)


def missing_msg(miss):
    if miss == ["loc"]:
        return "لا يمكن التسجيل. ادخل لوكيشن المطعم."
    if miss == ["hours"]:
        return "لا يمكن التسجيل. ادخل مواعيد العمل."
    return "لا يمكن التسجيل. ادخل لوكيشن المطعم، أو ادخل مواعيد العمل."


def open_now(r):
    if not r["is_open"]:
        return False
    if (r.get("open_day") or "") == cairo_now().strftime("%Y-%m-%d"):
        return True  # the owner opened early today
    a, b = r.get("hours_from") or "", r.get("hours_to") or ""
    if not a or not b:
        return True
    t = cairo_now().strftime("%H:%M")
    if a <= b:
        return a <= t < b
    return t >= a or t < b


SETC = {"t": 0.0, "d": {}, "g": 0}
SETC_TTL = 15.0


def setc_clear():
    SETC["g"] += 1
    SETC["t"] = 0.0


def setting(k):
    # Phase 1: one query loads the whole (tiny) settings table; reused for SETC_TTL seconds, cleared on every settings write or rollback
    d = SETC["d"]
    if time.time() - SETC["t"] > SETC_TTL:
        g = SETC["g"]
        d = {x["k"]: x["v"] for x in db.q("select k, v from settings")}
        if SETC["g"] == g:  # nobody changed a setting while we were reading: safe to keep
            SETC["d"] = d
            SETC["t"] = time.time()
    v = d.get(k)
    return v if v is not None else ""


def set_setting(k, v):
    setc_clear()
    if db.one("select 1 as x from settings where k=?", (k,)):
        db.q("update settings set v=? where k=?", (str(v), k))
    else:
        db.q("insert into settings(k,v) values(?,?)", (k, str(v)))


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
        for it in sorted(json.loads(o.get("items") or "[]"), key=lambda x: x.get("id", 0)):  # sorted: two parallel releases lock item rows in the same order (no deadlock)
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


ORDCOLS = {}


def order_cols(prefix="o."):
    """Every orders column except the payment screenshot, which only a flag is needed for.
    select o.* used to drag the base64 screenshot of every order out of the database on each
    poll (the board, and the guard loop every 3 s); the image itself is read on demand by
    /api/admin/pay_img."""
    c = ORDCOLS.get(prefix)
    if c is None:
        try:
            if PG:
                _rs = db.q("select column_name as c from information_schema.columns where table_name='orders' order by ordinal_position")
            else:
                _rs = db.q("select name as c from pragma_table_info('orders')")
            _cols = [r["c"] for r in _rs]
            if "pay_img" in _cols:
                c = ", ".join(("case when coalesce(%spay_img,'')<>'' then '1' else '' end as pay_img" % prefix) if x == "pay_img" else prefix + x for x in _cols)
            else:
                c = prefix + "*"
        except Exception:
            traceback.print_exc()
            c = prefix + "*"
        ORDCOLS[prefix] = c
    return c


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
    # fix1: each role gets only the money fields it really uses; the delivery code goes to the customer (and admin) only
    if role != "admin":
        _hide = {
            "customer": ("commission_amt", "delv_comm_pct", "delv_comm_amt", "food_loss_by", "food_loss_amt", "food_loss_ts", "customer_id"),
            "courier": ("commission_pct", "commission_amt", "svc_pct", "delv_comm_pct", "markup_incl", "shop_subtotal", "food_loss_by", "food_loss_amt", "food_loss_ts", "pay_ref", "customer_id", "proof_code"),
            "restaurant": ("svc_pct", "svc_amt", "delv_comm_pct", "delv_comm_amt", "markup_incl", "food_loss_by", "food_loss_amt", "food_loss_ts", "pay_ref", "customer_id", "proof_code"),
        }.get(role, ("proof_code", "pay_ref", "customer_id", "commission_pct", "commission_amt", "svc_pct", "svc_amt", "delv_comm_pct", "delv_comm_amt", "markup_incl", "shop_subtotal"))
        for _k in _hide:
            o.pop(_k, None)
    st = o["status"]
    s = (STATUS_CUST if role == "customer" else STATUS_GEN).get(st, st)
    if st == "accepted" and o.get("prep_min"):
        s = ("جاري التجهيز" if role == "courier" else s) + " (حوالي %d دقيقة)" % o["prep_min"]
    if st == "picked" and not o.get("collected_at"):
        if not o.get("ready_at"):
            s = "مندوب التوصيل في طريقه الآن إلى المطعم لاستلام الطلب، وطلبك لسه بيتجهز." if role == "customer" else "جاري التجهيز، توجه إلى المطعم الآن"
        else:
            s = "مندوب التوصيل في طريقه الآن إلى المطعم لاستلام الطلب." if role == "customer" else "الأوردر جاهز"
    if st == "picked" and role == "courier" and o.get("collected_at"):
        s = "في الطريق للعميل"
    if st == "picked" and role in ("admin", "restaurant"):
        s = "في الطريق للعميل" if o.get("collected_at") else ("الطيار في طريقه الآن إلى المطعم لاستلام الطلب" if o.get("ready_at") else "بيتجهز (الطيار في طريقه الآن إلى المطعم لاستلام الطلب)")
        if role == "restaurant" and not o.get("collected_at"):
            s = "الطيار جاي ياخد الأوردر من عندكم" + (" (جاهز)" if o.get("ready_at") else " (جهّزه بسرعة)")
    o["status_ar"] = s
    return o


def sum_orders(rows):
    d = {"count": 0, "subtotal": 0.0, "fees": 0.0, "discount_owner": 0.0, "discount_rest": 0.0, "total": 0.0, "svc": 0.0, "delv_comm": 0.0, "commission": 0.0}
    for o in rows:
        d["count"] += 1
        d["subtotal"] += o["subtotal"] or 0
        d["fees"] += o["fee"] or 0
        d["total"] += o["total"] or 0
        d["svc"] += o.get("svc_amt") or 0
        d["delv_comm"] += o.get("delv_comm_amt") or 0
        d["commission"] += o.get("commission_amt") or 0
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


IMG_RE = re.compile(r"data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+")


def lim(v, n, what="النص"):
    t = str(v if v is not None else "").strip()
    if len(t) > n:
        bad("%s أطول من %d حرف (كتبت %d). اختصره" % (what, n, len(t)))
    return t


def bad(msg, code=400):
    raise Err(code, msg)


FAILS = {}
LOCK_N, LOCK_WIN, LOCK_S = 5, 600, 300
REPLACED = {}  # tokens dropped by a newer login, so the old device gets a clear message instead of a silent logout
SESS_DAYS = int(os.environ.get("SESS_DAYS", 30))  # idle session expiry (days); a request from the device counts as activity


def PIN_ON():
    """customer PIN is enforced only after the customer app that asks for it is deployed (setting pin_required = 1)"""
    try:
        return str(setting("pin_required") or "0").strip() == "1"
    except Exception:
        return False


def sess_touch(tok, uid):
    """False = idle too long (expired). Pre-feature tokens get a row on first sight and keep working."""
    tn = now()
    r = db.one("select seen from sess where token=?", (tok,))
    if r:
        sv = int(r["seen"] or 0)
        if sv and tn - sv > SESS_DAYS * 86400:
            return False
        if tn - sv < 6 * 3600:
            return True
    db.q("insert into sess(token,uid,seen) values(?,?,?) on conflict(token) do update set seen=excluded.seen, uid=excluded.uid", (tok, uid, tn))
    return True


AR_DIGITS = str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9",
                          "01234567890123456789")


def ar_digits(x):
    """normalise Arabic-Indic / Persian digits to ASCII so PIN entry works on Arabic keyboards"""
    return str(x if x is not None else "").translate(AR_DIGITS)


def pin_set(uid, pin):
    s = secrets.token_hex(8)
    db.q("update users set pin=?, pin_salt=? where id=?", (h(pin, s), s, uid))


SESSREV = {}  # tokens cut off by a PIN change/reset: the old device gets "session ended" instead of a silent logout


def revoke_others(uid, keep=None):
    """drop every token of this account except keep (None = all): used when the PIN changes or the admin resets it"""
    r = db.one("select token from users where id=?", (uid,))
    old = [x for x in ((r or {}).get("token") or "").split() if tok_ok(x)]
    kept = [x for x in old if keep and x == keep]
    tn = time.time()
    for x in old:
        if x not in kept:
            SESSREV[x] = tn
            TOKC.pop(x, None)
            TOKU.pop(x, None)
    if len(SESSREV) > 5000:
        SESSREV.clear()
    db.q("update users set token=? where id=?", (" ".join(kept), uid))
    db.q("delete from sess where uid=?" + (" and token<>?" if keep else ""), (uid, keep) if keep else (uid,))
    TOKC.clear()
    TOKU.clear()


PINFAIL = {}
PIN_LOCK_SECS = 1800  # 5 wrong PIN tries lock the account for 30 minutes from the last try


def _pin_lock_load():
    # persisted in the existing settings table (key pin_lock, JSON) so a restart does not clear the lock
    try:
        r = db.one("select v from settings where k='pin_lock'")
        return json.loads(r["v"]) if r and r["v"] else {}
    except Exception:
        return {}


def _pin_lock_save(d):
    try:
        db.q("insert into settings(k,v) values('pin_lock',?) on conflict(k) do update set v=excluded.v", (json.dumps(d),))
        db.commit()
        SETC["d"] = {}
        SETC["t"] = 0.0
    except Exception:
        pass


def pin_clear(key):
    PINFAIL.pop(key, None)
    d = _pin_lock_load()
    if key in d:
        d.pop(key, None)
        _pin_lock_save(d)


def pin_throttle(key):
    tn = time.time()
    d = _pin_lock_load()
    fl = [x for x in (d.get(key) or PINFAIL.get(key, [])) if tn - x < PIN_LOCK_SECS]
    if len(fl) >= 5 and tn - fl[-1] < PIN_LOCK_SECS:
        left = int(PIN_LOCK_SECS - (tn - fl[-1]))
        bad("محاولات غلط كتير، جرّب تاني بعد %d دقيقة" % max(1, (left + 59) // 60), 429)
    return fl


def pin_mark(key, fl):
    fl.append(time.time())
    fl = fl[-5:]
    PINFAIL[key] = fl
    d = _pin_lock_load()
    d[key] = fl
    _pin_lock_save(d)
    if len(PINFAIL) > 5000:
        PINFAIL.clear()


GUESTIP = {}
GUEST_N = int(os.environ.get("GUEST_N", 20))  # max /api/guest calls per 10 min per network


def guest_rate(ip):
    # only WRONG PIN attempts are counted (a customer opening the app many times is not a wrong attempt)
    tn = time.time()
    a = [x for x in GUESTIP.get(ip, []) if tn - x < 600]
    if len(a) >= GUEST_N:
        GUESTIP[ip] = a
        bad("محاولات غلط كتير، جرّب تاني بعد %d دقيقة" % max(1, int((600 - (tn - a[-1])) // 60) + 1), 429)


def guest_fail(ip):
    tn = time.time()
    a = [x for x in GUESTIP.get(ip, []) if tn - x < 600]
    a.append(tn)
    GUESTIP[ip] = a
    if len(GUESTIP) > 5000:
        GUESTIP.clear()
DISC_ABSURD = float(os.environ.get("DISC_ABSURD", 200))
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
GUESTN = {}  # ip -> [timestamps] of new guest accounts
GUEST_MAX, GUEST_WIN = 10, 3600


def client_ip(handler):
    h = handler.headers
    xf = [x.strip() for x in (h.get("X-Forwarded-For") or "").split(",") if x.strip()]
    ip = xf[-1] if xf else ""  # the last entry is the one the platform proxy added (the earlier ones can be forged by the client)
    return (ip or handler.client_address[0])[:64]


NEWACC = {}


def ip_budget(kind, n, win):
    """fix1: at most n hits per window per network address (mobile networks share addresses, so n is generous)"""
    ip = getattr(TL, "ip", "") or "?"
    tn = time.time()
    k = (kind, ip)
    l = [x for x in NEWACC.get(k, []) if tn - x < win]
    if len(l) >= n:
        NEWACC[k] = l
        bad("طلبات كتير من نفس الشبكة. جرّب كمان شوية", 429)
    l.append(tn)
    NEWACC[k] = l
    if len(NEWACC) > 5000:
        NEWACC.clear()


NEWACC_ALL = []


def global_budget(n, win):
    tn = time.time()
    NEWACC_ALL[:] = [x for x in NEWACC_ALL if tn - x < win]
    if len(NEWACC_ALL) >= n:
        bad("الخدمة مشغولة دلوقتي. جرّب كمان شوية", 429)
    NEWACC_ALL.append(tn)


def phone_norm(x):
    return re.sub(r"\D", "", str(x or ""))[-10:]


def courier_ph_check(ph, skip_id=0):
    """admin courier phone: empty is fine; otherwise a real Egyptian mobile (11 digits, 01...) that no other courier already uses."""
    if not ph:
        return
    dg = re.sub(r"\D", "", ph)
    if dg.startswith("0020"):
        dg = "0" + dg[4:]
    elif dg.startswith("20") and len(dg) == 12:
        dg = "0" + dg[2:]
    if len(dg) != 11 or not dg.startswith("01"):
        bad("رقم التليفون غير صحيح")
    for x in db.q("select id,contact from users where role='courier' and contact<>''"):
        if int(x["id"]) != int(skip_id or 0) and phone_norm(x["contact"]) == phone_norm(dg):
            bad("الرقم مستخدم بالفعل")


def login_ok(phone, pw, role, cphone=""):
    tn = time.time()
    ip = getattr(TL, "ip", "") or "?"
    ipl = [x for x in IPFAIL.get(ip, []) if tn - x < max(IP_WIN, IP_LOCK)]
    if len([x for x in ipl if tn - x < IP_WIN]) >= IP_N and tn - ipl[-1] < IP_LOCK:
        IPFAIL[ip] = ipl
        bad("محاولات كثيرة غير صحيحة. برجاء المحاولة بعد %d دقيقة" % max(1, int((IP_LOCK - (tn - ipl[-1])) // 60) + 1), 429)
    fk = phone + "|" + ip
    fl = [x for x in FAILS.get(fk, []) if tn - x < LOCK_WIN]
    if len(fl) >= LOCK_N and tn - fl[-1] < LOCK_S:
        FAILS[fk] = fl
        bad("محاولات كثيرة غير صحيحة. برجاء المحاولة بعد %d دقائق" % max(1, int((LOCK_S - (tn - fl[-1])) // 60) + 1), 429)
    u = db.one("select * from users where phone=?", (phone,))
    if not u or not secrets.compare_digest(str(u["pw"]), h(pw, u["salt"])) or not u["active"] or (role and u["role"] != role):
        fl.append(tn)
        FAILS[fk] = fl[-LOCK_N:]
        ipl.append(tn)
        IPFAIL[ip] = ipl[-IP_N:]
        if len(IPFAIL) > 5000:
            IPFAIL.clear()
        if len(FAILS) > 5000:
            FAILS.clear()
        bad("الكود غلط أو الحساب موقوف", 401)
    if u["role"] == "courier" and phone_norm(u.get("contact")) and phone_norm(cphone) != phone_norm(u.get("contact")):
        fl.append(tn)
        FAILS[fk] = fl[-LOCK_N:]
        bad("اكتب رقم التليفون المسجل مع الكود", 401)
    FAILS.pop(fk, None)
    t = secrets.token_hex(16)
    keep = {"restaurant": 3, "admin": 2}.get(u["role"], 1)
    old = [x for x in (u["token"] or "").split() if tok_ok(x)]
    kept = (old + [t])[-keep:]
    for _x in old:
        if _x not in kept:
            REPLACED[_x] = tn
    if len(REPLACED) > 5000:
        REPLACED.clear()
    db.q("update users set token=? where id=?", (" ".join(kept), u["id"]))
    return {"token": t, "name": u["name"], "role": u["role"]}


def rest_pv():
    return {x["rest_id"]: x["pv"] for x in db.q("select rest_id, pv from rest_photos")}


def clean_promo(v):
    t = re.sub(r"[\x00-\x1f\x7f<>]", " ", str(v or ""))
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > 40:
        bad("الإعلان أطول من 40 حرف (كتبت %d). اختصره" % len(t))
    return t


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
ACC_MAX_M = float(os.environ.get("T_ACC_MAX", 800))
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
    _lk = locked_set()
    wd = set(x["courier_id"] for x in db.q("select courier_id from order_events where order_id=? and kind='released'", (o["id"],)))
    act = {x["courier_id"]: x["n"] for x in db.q("select courier_id, count(*) as n from orders where status='picked' and courier_id is not null group by courier_id")}
    for c in db.q("select l.uid,l.lat,l.lng,l.ts from courier_loc l join users u on u.id=l.uid where u.active=1 and u.role='courier' and l.seen>=?", (now() - FRESH_S,)):
        if c["uid"] in done or c["uid"] in wd:
            continue
        if c["uid"] in _lk and (o.get("pay_method") or "cash") == "cash":
            continue
        if act.get(c["uid"], 0) >= MAXACT:
            continue
        fix = has and c["lat"] is not None and c["ts"] >= now() - FRESH_S
        d = hav(r["lat"], r["lng"], c["lat"], c["lng"]) if fix else None
        cands.append((0 if fix else 1, d if d is not None else 0, c["uid"], d))
    cands.sort()
    return cands[0] if cands else None


SHIFTS = ["12 بالليل لـ 8 الصبح", "8 الصبح لـ 4 العصر", "4 العصر لـ 12 بالليل"]


FACE_THR_DEF = 0.5
FACE_TRIES_DEF = 10


def face_thr():
    try:
        return float(setting("face_thr") or FACE_THR_DEF)
    except Exception:
        return FACE_THR_DEF


def face_tries():
    try:
        return max(1, min(50, int(setting("face_tries") or FACE_TRIES_DEF)))
    except Exception:
        return FACE_TRIES_DEF


def face_row(uid):
    return db.one("select * from face where uid=?", (uid,))


def face_vec(uid):
    r = face_row(uid)
    if not r or not r.get("vec"):
        return None
    try:
        v = [float(x) for x in str(r["vec"]).split(",")]
        return v if len(v) >= 64 else None
    except Exception:
        return None


def face_vecs(uid):
    """all enrollment prints of a courier (new multi-shot enrollment). empty list for the old single-print enrollment."""
    out = []
    for r in db.q("select vec from face_set where uid=? order by id", (uid,)):
        try:
            v = [float(x) for x in str(r["vec"]).split(",")]
            if len(v) >= 64:
                out.append(v)
        except Exception:
            pass
    return out


def face_score(vec, refs):
    """distance of one shot to the enrollment set: mean of the 3 closest prints (one lucky print cannot pass alone)."""
    ds = sorted(face_dist(vec, r) for r in refs)
    k = min(3, len(ds))
    return sum(ds[:k]) / k if k else 9.9


def face_parse_vecs(raw, lo, hi):
    if not isinstance(raw, list) or not (lo <= len(raw) <= hi):
        return None
    out = []
    for x in raw:
        try:
            v = [float(y) for y in x]
        except Exception:
            return None
        if len(v) < 64 or len(v) > 512 or any(y != y or abs(y) > 100 for y in v):
            return None
        out.append(v)
    if len(set(len(v) for v in out)) != 1:
        return None
    return out


def face_dist(a, b):
    if not a or not b or len(a) != len(b):
        return 9.9
    return sum((x - y) * (x - y) for x, y in zip(a, b)) ** 0.5


def face_fails_today(uid):
    return (db.one("select count(*) as n from face_try where uid=? and ok=0 and kind='check' and ts>=?", (uid, day_start())) or {}).get("n") or 0


def face_state(uid):
    v = face_vec(uid)
    f = face_fails_today(uid)
    lim = face_tries()
    ut = int(setting("face_unl_%d" % uid) or 0)
    fa = f
    if ut and ut >= day_start():
        fa = (db.one("select count(*) as n from face_try where uid=? and ok=0 and kind='check' and ts>=?", (uid, ut)) or {}).get("n") or 0
    return {"enrolled": bool(v), "thr": face_thr(), "tries": lim, "fails_today": f, "left": max(0, lim - fa), "locked": bool(v) and fa >= lim}


def face_mark(uid):
    if duty_row(uid):
        db.q("update duty set face_ok_at=? where uid=?", (now(), uid))
    else:
        db.q("insert into duty(uid,on_at,off_at,off_by,end_at,face_ok_at) values(?,?,?,?,?,?)", (uid, 0, 0, "", 0, now()))


def face_log(uid, dist, ok, kind, device, ms, shots=0, passed=0, why=""):
    db.q("insert into face_try(uid,ts,dist,ok,kind,device,ms,shots,passed,why) values(?,?,?,?,?,?,?,?,?,?)",
         (uid, now(), float(dist), 1 if ok else 0, str(kind)[:20], str(device)[:160], int(ms or 0), int(shots or 0), int(passed or 0), str(why)[:30]))


def shift_defs(active_only=True):
    """the shift definitions, editable from the admin. seeds the 00-08 / 08-16 / 16-24 defaults once."""
    if not db.one("select 1 as x from shift_defs"):
        for a, b, lb in ((0, 8, "12 بالليل لـ 8 الصبح"), (8, 16, "8 الصبح لـ 4 العصر"), (16, 24, "4 العصر لـ 12 بالليل")):
            db.q("insert into shift_defs(start_h,end_h,label,active,updated) values(?,?,?,1,?)", (a, b, lb, now()))
        db.commit()
    q = "select id,start_h,end_h,label,active from shift_defs" + (" where active=1" if active_only else "") + " order by start_h, id"
    return db.q(q)


def hh(h):
    h = int(h) % 24
    ap = "الصبح" if 4 <= h < 12 else ("الظهر" if h == 12 else ("العصر" if 12 < h < 18 else ("بالليل" if h >= 18 else "بالليل")))
    x = h % 12 or 12
    return "%d %s" % (x, ap)


def shift_label(d):
    if not d:
        return ""
    return d["label"] or ("%s لـ %s" % (hh(d["start_h"]), hh(d["end_h"])))


def def_label(d):
    return shift_label(d) or "نوبة العمل"


def def_by_id(did):
    try:
        did = int(did)
    except Exception:
        return None
    return db.one("select id,start_h,end_h,label,active from shift_defs where id=?", (did,))


def def_at_start(h):
    try:
        h = int(h) % 24
    except Exception:
        return None
    for d in shift_defs(True):
        if int(d["start_h"]) % 24 == h:
            return d
    return None


def def_hours(d):
    s0, e0 = int(d["start_h"]) % 24, int(d["end_h"]) % 24
    return s0, ((e0 - s0) % 24 or 24)


def def_span(d, day):
    """(start_ts, end_ts) of def d on the given YYYY-MM-DD; a shift crossing midnight ends on the next day."""
    s0, ln = def_hours(d)
    base = int(datetime.strptime(str(day)[:10] + " 00:00", "%Y-%m-%d %H:%M").replace(tzinfo=CAIRO).timestamp())
    st0 = base + s0 * 3600
    return st0, st0 + ln * 3600


def cur_def():
    h = cairo_now().hour
    for d in shift_defs(True):
        s0, e0 = int(d["start_h"]) % 24, int(d["end_h"]) % 24
        if s0 == e0:
            continue
        if (s0 < e0 and s0 <= h < e0) or (s0 > e0 and (h >= s0 or h < e0)):
            return d
    return def_at_start(h // 8 * 8)


def pick_row(uid, day):
    return db.one("select * from shifts where uid=? and day=?", (uid, day))


def pick_def(uid, day):
    r = pick_row(uid, day)
    if not r:
        return None
    try:
        if int(r["shift"]) < 0:
            return None
    except Exception:
        pass
    did = 0
    try:
        did = int(r["def_id"] or 0)
    except Exception:
        did = 0
    d = def_by_id(did) if did else None
    if d:
        return d
    try:
        return def_at_start(int(r["shift"]) * 8)
    except Exception:
        return None


def pick_set(uid, day, d0):
    t = now()
    row = pick_row(uid, day)
    did = int(d0["id"])
    idx = (int(d0["start_h"]) % 24) // 8
    if row:
        db.q("update shifts set shift=?, def_id=?, chosen_at=?, alerts=0, last_alert=0, soon=0 where id=?", (idx, did, t, row["id"]))
    else:
        db.insert("insert into shifts(uid,day,shift,def_id,chosen_at,soon) values(?,?,?,?,?,0)", (uid, day, idx, did, t))


def pick_clear(uid, day):
    row = pick_row(uid, day)
    if row:
        db.q("update shifts set shift=-1, def_id=0, chosen_at=0, soon=0 where id=?", (row["id"],))


def _q1(dd, k, dv=""):
    v = dd.get(k)
    if isinstance(v, list):
        v = v[0] if v else ""
    return str(v if v is not None else dv) or dv


def cur_shift():
    d = cur_def()
    return (int(d["start_h"]) % 24) // 8 if d else cairo_now().hour // 8


def today_str():
    return cairo_now().strftime("%Y-%m-%d")


def shift_start_ts(sh):
    return day_start() + sh * 8 * 3600


def courier_shift(uid):
    d = pick_def(uid, today_str())
    return (int(d["start_h"]) % 24) // 8 if d else None


def in_shift(uid):
    """continuous 8-hour shifts: there is no booked schedule any more, so nobody is ever 'outside' a shift."""
    return True
    d = pick_def(uid, today_str())
    c = cur_def()
    return bool(d and c and int(d["id"]) == int(c["id"]))


def duty_row(uid):
    return db.one("select on_at,off_at,off_by,end_at,al30,al15,face_ok_at from duty where uid=?", (uid,))


def shift_end_after(ts):
    """end (unix ts) of the shift (from the admin definitions) that contains ts."""
    d = datetime.fromtimestamp(ts, CAIRO)
    h = d.hour
    cd = None
    for x in shift_defs(True):
        s0, e0 = int(x["start_h"]) % 24, int(x["end_h"]) % 24
        if s0 == e0:
            continue
        if (s0 < e0 and s0 <= h < e0) or (s0 > e0 and (h >= s0 or h < e0)):
            cd = x
            break
    base = d.replace(hour=0, minute=0, second=0, microsecond=0)
    if cd:
        s0, ln = def_hours(cd)
        if s0 > h:
            base = base - timedelta(days=1)
        return int((base + timedelta(hours=s0 + ln)).timestamp())
    return int((base + timedelta(hours=(h // 8 + 1) * 8)).timestamp())


SHIFT_EARLY_S = 1800
SHIFT_LEN_S = 8 * 3600
CANCEL_S = 7200


def duty_end_for_start(uid, t):
    """end of the shift this start belongs to: the shift containing t; when t is within 30 min before the next shift and the courier picked that next shift, the next shift."""
    return int(t) + SHIFT_LEN_S  # continuous 8-hour shift: starts when the courier starts, any time of day


def duty_end(uid):
    """0 = no end (legacy / not on duty). existing open rows without end_at get it computed from the start time."""
    r = duty_row(uid)
    if not r or (r["on_at"] or 0) <= (r["off_at"] or 0):
        return 0
    return r["end_at"] or (int(r["on_at"]) + SHIFT_LEN_S)


def can_take(uid):
    """on duty AND the shift has not ended: only then new orders are assigned."""
    if not is_on_duty(uid):
        return False
    e = duty_end(uid)
    return e == 0 or now() < e


def duty_guard(t):
    """auto close at shift end once no active order is left; courier alerts 30 and 15 minutes before the end."""
    for r in db.q("select uid,on_at,off_at,end_at,al30,al15 from duty where on_at>off_at"):
        e = r["end_at"] or (int(r["on_at"]) + SHIFT_LEN_S)
        if t >= e:
            hold("courier", r["uid"])  # do not auto-close while a take for this courier is committing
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


def duty_off_by(uid):
    r = duty_row(uid)
    if r and (r["off_at"] or 0) > 0 and (r["off_at"] or 0) >= (r["on_at"] or 0):
        return r["off_by"] or "self"
    return ""


def duty_off_at(uid):
    r = duty_row(uid)
    if r and (r["off_at"] or 0) > 0 and (r["off_at"] or 0) >= (r["on_at"] or 0):
        return r["off_at"] or 0
    return 0


def duty_since(uid):
    r = duty_row(uid)
    return (r["on_at"] if r and (r["on_at"] or 0) > (r["off_at"] or 0) else 0)


def admin_closed(uid, t=None):
    """the admin closed this courier's shift and the shift window has not ended yet: he cannot start again until the admin reopens it."""
    _t = now() if t is None else t
    r = duty_row(uid) or {}
    if (r.get("off_by") or "") != "admin":
        return False
    if (r.get("off_at") or 0) < (r.get("on_at") or 0):
        return False
    return _t < int(r.get("end_at") or ((r.get("on_at") or 0) + SHIFT_LEN_S))


DEBT_LIMIT = float(os.environ.get("T_DEBT_LIMIT", 1000))
DEBT_WARN = float(os.environ.get("T_DEBT_WARN", 800))
DEBTC = {}


def debt_from():
    v = setting("debt_from")
    if not v:
        v = str(now())
        db.q("insert into settings(k,v) values(?,?)", ("debt_from", v))
        setc_clear()
        db.commit()
    return int(v)


def fee_setting(k):
    """MM: a money setting (0-1000, 2 decimals), missing or broken means 0."""
    try:
        return float(int(min(1000.0, max(0.0, float(setting(k) or 0))) + 0.5))  # whole pounds only, same number on all four screens
    except Exception:
        return 0.0


def pct_setting(k):
    """MM: a percentage setting (0-100), missing or broken means 0."""
    try:
        return min(100.0, max(0.0, float(setting(k) or 0)))
    except Exception:
        return 0.0


def listed_price(shop, pct):
    """MM: the price the customer sees = the shop price plus our commission on top, rounded to the nearest pound."""
    try:
        shop = float(shop or 0)
        pct = float(pct or 0)
    except Exception:
        return round(float(shop or 0), 2)
    if pct <= 0:
        return round(shop, 2)
    return float(int(shop + max(1, int(shop * pct / 100.0 + 0.5)) + 0.5)) if shop >= 1 else round(shop, 2)


def backfill_shop_price():
    """one-time: legacy items without a shop price keep their current price as the shop price (never coalesce while repricing)"""
    db.q("update items set shop_price=price where shop_price is null")


def debt_of(uid, fresh=False):
    c = DEBTC.get(uid)
    if c and not fresh and now() - c[0] < 20:
        return c[1]
    # MM (new money model): the courier pays the restaurant the full listed food price out of pocket and keeps his whole delivery fee.
    # He owes us the delivery-fee commission + the customer service fee he collected on cash orders; on transfer orders we owe him the fee minus the delivery commission.
    f = db.one("select coalesce(sum(case when coalesce(pay_method,'cash')='cash' then coalesce(delv_comm_amt,0)+coalesce(svc_amt,0)-case when discount_by='owner' then coalesce(discount,0) else 0 end else -(coalesce(fee,0)-coalesce(delv_comm_amt,0)) end),0) as s from orders where courier_id=? and status='delivered' and delivered_at>=?", (uid, debt_from()))["s"] or 0
    p = db.one("select coalesce(sum(amount),0) as s from cpay where uid=? and state='confirmed'", (uid,))["s"] or 0
    v = round(f - p, 2)
    DEBTC[uid] = (now(), v)
    return v


def cnote(uid, text, kind="msg"):
    db.q("insert into cnotes(uid,text,ts,kind) values(?,?,?,?)", (uid, str(text)[:400], now(), kind))


def debt_locked(uid):
    r = db.one("select locked from cdebt where uid=?", (uid,))
    if r and r["locked"]:
        try:
            if debt_of(uid, True) <= 0:  # the debt is paid off: clear the stale lock
                db.q("update cdebt set locked=0, warned=0 where uid=?", (uid,))
                db.commit()
                return False
        except Exception:
            pass
        return True
    return False


def debt_check(uid):
    """after every cash delivery: warn at 800, lock at 1000 (new cash orders stop; online-paid orders keep coming)."""
    d = debt_of(uid, True)
    st = db.one("select * from cdebt where uid=?", (uid,))
    if not st:
        db.q("insert into cdebt(uid) values(?)", (uid,))
        st = {"locked": 0, "warned": 0}
    if d >= DEBT_LIMIT and not st["locked"]:
        db.q("update cdebt set locked=1, locked_at=?, warned=1 where uid=?", (now(), uid))
        cnote(uid, "وصلت للحد (%d جنيه عمولة توصيل ورسوم خدمة). مش هتجيلك أوردرات كاش لحد ما تسدد من تبويب الدفعات. الأوردرات اللي مدفوعة أونلاين لسه هتوصلك." % DEBT_LIMIT, "debt")
    elif d >= DEBT_WARN and not st["warned"]:
        db.q("update cdebt set warned=1 where uid=?", (uid,))
        cnote(uid, "تنبيه: عليك %d جنيه عمولة توصيل ورسوم خدمة. عند %d جنيه الأوردرات الكاش هتقف. ادفع من تبويب الدفعات." % (round(d), DEBT_LIMIT), "debt")
    elif d < DEBT_WARN and st["warned"] and not st["locked"]:
        db.q("update cdebt set warned=0 where uid=?", (uid,))
    db.commit()


# ==== COMMISSION BLOCK: restaurant balance helper ====
def income_obj(since=None):
    """admin income for a window: the same four sums the profit card uses (restaurant commission +
    delivery commission + service fee - the discount the owner carried). since=None means every
    delivered order; a timestamp means delivered_at >= since."""
    _q = ("select coalesce(sum(commission_amt),0) as c, coalesce(sum(delv_comm_amt),0) as d, "
          "coalesce(sum(svc_amt),0) as s, "
          "coalesce(sum(case when discount_by='owner' then discount else 0 end),0) as o "
          "from orders where status='delivered'")
    if since is None:
        _r = db.one(_q) or {}
    else:
        _r = db.one(_q + " and delivered_at>=?", (since,)) or {}
    return {"commission": round(float(_r.get("c") or 0), 2), "delv_comm": round(float(_r.get("d") or 0), 2),
            "svc": round(float(_r.get("s") or 0), 2), "disc_owner": round(float(_r.get("o") or 0), 2)}


def rest_balance(rid, nlist=30):
    """MM two-sided balance. Cash orders: the courier paid the restaurant the full food price, so the restaurant owes us its commission (cash_due).
    Transfer orders: the money came to us, so we owe the restaurant the food minus its commission (tr_owed). net > 0 means we owe the restaurant."""
    base = "subtotal - case when discount_by='restaurant' then coalesce(discount,0) else 0 end"
    cash = db.one("select count(*) as n, coalesce(sum(%s),0) as b, coalesce(sum(coalesce(commission_amt,0)),0) as c from orders where rest_id=? and status='delivered' and coalesce(pay_method,'cash')='cash'" % base, (rid,)) or {}
    tr = db.one("select count(*) as n, coalesce(sum(%s),0) as b, coalesce(sum(coalesce(commission_amt,0)),0) as c from orders where rest_id=? and status='delivered' and coalesce(pay_method,'cash')<>'cash'" % base, (rid,)) or {}
    _pp = db.one("select coalesce(sum(case when coalesce(dir,'to_rest')='to_rest' then amount else 0 end),0) as pt, coalesce(sum(case when coalesce(dir,'to_rest')<>'to_rest' then amount else 0 end),0) as pf from rpay where rid=?", (rid,)) or {}
    _pt, _pf = round(_pp.get("pt") or 0, 2), round(_pp.get("pf") or 0, 2)
    _cd = round((cash.get("c") or 0) - _pf, 2)
    _to = round(((tr.get("b") or 0) - (tr.get("c") or 0)) - _pt, 2)
    _net = round(_to - _cd, 2)
    out = {"pct": (db.one("select commission_pct from restaurants where id=?", (rid,)) or {}).get("commission_pct") or 0,
           "n": (cash.get("n") or 0) + (tr.get("n") or 0), "food": round((cash.get("b") or 0) + (tr.get("b") or 0), 2),
           "commission": round((cash.get("c") or 0) + (tr.get("c") or 0), 2),
           "cash_due": _cd, "tr_owed": _to, "paid_to": _pt, "paid_from": _pf, "net": _net,
           "owed": _to, "paid": _pt, "remaining": _net}
    if nlist:
        out["orders"] = [{"id": o["id"], "food": round(o["b"] or 0, 2), "pct": o.get("commission_pct") or 0, "commission": round(o.get("commission_amt") or 0, 2), "net": round((o["b"] or 0) - (o.get("commission_amt") or 0), 2), "at": o["delivered_at"], "pm": o.get("pay_method") or "cash"}
                         for o in db.q("select id, (%s) as b, commission_pct, commission_amt, delivered_at, pay_method from orders where rest_id=? and status='delivered' order by delivered_at desc limit %d" % (base, int(nlist)), (rid,))]
        out["pays"] = [{"amount": x["amount"], "ts": x["ts"], "dir": x.get("dir") or "to_rest", "note": x.get("note") or ""} for x in db.q("select amount, ts, dir, note from rpay where rid=? order by id desc limit 10", (rid,))]
    return out
# ==== END COMMISSION BLOCK ====


def dues_view(rid):
    """what the restaurant owes us (net < 0 in rest_balance), where it came from, our payment methods, and its transfer requests."""
    b = rest_balance(rid, 0)
    owe = round(max(-b["net"], 0), 2)
    cash = db.q("select id, (subtotal - case when discount_by='restaurant' then coalesce(discount,0) else 0 end) as food, commission_pct as pct, coalesce(commission_amt,0) as c, delivered_at as at from orders where rest_id=? and status='delivered' and coalesce(pay_method,'cash')='cash' and coalesce(commission_amt,0)>0 order by delivered_at desc limit 40", (rid,))
    reqs = [{"id": x["id"], "amount": round(x["amount"], 2), "ts": x["ts"], "state": x["state"], "note": x["note"] or "", "method": x["method"] or "", "done_at": x["done_at"]}
            for x in db.q("select id, amount, ts, state, note, method, done_at from rpay_req where rid=? order by id desc limit 20", (rid,))]
    hist = [{"amount": round(x["amount"], 2), "ts": x["ts"], "dir": x.get("dir") or "to_rest", "note": x.get("note") or ""} for x in db.q("select amount, ts, dir, note from rpay where rid=? order by id desc limit 30", (rid,))]
    return {"owe": owe, "cash_due": b["cash_due"], "tr_owed": b["tr_owed"], "paid_from": b["paid_from"], "paid_to": b["paid_to"], "net": b["net"], "pct": b["pct"],
            "orders": [{"id": o["id"], "food": round(o["food"] or 0, 2), "pct": o["pct"] or 0, "commission": round(o["c"], 2), "at": o["at"]} for o in cash],
            "reqs": reqs, "hist": hist,
            "methods": {"on": setting("pay_on"), "vf": setting("pay_vf"), "ip": setting("pay_ip"), "name": setting("pay_name")}}


def wp(x):
    """whole pounds (half up) for every courier-facing amount"""
    try:
        return int(math.floor(float(x or 0) + 0.5))
    except Exception:
        return 0


def debt_view(uid):
    d = debt_of(uid)
    # MM: extra numbers for the courier screen — cash collected, the delivery commission and the service fees he collected for us, his own fees, and what we owe him on transfer orders
    _x = db.one("select coalesce(sum(case when coalesce(pay_method,'cash')='cash' then total else 0 end),0) as cash, coalesce(sum(case when coalesce(pay_method,'cash')='cash' then coalesce(delv_comm_amt,0) else 0 end),0) as comm, coalesce(sum(case when coalesce(pay_method,'cash')='cash' then coalesce(svc_amt,0) else 0 end),0) as svc, coalesce(sum(case when coalesce(pay_method,'cash')='cash' then (%s) else 0 end),0) as food, coalesce(sum(fee),0) as fees, coalesce(sum(case when coalesce(pay_method,'cash')<>'cash' then coalesce(fee,0)-coalesce(delv_comm_amt,0) else 0 end),0) as online_net, count(*) as n from orders where courier_id=? and status='delivered' and delivered_at>=?" % "subtotal - case when discount_by='restaurant' then coalesce(discount,0) else 0 end", (uid, debt_from())) or {}
    _p = db.one("select coalesce(sum(amount),0) as s from cpay where uid=? and state='confirmed'", (uid,))["s"] or 0
    return {"debt": wp(max(d, 0)), "credit": wp(max(-d, 0)), "limit": int(DEBT_LIMIT), "warn": int(DEBT_WARN), "locked": debt_locked(uid),
            "cash": wp(_x.get("cash")), "comm": wp(_x.get("comm")), "svc": wp(_x.get("svc")), "food": wp(_x.get("food")),
            "fees": wp(_x.get("fees")), "online_net": wp(_x.get("online_net")), "n": _x.get("n") or 0, "settled": wp(_p)}


def debt_bulk():
    """one pass over all couriers (a few queries instead of ~4 per courier): uid -> same dict debt_view returns"""
    df = debt_from()
    o = {}
    for x in db.q("select courier_id as u, coalesce(sum(case when coalesce(pay_method,'cash')='cash' then coalesce(delv_comm_amt,0)+coalesce(svc_amt,0)-case when discount_by='owner' then coalesce(discount,0) else 0 end else -(coalesce(fee,0)-coalesce(delv_comm_amt,0)) end),0) as f, coalesce(sum(case when coalesce(pay_method,'cash')='cash' then total else 0 end),0) as cash, coalesce(sum(case when coalesce(pay_method,'cash')='cash' then coalesce(delv_comm_amt,0) else 0 end),0) as comm, coalesce(sum(case when coalesce(pay_method,'cash')='cash' then coalesce(svc_amt,0) else 0 end),0) as svc, coalesce(sum(fee),0) as fees, count(*) as n from orders where courier_id is not null and status='delivered' and delivered_at>=? group by courier_id", (df,)):
        o[x["u"]] = x
    pp = {x["uid"]: (x["s"] or 0) for x in db.q("select uid, coalesce(sum(amount),0) as s from cpay where state='confirmed' group by uid")}
    lk = locked_set()
    out = {}
    for uid in set(list(o.keys()) + list(pp.keys()) + list(lk)):
        x = o.get(uid) or {}
        p = pp.get(uid, 0)
        d = round((x.get("f") or 0) - p, 2)
        out[uid] = {"debt": max(d, 0), "credit": max(-d, 0), "limit": int(DEBT_LIMIT), "warn": int(DEBT_WARN), "locked": uid in lk,
                    "cash": round(x.get("cash") or 0, 2), "comm": round(x.get("comm") or 0, 2), "svc": round(x.get("svc") or 0, 2),
                    "fees": round(x.get("fees") or 0, 2), "n": x.get("n") or 0, "settled": round(p, 2)}
    return out


def debt_zero():
    return {"debt": 0, "credit": 0, "limit": int(DEBT_LIMIT), "warn": int(DEBT_WARN), "locked": False, "cash": 0, "comm": 0, "svc": 0, "fees": 0, "n": 0, "settled": 0}


def rest_bulk():
    """all restaurants' balances in 2 queries: rid -> {n, b, c, cb, cc, tn} plus rpay totals by direction"""
    base = "subtotal - case when discount_by='restaurant' then coalesce(discount,0) else 0 end"
    o = {x["r"]: x for x in db.q("select rest_id as r, count(*) as n, coalesce(sum(%s),0) as b, coalesce(sum(coalesce(commission_amt,0)),0) as c, coalesce(sum(case when coalesce(pay_method,'cash')='cash' then coalesce(commission_amt,0) else 0 end),0) as cc, coalesce(sum(case when coalesce(pay_method,'cash')='cash' then %s else 0 end),0) as cb, coalesce(sum(case when coalesce(pay_method,'cash')<>'cash' then %s - coalesce(commission_amt,0) else 0 end),0) as tn from orders where status='delivered' group by rest_id" % (base, base, base))}
    pp = {x["r"]: x for x in db.q("select rid as r, coalesce(sum(case when coalesce(dir,'to_rest')='to_rest' then amount else 0 end),0) as pt, coalesce(sum(case when coalesce(dir,'to_rest')<>'to_rest' then amount else 0 end),0) as pf from rpay group by rid")}
    return o, pp


def locked_set():
    return set(x["uid"] for x in db.q("select uid from cdebt where locked=1"))


AREAS = ("بني سويف", "الشرق")
DEF_AREA = "بني سويف"
CROSS_S = int(os.environ.get("T_CROSS", 600))


def order_area(o):
    a = (o.get("area") or "").strip()
    if a:
        return a
    r = db.one("select area from restaurants where id=?", (o.get("rest_id"),))
    return ((r or {}).get("area") or DEF_AREA).strip() or DEF_AREA


def area_gap(o):
    """text for the admin when couriers are online but none is in the order's area (before the cross-area time)"""
    if now() - (o.get("accepted_at") or o.get("created") or now()) >= CROSS_S:
        return ""
    oa = order_area(o)
    on = [(x["area"] or DEF_AREA) for x in db.q("select u.area from courier_loc l join users u on u.id=l.uid where u.active=1 and u.role='courier' and l.seen>=?", (now() - FRESH_S,))]
    if on and oa not in on:
        return "مفيش طيار أونلاين في منطقة %s. الأوردر مستني، وبعد %d دقايق من قبوله هيتسند لأقرب طيار من منطقة تانية" % (oa, CROSS_S // 60)
    return ""


def pick_courier(o):
    """nearest ONLINE courier (ping within FRESH_S) with fewer than MAXACT active orders, never one the order was pulled from.
    couriers inside their shift come first; if nobody is in shift, the nearest online one is used and flagged. returns (uid, dist, name, outside) or None."""
    _oa = order_area(o)
    _cross = now() - (o.get("accepted_at") or o.get("created") or now()) >= CROSS_S
    r = db.one("select lat,lng from restaurants where id=?", (o["rest_id"],))
    has = bool(r and r["lat"] is not None and r["lng"] is not None)
    wd = set(x["courier_id"] for x in db.q("select courier_id from order_events where order_id=? and kind='released'", (o["id"],)))
    act = {x["courier_id"]: x["n"] for x in db.q("select courier_id, count(*) as n from orders where status='picked' and courier_id is not null group by courier_id")}
    cands = []
    _lk = locked_set()
    for c in db.q("select l.uid,l.lat,l.lng,l.ts,u.name,u.area from courier_loc l join users u on u.id=l.uid where u.active=1 and u.role='courier' and l.seen>=?", (now() - FRESH_S,)):
        if c["uid"] in wd or act.get(c["uid"], 0) >= MAXACT or not can_take(c["uid"]):
            continue
        if not _cross and ((c.get("area") or DEF_AREA) != _oa):
            continue  # other area: only after CROSS_S
        if c["uid"] in _lk and (o.get("pay_method") or "cash") == "cash":
            continue  # debt limit reached: online-paid orders only
        if c["lat"] is None or c["lng"] is None or (c["ts"] or 0) < now() - FIXFRESH_S:
            continue  # location not working / last valid fix older than 60 s: skip this courier, the order goes to another one or waits
        fix = has and c["lat"] is not None and c["ts"] >= now() - FRESH_S
        d = hav(r["lat"], r["lng"], c["lat"], c["lng"]) if fix else None
        _pd = pick_def(c["uid"], today_str())
        _cd = cur_def()
        ins = bool(_pd and _cd and int(_pd["id"]) == int(_cd["id"]))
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
    hold("courier", nx[0])  # keep the MAXACT count and the assignment atomic against a parallel take
    if active_count(nx[0]) >= MAXACT:
        return False  # picked while a parallel take was committing: leave the order for the next guard round
    db.q("update orders set status='picked', courier_id=?, picked_at=? where id=? and status in ('accepted','ready') and courier_id is null", (nx[0], now(), o["id"]))
    if db.last_count != 1:
        return False
    ev(o, "picked", SYSTEM, note="auto", cid_=nx[0], cname_=nx[2])
    VER[0] = int(time.time() * 1000)
    return True


FIXFRESH_S = int(os.environ.get("T_FIXFRESH", 60))
NOCOUR_S = int(os.environ.get("T_NOCOUR", 120))
PICK_WARN_S = int(os.environ.get("T_PICK_WARN", 600))
PICK_AUTO_S = int(os.environ.get("T_PICK_AUTO", 900))
LATE_S = int(os.environ.get("T_LATE", 2400))
LOCOFF_S = int(os.environ.get("T_LOCOFF", 90))
LOCOFF_V_S = int(os.environ.get("T_LOCOFF_V", 150))
GATE_M = float(os.environ.get("T_GATE_M", 150))
TRACK_CACHE = {}
BADPING = {}
LOCHIST = {}
STATIC_CACHE = {}
GATE_CUST_M = float(os.environ.get("T_GATE_CUST_M", 150))
MAX_ORDER_KM = float(os.environ.get("T_MAX_ORDER_KM", 40))
OFFLINE_NEAR_M = float(os.environ.get("T_OFFLINE_NEAR_M", 500))
VIOL_AR = {"late": "تأخير", "ignored": "تجاهل أوردر", "disconnect": "قطع الاتصال وهو شايل أوردر", "absent": "غياب عن نوبة العمل", "location_off": "قفل الموقع وهو شايل أوردر"}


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


def accept_loc(uid, lat, lng, acc, t):
    """validate one courier fix (bounds, speed, continuity) and store it; used by the ping and by order actions carrying a fresh fix"""
    if lat is not None and lng is not None and not (21 <= lat <= 32 and 24 <= lng <= 37):
        lat = lng = None
    if lat is not None and lng is not None and acc is not None and acc > ACC_MAX_M:
        lat = lng = None  # a cell-tower style fix (hundreds of metres to km off) must not rank couriers or pass the arrival gate: counts as alive, not located
    if lat is not None and lng is not None:
        _pl = db.one("select lat,lng,ts from courier_loc where uid=?", (uid,))
        if _pl and _pl["lat"] is not None and t - _pl["ts"] < 600:
            _dt = max(t - _pl["ts"], 1)
            if hav(_pl["lat"], _pl["lng"], lat, lng) / _dt * 3600 > 250:  # more than 250 km/h: fake or glitch
                BADPING[uid] = BADPING.get(uid, 0) + 1
                if BADPING[uid] < 3:
                    lat = lng = None
                else:
                    BADPING[uid] = 0  # 3 in a row: the new position is the real one
            else:
                BADPING[uid] = 0
    if lat is not None and lng is not None:
        _an = STILL.get(uid)
        if _an is None or hav(_an[0], _an[1], lat, lng) > STILL_R_KM:
            STILL[uid] = [lat, lng, t]
        _h = LOCHIST.setdefault(uid, [])
        _h.append((t, lat, lng, acc or 0))
        if len(_h) > 90:
            del _h[:len(_h) - 90]
        db.q("update courier_loc set lat=?, lng=?, acc=?, ts=?, seen=? where uid=?", (lat, lng, acc, t, t, uid))
        if db.last_count != 1:
            db.q("insert into courier_loc(uid,lat,lng,acc,ts,seen) values(?,?,?,?,?,?)", (uid, lat, lng, acc, t, t))
    else:
        db.q("update courier_loc set seen=? where uid=?", (t, uid))
        if db.last_count != 1:
            db.q("insert into courier_loc(uid,seen) values(?,?)", (uid, t))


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
    return (m <= (GATE_M if kind == "rest" else GATE_CUST_M) + slack), int(round(m)), "far"


def gate_info_at(o, l, rl):
    """the same decision as gate_info(), but from the courier's and the restaurants' rows already
    loaded for this request, so a courier board does not run two extra queries per order."""
    t = now()
    if o.get("collected_at"):
        tl, tg = o.get("lat"), o.get("lng")
    else:
        r = rl.get(o["rest_id"]) or {}
        tl, tg = r.get("lat"), r.get("lng")
    if tl is None or tg is None:
        return None, None, "nopt"
    if l.get("lat") is None or not l.get("ts") or l["ts"] < t - FRESH_S:
        return False, None, "noloc"
    m = hav(l["lat"], l["lng"], tl, tg) * 1000
    slack = min(max(l.get("acc") or 0, 0), 200)
    return (m <= (GATE_CUST_M if o.get("collected_at") else GATE_M) + slack), int(round(m)), "far"


def order_totals(sub, shop_sub, fee, disc, disc_rest, svc_pct):
    """the ONE place the order money is computed. every screen shows these numbers from /api/order_quote instead of
    recomputing them, so the confirm screen, the wallet debit, the order page and the admin all show the same total."""
    base = max(0.0, round(shop_sub - disc_rest, 2))
    svc = float(int(base * svc_pct / 100.0 + 0.5)) if svc_pct else 0.0  # MM: every % we take is a whole pound
    total = float(max(int(sub + fee - disc + svc + 0.5), int(fee + 0.5)))  # MM2: the whole pound the customer actually pays
    return svc, total


def pickup_guard(t):
    """order sits with a courier who has not collected it: PICK_WARN_S (10 min) -> alert (admin + courier) + violation, PICK_AUTO_S (15 min) -> back to the other couriers. counted from the later of assignment and food ready, before pickup only."""
    for o in db.q("select %s from orders where status='picked' and (collected_at is null or collected_at=0) and courier_id is not null" % order_cols("")):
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


RESTLATE_S = int(os.environ.get("T_RESTLATE", 600))
UNREACH_S = int(os.environ.get("T_UNREACH", 900))
LATE_CANCEL_S = int(os.environ.get("T_LATECANCEL", 1800))


def rest_late_guard(t):
    """the restaurant accepted an order and did not mark it ready within RESTLATE_S (10 minutes): alert the admin and tell the restaurant, once per order."""
    for o in db.q("select o.id, o.rest_id, o.accepted_at, o.courier_id, r.owner_id from orders o left join restaurants r on r.id=o.rest_id where o.status in ('accepted','picked') and (o.ready_at is null or o.ready_at=0) and o.accepted_at>0 and o.accepted_at<?", (t - RESTLATE_S,)):
        if db.one("select 1 as x from courier_issues where order_id=? and kind='rest_late'", (o["id"],)):
            continue
        _m = (t - o["accepted_at"]) // 60
        add_issue("rest_late", o, 0, 0, {"rule": "المطعم قبل الأوردر من %d دقيقة ولسه مجهّزش. اتكلم معاه أو الغي الأوردر" % _m})
        if o.get("owner_id"):
            ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "rmsg", SYSTEM, note="%d|%s" % (o["owner_id"], "الأوردر #%d مستني تجهيز من %d دقيقة. حدّث الحالة أو بلّغ الإدارة" % (o["id"], _m)))
        VER[0] = int(time.time() * 1000)


def new_expire_guard(t):
    """a NEW order (the restaurant neither accepted nor rejected it) older than NEW_EXPIRE_S is cancelled by the system, once; the customer gets a polite notice"""
    for o in db.q("select %s from orders where status='new' and created>0 and (case when coalesce(paid_at,0)>0 then paid_at else created end)<?" % order_cols(""), (t - NEW_EXPIRE_S,)):
        db.q("update orders set status='cancelled', reject_reason=? where id=? and status='new'", ("المطعم لم يرد خلال %d دقيقة" % (NEW_EXPIRE_S // 60), o["id"]))
        if db.last_count != 1:
            continue
        release_discount(o)
        release_items(o)
        _cash = (o.get("pay_method") or "cash") == "cash"
        ev(o, "cancelled", SYSTEM, note="تلقائي|" + ("لم يتم تحصيل أي مبلغ منك. يسعدنا خدمتك في طلب آخر" if _cash else "برجاء التواصل مع الإدارة لاسترداد المبلغ الذي دفعته"))
        VER[0] = int(time.time() * 1000)


def late_guard(t):
    for o in db.q("select id,courier_id,collected_at from orders where status='picked' and collected_at>0 and courier_id is not null and collected_at<?", (t - LATE_S,)):
        violate(o["courier_id"], o["id"], "late", "الأوردر #%d عدّى %d دقيقة من الاستلام ولسه متسلّمش" % (o["id"], LATE_S // 60))


def locoff_guard(t):
    """app alive (pings) but no location fix while he holds an order: loud alert every 45 s, violation + admin issue after LOCOFF_V_S."""
    for o in db.q("select %s from orders where status='picked' and courier_id is not null" % order_cols("")):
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
    for o in db.q("select %s from orders where status='picked' and collected_at>0 and courier_id is not null" % order_cols("")):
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
        if in_shift(r["uid"]) and not can_take(r["uid"]):
            out.append(r)
    return out


def shift_guard(t):
    """missed shift: picked a shift today, no ping since its start -> alert the courier every 10 min for 1 hour (6 alerts) and log it for the admin."""
    return  # continuous 8-hour shifts: nothing is booked, so nothing can be missed
    for r in db.q("select * from shifts where day=?", (today_str(),)):
        d0 = pick_def(r["uid"], r["day"])
        if not d0:
            continue
        st0, en0 = def_span(d0, r["day"])
        if t < st0 or t >= en0:
            continue
        l = db.one("select seen from courier_loc where uid=?", (r["uid"],))
        seen = (l and l["seen"]) or 0
        if seen >= st0 and is_on_duty(r["uid"]) and duty_since(r["uid"]) >= st0 - SHIFT_EARLY_S:
            for i in db.q("select id from courier_issues where kind='missed_shift' and courier_id=? and resolved_at=0 and offline_since=?", (r["uid"], st0)):
                db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "الطيار بدأ الشغل", i["id"]))
            continue
        if t < st0 + int(os.environ.get("T_SHIFTWIN", 3600)) and r["alerts"] < 6 and (r["alerts"] == 0 or t - r["last_alert"] >= int(os.environ.get("T_SHIFTGAP", 600))):
            db.q("update shifts set alerts=alerts+1, last_alert=? where id=?", (t, r["id"]))
            ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "shift", SYSTEM, note="%d|%s" % (r["uid"], shift_label(d0)))
            if r["alerts"] == 0:
                if seen < st0:
                    violate(r["uid"], 0, "absent", "اخترت نوبة عمل %s وماظهرتش في الميعاد" % shift_label(d0))
                u = db.one("select name,contact from users where id=?", (r["uid"],)) or {}
                db.insert("insert into courier_issues(kind,order_id,courier_id,created,offline_since,data) values(?,?,?,?,?,?)",
                          ("missed_shift", 0, r["uid"], t, st0, json.dumps({"courier": {"id": r["uid"], "name": u.get("name", ""), "contact": u.get("contact", ""), "last_seen_at": seen}, "order": {}, "extra": {"rule": "اختار نوبة عمل %s ولسه ما بدأش الشغل" % shift_label(d0)}}, ensure_ascii=False)))


SHIFT_SOON_S = 1800


def shift_soon(t):
    """remind the courier once, 30 minutes before a shift they picked (today or tomorrow)."""
    return  # continuous 8-hour shifts: no booked start time to remind about
    for i in (0, 1):
        day = (cairo_now() + timedelta(days=i)).strftime("%Y-%m-%d")
        for r in db.q("select * from shifts where day=? and coalesce(soon,0)=0 and coalesce(shift,0)>=0", (day,)):
            d0 = pick_def(r["uid"], day)
            if not d0:
                continue
            st0, en0 = def_span(d0, day)
            if st0 - SHIFT_SOON_S <= t < st0:
                db.q("update shifts set soon=1 where id=?", (r["id"],))
                ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "shiftsoon", SYSTEM, note="%d|%s" % (r["uid"], shift_label(d0)))


def cleanup_false_issues():
    """hide (never delete) the old 'suspicious_action' rows whose order was cancelled/rejected: they were never the courier's fault."""
    try:
        t = now()
        rows = db.q("select i.id from courier_issues i join orders o on o.id=i.order_id where i.resolved_at=0 and i.kind='suspicious_action' and o.status in ('cancelled','rejected','failed')")
        for i in rows:
            db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "أوردر ملغي: مش مخالفة", i["id"]))
        if rows:
            db.commit()
    except Exception:
        traceback.print_exc()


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
    """restaurant reminders for orders still 'new': after 2, 5 and 10 minutes. returns [(owner_id, order_id, stage)]. (kept for compatibility: runs everything in one go)"""
    rows, sent = rem_prep(t)
    return rem_chunk(t, rows, sent)


def rem_prep(t):
    rows = db.q("select o.id as id, o.created as created, r.owner_id as owner_id from orders o join restaurants r on r.id=o.rest_id where o.status='new' and o.created>?", (t - 3600,))
    sent = set()
    if rows:
        ids = ",".join(str(int(r["id"])) for r in rows)
        sent = set((x["order_id"], x["stage"]) for x in db.q("select order_id, stage from rem_sent where order_id in (%s)" % ids))
    return rows, sent


def rem_chunk(t, rows, sent):
    out = []
    for o in rows:
        age = t - (o["created"] or t)
        for i, a in enumerate(REM_AT):
            if age >= a and (o["id"], i + 1) not in sent:
                db.q("insert into rem_sent(order_id,stage,ts) values(?,?,?)", (o["id"], i + 1, t))
                sent.add((o["id"], i + 1))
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
            bad("معرفتش أفتح الرابط دلوقتي. جرّب تاني أو اكتب الأرقام")
    bad("الرابط ده لمكان من غير إحداثيات جواه. افتحه في خرائط جوجل، اضغط مطولا على المكان على الخريطة، وانسخ الأرقام اللي بتظهر (زي 30.123456, 31.123456) والصقها هنا")


NAV_CACHE = {}
NAV_LOCK = threading.Lock()
NAV_LAST = [0.0]
NAV_DOWN = {}  # provider function name -> time until which it is skipped after a failure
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


def _nav_drop_fake_uturn(steps, shape):
    """a U-turn instruction where the drawn route is nearly straight (turn under ~120 degrees over 40m each side) is a router artifact: drop it"""
    import math
    def brg(a, b):
        return math.atan2((b[1] - a[1]) * math.cos(a[0] * math.pi / 180), b[0] - a[0])
    out = []
    for s in steps:
        if s["t"] == "اعمل لفة رجوع" and shape:
            i = max(0, min(int(s.get("i") or 0), len(shape) - 1))
            j = i
            while j > 0 and _hav(shape[j], shape[i]) < 40:
                j -= 1
            k = i
            while k < len(shape) - 1 and _hav(shape[k], shape[i]) < 40:
                k += 1
            if j < i < k:
                d = abs(brg(shape[i], shape[k]) - brg(shape[j], shape[i]))
                d = min(d, 2 * math.pi - d) * 180 / math.pi
                if d < 120:
                    continue
        out.append(s)
    return out


def _nav_drop_end_uturn(steps):
    """a U-turn near the destination is just the router reaching the far side of the street; telling the courier to turn back on a straight road is wrong, so drop it (the arrival instruction stays)"""
    tot = 0
    for k in range(len(steps) - 1, -1, -1):
        if steps[k]["t"] == "اعمل لفة رجوع" and tot < 120:
            del steps[k]
            continue
        tot += int(steps[k].get("d") or 0)
    return steps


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
    if c and time.time() - c[0] < (90 if c[1].get("src") != "line" else 10):
        return c[1]
    res = None
    # one public-server request per second for everybody; never make a courier wait more than 6 s for the queue
    if NAV_LOCK.acquire(timeout=6):
        try:
            for fn in (_nav_valhalla, _nav_osrm):
                if NAV_DOWN.get(fn.__name__, 0) > time.time():
                    continue  # this free server just failed: skip it for 60 s instead of burning 9 s per request
                w = 1.1 - (time.time() - NAV_LAST[0])
                if w > 0:
                    time.sleep(w)
                NAV_LAST[0] = time.time()
                try:
                    res = fn(a, b)
                    break
                except Exception:
                    NAV_DOWN[fn.__name__] = time.time() + 60
                    NAV_LAST[0] = time.time()
        finally:
            NAV_LOCK.release()
    if res is None:
        d = int(_hav(a, b))
        res = {"shape": [[a[0], a[1]], [b[0], b[1]]], "steps": [{"t": "امشي ناحية الوجهة", "d": d, "i": 0}, {"t": "وصلت الوجهة", "d": 0, "i": 1}], "dist": d, "time": int(d / 8), "src": "line"}
    res["steps"] = _nav_drop_end_uturn(_nav_drop_fake_uturn(res["steps"], res.get("shape")))
    if len(NAV_CACHE) > 300:
        NAV_CACHE.clear()
    NAV_CACHE[key] = (time.time(), res)
    return res


def _gstep(fn, *a):
    """one guard step under the global lock, committed on its own, so API requests get the lock between steps"""
    time.sleep(0.002)  # let waiting API requests take the lock first
    with lock:
        try:
            _v = VER[0]
            r = fn(*a)
            db.commit()
            setc_clear()
            RC.clear()
            if VER[0] != _v:
                VER[0] = int(time.time() * 1000)  # bump again AFTER the commit, so a parallel reader never caches pre-commit data under the new version
            release_holds()
            return r
        except Exception:
            traceback.print_exc()
            db.rollback()
            db.reset()
            if "SETC" in globals():
                SETC["d"] = {}
                setc_clear()
            release_holds()
            return None


def guard_once():
    t = now()

    def _a():
        _LS = {r["uid"]: r for r in db.q("select uid,seen from courier_loc")}
        _ids1 = [x["id"] for x in db.q("select id from orders where status='picked' and (collected_at is null or collected_at=0) and courier_id is not null")]
        _ids2 = [x["id"] for x in db.q("select id from orders where status='picked' and collected_at>0 and courier_id is not null")]
        return _ids1, _ids2

    def _a1(oid):
        _LS = {r["uid"]: r for r in db.q("select uid,seen from courier_loc")}
        for o in db.q("select %s from orders where id=? and status='picked' and (collected_at is null or collected_at=0) and courier_id is not null" % order_cols(""), (oid,)):
        # 1) courier took the order, restaurant pressed ready, courier not collected, offline >= CUT_S: back to every courier
            l = _LS.get(o["courier_id"])
            seen = (l and l["seen"]) or 0
            if t - max(seen, o.get("picked_at") or 0) > CUT_S:
                db.q("update orders set status=(case when ready_at>0 then 'ready' else 'accepted' end), courier_id=null, picked_at=0 where id=? and status='picked' and courier_id=? and (collected_at is null or collected_at=0)", (o["id"], o["courier_id"]))
                if db.last_count == 1:
                    add_issue("released_offline", o, o["courier_id"], seen, {"rule": "الطيار قبل الأوردر وانقطع %d دقيقة قبل ما يستلم، فالأوردر اتسحب منه واتعرض على الأقرب التالي" % (CUT_S // 60)})
                    ev(o, "released", SYSTEM, note="انقطاع اتصال الطيار")
                    VER[0] = int(time.time() * 1000)

        # 2) picked up the food and offline >= LONG_S: keep going, only log
    def _a2(oid):
        _LS = {r["uid"]: r for r in db.q("select uid,seen from courier_loc")}
        for o in db.q("select %s from orders where id=? and status='picked' and collected_at>0 and courier_id is not null" % order_cols(""), (oid,)):
            l = _LS.get(o["courier_id"])
            seen = (l and l["seen"]) or 0
            if t - max(seen, o["collected_at"]) > LONG_S and not db.one("select 1 as x from courier_issues where order_id=? and kind='offline_after_pickup'", (o["id"],)):
                add_issue("offline_after_pickup", o, o["courier_id"], max(seen, o["collected_at"]), {"rule": "الطيار استلم الأكل وانقطع %d دقيقة. الأوردر فاضل معاه ومفيش تدخل، والتسليم هيتسجل أول ما النت يرجع" % (LONG_S // 60)})
    def _a3():
        # resolve open logs when the order is closed
        for i in db.q("select i.id, o.status, o.delivered_at from courier_issues i join orders o on o.id=i.order_id where i.resolved_at=0 and i.kind='offline_after_pickup' and o.status in ('delivered','failed')"):
            db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "اتسلم بعد رجوع الاتصال" if i["status"] == "delivered" else "اتسجل تعذر التوصيل", i["id"]))
        return None

    def _prep():
        waiting = db.q("select %s from orders where status in ('accepted','ready') and courier_id is null and not exists (select 1 from order_offers f where f.order_id=orders.id and f.state='offered' and f.offered_at>?)" % order_cols(""), (now() - PRI_S,))
        c = {"open": set((r["order_id"], r["kind"]) for r in db.q("select order_id, kind from courier_issues where resolved_at=0 and kind in ('no_courier_available','restaurant_no_location')")),
             "rl": set(r["id"] for r in db.q("select id from restaurants where lat is not null")),
             "anyfix": bool(db.one("select 1 as x from courier_loc where seen>=? and lat is not null and ts>=?", (t - FRESH_S, t - FIXFRESH_S))),
             "nocour": not db.one("select 1 as x from courier_loc l join users u on u.id=l.uid where u.active=1 and u.role='courier' and l.seen>=?", (now() - FRESH_S,)),
             "ns": None}
        return waiting, c

    def _o(oid, c):
        o = db.one("select * from orders where id=? and status in ('accepted','ready') and courier_id is null", (oid,))
        if not o:
            return
        def _lo(kind, why):
            if (o["id"], kind) not in c["open"]:
                add_issue(kind, o, 0, 0, {"rule": why})
                c["open"].add((o["id"], kind))
        if not c["nocour"] and auto_assign(o):
            return
        if t - (o.get("accepted_at") or o.get("created") or t) >= NOCOUR_S:  # admin is alerted only after 5 min without a qualified courier
            if c["ns"] is None:
                c["ns"] = notstarted_online(t)
            _ns = c["ns"]
            if _ns and (o["id"], "no_courier_available") not in c["open"]:
                c["open"].add((o["id"], "no_courier_available"))
                add_issue("no_courier_available", o, 0, 0, {"rule": "الأوردر مستني بقاله أكتر من %d دقايق وفي طيار في نوبته أونلاين بس ما ضغطش ابدأ الشغل: %s. اتبعتله تنبيه. ممكن تقفل الأوردر من عندك أو تسنده." % (NOCOUR_S // 60, "، ".join(x["name"] for x in _ns))})
                for x in _ns:
                    ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "shift", SYSTEM, note="%d|%s" % (x["uid"], def_label(cur_def())))
            _ag = area_gap(o)
            if _ag:
                _lo("no_courier_available", _ag)
            elif not c["anyfix"]:
                _lo("no_courier_available", "بقاله أكتر من %d دقايق مفيش طيار شغال وموقعه ظاهر. الأوردر مستني وهيتسند أول ما يظهر واحد" % (NOCOUR_S // 60))
            else:
                _lo("no_courier_available", "كل الطيارين المتصلين معاهم أوردرين شغالين أو اتسحب منهم الأوردر. هيتسند أول ما يفضى واحد")
        if o["rest_id"] not in c["rl"]:
            _lo("restaurant_no_location", "المطعم من غير موقع متسجل، الترتيب مش بالأقرب")

    def _c():
        for i in db.q("select i.id from courier_issues i join orders o on o.id=i.order_id where i.resolved_at=0 and i.kind='released_offline' and (o.status in ('delivered','failed','cancelled') or (o.courier_id is not null and o.courier_id<>i.courier_id))"):
            db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "الأوردر اتاخد من طيار تاني", i["id"]))
        for i in db.q("select i.id from courier_issues i join orders o on o.id=i.order_id where i.resolved_at=0 and i.kind='cant_deliver' and o.status in ('failed','delivered','cancelled')"):
            db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "الأوردر اتقفل", i["id"]))
        for i in db.q("select i.id from courier_issues i join orders o on o.id=i.order_id where i.resolved_at=0 and i.kind in ('no_courier_available','restaurant_no_location') and (o.courier_id is not null or o.status not in ('accepted','ready'))"):
            db.q("update courier_issues set resolved_at=?, resolution=? where id=?", (t, "اتحلت", i["id"]))
        return None

    _ids = _gstep(_a)
    if _ids:
        for _i in _ids[0]:
            _gstep(_a1, _i)
        for _i in _ids[1]:
            _gstep(_a2, _i)
    _gstep(_a3)
    _pp = _gstep(_prep)
    if _pp:
        for _o_ in _pp[0]:
            _gstep(_o, _o_["id"], _pp[1])
    for _g in (duty_guard, shift_guard, shift_soon, still_guard, pickup_guard, rest_late_guard, new_expire_guard, late_guard, locoff_guard):
        _gstep(_g, t)
    _rem = []
    _rp = _gstep(rem_prep, t)
    if _rp:
        for _k in range(0, len(_rp[0]), 20):
            _rem += _gstep(rem_chunk, t, _rp[0][_k:_k + 20], _rp[1]) or []
    _gstep(_c)
    if _rem:
        threading.Thread(target=push_rem, args=(_rem,), daemon=True).start()


def warm_pool():
    """open the read connections while the service is still starting, so the first real request
    after a cold start does not pay for the TLS handshake to the database."""
    for _ in range(3):
        try:
            with db.ro():
                db.one("select 1 as x")
            with db.ro():
                db.one("select 1 as x")
        except Exception:
            traceback.print_exc()
            break


def guard_loop():
    time.sleep(2)
    while True:
        try:
            guard_once()
        except Exception:
            traceback.print_exc()
        time.sleep(int(os.environ.get("T_TICK", 3)))



DELETED_COURIER = "حساب محذوف"

def purge_courier_private(uid):
    """Admin-only explicit cleanup; caller verifies password and no active orders.
    Preserve order IDs, amounts and financial ledger. Never run on startup.
    """
    uid = int(uid)
    user = db.one("select id,role,name,phone,contact from users where id=?", (uid,))
    if user and user["role"] != "courier":
        bad("الحساب مش طيار", 400)
    if db.one("select 1 as x from orders where courier_id=? and status in ('pay','new','accepted','ready','picked')", (uid,)):
        bad("الطيار معاه أوردر شغال دلوقتي. استنى لما يخلص", 409)
    # An orphan cleanup is allowed only for a recorded former courier, never an arbitrary ID.
    if not user and not (db.one("select 1 as x from orders where courier_id=?", (uid,)) or db.one("select 1 as x from face where uid=?", (uid,))):
        bad("مفيش بيانات طيار بالرقم ده", 404)
    names = set()
    if user:
        names.update(str(user.get(k) or "").strip() for k in ("name", "phone", "contact"))
    for e in db.q("select actor_name,courier_name from order_events where courier_id=? or (actor_uid=? and actor_role='courier')", (uid,uid)):
        if e.get("courier_name"): names.add(e["courier_name"])
        if e.get("actor_name") and db.one("select 1 as x from order_events where actor_uid=? and actor_role='courier' and actor_name=?", (uid,e["actor_name"])):
            names.add(e["actor_name"])
    names = sorted((n for n in names if len(n)>2 and n != DELETED_COURIER), key=len, reverse=True)
    def scrub(v):
        if isinstance(v,str):
            for n in names: v=v.replace(n,DELETED_COURIER)
            return v
        if isinstance(v,list): return [scrub(x) for x in v]
        if isinstance(v,dict):
            if v.get("id")==uid and any(k in v for k in ("last_lat","last_seen_at","contact")):
                return {"name":DELETED_COURIER}
            return {k:scrub(x) for k,x in v.items()}
        return v
    # Keep the financial/order timeline, but remove the courier's personal text.
    for e in db.q("select id,actor_uid,actor_role,actor_name,courier_id,courier_name,note from order_events where courier_id=? or actor_uid=?",(uid,uid)):
        mine=e.get("actor_uid")==uid and e.get("actor_role")=="courier"
        db.q("update order_events set actor_name=?,courier_name=?,note=? where id=?",(DELETED_COURIER if mine else scrub(e.get("actor_name") or ""),DELETED_COURIER if e.get("courier_id")==uid else scrub(e.get("courier_name") or ""),"" if mine else scrub(e.get("note") or ""),e["id"]))
    # Other issue snapshots can contain this courier in an earlier order timeline.
    for i in db.q("select id,data from courier_issues where courier_id<>?",(uid,)):
        try: old=json.loads(i.get("data") or "{}");new=scrub(old)
        except Exception: continue
        if new!=old: db.q("update courier_issues set data=? where id=?",(json.dumps(new,ensure_ascii=False),i["id"]))
    for table,col in (("face","uid"),("face_set","uid"),("face_try","uid"),("shifts","uid"),("duty","uid"),("device_tokens","user_id"),("courier_loc","uid"),("cnotes","uid"),("cdebt","uid"),("order_offers","courier_id"),("violations","courier_id"),("courier_issues","courier_id")):
        db.q("delete from %s where %s=?"%(table,col),(uid,))
    for key in ("face_rev_","face_unl_","face_re_"):
        db.q("delete from settings where k=?",(key+str(uid),))
    db.q("update orders set rating=0,rating_note='' where courier_id=?",(uid,))
    db.q("update cpay set img='',note='' where uid=?",(uid,))
    db.q("delete from users where id=? and role='courier'",(uid,))
    TOKC.clear()
    TOKU.clear()
    TRACK_CACHE.clear()
    return {"ok":True,"label":DELETED_COURIER}


def purge_courier_radical(uid):
    """radical: wipe even the courier's closed orders and earnings. recovery only from a Neon backup."""
    uid = int(uid)
    if db.one("select 1 as x from orders where courier_id=? and status in ('pay','new','accepted','ready','picked')", (uid,)):
        bad("الطيار معاه أوردر شغال دلوقتي. استنى لما يخلص", 409)
    for o in db.q("select id from orders where courier_id=?", (uid,)):
        for t in ("order_events", "order_offers", "courier_issues"):
            db.q("delete from %s where order_id=?" % t, (o["id"],))
    db.q("delete from orders where courier_id=?", (uid,))
    return purge_courier_private(uid)


def purge_customer(uid, mode):
    """normal: orders and amounts stay, personal data scrubbed, name becomes the deleted-account label. radical: his orders go too."""
    uid = int(uid)
    if db.one("select 1 as x from orders where customer_id=? and status in ('pay','new','accepted','ready','picked')", (uid,)):
        bad("العميل عنده أوردر شغال دلوقتي. استنى لما يخلص", 409)
    if mode == "radical":
        for o in db.q("select id from orders where customer_id=?", (uid,)):
            for t in ("order_events", "order_offers", "courier_issues"):
                db.q("delete from %s where order_id=?" % t, (o["id"],))
        db.q("delete from orders where customer_id=?", (uid,))
    else:
        db.q("update orders set name=?, phone='', address='', note='' where customer_id=?", (DELETED_COURIER, uid))
        for e in db.q("select id from order_events where actor_uid=? and actor_role='customer'", (uid,)):
            db.q("update order_events set actor_name=? where id=?", (DELETED_COURIER, e["id"]))
    db.q("delete from device_tokens where user_id=?", (uid,))
    db.q("delete from users where id=? and role='customer'", (uid,))
    TOKC.clear()
    TOKU.clear()
    return {"ok": True, "label": DELETED_COURIER}


# ==== WALLET BLOCK (customer balance) ====
# Whole pounds only. The balance changes in ONE place (wal_move): an atomic UPDATE ... WHERE bal>=amount (so two quick payments
# can never both spend the same money), every change writes a wallet_tx row, and a UNIQUE ref (topup:<id>, order:<id>,
# refund:<id>, adj:<id>) means the same event can never be booked twice. Callers run inside the request's single transaction.
WALLET_MAX_TOPUP = 20000
WAL_KIND = {"topup": "شحن رصيد", "pay": "دفع طلب", "refund": "رجوع فلوس طلب", "adj_add": "زيادة من الإدارة", "adj_sub": "خصم من الإدارة"}


def wal_bal(uid):
    r = db.one("select bal from wallets where uid=?", (uid,))
    return int(round(float(r["bal"]))) if r else 0


def wal_move(uid, amt, kind, reason, ref=None, actor="", short_msg="رصيدك مش كفاية"):
    amt = int(amt)
    if amt == 0:
        bad("المبلغ لازم يكون أكبر من صفر")
    db.q("insert into wallets(uid,bal) values(?,0) on conflict(uid) do nothing", (uid,))
    if amt < 0:
        r = db.q("update wallets set bal=bal+? where uid=? and bal>=? returning bal", (amt, uid, -amt))
        if not r:
            bad(short_msg)
    else:
        r = db.q("update wallets set bal=bal+? where uid=? returning bal", (amt, uid))
    nb = int(round(float(r[0]["bal"])))
    db.q("insert into wallet_tx(uid,kind,amount,bal_after,ts,reason,ref,actor) values(?,?,?,?,?,?,?,?)", (uid, kind, amt, nb, now(), reason, ref, actor))
    return nb


def wal_sweep(uid):
    """a wallet-paid order that was cancelled or rejected gives its money back, once (refunded_at is the guard, refund:<id> the second lock)"""
    for o in db.q("select id,total,status from orders where customer_id=? and pay_method='wallet' and status in ('cancelled','rejected') and coalesce(refunded_at,0)=0", (uid,)):
        db.q("update orders set refunded_at=? where id=? and coalesce(refunded_at,0)=0", (now(), o["id"]))
        if db.last_count != 1:
            continue
        wal_move(uid, int(round(float(o["total"] or 0))), "refund", "رجوع فلوس الطلب #%d (%s)" % (o["id"], "المطعم رفضه" if o["status"] == "rejected" else "اتلغى"), ref="refund:%d" % o["id"])


def wal_txs(uid, n=50):
    return [{"id": x["id"], "kind": x["kind"], "amount": int(round(float(x["amount"]))), "bal": int(round(float(x["bal_after"]))), "ts": x["ts"], "reason": x["reason"] or "", "label": WAL_KIND.get(x["kind"], x["kind"])}
            for x in db.q("select id,kind,amount,bal_after,ts,reason from wallet_tx where uid=? order by id desc limit %d" % int(n), (uid,))]
# ==== END WALLET BLOCK ====


def route(m, p, d, qs, tok):
    # ---------- public
    if p == "/api/perf" and m == "GET":
        _pu = ev_user(tok)
        if not _pu or _pu.get("role") != "admin":
            bad("غير مسموح", 403)
        if (qs.get("reset") or [""])[0] == "1":
            with PLOCK:
                PSTATS.clear()
            return {"ok": True}
        with PLOCK:
            _s = {k: {"n": v[0], "tot_s": round(v[1], 3), "wait_s": round(v[2], 3), "db_s": round(v[3], 3), "queries": v[4], "max_s": round(v[5], 3)} for k, v in PSTATS.items()}
        return {"stats": _s, "pool": {"readers": db.nread, "writers": db.nwr}}
    if p == "/api/settings" and m == "GET":
        _ck = RC.get("settings")
        if _ck and _ck[0] == VER[0] and time.time() - _ck[1] < 10:
            return _ck[2]
        _v0 = VER[0]
        _res = {"banner": setting("banner"), "welcome": setting("welcome"), "contact_phone": setting("contact_phone"),
                "pay_on": setting("pay_on"), "pay_vf": setting("pay_vf"), "pay_ip": setting("pay_ip"), "pay_link": setting("pay_link"), "pay_name": setting("pay_name"),
                "svc_pct": pct_setting("svc_pct"), "delv_fee": fee_setting("delv_fee"), "big_order_limit": (fnum(setting("big_order_limit"), 1, 10000000) if setting("big_order_limit") not in (None, "") else 1000), "min_order": (fnum(setting("min_order"), 0, 100000) if setting("min_order") not in (None, "") else 100),
                "ads": [{"id": x["id"], "pv": x["pv"], "rest_id": x["rest_id"]} for x in db.q("select id, pv, rest_id from ads where hidden=0 order by sort, id")],
                "sections": [{"key": "s%d" % x["id"], "id": x["id"], "name": x["name"], "pv": x["pv"]} for x in db.q("select id, name, pv from sections where hidden=0 order by sort, id")]}
        RC["settings"] = (_v0, time.time(), _res)
        return _res
    if p == "/api/guest" and m == "POST":
        nm = lim(d.get("name"), 60, "الاسم")
        ph = lim(d.get("phone"), 20, "رقم التليفون")
        if not nm:
            bad("برجاء كتابة الاسم")
        if not re.match(r"^01[0125][0-9]{8}$", ph):
            bad("رقم الموبايل مش صحيح. اكتبه بالشكل 01xxxxxxxxx (11 رقم، يبدأ بـ 010 أو 011 أو 012 أو 015) من غير مسافات")
        guest_rate(getattr(TL, "ip", "") or "?")
        hold("ph", ph)
        _nn = re.sub(r"\s+", " ", nm).lower()
        _allx = db.q("select id,name,token,active,pin,pin_salt from users where role='customer' and contact=? order by id limit 20", (ph,))
        if any(not x["active"] for x in _allx):
            bad("الحساب ده موقوف. برجاء التواصل مع خدمة العملاء", 403)
        _ex = [x for x in _allx if x["active"]]
        _same = [x for x in _ex if re.sub(r"\s+", " ", x["name"] or "").lower() == _nn]
        if _same:
            # same name + same phone = same person: log into the same account (order history follows the phone), no new account
            _a = _same[0]
            if PIN_ON() and not (_a["pin"] or ""):
                # account predates PINs: the owner sets one from a device that is still logged in, or the admin resets it
                bad("الحساب ده محتاج رمز دخول. افتح التطبيق من جهازك اللي مسجل عليه واعمل رمز، أو كلم خدمة العملاء", 403)
            if PIN_ON():
                _pin = re.sub(r"\D", "", ar_digits(d.get("pin")))
                if not re.match(r"^\d{4}$", _pin):
                    bad("اكتب رمز الدخول المكون من 4 أرقام")
                _fk = "pin|" + str(_a["id"])
                _fl = pin_throttle(_fk)
                if h(_pin, _a["pin_salt"]) != _a["pin"]:
                    guest_fail(getattr(TL, "ip", "") or "?")
                    pin_mark(_fk, _fl)
                    bad("الرمز غلط، حاول تاني", 401)
                pin_clear(_fk)
            t = secrets.token_hex(16)
            _old = [y for y in (_a["token"] or "").split() if tok_ok(y)]
            db.q("update users set token=? where id=?", (" ".join((_old + [t])[-3:]), _a["id"]))
            db.q("delete from sess where uid=? and seen<?", (_a["id"], now() - SESS_DAYS * 86400))
            return {"token": t, "name": _a["name"], "role": "customer", "again": True}
        if _ex:
            # the number is already registered: only the name it was registered with can enter; no new names on a taken number
            bad("الرقم ده مسجل باسم تاني. اكتب نفس الاسم اللي اتسجل بيه، أو كلم خدمة العملاء", 403)
        _pin = re.sub(r"\D", "", ar_digits(d.get("pin")))
        if PIN_ON() and not re.match(r"^\d{4}$", _pin):
            bad("اختار رمز دخول من 4 أرقام (هتحتاجه لو فتحت التطبيق من موبايل تاني)")
        ip_budget("newacc", 30, 3600)
        global_budget(400, 3600)
        uid = mk("customer", "g" + secrets.token_hex(6), nm, ph)
        if re.match(r"^\d{4}$", _pin):
            pin_set(uid, _pin)
        t = db.one("select token from users where id=?", (uid,))["token"]
        return {"token": t, "name": nm, "role": "customer"}
    if p == "/api/login" and m == "POST":
        hold("ph", str(d.get("phone", "")).strip())
        return login_ok(str(d.get("phone", "")).strip(), str(d.get("password", "")), d.get("role"), d.get("cphone", ""))
    mm = re.match(r"^/api/backup/([0-9a-f]{32})$", p)
    if mm and m == "GET":
        exp = BACKUP_TOKENS.pop(mm.group(1), 0)
        if exp < time.time():
            bad("انتهت صلاحية الرابط، برجاء طلبه مرة أخرى", 403)
        return ("BACKUP", None)

    u = tok_user(tok)
    _exp = False
    if u and not sess_touch(tok, u["id"]):
        u = None
        _exp = True
    if not u:
        if _exp or (tok and SESSREV.get(tok, 0) > time.time() - 30 * 86400):
            bad("الجلسة خلصت، ادخل تاني", 401)
        if tok and REPLACED.get(tok, 0) > time.time() - 7 * 86400:
            bad("حسابك اتفتح من جهاز تاني، سجّل الدخول تاني", 401)
        bad("برجاء تسجيل الدخول", 401)
    role = u["role"]
    if p == "/api/logout" and m == "POST":
        _tk = [x for x in (u["token"] or "").split() if tok_ok(x) and x != tok]
        db.q("update users set token=? where id=?", (" ".join(_tk), u["id"]))
        db.q("delete from sess where token=?", (tok,))
        TOKC.pop(tok, None)
        TOKU.pop(tok, None)
        return {"ok": True}
    if p == "/api/push/register" and m == "POST":
        ft = str(d.get("fcm", "")).strip()
        if len(ft) < 20 or len(ft) > 400 or not re.match(r"^[A-Za-z0-9:_\-]+$", ft):
            bad("بيانات غير صحيحة، جرّب تاني")
        hold("user", u["id"])
        db.q("delete from device_tokens where token=?", (ft,))
        db.q("insert into device_tokens(token,user_id,role,ts) values(?,?,?,?)", (ft, u["id"], role, now()))
        db.q("delete from device_tokens where user_id=? and token<>? and ts<?", (u["id"], ft, now() - 90 * 86400))
        return {"ok": True}
    if p == "/api/my/pin" and m == "POST" and role == "customer":
        _pin = re.sub(r"\D", "", ar_digits(d.get("pin")))
        if not re.match(r"^\d{4}$", _pin):
            bad("اختار رمز من 4 أرقام")
        if (u["pin"] or ""):
            _fk = "pin|" + str(u["id"])
            _fl = pin_throttle(_fk)
            _old = re.sub(r"\D", "", ar_digits(d.get("old")))
            if h(_old, u["pin_salt"]) != u["pin"]:
                pin_mark(_fk, _fl)
                bad("الرمز الحالي غلط", 400)
            pin_clear(_fk)
        pin_set(u["id"], _pin)
        revoke_others(u["id"], tok)
        return {"ok": True}

    # ---------- shared / customer reads
    if p == "/api/restaurants" and m == "GET":
        _ck = RC.get("rests")
        if _ck and _ck[0] == VER[0] and time.time() - _ck[1] < 5:
            return _ck[2]
        _v0 = VER[0]
        rows = db.q("select r.*, u.active as uactive from restaurants r join users u on u.id=r.owner_id where u.active=1")
        out = []
        pv = rest_pv()
        for r in rows:
            if not rest_complete(r):
                continue
            out.append({"id": r["id"], "name": r["name"], "fee": r["fee"], "open": open_now(r), "featured": r["featured"], "hours_from": r["hours_from"], "hours_to": r["hours_to"], "promo": r.get("promo") or "", "show_fee": 0 if r.get("show_fee") == 0 else 1, "cat": r.get("cat") or "rest", "has_photo": 1 if r["id"] in pv else 0, "pv": pv.get(r["id"], 0)})
        out.sort(key=lambda x: (-x["featured"], not x["open"], x["name"]))
        RC["rests"] = (_v0, time.time(), out)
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
            if not rest_complete(r):
                continue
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
        items = db.q("select id,name,price,category,pv,sold,coalesce(shop_price, price) as sp from items where rest_id=? and avail=1 order by category, id", (r["id"],))
        _rpv = rest_pv().get(r["id"])
        return {"restaurant": {"lat": (round(r["lat"], 3) if r.get("lat") else None), "lng": (round(r["lng"], 3) if r.get("lng") else None), "id": r["id"], "name": r["name"], "fee": r["fee"], "open": open_now(r), "hours_from": r["hours_from"], "hours_to": r["hours_to"], "show_fee": 0 if r.get("show_fee") == 0 else 1, "has_photo": 1 if _rpv is not None else 0, "pv": _rpv or 0}, "items": items}
    if p == "/api/discount_check" and m == "POST":
        dc = db.one("select * from discounts where code=? and active=1", (str(d.get("code", "")).strip().upper(),))
        if not dc or (dc["max_uses"] and dc["uses"] >= dc["max_uses"]):
            ip_budget("dcfail", 20, 600)
            bad("كود الخصم غير صحيح أو انتهى")
        if role == "customer" and db.one("select 1 as x from orders where discount_code=? and status not in ('cancelled','rejected') and (customer_id=? or (phone<>'' and phone=?))", (dc["code"], u["id"], str(u.get("contact") or ""))):
            bad("استخدمت كود الخصم ده قبل كده. الكود بيتستخدم مرة واحدة لكل عميل")
        return {"amount": dc["amount"], "by": dc.get("borne_by") or ""}

    if p == "/api/my/notifications" and m == "GET":
        if role not in ("customer", "restaurant"):
            bad("غير مسموح", 403)
        try:
            _sn = max(0, int((qs.get("since") or ["0"])[0]))
        except Exception:
            _sn = 0
        _mk = "cmsg" if role == "customer" else "rmsg"
        _own = "o.customer_id=%d" % u["id"] if role == "customer" else "r.owner_id=%d" % u["id"]
        _mx = db.one("select coalesce(max(e.id),0) as n from order_events e join orders o on o.id=e.order_id join restaurants r on r.id=o.rest_id where " + _own)["n"]
        _mx = max(_mx, db.one("select coalesce(max(id),0) as n from order_events where order_id=0 and kind=? and (note like 'all|%' or note like ?)", (_mk, "%d|%%" % u["id"]))["n"])
        _rows = db.q("select e.*, r.name as rname, r.owner_id as rowner, o.customer_id as ocust from order_events e join orders o on o.id=e.order_id join restaurants r on r.id=o.rest_id where " + _own + " and e.kind<>'offer' and e.id>? order by e.id desc limit 50", (_sn,))
        _rows += db.q("select *, '' as rname, 0 as rowner, 0 as ocust from order_events where order_id=0 and kind=? and id>? and (note like 'all|%' or note like ?) order by id desc limit 50", (_mk, _sn, "%d|%%" % u["id"]))
        _rows.sort(key=lambda x: -x["id"])
        _rows = _rows[:50]
        _it = []
        for _e in _rows:
            _x = ev_for(role, u, {"id": _e["id"], "ts": _e["ts"], "order_id": _e["order_id"], "kind": _e["kind"], "actor_uid": _e["actor_uid"], "actor_role": _e["actor_role"], "actor_name": _e["actor_name"], "note": _e["note"], "prev": _e["prev"], "courier_id": _e["courier_id"], "courier_name": _e["courier_name"], "prep": _e["prep"], "cust_id": _e["ocust"], "owner_id": _e["rowner"], "rest": _e["rname"], "cust_name": ""})
            if _x and _x.get("text"):
                _it.append({"id": _e["id"], "ts": _e["ts"], "text": _x["text"], "oid": _e["order_id"], "snd": 1 if _x.get("snd") else 0})
        return {"items": _it, "max": _mx}

    # ---------- orders
    # ==== WALLET: customer ====
    if p == "/api/wallet" and m == "GET" and role == "customer":
        wal_sweep(u["id"])
        return {"bal": wal_bal(u["id"]), "tx": wal_txs(u["id"], 50), "min": 10, "max": WALLET_MAX_TOPUP,
                "topups": [{"id": x["id"], "amount": int(round(float(x["amount"]))), "method": x["method"], "ts": x["ts"], "state": x["state"], "note": x["note"] or ""}
                           for x in db.q("select id,amount,method,ts,state,note from wtopup where uid=? order by id desc limit 8", (u["id"],))]}
    if p == "/api/wallet/topup" and m == "POST" and role == "customer":
        if setting("pay_on") != "1":
            bad("الشحن متوقف حاليًا، كلم خدمة العملاء")
        _a = fnum(d.get("amount"), 0, 10000000, 2)
        if _a is None or _a != int(_a) or _a < 10 or _a > WALLET_MAX_TOPUP:
            bad("اكتب مبلغ الشحن بالجنيه (رقم صحيح من 10 لحد %d)" % WALLET_MAX_TOPUP)
        _a = int(_a)
        _mt = str(d.get("method") or "")
        if _mt not in ("vodafone", "instapay"):
            bad("اختار فودافون كاش أو إنستا باي")
        _im = str(d.get("img") or "")
        if not _IMG_OK.fullmatch(_im) or len(_im) > 300000:
            bad("ارفع صورة إشعار التحويل (صورة واضحة وصغيرة الحجم)")
        hold("cust", u["id"])
        if db.one("select count(*) as n from wtopup where uid=? and state='pending'", (u["id"],))["n"] >= 3:
            bad("عندك طلبات شحن لسه الإدارة ما راجعتهاش. استنى شوية")
        _hh = hashlib.sha256(_im.encode()).hexdigest()
        if db.one("select 1 as x from wtopup where img_hash=? and state<>'rejected'", (_hh,)):
            bad("صورة الإشعار دي اتبعتت قبل كده")
        db.insert("insert into wtopup(uid,amount,method,img,img_hash,ts) values(?,?,?,?,?,?)", (u["id"], _a, _mt, _im, _hh, now()))
        admin_alert("👛 طلب شحن محفظة جديد (%s): %d جنيه من %s — افتح المحفظة" % ("فودافون كاش" if _mt == "vodafone" else "إنستا باي", _a, u.get("name") or ""), ref="wt:%s" % _hh)
        return {"ok": True}
    if p == "/api/order_quote" and m == "POST" and role == "customer":
        # the exact numbers the order will be created with, so the confirm screen never guesses (read-only: no discount use is consumed)
        _qrid = int(d.get("rest_id", 0) or 0)
        _qw = []
        for it in (d.get("items") or [])[:40]:
            try:
                _qi, _qq = int(it["id"]), int(it.get("qty", 1))
            except Exception:
                continue
            if 0 < _qq < 50:
                _qw.append((_qi, _qq))
        if not _qw:
            bad("برجاء اختيار الأصناف")
        _qids = sorted(set(x[0] for x in _qw))
        _qrows = {x["id"]: x for x in db.q("select * from items where rest_id=? and id in (" + ",".join("?" * len(_qids)) + ")", tuple([_qrid] + _qids))}
        _qsub = _qshop = 0.0
        for _qi, _qq in _qw:
            _qr = _qrows.get(_qi)
            if not _qr or not _qr["avail"]:
                bad("الصنف ده مش متاح دلوقتي. شيله من الطلب وجرّب تاني")
            _qsub += _qr["price"] * _qq
            _qshop += float(_qr["shop_price"] if _qr.get("shop_price") is not None else _qr["price"]) * _qq
        _qfee = fee_setting("delv_fee")
        _qdisc, _qdby = 0.0, ""
        _qcode = str(d.get("discount_code") or "").strip().upper()
        if _qcode:
            _qdc = db.one("select amount, borne_by from discounts where code=? and active=1 and (max_uses=0 or uses<max_uses)", (_qcode,))
            if _qdc:
                _qdisc, _qdby = min(_qdc["amount"], _qsub), _qdc["borne_by"]
        _qsvcp = pct_setting("svc_pct")
        _qsvc, _qtot = order_totals(_qsub, _qshop, _qfee, _qdisc, (_qdisc if _qdby == "restaurant" else 0.0), _qsvcp)
        return {"sub": round(_qsub, 2), "fee": round(_qfee, 2), "svc": _qsvc, "disc": round(_qdisc, 2), "total": _qtot, "svc_pct": _qsvcp}
    if p == "/api/order" and m == "POST":
        if role != "customer":
            bad("غير مسموح", 403)
        hold("cust", u["id"])
        if (fnum(setting("orders_paused"), 0, 1) or 0) >= 1:
            bad("استقبال الطلبات متوقف مؤقتًا. برجاء المحاولة بعد قليل", 503)
        r = rest_row(int(d.get("rest_id", 0) or 0))
        if not r or not r["uactive"]:
            bad("المطعم غير متاح حاليًا")
        if not rest_complete(r):
            bad("المطعم لسه ما استكملش بياناته، مش بيستقبل طلبات دلوقتي")
        if not open_now(r):
            bad("المطعم مغلق حاليًا")
        addr = str(d.get("address", "")).strip()
        if len(addr) < 3:
            bad("برجاء كتابة العنوان")
        if len(addr) > 300:
            bad("العنوان طويل. الحد الأقصى 300 حرف، اختصره من فضلك")
        ph = lim(d.get("phone"), 20, "رقم التليفون") or str(u["contact"] or "").strip()
        if not re.match(r"^01[0125][0-9]{8}$", ph):
            bad("رقم الموبايل مش صحيح. اكتبه بالشكل 01xxxxxxxxx (11 رقم، يبدأ بـ 010 أو 011 أو 012 أو 015) من غير مسافات")
        note = str(d.get("note", "")).strip()
        if len(note) > 200:
            bad("الملاحظات طويلة. الحد الأقصى 200 حرف، اختصرها من فضلك")
        lat = lng = None
        if d.get("lat") not in (None, "") and d.get("lng") not in (None, ""):
            lat, lng = fnum(d["lat"], -90, 90, 6), fnum(d["lng"], -180, 180, 6)
            if lat is None or lng is None:
                lat = lng = None
        lnote = str(d.get("landmark", "")).strip()
        if len(lnote) < 3:
            bad("برجاء كتابة علامة مميزة قريبة من العنوان")
        if len(lnote) > 200:
            bad("العلامة المميزة طويلة. الحد الأقصى 200 حرف")
        if lat is None or lng is None:
            bad("برجاء تحديد موقعك على الخريطة قبل إرسال الطلب")
        if not (21 <= lat <= 32 and 24 <= lng <= 37) or (abs(lat) < 0.5 and abs(lng) < 0.5):
            bad("الموقع اللي اتحدد مش صحيح أو خارج مصر. حدد موقعك تاني")
        if r.get("lat") is not None and r.get("lng") is not None and hav(r["lat"], r["lng"], lat, lng) > MAX_ORDER_KM:
            bad("موقعك بعيد جدا عن المطعم ده (أكتر من %d كم). اختار مطعم أقرب" % MAX_ORDER_KM)
        lacc = None
        if lat is not None:
            lacc = fnum(d.get("acc"), 0, 100000) if d.get("acc") not in (None, "") else None
        its, sub, _gone, _shop_sub = [], 0.0, [], 0.0
        raw_items = d.get("items", [])
        if not isinstance(raw_items, list):
            raw_items = []
        _wants = []
        for it in raw_items[:40]:
            try:
                iid, q = int(it["id"]), int(it.get("qty", 1))
            except Exception:
                continue
            if 0 < q < 50:
                _wants.append((iid, q))
        # Phase 2b: one query validates all items instead of one query per item
        _irows = {}
        if _wants:
            _ids = sorted(set(x[0] for x in _wants))
            _irows = {x["id"]: x for x in db.q("select * from items where rest_id=? and id in (" + ",".join("?" * len(_ids)) + ")", tuple([r["id"]] + _ids))}
        for iid, q in _wants:
            row = _irows.get(iid)
            if row and row["avail"]:
                its.append({"id": row["id"], "name": row["name"], "price": row["price"], "qty": q})
                sub += row["price"] * q
                _shop_sub += float(row["shop_price"] if row.get("shop_price") is not None else row["price"]) * q
            elif row:
                _gone.append(row["name"])
        if _gone:
            bad("الصنف ده مش متاح دلوقتي: %s. شيله من الطلب وجرّب تاني" % "، ".join(_gone[:3]))
        if not its:
            bad("برجاء اختيار الأصناف")
        _min_o = fnum(setting("min_order"), 0, 100000) if setting("min_order") not in (None, "") else 100.0
        if _min_o and _shop_sub < _min_o - 0.001:
            bad("الحد الأدنى للطلب %d جنيه من الأكل. ناقصك %d جنيه" % (int(_min_o), int(_min_o - _shop_sub + 0.999)))
        fee = fee_setting("delv_fee")  # MM: one delivery fee for every restaurant (global setting)
        disc, dcode, dby = 0.0, "", ""
        code = str(d.get("discount_code", "")).strip().upper()
        if code:
            # Phase 2b: the use is counted atomically with the check, so two parallel orders can never spend the same last use
            dc = db.one("update discounts set uses=uses+1 where code=? and active=1 and (max_uses=0 or uses<max_uses) returning id, code, amount, borne_by, max_uses, uses", (code,))
            if not dc:
                ip_budget("dcfail", 20, 600)
                bad("كود الخصم غير صحيح أو انتهى")
            if db.one("select 1 as x from orders where discount_code=? and status not in ('cancelled','rejected') and (customer_id=? or (phone<>'' and phone=?))", (dc["code"], u["id"], str(u.get("contact") or ""))):
                bad("استخدمت كود الخصم ده قبل كده. الكود بيتستخدم مرة واحدة لكل عميل")
            if (dc["amount"] or 0) > sub + 0.001:
                db.q("update discounts set uses=case when uses>0 then uses-1 else 0 end where code=?", (code,))
                bad("قيمة كود الخصم أكبر من قيمة الأوردر. الكود ده مش بيتطبق على الأوردر ده")
            disc = min(dc["amount"], sub)
            dcode, dby = dc["code"], dc["borne_by"]
        _svc_pct = pct_setting("svc_pct")
        # MM2: the service fee sits on the SHOP price of the food only (never on the delivery, never on our markup)
        _svc, total = order_totals(sub, _shop_sub, fee, disc, (disc if dby == "restaurant" else 0.0), _svc_pct)
        # Phase 2b: the 3-active-orders limit and the double-tap duplicate check in one round trip
        _ck = db.one("select (select count(*) from orders where customer_id=? and status in ('pay','new','accepted','ready','picked')) as nact, (select id from orders where customer_id=? and rest_id=? and address=? and total=? and status in ('new','pay') and created>=? order by id desc limit 1) as dup_id",
                     (u["id"], u["id"], r["id"], addr, total, now() - 150))
        if _ck["nact"] >= 3:
            if code:
                db.q("update discounts set uses=case when uses>0 then uses-1 else 0 end where code=?", (code,))
            bad("لديك 3 طلبات قيد التنفيذ، برجاء الانتظار حتى يكتمل أحدها")
        if _ck["dup_id"]:
            _dr = db.one("select items from orders where id=?", (_ck["dup_id"],))
            try:
                _same_items = sorted((x["id"], x["qty"]) for x in json.loads((_dr or {}).get("items") or "[]")) == sorted((x["id"], x["qty"]) for x in its)
            except Exception:
                _same_items = False
            if _same_items:
                if code:
                    db.q("update discounts set uses=case when uses>0 then uses-1 else 0 end where code=?", (code,))
                return {"id": _ck["dup_id"], "total": total}
        pm = str(d.get("pay_method") or "cash")
        pref, pimg = "", ""
        if pm not in ("cash", "vodafone", "instapay", "wallet"):
            bad("طريقة الدفع غير معروفة. اختار كاش أو فودافون كاش أو إنستا باي أو المحفظة")
        if pm in ("vodafone", "instapay") and setting("pay_on") != "1":
            bad("الدفع الإلكتروني متوقف حاليًا، اختار كاش")
        if pm == "wallet":
            wal_sweep(u["id"])
            _wb = wal_bal(u["id"])
            if _wb < total:
                bad("رصيدك في المحفظة مش كفاية. رصيدك %d ج والطلب %d ج. اشحن رصيدك أو اختار الدفع كاش" % (_wb, int(total)))
        if pm in ("vodafone", "instapay"):
            pref = re.sub(r"[^0-9]", "", str(d.get("pay_ref", "")))
            if len(pref) != 4:
                bad("برجاء كتابة آخر 4 أرقام من رقم عملية التحويل")
            pimg = str(d.get("pay_img") or "")
            if not _IMG_OK.fullmatch(pimg) or len(pimg) > 300000:
                bad("برجاء رفع صورة إيصال التحويل (صورة واضحة وصغيرة الحجم)")
            if db.one("select 1 as x from orders where pay_method=? and pay_ref=? and total=? and status<>'cancelled' and created>=?", (pm, pref, total, now() - 172800)):
                db.q("update discounts set uses=case when uses>0 then uses-1 else 0 end where code=?", (code,)) if code else None
                bad("رقم العملية هذا مستخدم من قبل في طلب آخر، برجاء مراجعته")
        # Phase 2b: returning * gives the event row without a re-select
        orow = db.q("insert into orders(customer_id,rest_id,name,phone,address,lat,lng,loc_acc,loc_note,note,items,subtotal,fee,discount,discount_code,discount_by,total,status,created,pay_method,pay_ref,pay_img) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) returning *",
                    (u["id"], r["id"], u["name"], ph, addr, lat, lng, lacc, lnote, note, json.dumps(its, ensure_ascii=False), round(sub, 2), fee, disc, dcode, dby, total, "new" if pm in ("cash", "wallet") else "pay", now(), pm, pref, pimg))[0]
        db.q("update orders set area=(select area from restaurants where id=?) where id=?", (orow["rest_id"], orow["id"]))
        orow["area"] = (db.one("select area from orders where id=?", (orow["id"],)) or {}).get("area") or ""
        oid = orow["id"]
        if pm == "wallet":
            # the payment sits in the SAME transaction as the order: if the debit fails the order is rolled back with it
            wal_move(u["id"], -int(total), "pay", "دفع الطلب #%d" % oid, ref="order:%d" % oid, short_msg="رصيدك في المحفظة مش كفاية. اشحن رصيدك أو اختار الدفع كاش")
            db.q("update orders set paid_at=? where id=?", (now(), oid))
        # Phase 2b: one CASE update counts all sold items (merged by item) instead of one update per item
        _sq = {}
        for it in its:
            _sq[it["id"]] = _sq.get(it["id"], 0) + it["qty"]
        _sids = sorted(_sq)
        _sp = []
        for _i in _sids:
            _sp += [_i, _sq[_i]]
        db.q("update items set sold = sold + case id " + " ".join("when ? then ?" for _ in _sids) + " else 0 end where id in (" + ",".join("?" * len(_sids)) + ")", tuple(_sp + _sids))
        # ==== MM: snapshot the whole money model on the order (restaurant % with our markup inside, service fee, delivery commission) ====
        _cb = max(0.0, round(sub - (disc if dby == "restaurant" else 0), 2))
        _cpct = min(100.0, max(0.0, float((db.one("select commission_pct from restaurants where id=?", (r["id"],)) or {}).get("commission_pct") or 0)))
        _camt = float(int(max(0.0, (sub if dby != "restaurant" else _cb) - _shop_sub) + 0.5)) if _cpct > 0 else 0.0  # the listed price already includes the markup, so our cut sits inside it
        _dcp = pct_setting("delv_comm_pct")
        _dcamt = float(int((fee or 0) * _dcp / 100.0 + 0.5)) if _dcp else 0.0
        db.q("update orders set commission_pct=?, commission_amt=?, svc_pct=?, svc_amt=?, delv_comm_pct=?, delv_comm_amt=?, markup_incl=1, shop_subtotal=? where id=?", (_cpct, _camt, _svc_pct, _svc, _dcp, _dcamt, round(_shop_sub, 2), oid))
        # ==== END MM ====
        ev(orow, "placed" if pm in ("cash", "wallet") else "payreq", u, _rname=r["name"], _rowner=r["owner_id"])
        return {"id": oid, "total": total, "bal": (wal_bal(u["id"]) if pm == "wallet" else None)}

    if p == "/api/orders" and m == "GET":
        base = "select " + order_cols("o.") + ", r.name as rest_name, case when o.courier_id is not null then coalesce((select x.name from users x where x.id=o.courier_id),'حساب محذوف') else null end as courier_name, (select x.contact from users x where x.id=o.courier_id) as courier_phone, (select x.contact from users x where x.id=r.owner_id) as rest_phone from orders o join restaurants r on r.id=o.rest_id "
        _cnt = None
        if role == "customer":
            rows = db.q(base + "where o.customer_id=? order by o.id desc limit 60", (u["id"],))
        elif role == "restaurant":
            rows = db.q(base + "where r.owner_id=? order by o.id desc limit 80", (u["id"],))
        elif role == "courier":
            rows = db.q(base + "where (o.status in ('accepted','ready') and o.courier_id is null and not exists(select 1 from order_events w where w.order_id=o.id and w.kind='released' and w.courier_id=?)) or (o.courier_id=? and o.status in ('picked','delivered','failed') and (o.status='picked' or o.picked_at>=?)) order by o.id desc limit 80", (u["id"], u["id"], day_start()))
        else:
            st = (qs.get("status") or [""])[0]
            day = (qs.get("day") or [""])[0]
            cond, par = [], []
            if (qs.get("view") or [""])[0] == "board":
                # Every order still in play, plus only the newest closed ones: 300 closed rows were
                # ~840 KB of JSON and ~20 ms of CPU on every refresh. The day's closed totals ride
                # along in _cnt, so the admin's counters stay exact without the rows.
                _d0 = day_start()
                rows = db.q(base + "where o.status in ('pay','new','accepted','ready','picked') order by o.id desc limit 300")
                _closed = db.q(base + "where o.status in ('delivered','failed','cancelled','rejected') and o.created>=? order by o.id desc limit 50", (_d0,))
                if _closed:
                    rows = list(rows) + list(_closed)
                    rows.sort(key=lambda x: -x["id"])
                try:
                    _cnt = {r["status"]: int(r["n"]) for r in db.q("select status, count(*) as n from orders where created>=? group by status", (_d0,))}
                except Exception:
                    traceback.print_exc()
                    _cnt = None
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
        _cd_ids, _cloc, _rll = set(), {}, {}
        if role == "courier":
            _pick = [int(x["id"]) for x in rows if x["status"] == "picked" and x.get("courier_id") == u["id"]]
            if _pick:
                _cd_ids = set(x["order_id"] for x in db.q("select order_id from courier_issues where kind='cant_deliver' and resolved_at=0 and order_id in (%s)" % ",".join(str(i) for i in _pick)))
                _cloc = db.one("select lat,lng,acc,ts from courier_loc where uid=?", (u["id"],)) or {}
                _rl = sorted(set(int(x["rest_id"]) for x in rows if x["status"] == "picked" and x.get("courier_id") == u["id"] and not x.get("collected_at")))
                if _rl:
                    for _r in db.q("select id,lat,lng from restaurants where id in (%s)" % ",".join(str(i) for i in _rl)):
                        _rll[_r["id"]] = _r
        _cancev = {}
        if any(x["status"] in ("cancelled", "rejected") for x in rows):
            _ids = [int(x["id"]) for x in rows if x["status"] in ("cancelled", "rejected")]
            for _e in db.q("select order_id, kind, note, actor_role from order_events where kind in ('cancelled','rejected') and order_id in (%s) order by id desc" % ",".join(str(i) for i in _ids)):
                _cancev.setdefault(_e["order_id"], _e)
        for o in rows:
            o = order_out(o, role)
            if role == "restaurant":
                for k in ("address", "lat", "lng", "loc_acc", "loc_note"):
                    o.pop(k, None)
            if role == "courier" and o["status"] in ("accepted", "ready") and not o.get("courier_id") and _live.get(o["id"]) != u["id"]:
                continue
            if role == "courier" and o["status"] == "picked" and o.get("courier_id") == u["id"]:
                o["cd"] = 1 if o["id"] in _cd_ids else 0
                _g = gate_info_at(o, _cloc, _rll)
                o["gate"] = {"ok": _g[0], "m": _g[1], "why": _g[2], "lim": int(GATE_CUST_M if o.get("collected_at") else GATE_M), "loc": bool(_cloc.get("lat") is not None and (_cloc.get("ts") or 0) >= now() - FRESH_S)}
            if role == "courier" and o["status"] == "picked" and o.get("courier_id") == u["id"] and not o.get("collected_at"):
                _rr = _rll.get(o["rest_id"]) or {}
                if _rr.get("lat") is not None and _rr.get("lng") is not None:
                    o["rest_lat"], o["rest_lng"] = round(_rr["lat"], 6), round(_rr["lng"], 6)
                _acc = int(o.get("accepted_at") or 0)
                o["late_left"] = max(0, LATE_CANCEL_S - (now() - _acc)) if _acc > 0 else LATE_CANCEL_S
            if role == "courier" and (o["status"] in ("accepted", "ready") or (o["status"] == "picked" and not o.get("collected_at"))):
                for k in ("address", "lat", "lng", "loc_acc", "loc_note"):
                    o.pop(k, None)  # name and phone stay: the courier sees the customer from the first step
            if o["status"] in ("cancelled", "rejected"):
                _ce = _cancev.get(o["id"])
                if _ce:
                    _wh = {"restaurant": "المطعم لغى الطلب", "customer": "العميل لغى الطلب", "admin": "تم إلغاء الطلب من الإدارة", "courier": "الطيار لغى الطلب"}.get(_ce.get("actor_role") or "", "تم إلغاء الطلب")
                    _nt = str(_ce.get("note") or "").strip()
                    o["cancel_note"] = _wh + (("، السبب: " + _nt) if _nt else "")
                    if _ce.get("actor_role") == "system":
                        o["cancel_note"] = "اتلغى تلقائيًا لأن المطعم مردّش خلال %d دقيقة" % (NEW_EXPIRE_S // 60)
            o["has_c"] = 1 if o.get("courier_id") and o.get("courier_name") != DELETED_COURIER else 0
            if role != "courier":
                o.pop("rest_phone", None)
            if role == "customer":
                o.pop("courier_id", None)
                o["courier_phone"] = o.get("courier_phone") or ""  # name and phone show in the order details from the moment a courier is assigned
            elif role == "restaurant":
                o["courier_phone"] = o.get("courier_phone") or ""
            elif role == "courier":
                o.pop("courier_phone", None)
            out.append(o)
        out = order_extras(out, role)
        if _cnt and out:
            out[0]["cnt"] = _cnt
        return out

    if p == "/api/order/track" and role == "customer" and m == "POST":
        # live courier position for the customer: read-only, cached 10s per order, only while the order is on the way
        oid = int(d.get("id") or 0)
        ck = (oid, u["id"])
        hit = TRACK_CACHE.get(ck)
        if hit and now() - hit[0] < 10:
            return hit[1]
        o = db.one("select id,status,courier_id,collected_at,lat,lng,rest_id from orders where id=? and customer_id=?", (oid, u["id"]))
        if not o:
            bad("الأوردر مش موجود", 404)
        out = {"on": False, "status": o["status"]}
        if o["status"] == "picked" and o.get("collected_at") and o.get("courier_id"):
            l = db.one("select lat,lng,ts from courier_loc where uid=?", (o["courier_id"],)) or {}
            if l.get("lat") is not None and l.get("ts") and l["ts"] >= now() - 120:
                out = {"on": True, "status": "picked", "lat": round(l["lat"], 5), "lng": round(l["lng"], 5), "age": now() - l["ts"]}
                if o.get("lat") is not None and o.get("lng") is not None:
                    km = hav(l["lat"], l["lng"], o["lat"], o["lng"])
                    out["dlat"], out["dlng"] = o["lat"], o["lng"]
                    out["m"] = int(km * 1000)
                    out["eta_min"] = max(1, int(round(km * 1000 * 1.3 / 5.5 / 60)))
                _rr = db.one("select lat,lng,name from restaurants where id=?", (o["rest_id"],)) or {}
                if _rr.get("lat") is not None and _rr.get("lng") is not None:
                    out["rlat"], out["rlng"], out["rname"] = _rr["lat"], _rr["lng"], _rr.get("name") or ""
            else:
                out["wait"] = True
        if len(TRACK_CACHE) > 500:
            TRACK_CACHE.clear()
        TRACK_CACHE[ck] = (now(), out)
        return out

    if p == "/api/order/rate" and role == "customer" and m == "POST":
        hold("order", int(d.get("id") or 0))
        o = db.one("select * from orders where id=? and customer_id=?", (int(d.get("id") or 0), u["id"]))
        st_ = int(fnum(d.get("stars"), 1, 5, 0) or 0)
        _rest = str(d.get("target") or "") == "rest"
        if not o or o["status"] != "delivered" or (not _rest and not o["courier_id"]):
            bad("الأوردر مش متاح للتقييم")
        if not _rest and not db.one("select 1 as x from users where id=? and role='courier'", (o["courier_id"],)):
            bad("حساب الطيار محذوف ومش متاح للتقييم")
        if st_ < 1 or st_ > 5:
            bad("التقييم من 1 لـ 5")
        if ((o.get("rest_rating") if _rest else o.get("rating")) or 0) > 0:
            bad("اتقيّم قبل كده")
        if now() - (o["delivered_at"] or 0) > 3 * 86400:
            bad("وقت التقييم خلص")
        _note = re.sub(r"\s+", " ", lim(d.get("note"), 200, "الملاحظة"))
        if _rest:
            db.q("update orders set rest_rating=?, rest_rating_note=? where id=?", (st_, _note, o["id"]))
        else:
            db.q("update orders set rating=?, rating_note=? where id=?", (st_, _note, o["id"]))
        db.commit()
        return {"ok": True, "rating": st_}

    if p == "/api/order_action" and m == "POST":
        hold("order", int(d.get("id", 0) or 0))
        if str(d.get("action") or "") in ("collect", "deliver", "at_rest", "at_customer") and u["role"] == "courier":
            # fix 1: the client sends its freshest fix with the tap; store it so the gate judges this position, not the last periodic ping
            _al, _ag = fnum(d.get("lat"), -90, 90, 6), fnum(d.get("lng"), -180, 180, 6)
            if _al is not None and _ag is not None:
                accept_loc(u["id"], _al, _ag, fnum(d.get("acc"), 0, 100000, 1), now())
        o = db.one("select o.*, r.owner_id, r.name as rname from orders o join restaurants r on r.id=o.rest_id where o.id=?", (int(d.get("id", 0) or 0),))
        if not o:
            bad("الطلب غير موجود", 404)
        a, st = d.get("action"), o["status"]
        if role == "restaurant" and o["owner_id"] == u["id"]:
            if a == "accept" and st == "new":
                pm = int(d.get("prep_min", 0) or 0)
                if not 5 <= pm <= 180:
                    bad("اختار وقت التجهيز")
                db.q("update orders set status='accepted', prep_min=?, accepted_at=? where id=? and status='new'", (pm, now(), o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                ev(o, "accepted", u, prep=pm)
                try:
                    auto_assign(db.one("select * from orders where id=?", (o["id"],)))
                except Exception:
                    traceback.print_exc()
            elif a == "reject" and st == "new":
                reason = lim(d.get("reason"), 100, "السبب")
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
                reason = lim(d.get("reason"), 100, "السبب")
                if not reason:
                    bad("اختار سبب الإلغاء")
                db.q("update orders set status='cancelled', reject_reason=? where id=? and status in ('accepted','ready','picked') and (collected_at is null or collected_at=0)", (reason, o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                release_discount(o)
                release_items(o)
                ev(o, "cancelled", u, note=reason)
                if o.get("courier_id"):
                    cnote(o["courier_id"], "الطلب #%d اتلغى من المطعم%s" % (o["id"], ("، السبب: " + reason) if reason else ""), "restaurant")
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
                if (o.get("pay_method") or "cash") == "cash" and debt_locked(u["id"]):
                    bad("حسابك واقف عن الأوردرات الكاش لحد ما تسدد من تبويب الدفعات", 403)
                hold("courier", u["id"])  # the MAXACT count and the take stay atomic across orders
                if active_count(u["id"]) >= MAXACT:
                    sus(o, u, "take", "تعدى الحد الأقصى للأوردرات الشغالة", 2)
                    bad("معاك %d أوردرات شغالة، خلّص واحد الأول" % MAXACT, 409)
                db.q("update orders set status='picked', courier_id=?, picked_at=? where id=? and status in ('accepted','ready') and courier_id is null", (u["id"], now(), o["id"]))
                if db.last_count != 1:
                    bad("الأوردر اتاخد")
                ev(o, "picked", u)
            elif a == "take":
                bad("الأوردر معاك بالفعل" if o["courier_id"] == u["id"] else "الأوردر اتسند لطيار تاني أو اتغيرت حالته", 409)
            elif a == "at_rest" and st == "picked" and o["courier_id"] == u["id"] and not o.get("collected_at"):
                _g = gate_info(o, u["id"], "rest")
                if _g[0] is False:
                    bad("شغّل الموقع واستنى لحد ما يتحدد، محتاج أعرف إنك عند المطعم" if _g[2] == "noloc" else "لازم تكون عند المطعم. إنت بعيد حوالي %d متر" % _g[1], 409)
                db.q("update orders set rest_arrived_at=? where id=? and status='picked' and (rest_arrived_at is null or rest_arrived_at=0)", (now(), o["id"]))
                return {"ok": True}
            elif a == "at_customer" and st == "picked" and o["courier_id"] == u["id"] and o.get("collected_at"):
                db.q("update orders set cust_arrived_at=? where id=? and status='picked' and (cust_arrived_at is null or cust_arrived_at=0)", (now(), o["id"]))
                _ca = db.one("select cust_arrived_at from orders where id=?", (o["id"],)) or {}
                return {"ok": True, "wait": max(0, UNREACH_S - (now() - int(_ca.get("cust_arrived_at") or 0)))}
            elif a == "collect" and st == "picked" and o["courier_id"] == u["id"] and o.get("ready_at") and not o.get("collected_at"):
                _g = gate_info(o, u["id"], "rest")
                if _g[0] is False:
                    bad("شغّل الموقع واستنى لحد ما يتحدد، محتاج أعرف إنك عند المطعم" if _g[2] == "noloc" else "لازم تكون عند المطعم عشان تأكد الاستلام. إنت بعيد حوالي %d متر" % _g[1], 409)
                TRACK_CACHE.clear()
                db.q("update orders set collected_at=? where id=? and status='picked' and (collected_at is null or collected_at=0)", (now(), o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                db.q("update orders set proof_code=? where id=?", ("%04d" % secrets.randbelow(10000), o["id"]))
                VER[0] = int(time.time() * 1000)
                ev(o, "collected", u)
            elif a == "deliver" and st == "picked" and o["courier_id"] == u["id"] and o.get("collected_at"):
                hold("courier", u["id"])  # debt_check afterwards reads and writes this courier's debt row
                TRACK_CACHE.clear()
                _g = gate_info(o, u["id"], "cust")
                if d.get("at") and _g[0] is not True:
                    # offline sync: a client-supplied time never skips the distance check. The server uses the courier's own last server-side position:
                    # fresh position = the normal gate; stale position (no signal) is accepted only when that last position was close to the customer.
                    _a0 = d.get("at")
                    try:
                        _a0 = int(_a0)
                    except Exception:
                        _a0 = now()
                    _a0 = min(max(_a0, o.get("collected_at") or 0), now())
                    _H = LOCHIST.get(u["id"]) or []
                    if _H and o.get("lat") is not None:
                        _w = [e for e in _H if _a0 - 120 <= e[0] <= _a0 + 90 and e[0] >= (o.get("collected_at") or 0)]
                        _pv = [e for e in _H if e[0] < _a0 - 120 and e[0] >= (o.get("collected_at") or 0) - 30]
                        if _w:
                            if any(hav(e[1], e[2], o["lat"], o["lng"]) * 1000 <= GATE_CUST_M + min(e[3], 200) for e in _w):
                                _g = (True, 0, "offline_sync")
                        elif _pv:
                            e = _pv[-1]  # no signal around that time: the last position before the gap must be close to the customer
                            if hav(e[1], e[2], o["lat"], o["lng"]) * 1000 <= OFFLINE_NEAR_M + min(e[3], 200):
                                _g = (True, 0, "offline_sync")
                    elif not _H:
                        _l = db.one("select lat,lng,acc,ts from courier_loc where uid=?", (u["id"],)) or {}
                        if _l.get("lat") is not None and o.get("lat") is not None and _l.get("ts") and _l["ts"] < now() - FRESH_S and hav(_l["lat"], _l["lng"], o["lat"], o["lng"]) * 1000 <= OFFLINE_NEAR_M + min(max(_l.get("acc") or 0, 0), 200):
                            _g = (True, 0, "offline_sync")
                    if _g[0] is not True:
                        sus(o, u, "deliver", "حاول يسجل تسليم بوقت أوفلاين والسيرفر مش شايفه قريب من العميل", 2)
                if _g[0] is False:
                    bad("شغّل الموقع واستنى لحد ما يتحدد، محتاج أعرف إنك عند العميل" if _g[2] == "noloc" else "لازم تكون عند العميل عشان تأكد التسليم. إنت بعيد حوالي %d متر" % _g[1], 409)
                _cd = str(d.get("code") or "").strip()
                _pc = str(o.get("proof_code") or "")
                _pk = "pc:%d" % o["id"]
                _pf = [x for x in FAILS.get(_pk, []) if time.time() - x < 1800]
                if _pc and len(_pf) >= 5:
                    bad("كود التسليم اتكتب غلط مرات كتير. كلّم الإدارة", 429)
                if _pc and _cd != _pc:
                    _pf.append(time.time())
                    FAILS[_pk] = _pf
                    sus(o, u, "deliver", "حاول يسجل تسليم بكود غلط", 2)
                    bad("كود التسليم مش صح. اسأل العميل عن الأربع أرقام اللي في تطبيقه", 409)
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
                try:
                    debt_check(u["id"])
                except Exception:
                    pass
            elif a == "cant_deliver" and st == "picked" and o["courier_id"] == u["id"] and o.get("collected_at"):
                _why = lim(d.get("reason"), 100, "السبب") or "مش قادر أسلم"
                if not db.one("select 1 as x from courier_issues where order_id=? and kind='cant_deliver' and resolved_at=0", (o["id"],)):
                    add_issue("cant_deliver", o, u["id"], 0, {"rule": "الطيار بيقول: مش قادر يسلّم الأوردر (%s)" % _why})
                    _ro = (db.one("select owner_id from restaurants where id=?", (o["rest_id"],)) or {}).get("owner_id")
                    if _ro:
                        ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "rmsg", SYSTEM, note="%d|%s" % (_ro, "الطيار بلّغ إنه مش قادر يسلّم الأوردر #%d (%s). الإدارة بتتابع وهتبلغك" % (o["id"], _why)))
                    VER[0] = int(time.time() * 1000)
            elif a == "fail" and st == "picked" and o["courier_id"] == u["id"] and o.get("collected_at"):
                reason = lim(d.get("reason"), 100, "السبب")
                if not reason:
                    bad("اختار سبب تعذر التوصيل")
                if reason.strip() in ("العميل لا يرد", "العميل مابيردش", "العميل لا يرد / مبيردش"):
                    _ca = int(o.get("cust_arrived_at") or 0)
                    if not _ca:
                        bad("اضغط «وصلت العميل» الأول، وبعدها اتصل بيه واستنى %d دقيقة" % (UNREACH_S // 60), 409)
                    _left = UNREACH_S - (now() - _ca)
                    if _left > 0:
                        bad("لسه فاضل %d ثانية. اتصل بالعميل وابعتله واتساب واستنى %d دقيقة كاملة" % (_left, UNREACH_S // 60), 409)
                db.q("update orders set status='failed', fail_reason=? where id=? and status='picked'", (reason, o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                ev(o, "failed", u, note=reason)
                _ro = (db.one("select owner_id from restaurants where id=?", (o["rest_id"],)) or {}).get("owner_id")
                if _ro:
                    ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "rmsg", SYSTEM, note="%d|%s" % (_ro, "الأوردر #%d تعذر توصيله (%s). الإدارة هتأكد استرداده من الطيار وهتبلغك" % (o["id"], reason)))
            elif a == "late_cancel" and st == "picked" and o["courier_id"] == u["id"] and not o.get("collected_at"):
                # the one exception to "a courier never cancels after pickup": the restaurant is very late and the food is not collected yet
                _acc = int(o.get("accepted_at") or 0)
                if _acc <= 0 or now() - _acc < LATE_CANCEL_S:
                    bad("زرار الإلغاء بيظهر بعد %d دقيقة تأخير من المطعم" % (LATE_CANCEL_S // 60), 409)
                _rs = "المطعم اتأخر أكتر من %d دقيقة" % (LATE_CANCEL_S // 60)
                db.q("update orders set status='cancelled', reject_reason=? where id=? and status='picked' and (collected_at is null or collected_at=0)", (_rs, o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                release_discount(o)
                release_items(o)
                ev(o, "cancelled", u, note=_rs)
                _ro = (db.one("select owner_id from restaurants where id=?", (o["rest_id"],)) or {}).get("owner_id")
                if _ro:
                    ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "rmsg", SYSTEM, note="%d|%s" % (_ro, "الأوردر #%d اتأخر أكتر من %d دقيقة والطيار ألغاه. الإدارة هتأكد استرجاع الأوردر وهتبلغك" % (o["id"], LATE_CANCEL_S // 60)))
                VER[0] = int(time.time() * 1000)
                return {"ok": True}
            elif a == "collect" and st == "picked" and o["courier_id"] == u["id"] and not o.get("collected_at") and not o.get("ready_at"):
                bad("المطعم لسه مجهّزش الأوردر، استنى شوية وهتقدر تستلم", 409)
            else:
                if a in ("collect", "deliver", "fail", "take"):
                    if st in ("cancelled", "rejected", "failed"):
                        bad("الأوردر ده اتلغى أو خلص ومش شغال معاك دلوقتي، ومش محسوب عليك أي مخالفة", 409)
                    sus(o, u, a, "إجراء %s في حالة غلط أو على أوردر مش بتاعه (الحالة: %s)" % (ACT_AR.get(a, a), STATUS_GEN.get(st, st)))
                bad("إجراء غير مناسب")
        elif role == "customer" and o["customer_id"] == u["id"] and a == "cancel":
            if st not in ("new", "pay"):
                if st in ("cancelled", "rejected", "failed"):
                    bad("الطلب ده اتلغى بالفعل")
                if st == "delivered":
                    bad("الطلب ده اتسلّم بالفعل")
                bad("المطعم بدأ يحضّر طلبك فمش ممكن يتلغى دلوقتي. برجاء التواصل معنا لو في مشكلة")
            db.q("update orders set status='cancelled' where id=? and status in ('new','pay')", (o["id"],))
            if db.last_count != 1:
                bad("إجراء غير مناسب")
            release_discount(o)
            release_items(o)
            ev(o, "cancelled", u, note="بطلب العميل قبل قبول المطعم")
        elif role == "admin" and a == "release" and st == "picked" and o["courier_id"] and not o.get("collected_at"):
            wreason = lim(d.get("reason"), 100, "السبب")
            if not wreason:
                bad("اختار سبب السحب")
            db.q("update orders set status=?, courier_id=null, picked_at=0 where id=? and status='picked' and (collected_at is null or collected_at=0)", ("ready" if o.get("ready_at") else "accepted", o["id"]))
            if db.last_count != 1:
                bad("إجراء غير مناسب")
            ev(o, "released", u, note=wreason)
        elif role == "admin" and a == "confirm_pay" and st == "pay":
            db.q("update orders set status='new', paid_at=? where id=? and status='pay'", (now(), o["id"]))
            if db.last_count != 1:
                bad("إجراء غير مناسب")
            ev(o, "paid", u, note="")
        elif role == "admin" and a == "cancel" and (st in OPEN_STATES or st in ("failed", "delivered")):
            reason = lim(d.get("reason"), 100, "السبب")
            if not reason:
                bad("اختار سبب الإلغاء")
            if st == "delivered":
                # the money is already settled on a delivered order: keep the record and flag it as cancelled by the admin
                db.q("update orders set admin_cancelled=1, reject_reason=? where id=? and status='delivered'", (reason, o["id"]))
                if db.last_count != 1:
                    bad("إجراء غير مناسب")
                ev(o, "cancelled", u, note="إلغاء إداري بعد التسليم: " + reason)
                VER[0] = int(time.time() * 1000)
                return {"ok": True}
            db.q("update orders set status='cancelled', reject_reason=? where id=? and status in ('pay','new','accepted','ready','picked','failed')", (reason, o["id"]))
            if db.last_count != 1:
                bad("إجراء غير مناسب")
            release_discount(o)
            release_items(o)
            ev(o, "cancelled", u, note=reason)
            if o.get("courier_id") and st == "picked":
                cnote(o["courier_id"], "الطلب #%d اتلغى من الإدارة%s" % (o["id"], "، رجّع الأكل للمطعم" if (o.get("collected_at") or 0) > 0 else ""), "admin")
            if o.get("collected_at") and st in ("picked", "failed"):
                _ro = (db.one("select owner_id from restaurants where id=?", (o["rest_id"],)) or {}).get("owner_id")
                if _ro:
                    ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "rmsg", u, note="%d|%s" % (_ro, "الأوردر #%d اتلغى (%s). الطيار معاه الأكل وهيرجعه للمطعم بعد تأكيد الإدارة" % (o["id"], reason)))
            VER[0] = int(time.time() * 1000)
        else:
            bad("غير مسموح", 403)
        return {"ok": True}

    # ---------- courier
    if p == "/api/shift_defs" and role in ("courier", "admin"):
        return shift_defs(False)
    if p == "/api/courier/week" and role == "courier":
        defs = shift_defs(True)
        t = now()
        out = []
        ever = bool(db.one("select 1 as x from shifts where uid=?", (u["id"],)))
        for i in range(7):
            day = (cairo_now() + timedelta(days=i)).strftime("%Y-%m-%d")
            pd = pick_def(u["id"], day)
            ds = []
            for d0 in defs:
                st0, en0 = def_span(d0, day)
                mine = bool(pd and int(pd["id"]) == int(d0["id"]))
                ds.append({"id": int(d0["id"]), "start_h": int(d0["start_h"]), "end_h": int(d0["end_h"]),
                           "label": shift_label(d0), "from": st0, "to": en0, "mine": mine,
                           "running": st0 <= t < en0, "past": t >= en0, "started": t >= st0,
                           "can_pick": (t < st0) and not mine,
                           "can_cancel": mine and (st0 - t) >= CANCEL_S})
            out.append({"day": day, "today": i == 0, "picked": (int(pd["id"]) if pd else None), "shifts": ds})
        return {"days": out, "now": t, "cancel_window_s": CANCEL_S, "ever": ever,
                "duty": bool(is_on_duty(u["id"])), "labels": [shift_label(x) for x in defs]}
    if p == "/api/courier/shift" and role == "courier":
        if m == "POST":
            try:
                sh = int(d.get("shift"))
            except Exception:
                bad("اختار نوبة العمل")
            if not 0 <= sh <= 2:
                bad("نوبة العمل دي مش متاحة")
            _d0 = def_at_start(int(sh) * 8)
            if not _d0:
                bad("نوبة العمل دي مش متاحة")
            _st0, _en0 = def_span(_d0, today_str())
            if now() >= _st0:
                bad("نوبة العمل دي بدأت، مش ينفع تختارها. اختار نوبة تانية")
            pick_set(u["id"], today_str(), _d0)
        _pdd = pick_def(u["id"], today_str())
        return {"day": today_str(), "now": cur_shift(), "picked": (int(_pdd["id"]) if _pdd else None), "labels": [shift_label(x) for x in shift_defs(True)], "ever": bool(db.one("select 1 as x from shifts where uid=?", (u["id"],))), "duty": bool(is_on_duty(u["id"])), "duty_since": duty_since(u["id"]), "duty_end": duty_end(u["id"]), "off_by": duty_off_by(u["id"]), "off_at": duty_off_at(u["id"]), "blocked_admin": bool(admin_closed(u["id"])), "srv_t": now(), "orders": active_count(u["id"])}
    if p == "/api/courier/pick" and role == "courier":
        if m != "POST":
            bad("بيانات غير صحيحة، جرّب تاني")
        day = str(d.get("day") or today_str())[:10]
        days = [(cairo_now() + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]
        if day not in days:
            bad("اليوم ده مش متاح")
        try:
            did = int(d.get("id"))
        except Exception:
            bad("اختار نوبة العمل")
        d0 = def_by_id(did)
        if not d0 or not int(d0["active"] or 0):
            bad("نوبة العمل دي مش متاحة")
        st0, en0 = def_span(d0, day)
        if now() >= st0:
            bad("نوبة العمل دي بدأت، مش ينفع تختارها. اختار نوبة تانية")
        pick_set(u["id"], day, d0)
        return {"ok": True, "day": day, "picked": did, "label": shift_label(d0), "from": st0, "to": en0}
    if p == "/api/courier/unpick" and role == "courier":
        if m != "POST":
            bad("بيانات غير صحيحة، جرّب تاني")
        day = str(d.get("day") or today_str())[:10]
        d0 = pick_def(u["id"], day)
        if not d0:
            return {"ok": True, "day": day, "picked": None}
        st0, en0 = def_span(d0, day)
        if now() >= st0 - CANCEL_S:
            bad("نوبة العمل دي قربت تبدأ (أقل من ساعتين)، مش ينفع تلغيها من هنا. كلم الإدارة")
        pick_clear(u["id"], day)
        return {"ok": True, "day": day, "picked": None}
    if p == "/api/admin/shifts" and role == "admin":
        day = _q1(qs, "day") or today_str()
        defs = shift_defs(False)
        rows = db.q("select * from shifts where day=?", (day,))
        by = {}
        for r in rows:
            dd = pick_def(r["uid"], day)
            if not dd:
                continue
            by.setdefault(int(dd["id"]), []).append(int(r["uid"]))
        names = {int(x["id"]): x for x in db.q("select id,name,contact,active from users where role='courier'")}
        out = []
        for dd in defs:
            st0, en0 = def_span(dd, day)
            ppl = []
            for uid in by.get(int(dd["id"]), []):
                x = names.get(uid) or {}
                ppl.append({"id": uid, "name": x.get("name") or "", "contact": x.get("contact") or "", "active": int(x.get("active") or 0)})
            out.append({"id": int(dd["id"]), "label": shift_label(dd), "active": int(dd["active"] or 0),
                        "from": st0, "to": en0, "n": len(ppl), "couriers": ppl})
        return {"day": day, "now": now(), "shifts": out,
                "days": [(cairo_now() + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)],
                "defs": [{"id": int(x["id"]), "label": shift_label(x), "active": int(x["active"] or 0)} for x in defs]}
    if p == "/api/admin/shift_unassign" and role == "admin":
        try:
            uid = int(d.get("uid"))
        except Exception:
            bad("بيانات غير صحيحة، جرّب تاني")
        day = str(d.get("day") or today_str())[:10]
        pick_clear(uid, day)
        ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "adminmsg", SYSTEM, note="%d|%s" % (uid, "الإدارة شالت نوبتك يوم %s. اختار نوبة تانية من التطبيق." % day))
        return {"ok": True, "day": day, "uid": uid}
    if p == "/api/admin/money_edit" and m == "POST" and role == "admin":
        # direct edit of a stored money figure; same delete password; every change lands in the private audit log
        tn = time.time()
        fk = "mon:%d" % u["id"]
        fl = [x for x in FAILS.get(fk, []) if tn - x < LOCK_WIN]
        if len(fl) >= LOCK_N and tn - fl[-1] < LOCK_S:
            FAILS[fk] = fl
            bad("محاولات كثيرة غير صحيحة. برجاء المحاولة بعد %d دقائق" % max(1, int((LOCK_S - (tn - fl[-1])) // 60) + 1), 429)
        _pw = str(d.get("pw") or "")[:40]
        if not _pw or not setting("delpw_salt") or h(_pw, setting("delpw_salt")) != setting("delpw_hash"):
            fl.append(tn)
            FAILS[fk] = fl[-LOCK_N:]
            bad("الباسوورد غلط", 403)
        FAILS.pop(fk, None)
        _tg = str(d.get("target") or "")
        _fld = str(d.get("field") or "")
        _id = int(d.get("id", 0) or 0)
        _val = fnum(d.get("value"), -1000000, 1000000)
        if _val is None:
            bad("اكتب رقم صحيح")
        _map = {"order": ("orders", ("subtotal", "fee", "discount", "total"), "الأوردر"),
                "cpay": ("cpay", ("amount",), "دفعة طيار"),
                "rpay": ("rpay", ("amount",), "دفعة مطعم")}
        if _tg not in _map or _fld not in _map[_tg][1]:
            bad("تعديل غير مسموح")
        _tbl, _ok, _lbl = _map[_tg]
        _row = db.one("select * from %s where id=?" % _tbl, (_id,))
        if not _row:
            bad("السجل مش موجود", 404)
        _old = _row.get(_fld)
        db.q("update %s set %s=? where id=?" % (_tbl, _fld), (round(_val, 2), _id))
        db.q("insert into money_audit(ts,by_uid,by_name,action,target,tid,field,old_v,new_v,note) values(?,?,?,?,?,?,?,?,?,?)",
             (now(), u["id"], u.get("name") or "", "edit", _lbl, _id, _fld, str(_old if _old is not None else ""), str(round(_val, 2)), str(d.get("note") or "")[:200]))
        _derived = []
        if _tg == "order" and _fld in ("subtotal", "fee", "discount"):
            # linked figures: the order total and the restaurant commission follow the edit (same formulas as order creation),
            # so courier earnings, restaurant settlement and every report total stay consistent. each derived change gets its own hidden audit row.
            _n = db.one("select subtotal,fee,discount,discount_by,total,commission_pct,commission_amt,svc_pct,svc_amt,delv_comm_pct,delv_comm_amt,markup_incl,shop_subtotal from orders where id=?", (_id,))
            _sub, _fee, _dis = float(_n["subtotal"] or 0), float(_n["fee"] or 0), float(_n["discount"] or 0)
            _sp = float(_n.get("svc_pct") or 0)
            _shop = float(_n.get("shop_subtotal") or 0) or _sub
            _nsvc = float(int(max(0.0, _shop - (_dis if (_n.get("discount_by") or "") == "restaurant" else 0)) * _sp / 100.0 + 0.5)) if _sp else 0.0
            _nt = float(max(int(_sub + _fee - _dis + _nsvc + 0.5), int(_fee + 0.5)))
            _cb = max(0.0, round(_sub - (_dis if (_n.get("discount_by") or "") == "restaurant" else 0), 2))
            _cpc = float(_n.get("commission_pct") or 0)
            # MM: orders created under the new model carry the markup inside the listed price, older ones were a straight deduction
            _nc = float(int(_cb * _cpc / (100.0 + _cpc) + 0.5)) if (_n.get("markup_incl") and _cpc > 0) else float(int(_cb * _cpc / 100.0 + 0.5))
            if _n.get("markup_incl") and _cpc > 0 and (_n.get("discount_by") or "") != "restaurant" and _shop > 0 and _shop != _sub:
                _nc = float(max(0, int(_sub - _shop + 0.5)))
            _ndc = float(int(_fee * float(_n.get("delv_comm_pct") or 0) / 100.0 + 0.5)) if _n.get("delv_comm_pct") else 0.0
            for _f2, _o2, _n2 in (("total", _n["total"], _nt), ("commission_amt", _n["commission_amt"], _nc), ("svc_amt", _n.get("svc_amt"), _nsvc), ("delv_comm_amt", _n.get("delv_comm_amt"), _ndc)):
                if round(float(_o2 or 0), 2) != _n2:
                    db.q("update orders set %s=? where id=?" % _f2, (_n2, _id))
                    db.q("insert into money_audit(ts,by_uid,by_name,action,target,tid,field,old_v,new_v,note) values(?,?,?,?,?,?,?,?,?,?)",
                         (now(), u["id"], u.get("name") or "", "auto", _lbl, _id, _f2, str(_o2 if _o2 is not None else ""), str(_n2), ("تلقائي بسبب تعديل " + _fld)[:200]))
                    _derived.append({"field": _f2, "old": _o2, "new": _n2})
        db.commit()
        VER[0] = int(time.time() * 1000)
        return {"ok": True, "old": _old, "new": round(_val, 2), "derived": _derived}
    if p == "/api/admin/money_log" and m == "POST" and role == "admin":
        _pw = str(d.get("pw") or "")[:40]
        if not _pw or not setting("delpw_salt") or h(_pw, setting("delpw_salt")) != setting("delpw_hash"):
            bad("الباسوورد غلط", 403)
        _rows = db.q("select id,ts,by_name,action,target,tid,field,old_v,new_v,note from money_audit order by id desc limit 200")
        return {"log": [{"id": x["id"], "ts": x["ts"], "by": x["by_name"], "action": x["action"], "target": x["target"], "tid": x["tid"], "field": x["field"], "old": x["old_v"], "new": x["new_v"], "note": x["note"]} for x in _rows]}
    if p == "/api/admin/delpw" and m == "POST" and role == "admin":
        """verify the delete/edit password server-side: the hidden admin lock only opens on ok."""
        _pw = str(d.get("pw") or "")[:40]
        _sl = setting("delpw_salt")
        _tn = time.time()
        _fk = "delpw:%d" % u["id"]
        _fl = [x for x in FAILS.get(_fk, []) if _tn - x < LOCK_WIN]
        if len(_fl) >= LOCK_N and _tn - _fl[-1] < LOCK_S:
            FAILS[_fk] = _fl
            bad("محاولات كثيرة غير صحيحة. برجاء المحاولة بعد شوية", 429)
        if not _sl or not _pw or not secrets.compare_digest(h(_pw, _sl), str(setting("delpw_hash"))):
            _fl.append(_tn)
            FAILS[_fk] = _fl[-LOCK_N:]
            bad("الباسوورد غلط", 403)
        FAILS.pop(_fk, None)
        return {"ok": True}
    if p == "/api/courier/face" and role == "courier":
        st = face_state(u["id"])
        st["enrolled_at"] = (face_row(u["id"]) or {}).get("enrolled") or 0
        return st
    if p == "/api/courier/face/save" and role == "courier":
        if m != "POST":
            bad("بيانات غير صحيحة، جرّب تاني")
        vecs = face_parse_vecs(d.get("vecs"), 20, 24) if d.get("vecs") is not None else None
        if d.get("vecs") is not None and vecs is None:
            bad("مقدرناش نقرا الوجه، جرّب تاني")
        if vecs is None:
            raw = d.get("vec")
            try:
                one = [float(x) for x in (raw or [])]
            except Exception:
                bad("مقدرناش نقرا الوجه، جرّب تاني")
            if len(one) < 64 or len(one) > 512 or any(x != x or abs(x) > 100 for x in one):
                bad("مقدرناش نقرا الوجه، جرّب تاني")
            vecs = [one]
        n = len(vecs[0])
        mean = [sum(v[i] for v in vecs) / len(vecs) for i in range(n)]
        if len(vecs) >= 5:
            ds = sorted(face_dist(v, mean) for v in vecs)
            if ds[len(ds) // 2] > 0.5 or ds[-1] > 0.8:
                face_log(u["id"], ds[-1], 0, "enroll_bad", str(d.get("device") or "")[:160], int(d.get("ms") or 0))
                bad("اللقطات مش متطابقة مع بعض. سجّل تاني في مكان منور وانت لوحدك قدام الكاميرا")
        if face_vec(u["id"]):
            if not int(d.get("again") or 0):
                bad("بصمة وجهك متسجلة بالفعل")
            if setting("face_re_%d" % u["id"]) != "1":
                bad("تغيير البصمة محتاج موافقة الإدارة")
        val = ",".join("%.6f" % x for x in mean)
        r = face_row(u["id"])
        if r:
            db.q("update face set vec=?, enrolled=?, updated=? where uid=?", (val, now(), now(), u["id"]))
        else:
            db.insert("insert into face(uid,vec,enrolled,updated) values(?,?,?,?)", (u["id"], val, now(), now()))
        db.q("delete from face_set where uid=?", (u["id"],))
        if len(vecs) >= 5:
            for v in vecs:
                db.q("insert into face_set(uid,vec,ts) values(?,?,?)", (u["id"], ",".join("%.6f" % x for x in v), now()))
        set_setting("face_re_%d" % u["id"], "0")
        set_setting("face_rev_%d" % u["id"], "0")
        set_setting("face_unl_%d" % u["id"], "0")
        face_log(u["id"], 0, 1, "enroll", str(d.get("device") or "")[:160], int(d.get("ms") or 0), len(vecs), len(vecs))
        face_mark(u["id"])
        return {"ok": True, "enrolled": True, "thr": face_thr(), "shots": len(vecs)}
    if p == "/api/courier/face/check" and role == "courier":
        if m != "POST":
            bad("بيانات غير صحيحة، جرّب تاني")
        base = face_vec(u["id"])
        if not base:
            bad("بصمة وجهك مش متسجلة")
        st = face_state(u["id"])
        if st["locked"]:
            bad("وصلت للحد الأقصى من المحاولات. الإدارة لازم تراجع حسابك وتفتحه تاني")
        dev = str(d.get("device") or "")[:160]
        ms = int(d.get("ms") or 0)
        if str(d.get("timeout") or "") == "1":
            face_log(u["id"], 0, 0, "nofacet", dev, ms)  # no face seen: logged but NOT counted as a failed try
            st = face_state(u["id"])
            return {"ok": False, "why": "timeout", "left": st["left"], "locked": st["locked"]}
        if str(d.get("lt") or "") == "1":
            # the safety challenge ran out of time on the page: logged, NOT counted as a failed try, the page restarts the check. Entry still needs a passed challenge.
            face_log(u["id"], 0, 0, "nolive", dev, ms, 0, 0, "challenge_timeout")
            st = face_state(u["id"])
            return {"ok": False, "why": "chtimeout", "left": st["left"], "locked": st["locked"]}
        refs = face_vecs(u["id"])
        if refs:
            vecs = face_parse_vecs(d.get("vecs"), 5 if len(refs) >= 5 else 3, 8)
            if vecs is None or len(vecs[0]) != len(base):
                bad("قراية الوجه مش مظبوطة، جرّب تاني (المحاولة دي مش محسوبة)")
            need = 3 if len(refs) >= 5 else 2
        else:
            vecs = face_parse_vecs(d.get("vecs"), 1, 6) if d.get("vecs") is not None else None
            if vecs is None:
                try:
                    one = [float(x) for x in (d.get("vec") or [])]
                except Exception:
                    bad("مقدرناش نقرا الوجه، جرّب تاني")
                if len(one) != len(base) or any(x != x or abs(x) > 100 for x in one):
                    bad("قراية الوجه مش مظبوطة، جرّب تاني (المحاولة دي مش محسوبة)")
                vecs = [one]
            if len(vecs[0]) != len(base):
                bad("قراية الوجه مش مظبوطة، جرّب تاني (المحاولة دي مش محسوبة)")
            refs = [base]
            need = min(2, len(vecs))
        scores = sorted(face_score(v, refs) for v in vecs)
        npass = sum(1 for x in scores if x <= face_thr())
        ok = npass >= need
        dist = round(scores[min(need, len(scores)) - 1], 4)
        why = ""
        _wl = ""
        if len(refs) >= 5 and not ok:
            # the face itself did not match: blame the face, not the safety challenge
            why = "face"
            _wl = "face_mismatch"
        if len(refs) >= 5 and ok:
            # new-style enrollment: the safety challenge (blink or turn) must have passed on the page, and the face
            # seen right after it must match too (so the challenge is tied to the same face)
            lv = face_parse_vecs([d.get("lvec")], 1, 1) if d.get("lvec") else None
            if int(d.get("live") or 0) != 1 or not lv or len(lv[0]) != len(base):
                ok = False
                why = "live"
                _wl = "challenge_not_passed" if int(d.get("live") or 0) != 1 else "no_challenge_shot"
            elif face_score(lv[0], refs) > face_thr():
                ok = False
                why = "live"
                _wl = "challenge_face_mismatch"
        if not ok and not why:
            _wl = "face_count"
        if ok:
            _wl = "ok"
        if why == "":
            pass
        face_log(u["id"], dist, ok, "check", dev, ms, len(vecs), npass, _wl)
        st = face_state(u["id"])
        if st["locked"]:
            db.q("update duty set face_ok_at=0 where uid=?", (u["id"],))
        if ok:
            if duty_row(u["id"]):
                db.q("update duty set face_ok_at=? where uid=?", (now(), u["id"]))
            else:
                db.q("insert into duty(uid,on_at,off_at,off_by,end_at,face_ok_at) values(?,?,?,?,?,?)", (u["id"], 0, 0, "", 0, now()))
        return {"ok": ok, "dist": dist, "thr": face_thr(), "left": st["left"], "locked": st["locked"], "why": why}
    if p == "/api/admin/face_attempts" and role == "admin":
        rows = db.q("select f.*, u.name from face_try f left join users u on u.id=f.uid order by f.id desc limit 60")
        out = []
        for r in rows:
            out.append({"id": r["id"], "uid": r["uid"], "name": r["name"] or "", "ts": r["ts"], "dist": r["dist"], "ok": int(r["ok"] or 0),
                        "kind": r["kind"], "device": r["device"] or "", "ms": int(r["ms"] or 0), "shots": int(r.get("shots") or 0), "passed": int(r.get("passed") or 0), "why": r.get("why") or ""})
        for c in db.q("select u.id,u.name from users u where u.role='courier' and u.active=1"):
            c["face"] = face_state(c["id"])
        return {"attempts": out, "couriers": [{"id": c["id"], "name": c["name"], "face": face_state(c["id"]), "rev": int(setting("face_rev_%d" % c["id"]) or 0)} for c in db.q("select id,name from users where role='courier' and active=1")],
                "thr": face_thr(), "tries": face_tries()}
    if p == "/api/admin/face_thr" and role == "admin":
        try:
            thr = float(d.get("thr"))
        except Exception:
            bad("رقم غير صحيح")
        if not (0.2 <= thr <= 0.9):
            bad("خلّي الرقم بين 0.20 و 0.90")
        tr = int(d.get("tries") or face_tries())
        if not (1 <= tr <= 50):
            bad("عدد المحاولات بين 1 و 50")
        set_setting("face_thr", str(thr))
        set_setting("face_tries", str(tr))
        return {"ok": True, "thr": face_thr(), "tries": face_tries()}
    if p == "/api/admin/face_clear" and role == "admin":
        uid = int(d.get("uid") or 0)
        set_setting("face_rev_%d" % uid, "0")
        set_setting("face_unl_%d" % uid, "0")
        db.q("delete from face where uid=?", (uid,))
        db.q("delete from face_set where uid=?", (uid,))
        db.q("delete from face_try where uid=? and kind='check' and ts>=?", (uid, day_start()))
        db.q("update duty set face_ok_at=0 where uid=?", (uid,))
        return {"ok": True, "uid": uid}
    if p == "/api/admin/face_reenroll" and role == "admin":
        uid = int(d.get("uid") or 0)
        set_setting("face_re_%d" % uid, "1")
        return {"ok": True, "uid": uid}
    if p == "/api/admin/face_review" and role == "admin":
        uid = int(d.get("uid") or 0)
        set_setting("face_rev_%d" % uid, str(face_state(uid)["fails_today"]))
        return {"ok": True, "uid": uid}
    if p == "/api/admin/face_reset" and role == "admin":
        uid = int(d.get("uid") or 0)
        set_setting("face_unl_%d" % uid, str(now() + 1))
        set_setting("face_rev_%d" % uid, str(face_fails_today(uid)))
        db.q("update duty set face_ok_at=0 where uid=?", (uid,))
        return {"ok": True, "uid": uid}
    if p == "/api/courier/duty" and role == "courier":
        if m == "POST" and str(d.get("action") or "") == "end":
            bad("إنهاء الشغل بيتم من الإدارة بس")
        if m == "POST":
            if not is_on_duty(u["id"]) or not duty_row(u["id"]):
                _t = now()
                if admin_closed(u["id"], _t):
                    bad("الإدارة قفلت نوبتك. كلم الإدارة قبل ما تبدأ تاني")
                if not face_vec(u["id"]):
                    bad("سجّل بصمة وجهك الأول قبل ما تبدأ الشغل")
                if face_vec(u["id"]):
                    _dr = duty_row(u["id"]) or {}
                    if not (_dr.get("face_ok_at") or 0) or _t - (_dr.get("face_ok_at") or 0) > 600:
                        bad("لازم تطابق وجهك الأول قبل ما تبدأ الشغل")
                _e = duty_end_for_start(u["id"], _t)
                if duty_row(u["id"]):
                    db.q("update duty set on_at=?, off_by='', end_at=?, al30=0, al15=0 where uid=?", (_t, _e, u["id"]))
                else:
                    db.q("insert into duty(uid,on_at,off_at,off_by,end_at) values(?,?,?,?,?)", (u["id"], _t, 0, "", _e))
                VER[0] = int(time.time() * 1000)
                try:
                    for _o in db.q("select * from orders where status in ('accepted','ready') and courier_id is null order by id"):
                        if active_count(u["id"]) >= MAXACT:
                            break
                        if auto_assign(_o):
                            break
                except Exception:
                    traceback.print_exc()
        return {"duty": bool(is_on_duty(u["id"])), "duty_since": duty_since(u["id"]), "duty_end": duty_end(u["id"]), "blocked_admin": bool(admin_closed(u["id"])), "srv_t": now(), "orders": active_count(u["id"]), "area": ((db.one("select area from users where id=?", (u["id"],)) or {}).get("area") or DEF_AREA)}
    if p == "/api/courier/ping" and role == "courier" and m == "POST":
        hold("courier", u["id"])
        t = now()
        lat, lng = fnum(d.get("lat"), -90, 90, 6), fnum(d.get("lng"), -180, 180, 6)
        acc = fnum(d.get("acc"), 0, 100000, 1)
        accept_loc(u["id"], lat, lng, acc, t)
        notes = db.q("select id, order_id from courier_issues where courier_id=? and kind='released_offline' and notified=0", (u["id"],))
        for n in notes:
            db.q("update courier_issues set notified=1 where id=?", (n["id"],))
        _un = db.one("select count(*) as n from cnotes where uid=? and is_read=0", (u["id"],))["n"]
        _dv = debt_view(u["id"])
        return {"ok": True, "withdrawn": [n["order_id"] for n in notes], "unread": _un, "debt": _dv["debt"], "locked": _dv["locked"], "limit": _dv["limit"], "warn": _dv["warn"], "area": ((db.one("select area from users where id=?", (u["id"],)) or {}).get("area") or DEF_AREA)}
    if p == "/api/courier/notes" and role == "courier" and m == "GET":
        return {"notes": [{"id": n["id"], "text": n["text"], "ts": n["ts"], "read": bool(n["is_read"]), "kind": n["kind"]} for n in db.q("select * from cnotes where uid=? order by id desc limit 40", (u["id"],))]}
    if p == "/api/courier/returns" and role == "courier" and m == "GET":
        # food the courier still has to bring back: picked up, then the order failed or was cancelled
        return [{"id": o["id"], "rest": o["rname"], "why": (o.get("fail_reason") or o.get("reject_reason") or ""), "status": o["status"]}
                for o in db.q("select o.id, o.status, o.fail_reason, o.reject_reason, r.name as rname from orders o join restaurants r on r.id=o.rest_id where o.courier_id=? and o.status in ('failed','cancelled') and coalesce(o.collected_at,0)>0 and coalesce(o.returned_at,0)=0 and coalesce(o.picked_at,0)>? order by o.id desc limit 10", (u["id"], now() - 3 * 86400))]
    if p == "/api/courier/return_confirm" and role == "courier" and m == "POST":
        hold("courier", u["id"])
        try:
            _oid = int(d.get("id"))
        except Exception:
            bad("طلب غير صحيح")
        o = db.one("select o.*, r.owner_id as owner_id, r.name as rname from orders o join restaurants r on r.id=o.rest_id where o.id=?", (_oid,))
        if not o or o["courier_id"] != u["id"]:
            bad("الأوردر ده مش بتاعك", 403)
        if o["status"] not in ("failed", "cancelled") or not (o.get("collected_at") or 0):
            bad("مفيش أكل مطلوب ترجعه في الأوردر ده", 409)
        if (o.get("returned_at") or 0) > 0:
            return {"ok": True, "already": True}
        db.q("update orders set returned_at=? where id=? and coalesce(returned_at,0)=0", (now(), o["id"]))
        if o.get("owner_id"):
            ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "rmsg", SYSTEM, note="%d|%s" % (o["owner_id"], ("الطيار %s رجّع أكل الأوردر #%d للمطعم. اتأكد من استلامه" % (u["name"], o["id"]))[:140].replace("|", " ")))
        cnote(u["id"], "تم تسجيل إنك رجّعت أكل الأوردر #%d للمطعم" % o["id"], "msg")
        VER[0] = int(time.time() * 1000)
        return {"ok": True}
    if p == "/api/courier/notes_read" and role == "courier" and m == "POST":
        hold("courier", u["id"])
        db.q("update cnotes set is_read=1 where uid=? and is_read=0", (u["id"],))
        return {"ok": True}
    if p == "/api/courier/debt" and role == "courier" and m == "GET":
        r = debt_view(u["id"])
        r["phone"] = setting("debt_phone") or "01002992233"
        r["pays"] = [{"id": x["id"], "amount": x["amount"], "ts": x["ts"], "state": x["state"], "note": x["note"]} for x in db.q("select id,amount,ts,state,note from cpay where uid=? order by id desc limit 15", (u["id"],))]
        return r
    if p == "/api/courier/pay" and role == "courier" and m == "POST":
        _a = fnum(d.get("amount"), 1, 100000, 2)
        _im = str(d.get("img") or "")
        if _a is None:
            bad("اكتب المبلغ اللي حولته")
        if not _IMG_OK.fullmatch(_im) or len(_im) > 200000:
            bad("ارفع صورة التحويل (صورة واضحة وصغيرة)")
        hold("courier", u["id"])
        if db.one("select count(*) as n from cpay where uid=? and state='pending'", (u["id"],))["n"] >= 3:
            bad("عندك دفعات لسه الإدارة ما راجعتهاش. استنى شوية")
        db.q("insert into cpay(uid,amount,img,ts) values(?,?,?,?)", (u["id"], _a, _im, now()))
        admin_alert("💳 إيصال تسديد جديد من طيار (%s): %s جنيه — افتح الدفعات" % (u.get("name") or "", ("%g" % float(_a))), ref="cp:%d:%s:%d" % (u["id"], _a, int(now())))
        VER[0] = int(time.time() * 1000)
        return {"ok": True}
    if p == "/api/my/record" and role == "courier" and m == "GET":
        rows = db.q("select * from orders where courier_id=? and status='delivered' and delivered_at>=? order by delivered_at desc", (u["id"], day_start()))
        failed = db.one("select count(*) as n from orders where courier_id=? and status='failed' and picked_at>=?", (u["id"], day_start()))["n"]
        s = sum_orders(rows)
        _svc_cash = round(sum((o.get("svc_amt") or 0) for o in rows if (o.get("pay_method") or "cash") == "cash"), 2)
        _food_cash = round(sum((o.get("subtotal") or 0) - ((o.get("discount") or 0) if (o.get("discount_by") or "") == "restaurant" else 0) for o in rows if (o.get("pay_method") or "cash") == "cash"), 2)
        _dcomm = round(sum((o.get("delv_comm_amt") or 0) for o in rows if (o.get("pay_method") or "cash") == "cash"), 2)
        return {"viol": viol_stats(u["id"]), "rating": courier_score(u["id"]), "delivered": s["count"], "cash": wp(sum((o["total"] or 0) for o in rows if (o.get("pay_method") or "cash") == "cash")), "fees": wp(s["fees"]), "cash_fees": wp(sum((o["fee"] or 0) for o in rows if (o.get("pay_method") or "cash") == "cash")), "online_fees": wp(sum((o["fee"] or 0) for o in rows if (o.get("pay_method") or "cash") != "cash")), "svc_cash": wp(_svc_cash), "food_cash": wp(_food_cash), "dcomm": wp(_dcomm), "failed": failed,
                "orders": [{"id": o["id"], "total": wp(o["total"]), "fee": wp(o["fee"]), "at": o["delivered_at"], "pm": o.get("pay_method") or "cash"} for o in rows],
                "failed_orders": [{"id": o["id"], "total": wp(o["total"]), "at": o["picked_at"], "why": o.get("fail_reason") or ""} for o in db.q("select id,total,picked_at,fail_reason from orders where courier_id=? and status='failed' and picked_at>=? order by picked_at desc", (u["id"], day_start()))]}

    # ---------- restaurant
    if role == "restaurant":
        r = db.one("select * from restaurants where owner_id=?", (u["id"],))
        if not r:
            bad("لا يوجد مطعم", 404)
        if m == "POST":
            hold("rest", u["id"])
        # ==== COMMISSION BLOCK: restaurant sees its % and what it is owed ====
        if p == "/api/my/balance" and m == "GET":
            return rest_balance(r["id"])
        if p == "/api/my/dues" and m == "GET":
            return dues_view(r["id"])
        if p == "/api/my/dues_pay" and m == "POST":
            # the restaurant reports a transfer to us (Vodafone Cash / InstaPay) with the receipt photo; the admin confirms it in the dashboard
            _rid = r["id"]
            hold("rest", _rid)
            _a = fnum(d.get("amount"), 1, 1000000, 2)
            _im = str(d.get("img") or "")
            if _a is None:
                bad("اكتب المبلغ اللي حولته")
            if not _IMG_OK.fullmatch(_im) or len(_im) > 200000:
                bad("ارفع صورة التحويل (صورة واضحة وصغيرة)")
            try:
                _raw = base64.b64decode(_im.split(",", 1)[1], validate=True)
            except Exception:
                bad("الصورة غير مناسبة")
            if not (_raw[:3] == b"\xff\xd8\xff" or _raw[:8] == b"\x89PNG\r\n\x1a\n" or (_raw[:4] == b"RIFF" and _raw[8:12] == b"WEBP")):
                bad("الصورة غير مناسبة")
            _meth = str(d.get("method") or "")
            if _meth not in ("vodafone", "instapay"):
                bad("اختار طريقة التحويل")
            _v = dues_view(_rid)
            _pend = round(sum(x["amount"] for x in _v["reqs"] if x["state"] == "pending"), 2)
            if _v["owe"] <= 0:
                bad("مفيش مستحقات عليك دلوقتي")
            if _a > round(_v["owe"] - _pend, 2) + 0.009:
                bad("المبلغ أكبر من المتبقي عليك (المستحق %s ناقص تحويلات لسه مستنية مراجعة %s)" % (_v["owe"], _pend))
            _h = hashlib.sha256(_im.encode()).hexdigest()
            if db.one("select 1 as x from rpay_req where h=? and state<>'rejected'", (_h,)):
                bad("صورة التحويل دي اتبعتت قبل كده")
            if db.one("select count(*) as n from rpay_req where rid=? and state='pending'", (_rid,))["n"] >= 3:
                bad("عندك تحويلات لسه الإدارة ما راجعتهاش. استنى شوية")
            db.q("insert into rpay_req(rid,amount,img,ts,method,h) values(?,?,?,?,?,?)", (_rid, _a, _im, now(), _meth, _h))
            admin_alert("💳 إثبات تحويل جديد من مطعم: %s جنيه — افتح الدفعات" % ("%g" % float(_a)), ref="rp:%s" % _h)
            VER[0] = int(time.time() * 1000)
            return {"ok": True}
        # ==== END COMMISSION BLOCK ====
        if p == "/api/my/earnings" and m == "GET":
            days = []
            for i in range(7):
                a, b = day_start(i), (day_start(i - 1) if i else now() + 1)
                x = db.one("select count(*) as n, coalesce(sum(subtotal - case when discount_by='restaurant' then coalesce(discount,0) else 0 end),0) as s from orders where rest_id=? and status='delivered' and delivered_at>=? and delivered_at<?", (r["id"], a, b)) or {}
                days.append({"ago": i, "n": x.get("n") or 0, "sum": round(x.get("s") or 0, 2)})
            rt = db.one("select count(*) as n, avg(rest_rating) as a from orders where rest_id=? and rest_rating>0", (r["id"],)) or {}
            _ra = rt.get("a")  # s91: pg avg() returns Decimal, which json cannot serialize -> float first
            return {"days": days, "rating": round(float(_ra), 1) if _ra is not None else None, "rating_n": rt.get("n") or 0}
        if p == "/api/my/info" and m == "GET":
            _nc = [x["order_id"] for x in db.q("select i.order_id from courier_issues i join orders o on o.id=i.order_id where i.kind='no_courier_available' and i.resolved_at=0 and o.rest_id=? and o.status in ('accepted','ready')", (r["id"],))]
            return {"no_courier": _nc, "has_loc": r.get("lat") is not None and r.get("lng") is not None, "id": r["id"], "name": r["name"], "is_open": r["is_open"], "open_now": open_now(r), "fee": r["fee"], "hours_from": r["hours_from"], "hours_to": r["hours_to"], "promo": r.get("promo") or "", "pct": r.get("commission_pct") or 0, "big_limit": (fnum(setting("big_order_limit"), 1, 10000000) if setting("big_order_limit") not in (None, "") else 1000)}
        if p == "/api/my/location" and m == "POST":
            lat, lng = fnum(d.get("lat"), -90, 90, 6), fnum(d.get("lng"), -180, 180, 6)
            if lat is None or lng is None:
                bad("الموقع غير صحيح")
            if rest_missing(dict(r, lat=lat, lng=lng)) == ["hours"]:
                bad("تم حفظ اللوكيشن. فاضل مواعيد العمل: اختار المواعيد أو «مفتوح طول الوقت»")
            if not (21 <= lat <= 32 and 24 <= lng <= 37):
                bad("الموقع ده برة مصر، اتأكد من الموقع")
            db.q("update restaurants set lat=?, lng=? where id=?", (lat, lng, r["id"]))
            return {"ok": True}
        if p == "/api/my/menu" and m == "GET":
            return db.q("select id,name,price,avail,category,pv,coalesce(shop_price, price) as shop_price from items where rest_id=? order by category, id", (r["id"],))
        if p == "/api/my/open_now" and m == "POST":
            db.q("update restaurants set is_open=1, open_day=? where id=?", (cairo_now().strftime("%Y-%m-%d"), r["id"]))
            VER[0] = int(time.time() * 1000)
            return {"ok": True, "open_now": True}
        if p == "/api/my/toggle" and m == "POST":
            db.q("update restaurants set is_open=1-is_open where id=?", (r["id"],))
            return {"ok": True}
        if p == "/api/my/hours" and m == "POST":
            a, b = str(d.get("from", "")).strip(), str(d.get("to", "")).strip()
            _all = 1 if str(d.get("all_day") or "") in ("1", "true", "True") else 0
            if _all:
                a = b = ""
            elif not (a and b):
                bad("اكتب ميعاد الفتح وميعاد القفل، أو اختار مفتوح طول الوقت")
            if (a or b) and not (HHMM.match(a) and HHMM.match(b)):
                bad("اكتب الوقت بالشكل 09:00")
            if a and a == b:
                bad("ميعاد الفتح والقفل زي بعض. لو مفتوح طول اليوم اختار مفتوح طول الوقت")
            if r.get("lat") is None or r.get("lng") is None:
                bad("تم حفظ المواعيد. فاضل لوكيشن المطعم: حدده من الإعدادات")
            db.q("update restaurants set hours_from=?, hours_to=?, hours_24=?, hours_set=1 where id=?", (a, b, _all, r["id"]))
            return {"ok": True}
        if p == "/api/my/promo" and m == "POST":
            db.q("update restaurants set promo=? where id=?", (clean_promo(d.get("text", "")), r["id"]))
            return {"ok": True}
        if p == "/api/my/menu_import" and m == "POST":
            # free menu import from a QR link: reads the page on the server, returns a DRAFT only (nothing is saved here)
            _k = r["id"]
            _t = time.time()
            if _t - MI_LAST.get(_k, 0) < 3:
                return {"items": [], "reason": "busy"}
            MI_LAST[_k] = _t
            if not MI_SEM.acquire(blocking=False):
                return {"items": [], "reason": "busy"}
            try:
                try:
                    _res = menu_import(str(d.get("url") or ""))
                except MIErr as _e:
                    _host = (urlparse(str(d.get("url") or "")).hostname or "").lower()
                    _fb = _host.endswith(("facebook.com", "fb.com", "fb.me", "instagram.com"))
                    if _e.code in ("http_401", "http_403", "http_429") or (_fb and _e.code.startswith("http_4")):
                        return {"items": [], "reason": "closed"}
                    if _e.code in ("bad_url", "blocked"):
                        return {"items": [], "reason": "bad_url"}
                    return {"items": [], "reason": "fetch"}
                except Exception:
                    traceback.print_exc()
                    return {"items": [], "reason": "fetch"}
                _res["items"] = _res["items"][:MI_MAX_ITEMS]
                return {"items": _res["items"], "reason": _res["reason"], "source": _res["source"]}
            finally:
                MI_SEM.release()
        if p == "/api/my/item" and m == "POST":
            nm = str(d.get("name", "")).strip()
            if len(nm) > 80:
                bad("الاسم أطول من 80 حرف (كتبت %d). اختصره" % len(nm))
            pr = fnum(d.get("price"), 0.01, 100000)
            if not nm:
                bad("اكتب اسم الصنف")
            if pr is None:
                bad("سعر الصنف مش صحيح. اكتب رقم أكبر من صفر")
            if pr != int(pr):
                bad("سعر الصنف لازم يكون جنيه صحيح من غير كسور")
            _pc = float((db.one("select commission_pct from restaurants where id=?", (r["id"],)) or {}).get("commission_pct") or 0)
            _lp = listed_price(pr, _pc)  # MM: the shop enters its own price; the app shows it plus our commission
            iid = db.insert("insert into items(rest_id,name,price,category,shop_price) values(?,?,?,?,?)", (r["id"], nm, _lp, lim(d.get("category"), 40, "التصنيف"), round(pr, 2)))
            VER[0] = int(time.time() * 1000)
            return {"id": iid, "shop": round(pr, 2), "price": _lp}
        if p in ("/api/my/item_edit", "/api/my/item_toggle", "/api/my/item_delete", "/api/my/photo", "/api/my/photo_delete") and m == "POST":
            mine = db.one("select * from items where id=? and rest_id=?", (int(d.get("id", 0) or 0), r["id"]))
            if not mine:
                bad("الصنف مش موجود", 404)
            if p == "/api/my/item_edit":
                nm = str(d.get("name", "")).strip()
                if len(nm) > 80:
                    bad("الاسم أطول من 80 حرف (كتبت %d). اختصره" % len(nm))
                pr = fnum(d.get("price"), 0.01, 100000)
                if not nm:
                    bad("اكتب اسم الصنف")
                if pr is None:
                    bad("سعر الصنف مش صحيح. اكتب رقم أكبر من صفر")
                if pr != int(pr):
                    bad("سعر الصنف لازم يكون جنيه صحيح من غير كسور")
                _pc = float((db.one("select commission_pct from restaurants where id=?", (r["id"],)) or {}).get("commission_pct") or 0)
                _lp = listed_price(pr, _pc)
                db.q("update items set name=?, price=?, category=?, shop_price=? where id=?", (nm, _lp, lim(d.get("category"), 40, "التصنيف"), round(pr, 2), mine["id"]))
                VER[0] = int(time.time() * 1000)
                mine["price"] = _lp
                mine["shop_price"] = round(pr, 2)
            elif p == "/api/my/item_toggle":
                db.q("update items set avail=1-avail where id=?", (mine["id"],))
            elif p == "/api/my/item_delete":
                db.q("delete from photos where item_id=?", (mine["id"],))
                db.q("delete from photos_s where item_id=?", (mine["id"],))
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
                db.q("delete from photos_s where item_id=?", (mine["id"],))
                db.q("insert into photos(item_id,data) values(?,?)", (mine["id"], data[len(pre):]))
                sm = str(d.get("small", ""))
                if sm.startswith(pre) and len(sm) <= 60000:
                    try:
                        sraw = base64.b64decode(sm[len(pre):], validate=True)
                        if sraw[:3] == b"\xff\xd8\xff":
                            db.q("insert into photos_s(item_id,data) values(?,?)", (mine["id"], sm[len(pre):]))
                    except Exception:
                        pass
                db.q("update items set pv=? where id=?", (new_pv(mine.get("pv")), mine["id"]))
            else:
                db.q("delete from photos where item_id=?", (mine["id"],))
                db.q("delete from photos_s where item_id=?", (mine["id"],))
                db.q("update items set pv=0 where id=?", (mine["id"],))
            if p == "/api/my/item_edit":
                return {"ok": True, "price": mine.get("price"), "shop": mine.get("shop_price")}
            return {"ok": True}

    # ---------- admin
    if role == "admin":
        # ==== ADMIN CONTROL: menu items, restaurant details, customers ====
        if p == "/api/admin/items" and m == "GET":
            _rid = int((qs.get("rid") or ["0"])[0] or 0)
            return db.q("select id,name,price,avail,category,pv,coalesce(shop_price, price) as shop_price from items where rest_id=? order by category, id", (_rid,))
        if p in ("/api/admin/item_add", "/api/admin/item_edit", "/api/admin/item_toggle", "/api/admin/item_delete", "/api/admin/item_photo", "/api/admin/item_photo_delete") and m == "POST":
            if p == "/api/admin/item_add":
                _rid = int(d.get("rid", 0) or 0)
                _rr = db.one("select id, commission_pct from restaurants where id=?", (_rid,))
                if not _rr:
                    bad("المطعم مش موجود", 404)
                nm = str(d.get("name", "")).strip()
                if not nm:
                    bad("اكتب اسم الصنف")
                if len(nm) > 80:
                    bad("الاسم أطول من 80 حرف (كتبت %d). اختصره" % len(nm))
                pr = fnum(d.get("price"), 0.01, 100000)
                if pr is None:
                    bad("سعر الصنف مش صحيح. اكتب رقم أكبر من صفر")
                if pr != int(pr):
                    bad("سعر الصنف لازم يكون جنيه صحيح من غير كسور")
                _lp = listed_price(pr, float(_rr.get("commission_pct") or 0))
                iid = db.insert("insert into items(rest_id,name,price,category,shop_price) values(?,?,?,?,?)", (_rid, nm, _lp, lim(d.get("category"), 40, "التصنيف"), round(pr, 2)))
                VER[0] = int(time.time() * 1000)
                return {"id": iid, "shop": round(pr, 2), "price": _lp}
            mine = db.one("select i.*, r.commission_pct as cpct from items i join restaurants r on r.id=i.rest_id where i.id=?", (int(d.get("id", 0) or 0),))
            if not mine:
                bad("الصنف مش موجود", 404)
            if p == "/api/admin/item_edit":
                nm = str(d.get("name", "")).strip()
                if not nm:
                    bad("اكتب اسم الصنف")
                if len(nm) > 80:
                    bad("الاسم أطول من 80 حرف (كتبت %d). اختصره" % len(nm))
                pr = fnum(d.get("price"), 0.01, 100000)
                if pr is None:
                    bad("سعر الصنف مش صحيح. اكتب رقم أكبر من صفر")
                if pr != int(pr):
                    bad("سعر الصنف لازم يكون جنيه صحيح من غير كسور")
                _lp = listed_price(pr, float(mine.get("cpct") or 0))
                db.q("update items set name=?, price=?, category=?, shop_price=? where id=?", (nm, _lp, lim(d.get("category"), 40, "التصنيف"), round(pr, 2), mine["id"]))
                VER[0] = int(time.time() * 1000)
                return {"ok": True, "price": _lp, "shop": round(pr, 2)}
            if p == "/api/admin/item_toggle":
                db.q("update items set avail=1-avail where id=?", (mine["id"],))
            elif p == "/api/admin/item_delete":
                db.q("delete from photos where item_id=?", (mine["id"],))
                db.q("delete from photos_s where item_id=?", (mine["id"],))
                db.q("delete from items where id=?", (mine["id"],))
            elif p == "/api/admin/item_photo":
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
                db.q("delete from photos_s where item_id=?", (mine["id"],))
                db.q("insert into photos(item_id,data) values(?,?)", (mine["id"], data[len(pre):]))
                sm = str(d.get("small", ""))
                if sm.startswith(pre) and len(sm) <= 60000:
                    try:
                        sraw = base64.b64decode(sm[len(pre):], validate=True)
                        if sraw[:3] == b"\xff\xd8\xff":
                            db.q("insert into photos_s(item_id,data) values(?,?)", (mine["id"], sm[len(pre):]))
                    except Exception:
                        pass
                db.q("update items set pv=? where id=?", (new_pv(mine.get("pv")), mine["id"]))
            else:
                db.q("delete from photos where item_id=?", (mine["id"],))
                db.q("delete from photos_s where item_id=?", (mine["id"],))
                db.q("update items set pv=0 where id=?", (mine["id"],))
            VER[0] = int(time.time() * 1000)
            return {"ok": True}
        if p == "/api/admin/rest_edit" and m == "POST":
            # restaurant name + open/closed switch (closed by the admin = customers see it closed, orders refused)
            _rid = int(d.get("id", 0) or 0)
            _rr = db.one("select id, owner_id from restaurants where id=?", (_rid,))
            if not _rr:
                bad("المطعم مش موجود", 404)
            if "name" in d:
                _nm = lim(d.get("name"), 80, "الاسم")
                if not _nm:
                    bad("اكتب الاسم")
                db.q("update restaurants set name=? where id=?", (_nm, _rid))
                db.q("update users set name=? where id=? and role='restaurant'", (_nm, _rr["owner_id"]))
            if "is_open" in d:
                _o = 1 if str(d.get("is_open")) in ("1", "true", "True") else 0
                db.q("update restaurants set is_open=?, open_day=? where id=?", (_o, cairo_now().strftime("%Y-%m-%d") if _o else "", _rid))
            VER[0] = int(time.time() * 1000)
            return {"ok": True}
        if p == "/api/admin/cust_toggle" and m == "POST":
            # block / unblock a customer by phone: every account on that phone, token rotated so a logged-in device drops at once
            _ids = [int(x) for x in (d.get("ids") or []) if str(x).isdigit()][:20]
            if not _ids:
                bad("العميل مش موجود", 404)
            _blk = 1 if d.get("block") else 0
            for _i in _ids:
                db.q("update users set active=?, token=? where id=? and role='customer'", (0 if _blk else 1, secrets.token_hex(16), _i))
            TOKC.clear()
            TOKU.clear()
            return {"ok": True, "blocked": bool(_blk)}
        if p == "/api/admin/cust_orders" and m == "POST":
            _ids = [int(x) for x in (d.get("ids") or []) if str(x).isdigit()][:20]
            if not _ids:
                return []
            _ph = ",".join("?" * len(_ids))
            return db.q("select o.id,o.status,o.total,o.created,o.address,r.name as rname from orders o left join restaurants r on r.id=o.rest_id where o.customer_id in (%s) order by o.id desc limit 100" % _ph, tuple(_ids))
        # ==== END ADMIN CONTROL ====
        if p == "/api/admin/add_restaurant" and m == "POST":
            nm = lim(d.get("name"), 80, "الاسم")
            fee = fee_setting("delv_fee")
            if not nm:
                bad("اكتب الاسم")
            _lat = fnum(d.get("lat"), -90, 90, 6) if d.get("lat") not in (None, "") else None
            _lng = fnum(d.get("lng"), -180, 180, 6) if d.get("lng") not in (None, "") else None
            _hf, _ht = str(d.get("hours_from") or "").strip(), str(d.get("hours_to") or "").strip()
            _h24 = 1 if str(d.get("hours_24") or "") in ("1", "true", "True") else 0
            _miss = []
            if _lat is None or _lng is None:
                _miss.append("loc")
            if not (_hf and _ht) and not _h24:
                _miss.append("hours")
            if _miss:
                bad(missing_msg(_miss))
            if (_hf or _ht) and not (HHMM.match(_hf) and HHMM.match(_ht)):
                bad("اكتب المواعيد بالشكل 09:00")
            code = new_code()
            uid = mk("restaurant", code, nm)
            cat = d.get("cat") if cat_ok(d.get("cat")) else "rest"
            db.q("insert into restaurants(owner_id,name,fee,cat,lat,lng,hours_from,hours_to,hours_24,hours_set) values(?,?,?,?,?,?,?,?,?,?)", (uid, nm, fee, cat, _lat, _lng, _hf, _ht, _h24, 1))
            _ar = str(d.get("area") or "").strip()
            db.q("update restaurants set area=? where owner_id=? and name=?", (_ar if _ar in AREAS else DEF_AREA, uid, nm))
            db.q("update restaurants set commission_pct=? where owner_id=? and name=? and coalesce(commission_pct,0)=0", (pct_setting("rest_comm_pct"), uid, nm))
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
            nm = lim(d.get("name"), 80, "الاسم")
            if not nm:
                bad("اكتب الاسم")
            ph = re.sub(r"[^0-9+]", "", str(d.get("phone", "")))[:20]
            courier_ph_check(ph)
            code = new_code()
            mk("courier", code, nm, ph)
            _ar = str(d.get("area") or "").strip()
            if _ar not in AREAS:
                _ar = DEF_AREA
            db.q("update users set area=? where phone=? and role='courier'", (_ar, code))
            return {"code": code}
        if p == "/api/admin/courier_phone" and m == "POST":
            ph = re.sub(r"[^0-9+]", "", str(d.get("phone", "")))[:20]
            courier_ph_check(ph, d.get("id"))
            db.q("update users set contact=? where id=? and role='courier'", (ph, int(d.get("id", 0) or 0)))
            return {"ok": True}
        if p == "/api/admin/violations" and m == "GET":
            return [{"id": r["id"], "courier_id": r["courier_id"], "name": r["name"], "kind": r["kind"], "label": VIOL_AR.get(r["kind"], r["kind"]), "order_id": r["order_id"], "ts": r["ts"], "text": r["text"]}
                    for r in db.q("select v.*, (select x.name from users x where x.id=v.courier_id) as name from violations v order by v.id desc limit 100")]
        if p == "/api/admin/notify" and m == "POST":
            _tx = lim(d.get("text"), 300, "الرسالة")
            if not _tx:
                bad("اكتب الرسالة")
            _to = d.get("id")
            if now() - MSGT.get("notify", 0) < 3:
                bad("استنى شوية قبل ما تبعت رسالة تانية")
            MSGT["notify"] = now()
            if str(_to) == "all":
                _ids = [x["id"] for x in db.q("select id from users where role='courier' and active=1")]
            else:
                _c = db.one("select id from users where id=? and role='courier' and active=1", (int(_to or 0),))
                if not _c:
                    bad("الطيار مش موجود")
                _ids = [_c["id"]]
            for _i in _ids:
                cnote(_i, _tx, "admin")
            return {"ok": True, "n": len(_ids)}
        # ==== COMMISSION BLOCK: admin settlement endpoints ====
        if p == "/api/admin/settle_view" and m == "GET":
            _rs = []
            _ro, _rp = rest_bulk()
            for x in db.q("select r.id, r.name, r.commission_pct from restaurants r order by r.name"):
                t = _ro.get(x["id"]) or {}
                _pp = _rp.get(x["id"]) or {}
                _pt, _pf = round(_pp.get("pt") or 0, 2), round(_pp.get("pf") or 0, 2)
                _cd = round((t.get("cc") or 0) - _pf, 2)          # commission the restaurant owes us on cash orders
                _to = round((t.get("tn") or 0) - _pt, 2)          # food we owe the restaurant on transfer orders
                _net = round(_to - _cd, 2)
                _rs.append({"id": x["id"], "name": x["name"], "pct": x.get("commission_pct") or 0, "n": t.get("n") or 0,
                            "food": round(t.get("b") or 0, 2), "commission": round(t.get("c") or 0, 2),
                            "cash_due": _cd, "tr_owed": _to, "paid_to": _pt, "paid_from": _pf,
                            "owed": _to, "paid": _pt, "remaining": _net})
            _cs = []
            _db = debt_bulk()
            for c in db.q("select id,name from users where role='courier' and active=1 order by name"):
                v = _db.get(c["id"]) or debt_zero()
                _cs.append({"id": c["id"], "name": c["name"], "cash": v["cash"], "fees": v["fees"], "comm": v.get("comm") or 0, "svc": v.get("svc") or 0, "n": v["n"], "hand": round(v["debt"] - v["credit"], 2)})
            _rl = [{"id": x["id"], "name": x["name"], "amount": x["amount"], "ts": x["ts"], "note": x["note"], "dir": x.get("dir") or "to_rest"} for x in db.q("select p.id, p.amount, p.ts, p.note, coalesce(p.dir,'to_rest') as dir, (select r.name from restaurants r where r.id=p.rid) as name from rpay p order by p.id desc limit 30")]
            _inc = db.one("select coalesce(sum(commission_amt),0) as c, coalesce(sum(delv_comm_amt),0) as d, coalesce(sum(svc_amt),0) as s, coalesce(sum(case when discount_by='owner' then discount else 0 end),0) as o from orders where status='delivered'") or {}
            return {"restaurants": _rs, "couriers": _cs, "rpays": _rl, "svc_pct": pct_setting("svc_pct"), "delv_pct": pct_setting("delv_comm_pct"), "limit": DEBT_LIMIT,
                    "income": {"commission": round(float(_inc.get("c") or 0), 2), "delv_comm": round(float(_inc.get("d") or 0), 2), "svc": round(float(_inc.get("s") or 0), 2), "disc_owner": round(float(_inc.get("o") or 0), 2)},
                    "income_today": income_obj(day_start())}
        if p == "/api/admin/set_area" and m == "POST":
            _a = str(d.get("area") or "").strip()
            _id = int(d.get("id", 0) or 0)
            if _a not in AREAS:
                bad("المنطقة مش معروفة")
            _uu = db.one("select id,role from users where id=?", (_id,))
            if not _uu or _uu["role"] not in ("courier", "restaurant"):
                bad("الحساب مش موجود")
            if _uu["role"] == "courier":
                db.q("update users set area=? where id=?", (_a, _id))
            else:
                db.q("update restaurants set area=? where owner_id=?", (_a, _id))
            db.commit()
            VER[0] = int(time.time() * 1000)
            return {"ok": True, "area": _a}
        if p == "/api/admin/food_loss" and m == "POST":
            # admin records who bears the food cost of a failed / cancelled-after-pickup order; nothing is counted until this is chosen
            _oid = int(d.get("id", 0) or 0)
            _by = str(d.get("by") or "")
            _o = db.one("select id,status,collected_at,subtotal,shop_subtotal,rest_id,courier_id,customer_id,food_loss_by from orders where id=?", (_oid,))
            if not _o:
                bad("الأوردر مش موجود", 404)
            if _by not in ("customer", "courier", "restaurant", "company"):
                bad("اختار مين هيتحمل تكلفة الأكل: العميل أو الطيار أو المطعم أو الشركة")
            if _o["status"] not in ("failed", "cancelled") or not (_o.get("collected_at") or 0) > 0:
                bad("الاختيار ده للأوردرات اللي فشلت أو اتلغت بعد استلام الأكل بس")
            _amt = float(int(float(_o.get("shop_subtotal") or _o.get("subtotal") or 0) + 0.5))
            _old = _o.get("food_loss_by") or ""
            db.q("update orders set food_loss_by=?, food_loss_amt=?, food_loss_ts=? where id=?", (_by, _amt, now(), _oid))
            db.q("insert into money_audit(ts,by_uid,by_name,action,target,tid,field,old_v,new_v,note) values(?,?,?,?,?,?,?,?,?,?)",
                 (now(), u["id"], u.get("name") or "", "food_loss", "أوردر", _oid, "food_loss_by", _old, _by + ":" + str(int(_amt)), str(d.get("note") or "")[:200]))
            db.commit()
            return {"ok": True, "by": _by, "amount": _amt}
        if p == "/api/admin/food_loss" and m == "GET":
            return {"rows": [{"id": x["id"], "status": x["status"], "by": x.get("food_loss_by") or "", "amount": x.get("food_loss_amt") or 0, "food": x.get("shop_subtotal") or x.get("subtotal") or 0} for x in db.q("select id,status,food_loss_by,food_loss_amt,shop_subtotal,subtotal from orders where status in ('failed','cancelled') and coalesce(collected_at,0)>0 order by id desc limit 200")]}
        if p == "/api/admin/rest_commission" and m == "POST":
            _pc = fnum(d.get("pct"), 0, 100, 2)
            if _pc is None:
                bad("اكتب نسبة من 0 لـ 100")
            if not db.one("select id from restaurants where id=?", (int(d.get("id", 0) or 0),)):
                bad("المطعم مش موجود")
            _rid = int(d.get("id", 0) or 0)
            db.q("update restaurants set commission_pct=? where id=?", (_pc, _rid))
            # MM: the listed price follows the new rate — every item keeps its shop price and the app price is recalculated on top
            _chg = 0
            backfill_shop_price()
            for _it in db.q("select id, shop_price as sp from items where rest_id=?", (_rid,)):
                _sp = round(float(_it["sp"] or 0), 2)
                db.q("update items set price=? where id=?", (listed_price(_sp, _pc), _it["id"]))
                _chg += 1
            db.commit()
            VER[0] = int(time.time() * 1000)
            return {"ok": True, "repriced": _chg}
        if p == "/api/admin/money" and m == "GET":
            return {"delv_fee": fee_setting("delv_fee"), "svc_pct": pct_setting("svc_pct"), "rest_comm_pct": pct_setting("rest_comm_pct"), "delv_comm_pct": pct_setting("delv_comm_pct"), "big_order_limit": (fnum(setting("big_order_limit"), 1, 10000000) if setting("big_order_limit") not in (None, "") else 1000), "min_order": (fnum(setting("min_order"), 0, 100000) if setting("min_order") not in (None, "") else 100), "orders_paused": 1 if (fnum(setting("orders_paused"), 0, 1) or 0) >= 1 else 0}
        if p == "/api/admin/money" and m == "POST":
            _k = str(d.get("key") or "")
            if _k not in ("delv_fee", "svc_pct", "rest_comm_pct", "delv_comm_pct", "big_order_limit", "min_order", "orders_paused"):
                bad("نوع غير معروف")
            _mx = 1000 if _k == "delv_fee" else (10000000 if _k == "big_order_limit" else (100000 if _k == "min_order" else (1 if _k == "orders_paused" else 100)))
            _v = fnum(d.get("value"), 1 if _k == "big_order_limit" else 0, _mx, 2)
            if _v is None:
                bad("اكتب رقم من 0 لـ %d" % _mx)
            _v = round(float(_v), 2)
            set_setting(_k, _v)
            if _k == "rest_comm_pct":
                # one global restaurant %: every restaurant follows it and the listed prices are recalculated on the shop price
                db.q("update restaurants set commission_pct=?", (_v,))
                backfill_shop_price()
                for _it in db.q("select id, shop_price as sp from items"):
                    _sp = round(float(_it["sp"] or 0), 2)
                    db.q("update items set price=? where id=?", (listed_price(_sp, _v), _it["id"]))
            db.commit()
            VER[0] = int(time.time() * 1000)
            return {"ok": True, "key": _k, "value": _v}
        if p == "/api/admin/fee_pct" and m == "POST":
            _k = str(d.get("kind") or "")
            if _k not in ("svc", "delv"):
                bad("نوع غير معروف")
            _p = fnum(d.get("pct"), 0, 100)
            if _p is None:
                bad("اكتب نسبة من 0 لـ 100")
            set_setting("svc_pct" if _k == "svc" else "delv_comm_pct", round(_p, 2))
            db.commit()
            VER[0] = int(time.time() * 1000)
            return {"ok": True, "pct": round(_p, 2)}
        if p == "/api/admin/refunds" and m == "GET":
            # fix6: money the customer sent by transfer on an order that did not happen. open = not marked yet; done = marked in the last 7 days
            _rows = db.q("select id,name,phone,total,pay_method,pay_ref,status,reject_reason,fail_reason,created,paid_at,refunded_at from orders where coalesce(pay_method,'cash')<>'cash' and not (pay_method='wallet' and status in ('cancelled','rejected')) and status in ('cancelled','rejected','failed') and (coalesce(refunded_at,0)=0 or refunded_at>?) order by id desc limit 200", (now() - 7 * 86400,))
            return [{"id": x["id"], "name": x.get("name") or "", "phone": x.get("phone") or "", "total": x.get("total") or 0, "pm": x.get("pay_method") or "", "ref": x.get("pay_ref") or "", "status": x["status"],
                     "why": x.get("reject_reason") or x.get("fail_reason") or "", "created": x.get("created") or 0, "paid": 1 if (x.get("paid_at") or 0) > 0 else 0, "done": x.get("refunded_at") or 0} for x in _rows]
        if p == "/api/admin/refund_done" and m == "POST":
            _id = int(d.get("id", 0) or 0)
            _kind = "refund_none" if str(d.get("kind") or "") == "none" else "refund"
            _o = db.one("select id,total,pay_method,status from orders where id=?", (_id,))
            if not _o or (_o.get("pay_method") or "cash") == "cash" or _o["status"] not in ("cancelled", "rejected", "failed"):
                bad("الأوردر ده مش من المستردات")
            db.q("update orders set refunded_at=? where id=? and coalesce(refunded_at,0)=0", (now(), _id))
            if db.last_count != 1:
                bad("اتسجل قبل كده", 409)
            db.q("insert into money_audit(ts,by_uid,by_name,action,target,tid,field,old_v,new_v,note) values(?,?,?,?,?,?,?,?,?,?)",
                 (now(), u["id"], u.get("name") or "", _kind, "أوردر", _id, "refunded_at", "0", str(round(float(_o.get("total") or 0), 2)), ("ما اتدفعش، مفيش حاجة تترد" if _kind == "refund_none" else "اتردت الفلوس للعميل")))
            VER[0] = int(time.time() * 1000)
            return {"ok": True}
        if p == "/api/admin/rest_settle" and m == "POST":
            _rid = int(d.get("id", 0) or 0)
            if not db.one("select id from restaurants where id=?", (_rid,)):
                bad("المطعم مش موجود")
            _b = rest_balance(_rid, 0)
            _net = round(_b["net"], 2)
            if _net == 0:
                bad("مفيش مبلغ مستحق للتسوية")
            _dir = "to_rest" if _net > 0 else "from_rest"
            db.q("insert into rpay(rid,amount,ts,note,dir) values(?,?,?,?,?)", (_rid, abs(_net), now(), "تمت التسوية (%s)" % (u.get("name") or "الإدارة"), _dir))
            db.commit()
            VER[0] = int(time.time() * 1000)
            return {"ok": True, "amount": abs(_net), "dir": _dir}
        if p == "/api/admin/courier_settle" and m == "POST":
            _u = int(d.get("id", 0) or 0)
            if not db.one("select id from users where id=? and role='courier'", (_u,)):
                bad("الطيار مش موجود")
            _d = round(debt_of(_u, True), 2)
            if _d == 0:
                bad("مفيش مبلغ للتسوية")
            db.q("insert into cpay(uid,amount,img,ts,state,done_at,note) values(?,?,?,?,?,?,?)", (_u, _d, "", now(), "confirmed", now(), "تمت التسوية"))
            if not db.one("select 1 as x from cdebt where uid=?", (_u,)):
                db.q("insert into cdebt(uid) values(?)", (_u,))
            db.q("update cdebt set locked=0, warned=0, lifted_at=? where uid=?", (now(), _u))
            cnote(_u, "تمت التسوية مع الإدارة (%s جنيه)." % abs(_d), "debt")
            db.commit()
            DEBTC.pop(_u, None)
            return {"ok": True, "amount": _d}
        # ==== END COMMISSION BLOCK ====
        if p == "/api/admin/debts" and m == "GET":
            _cs = []
            _db = debt_bulk()
            _pn = {x["u"]: x["n"] for x in db.q("select uid as u, count(*) as n from cpay where state='pending' group by uid")}
            for c in db.q("select id,name,contact from users where role='courier' and active=1 order by name"):
                v = dict(_db.get(c["id"]) or debt_zero())
                v.update({"id": c["id"], "name": c["name"], "pending": _pn.get(c["id"], 0)})
                _cs.append(v)
            _ps = [{"id": x["id"], "uid": x["uid"], "name": x["name"], "amount": x["amount"], "ts": x["ts"], "state": x["state"], "note": x["note"], "done_at": x["done_at"]}
                   for x in db.q("select p.id,p.uid,p.amount,p.ts,p.state,p.note,p.done_at,coalesce((select u.name from users u where u.id=p.uid),'حساب محذوف') as name from cpay p order by case when p.state='pending' then 0 else 1 end, p.id desc limit 60")]
            return {"couriers": _cs, "pays": _ps, "limit": int(DEBT_LIMIT), "since": debt_from(), "phone": setting("debt_phone") or "01002992233"}
        # ==== WALLET: admin ====
        if p == "/api/admin/wtopups" and m == "GET":
            _q = "select t.id,t.uid,t.amount,t.method,t.ts,t.state,t.done_at,t.note,coalesce(u2.name,'حساب محذوف') as name,coalesce(u2.contact,'') as phone from wtopup t left join users u2 on u2.id=t.uid "
            _row = lambda x: {"id": x["id"], "uid": x["uid"], "name": x["name"], "phone": x["phone"], "amount": int(round(float(x["amount"]))), "method": x["method"], "ts": x["ts"], "state": x["state"], "done_at": x["done_at"], "note": x["note"] or ""}
            _mp = {"wallet": db.one("select count(*) as n from wtopup where state='pending'")["n"],
                   "rest": db.one("select count(*) as n from rpay_req where state='pending'")["n"],
                   "courier": db.one("select count(*) as n from cpay where state='pending'")["n"]}
            return {"pending": [_row(x) for x in db.q(_q + "where t.state='pending' order by t.id")],
                    "recent": [_row(x) for x in db.q(_q + "where t.state<>'pending' order by t.id desc limit 30")],
                    "money_pending": _mp}
        if p == "/api/admin/wtopup_img" and m == "GET":
            r = db.one("select img from wtopup where id=?", (int((qs.get("id") or ["0"])[0] or 0),))
            return {"img": (r["img"] if r else "") or ""}
        if p == "/api/admin/wtopup_confirm" and m == "POST":
            r = db.one("select * from wtopup where id=? and state='pending'", (int(d.get("id", 0) or 0),))
            if not r:
                bad("طلب الشحن ده اتراجع قبل كده", 409)
            hold("cust", r["uid"])
            _a = int(round(float(r["amount"])))
            if d.get("amount") not in (None, ""):
                _x = fnum(d.get("amount"), 0, 10000000, 2)
                if _x is None or _x != int(_x) or _x < 1 or _x > WALLET_MAX_TOPUP:
                    bad("اكتب مبلغ صحيح بالجنيه")
                _a = int(_x)
            # the state flip is the idempotency lock: only the request that flips pending->confirmed may add the money
            db.q("update wtopup set state='confirmed', amount=?, done_at=?, img='' where id=? and state='pending'", (_a, now(), r["id"]))
            if db.last_count != 1:
                bad("طلب الشحن ده اتأكد قبل كده", 409)
            nb = wal_move(r["uid"], _a, "topup", "شحن رصيد (%s)" % ("فودافون كاش" if r["method"] == "vodafone" else "إنستا باي"), ref="topup:%d" % r["id"], actor=u.get("name") or "")
            db.q("insert into money_audit(ts,by_uid,by_name,action,target,tid,field,old_v,new_v,note) values(?,?,?,?,?,?,?,?,?,?)",
                 (now(), u["id"], u.get("name") or "", "wallet_topup", "محفظة عميل", r["uid"], "bal", str(nb - _a), str(nb), "تأكيد شحن #%d بمبلغ %d (المطلوب %d)" % (r["id"], _a, int(round(float(r["amount"]))))))
            return {"ok": True, "bal": nb}
        if p == "/api/admin/wtopup_reject" and m == "POST":
            r = db.one("select * from wtopup where id=? and state='pending'", (int(d.get("id", 0) or 0),))
            if not r:
                bad("طلب الشحن ده اتراجع قبل كده", 409)
            hold("cust", r["uid"])
            _n = lim(d.get("note"), 120, "الملاحظة") or "الصورة مش واضحة أو المبلغ مش واصل"
            db.q("update wtopup set state='rejected', done_at=?, note=?, img='' where id=? and state='pending'", (now(), _n, r["id"]))
            if db.last_count != 1:
                bad("طلب الشحن ده اتراجع قبل كده", 409)
            return {"ok": True}
        if p == "/api/admin/wallet_find" and m == "GET":
            _s = str((qs.get("q") or [""])[0]).strip()
            _k = phone_norm(_s)
            if len(_k) < 4 and len(_s) < 2:
                bad("اكتب رقم العميل (أو جزء منه)")
            _out = []
            for c in db.q("select id,name,contact,active from users where role='customer' and contact<>'' order by id desc"):
                if (len(_k) >= 4 and _k in phone_norm(c["contact"])) or (len(_k) < 4 and _s in (c["name"] or "")):
                    wal_sweep(c["id"])
                    _out.append({"id": c["id"], "name": c["name"], "phone": c["contact"], "blocked": 0 if c["active"] else 1, "bal": wal_bal(c["id"]), "tx": wal_txs(c["id"], 15)})
                    if len(_out) >= 8:
                        break
            return _out
        if p == "/api/admin/wallet_adjust" and m == "POST":
            _id = int(d.get("uid", 0) or 0)
            _c = db.one("select id,name from users where id=? and role='customer'", (_id,))
            if not _c:
                bad("العميل مش موجود")
            _x = fnum(d.get("amount"), 0, 10000000, 2)
            if _x is None or _x != int(_x) or _x < 1 or _x > 100000:
                bad("اكتب المبلغ بالجنيه (رقم صحيح)")
            _x = int(_x)
            _dir = "sub" if str(d.get("dir") or "") == "sub" else "add"
            _why = lim(d.get("reason"), 120, "السبب")
            if len(_why) < 3:
                bad("اكتب السبب (مطلوب)")
            _rid = re.sub(r"[^A-Za-z0-9]", "", str(d.get("rid") or ""))[:40]
            if len(_rid) < 8:
                bad("حاول تاني")
            hold("cust", _id)
            if db.one("select 1 as x from wallet_tx where ref=?", ("adj:" + _rid,)):
                return {"ok": True, "dup": True, "bal": wal_bal(_id)}
            wal_sweep(_id)
            nb = wal_move(_id, _x if _dir == "add" else -_x, "adj_add" if _dir == "add" else "adj_sub", _why, ref="adj:" + _rid, actor=u.get("name") or "", short_msg="رصيد العميل مش كفاية للخصم")
            db.q("insert into money_audit(ts,by_uid,by_name,action,target,tid,field,old_v,new_v,note) values(?,?,?,?,?,?,?,?,?,?)",
                 (now(), u["id"], u.get("name") or "", "wallet_adjust", "محفظة عميل", _id, "bal", str(nb - (_x if _dir == "add" else -_x)), str(nb), _why))
            return {"ok": True, "bal": nb}
        if p == "/api/admin/rpay_list" and m == "GET":
            _rows = [{"id": x["id"], "rid": x["rid"], "name": x["name"] or "مطعم محذوف", "amount": round(x["amount"], 2), "ts": x["ts"], "state": x["state"], "note": x["note"] or "", "done_at": x["done_at"], "method": x["method"] or ""}
                     for x in db.q("select p.id,p.rid,p.amount,p.ts,p.state,p.note,p.done_at,p.method,(select r.name from restaurants r where r.id=p.rid) as name from rpay_req p order by case when p.state='pending' then 0 else 1 end, p.id desc limit 60")]
            return {"reqs": _rows, "pending": sum(1 for x in _rows if x["state"] == "pending"), "pay": {"on": setting("pay_on"), "vf": setting("pay_vf"), "ip": setting("pay_ip"), "name": setting("pay_name")}}
        if p == "/api/admin/rpay_shot" and m == "GET":
            _x = db.one("select img from rpay_req where id=?", (int((qs.get("id") or ["0"])[0] or 0),))
            return {"img": (_x["img"] if _x else "") or ""}
        if p == "/api/admin/rpay_confirm" and m == "POST":
            _q = db.one("select * from rpay_req where id=?", (int(d.get("id", 0) or 0),))
            if not _q:
                bad("الطلب مش موجود", 404)
            hold("rest", _q["rid"])
            _q = db.one("select * from rpay_req where id=?", (_q["id"],))
            if _q["state"] != "pending":
                bad("التحويل ده اتراجع قبل كده")
            _a = fnum(d.get("amount", _q["amount"]), 1, 1000000, 2) or _q["amount"]
            if _a > _q["amount"] + 0.009:
                bad("المبلغ أكبر من اللي المطعم بلّغ بيه")
            _ow = dues_view(_q["rid"])["owe"]
            if _a > _ow + 0.009:
                bad("المطعم مفيش عليه الرصيد ده دلوقتي (الباقي عليه %s جنيه)" % _ow)
            # one atomic state change: only the first confirmation of this request moves the money
            db.q("update rpay_req set state='confirmed', amount=?, done_at=?, img='' where id=? and state='pending'", (_a, now(), _q["id"]))
            if db.last_count != 1:
                bad("التحويل ده اتراجع قبل كده")
            db.q("insert into rpay(rid,amount,ts,note,dir) values(?,?,?,?,?)", (_q["rid"], _a, now(), "تحويل من المطعم (%s) رقم %d، تم التأكيد من %s" % ("فودافون كاش" if _q["method"] == "vodafone" else "إنستا باي", _q["id"], u.get("name") or "الإدارة"), "from_rest"))
            db.commit()
            VER[0] = int(time.time() * 1000)
            return {"ok": True, "amount": _a, "owe": dues_view(_q["rid"])["owe"]}
        if p == "/api/admin/rpay_reject" and m == "POST":
            _q = db.one("select * from rpay_req where id=?", (int(d.get("id", 0) or 0),))
            if not _q:
                bad("الطلب مش موجود", 404)
            hold("rest", _q["rid"])
            _n = lim(d.get("note"), 120, "الملاحظة") or "الصورة مش واضحة أو المبلغ مش واصل"
            db.q("update rpay_req set state='rejected', done_at=?, note=?, img='' where id=? and state='pending'", (now(), _n, _q["id"]))
            if db.last_count != 1:
                bad("التحويل ده اتراجع قبل كده")
            db.commit()
            VER[0] = int(time.time() * 1000)
            return {"ok": True}
        if p == "/api/admin/pay_shot" and m == "GET":
            r = db.one("select img from cpay where id=?", (int((qs.get("id") or ["0"])[0] or 0),))
            return {"img": (r["img"] if r else "") or ""}
        if p == "/api/admin/pay_confirm" and m == "POST":
            r = db.one("select * from cpay where id=? and state='pending'", (int(d.get("id", 0) or 0),))
            if not r:
                bad("الدفعة دي اتراجعت قبل كده")
            hold("courier", r["uid"])
            _a = fnum(d.get("amount", r["amount"]), 1, 100000, 2) or r["amount"]
            db.q("update cpay set state='confirmed', amount=?, done_at=?, img='' where id=? and state='pending'", (_a, now(), r["id"]))
            _d = debt_of(r["uid"], True)
            cnote(r["uid"], "تم استلام دفعتك %s جنيه. الباقي عليك %s جنيه." % (round(_a, 2), max(round(_d, 2), 0)), "debt")
            if d.get("lift"):
                db.q("update cdebt set locked=0, lifted_at=?, warned=? where uid=?", (now(), 1 if _d >= DEBT_WARN else 0, r["uid"]))
                cnote(r["uid"], "اتفتحت عليك الأوردرات الكاش تاني.", "debt")
            db.commit()
            return {"ok": True, "debt": max(_d, 0)}
        if p == "/api/admin/pay_reject" and m == "POST":
            r = db.one("select * from cpay where id=? and state='pending'", (int(d.get("id", 0) or 0),))
            if not r:
                bad("الدفعة دي اتراجعت قبل كده")
            hold("courier", r["uid"])
            _n = lim(d.get("note"), 120, "الملاحظة") or "الصورة مش واضحة أو المبلغ مش واصل"
            db.q("update cpay set state='rejected', done_at=?, note=? where id=? and state='pending'", (now(), _n, r["id"]))
            cnote(r["uid"], "الإدارة ما قبلتش دفعتك (%s جنيه): %s" % (round(r["amount"], 2), _n), "debt")
            return {"ok": True}
        if p == "/api/admin/debt_lift" and m == "POST":
            _u = int(d.get("id", 0) or 0)
            if not db.one("select id from users where id=? and role='courier'", (_u,)):
                bad("الطيار مش موجود")
            hold("courier", _u)
            _d = debt_of(_u, True)
            if not db.one("select 1 as x from cdebt where uid=?", (_u,)):
                db.q("insert into cdebt(uid) values(?)", (_u,))
            db.q("update cdebt set locked=0, lifted_at=?, warned=? where uid=?", (now(), 1 if _d >= DEBT_WARN else 0, _u))
            cnote(_u, "اتفتحت عليك الأوردرات الكاش تاني.", "debt")
            db.commit()
            return {"ok": True}
        if p == "/api/admin/debt_reset" and m == "POST":
            _u = int(d.get("id", 0) or 0)
            if not db.one("select id from users where id=? and role='courier'", (_u,)):
                bad("الطيار مش موجود")
            hold("courier", _u)
            _d = debt_of(_u, True)
            if _d > 0:
                db.q("insert into cpay(uid,amount,img,ts,state,done_at,note) values(?,?,?,?,?,?,?)", (_u, _d, "", now(), "confirmed", now(), "تصفير من الإدارة"))
            if not db.one("select 1 as x from cdebt where uid=?", (_u,)):
                db.q("insert into cdebt(uid) values(?)", (_u,))
            db.q("update cdebt set locked=0, warned=0, lifted_at=? where uid=?", (now(), _u))
            cnote(_u, "الإدارة صفّرت حسابك. الأوردرات الكاش شغالة.", "debt")
            db.commit()
            DEBTC.pop(_u, None)
            return {"ok": True}
        if p == "/api/admin/courier_msg" and m == "POST":
            _cid = int(d.get("id", 0) or 0)
            _c = db.one("select id,name from users where id=? and role='courier' and active=1", (_cid,))
            if not _c:
                bad("الطيار مش موجود")
            _lk = "msg:%d" % _cid
            if now() - MSGT.get(_lk, 0) < 20:
                bad("استنى شوية قبل ما تبعت رسالة تانية")
            MSGT[_lk] = now()
            _tx = lim(d.get("text"), 120, "الرسالة").replace("|", " ") or "تذكير من الإدارة: افتح التطبيق وراجع أوردراتك"
            ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, "adminmsg", u, note="%d|%s" % (_cid, _tx))
            return {"ok": True}
        if p in ("/api/admin/cust_msg", "/api/admin/rest_msg") and m == "POST":
            _kind = "cmsg" if p.endswith("cust_msg") else "rmsg"
            _all = 1 if d.get("all") else 0
            _tx = lim(d.get("text"), 240, "الرسالة").replace("|", " ").strip()
            if not _tx:
                bad("اكتب نص الرسالة")
            if _all:
                _tgt, _nm = "all", ("كل العملاء" if _kind == "cmsg" else "كل المطاعم")
                _np = db.one("select count(*) as n from device_tokens t join users u2 on u2.id=t.user_id where u2.active=1 and u2.role=?", ("customer" if _kind == "cmsg" else "restaurant",))["n"]
            else:
                _cid = int(d.get("id", 0) or 0)
                if _kind == "cmsg":
                    _c = db.one("select id, coalesce(nullif(contact,''), phone) as nm from users where id=? and role='customer' and active=1", (_cid,))
                else:
                    _c = db.one("select u2.id as id, r.name as nm from users u2 join restaurants r on r.owner_id=u2.id where u2.id=? and u2.role='restaurant' and u2.active=1", (_cid,))
                if not _c:
                    bad("المستلم مش موجود")
                _tgt, _nm = str(_c["id"]), str(_c["nm"] or "")
                _np = db.one("select count(*) as n from device_tokens where user_id=?", (_c["id"],))["n"]
            _lk = "amsg:%s:%s" % (_kind, _tgt)
            if now() - MSGT.get(_lk, 0) < 20:
                bad("استنى شوية قبل الرسالة التانية")
            MSGT[_lk] = now()
            ev({"id": 0, "status": "", "customer_id": 0, "rest_id": 0}, _kind, u, note="%s|%s" % (_tgt, _tx))
            db.insert("insert into admin_msgs(ts,kind,target,text,pushed) values(?,?,?,?,?)", (now(), _kind, _nm, _tx, _np))
            return {"ok": True, "pushed": _np}
        if p == "/api/admin/notifications" and m == "GET":
            try:
                _sn = max(0, int((qs.get("since") or ["0"])[0]))
            except Exception:
                _sn = 0
            _it = []
            for v in db.q("select v.id, v.ts, v.kind, v.text, v.order_id, u2.name as cname from violations v left join users u2 on u2.id=v.courier_id where v.ts>? order by v.ts desc limit 30", (_sn,)):
                _it.append({"ts": v["ts"], "kind": "viol", "tab": "cis", "text": "⚠️ مخالفة (%s): %s%s" % (v["cname"] or "طيار", v["text"] or v["kind"], " — أوردر #%d" % v["order_id"] if v["order_id"] else "")})
            for ci in db.q("select c.*, u2.name as cname from courier_issues c left join users u2 on u2.id=c.courier_id where c.created>? order by c.created desc limit 30", (_sn,)):
                _it.append({"ts": ci["created"], "kind": "issue", "tab": "cis", "text": "🚨 مشكلة طيار (%s): %s%s%s" % (ci["cname"] or "طيار", ci["kind"], " — أوردر #%d" % ci["order_id"] if ci["order_id"] else "", " (اتحلت)" if ci["resolved_at"] else "")})
            for e2 in db.q("select id, ts, kind, actor_name, note, order_id from order_events where kind in ('cancelled','rejected','failed','payreq') and ts>? order by ts desc limit 40", (_sn,)):
                _lab = {"cancelled": "❌ أوردر اتلغى", "rejected": "🚫 أوردر مرفوض", "failed": "⛔ أوردر فشل", "payreq": "💰 إيصال تحويل جديد"}[e2["kind"]]
                _t2 = "%s #%d — %s" % (_lab, e2["order_id"], e2["actor_name"] or "")
                if e2["note"]:
                    _t2 += ": " + str(e2["note"])[:80]
                _it.append({"ts": e2["ts"], "kind": e2["kind"], "tab": "orders", "text": _t2})
            for cd in db.q("select c.uid, c.locked_at, u2.name from cdebt c join users u2 on u2.id=c.uid where c.locked=1 and c.locked_at>? order by c.locked_at desc limit 20", (_sn,)):
                _it.append({"ts": cd["locked_at"], "kind": "lock", "tab": "cour", "text": "🔒 قفل حساب طيار (%s) بسبب المديونية" % cd["name"]})
            for ft in db.q("select f.ts, f.kind, f.dist, u2.name from face_try f left join users u2 on u2.id=f.uid where f.ok=0 and f.ts>? order by f.ts desc limit 20", (_sn,)):
                _it.append({"ts": ft["ts"], "kind": "face", "tab": "face", "text": "🧑‍✈️ محاولة وجه فاشلة (%s)%s" % (ft["name"] or "مجهول", " — %s" % ft["kind"] if ft["kind"] else "")})
            for cp in db.q("select c.ts, c.amount, u2.name from cpay c join users u2 on u2.id=c.uid where c.state='pending' and c.ts>? order by c.ts desc limit 20", (_sn,)):
                _it.append({"ts": cp["ts"], "kind": "cpay", "tab": "pay", "text": "💳 إيصال تسديد من طيار (%s): %s جنيه مستني مراجعة" % (cp["name"], ("%g" % float(cp["amount"] or 0)))})
            for wt in db.q("select t.ts, t.amount, u2.name from wtopup t join users u2 on u2.id=t.uid where t.state='pending' and t.ts>? order by t.ts desc limit 20", (_sn,)):
                _it.append({"ts": wt["ts"], "kind": "wtopup", "tab": "wal", "text": "👛 طلب شحن محفظة من عميل (%s): %d جنيه مستني مراجعة" % (wt["name"], int(round(float(wt["amount"]))))})
            for rp in db.q("select q.ts, q.amount, (select r.name from restaurants r where r.id=q.rid) as name from rpay_req q where q.state='pending' and q.ts>? order by q.ts desc limit 20", (_sn,)):
                _it.append({"ts": rp["ts"], "kind": "rpay", "tab": "pay", "text": "💳 تحويل من مطعم (%s): %s جنيه مستني مراجعة" % (rp["name"] or "مطعم", ("%g" % float(rp["amount"] or 0)))})
            for ma in db.q("select ts, by_name, action, target, field, old_v, new_v from money_audit where ts>? order by ts desc limit 20", (_sn,)):
                _it.append({"ts": ma["ts"], "kind": "money", "tab": "pay", "text": "✏️ تعديل يدوي من %s: %s%s" % (ma["by_name"] or "الإدارة", (str(ma["target"] or "") + " ").strip() or str(ma["action"] or ""), (" (%s: من %s إلى %s)" % (ma["field"], ma["old_v"], ma["new_v"])) if ma["field"] else "")})
            _it.sort(key=lambda x: -x["ts"])
            _it = _it[:50]
            _mx = max([x["ts"] for x in _it] + [_sn])
            _log = [{"ts": r["ts"], "kind": r["kind"], "target": r["target"], "text": r["text"], "pushed": r["pushed"]} for r in db.q("select * from admin_msgs order by id desc limit 30")]
            return {"items": _it, "max": _mx, "log": _log}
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
            _ca = (db.one("select area from users where id=?", (_cid,)) or {}).get("area") or DEF_AREA
            if _ca != order_area(_o):
                bad("الطيار ده في منطقة %s والأوردر في منطقة %s. التحويل لنفس المنطقة بس" % (_ca, order_area(_o)))
            hold("courier", _cid)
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
                ev(_o, "released", u, note="تحويل من الإدارة لطيار تاني")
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
                    r["today"]["cash"] = round(r["today"]["cash"] + ((o["total"] or 0) if (o.get("pay_method") or "cash") == "cash" else 0), 2)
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
                _dn = db.one("select count(*) as n, max(delivered_at) as last, sum(case when coalesce(pay_method,'cash')='cash' then total else 0 end) as cash from orders where courier_id=? and status='delivered' and delivered_at>=?", (c["id"], day_start()))
                _hand = (db.one("select sum(case when coalesce(pay_method,'cash')='cash' then total else 0 end) as s from orders where courier_id=? and status='picked' and collected_at>0", (c["id"],)) or {}).get("s") or 0
                _tt = [x["d"] for x in db.q("select (delivered_at-collected_at) as d from orders where courier_id=? and status='delivered' and delivered_at>=? and collected_at>0 and delivered_at>collected_at", (c["id"], day_start()))]
                _an = STILL.get(c["id"])
                _sf = (_t - _an[2]) if (_an and c["seen"] and c["seen"] >= _t - FRESH_S) else 0
                _cs = max([j["since"] for j in _jobs if j["stage"] == "to_cust"] or [0])
                if _sf and _cs: _sf = min(_sf, max(0, _t - _cs))
                out.append({"viol": viol_stats(c["id"]), "score": courier_score(c["id"]), "cash_today": round((_dn or {}).get("cash") or 0, 2), "cash_hand": round(_hand, 2), "avg_min": (round(sum(_tt) / len(_tt) / 60, 1) if _tt else None),
                            "still_for": _sf, "still_alert": bool(_sf >= STILL_S and any(j["stage"] == "to_cust" for j in _jobs)), "jobs": _jobs, "delivered_today": (_dn or {}).get("n") or 0, "last_done": (_dn or {}).get("last") or 0, "id": c["id"], "name": c["name"], "phone": c["contact"] or "", "lat": c["lat"], "lng": c["lng"], "fix_at": c["ts"], "seen": c["seen"],
                            "online": bool(c["seen"] and c["seen"] >= now() - FRESH_S), "debt": debt_of(c["id"]), "debt_locked": debt_locked(c["id"]), "orders": act.get(c["id"], 0), "shift": sh,
                            "in_shift": in_shift(c["id"]), "duty": bool(is_on_duty(c["id"])), "duty_since": duty_since(c["id"]), "duty_end": duty_end(c["id"]), "outside": bool(is_on_duty(c["id"]) and courier_shift(c["id"]) != cur_shift()), "shift_label": SHIFTS[sh] if sh is not None else ""})
            return {"now": now(), "cur_shift": def_label(cur_def()), "couriers": out}
        if p == "/api/admin/shift_defs" and m == "GET":
            return shift_defs(False)
        if p == "/api/admin/shift_def_save" and m == "POST":
            _id = int(d.get("id", 0) or 0)
            _a = int(d.get("start_h", -1) or -1)
            _b = int(d.get("end_h", -1) or -1)
            if not (0 <= _a <= 23 and 0 <= _b <= 24) or _a == (_b % 24):
                bad("ميعاد النوبة مش صحيح")
            _lb = lim(d.get("label"), 40, "الاسم")
            if _id:
                db.q("update shift_defs set start_h=?, end_h=?, label=?, updated=? where id=?", (_a, _b, _lb, now(), _id))
            else:
                _id = db.insert("insert into shift_defs(start_h,end_h,label,active,updated) values(?,?,?,1,?)", (_a, _b, _lb, now()))
            VER[0] = int(time.time() * 1000)
            return {"ok": True, "id": _id}
        if p == "/api/admin/shift_def_toggle" and m == "POST":
            db.q("update shift_defs set active=1-active, updated=? where id=?", (now(), int(d.get("id", 0) or 0)))
            return {"ok": True}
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
        if p == "/api/admin/test_courier" and m == "POST":
            # TEST copy only (host contains "loadtest"): synthetic courier with an open shift, no face check
            if "loadtest" not in (getattr(TL, "host", "") or ""):
                bad("غير موجود", 404)
            _n = db.one("select count(*) as n from users where role='courier' and name like 'كورير تجربة%'")["n"] + 1
            _code = new_code()
            mk("courier", _code, "كورير تجربة %d" % _n, "0100000%04d" % (7000 + _n))
            _cu = db.one("select id from users where phone=? and role='courier'", (_code,))
            _t = now()
            db.q("delete from duty where uid=?", (_cu["id"],))
            db.q("insert into duty(uid,on_at,off_at,off_by,end_at,face_ok_at) values(?,?,?,?,?,?)", (_cu["id"], _t, 0, "", _t + SHIFT_LEN_S, _t))
            VER[0] = int(time.time() * 1000)
            return {"code": _code, "phone": "0100000%04d" % (7000 + _n), "name": "كورير تجربة %d" % _n, "shift_until": _t + SHIFT_LEN_S}
        if p == "/api/admin/courier/duty_force" and m == "POST":
            # admin exit: start this courier's shift without a face check (broken camera / no network). Logged in face_try as kind 'admin_open'.
            _cid = int(d.get("uid") or 0)
            if not db.one("select id from users where id=? and role='courier' and active=1", (_cid,)):
                bad("الطيار مش موجود")
            _t = now()
            _e = duty_end_for_start(_cid, _t)
            if duty_row(_cid):
                db.q("update duty set on_at=?, off_at=0, off_by='', end_at=?, al30=0, al15=0 where uid=?", (_t, _e, _cid))
            else:
                db.q("insert into duty(uid,on_at,off_at,off_by,end_at) values(?,?,?,?,?)", (_cid, _t, 0, "", _e))
            face_log(_cid, 0, 0, "admin_open", "admin", 0, 0, 0, "admin_started_without_face")
            VER[0] = int(time.time() * 1000)
            return {"ok": True, "duty": bool(is_on_duty(_cid)), "duty_end": duty_end(_cid)}
        if p == "/api/admin/courier/duty_open" and m == "POST":
            _cid = int(d.get("uid") or 0)
            if not db.one("select id from users where id=? and role='courier'", (_cid,)):
                bad("الطيار مش موجود")
            db.q("update duty set off_by='open' where uid=? and off_by='admin'", (_cid,))
            VER[0] = int(time.time() * 1000)
            return {"ok": True}
        if p == "/api/admin/users" and m == "GET":
            _rows = db.q("select u.id,u.phone as code,u.name,u.role,u.active,u.contact as cphone,u.area as uarea,r.area as rarea,r.id as rid,r.fee,r.featured,r.promo,r.cat,r.lat,r.lng,r.show_fee,r.commission_pct,r.is_open,r.hours_from,r.hours_to,r.hours_24,r.hours_set,(select count(*) from rest_photos p where p.rest_id=r.id) as hasp,(select seen from courier_loc cl where cl.uid=u.id) as seen from users u left join restaurants r on r.owner_id=u.id where u.role in ('restaurant','courier') order by u.id desc")
            for _r in _rows:
                if _r["role"] == "restaurant":
                    _m = rest_missing(_r)
                    _r["missing"] = _m
                    _r["missing_txt"] = "" if not _m else ("لوكيشن" if _m == ["loc"] else "مواعيد العمل" if _m == ["hours"] else "لوكيشن ومواعيد العمل")
                if _r["role"] == "courier":
                    _sh = courier_shift(_r["id"])
                    _r["shift"] = _sh
                    _r["shift_label"] = def_label(pick_def(_r["id"], today_str()))
                    _r["missed"] = bool(db.one("select 1 as x from courier_issues where kind='missed_shift' and courier_id=? and resolved_at=0", (_r["id"],)))
            return _rows
        if p == "/api/admin/customers" and m == "GET":
            _by = {}
            for _r in db.q("select u.id,u.name,u.contact as phone,u.created,u.pin,u.active,(select count(*) from orders o where o.customer_id=u.id) as n from users u where u.role='customer' and u.contact<>'' order by u.id"):
                _k = phone_norm(_r["phone"])
                if len(_k) < 6:
                    continue
                _c = _by.get(_k)
                if not _c:
                    _by[_k] = {"name": _r["name"], "phone": _r["phone"], "since": _r["created"], "orders": _r["n"], "ids": [_r["id"]], "pin": 1 if (_r["pin"] or "") else 0, "blocked": 0 if _r["active"] else 1}
                else:
                    _c["name"] = _r["name"]
                    _c["orders"] += _r["n"]
                    _c["ids"].append(_r["id"])
                    _c["blocked"] = max(_c.get("blocked", 0), 0 if _r["active"] else 1)
                    _c["pin"] = max(_c["pin"], 1 if (_r["pin"] or "") else 0)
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
            # permanent delete of a restaurant/courier/customer account, in two modes; the delete password (settings) is checked here, not the admin login
            tn = time.time()
            fk = "del:%d" % u["id"]
            fl = [x for x in FAILS.get(fk, []) if tn - x < LOCK_WIN]
            if len(fl) >= LOCK_N and tn - fl[-1] < LOCK_S:
                FAILS[fk] = fl
                bad("محاولات كثيرة غير صحيحة. برجاء المحاولة بعد %d دقائق" % max(1, int((LOCK_S - (tn - fl[-1])) // 60) + 1), 429)
            _pw = str(d.get("pw") or d.get("password") or "").strip()
            if not _pw or not setting("delpw_salt") or h(_pw, setting("delpw_salt")) != setting("delpw_hash"):
                fl.append(tn)
                FAILS[fk] = fl[-LOCK_N:]
                bad("الباسوورد غلط", 403)
            FAILS.pop(fk, None)
            mode = "radical" if (str(d.get("mode") or "") == "radical" or d.get("orders")) else "normal"
            tid = int(d.get("id", 0) or 0)
            tu = db.one("select id,role,name from users where id=? and role in ('restaurant','courier','customer')", (tid,))
            if not tu:
                if d.get("cleanup_deleted_courier") is True:
                    return purge_courier_private(tid)
                bad("الحساب غير موجود", 404)
            OPEN = "('pay','new','accepted','ready','picked')"
            if tu["role"] == "courier":
                if mode == "radical":
                    return purge_courier_radical(tid)
                return purge_courier_private(tid)
            if tu["role"] == "customer":
                return purge_customer(tid, mode)
            rr = db.one("select id from restaurants where owner_id=?", (tid,))
            rid = rr["id"] if rr else 0
            if rid and db.one("select 1 as x from orders where rest_id=? and status in " + OPEN, (rid,)):
                bad("في أوردرات شغالة على المطعم ده. استنى لما تخلص أو اقفلها الأول", 409)
            if rid:
                if mode == "radical":
                    for o in db.q("select id from orders where rest_id=?", (rid,)):
                        for t in ("order_events", "order_offers", "courier_issues"):
                            db.q("delete from %s where order_id=?" % t, (o["id"],))
                    db.q("delete from orders where rest_id=?", (rid,))
                    db.q("delete from rest_photos where rest_id=?", (rid,))
                    db.q("delete from restaurants where id=?", (rid,))
                else:
                    # normal: orders and money stay; the restaurant is renamed to the deleted-account label and closed, its menu and photos go
                    db.q("delete from rest_photos where rest_id=?", (rid,))
                    db.q("update restaurants set name=?, is_open=0, fee=0, promo='', featured=0, hours_from='', hours_to='', hours_24=0 where id=?", (DELETED_COURIER, rid))
                    db.q("update order_events set actor_name=? where actor_uid=? and actor_role='restaurant'", (DELETED_COURIER, tid))
                db.q("delete from photos where item_id in (select id from items where rest_id=?)", (rid,))
                db.q("delete from photos_s where item_id in (select id from items where rest_id=?)", (rid,))
                db.q("delete from items where rest_id=?", (rid,))
            db.q("delete from users where id=? and role='restaurant'", (tid,))
            TOKC.clear()
            TOKU.clear()
            return {"ok": True}
        if p == "/api/admin/loc_parse" and m == "POST":
            _la, _ln = parse_loc(d.get("text"))
            return {"lat": _la, "lng": _ln}
        if p == "/api/admin/restaurant_set" and m == "POST":
            db.q("update restaurants set featured=? where id=?", (1 if d.get("featured") else 0, int(d.get("id", 0) or 0)))
            if cat_ok(d.get("cat")):
                db.q("update restaurants set cat=? where id=?", (d["cat"], int(d.get("id", 0) or 0)))
            if "hours_from" in d or "hours_to" in d or "hours_24" in d:
                _id = int(d.get("id", 0) or 0)
                _a = str(d.get("hours_from") or "").strip()
                _b = str(d.get("hours_to") or "").strip()
                _h = 1 if str(d.get("hours_24") or "") in ("1", "true", "True") else 0
                if _h:
                    db.q("update restaurants set hours_from='', hours_to='', hours_24=1, hours_set=1 where id=?", (_id,))
                elif _a or _b:
                    if not (HHMM.match(_a) and HHMM.match(_b)):
                        bad("اكتب المواعيد بالشكل 09:00")
                    if _a == _b:
                        bad("ميعاد الفتح والقفل زي بعض. لو مفتوح طول اليوم اختار مفتوح طول الوقت")
                    db.q("update restaurants set hours_from=?, hours_to=?, hours_24=0, hours_set=1 where id=?", (_a, _b, _id))
                else:
                    db.q("update restaurants set hours_from='', hours_to='', hours_24=0, hours_set=0 where id=?", (_id,))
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
                    if k == "pay_link" and str(d[k]).strip() and not str(d[k]).strip().lower().startswith("https://"):
                        bad("الرابط لازم يبدأ بـ https://")
                    _v = str(d[k]).strip()[:mx]
                    if k == "pay_link" and _v and not _v.lower().startswith("https://"):
                        bad("الرابط لازم يبدأ بـ https://")
                    db.q("update settings set v=? where k=?", (_v, k))
                    setc_clear()
            return {"ok": True}
        if p == "/api/admin/sections" and m == "GET":
            return db.q("select s.id, s.name, s.hidden, s.pv, (select count(*) from restaurants r where r.cat = 's' || cast(s.id as text)) as shops from sections s order by s.sort, s.id")
        if p == "/api/admin/section_add" and m == "POST":
            nm = re.sub(r"[\x00-\x1f\x7f<>]", " ", lim(d.get("name"), 30, "الاسم"))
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
            code = re.sub(r"[^A-Z0-9\u0600-\u06FF]", "", lim(d.get("code"), 30, "الكود").upper())[:30]
            amt = fnum(d.get("amount"), 1, 10000)
            by = d.get("borne_by")
            mu = int(d.get("max_uses", 0) or 0)
            if not code or amt is None or by not in ("owner", "restaurant") or mu < 0:
                bad("بيانات الكود ناقصة")
            if db.one("select 1 as x from discounts where code=?", (code,)):
                bad("الكود موجود قبل كده")
            db.q("insert into discounts(code,amount,borne_by,max_uses,created) values(?,?,?,?,?)", (code, amt, by, mu, now()))
            if amt > DISC_ABSURD:
                return {"ok": True, "warn": "خد بالك: قيمة الكود %g كبيرة (أكتر من %g). الخصم عمره ما يعدي قيمة الأوردر، والإجمالي عمره ما ينزل عن سعر التوصيل." % (amt, DISC_ABSURD)}
            return {"ok": True}
        if p == "/api/admin/discount_toggle" and m == "POST":
            db.q("update discounts set active=1-active where id=?", (int(d.get("id", 0) or 0),))
            return {"ok": True}
        if p == "/api/admin/report" and m == "GET":
            def win(since):
                return db.q("select * from orders where status='delivered' and delivered_at>=?", (since,))
            td, wk, al = win(day_start()), win(day_start(6)), win(0)
            mo = win(day_start(29))
            today_orders = db.q("select status from orders where created>=?", (day_start(),))
            bystatus = {}
            for o in today_orders:
                bystatus[o["status"]] = bystatus.get(o["status"], 0) + 1
            per_r = []
            for r in db.q("select id,name from restaurants"):
                rs = [o for o in td if o["rest_id"] == r["id"]]
                per_r.append({"name": r["name"], "delivered": len(rs), "subtotal": round(sum(o["subtotal"] for o in rs), 2)})
            per_c = []
            for c in db.q("select id,name from users where role='courier' union all select distinct o.courier_id as id,'حساب محذوف' as name from orders o where o.courier_id is not null and not exists(select 1 from users u where u.id=o.courier_id)"):
                cs = [o for o in td if o["courier_id"] == c["id"]]
                fl = db.one("select count(*) as n from orders where courier_id=? and status='failed' and picked_at>=?", (c["id"], day_start()))["n"]
                per_c.append({"name": c["name"], "delivered": len(cs), "failed": fl, "cash": round(sum(o["total"] for o in cs if (o.get("pay_method") or "cash") == "cash"), 2)})
            return {"today": sum_orders(td), "week": sum_orders(wk), "month": sum_orders(mo), "all": sum_orders(al), "status_today": bystatus, "restaurants": per_r, "couriers": per_c}
        if p == "/api/admin/backup_link" and m == "GET":
            t = secrets.token_hex(16)
            BACKUP_TOKENS[t] = time.time() + 120
            return {"url": "/api/backup/" + t}
        if p == "/api/admin/pin_reset" and m == "POST":
            _cu = db.one("select id,name from users where id=? and role='customer'", (int(d.get("id", 0) or 0),))
            if not _cu:
                bad("العميل مش موجود")
            _np = "%04d" % secrets.randbelow(10000)
            pin_set(_cu["id"], _np)
            revoke_others(_cu["id"], None)
            db.q("insert into money_audit(ts,by_uid,by_name,action,target,tid,field,old_v,new_v,note) values(?,?,?,?,?,?,?,?,?,?)",
                 (now(), u["id"], u["name"], "pin_reset", "customer", _cu["id"], "pin", "", "reset", "إعادة تعيين رمز دخول العميل"))
            return {"ok": True, "pin": _np, "name": _cu["name"]}
        if p == "/api/admin/export_full" and m == "POST":
            # private full export WITH logins: same delete-password gate as the destructive admin actions
            _pw = str(d.get("pw") or "")[:40]
            _sl = setting("delpw_salt")
            _tn = time.time()
            _fk = "delpw:%d" % u["id"]
            _fl = [x for x in FAILS.get(_fk, []) if _tn - x < LOCK_WIN]
            if len(_fl) >= LOCK_N and _tn - _fl[-1] < LOCK_S:
                FAILS[_fk] = _fl
                bad("محاولات كثيرة غير صحيحة. برجاء المحاولة بعد شوية", 429)
            if not _sl or not _pw or not secrets.compare_digest(h(_pw, _sl), str(setting("delpw_hash"))):
                _fl.append(_tn)
                FAILS[_fk] = _fl[-LOCK_N:]
                bad("الباسوورد غلط", 403)
            FAILS.pop(_fk, None)
            return ("BACKUP", True)
    bad("غير موجود", 404)


BACKUP_TABLES = ("users", "restaurants", "items", "orders", "discounts", "settings", "photos", "rest_photos", "ads", "sections",
                 "cpay", "rpay", "rpay_req", "wallets", "wallet_tx", "wtopup", "cdebt", "money_audit", "order_events", "shifts", "duty", "violations", "courier_issues", "order_offers", "face", "cnotes")
FULL_TABLES = BACKUP_TABLES + ("face_set", "shift_defs", "device_tokens", "courier_loc", "rem_sent", "admin_msgs", "sess")


def backup_data(full=False):
    out = {"exported_at": now(), "full": 1 if full else 0}
    for t in (FULL_TABLES if full else BACKUP_TABLES):
        rows = db.q("select * from " + t)
        if t == "users" and not full:
            for r in rows:
                r.pop("token", None)
                r.pop("pw", None)
                r.pop("salt", None)
                r.pop("pin", None)
                r.pop("pin_salt", None)
                if r.get("role") != "customer":
                    r.pop("phone", None)  # for staff the phone column IS the login code
        if t == "settings":
            rows = [r for r in rows if not str(r.get("k", "")).startswith("delpw_")]
        out[t] = rows
    return out


SEC_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob:; "
           "style-src 'self' 'unsafe-inline' https:; img-src 'self' data: blob: https:; font-src 'self' data: https:; "
           "connect-src 'self' https: wss:; worker-src 'self' blob:; media-src 'self' data:; manifest-src 'self'; "
           "frame-ancestors 'none'; base-uri 'self'")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Strict-Transport-Security", "max-age=15552000")
        self.send_header("Content-Security-Policy", SEC_CSP)
        BaseHTTPRequestHandler.end_headers(self)

    def send_json(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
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
            if REPLACED.get(self.headers.get("X-Token", ""), 0) > time.time() - 7 * 86400:
                return self.send_json(401, {"error": "حسابك اتفتح من جهاز تاني، سجّل الدخول تاني"})
            return self.send_json(401, {"error": "سجّل دخول"})
        try:
            since = int((qs.get("since") or ["-1"])[0])
            wait = max(0, min(25, int((qs.get("wait") or ["0"])[0])))
        except Exception:
            return self.send_json(400, {"error": "بيانات غير صحيحة، جرّب تاني"})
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
                    r = None
                    if "1" in parse_qs(u.query).get("s", []):
                        r = db.one("select data from photos_s where item_id=?", (int(mm.group(1)),))
                    if not r:
                        r = db.one("select data from photos where item_id=?", (int(mm.group(1)),))
                    db.commit()
                except Exception:
                    db.rollback()
                    db.reset()
            if not r:
                return self.empty(204)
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
        if not f.startswith(HERE.rstrip(os.sep) + os.sep) or not f.endswith((".html", ".js", ".png", ".mp3", ".bin", ".json")) or not os.path.isfile(f):
            return self.empty(404)
        _cc = "public, max-age=2592000" if (p.startswith("/models/") or p == "/face-api.min.js") else "no-cache"  # face files never change under the same name
        st_ = os.stat(f)
        ent = STATIC_CACHE.get(f)
        if not ent or ent[0] != (st_.st_mtime_ns, st_.st_size):
            b = open(f, "rb").read()
            gz = None
            if f.endswith((".html", ".js")) and len(b) > 1400:
                import gzip as _gz
                gz = _gz.compress(b, 6)
            ent = ((st_.st_mtime_ns, st_.st_size), b, '"' + hashlib.md5(b).hexdigest()[:16] + '"', gz)
            STATIC_CACHE[f] = ent
        _k, b, etag, gz = ent
        if (self.headers.get("If-None-Match") or "").replace("W/", "", 1) == etag.replace("W/", "", 1):
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", _cc)
            self.end_headers()
            return
        use_gz = bool(gz) and "gzip" in (self.headers.get("Accept-Encoding") or "")
        out_b = gz if use_gz else b
        self.send_response(200)
        self.send_header("Content-Type", (mimetypes.guess_type(f)[0] or "text/plain") + ("; charset=utf-8" if not f.endswith((".png", ".mp3")) else ""))
        self.send_header("Cache-Control", _cc)
        self.send_header("ETag", etag)
        self.send_header("Vary", "Accept-Encoding")
        if use_gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(out_b)))
        self.end_headers()
        self.wfile.write(out_b)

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
                return self.send_json(413, {"error": "الملف كبير، برجاء اختيار صورة أصغر"})
            raw = self.rfile.read(n) if n else b""
            d = json.loads(raw or b"{}") if m == "POST" else {}
            if not isinstance(d, dict):
                return self.send_json(400, {"error": "بيانات غير صحيحة، جرّب تاني"})
        except Exception:
            return self.send_json(400, {"error": "بيانات غير صحيحة، جرّب تاني"})
        tok = self.headers.get("X-Token", "")
        TL.ip = client_ip(self)
        TL.host = (self.headers.get("Host") or "").lower()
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
                return self.send_json(400, {"error": "الموقع مش صحيح، حدد الموقع تاني"})
            return self.send_json(200, nav_route(a, b))
        if m == "GET" and PAR_READ and not p.startswith("/api/backup") and p != "/api/admin/backup_link" or (m == "POST" and p in RO_POST and PAR_READ):
            # Phase 2a: reads run in parallel on their own read-only connection. Any surprise (a write, an error) falls through to the normal locked path below.
            _t0 = time.perf_counter()
            TL.qn, TL.qt = 0, 0.0
            try:
                with db.ro():
                    _pr = route(m, p, d, qs, tok)
                if not (isinstance(_pr, tuple) and _pr and _pr[0] == "BACKUP"):
                    perf_rec(m, p, 0.0, time.perf_counter() - _t0)
                    return self.send_json(200, _pr)
            except Err as e:
                return self.send_json(e.code, {"error": e.msg})
            except ROWrite:
                if p not in PARFALL:
                    PARFALL.add(p)
                    print("par-read fallback (needs write):", p, flush=True)
            except Exception:
                traceback.print_exc()
        if m == "POST" and p in WPOST:
            # Phase 2b: hot writes run in parallel, each on its own pooled connection; entity stripes inside route() keep per-entity sequences atomic
            for attempt in (0, 1):
                _t0 = time.perf_counter()
                TL.qn, TL.qt = 0, 0.0
                try:
                    with db.wr():
                        _tw = time.perf_counter()
                        try:
                            r = route(m, p, d, qs, tok)
                            db.commit()
                            setc_clear()
                            RC.clear()
                            if p not in NOVERBUMP:
                                VER[0] = int(time.time() * 1000)
                            perf_rec(m, p, _tw - _t0, time.perf_counter() - _t0)
                            return self.send_json(200, r)
                        except Err as e:
                            db.rollback()
                            perf_rec(m, p, _tw - _t0, time.perf_counter() - _t0)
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
                except Exception:
                    traceback.print_exc()
                    if attempt == 1:
                        return self.send_json(500, {"error": "خطأ مؤقت، جرّب تاني"})
                finally:
                    release_holds()
        for attempt in (0, 1):
            _t0 = time.perf_counter()
            TL.qn, TL.qt = 0, 0.0
            try:
                with lock:
                    _tw = time.perf_counter()
                    try:
                        r = route(m, p, d, qs, tok)
                        if isinstance(r, tuple) and r[0] == "BACKUP":
                            _full = len(r) > 1 and bool(r[1])
                            data = backup_data(full=_full)
                            db.commit()
                            b = json.dumps(data, ensure_ascii=False).encode()
                            self.send_response(200)
                            self.send_header("Content-Type", "application/json; charset=utf-8")
                            self.send_header("Content-Disposition", 'attachment; filename="3mak-%s-%s.json"' % (("full" if _full else "backup"), cairo_now().strftime("%Y%m%d")))
                            self.send_header("Content-Length", str(len(b)))
                            self.end_headers()
                            self.wfile.write(b)
                            return
                        db.commit()
                        if m == "POST":
                            setc_clear()
                            RC.clear()
                        if m == "POST" and p not in NOVERBUMP:
                            VER[0] = int(time.time() * 1000)
                        perf_rec(m, p, _tw - _t0, time.perf_counter() - _t0)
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
            finally:
                release_holds()


if __name__ == "__main__":
    for i in range(6):
        try:
            init()
            try:
                cleanup_false_issues()
            except Exception:
                traceback.print_exc()
            break
        except Exception:
            traceback.print_exc()
            db.reset()
            time.sleep(3)
    port = int(os.environ.get("PORT", "8000"))
    print("serving", port, "pg" if PG else "sqlite", flush=True)
    threading.Thread(target=warm_pool, daemon=True).start()
    threading.Thread(target=guard_loop, daemon=True).start()
    class _S(ThreadingHTTPServer):
        request_queue_size = 512  # default 5 drops bursts of connections (1s retry delay)
        daemon_threads = True
    _S(("0.0.0.0", port), H).serve_forever()
