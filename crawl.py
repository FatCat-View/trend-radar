#!/usr/bin/env python3
"""Trend Radar 采集器：礼貌抓取多个公开榜单，去重后存入本地 SQLite。

只访问公开页面/RSS，遵守合理限速；不绕过登录或反爬机制。
用法：
    python crawl.py              # 抓取全部已启用数据源
    python crawl.py --only vibetrend
    python crawl.py --only vibetrend,showhn
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE = Path(__file__).resolve().parent
DB_PATH = BASE / "data" / "radar.db"
UA = "TrendRadar/1.0 (local public-leaderboard aggregator; polite rate limit)"
TIMEOUT = 20
PAUSE = 0.6

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": UA, "Accept-Language": "en,zh-CN;q=0.9"})


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def fetch(url: str) -> str:
    r = SESSION.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    # 很多站点不在响应头写 charset，默认 latin-1 会把中文弄乱
    if not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = r.apparent_encoding or "utf-8"
    return r.text


def norm_title(text: str) -> str:
    s = re.sub(r"[\s\W_]+", "", (text or "").lower())
    return s


def content_hash(title: str) -> str:
    return hashlib.sha256(norm_title(title).encode("utf-8")).hexdigest()[:16]


def make_id(url: str) -> str:
    return hashlib.sha1((url or "").strip().encode("utf-8")).hexdigest()[:16]


# --------------------------------------------------------------------------- #
# 数据库
# --------------------------------------------------------------------------- #
def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS items (
            id            TEXT PRIMARY KEY,
            source        TEXT NOT NULL,
            external_id   TEXT NOT NULL,
            title         TEXT NOT NULL,
            description   TEXT DEFAULT '',
            url           TEXT DEFAULT '',
            tool          TEXT DEFAULT '',
            stars         TEXT DEFAULT '',
            points        INTEGER DEFAULT 0,
            date          TEXT DEFAULT '',
            image         TEXT DEFAULT '',
            content_hash  TEXT DEFAULT '',
            first_seen    TEXT NOT NULL,
            last_seen     TEXT NOT NULL,
            extra         TEXT DEFAULT '{}',
            bookmarked    INTEGER DEFAULT 0,
            UNIQUE(source, external_id)
        );
        CREATE INDEX IF NOT EXISTS idx_items_source ON items(source);
        CREATE INDEX IF NOT EXISTS idx_items_hash ON items(content_hash);
        CREATE INDEX IF NOT EXISTS idx_items_seen ON items(last_seen DESC);

        CREATE TABLE IF NOT EXISTS appearances (
            item_id     TEXT NOT NULL,
            board       TEXT NOT NULL,
            rank        INTEGER,
            captured_at TEXT NOT NULL,
            PRIMARY KEY (item_id, board, captured_at),
            FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_app_board ON appearances(board, rank);

        CREATE TABLE IF NOT EXISTS item_tags (
            item_id     TEXT NOT NULL,
            tag         TEXT NOT NULL,
            PRIMARY KEY (item_id, tag),
            FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_item_tags_tag ON item_tags(tag);

        CREATE TABLE IF NOT EXISTS crawl_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            source      TEXT NOT NULL,
            board       TEXT NOT NULL,
            status      TEXT NOT NULL,
            count       INTEGER DEFAULT 0,
            message     TEXT DEFAULT '',
            started_at  TEXT NOT NULL,
            finished_at TEXT NOT NULL
        );
        """
    )
    con.commit()
    con.close()


