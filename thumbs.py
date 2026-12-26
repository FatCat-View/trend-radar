"""按需生成条目预览图：OG 图 / favicon / GitHub OG 卡片，失败时生成品牌色 SVG 封面。

所有图片落到 data/thumbs/ 本地缓存，不依赖外部图床长期可用；仅访问条目本身的公开页面。
"""
from __future__ import annotations

import hashlib
import mimetypes
import re
import sqlite3
import threading
from pathlib import Path
from urllib.parse import urljoin, urlparse
from xml.sax.saxutils import escape

import requests
from bs4 import BeautifulSoup

import crawl

BASE = Path(__file__).resolve().parent
THUMB_DIR = BASE / "data" / "thumbs"
TIMEOUT = 7
MAX_BYTES = 3 * 1024 * 1024
MAX_HTML = 400_000
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

_SEMA = threading.Semaphore(6)
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
PALETTE = [
    ("#4f46e5", "#06b6d4"), ("#0f766e", "#84cc16"), ("#be185d", "#f97316"),
    ("#1d4ed8", "#8b5cf6"), ("#b45309", "#facc15"), ("#0e7490", "#38bdf8"),
    ("#7c3aed", "#ec4899"), ("#15803d", "#22d3ee"), ("#c2410c", "#fb7185"),
]


