"""Trend Radar 扩展适配器：AI 视频/产品社区、开源增速榜、发布榜、设计榜与大型模板库。

由 crawl.py 在定义完 ADAPTERS 后导入，通过 EXTRA_ADAPTERS 合并注册。
"""
from __future__ import annotations

import html
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

C = None  # 由 crawl.py 调用 register() 注入，避免循环导入

GH_META_PATH = Path(__file__).with_name("data").joinpath("gh_meta.json")
GH_TTL = 7 * 86400
GH_MAX_CALLS = 40
_GH_CACHE = None
_GH_CALLS = 0
_GH_HEADERS = {
    "User-Agent": "trend-radar",
    "Accept": "application/vnd.github+json",
}


def _load_gh_cache() -> dict:
    global _GH_CACHE
    if _GH_CACHE is None:
        try:
            _GH_CACHE = json.loads(GH_META_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _GH_CACHE = {}
    return _GH_CACHE


def _save_gh_cache() -> None:
    try:
        GH_META_PATH.parent.mkdir(parents=True, exist_ok=True)
        GH_META_PATH.write_text(json.dumps(_GH_CACHE, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _fmt_stars(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(n)


def github_repo_info(name: str) -> dict | None:
    """用 GitHub 公开 API 补全仓库描述/星数/语言；本地缓存 7 天，限额内调用。"""
    global _GH_CALLS
    cache = _load_gh_cache()
    key = name.lower()
    hit = cache.get(key)
    now = time.time()
    if hit and now - hit.get("_ts", 0) < GH_TTL:
        return hit
    if _GH_CALLS >= GH_MAX_CALLS:
        return hit
    _GH_CALLS += 1
    try:
        r = requests.get(f"https://api.github.com/repos/{name}", headers=_GH_HEADERS, timeout=12)
        if r.status_code == 403 or r.status_code == 429:
            return hit
        r.raise_for_status()
        d = r.json()
        meta = {
            "description": (d.get("description") or "")[:300],
            "stars": _fmt_stars(d.get("stargazers_count") or 0),
            "language": d.get("language") or "",
            "topics": (d.get("topics") or [])[:8],
            "_ts": now,
        }
        cache[key] = meta
        _save_gh_cache()
        return meta
    except (requests.RequestException, ValueError, KeyError):
        return hit


def _enrich_github(rows: list[dict]) -> list[dict]:
    """为只有仓库名的榜单条目补上 GitHub 真实简介与总星数。"""
    placeholders = ("实时 GitHub 增速榜", "今日飙升仓库", "GitTrend 今日上升", "AI Coding Agent 追踪")
    for row in rows:
        m = re.fullmatch(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/?", row.get("url", ""))
        if not m:
            continue
        desc = (row.get("description") or "").strip()
        if desc and not any(p in desc for p in placeholders) and row.get("stars"):
            continue
        meta = github_repo_info(m.group(1))
        if not meta:
            continue
        if meta.get("description") and (not desc or any(p in desc for p in placeholders)):
            row["description"] = meta["description"]
        if meta.get("stars") and not row.get("stars"):
            row["stars"] = meta["stars"]
        if meta.get("language"):
            row.setdefault("extra", {})["language"] = meta["language"]
    return rows


def register(crawl_module):
    global C
    C = crawl_module
    return EXTRA_ADAPTERS


AWW_H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"}


def _rank(rows: list[dict]) -> list[dict]:
    for i, row in enumerate(rows, 1):
        row.setdefault("rank", i)
    return rows


# --------------------------------------------------------------------------- #
# LibTV / 观猹（公开 API）
# --------------------------------------------------------------------------- #
def adapter_libtv() -> list[dict]:
    """LibTV（哩布哩布 AI）社区 AI 视频作品流，公开 POST 接口。"""
    headers = {
        **AWW_H, "Content-Type": "application/json",
        "Origin": "https://libtv.com", "Referer": "https://libtv.com/",
    }
    out, seen = [], set()
    for page in range(1, 5):
        try:
            r = C.SESSION.post(
                "https://libtv.com/api/community/project/template/feed/stream",
                json={"page": page, "pageSize": 20}, timeout=18, headers=headers,
            )
            r.raise_for_status()
            data = (r.json().get("data") or {})
            items = data.get("list") or []
        except Exception:
            break
        for x in items:
            uid = x.get("templateUuid") or x.get("projectUuid") or x.get("name")
            name = (x.get("name") or "").strip()
            if not name or uid in seen:
                continue
            seen.add(uid)
            desc = re.sub(r"#\S+", "", (x.get("description") or "").strip())
            desc = re.sub(r"\s+", " ", desc)[:260]
            author = (x.get("nickname") or "").strip()
            likes = x.get("likeCount") or 0
            out.append({
                "external_id": str(uid),
                "title": name,
                "description": (f"@{author} · {likes} 赞 · " if author else "") + (desc or "LibTV AI 视频作品"),
                "url": x.get("finalOutput") or x.get("coverUrl") or "https://libtv.com/",
                "tool": "LibTV",
                "points": int(likes or 0),
                "date": (x.get("publishAt") or x.get("createAt") or "")[:10],
                "image": x.get("coverUrl") or "",
                "extra": {"author": author, "score": x.get("score")},
            })
        if not data.get("hasMore"):
            break
    return _rank(out)


def adapter_watcha() -> list[dict]:
    """观猹 AI 产品库公开 API。"""
    out, seen = [], set()
    for skip in (0, 50, 100):
        try:
            r = C.SESSION.get(
                "https://watcha.cn/api/v2/products",
                params={"limit": 50, "skip": skip}, timeout=18, headers=AWW_H,
            )
            r.raise_for_status()
            items = ((r.json().get("data") or {}).get("items")) or []
        except Exception:
            break
        for x in items:
            pid = x.get("id") or x.get("slug")
            name = (x.get("name") or "").strip()
            if not name or pid in seen:
                continue
            seen.add(pid)
            slogan = re.sub(r"\s+", " ", (x.get("slogan") or "").strip())[:220]
            stats = x.get("stats") or {}
            points = 0
            if isinstance(stats, dict):
                for k in ("upvotes", "stars", "likes", "views"):
                    v = stats.get(k)
                    if isinstance(v, (int, float)):
                        points = int(v)
                        break
                if not points and isinstance(stats.get("score"), (int, float)):
                    points = int(stats["score"] * 10)
            cats = [c.get("name", "") for c in (x.get("categories") or []) if isinstance(c, dict) and c.get("name")]
            out.append({
                "external_id": f"product-{pid}",
                "title": name,
                "description": slogan or "观猹 AI 产品",
                "url": f"https://watcha.cn/search?q={quote(name)}",
                "tool": " / ".join(cats)[:40] or "观猹",
                "points": points,
                "date": (x.get("publish_at") or x.get("create_at") or "")[:10],
                "image": x.get("image_url") or "",
            })
    return _rank(out)


# --------------------------------------------------------------------------- #
# 开源 / GitHub 趋势
# --------------------------------------------------------------------------- #
def adapter_github_trending(since: str = "daily") -> list[dict]:
    r = C.SESSION.get(f"https://github.com/trending?since={since}", timeout=18, headers=AWW_H)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    out = []
    for i, art in enumerate(soup.select("article.Box-row"), 1):
        a = art.select_one("h2 a[href]")
        if not a:
            continue
        name = re.sub(r"\s+", "", a.get_text(" ", strip=True))
        desc_el = art.select_one("p")
        star_el = art.select_one("span.d-inline-block.float-sm-right")
        total_star = ""
        for st in art.select("a[href$='/stargazers']"):
            s = st.get_text(" ", strip=True)
            if s:
                total_star = s
                break
        out.append({
            "external_id": name.lower(),
            "title": name,
            "description": desc_el.get_text(" ", strip=True)[:260] if desc_el else "GitHub Trending",
            "url": urljoin("https://github.com", a["href"]),
            "tool": "GitHub",
            "stars": total_star,
            "points": int(re.sub(r"\D", "", star_el.get_text()) or 0) if star_el else 0,
            "rank": i,
        })
    return out


def adapter_gittrend() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://gittrend.io/"), "html.parser")
    out, seen = [], set()
    for h in soup.select("h2, h3"):
        name = re.sub(r"\s+", "", h.get_text(" ", strip=True))
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name) or name.lower() in seen:
            continue
        seen.add(name.lower())
        box = h.parent
        for _ in range(2):
            if box and len(box.get_text(" ", strip=True)) > len(name) + 10:
                break
            box = box.parent if box else None
        text = box.get_text(" | ", strip=True) if box else ""
        rm = re.search(r"#\s*(\d+)", text)
        out.append({
            "external_id": name.lower(),
            "title": name,
            "description": text.replace(name, "", 1).strip(" | ")[:220] or "GitTrend 今日上升",
            "url": f"https://github.com/{name}",
            "tool": "GitTrend",
            "rank": int(rm.group(1)) if rm else len(out) + 1,
        })
    return _enrich_github(sorted(out, key=lambda x: x["rank"]))


def adapter_trendshift() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://trendshift.io/"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href^='/repositories/']"):
        name = a.get_text(" ", strip=True)
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name) or name.lower() in seen:
            continue
        seen.add(name.lower())
        box = a.parent
        for _ in range(3):
            if box and re.search(r"\b\d{2,}\b", box.get_text(" ", strip=True)):
                break
            box = box.parent if box else None
        nums = re.findall(r"\b(\d+)\b", box.get_text(" ", strip=True)) if box else []
        points = int(nums[-1]) if nums else 0
        out.append({
            "external_id": name.lower(),
            "title": name,
            "description": "Trendshift 实时 GitHub 增速榜",
            "url": f"https://github.com/{name}",
            "tool": "Trendshift",
            "points": points,
        })
    out.sort(key=lambda x: -x["points"])
    return _enrich_github(_rank(out))


def adapter_repotrending() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://repotrending.com/"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href*='github.com/']"):
        m = re.search(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", a["href"])
        if not m:
            continue
        name = m.group(1).rstrip("/")
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        box = a
        for _ in range(3):
            if box and len(box.get_text(" ", strip=True)) > len(name):
                break
            box = box.parent if box else None
        desc = box.get_text(" ", strip=True) if box else ""
        out.append({
            "external_id": name.lower(),
            "title": name,
            "description": desc[:220] or "RepoTrending 今日飙升仓库",
            "url": f"https://github.com/{name}",
            "tool": "RepoTrending",
        })
    return _enrich_github(_rank(out))


def adapter_ossbeat() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://ossbeat.com/tracker"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href*='github.com/']"):
        m = re.search(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", a["href"])
        if not m:
            continue
        name = a.get_text(" ", strip=True) or m.group(1)
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        box = a.parent
        for _ in range(2):
            if box and len(box.get_text(" ", strip=True)) > len(name) + 10:
                break
            box = box.parent if box else None
        text = box.get_text(" | ", strip=True) if box else ""
        nums = [int(n.replace(",", "")) for n in re.findall(r"([\d,]{3,})", text)]
        out.append({
            "external_id": name.lower(),
            "title": name,
            "description": text[:220] or "OSSbeat AI Coding Agent 追踪",
            "url": f"https://github.com/{name}",
            "tool": "OSSbeat",
            "points": max(nums) if nums else 0,
        })
    return _enrich_github(_rank(out))


def adapter_github_stars() -> list[dict]:
    """GitHub 高星新作榜：近两年创建、星数最高的 100 个开源项目（公开 Search API）。"""
    r = requests.get(
        "https://api.github.com/search/repositories",
        params={"q": "created:>=2025-01-01 stars:>=1000", "sort": "stars", "order": "desc", "per_page": 100},
        headers=_GH_HEADERS,
        timeout=18,
    )
    r.raise_for_status()
    out = []
    for i, d in enumerate(r.json().get("items", []), 1):
        out.append({
            "external_id": d["full_name"].lower(),
            "title": d["full_name"],
            "description": (d.get("description") or "GitHub 高星开源项目")[:300],
            "url": d["html_url"],
            "tool": "GitHub",
            "stars": _fmt_stars(d.get("stargazers_count") or 0),
            "rank": i,
            "extra": {"language": d.get("language") or "", "topics": (d.get("topics") or [])[:8]},
        })
    return out


def adapter_terminaltrove() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://terminaltrove.com/"), "html.parser")
    out, seen = [], set()
    for h in soup.select("h2, h3"):
        name = h.get_text(" ", strip=True)
        if not name or len(name) > 60 or name in seen or name.lower() in {"trending", "new", "explore"}:
            continue
        seen.add(name)
        a = h.select_one("a[href]") or h.parent.select_one("a[href]")
        box = h.parent
        for _ in range(2):
            if box and len(box.get_text(" ", strip=True)) > len(name) + 20:
                break
            box = box.parent if box else None
        desc = box.get_text(" ", strip=True).replace(name, "", 1)[:220] if box else ""
        out.append({
            "external_id": C.make_id(name),
            "title": name,
            "description": desc or "Terminal Trove 命令行工具",
            "url": urljoin("https://terminaltrove.com", a["href"]) if a and a.get("href") else "https://terminaltrove.com/",
            "tool": "Terminal Trove",
        })
    return _rank(out)


# --------------------------------------------------------------------------- #
# 产品发布 / 目录
# --------------------------------------------------------------------------- #
def adapter_fazier() -> list[dict]:
    """Fazier 今日/周/月产品榜，直接解析 __NEXT_DATA__。"""
    soup = BeautifulSoup(C.fetch("https://fazier.com/"), "html.parser")
    node = soup.select_one("#__NEXT_DATA__")
    if not node:
        return []
    pp = json.loads(node.text).get("props", {}).get("pageProps", {})
    out, seen = [], set()
    groups = []
    for g in pp.get("posts") or []:
        if isinstance(g, dict):
            groups.append(("今日", g.get("posts") or []))
    for key, label in [("weeklyPosts", "本周"), ("monthlyPosts", "本月"), ("premiumAds", "推荐")]:
        groups.append((label, pp.get(key) or []))
    for label, items in groups:
        for x in items:
            name = (x.get("name") or "").strip()
            slug = x.get("slug") or C.make_id(name)
            if not name or slug in seen:
                continue
            seen.add(slug)
            out.append({
                "external_id": str(slug),
                "title": name,
                "description": (x.get("tagline") or "").strip()[:240] or f"Fazier {label}产品",
                "url": x.get("product_url") or f"https://fazier.com/launches/{slug}",
                "points": int(x.get("upvotes") or x.get("vote_count") or 0),
                "image": x.get("thumbnail_link") or "",
                "tool": f"Fazier·{label}" if x.get("pricing_type") else "Fazier",
                "extra": {"pricing": x.get("pricing_type") or ""},
            })
    return _rank(out)


def adapter_tinylaunch() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://tinylaunch.com/"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href^='/launch/']"):
        title = a.get_text(" ", strip=True)
        href = a["href"]
        if not title or len(title) < 2 or href in seen or "upvote" in title:
            continue
        seen.add(href)
        box = a.parent
        for _ in range(3):
            if box and len(box.get_text(" ", strip=True)) > len(title) + 30:
                break
            box = box.parent if box else None
        text = box.get_text(" | ", strip=True) if box else ""
        um = re.search(r"(\d+)\s+upvote", text)
        ext = next(
            (x["href"] for x in box.select("a[href^='http']") if "tinylaunch" not in x["href"]), ""
        ) if box else ""
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": title,
            "description": text.replace(title, "", 1).strip(" | ")[:220] or "TinyLaunch 新品",
            "url": ext or urljoin("https://tinylaunch.com", href),
            "tool": "TinyLaunch",
            "points": int(um.group(1)) if um else 0,
        })
    return _rank(out)


def adapter_betalist() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://betalist.com/"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href^='/startups/']"):
        href = a["href"]
        title = a.get_text(" ", strip=True)
        if not title or len(title) < 2 or href in seen:
            continue
        seen.add(href)
        box = a
        for _ in range(3):
            if box and len(box.get_text(" ", strip=True)) > len(title) + 20:
                break
            box = box.parent if box else None
        desc = box.get_text(" | ", strip=True).replace(title, "", 1).strip(" | ")[:220] if box else ""
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": title,
            "description": desc or "BetaList 今日初创",
            "url": urljoin("https://betalist.com", href),
            "tool": "BetaList",
        })
    return _rank(out)


# --------------------------------------------------------------------------- #
# AI 资讯
# --------------------------------------------------------------------------- #
def adapter_ai_tldr() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://ai-tldr.dev/"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href^='/releases/']"):
        href = a["href"]
        title = a.get_text(" ", strip=True)
        if not title or href in seen:
            continue
        seen.add(href)
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": title,
            "description": "AI/TLDR 今日 AI 发布流",
            "url": urljoin("https://ai-tldr.dev", href),
            "tool": "AI/TLDR",
        })
    return _rank(out)