def save_batch(source: str, board: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    con = sqlite3.connect(DB_PATH)
    ts = now_iso()
    saved = 0
    for row in rows:
        title = (row.get("title") or "").strip()
        if not title:
            continue
        saved += 1
        url = (row.get("url") or "").strip()
        ext = (row.get("external_id") or make_id(url or title)).strip()
        item_id = hashlib.sha1(f"{source}:{ext}".encode("utf-8")).hexdigest()[:16]
        ch = content_hash(title)
        stars = (row.get("stars") or "").strip()
        points = int(row.get("points") or 0)
        extra = json.dumps(row.get("extra") or {}, ensure_ascii=False)

        con.execute(
            """
            INSERT INTO items
              (id, source, external_id, title, description, url, tool, stars,
               points, date, image, content_hash, first_seen, last_seen, extra)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(source, external_id) DO UPDATE SET
              title=excluded.title,
              description=CASE WHEN excluded.description != '' THEN excluded.description ELSE items.description END,
              tool=CASE WHEN excluded.tool != '' THEN excluded.tool ELSE items.tool END,
              stars=CASE WHEN excluded.stars != '' THEN excluded.stars ELSE items.stars END,
              points=MAX(items.points, excluded.points),
              image=CASE WHEN excluded.image != '' THEN excluded.image ELSE items.image END,
              last_seen=excluded.last_seen,
              extra=excluded.extra
            """,
            (
                item_id, source, ext, title, (row.get("description") or "").strip(),
                url, (row.get("tool") or "").strip(), stars, points,
                (row.get("date") or "").strip(), (row.get("image") or "").strip(),
                ch, ts, ts, extra,
            ),
        )
        # 按「天」保存榜单位次快照，避免同一天反复点抓取导致 appearances 无限膨胀
        con.execute(
            "INSERT OR REPLACE INTO appearances (item_id, board, rank, captured_at) VALUES (?,?,?,?)",
            (item_id, board, row.get("rank"), ts[:10]),
        )
    con.commit()
    con.close()
    return saved


def log_run(source: str, board: str, status: str, count: int, message: str, started: str) -> None:
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "INSERT INTO crawl_log (source, board, status, count, message, started_at, finished_at) VALUES (?,?,?,?,?,?,?)",
        (source, board, status, count, message[:500], started, now_iso()),
    )
    con.commit()
    con.close()


# --------------------------------------------------------------------------- #
# Adapters：每个源一个函数，返回统一结构的列表
# --------------------------------------------------------------------------- #
VT_BOARDS = {
    "today": ("https://vibetrend.dev/trending", "今日榜"),
    "week": ("https://vibetrend.dev/trending/week", "本周榜"),
    "month": ("https://vibetrend.dev/trending/month", "本月榜"),
    "rising": ("https://vibetrend.dev/rising", "上升榜"),
}
DATE_RE = re.compile(r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},\s+\d{4}")
STARS_RE = re.compile(r"★\s*([0-9.,]+\s*[kKmM]?)")


def adapter_vibetrend(board_key: str) -> list[dict]:
    url, label = VT_BOARDS[board_key]
    soup = BeautifulSoup(fetch(url), "html.parser")
    out = []
    for li in soup.select("ol li.card"):
        # 第一个 /app/ 链接可能是无文字的缩略图，取有标题的那个
        a = next((x for x in li.select("a[href^='/app/']") if x.get_text(strip=True)), None)
        if not a:
            continue
        name = a.get_text(" ", strip=True)
        href = a.get("href", "")
        desc_el = li.select_one("p")
        rank_el = li.select_one(".font-display")
        try:
            rank = int(re.sub(r"\D", "", rank_el.get_text(strip=True)) or 0)
        except ValueError:
            rank = 0
        tool_a = li.select_one("a[href^='/built-with/']")
        tool = tool_a.get_text(" ", strip=True) if tool_a else ""
        text = li.get_text(" ", strip=True)
        m = STARS_RE.search(text)
        stars = m.group(1).strip() if m else ""
        dm = DATE_RE.search(text)
        date = dm.group(0) if dm else ""
        img = li.select_one("img[src]")
        image = urljoin("https://vibetrend.dev", img["src"]) if img and img.get("src", "").startswith("/") else ""
        out.append({
            "external_id": href.rstrip("/").split("/")[-1],
            "title": name,
            "description": desc_el.get_text(" ", strip=True) if desc_el else "",
            "url": urljoin("https://vibetrend.dev", href),
            "tool": tool,
            "stars": stars,
            "points": rank * -1 if rank else 0,  # 仅用于内部排序，前端用 rank
            "date": date,
            "image": image,
            "rank": rank,
            "board": f"VibeTrend·{label}",
            "extra": {"board_key": board_key},
        })
    return out