def _lock_for(item_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        if item_id not in _LOCKS:
            _LOCKS[item_id] = threading.Lock()
        return _LOCKS[item_id]


def _cached(item_id: str) -> Path | None:
    if not THUMB_DIR.is_dir():
        return None
    for ext in ("jpg", "png", "webp", "gif", "svg"):
        p = THUMB_DIR / f"{item_id}.{ext}"
        if p.is_file() and p.stat().st_size > 80:
            return p
    return None


def _load_item(item_id: str) -> dict | None:
    con = sqlite3.connect(crawl.DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    row = con.execute("SELECT id,title,description,url,source,image FROM items WHERE id=?", (item_id,)).fetchone()
    con.close()
    return dict(row) if row else None


def _fetch_bytes(url: str, referer: str = "") -> tuple[bytes, str] | None:
    if not url or url.startswith("data:"):
        return None
    try:
        headers = dict(UA)
        if referer:
            headers["Referer"] = referer
        r = requests.get(url, timeout=TIMEOUT, headers=headers, stream=True, allow_redirects=True)
        if r.status_code >= 400:
            return None
        ct = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ct and not (ct.startswith("image/") or ct in ("application/octet-stream", "text/plain")):
            return None
        buf = bytearray()
        for chunk in r.iter_content(65536):
            buf.extend(chunk)
            if len(buf) > MAX_BYTES:
                return None
        data = bytes(buf)
        if len(data) < 64:
            return None
        ext = mimetypes.guess_extension(ct) if ct.startswith("image/") else None
        if not ext:
            path_ext = Path(urlparse(url).path).suffix.lower()
            ext = path_ext if path_ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg") else ".jpg"
        return data, ext.lstrip(".").replace("jpe", "jpg")
    except (requests.RequestException, OSError, ValueError):
        return None


def _page_image_urls(page_url: str, html: str) -> list[str]:
    soup = BeautifulSoup(html[:MAX_HTML], "html.parser")
    candidates = []
    for sel in (
        {"property": "og:image"},
        {"name": "og:image"},
        {"name": "twitter:image"},
        {"property": "twitter:image"},
        {"name": "apple-touch-icon"},
        {"rel": lambda v: v and "icon" in str(v).lower()},
    ):
        for tag in soup.find_all("meta" if "property" in sel or "name" in sel else "link", attrs=sel):
            val = (tag.get("content") or tag.get("href") or "").strip()
            if val and not val.startswith("data:"):
                candidates.append(urljoin(page_url, val))
    candidates.append(urljoin(page_url, "/favicon.ico"))
    out, seen = [], set()
    for u in candidates:
        if u not in seen and u.startswith("http"):
            seen.add(u)
            out.append(u)
    return out


def _svg_cover(item: dict) -> bytes:
    title = (item.get("title") or "未命名")[:38]
    host = urlparse(item.get("url") or "").netloc or "link"
    source = (item.get("source") or "Web")[:28]
    h = int(hashlib.md5(host.encode("utf-8")).hexdigest()[:8], 16)
    c1, c2 = PALETTE[h % len(PALETTE)]
    letter = escape(title.strip()[:1].upper() or host[:1].upper())
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 270" width="480" height="270">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient>
<pattern id="d" width="24" height="24" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1" fill="#ffffff" opacity=".16"/></pattern></defs>
<rect width="480" height="270" fill="url(#g)"/><rect width="480" height="270" fill="url(#d)"/>
<circle cx="392" cy="62" r="94" fill="#ffffff" opacity=".09"/><circle cx="62" cy="236" r="70" fill="#ffffff" opacity=".08"/>
<text x="30" y="118" font-family="system-ui,sans-serif" font-size="62" font-weight="700" fill="#ffffff" opacity=".92">{letter}</text>
<text x="30" y="172" font-family="system-ui,'Microsoft YaHei',sans-serif" font-size="22" font-weight="600" fill="#ffffff">{escape(title)}</text>
<text x="30" y="208" font-family="system-ui,sans-serif" font-size="14" fill="#ffffff" opacity=".82">{escape(host)}</text>
<rect x="30" y="224" rx="6" width="{min(len(source) * 13 + 20, 200)}" height="24" fill="#000000" opacity=".22"/>
<text x="40" y="241" font-family="system-ui,'Microsoft YaHei',sans-serif" font-size="12" fill="#ffffff">{escape(source)}</text>
</svg>'''
    return svg.encode("utf-8")


def _save(item_id: str, data: bytes, ext: str) -> Path:
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    tmp = THUMB_DIR / f"{item_id}.{ext}.part"
    dst = THUMB_DIR / f"{item_id}.{ext}"
    tmp.write_bytes(data)
    tmp.replace(dst)
    return dst


def ensure_thumb(item_id: str) -> Path | None:
    """返回本地缩略图文件路径；同一条目并发只生成一次，缓存永久有效。"""
    if not re.fullmatch(r"[a-f0-9]{8,32}", item_id or ""):
        return None
    hit = _cached(item_id)
    if hit:
        return hit
    with _lock_for(item_id):
        hit = _cached(item_id)
        if hit:
            return hit
        item = _load_item(item_id)
        if not item:
            return None
        if not _SEMA.acquire(timeout=10):
            return _save(item_id, _svg_cover(item), "svg")
        try:
            page_url = (item.get("url") or "").strip()
            candidates: list[str] = []
            # GitHub 项目直接用官方 OG 卡片图，稳定且信息量高
            gm = re.fullmatch(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/?", page_url)
            if gm:
                candidates.append(f"https://opengraph.githubassets.com/1/{gm.group(1)}")
            if item.get("image"):
                candidates.append(item["image"])
            if page_url.startswith("http"):
                try:
                    r = requests.get(page_url, timeout=TIMEOUT, headers=UA, allow_redirects=True)
                    if r.status_code < 400 and "html" in (r.headers.get("Content-Type") or "").lower():
                        candidates.extend(_page_image_urls(r.url, r.text))
                    else:
                        candidates.append(urljoin(page_url, "/favicon.ico"))
                except (requests.RequestException, ValueError):
                    candidates.append(urljoin(page_url, "/favicon.ico"))
            for img_url in candidates[:10]:
                got = _fetch_bytes(img_url, referer=page_url if img_url.startswith(urlparse(page_url).scheme + "://" + urlparse(page_url).netloc) else "")
                if got:
                    data, ext = got
                    return _save(item_id, data, ext)
            return _save(item_id, _svg_cover(item), "svg")
        finally:
            _SEMA.release()