def adapter_aibase() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://news.aibase.cn/"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href^='/news/']"):
        href = a["href"]
        text = a.get_text(" ", strip=True)
        if not text or len(text) < 8 or href in seen:
            continue
        seen.add(href)
        # 标题 + 摘要连在一起，取前 60 字作为标题
        title = re.split(r"(?<=[。！？!?])\s*|(?<=[一-龥])\s+(?=[一-龥]{12,}[。！？])", text)[0][:80]
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": title,
            "description": text[:260],
            "url": urljoin("https://news.aibase.cn", href),
            "tool": "AIBase",
        })
    return _rank(out)


# --------------------------------------------------------------------------- #
# 中文独立开发 / 社区 / 周刊
# --------------------------------------------------------------------------- #
def adapter_indiemaker_weekly() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://indiemaker.cn/weekly.html"), "html.parser")
    out, seen = [], set()
    for c in soup.select(".project-card"):
        a = c.select_one("a[href^='/p/']")
        go = next((x["href"] for x in c.select("a[href^='http']")), "")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        if not title or title == "详情" or a["href"] in seen:
            continue
        seen.add(a["href"])
        text = c.get_text(" | ", strip=True)
        dm = re.search(r"\d{4}-\d{2}-\d{2}", text)
        tags = [x.get_text(strip=True) for x in c.select("[class*=tag], .badge") if x.get_text(strip=True)][:3]
        desc = text.replace(title, "", 1)
        desc = re.sub(r"^(大众产品|独立产品)\s*\|\s*\d{4}-\d{2}-\d{2}\s*\|\s*", "", desc)
        desc = re.sub(r"\s*\|\s*详情\s*\|\s*去看看\s*↗\s*$", "", desc).strip(" | ")[:260]
        out.append({
            "external_id": a["href"].strip("/").split("/")[-1],
            "title": title,
            "description": desc or "AI 独立制造所本周新作",
            "url": go or urljoin("https://indiemaker.cn", a["href"]),
            "tool": " / ".join(tags) if tags else "AI 独立制造所",
            "date": dm.group(0) if dm else "",
        })
    return _rank(out)