def adapter_showhn() -> list[dict]:
    """Show HN 每日 Digest：每个 RSS item 的 description 是一天全部项目列表。"""
    xml = fetch("https://hackernewsrss.com/show.xml")
    root = ET.fromstring(xml)
    out = []
    seen = set()
    for entry in root.findall(".//item"):
        pub = (entry.findtext("pubDate") or "").strip()
        date = pub.split(",")[-1].strip().split(" GMT")[0] if pub else ""
        desc = entry.findtext("description") or ""
        for li in BeautifulSoup(desc, "html.parser").select("li"):
            links = li.select("a[href]")
            if not links:
                continue
            title = links[0].get_text(" ", strip=True)
            url = links[0].get("href", "")
            if not title or url in seen:
                continue
            seen.add(url)
            full = li.get_text(" ", strip=True)
            pm = re.search(r"\((\d[\d,]*)\s+points?", full)
            points = int(pm.group(1).replace(",", "")) if pm else 0
            comments = ""
            for a in links:
                if "news.ycombinator.com/item" in a.get("href", ""):
                    comments = a["href"]
                    break
            ext = make_id(comments or url)
            out.append({
                "external_id": ext,
                "title": title,
                "description": f"Show HN · {points} points" if points else "Show HN",
                "url": url,
                "tool": "",
                "stars": "",
                "points": points,
                "date": date,
                "extra": {"comments": comments},
            })
    out.sort(key=lambda x: -x["points"])
    for i, row in enumerate(out, 1):
        row["rank"] = i
    return out


def adapter_aihot() -> list[dict]:
    soup = BeautifulSoup(fetch("https://aihot.news/hot"), "html.parser")
    out = []
    seen = set()
    for a in soup.select("a[href^='/story/']"):
        href = a["href"]
        if href in seen:
            continue
        seen.add(href)
        text = a.get_text(" ", strip=True)
        # 例："1 研究员称 Claude Opus 静默删除蛋白质序列 + 8 76 热度"
        clean = re.sub(r"^\d+\s+", "", text)
        clean = re.sub(r"\s*\+\s*\d+\s*\d+\s*热度\s*$", "", clean).strip()
        hm = re.search(r"(\d+)\s*热度", text)
        points = int(hm.group(1)) if hm else 0
        rm = re.match(r"(\d+)\s+", text)
        rank = int(rm.group(1)) if rm else 0
        if not clean:
            continue
        out.append({
            "external_id": href.rstrip("/").split("/")[-1],
            "title": clean,
            "description": "AIHOT 热点榜",
            "url": urljoin("https://aihot.news", href),
            "points": points,
            "rank": rank,
        })
    return out


THREEJSAI_BOARDS = {
    "vibe": ("vibe-coding-examples", "Vibe 精选", {"Most-Liked Vibe Coding Examples", "Related Topics"}),
    "3d": ("3d-websites", "3D 网站", {"Latest 3D Websites", "Related Topics"}),
    "creative": ("creative-coding", "创意编程", {"Latest Creative Coding Examples", "Related Topics"}),
    "open": ("open-source", "开源项目", {"Latest Open Source Three.js Projects", "Related Topics"}),
    "games": ("games", "WebGL 游戏", {"Latest WebGL Games", "Related Topics"}),
}


def adapter_threejsai(board_key: str = "vibe") -> list[dict]:
    path, label, skip = THREEJSAI_BOARDS[board_key]
    soup = BeautifulSoup(fetch(f"https://threejsai.com/{path}/"), "html.parser")
    out = []
    seen = set()
    for h in soup.select("h2, h3"):
        title = h.get_text(" ", strip=True)
        if not title or len(title) < 8 or title in seen or title in skip:
            continue
        # 在父容器里找 /daily/ 详情链接、点赞数、日期
        container = h.parent
        for _ in range(3):
            if container and container.select_one("a[href^='/daily/']"):
                break
            container = container.parent if container else None
        if not container:
            continue
        a = container.select_one("a[href^='/daily/']")
        if not a:
            continue
        seen.add(title)
        text = container.get_text(" ", strip=True)
        lm = re.search(r"([\d,]+)\s+\d{4}-\d{2}-\d{2}", text)
        points = int(lm.group(1).replace(",", "")) if lm else 0
        dm = re.search(r"\d{4}-\d{2}-\d{2}", text)
        desc_el = container.select_one("p")
        out.append({
            "external_id": a["href"].strip("/").split("/")[-1],
            "title": title,
            "description": desc_el.get_text(" ", strip=True) if desc_el else f"Three.js AI · {label}",
            "url": urljoin("https://threejsai.com", a["href"]),
            "tool": "Three.js / AI",
            "points": points,
            "date": dm.group(0) if dm else "",
            "board": f"ThreeJS AI·{label}",
            "extra": {"board_key": board_key},
        })
        if len(out) >= 40:
            break
    out.sort(key=lambda x: -x["points"])
    for i, row in enumerate(out, 1):
        row["rank"] = i
    return out


