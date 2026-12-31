"""API anahtarı istemeyen web arama, paralel sayfa okuma ve SSRF koruması."""
import ipaddress
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx
from ddgs import DDGS

MAX_BYTES = 1_500_000
MAX_REDIRECTS = 5
CACHE_TTL = 300  # saniye
USER_AGENT = "Mozilla/5.0 (compatible; kalfa/0.3)"

_CACHE: dict[str, tuple[float, str]] = {}


def clear_cache():
    _CACHE.clear()


def _normalize_hits(raw_results, limit):
    hits, seen = [], set()
    for r in raw_results or []:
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
    """API anahtarı gerektirmeyen arama. topic: 'general' veya 'news'."""
    query = (query or "").strip()
    if not query:
        return []
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            with DDGS(timeout=15) as ddgs:
                if topic == "news":
                    raw = ddgs.news(query, max_results=limit)
                else:
                    raw = ddgs.text(query, max_results=limit)
            return _normalize_hits(raw, limit)
        except Exception as e:
            last_err = e
            if attempt < max_retries:
                time.sleep(0.6 * (attempt + 1))
    raise RuntimeError(f"Web araması başarısız: {last_err}")


def check_url(url):
    """Yalnızca genel internet adresleri: yerel ağ ve bu bilgisayar kapalı."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Yalnızca http/https adresleri okunabilir.")
    default_port = 443 if parts.scheme == "https" else 80
    try:
        port = parts.port or default_port
    except ValueError:
        raise ValueError("Geçersiz port numarası.")
    try:
        infos = socket.getaddrinfo(parts.hostname, port)
    except socket.gaierror as e:
        raise ValueError(f"Adres çözümlenemedi: {parts.hostname} ({e})")
    if not infos:
        raise ValueError(f"Adres bulunamadı: {parts.hostname}")
    for info in infos:
        ip_str = info[4][0].split("%")[0]
        ip = ipaddress.ip_address(ip_str)
        if not ip.is_global:
            raise ValueError("Yerel ağ adresleri okunamaz.")


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside", "iframe"}
    BLOCKS = {"p", "div", "section", "article", "br", "tr", "pre", "blockquote"}
    HEADINGS = {"h1": "# ", "h2": "## ", "h3": "### ", "h4": "#### "}

    def __init__(self):
        super().__init__()
        self.out = []
        self.skip_depth = 0
        self.in_title = False
        self.title_parts = []
        self.prefix = ""

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "title":
            self.in_title = True
            return
        if tag in self.SKIP:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag in self.HEADINGS:
            self.out.append("\n")
            self.prefix = self.HEADINGS[tag]
        elif tag == "li":
            self.out.append("\n")
            self.prefix = "- "
        elif tag in self.BLOCKS:
            self.out.append("\n")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title":
            self.in_title = False
            return
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
            return
        if not self.skip_depth and (tag in self.HEADINGS or tag in self.BLOCKS or tag == "li"):
            self.out.append("\n")
            self.prefix = ""

    def handle_data(self, data):
        if self.in_title:
            if data.strip():
                self.title_parts.append(data.strip())
            return
        if self.skip_depth:
            return
        cleaned = re.sub(r"[ \t\r\f\v]+", " ", data).strip()
        if not cleaned:
            return
        if self.prefix:
            self.out.append(self.prefix + cleaned)
            self.prefix = ""
        else:
            self.out.append(cleaned)


def html_to_text(html):
    p = _Text()
    p.feed(html)
    title = " ".join(p.title_parts).strip()
    lines = []
    for chunk in p.out:
        if chunk == "\n":
            if lines and lines[-1] != "":
                lines.append("")
        else:
            lines.append(chunk)
    text = "\n".join(lines).strip()
    if title and not text.startswith("#"):
        return f"# {title}\n\n{text}" if text else f"# {title}"
    return text


def _detect_encoding(content_type, raw_encoding, data):
    m = re.search(r"charset=([^\s;\"']+)", content_type, flags=re.I)
    if m:
        return m.group(1)
    if raw_encoding:
        return raw_encoding
    head = data[:2048].decode("ascii", errors="ignore")
    m2 = re.search(r"<meta[^>]+charset=[\"']?([^\s\"'/>]+)", head, flags=re.I)
    return m2.group(1) if m2 else "utf-8"


def web_fetch(url, use_cache=True):
    """URL'yi SSRF kontrolüyle indirir ve okunabilir metne çevirir."""
    url = (url or "").strip()
    now = time.monotonic()
    if use_cache and url in _CACHE:
        ts, cached = _CACHE[url]
        if now - ts < CACHE_TTL:
            return cached

    current = url
    for _ in range(MAX_REDIRECTS):
        check_url(current)
        with httpx.stream("GET", current, timeout=20, headers={"User-Agent": USER_AGENT}) as r:
            if r.is_redirect:
                loc = r.headers.get("location")
                if not loc:
                    raise ValueError("Yönlendirme yanıtında Location başlığı yok.")
                current = urljoin(current, loc)
                continue
            r.raise_for_status()
            kind = (r.headers.get("content-type") or "").lower()
            allowed = ("text", "json", "xml", "xhtml", "markdown", "javascript", "yaml")
            if kind and not any(k in kind for k in allowed):
                raise ValueError(f"Metin olmayan içerik: {kind}")
            chunks, total = [], 0
            for chunk in r.iter_bytes():
                chunks.append(chunk)
                total += len(chunk)
                if total >= MAX_BYTES:
                    break
            data = b"".join(chunks)[:MAX_BYTES]
            enc = _detect_encoding(kind, r.encoding, data)
            try:
                body = data.decode(enc, errors="replace")
            except LookupError:
                body = data.decode("utf-8", errors="replace")
        result = html_to_text(body) if ("html" in kind or "<html" in body[:500].lower()) else body.strip()
        if use_cache:
            _CACHE[url] = (now, result)
        return result
    raise ValueError("Çok fazla yönlendirme.")


def fetch_many(urls, limit=3, per_page_chars=4500):
    """Birden fazla URL'yi paralel okuyup (url, content, error) listesi döndürür."""
    targets = []
    seen = set()
    for u in urls:
        u = (u or "").strip()
        if u and u not in seen:
            seen.add(u)
            targets.append(u)
        if len(targets) >= limit:
            break
    if not targets:
        return []
    results = {}
    with ThreadPoolExecutor(max_workers=min(4, len(targets))) as pool:
        future_map = {pool.submit(web_fetch, u): u for u in targets}
        for fut in as_completed(future_map):
            u = future_map[fut]
            try:
                results[u] = (fut.result()[:per_page_chars], None)
            except Exception as e:
                results[u] = ("", f"{type(e).__name__}: {e}")
    return [(u, results[u][0], results[u][1]) for u in targets]