def adapter_zm94_stars() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://zm94.com/stars"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href^='/w/']"):
        href = a["href"]
        text = a.get_text(" | ", strip=True)
        if href in seen or len(text) < 4:
            continue
        seen.add(href)
        # 例："第 2 次夺冠 青柚工具 图片、PDF、视频 25 个免费在线工具 思绪到处飞 0 获赞 ..."
        clean = re.sub(r"^(第\s*\d+\s*次夺冠|亚|季)\s*", "", text)
        clean = re.sub(r"\s*\|\s*\d+\s*获赞.*$", "", clean)
        clean = clean.strip(" 《》|")[:100]
        hm = re.search(r"\|\s*(\d+)\s*获赞", text)
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": clean or "造梦橱窗每日之星",
            "description": text[:220],
            "url": urljoin("https://zm94.com", href),
            "tool": "造梦橱窗·每日之星",
            "points": int(hm.group(1)) if hm else 0,
        })
        if len(out) >= 60:
            break
    return _rank(out)


def adapter_w3cay_weekly() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://w3cay.com/zh/weekly"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href^='/zh/weekly/20']"):
        href = a["href"]
        if href in seen:
            continue
        seen.add(href)
        text = a.get_text(" | ", strip=True)
        dm = re.search(r"\d{4}-\d{2}-\d{2}", href)
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": text[:110] or "有趣网站周刊",
            "description": text[:240],
            "url": urljoin("https://w3cay.com", href),
            "tool": "W3Cay·周刊",
            "date": dm.group(0) if dm else "",
        })
    return _rank(out)


def adapter_appinn() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://www.appinn.com/"), "html.parser")
    out, seen = [], set()
    for h in soup.select("h2 a[href]"):
        href = h["href"]
        title = h.get_text(" ", strip=True)
        if not title or href in seen or len(title) < 4:
            continue
        seen.add(href)
        box = h.parent
        for _ in range(3):
            if box and box.select_one(".entry-content, p"):
                break
            box = box.parent if box else None
        p = box.select_one(".entry-content, p") if box else None
        desc = p.get_text(" ", strip=True)[:220] if p else "小众软件精选"
        out.append({
            "external_id": C.make_id(href),
            "title": title,
            "description": desc,
            "url": href,
            "tool": "小众软件",
        })
    return _rank(out)


def adapter_lobsters() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://lobste.rs/"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href^='/s/']"):
        href = a["href"].split("#")[0]
        title = a.get_text(" ", strip=True)
        if not title or len(title) < 15 or "comment" in title.lower() or href in seen:
            continue
        seen.add(href)
        out.append({
            "external_id": href.split("/")[2],
            "title": title,
            "description": "Lobsters 技术社区分享",
            "url": urljoin("https://lobste.rs", href),
            "tool": "Lobsters",
        })
    return _rank(out)


# --------------------------------------------------------------------------- #
# AI 创意 / 设计 / 模板库
# --------------------------------------------------------------------------- #
def adapter_siteinone() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://siteinone.app/free-website-prompts"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href^='/prompts/']"):
        href = a["href"]
        title = a.get_text(" ", strip=True)
        if not title or len(title) < 2 or href in seen:
            continue
        seen.add(href)
        box = a.parent
        for _ in range(2):
            if box and len(box.get_text(" ", strip=True)) > len(title) + 20:
                break
            box = box.parent if box else None
        desc = box.get_text(" ", strip=True).replace(title, "", 1).strip(" | ")[:220] if box else ""
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": title,
            "description": desc or "Site in One · 整站 Prompt + Live Demo",
            "url": urljoin("https://siteinone.app", href),
            "tool": "Site in One",
        })
    return _rank(out)


def adapter_onepagelove() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://onepagelove.com/"), "html.parser")
    out, seen = [], set()
    for h in soup.select("h2 a[href^='https://onepagelove.com/']"):
        href = h["href"]
        title = h.get_text(" ", strip=True)
        if not title or "/go/" in href or "/templates" in href or href in seen:
            continue
        seen.add(href)
        box = h.parent
        for _ in range(3):
            if box and len(box.get_text(" ", strip=True)) > len(title) + 20:
                break
            box = box.parent if box else None
        desc = box.get_text(" ", strip=True).replace(title, "", 1).strip(" | ")[:200] if box else ""
        out.append({
            "external_id": C.make_id(href),
            "title": title,
            "description": desc or "One Page Love 单页设计精选",
            "url": href,
            "tool": "One Page Love",
        })
    return _rank(out)


def adapter_landbook() -> list[dict]:
    soup = BeautifulSoup(C.fetch("https://land-book.com/"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href^='/site/']"):
        href = a["href"]
        title = a.get_text(" ", strip=True) or (a.select_one("img[alt]").get("alt", "") if a.select_one("img[alt]") else "")
        if not title or href in seen:
            continue
        seen.add(href)
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": title,
            "description": "Land-book 落地页设计精选",
            "url": urljoin("https://land-book.com", href),
            "tool": "Land-book",
        })
    return _rank(out)


def adapter_awesome_vibe_sites() -> list[dict]:
    """jsDelivr 上的 awesome-vibe-coding-websites README：800+ AI 生成网站模板，带原版 Prompt。"""
    md = C.fetch("https://cdn.jsdelivr.net/gh/liyupi/awesome-vibe-coding-websites@main/README.md")
    out, seen = [], set()
    for line in md.splitlines():
        if not line.startswith("|") or "Live demo" not in line:
            continue
        cols = [c.strip() for c in line.strip("|").split("|")]
        if len(cols) < 4:
            continue
        m = re.search(r"\[([^\]]+)\]\(([^)]+)\)", cols[0])
        if not m:
            continue
        title, path = m.group(1).strip(), m.group(2).strip()
        slug = path.strip("/").split("/")[-1]
        if not title or slug in seen:
            continue
        seen.add(slug)
        desc = re.sub(r"<[^>]+>", "", cols[1]).strip()[:240]
        demo = re.search(r"\[Live demo\]\((https?://[^)]+)\)", cols[-1])
        tools = re.sub(r"<[^>]+>", "", cols[2]).strip()[:60]
        out.append({
            "external_id": slug,
            "title": title,
            "description": desc or "AI 生成网站模板",
            "url": demo.group(1).split("?")[0] if demo else f"https://github.com/liyupi/awesome-vibe-coding-websites/blob/main/{path}",
            "tool": "Awesome Vibe Sites" + (f" · {tools[:30]}" if tools else ""),
            "image": "",
            "extra": {"prompt": f"https://github.com/liyupi/awesome-vibe-coding-websites/blob/main/{path}/prompt.md"},
        })
    return _rank(out)


# --------------------------------------------------------------------------- #
# Horizon 每日简报（AI 精选中英科技/AI 资讯）
# --------------------------------------------------------------------------- #
HORIZON_BASE = "https://thysrael.github.io/Horizon"
ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}