def adapter_awwwards() -> list[dict]:
    soup = BeautifulSoup(fetch("https://www.awwwards.com/websites/sites_of_the_day/"), "html.parser")
    out = []
    seen = set()
    for a in soup.select("a.figure-rollover__link[href^='/sites/']"):
        href = a["href"]
        img = a.select_one("img[alt]")
        title = (a.get("aria-label") or "").strip() or (img.get("alt", "").strip() if img else "")
        if not title or href in seen or len(title) < 2:
            continue
        seen.add(href)
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": title,
            "description": "Awwwards Site of the Day",
            "url": urljoin("https://www.awwwards.com", href),
            "tool": "Awwwards",
        })
        if len(out) >= 30:
            break
    for i, row in enumerate(out, 1):
        row["rank"] = i
    return out


def adapter_gitnova() -> list[dict]:
    soup = BeautifulSoup(fetch("https://gitnova.dev/en/daily"), "html.parser")
    out = []
    seen = set()
    for h in soup.select("h2, h3"):
        name = h.get_text(" ", strip=True)
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name) or name in seen:
            continue
        seen.add(name)
        out.append({
            "external_id": name.lower(),
            "title": name,
            "description": "GitNova Daily Discovery · GitHub 突破项目",
            "url": f"https://github.com/{name}",
            "tool": "GitHub",
        })
    for i, row in enumerate(out, 1):
        row["rank"] = i
    return out


def adapter_vibfolio() -> list[dict]:
    """Vibfolio：人工整理型的 AI 作品墙，含在线预览与构建阶段。"""
    soup = BeautifulSoup(fetch("https://www.vibfolio.com/vibe-coded-projects"), "html.parser")
    out = []
    seen = set()
    for c in soup.select("article.sf-projcard"):
        a = c.select_one("a.sf-projcard__link")
        if not a or a["href"] in seen:
            continue
        seen.add(a["href"])
        name_el = c.select_one(".sf-projcard__name")
        title = name_el.get_text(" ", strip=True) if name_el else ""
        if not title:
            continue
        owner_el = c.select_one(".sf-projcard__owner")
        preview = next(
            (x["href"] for x in c.select("a[href^='http']") if "Preview" in x.get_text()), ""
        )
        tagline = c.select_one(".sf-projcard__tagline")
        desc = tagline.get_text(" ", strip=True) if tagline else ""
        img = c.select_one(".sf-projcard__cover img[src]")
        text = c.get_text(" | ", strip=True)
        pm = re.search(r"\|\s*(\d+)\s*\|\s*entry", text)
        dm = re.search(r"(Yesterday|Today|\d+\s+(?:hours?|days?|weeks?) ago|\d{4}-\d{2}-\d{2})", text)
        out.append({
            "external_id": a["href"].strip("/").split("/")[-1],
            "title": title,
            "description": desc or "Vibfolio AI 作品",
            "url": preview or urljoin("https://www.vibfolio.com", a["href"]),
            "tool": f"Vibfolio · {owner_el.get_text(' ', strip=True)}" if owner_el else "Vibfolio",
            "points": int(pm.group(1)) if pm else 0,
            "date": dm.group(0) if dm else "",
            "image": img["src"] if img and img.get("src", "").startswith("http") else "",
        })
    out.sort(key=lambda x: -x["points"])
    for i, row in enumerate(out, 1):
        row["rank"] = i
    return out


