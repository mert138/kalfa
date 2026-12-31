"""API anahtarı istemeyen hızlı web arama, paralel okuma ve SSRF koruması."""
import ipaddress
import re
import socket
import time
from collections import OrderedDict
from urllib.parse import urljoin, urlsplit

MAX_BYTES, MAX_REDIRECTS, CACHE_TTL, CACHE_MAX = 1_500_000, 5, 300, 64
UA = "kalfa/0.4.2 (https://github.com/mert138/kalfa)"
DEFAULT_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.5",
    "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
}
ALLOWED_TYPES = ("text", "json", "xml", "xhtml", "markdown", "javascript", "yaml")
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_CT_CHARSET_RE = re.compile(r"charset=([^\s;\"']+)", re.I)
_META_CHARSET_RE = re.compile(r"<meta[^>]+charset=[\"']?([^\s\"'/>]+)", re.I)
_CACHE: OrderedDict[str, tuple[float, str]] = OrderedDict()
_CLIENT = None


def _client():
    global _CLIENT
    if _CLIENT is None:
        import httpx
        _CLIENT = httpx.Client(timeout=20, headers=DEFAULT_HEADERS,
                               limits=httpx.Limits(max_connections=8, max_keepalive_connections=4))
    return _CLIENT


def clear_cache():
    _CACHE.clear()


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
        SKIP = frozenset(("script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside", "iframe"))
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


def _cache_put(url, now, val):
    _CACHE[url] = (now, val)
    _CACHE.move_to_end(url)
    while len(_CACHE) > CACHE_MAX:
        _CACHE.popitem(last=False)


def web_fetch(url, use_cache=True):
    """URL'yi SSRF kontrolü ve keep-alive havuzuyla indirip metne çevirir."""
    url = (url or "").strip()
    now = time.monotonic()
    if use_cache and (hit := _CACHE.get(url)) and now - hit[0] < CACHE_TTL:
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


def fetch_many(urls, limit=3, per_page_chars=4500):
    """Birden fazla URL'yi paralel okuyup `limit` adet başarılı sayfa döndürür (403/hata olursa sıradakini dener)."""
    candidates = list(dict.fromkeys(u.strip() for u in urls if u and u.strip()))
    if not candidates or limit <= 0:
        return []
    from concurrent.futures import ThreadPoolExecutor, as_completed
    ok, failed = [], []
    idx = 0
    with ThreadPoolExecutor(max_workers=min(4, max(1, limit))) as pool:
        while idx < len(candidates) and len(ok) < limit:
            need = limit - len(ok)
            batch = candidates[idx:idx + need]
            idx += len(batch)
            futs = {pool.submit(web_fetch, u): u for u in batch}
            batch_res = {}
            for f in as_completed(futs):
                u = futs[f]
                try:
                    batch_res[u] = (f.result()[:per_page_chars], None)
                except Exception as e:
                    batch_res[u] = ("", f"{type(e).__name__}: {e}")
            for u in batch:
                txt, err = batch_res[u]
                if err is None and txt:
                    ok.append((u, txt, None))
                else:
                    failed.append((u, "", err or "Boş içerik"))
    return (ok + failed)[:max(limit, len(ok))]