def _parse_horizon_digest(html: str, digest_url: str, date_str: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    rows, category = [], ""
    for el in soup.find_all(["h2", "h3"]):
        if el.name == "h2":
            category = el.get_text(" ", strip=True)[:40]
            continue
        a = el.find("a", href=True)
        if not a or not a["href"].startswith("http"):
            continue
        head = el.get_text(" ", strip=True)
        title = re.sub(r"⭐️?\s*[\d.]+\s*/\s*10", "", a.get_text(" ", strip=True)).strip()
        if not title:
            continue
        sm = re.search(r"([\d.]+)\s*/\s*10", head)
        score = float(sm.group(1)) if sm else 0.0
        desc, extra_ctx = "", ""
        sib = el.find_next_sibling()
        while sib and sib.name not in ("h2", "h3"):
            txt = sib.get_text(" ", strip=True)
            if txt and not desc and len(txt) > 20 and not re.match(
                r"^(telegram|hackernews|reddit|twitter|x|github|rss|web)\b", txt, re.I
            ):
                desc = txt
            elif txt.startswith("「") and len(txt) > 30 and not extra_ctx:
                extra_ctx = txt
            sib = sib.find_next_sibling()
        description = (desc + (" " + extra_ctx if extra_ctx else ""))[:300]
        rows.append({
            "external_id": a["href"].split("#")[0].strip("/"),
            "title": title[:180],
            "description": description,
            "url": a["href"].split("#")[0],
            "tool": f"Horizon · {category}" if category else "Horizon 精选",
            "points": int(score * 10),
            "date": date_str,
            "extra": {"score": score, "digest": digest_url, "category": category},
        })
    return rows


def adapter_horizon_digest() -> list[dict]:
    """Horizon Daily 中文每日简报：从 Atom feed 与归档页提取 AI 精选资讯（含评分与中文摘要）。"""
    docs: dict[str, tuple[str, str]] = {}  # digest_url -> (html, date)
    try:
        root = ET.fromstring(C.fetch(f"{HORIZON_BASE}/feed.xml"))
        for e in root.findall("a:entry", ATOM_NS):
            title = e.findtext("a:title", default="", namespaces=ATOM_NS)
            if "(ZH)" not in title:
                continue
            link = e.find("a:link", ATOM_NS)
            content = e.find("a:content", ATOM_NS)
            if link is None or content is None or not content.text:
                continue
            date_str = e.findtext("a:updated", default="", namespaces=ATOM_NS)[:10]
            docs[link.get("href", "")] = (content.text, date_str)
    except (ET.ParseError, OSError, ValueError):
        pass

    # 补充首页列出的近 20 期中文简报（feed.xml 仅含最新 10 期）
    try:
        home = BeautifulSoup(C.fetch(f"{HORIZON_BASE}/"), "html.parser")
        links = []
        for a in home.select("a[href*='summary-zh.html']"):
            href = urljoin(HORIZON_BASE + "/", a["href"])
            if href not in docs and href not in links:
                links.append(href)
        for href in links[:10]:
            dm = re.search(r"/(\d{4})/(\d{2})/(\d{2})/", href)
            date_str = "-".join(dm.groups()) if dm else ""
            try:
                docs[href] = (C.fetch(href), date_str)
            except Exception:
                continue
    except Exception:
        pass

    by_url: dict[str, dict] = {}
    for digest_url, (html, date_str) in docs.items():
        for row in _parse_horizon_digest(html, digest_url, date_str):
            old = by_url.get(row["url"])
            if old is None or date_str > old["date"] or (date_str == old["date"] and row["points"] > old["points"]):
                by_url[row["url"]] = row
    out = sorted(by_url.values(), key=lambda r: (r["date"], r["points"]), reverse=True)
    return _rank(out)


# --------------------------------------------------------------------------- #
# 开源榜 kaiyuanbang.cn（中文解读 + GitHub 数据同步）
# --------------------------------------------------------------------------- #
KYB_BASE = "https://kaiyuanbang.cn"


def _kyb_stat(art, label: str) -> str:
    for box in art.select(".ornav-repo-stats > span"):
        if label in box.get_text(" ", strip=True):
            strong = box.find("strong")
            return strong.get_text(" ", strip=True) if strong else ""
    return ""


def adapter_kaiyuanbang(slug: str = "new", pages: int = 3) -> list[dict]:
    """开源榜中文榜单：中文标题/解读 + 真实 GitHub 仓库链接与星数。"""
    url = f"{KYB_BASE}/zh-cn/rankings/{slug}.html"
    out = []
    for page in range(1, pages + 1):
        purl = url if page == 1 else f"{url}?page={page}"
        try:
            soup = BeautifulSoup(C.fetch(purl), "html.parser")
        except Exception:
            break
        arts = soup.select("article.ornav-repo")
        if not arts:
            break
        out.extend(_parse_kyb_page(arts))
    return _rank(out)


def _parse_kyb_page(arts) -> list[dict]:
    out = []
    for art in arts:
        h = art.select_one(".ornav-repo-main h3 a[href]")
        if not h:
            continue
        title = h.get_text(" ", strip=True)
        repo = ""
        meta = art.select_one(".ornav-repo-meta")
        if meta:
            spans = meta.find_all("span", recursive=False)
            if spans:
                repo = spans[0].get_text(" ", strip=True)
        if not title or not repo or "/" not in repo:
            continue
        rk = art.select_one(".ornav-rank")
        try:
            rank = int(re.sub(r"\D", "", rk.get_text()) or 0) if rk else 0
        except ValueError:
            rank = 0
        p = art.select_one(".ornav-repo-main p")
        desc = re.sub(r"\s+", " ", p.get_text(" ", strip=True))[:300] if p else ""
        img = art.select_one(".ornav-repo-icon img[src]")
        out.append({
            "external_id": repo.lower(),
            "title": title,
            "description": desc or f"{repo} · 中文开源项目解读",
            "url": f"https://github.com/{repo}",
            "tool": art.get("data-repo-language") or "GitHub",
            "stars": _kyb_stat(art, "Stars"),
            "rank": rank or len(out) + 1,
            "date": _kyb_stat(art, "创建于"),
            "image": (img.get("src") or "").strip() if img else "",
            "extra": {
                "repo": repo,
                "category": art.get("data-repo-category") or "",
                "forks": _kyb_stat(art, "Forks"),
                "detail": urljoin(KYB_BASE + "/", h["href"]),
            },
        })
    return _rank(out)


FUN_ATLAS = [
    ("Human Archive 人类档案", "https://1in8b.link/?lang=zh",
     "撕开像素卡包收集跨越历史的人物故事卡，每天零点更新 3 张主题卡，可把卡当礼物送给朋友、双方各留一张；免注册，图鉴支持 JSON 备份恢复", "开包收集"),
    ("1 in 100 Billion · 1000亿分之一", "https://eric-thy.github.io/100bcards/",
     "从地球历史全部人类中抽卡：像素头像 + 五维雷达图，按稀有度归档图鉴，含市场、奖杯、等级、礼物与存档导入导出，无构建无网络请求", "开包收集"),
    ("旅行奶蛙", "https://neta.art/explore/work/zh/milk-frog-postcard",
     "320×180 像素小屋里采收钱草，送奶油黄奶蛙出门旅行，带回横跨 16 个展厅的 94 件名画奶蛙版再创作、亲笔信与明信片，逐张填满图鉴", "图鉴收集"),
    ("像素星图 Pixel Atlas", "https://pixelatlas.org/",
     "140 万张 16×16 像素素材按颜色铺在一张可缩放地图上，缩到最小合拢成星球；支持 6,194 个主题与色值搜索，还有 5 个主题世界和共创工坊", "像素地图"),
    ("Isometric Cities", "https://isometriccities.com/",
     "45 国 117 城的 157 张等距像素城市地图目录，出自 127 位独立作者；目录本身放在世界地图上，另有像素地标、城市建造器与每日地标测验", "像素地图"),
    ("Furgoblin Pixel Cats", "https://purrcival.com/furgoblin-pixel-cats/",
     "1 分钟捏一只像素猫，下载卡片或 GIF，投稿后可能成为带编号的官方收藏卡；点猫还能听它说话，免注册", "猫咪图鉴"),
    ("ILLUST GACHA", "https://rinkaillust.com/illust-gacha/?lang=en",
     "每天免费抽一张原创角色 Rinka 的 AI 插画卡，按 N / R / SR / SSR 稀有度收进卡册，周末与每月 23 日可加抽", "开包收集"),
    ("Petdex", "https://petdex.dev/",
     "1,800+ 只社区贡献的动画像素宠物图鉴，按角色/生物/物体与标签筛选，还能用一句描述 AI 孵化新宠物", "图鉴收集"),
    ("Tinyworlds", "https://tinyworlds.co/",
     "用代码根据 OpenStreetMap 等开放数据生成的等距像素微缩城市，纽约五区按真实楼高还原，每座城市都能免费在线漫游", "像素地图"),
    ("CarDOSgraphy", "https://lab.mektxt.com/cardosgraphy/",
     "把雅加达、东京、纽约等 12 座真实城市做成 DOS 时代像素地图，各城按自己的时钟入夜、下雨、跑车船，可切换 6 套调色板与图层", "像素地图"),
    ("InternetTiles", "https://internettiles.com/",
     "200×200 共 40,000 格的协作像素地图，可认领坐标、上传作品或动图并链回自己的站点博客，像 GeoCities 时代的独立网首页", "像素地图"),
    ("Floor796", "https://floor796.com/",
     "一整层空间站的等轴测像素动画，几百个房间塞满动漫/游戏/电影梗彩蛋，角色全在动，点一下能看出处，一个人画了八年，自带编辑器", "像素探索"),
    ("WebNeko", "https://webneko.net/",
     "几十种粉丝绘制的像素猫在网页里追你的鼠标，点一下开始追、再点停下，也能一键嵌入自己的网站", "猫咪互动"),
    ("Geo-Masters", "https://alsarem.itch.io/geo-masters",
     "把法国、比利时、德国、美国的 65,655 个真实城镇做成收集卡，人口越少越稀有；每 10 分钟一包 5 张，按地区填图鉴，还能交易与决斗", "开包收集"),
    ("不可不玩", "https://bukebuwan.com/all",
     "中文独立创意站精选目录，166 个网站与工具，带地图、像素、模拟、沙雕等标签（Floor796、熊猫人类研究员、EBI TANK、ICQR Magic Tree 等）", "趣站目录"),
    ("有趣的家", "https://youquhome.com/",
     "独立开发者自荐趣站流，每日更新，1cat 作者本人也曾在此自荐像素猫图鉴，适合蹲新站", "趣站目录"),
    ("Pencil Bloom", "https://www.unwindkit.com/pencil-bloom",
     "用鼠标或手指画圈削彩色铅笔，削下来的木屑会卷成玫瑰、小树或孔雀，还能收藏进画册保存成图片", "治愈解压"),
    ("暖心一句", "https://bukebuwan.com/nuan-xin-yi-ju",
     "随机一条暖心治愈的句子，给生活一点温柔，可一键换一句或复制", "治愈解压"),
    ("Unwind Kit", "https://www.unwindkit.com/",
     "免费在线解压小游戏与指尖玩具合集：削铅笔开花、洗车、捏泡泡、猫猫合成，无需下载注册", "趣站目录"),
    ("Cat cursor（原版 · 付费）", "https://www.catcursor.space/",
     "把桌面鼠标指针换成一只会跟随、挥爪、打滚、打呼噜的小猫，可改颜色和尺寸、可选音效；$5 一次性买断（Windows/Mac/Linux），原版未开源，网页试玩在 cat-cursor-xi.vercel.app", "猫咪互动"),
    ("Cat Cursor 开源版 · brocketdesign", "https://github.com/brocketdesign/cat-cursor",
     "受 bitan paul 的 Cat Cursor 概念启发的开源复刻：macOS/Windows 菜单栏应用，鼠标变成会跑的猫/狐狸/兔子，可自定义毛色五官配件，不联网不申请权限，C# + Swift 可自行构建", "开源桌宠"),
    ("cat-cursor 开源版 · enorsona", "https://github.com/enorsona/cat-cursor",
     "Rust 重写的跨平台开源猫光标：参考 Cat Cursor 的 16 个动画片段，支持 Linux Hyprland / macOS / Windows，3D 骨骼姿态与 wgpu 透明合成，鼠标穿透不影响原应用", "开源桌宠"),
]


def adapter_fun_atlas() -> list[dict]:
    """手工精选的「1cat 同类」有趣图鉴 / 开包 / 像素探索站点。"""
    return [
        {
            "title": title,
            "url": url,
            "description": desc,
            "tool": tool,
            "external_id": url.split("//", 1)[-1].rstrip("/"),
            "rank": i,
            "points": 1000 - i * 10,
            "date": "2026-12-26",
            "extra": {"category": tool},
        }
        for i, (title, url, desc, tool) in enumerate(FUN_ATLAS, 1)
    ]


def adapter_bukebuwan() -> list[dict]:
    """自动枚举「不可不玩」全部收录目录：中文标题 + 中文简介，随站点更新持续扩充。"""
    soup = BeautifulSoup(C.fetch("https://bukebuwan.com/all"), "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        title = " ".join(a.get_text(" ", strip=True).split())
        if not title or len(title) > 90 or title in ("首页", "全部", "每日一网", "合集", "不可不玩"):
            continue
        is_own = "bukebuwan.com" in href
        if href.startswith("http") and not is_own:
            url = href
        elif is_own and ("/play/" in href or re.search(r"bukebuwan\.com/[a-z0-9-]+/?$", href)):
            url = urljoin("https://bukebuwan.com/", href)
        else:
            continue
        if url in seen:
            continue
        seen.add(url)
        sib = a.find_next_sibling("div")
        desc = " ".join(sib.get_text(" ", strip=True).split()) if sib else ""
        if len(desc) < 6:
            continue
        out.append({
            "title": title, "url": url, "description": desc[:400],
            "tool": "不可不玩", "external_id": url.split("//", 1)[-1].rstrip("/"),
            "points": 900 - len(out), "date": "2026-12-26",
            "extra": {"category": "创意趣站", "directory": "bukebuwan"},
        })
    return _rank(out)


def adapter_unwindkit_fun() -> list[dict]:
    """自动枚举 Unwind Kit 的趣味网站精选目录：emoji + 英文名 + 一句话玩法。"""
    soup = BeautifulSoup(C.fetch("https://www.unwindkit.com/fun"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a.fun-list-card[href]"):
        href = a["href"].strip()
        if href.startswith("http"):
            url = href
        elif href.startswith("/"):
            url = urljoin("https://www.unwindkit.com", href)
        else:
            continue
        if url in seen:
            continue
        seen.add(url)
        icon = a.select_one(".fun-card-icon")
        title_el = a.select_one(".fun-card-title")
        action_el = a.select_one(".fun-card-action")
        if not title_el:
            continue
        emoji = icon.get_text(" ", strip=True) if icon else ""
        title = " ".join(title_el.get_text(" ", strip=True).split())
        action = " ".join(action_el.get_text(" ", strip=True).split()) if action_el else ""
        if emoji:
            title = f"{emoji} {title}"
        out.append({
            "title": title, "url": url,
            "description": action or "来自 Unwind Kit 精选趣味网站目录",
            "tool": "Unwind Kit", "external_id": url.split("//", 1)[-1].rstrip("/"),
            "points": 800 - len(out), "date": "2026-12-26",
            "extra": {"category": "趣味互动", "directory": "unwindkit"},
        })
    return _rank(out)


def adapter_unwindkit_toys() -> list[dict]:
    """自动枚举 Unwind Kit 站内解压小游戏（每次更新首页目录都会带来新玩具）。"""
    soup = BeautifulSoup(C.fetch("https://www.unwindkit.com/"), "html.parser")
    known = {"/", "/fun", "/fidget", "/about", "/partnerships", "/privacy",
             "/contact", "/terms", "/games", "/curated"}
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href.startswith("/") or href in known or "/" in href.strip("/"):
            continue
        title = " ".join(a.get_text(" ", strip=True).split())
        if not title or len(title) > 50 or title in seen:
            continue
        seen.add(title)
        out.append({
            "title": title, "url": urljoin("https://www.unwindkit.com", href),
            "description": "Unwind Kit 在线解压小游戏 / 指尖玩具，免下载免注册，打开即玩",
            "tool": "Unwind Kit 玩具", "external_id": "unwindkit" + href,
            "points": 700 - len(out), "date": "2026-12-26",
            "extra": {"category": "解压小玩具", "directory": "unwindkit-toys"},
        })
    return _rank(out)


YQH_API = "https://youquhome.com/wp-json/wp/v2"
YQH_SKIP = ("youquhome.com", "qq.com", "discord", "weixin", "weibo", "bit.ly")


def adapter_youquhome(pages: int = 30, board: str = "趣站全库") -> list[dict]:
    """有趣网址之家公开 REST API：中文标题 + 中文简介 + 「传送门」目标站点，持续每日更新。"""
    try:
        cat_raw = json.loads(C.fetch(f"{YQH_API}/categories?per_page=50&_fields=id,name,count"))
        cats = {c["id"]: c["name"] for c in cat_raw}
    except Exception:
        cats = {}
    out, seen, empty = [], set(), 0
    for page in range(1, pages + 1):
        url = (f"{YQH_API}/posts?per_page=100&page={page}"
               "&_fields=id,date,title,excerpt,content,categories")
        posts = None
        for attempt in range(3):
            try:
                posts = json.loads(C.fetch(url))
                break
            except Exception:
                time.sleep(0.4 * (attempt + 1))
        if not isinstance(posts, list) or not posts:
            empty += 1
            if empty >= 3:
                break
            continue
        empty = 0
        for p in posts:
            soup = BeautifulSoup(p.get("content", {}).get("rendered", ""), "html.parser")
            paras = soup.find_all("p")
            link = ""
            for para in paras:
                if "传送门" in para.get_text():
                    for a in para.find_all("a", href=True):
                        href = a["href"].strip()
                        if href.startswith("http") and not any(s in href for s in YQH_SKIP):
                            link = href
                            break
                    if not link:
                        m = re.search(r"https?://[^\s<>\"']+", para.get_text())
                        if m and not any(s in m.group(0) for s in YQH_SKIP):
                            link = m.group(0)
                    break
            if not link:
                continue
            key = link.split("//", 1)[-1].rstrip("/").lower()
            if key in seen:
                continue
            seen.add(key)
            title = html.unescape(BeautifulSoup(p.get("title", {}).get("rendered", ""), "html.parser").get_text(" ", strip=True))
            desc = html.unescape(BeautifulSoup(p.get("excerpt", {}).get("rendered", ""), "html.parser").get_text(" ", strip=True))
            desc = re.sub(r"\s*\[(?:&hellip;|…|\.\.\.)\]\s*$|\s*…\s*$", "", desc).strip()
            if paras and len(" ".join(paras[0].get_text(" ", strip=True).split())) > len(desc):
                desc = " ".join(paras[0].get_text(" ", strip=True).split())[:300]
            desc = re.sub(r"\s*传送门.*$", "", desc).strip()
            cids = p.get("categories") or []
            cat = cats.get(cids[0], "趣站") if cids else "趣站"
            out.append({
                "title": title, "url": link, "description": desc[:400],
                "tool": cat, "external_id": "yqh-" + key,
                "points": max(100, 3000 - len(out)), "date": (p.get("date") or "")[:10],
                "extra": {"category": cat, "directory": "youquhome", "post": p.get("link", "")},
            })
    return _rank(out)


# --------------------------------------------------------------------------- #
# GitHub 主题搜索发现：按兴趣关键词持续捞开源项目（不依赖榜单是否上榜）
# --------------------------------------------------------------------------- #
GH_TOPICS = {
    "cat_cursor": ("猫咪光标", "catcursor in:name,description,readme"),
    "desktop_pet": ("桌面宠物", "desktop pet in:name,description"),
    "pixel_cat": ("像素猫与宠物", '"pixel cat" in:name,description'),
    "creative_coding": ("创意编程", '"creative coding" in:name,description'),
    "interactive_atlas": ("互动地图图鉴", '"interactive atlas" in:name,description'),
    "web_toy": ("网页小玩具", '"web toy" OR "interactive toy" in:name,description'),
    "ai_extension": ("AI 浏览器扩展", '"browser extension" AI in:name,description'),
    "generative_art": ("生成艺术", '"generative art" in:name,description'),
    "vibe_coding": ("Vibe Coding 创意", '"vibe coding" in:name,description'),
    "ai_playground": ("AI Agent 实验场", '"AI agent" playground in:name,description'),
}
_LAST_GH_SEARCH = 0.0


def _gh_search(query: str, per_page: int = 25) -> list[dict]:
    """GitHub Search API，未认证 10 次/分钟；有 GITHUB_TOKEN 时自动提速。"""
    global _LAST_GH_SEARCH
    gap = 2.0 if os.getenv("GITHUB_TOKEN") else 6.5
    wait = gap - (time.time() - _LAST_GH_SEARCH)
    if wait > 0:
        time.sleep(wait)
    headers = dict(_GH_HEADERS)
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    for attempt in range(3):
        r = requests.get(
            "https://api.github.com/search/repositories",
            params={"q": query, "sort": "stars", "order": "desc", "per_page": per_page},
            headers=headers, timeout=15,
        )
        _LAST_GH_SEARCH = time.time()
        if r.status_code in (403, 429) and attempt < 2:
            # 共享出口 IP 偶发限流，短暂退避后重试；仍失败则交给 crawl.run 记录日志
            time.sleep(5 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json().get("items", [])
    return []


def adapter_github_topic(topic_key: str) -> list[dict]:
    """按主题关键词抓 GitHub 开源仓库；已入库 URL 只补榜单快照，不重复建条目。"""
    label, query = GH_TOPICS[topic_key]
    import sqlite3
    con = sqlite3.connect(C.DB_PATH)
    known = {r[0].lower(): r[1] for r in con.execute("SELECT lower(url), id FROM items")}
    ts = C.now_iso()
    out = []
    for d in _gh_search(query):
        url = (d.get("html_url") or "").rstrip("/")
        full = (d.get("full_name") or "").strip()
        if not url or not full:
            continue
        stars = d.get("stargazers_count") or 0
        if stars < 10:
            continue
        lic = (d.get("license") or {}).get("spdx_id") or "未标注"
        desc = (d.get("description") or "").strip()
        row = {
            "external_id": full.lower(),
            "title": full,
            "description": (f"GitHub 主题发现 · {label}｜{desc[:280]}" if desc else f"GitHub 主题发现 · {label}") + f"｜★{stars} · {lic}",
            "url": url,
            "tool": f"GitHub · {label}",
            "stars": _fmt_stars(stars),
            "points": stars,
            "extra": {
                "license": lic, "language": d.get("language") or "",
                "topics": (d.get("topics") or [])[:8], "topic_key": topic_key,
                "homepage": d.get("homepage") or "",
            },
        }
        existing_id = known.get(url.lower())
        if existing_id:
            # 已收录过的仓库：只记录它在本主题榜的出现，避免重复卡片
            con.execute(
                "INSERT OR REPLACE INTO appearances (item_id, board, rank, captured_at) VALUES (?,?,?,?)",
                (existing_id, label, len(out) + 1, ts[:10]),
            )
        else:
            row["rank"] = len(out) + 1
            out.append(row)
    con.commit()
    con.close()
    return out


# --------------------------------------------------------------------------- #
# 全网有趣热度：抖音 / B站 / 微博 / 少数派 / Product Hunt
# --------------------------------------------------------------------------- #
SIXTY_API = "https://60s.viki.moe/v2"


def _60s(endpoint: str) -> list[dict]:
    """60s 开源聚合 API（https://github.com/vikiboss/60s）的公开热榜。"""
    try:
        r = requests.get(SIXTY_API + endpoint, headers=AWW_H, timeout=12)
        r.raise_for_status()
        data = r.json().get("data")
        return data if isinstance(data, list) else []
    except (requests.RequestException, ValueError):
        return []


# 只保留 AI / 创意 / 开源 / 开发工具相关内容，剔除泛新闻、明星与体育八卦
PROJECT_KW = re.compile(
    r"((?<![A-Za-z])AI(?![A-Za-z])|人工智能|大模型|GPT|Claude|Gemini|DeepSeek|AIGC|生成式|开源|GitHub|"
    r"代码|编程|机器人|智能体|Agent|Vibe|Coding|vibecod|MCP|算法|"
    r"独立开发|手搓|搭建|做了一个|做了个|开发了一个|网页工具|创意网站|"
    r"小程序开发|浏览器插件|交互设计|数据可视化|数字人|Codex|Cursor|Python|Rust)",
    re.I,
)


def adapter_douyin_hot() -> list[dict]:
    """抖音热搜中的 AI / 创意 / 技术话题（只收与项目相关，不收新闻八卦）。"""
    raw = _60s("/douyin")
    if not raw:
        try:
            d = requests.get(
                "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/",
                headers=AWW_H, timeout=12,
            ).json()
            raw = [
                {"title": x.get("word") or "", "hot_value": x.get("hot_value") or 0}
                for x in (d.get("word_list") or [])
            ]
        except (requests.RequestException, ValueError):
            raw = []
    out = []
    for d in raw:
        title = (d.get("title") or "").strip()
        if not title or not PROJECT_KW.search(title):
            continue
        hot = int(d.get("hot_value") or 0)
        link = d.get("link") or ("https://www.douyin.com/search/" + quote(title))
        out.append({
            "external_id": "dy-" + C.make_id(title),
            "title": title,
            "description": f"抖音热点 · AI/创意相关 · 热度 {hot:,}" if hot else "抖音热点 · AI/创意相关",
            "url": link,
            "image": d.get("cover") or "",
            "tool": "抖音创意热点",
            "points": hot,
            "date": (d.get("active_time") or "")[:10].replace("/", "-"),
        })
    return _rank(out)


def adapter_bilibili_popular() -> list[dict]:
    """B站热门中的科技 / AI / 创意项目演示（过滤动画、影视与娱乐）。"""
    d = requests.get(
        "https://api.bilibili.com/x/web-interface/popular?ps=50&pn=1",
        headers=AWW_H, timeout=12,
    ).json()
    out = []
    for x in (d.get("data") or {}).get("list") or []:
        title = (x.get("title") or "").strip()
        bvid = x.get("bvid") or ""
        desc = (x.get("desc") or "").strip()[:260]
        cat = (x.get("tname") or "").strip()
        # 只按标题判定，避免视频简介里的泛标签（如 "ai动画" 话题词）带入无关娱乐内容
        if not title or not bvid or not PROJECT_KW.search(title):
            continue
        stat = x.get("stat") or {}
        view = int(stat.get("view") or 0)
        owner = ((x.get("owner") or {}).get("name") or "").strip()
        bits = [f"B站热门 · {cat}" if cat else "B站热门"]
        if owner:
            bits.append("UP：" + owner)
        if view:
            bits.append(f"播放 {view:,}")
        pub = x.get("pubdate") or 0
        pic = (x.get("pic") or "").replace("http://", "https://")
        out.append({
            "external_id": "bili-" + bvid,
            "title": title,
            "description": (desc + "｜" if desc else "") + " · ".join(bits),
            "url": x.get("short_link_v2") or f"https://www.bilibili.com/video/{bvid}",
            "image": pic,
            "tool": f"B站 · {cat}" if cat else "B站热门",
            "points": view,
            "date": time.strftime("%Y-%m-%d", time.localtime(pub)) if pub else "",
        })
    return _rank(out)


def adapter_github_fresh() -> list[dict]:
    """GitHub 近 90 天新建、≥100 星的 AI / 创意项目（按热度捞新作）。"""
    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - 90 * 86400))
    rows = _gh_search(f'created:>={since} stars:>=100 "AI" in:name,description', per_page=40)
    out = []
    for d in rows:
        full = (d.get("full_name") or "").strip()
        url = (d.get("html_url") or "").rstrip("/")
        if not full or not url:
            continue
        stars = d.get("stargazers_count") or 0
        lic = (d.get("license") or {}).get("spdx_id") or "未标注"
        desc = (d.get("description") or "").strip()
        out.append({
            "external_id": full.lower(),
            "title": full,
            "description": (f"GitHub 近期高星新作｜{desc[:280]}" if desc else "GitHub 近期高星新作")
                           + f"｜★{stars} · {lic}",
            "url": url,
            "tool": "GitHub 新锐项目",
            "stars": _fmt_stars(stars),
            "points": stars,
            "date": (d.get("created_at") or "")[:10],
            "extra": {
                "license": lic, "language": d.get("language") or "",
                "topics": (d.get("topics") or [])[:8], "fresh": True,
            },
        })
    return _rank(out)


def adapter_juejin_ai() -> list[dict]:
    """掘金热榜中的 AI 创意 / 开源项目实战文章。"""
    d = requests.get(
        "https://api.juejin.cn/content_api/v1/content/article_rank?category_id=1&type=hot",
        headers=AWW_H, timeout=12,
    ).json()
    out = []
    for it in d.get("data") or []:
        c = it.get("content") or {}
        title = (c.get("title") or "").strip()
        if not title or not PROJECT_KW.search(title) or re.search(r"(融资|加班|回不去了|为什么还要|裁员|失业|薪资|面试|吐槽)", title, re.I):
            continue
        cid = str(c.get("content_id") or "")
        if not cid:
            continue
        author = ((c.get("author") or {}).get("name") or "").strip()
        brief = (c.get("brief") or "").strip()[:260]
        out.append({
            "external_id": "juejin-" + cid,
            "title": title,
            "description": (brief + "｜" if brief else "") + "掘金创意热榜" + (f" · {author}" if author else ""),
            "url": f"https://juejin.cn/post/{cid}",
            "image": c.get("cover") or "",
            "tool": "掘金创意",
            "points": int(((c.get("author") or {}).get("digg_count") or c.get("digg_count") or 0)) or 0,
            "date": time.strftime("%Y-%m-%d", time.localtime(int(c.get("ctime") or 0) / 1000))
                    if c.get("ctime") else "",
        })
    return _rank(out)


def adapter_sspai() -> list[dict]:
    """少数派：好玩的工具、App 与数字生活创意。"""
    d = requests.get(
        "https://sspai.com/api/v1/article/index/page/get?limit=20&offset=0&type=2",
        headers=AWW_H, timeout=12,
    ).json()
    out = []
    for p in d.get("data") or []:
        title = (p.get("title") or "").strip()
        if not title:
            continue
        author = ((p.get("author") or {}).get("nickname") or "").strip()
        banner = (p.get("banner") or "").strip()
        image = ("https://cdnfile.sspai.com/" + banner) if banner and not banner.startswith("http") else banner
        desc = re.sub(r"<[^>]+>", "", p.get("summary") or "").strip()[:300]
        out.append({
            "external_id": "sspai-" + str(p.get("id") or C.make_id(title)),
            "title": title,
            "description": (desc + "｜" if desc else "") + ("少数派 · " + author if author else "少数派"),
            "url": f"https://sspai.com/post/{p.get('id')}",
            "image": image,
            "tool": "少数派",
            "points": int(p.get("like_count") or 0),
        })
    return _rank(out)


def adapter_producthunt() -> list[dict]:
    """Product Hunt Atom：每日新产品与 AI 创意项目。"""
    xml = requests.get("https://www.producthunt.com/feed", headers=AWW_H, timeout=12).text
    root = ET.fromstring(xml)
    ns = "{http://www.w3.org/2005/Atom}"
    out = []
    for e in root.findall(ns + "entry"):
        title = (e.findtext(ns + "title") or "").strip()
        link_el = e.find(ns + "link")
        url = (link_el.get("href") or "").strip() if link_el is not None else ""
        if not title or not url:
            continue
        content = e.findtext(ns + "content") or ""
        soup = BeautifulSoup(content, "html.parser")
        img = soup.select_one("img[src]")
        desc = soup.get_text(" ", strip=True)[:300]
        out.append({
            "external_id": "ph-" + C.make_id(url),
            "title": title,
            "description": (desc or "Product Hunt 新品") + "｜Product Hunt",
            "url": url,
            "image": img["src"] if img and img.get("src", "").startswith("http") else "",
            "tool": "Product Hunt",
            "date": (e.findtext(ns + "published") or "")[:10],
        })
    return _rank(out)


# --------------------------------------------------------------------------- #
# 海外资源整合： MicroLaunch / Codrops / Land-book / SiteInspire / DEV / HN Best
# --------------------------------------------------------------------------- #
def adapter_microlaunch() -> list[dict]:
    """MicroLaunch：海外独立产品首发榜，含一句话介绍与分类。"""
    r = requests.get("https://microlaunch.net/", headers=AWW_H, timeout=14)
    soup = BeautifulSoup(r.text, "html.parser")
    out, seen = [], set()
    for a in soup.select("a[aria-label='Visit Website'][href]"):
        url = a["href"].split("?ref=")[0].strip()
        if url in seen or not url.startswith("http"):
            continue
        box = a
        for _ in range(14):
            if box and box.get("id") and not box.get("id", "").startswith(("trigger", "headlessui-")):
                break
            box = box.parent if box else None
        if not box or not box.get("id") or box.get("id", "").startswith(("trigger", "headlessui-")):
            continue
        parts = [x.strip() for x in box.get_text("|", strip=True).split("|") if x.strip()]
        usable = [p for p in parts[:8] if p not in ("#", "Visit Website", "More about") and not p.isdigit()]
        if not usable:
            continue
        seen.add(url)
        title = usable[0]
        desc = usable[1] if len(usable) > 1 else "MicroLaunch 新品首发"
        img = box.select_one("img[src]")
        out.append({
            "external_id": "ml-" + C.make_id(url),
            "title": title[:120],
            "description": (desc[:280] + "｜MicroLaunch") if desc else "MicroLaunch 新品首发",
            "url": url,
            "image": img["src"] if img and img.get("src", "").startswith("http") else "",
            "tool": "MicroLaunch",
        })
    return _rank(out)


def adapter_codrops() -> list[dict]:
    """Codrops：创意前端交互 Demo 与实验作品（WordPress 公开 REST API）。"""
    d = requests.get(
        "https://tympanus.net/codrops/wp-json/wp/v2/posts?per_page=20&_embed=1",
        headers=AWW_H, timeout=14,
    ).json()
    out = []
    for p in d:
        title = BeautifulSoup(p.get("title", {}).get("rendered", ""), "html.parser").get_text(" ", strip=True)
        if not title:
            continue
        excerpt = BeautifulSoup(p.get("excerpt", {}).get("rendered", ""), "html.parser").get_text(" ", strip=True)
        media = (p.get("_embedded") or {}).get("wp:featuredmedia") or [{}]
        image = (media[0] or {}).get("source_url") or ""
        cats = (p.get("_embedded") or {}).get("wp:term") or [[]]
        cat = ""
        for group in cats:
            if group and group[0].get("name"):
                cat = group[0]["name"]
                break
        out.append({
            "external_id": "codrops-" + str(p.get("id") or C.make_id(title)),
            "title": title[:150],
            "description": (excerpt[:280] + "｜" if excerpt else "") + "Codrops" + (f" · {cat}" if cat else ""),
            "url": p.get("link") or "",
            "image": image,
            "tool": "Codrops",
            "date": (p.get("date") or "")[:10],
        })
    return _rank(out)


def adapter_landbook() -> list[dict]:
    """Land-book：全球创意网页设计画廊。"""
    r = requests.get("https://land-book.com/", headers=AWW_H, timeout=14)
    soup = BeautifulSoup(r.text, "html.parser")
    out, seen = [], set()
    for a in soup.select("a[data-analytics-link-type='visit_button'][href]"):
        url = a["href"].split("?ref=")[0].strip()
        if url in seen or not url.startswith("http"):
            continue
        seen.add(url)
        box = a
        for _ in range(6):
            if box and (box.select_one("img[src]") or box.select_one("h2,h3,h4")):
                break
            box = box.parent if box else None
        img = box.select_one("img[src]") if box else None
        h = box.select_one("h2,h3,h4") if box else None
        title = (h.get_text(" ", strip=True) if h else "") or (img.get("alt", "").strip() if img else "") or urlparse(url).netloc
        out.append({
            "external_id": "lb-" + C.make_id(url),
            "title": title[:120],
            "description": "Land-book 创意网页设计精选",
            "url": url,
            "image": img["src"] if img and img.get("src", "").startswith("http") else "",
            "tool": "Land-book",
        })
    return _rank(out)


def adapter_siteinspire() -> list[dict]:
    """SiteInspire：海外创意网站目录。"""
    r = requests.get("https://www.siteinspire.com/", headers=AWW_H, timeout=14)
    soup = BeautifulSoup(r.text, "html.parser")
    out, seen = [], set()
    for a in soup.select("a[aria-label^='Visit '][href^='http']"):
        href = a.get("href", "")
        url = href.split("?ref=")[0].split("?utm_")[0].strip()
        if "siteinspire" in url or url in seen or not url.startswith("http"):
            continue
        seen.add(url)
        title = re.sub(r"^Visit\s+|\s+website$", "", a.get("aria-label", "")).strip() or urlparse(url).netloc
        box = a
        for _ in range(6):
            if box and box.select_one("img[src]"):
                break
            box = box.parent if box else None
        img = box.select_one("img[src]") if box else None
        out.append({
            "external_id": "si-" + C.make_id(url),
            "title": title[:120],
            "description": "SiteInspire 创意网站精选",
            "url": url,
            "image": img["src"] if img and img.get("src", "").startswith("http") else "",
            "tool": "SiteInspire",
        })
    return _rank(out)


def adapter_devto() -> list[dict]:
    """DEV Community：海外开发者实战项目与工具文章。"""
    d = requests.get(
        "https://dev.to/api/articles?top=7&per_page=30",
        headers=AWW_H, timeout=14,
    ).json()
    out = []
    for a in d:
        title = (a.get("title") or "").strip()
        url = (a.get("url") or "").strip()
        if not title or not url:
            continue
        tags = ", ".join((a.get("tag_list") or [])[:4])
        out.append({
            "external_id": "devto-" + str(a.get("id") or C.make_id(url)),
            "title": title[:150],
            "description": ((a.get("description") or "").strip()[:260] + "｜" if a.get("description") else "")
                           + "DEV Community" + (f" · {tags}" if tags else ""),
            "url": url,
            "image": a.get("cover_image") or "",
            "tool": "DEV",
            "points": int(a.get("public_reactions_count") or 0),
            "date": (a.get("published_at") or "")[:10],
        })
    return _rank(out)


def adapter_hn_best() -> list[dict]:
    """Hacker News Best：海外技术圈最佳项目与创意讨论（Firebase 公开 API）。"""
    from concurrent.futures import ThreadPoolExecutor
    ids = requests.get(
        "https://hacker-news.firebaseio.com/v0/beststories.json", timeout=12
    ).json()[:30]

    def one(sid):
        try:
            return requests.get(
                f"https://hacker-news.firebaseio.com/v0/item/{sid}.json", timeout=8
            ).json() or {}
        except (requests.RequestException, ValueError):
            return {}

    with ThreadPoolExecutor(max_workers=8) as pool:
        stories = list(pool.map(one, ids))
    out = []
    for s in stories:
        title = (s.get("title") or "").strip()
        url = (s.get("url") or "").strip()
        if not title or not url:
            continue  # 只要带外链的项目/作品，剔除纯讨论与闲聊
        if not (PROJECT_KW.search(title) or re.search(r"github\.com|vercel\.app|netlify\.app|/demo|showhn", url, re.I)):
            continue
        out.append({
            "external_id": "hnbest-" + str(s.get("id")),
            "title": title[:150],
            "description": f"Hacker News Best · {s.get('score') or 0} points · by {s.get('by') or ''}",
            "url": url,
            "tool": "Hacker News",
            "points": int(s.get("score") or 0),
            "date": time.strftime("%Y-%m-%d", time.localtime(s.get("time") or time.time())),
        })
    out.sort(key=lambda x: -x["points"])
    return _rank(out)


EXTRA_ADAPTERS = {
    **{f"gh_topic:{k}": ("GitHub 主题发现", v[0], (lambda kk=k: adapter_github_topic(kk))) for k, v in GH_TOPICS.items()},
    "microlaunch": ("MicroLaunch", "海外新品首发", adapter_microlaunch),
    "codrops": ("Codrops", "创意交互作品", adapter_codrops),
    "landbook": ("Land-book", "海外网页灵感", adapter_landbook),
    "siteinspire": ("SiteInspire", "海外创意网站", adapter_siteinspire),
    "devto": ("DEV Community", "开发者实战", adapter_devto),
    "github_fresh": ("GitHub 新锐项目", "近期高星新作", adapter_github_fresh),
    "juejin_ai": ("掘金创意", "开发者热作", adapter_juejin_ai),
    "douyin_hot": ("抖音创意热点", "AI 创意热点", adapter_douyin_hot),
    "bilibili_popular": ("B站热门", "AI 与创意热榜", adapter_bilibili_popular),
    "sspai": ("少数派", "效率与工具", adapter_sspai),
    "producthunt": ("Product Hunt", "Product Hunt 热榜", adapter_producthunt),
    "fun_atlas": ("有趣图鉴", "1cat 同类精选", adapter_fun_atlas),
    "youquhome": ("有趣网址之家", "趣站全库", lambda: adapter_youquhome(30, "趣站全库")),
    "youquhome_daily": ("有趣网址之家", "每日趣站新收录", lambda: adapter_youquhome(1, "每日趣站新收录")),
    "bukebuwan": ("不可不玩目录", "全部收录", adapter_bukebuwan),
    "unwindkit_fun": ("Unwind Kit", "趣味网站精选", adapter_unwindkit_fun),
    "unwindkit_toys": ("Unwind Kit", "解压小玩具", adapter_unwindkit_toys),
    "kaiyuanbang:new": ("开源榜", "新锐开源", lambda: adapter_kaiyuanbang("new")),
    "kaiyuanbang:today": ("开源榜", "今日热门开源", lambda: adapter_kaiyuanbang("today")),
    "kaiyuanbang:weekly": ("开源榜", "7 日飙升", lambda: adapter_kaiyuanbang("weekly")),
    "kaiyuanbang:monthly": ("开源榜", "30 日趋势", lambda: adapter_kaiyuanbang("monthly")),
    "kaiyuanbang:ai": ("开源榜", "AI 开源榜", lambda: adapter_kaiyuanbang("ai")),
    "kaiyuanbang:stars": ("开源榜", "Star 总榜", lambda: adapter_kaiyuanbang("stars")),
    "libtv": ("LibTV", "AI 视频作品", adapter_libtv),
    "watcha": ("观猹", "AI 产品库", adapter_watcha),
    "github_trending:daily": ("GitHub Trending", "今日热榜", lambda: adapter_github_trending("daily")),
    "github_trending:weekly": ("GitHub Trending", "本周热榜", lambda: adapter_github_trending("weekly")),
    "github_stars": ("GitHub 高星", "高星新作", adapter_github_stars),
    "gittrend": ("GitTrend", "今日增速", adapter_gittrend),
    "trendshift": ("Trendshift", "实时增速", adapter_trendshift),
    "repotrending": ("RepoTrending", "今日趋势", adapter_repotrending),
    "ossbeat": ("OSSbeat", "AI Agent 追踪", adapter_ossbeat),
    "terminaltrove": ("Terminal Trove", "命令行新工具", adapter_terminaltrove),
    "fazier": ("Fazier", "产品发布", adapter_fazier),
    "tinylaunch": ("TinyLaunch", "今日新品", adapter_tinylaunch),
    "betalist": ("BetaList", "今日初创", adapter_betalist),
    "ai_tldr": ("AI/TLDR", "今日发布", adapter_ai_tldr),
    "aibase": ("AIBase", "每日简报", adapter_aibase),
    "indiemaker:weekly": ("AI 独立制造所", "本周新作", adapter_indiemaker_weekly),
    "zm94:stars": ("造梦橱窗", "每日之星", adapter_zm94_stars),
    "w3cay:weekly": ("W3Cay", "有趣周刊", adapter_w3cay_weekly),
    "appinn": ("小众软件", "每日精选", adapter_appinn),
    "lobsters": ("Lobsters", "技术分享", adapter_lobsters),
    "siteinone": ("Site in One", "整站 Prompt", adapter_siteinone),
    "onepagelove": ("One Page Love", "单页设计", adapter_onepagelove),
    "awesome_vibe_sites": ("Awesome Vibe Sites", "AI 网站模板", adapter_awesome_vibe_sites),
    "horizon_digest": ("Horizon 每日简报", "Horizon 精选", adapter_horizon_digest),
}