def adapter_zm94() -> list[dict]:
    """造梦橱窗：国内独立开发者作品榜（网站/小程序/App/AI 应用）。"""
    soup = BeautifulSoup(fetch("https://zm94.com/rank"), "html.parser")
    out = []
    seen = set()
    for a in soup.select("a.rank-title[href^='/w/']"):
        href = a["href"]
        title = a.get_text(" ", strip=True)
        if not title or href in seen:
            continue
        seen.add(href)
        main = a.parent
        row = main.parent if main else None
        row_text = row.get_text(" | ", strip=True) if row else ""
        meta = main.get_text(" | ", strip=True).replace(title, "", 1).strip(" | ") if main else ""
        nums = [int(n) for n in re.findall(r"\b(\d+)\b", row_text)]
        rank = nums[0] if nums else 0
        # 热度通常是行内除名次外最大的数字
        rest = [n for n in nums if n != rank]
        points = max(rest) if rest else 0
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": title,
            "description": meta or "造梦橱窗上榜作品",
            "url": urljoin("https://zm94.com", href),
            "tool": "造梦橱窗",
            "points": points,
            "rank": rank or len(out) + 1,
        })
    return out


def adapter_indiemaker() -> list[dict]:
    """AI 独立制造所：每日收录 AI 制作的独立产品。"""
    soup = BeautifulSoup(fetch("https://indiemaker.cn/"), "html.parser")
    out = []
    seen = set()
    for p in soup.select(".project"):
        a = p.select_one("a[href^='/p/']")
        if not a or a["href"] in seen:
            continue
        seen.add(a["href"])
        title = a.get_text(" ", strip=True)
        if not title or title == "详情":
            continue
        body = p.select_one(".project-body")
        text = body.get_text(" | ", strip=True) if body else p.get_text(" | ", strip=True)
        # 去掉标题、日期与按钮文本，留下简介
        desc = text.replace(title, "", 1)
        desc = re.sub(r"^\s*[A-Za-z0-9_-]{3,20}\s*\|\s*", "", desc)  # 去掉作者 ID 前缀
        desc = re.sub(r"\d{4}-\d{2}-\d{2}\s*\|\s*[^|]*\|\s*详情\s*\|\s*去看看\s*↗", "", desc)
        desc = re.sub(r"\s*\|\s*去看看\s*↗", "", desc).strip(" | ")
        go = next((x["href"] for x in p.select("a[href^='http']")), "")
        foot = p.select_one(".projectfoot")
        ft = foot.get_text(" ", strip=True) if foot else ""
        dm = re.search(r"\d{4}-\d{2}-\d{2}", ft)
        tags = [t.strip() for t in ft.split("|") if t.strip() and not re.search(r"\d|详情|去看看", t)]
        out.append({
            "external_id": a["href"].strip("/").split("/")[-1],
            "title": title,
            "description": desc[:300] or "AI 独立制造所收录",
            "url": go or urljoin("https://indiemaker.cn", a["href"]),
            "tool": " / ".join(tags[:2]) if tags else "AI 独立制造所",
            "date": dm.group(0) if dm else "",
        })
    for i, row in enumerate(out, 1):
        row["rank"] = i
    return out


def adapter_youquhome() -> list[dict]:
    """有趣网址之家：一日一更的脑洞/趣站推荐。"""
    soup = BeautifulSoup(fetch("https://youquhome.com/"), "html.parser")
    out = []
    seen = set()
    for art in soup.select("article.post"):
        a = art.select_one("h2 a[href]") or art.select_one(".entry-title a[href]")
        if not a or a["href"] in seen:
            continue
        seen.add(a["href"])
        title = a.get_text(" ", strip=True)
        if not title:
            continue
        content = art.select_one(".entry-content") or art.select_one("p")
        desc = re.sub(r"传送门\s*", "", content.get_text(" ", strip=True)) if content else ""
        desc = re.sub(r"https?://\S+", "", desc).strip()[:260]
        portal = next(
            (
                x["href"] for x in art.select("a[href^='http']")
                if "youquhome.com" not in x["href"]
                and not any(s in x["href"] for s in ("qq.com", "discord.gg", "weibo.com"))
            ),
            "",
        )
        text = art.get_text(" ", strip=True)
        hm = re.search(r"(\d+)\s*℃", text)
        dm = re.search(r"\d{4}-\d{2}-\d{2}", text)
        img = art.select_one("img[src]")
        out.append({
            "external_id": re.sub(r"\D", "", a["href"]) or make_id(title),
            "title": title,
            "description": desc or "有趣网址之家推荐",
            "url": portal or a["href"],
            "tool": "有趣网址之家",
            "points": int(hm.group(1)) if hm else 0,
            "date": dm.group(0) if dm else "",
            "image": img["src"] if img and img.get("src", "").startswith("http") else "",
        })
    out.sort(key=lambda x: -x["points"])
    for i, row in enumerate(out, 1):
        row["rank"] = i
    return out


