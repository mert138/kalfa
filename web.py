"""API anahtarı istemeyen hızlı web arama, paralel okuma, sıkıştırma ve SSRF koruması."""
import ipaddress
import json
import os
import re
import socket
import time
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urljoin, urlsplit

MAX_BYTES, MAX_REDIRECTS, CACHE_TTL, DISK_CACHE_TTL, CACHE_MAX = 1_500_000, 5, 300, 3600, 64
UA = "kalfa/0.6.0 (https://github.com/mert138/kalfa)"
DEFAULT_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.5",
    "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
}
ALLOWED_TYPES = ("text", "json", "xml", "xhtml", "markdown", "javascript", "yaml")
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_CT_CHARSET_RE = re.compile(r"charset=([^\s;\"']+)", re.I)
_META_CHARSET_RE = re.compile(r"<meta[^>]+charset=[\"']?([^\s\"'/>]+)", re.I)
_CITE_RE = re.compile(r"\[(?:\d+|edit|değiştir|kaynak belirtilmeli|citation needed|note \d+)\]", re.I)
_WORD_RE = re.compile(r"[a-zçğıöşü0-9]{2,}", re.I)
_NUM_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:mhz|ghz|khz|kb|mb|gb|tb|w|v|ma|a|ms|s|nm|°c|%|x)?\b", re.I)
_CUT_HEADINGS = frozenset((
    "references", "external links", "see also", "further reading", "notes", "bibliography",
    "kaynakça", "kaynaklar", "dış bağlantılar", "ayrıca bakınız", "ilgili konular", "notlar",
    "comments", "related posts", "related articles", "benzer yazılar", "yorumlar",
))
_JUNK_SUBSTRS = (
    "accept cookies", "cookie policy", "privacy policy", "all rights reserved",
    "enable javascript", "sign in to", "subscribe to", "jump to content",
    "toggle the table of contents", "çerezleri kabul", "gizlilik politikası",
    "tüm hakları saklıdır", "içeriğe atla", "abone ol", "giriş yap",
)
_STOP_WORDS = frozenset((
    "ve", "ile", "bir", "bu", "şu", "için", "gibi", "daha", "çok", "kadar", "olan",
    "mi", "mı", "mu", "mü", "ne", "nasıl", "neden", "kaç", "hangi", "kim", "var", "yok",
    "de", "da", "ki", "ya", "ama", "veya", "the", "and", "for", "with", "from", "that",
    "this", "are", "was", "were", "have", "has", "how", "what", "when", "where", "which",
    "who", "can", "into", "about", "your", "you", "will", "not", "but", "all", "its",
))
_CACHE: OrderedDict[str, tuple[float, str]] = OrderedDict()
_CLIENT = None
_DISK_LOADED = False


def _disk_cache_path() -> Path:
    return Path(os.environ.get("KALFA_HOME", Path.home() / ".kalfa")) / "cache" / "web.json"


def _load_disk_cache():
    global _DISK_LOADED
    if _DISK_LOADED:
        return
    _DISK_LOADED = True
    p = _disk_cache_path()
    if not p.is_file():
        return
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        wall_now, mono_now = time.time(), time.monotonic()
        if isinstance(data, dict):
            for url, entry in data.items():
                if isinstance(entry, list) and len(entry) == 2:
                    ts, val = entry
                    age = wall_now - float(ts)
                    if 0 <= age < DISK_CACHE_TTL and isinstance(val, str):
                        _CACHE[url] = (mono_now - age, val)
            while len(_CACHE) > CACHE_MAX:
                _CACHE.popitem(last=False)
    except (OSError, ValueError, TypeError):
        pass


def _save_disk_cache():
    p = _disk_cache_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        wall_now, mono_now = time.time(), time.monotonic()
        payload = {}
        for url, (ts_mono, val) in list(_CACHE.items())[-CACHE_MAX:]:
            age = mono_now - ts_mono
            if 0 <= age < DISK_CACHE_TTL:
                payload[url] = [wall_now - age, val]
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
    except OSError:
        pass


def clear_cache():
    global _DISK_LOADED
    _CACHE.clear()
    _DISK_LOADED = True
    try:
        _disk_cache_path().unlink(missing_ok=True)
    except OSError:
        pass