def adapter_w3cay() -> list[dict]:
    """W3Cay：全球奇趣网站图书馆榜单。"""
    soup = BeautifulSoup(fetch("https://w3cay.com/zh/ranking"), "html.parser")
    out = []
    seen = set()
    for card in soup.select("article"):
        box = card.parent
        box_text = box.get_text(" ", strip=True) if box else ""
        rm = re.match(r"#(\d+)", box_text)
        if not rm:
            continue
        site_a = card.select_one("a[href^='/zh/site/']")
        if not site_a or site_a["href"] in seen:
            continue
        seen.add(site_a["href"])
        rank = int(rm.group(1))
        title = (site_a.get("aria-label") or "").strip()
        ext = ""
        out_a = card.select_one("a[data-site-card-outbound]")
        if out_a:
            ext = out_a["href"]
            if not title:
                sp = out_a.select_one("span")
                title = sp.get_text(" ", strip=True) if sp else out_a.get_text(" ", strip=True)
        if not title:
            title = site_a["href"].strip("/").split("/")[-1]
        text = card.get_text(" | ", strip=True)
        site_links = card.select("a[href^='/zh/site/']")
        desc = site_links[-1].get_text(" ", strip=True) if len(site_links) > 1 else ""
        if desc == title:
            desc = ""
        score_el = card.select_one("span.tabular-nums.font-medium")
        points = int(float(score_el.get_text(strip=True)) * 100) if score_el else 0
        cat = re.search(r"\|\s*([^|]{2,12})\s*\|\s*[0-5]\.\d", text)
        img = card.select_one("img[src]")
        out.append({
            "external_id": site_a["href"].strip("/").split("/")[-1],
            "title": title,
            "description": desc[:260] or "W3Cay 奇趣网站",
            "url": ext or urljoin("https://w3cay.com", site_a["href"]),
            "tool": f"W3Cay · {cat.group(1).strip()}" if cat else "W3Cay",
            "points": points,
            "rank": rank,
            "image": img["src"] if img and img.get("src", "").startswith("http") else "",
        })
    return out


def adapter_uneed() -> list[dict]:
    """Uneed：每日独立产品 Launchpad。"""
    soup = BeautifulSoup(fetch("https://uneed.best/"), "html.parser")
    out = []
    seen = set()
    for a in soup.select("a[href^='/tool/']"):
        href = a["href"]
        if href in seen:
            continue
        seen.add(href)
        box = a.parent
        for _ in range(4):
            if box and box.select_one("h2, h3"):
                break
            box = box.parent if box else None
        if not box:
            continue
        h = box.select_one("h2, h3")
        raw = h.get_text(" ", strip=True) if h else ""
        title = re.sub(r"\s*#\d+\s*$", "", raw).strip()
        if not title:
            continue
        rm = re.search(r"#(\d+)", raw)
        rank = int(rm.group(1)) if rm else len(out) + 1
        ps = [p.get_text(" ", strip=True) for p in box.select("p")]
        desc = max(ps, key=len) if ps else ""
        img = box.select_one("img[src]")
        out.append({
            "external_id": href.strip("/").split("/")[-1],
            "title": title,
            "description": desc[:260] or "Uneed 每日新品",
            "url": urljoin("https://uneed.best", href),
            "tool": "Uneed",
            "rank": rank,
            "points": max(0, 100 - rank),
            "image": img["src"] if img and img.get("src", "").startswith("http") else "",
        })
    return out