def _normalize_hits(raw, limit):
    hits, seen = [], set()
    for r in raw or ():
        url = (r.get("href") or r.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        hits.append({
            "title": (r.get("title") or "").strip(),
            "url": url,
            "text": (r.get("body") or r.get("excerpt") or "").strip(),
            "date": (r.get("date") or "").strip(),
        })
        if len(hits) >= limit:
            break
    return hits


def web_search(query, limit=6, topic="general", max_retries=2):
    """API anahtarı gerektirmeyen arama. topic: 'general' | 'news'."""
    query = (query or "").strip()
    if not query:
        return []
    from ddgs import DDGS
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            with DDGS(timeout=15) as ddgs:
                raw = ddgs.news(query, max_results=limit) if topic == "news" else ddgs.text(query, max_results=limit)
            return _normalize_hits(raw, limit)
        except Exception as e:
            last_err = e
            if attempt < max_retries:
                time.sleep(0.5 * (attempt + 1))
    raise RuntimeError(f"Web araması başarısız: {last_err}")


def check_url(url):
    """Yalnızca genel internet adresleri: yerel ağ ve loopback kapalı."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Yalnızca http/https adresleri okunabilir.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise ValueError("Geçersiz port numarası.")
    try:
        infos = socket.getaddrinfo(parts.hostname, port)
    except socket.gaierror as e:
        raise ValueError(f"Adres çözümlenemedi: {parts.hostname} ({e})")
    if not infos:
        raise ValueError(f"Adres bulunamadı: {parts.hostname}")
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise ValueError("Yerel ağ adresleri okunamaz.")


def html_to_text(html):
    from html.parser import HTMLParser

    class _P(HTMLParser):
        SKIP = frozenset(("script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside", "iframe", "button"))
        BLOCKS = frozenset(("p", "div", "section", "article", "br", "tr", "pre", "blockquote"))
        HEADINGS = {"h1": "# ", "h2": "## ", "h3": "### ", "h4": "#### "}

        def __init__(self):
            super().__init__()
            self.out, self.title, self.skip, self.in_title, self.prefix = [], [], 0, False, ""

        def handle_starttag(self, tag, _attrs):
            if tag == "title":
                self.in_title = True
            elif tag in self.SKIP:
                self.skip += 1
            elif not self.skip:
                if tag in self.HEADINGS:
                    self.out.append("\n"); self.prefix = self.HEADINGS[tag]
                elif tag == "li":
                    self.out.append("\n"); self.prefix = "- "
                elif tag in self.BLOCKS:
                    self.out.append("\n")

        def handle_endtag(self, tag):
            if tag == "title":
                self.in_title = False
            elif tag in self.SKIP and self.skip:
                self.skip -= 1
            elif not self.skip and (tag in self.HEADINGS or tag in self.BLOCKS or tag == "li"):
                self.out.append("\n"); self.prefix = ""

        def handle_data(self, data):
            if self.in_title:
                if (s := data.strip()):
                    self.title.append(s)
            elif not self.skip and (s := _WS_RE.sub(" ", data).strip()):
                self.out.append(self.prefix + s if self.prefix else s)
                self.prefix = ""

    p = _P(); p.feed(html)
    lines = []
    for c in p.out:
        if c == "\n":
            if lines and lines[-1]:
                lines.append("")
        else:
            lines.append(c)
    text = "\n".join(lines).strip()
    title = " ".join(p.title).strip()
    return f"# {title}\n\n{text}" if (title and not text.startswith("#") and text) else (f"# {title}" if (title and not text.startswith("#")) else text)


def _detect_encoding(ctype, raw_enc, data):
    if m := _CT_CHARSET_RE.search(ctype):
        return m.group(1)
    if raw_enc:
        return raw_enc
    if m := _META_CHARSET_RE.search(data[:2048].decode("ascii", errors="ignore")):
        return m.group(1)
    return "utf-8"


def _client():
    global _CLIENT
    if _CLIENT is None:
        import httpx
        _CLIENT = httpx.Client(timeout=20, headers=DEFAULT_HEADERS,
                               limits=httpx.Limits(max_connections=8, max_keepalive_connections=4))
    return _CLIENT


def _cache_put(url, now, val):
    _CACHE[url] = (now, val)
    _CACHE.move_to_end(url)
    while len(_CACHE) > CACHE_MAX:
        _CACHE.popitem(last=False)
    _save_disk_cache()


def web_fetch(url, use_cache=True):
    """URL'yi SSRF kontrolü, kalıcı disk önbelleği ve keep-alive havuzuyla indirip metne çevirir."""
    url = (url or "").strip()
    now = time.monotonic()
    if use_cache:
        _load_disk_cache()
        if (hit := _CACHE.get(url)) and now - hit[0] < DISK_CACHE_TTL:
            _CACHE.move_to_end(url)
            return hit[1]

    client, current = _client(), url
    for _ in range(MAX_REDIRECTS):
        check_url(current)
        with client.stream("GET", current) as r:
            if r.is_redirect:
                loc = r.headers.get("location")
                if not loc:
                    raise ValueError("Yönlendirme yanıtında Location başlığı yok.")
                current = urljoin(current, loc)
                continue
            r.raise_for_status()
            kind = (r.headers.get("content-type") or "").lower()
            if kind and not any(k in kind for k in ALLOWED_TYPES):
                raise ValueError(f"Metin olmayan içerik: {kind}")
            chunks, total = [], 0
            for ch in r.iter_bytes():
                chunks.append(ch); total += len(ch)
                if total >= MAX_BYTES:
                    break
            data = b"".join(chunks)[:MAX_BYTES]
            enc = _detect_encoding(kind, r.encoding, data)
            try:
                body = data.decode(enc, errors="replace")
            except LookupError:
                body = data.decode("utf-8", errors="replace")
        res = html_to_text(body) if ("html" in kind or "<html" in body[:500].lower()) else body.strip()
        if use_cache:
            _cache_put(url, now, res)
        return res
    raise ValueError("Çok fazla yönlendirme.")


def _extract_keywords(query):
    if not query:
        return ()
    raw = [w.lower() for w in _WORD_RE.findall(query)]
    return tuple(dict.fromkeys(w for w in raw if w not in _STOP_WORDS))


def _clean_text_lines(text):
    seen, out = set(), []
    for raw in text.splitlines():
        line = _WS_RE.sub(" ", _CITE_RE.sub("", raw)).strip()
        if not line:
            if out and out[-1]:
                out.append("")
            continue
        low = line.lower()
        if line.startswith("#"):
            heading = low.lstrip("# ").strip()
            if heading in _CUT_HEADINGS:
                break
        if any(j in low for j in _JUNK_SUBSTRS):
            continue
        if len(line) < 4 and not any(ch.isalnum() for ch in line):
            continue
        if low in seen and not line.startswith("#"):
            continue
        seen.add(low)
        out.append(line)
    return out


def compress_text(text, query="", max_chars=1100):
    """Web sayfası metnini gürültüden arındırıp sorguya en ilgili bölümlere sıkıştırır."""
    if not text:
        return ""
    lines = _clean_text_lines(text)
    if not lines:
        return ""
    # Kısa parçalara (başlık + paragraf) böl
    chunks, cur_head, buf = [], "", []

    def _flush():
        if not buf:
            return
        body = " ".join(buf).strip()
        if len(body) >= 20:
            chunks.append((cur_head, body))
        buf.clear()

    for ln in lines:
        if not ln:
            _flush()
        elif ln.startswith("#"):
            _flush()
            cur_head = ln.lstrip("# ").strip()[:80]
        else:
            if buf and sum(len(x) for x in buf) + len(ln) > 360:
                _flush()
            buf.append(ln)
    _flush()

    if not chunks:
        return "\n".join(lines)[:max_chars].strip()

    keywords = _extract_keywords(query)
    wants_num = bool(re.search(r"\b(kaç|ne kadar|max|min|hız|mhz|ghz|fiyat|sürüm|version|how|much|many|fast|speed)\b", query or "", re.I))

    def _score(idx, head, body):
        low = f"{head} {body}".lower()
        s = 0.0
        for kw in keywords:
            cnt = low.count(kw)
            if cnt:
                s += 3.0 + min(cnt, 4) * 0.8
                if kw in head.lower():
                    s += 1.5
        if keywords and wants_num:
            s += min(len(_NUM_RE.findall(low)), 5) * 0.9
        elif not keywords:
            s += min(len(_NUM_RE.findall(low)), 3) * 0.3
        if idx == 0:
            s += 2.2  # giriş paragrafı bonusu
        if body.count(" - ") >= 5 or body.count("|") >= 5:
            s -= 1.2  # yoğun link/tablo listesi cezası
        if len(body) < 45:
            s -= 0.8
        return s

    scored = [(_score(i, h, b), i, h, b) for i, (h, b) in enumerate(chunks)]
    # En yüksek puanlıları seç, orijinal okuma sırasında birleştir
    picked, used, last_head = [], 0, ""
    for _sc, idx, h, b in sorted(scored, key=lambda x: (-x[0], x[1])):
        add = len(b) + (len(h) + 5 if h and h != last_head else 0) + 1
        if picked and used + add > max_chars:
            continue
        if not picked and len(b) > max_chars:
            b = b[:max_chars - 3].rsplit(" ", 1)[0] + "..."
            add = len(b)
        picked.append((idx, h, b))
        used += add
        if used >= max_chars - 60:
            break

    out, prev_h = [], ""
    for _idx, h, b in sorted(picked, key=lambda x: x[0]):
        if h and h != prev_h:
            out.append(f"## {h}")
            prev_h = h
        out.append(b)
    result = "\n".join(out).strip()
    return result[:max_chars].strip()


def fetch_many(urls, limit=3, per_page_chars=1100, query=""):
    """Paralel okuyup `limit` adet başarılı, sıkıştırılmış sayfa döndürür (403/hata olursa sıradakini dener)."""
    candidates = list(dict.fromkeys(u.strip() for u in urls if u and u.strip()))
    if not candidates or limit <= 0:
        return []
    from concurrent.futures import ThreadPoolExecutor, as_completed
    ok, failed, idx = [], [], 0
    with ThreadPoolExecutor(max_workers=min(4, max(1, limit))) as pool:
        while idx < len(candidates) and len(ok) < limit:
            batch = candidates[idx:idx + (limit - len(ok))]
            idx += len(batch)
            futs = {pool.submit(web_fetch, u): u for u in batch}
            batch_res = {}
            for f in as_completed(futs):
                u = futs[f]
                try:
                    raw = f.result()
                    comp = compress_text(raw, query=query, max_chars=per_page_chars) if per_page_chars else raw
                    batch_res[u] = (comp, len(raw), None)
                except Exception as e:
                    batch_res[u] = ("", 0, f"{type(e).__name__}: {e}")
            for u in batch:
                txt, _raw_len, err = batch_res[u]
                if err is None and txt:
                    ok.append((u, txt, None))
                else:
                    failed.append((u, "", err or "Boş içerik"))
    return (ok + failed)[:max(limit, len(ok))]