def adapter_hellogithub() -> list[dict]:
    """HelloGitHub 最新一期：有趣、入门级开源项目。"""
    root = ET.fromstring(fetch("https://hellogithub.com/rss"))
    items = root.findall(".//item")
    if not items:
        return []
    vol_url = (items[0].findtext("link") or "").strip()
    vol_title = (items[0].findtext("title") or "").strip()
    soup = BeautifulSoup(fetch(vol_url), "html.parser")
    out = []
    seen = set()
    for a in soup.select("a[href^='https://github.com/']"):
        url = a["href"].rstrip("/")
        name = a.get_text(" ", strip=True)
        if not name or "/" not in url.replace("https://github.com/", "") or url in seen:
            continue
        seen.add(url)
        box = a.parent
        for _ in range(3):
            if box and len(box.get_text(" ", strip=True)) > len(name) + 20:
                break
            box = box.parent if box else None
        raw = box.get_text(" ", strip=True).replace(name, "", 1) if box else ""
        sm = re.search(r"Star\s*([0-9.]+[kKwW]?)", raw)
        fm = re.search(r"Fork\s*([0-9.]+[kKwW]?)", raw)
        bits = [f"{vol_title}"]
        if sm:
            bits.append(f"Star {sm.group(1)}")
        if fm:
            bits.append(f"Fork {fm.group(1)}")
        out.append({
            "external_id": url.replace("https://github.com/", "").lower(),
            "title": name,
            "description": " · ".join(bits),
            "url": url,
            "tool": "HelloGitHub",
            "stars": sm.group(1) if sm else "",
        })
    total = len(out)
    for i, row in enumerate(out, 1):
        row["rank"] = i
        row["points"] = total - i
    return out


ADAPTERS = {
    "vibetrend:today": ("VibeTrend", "今日榜", lambda: adapter_vibetrend("today")),
    "vibetrend:week": ("VibeTrend", "本周榜", lambda: adapter_vibetrend("week")),
    "vibetrend:month": ("VibeTrend", "本月榜", lambda: adapter_vibetrend("month")),
    "vibetrend:rising": ("VibeTrend", "上升榜", lambda: adapter_vibetrend("rising")),
    "showhn": ("Show HN", "每日展示", adapter_showhn),
    "aihot": ("AIHOT", "热点榜", adapter_aihot),
    "threejsai": ("ThreeJS AI", "Vibe 精选", lambda: adapter_threejsai("vibe")),
    "threejsai:3d": ("ThreeJS AI", "3D 网站", lambda: adapter_threejsai("3d")),
    "threejsai:creative": ("ThreeJS AI", "创意编程", lambda: adapter_threejsai("creative")),
    "awwwards": ("Awwwards", "每日最佳", adapter_awwwards),
    "gitnova": ("GitNova", "每日发现", adapter_gitnova),
    "vibfolio": ("Vibfolio", "AI 作品墙", adapter_vibfolio),
    "zm94": ("造梦橱窗", "作品榜", adapter_zm94),
    "indiemaker": ("AI 独立制造所", "AI 产品", adapter_indiemaker),
    "youquhome": ("有趣网址之家", "每日趣站", adapter_youquhome),
    "w3cay": ("W3Cay", "奇趣榜", adapter_w3cay),
    "uneed": ("Uneed", "每日新品", adapter_uneed),
    "hellogithub": ("HelloGitHub", "月刊精选", adapter_hellogithub),
    "threejsai:open": ("ThreeJS AI", "开源项目", lambda: adapter_threejsai("open")),
    "threejsai:games": ("ThreeJS AI", "WebGL 游戏", lambda: adapter_threejsai("games")),
}

import adapters_extra  # noqa: E402
ADAPTERS.update(adapters_extra.register(sys.modules[__name__]))


def run(only: list[str] | None = None) -> None:
    init_db()
    keys = only if only else list(ADAPTERS)
    for key in keys:
        if key not in ADAPTERS:
            print(f"[SKIP] 未知数据源: {key}")
            continue
        source, board, fn = ADAPTERS[key]
        started = now_iso()
        try:
            rows = fn()
            count = save_batch(source, board, rows)
            log_run(source, board, "ok", count, "", started)
            print(f"[OK]   {key:18s} {count:4d} 条")
        except Exception as exc:
            log_run(source, board, "error", 0, f"{type(exc).__name__}: {exc}", started)
            print(f"[ERR]  {key:18s} {type(exc).__name__}: {str(exc)[:120]}")
        time.sleep(PAUSE)
    import tags as _tags
    counts = _tags.rebuild_tags(DB_PATH)
    print(f"[TAGS] 已重建玩法标签：{len(counts)} 类 / {sum(counts.values())} 次命中")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Trend Radar 榜单采集器")
    parser.add_argument("--only", help="逗号分隔的数据源 key，默认全部")
    args = parser.parse_args()
    only = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
    run(only)
