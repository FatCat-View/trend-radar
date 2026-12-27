#!/usr/bin/env python3
"""Trend Radar 服务：提供静态页面与查询/抓取 API。默认仅监听 127.0.0.1，部署时按 PORT 绑定 0.0.0.0。"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import crawl
import tags as taglib
import thumbs
import translate

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DB_PATH = crawl.DB_PATH
PORT = int(os.environ.get("PORT") or "8765")
HOST = os.environ.get("HOST") or ("0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
PUBLIC = os.environ.get("RADAR_PUBLIC") == "1"
AUTO_DAEMON = os.environ.get("RADAR_AUTO") == "1"

CRAWL_LOCK = threading.Lock()
CRAWL_STATE = {"running": False, "last_result": None, "started_at": None}


# ------------------------- 每日筛选工作台（curation） -------------------------
# 每条目每天可被打上 picked（采纳）/ later（待定）/ skipped（跳过）三种决定；
# 没有记录即视为 pending（待筛选）。决定与备注单独存表，不干扰抓取写入 items。
CURATION_STATUSES = ("picked", "later", "skipped")


def curation_init() -> None:
    con = db()
    con.execute(
        """CREATE TABLE IF NOT EXISTS curation (
            item_id    TEXT PRIMARY KEY,
            status     TEXT NOT NULL,
            note       TEXT DEFAULT '',
            day        TEXT NOT NULL,
            decided_at TEXT NOT NULL
        )"""
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_curation_day ON curation(day, status)")
    con.commit()
    con.close()


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _curation_day(params: dict) -> str:
    day = (params.get("day") or [""])[0].strip()
    return day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else _today()


def _day_counts(con: sqlite3.Connection, day: str) -> dict:
    row = con.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN c.status='picked'  THEN 1 ELSE 0 END) AS picked,
                  SUM(CASE WHEN c.status='later'   THEN 1 ELSE 0 END) AS later,
                  SUM(CASE WHEN c.status='skipped' THEN 1 ELSE 0 END) AS skipped
           FROM items i LEFT JOIN curation c ON c.item_id = i.id
           WHERE substr(i.first_seen,1,10) = ?""",
        (day,),
    ).fetchone()
    total = row["total"] or 0
    picked = row["picked"] or 0
    later = row["later"] or 0
    skipped = row["skipped"] or 0
    return {"total": total, "picked": picked, "later": later, "skipped": skipped,
            "pending": total - picked - later - skipped}


def curate_overview(params: dict) -> dict:
    """某天的筛选进度 + 近 30 天的历史统计 + 当天来源分布。"""
    day = _curation_day(params)
    con = db()
    days = []
    for r in con.execute(
        """SELECT substr(i.first_seen,1,10) AS d, COUNT(*) AS total,
                  SUM(CASE WHEN c.status='picked'  THEN 1 ELSE 0 END) AS picked,
                  SUM(CASE WHEN c.status='later'   THEN 1 ELSE 0 END) AS later,
                  SUM(CASE WHEN c.status='skipped' THEN 1 ELSE 0 END) AS skipped
           FROM items i LEFT JOIN curation c ON c.item_id = i.id
           GROUP BY substr(i.first_seen,1,10)
           ORDER BY substr(i.first_seen,1,10) DESC LIMIT 30"""
    ):
        d = {"day": r["d"], "total": r["total"], "picked": r["picked"] or 0,
             "later": r["later"] or 0, "skipped": r["skipped"] or 0}
        d["pending"] = (d["total"] or 0) - d["picked"] - d["later"] - d["skipped"]
        days.append(d)
    counts = _day_counts(con, day)
    sources = [
        dict(r)
        for r in con.execute(
            """SELECT i.source, COUNT(*) AS n,
                      SUM(CASE WHEN c.item_id IS NULL THEN 1 ELSE 0 END) AS pending
               FROM items i LEFT JOIN curation c ON c.item_id = i.id
               WHERE substr(i.first_seen,1,10) = ?
               GROUP BY i.source ORDER BY n DESC LIMIT 30""",
            (day,),
        )
    ]
    con.close()
    return {"today": _today(), "day": day, "counts": counts, "days": days, "sources": sources}


def curate_items(params: dict) -> dict:
    day = _curation_day(params)
    status = (params.get("status") or ["pending"])[0].strip()
    source = (params.get("source") or [""])[0].strip()
    q = (params.get("q") or [""])[0].strip()
    only_img = (params.get("img") or ["0"])[0] == "1"
    sort = (params.get("sort") or ["time"])[0].strip()
    try:
        limit = min(max(int((params.get("limit") or ["300"])[0]), 1), 600)
        offset = max(int((params.get("offset") or ["0"])[0]), 0)
    except ValueError:
        limit, offset = 300, 0

    where = ["substr(i.first_seen,1,10) = ?"]
    args: list = [day]
    if status == "pending":
        where.append("c.item_id IS NULL")
    elif status in CURATION_STATUSES:
        where.append("c.status = ?")
        args.append(status)
    elif status == "decided":
        where.append("c.item_id IS NOT NULL")
    if source:
        where.append("i.source = ?")
        args.append(source)
    if q:
        like = f"%{q}%"
        where.append("(i.title LIKE ? OR i.description LIKE ? OR i.tool LIKE ? OR COALESCE(tt.zh,'') LIKE ?)")
        args += [like, like, like, like]
    if only_img:
        where.append("i.image != ''")

    base = (
        "FROM items i LEFT JOIN curation c ON c.item_id = i.id "
        "LEFT JOIN translations tt ON tt.h = i.content_hash WHERE " + " AND ".join(where)
    )
    order = {
        "time": "i.first_seen DESC, i.rowid DESC",
        "points": "i.points DESC, i.first_seen DESC",
        "smart": "CASE WHEN i.image != '' THEN 0 ELSE 1 END, i.points DESC, i.first_seen DESC",
    }.get(sort, "i.first_seen DESC, i.rowid DESC")

    con = db()
    total = con.execute("SELECT COUNT(*) " + base, args).fetchone()[0]
    rows = [
        dict(r)
        for r in con.execute(
            "SELECT i.*, COALESCE(c.status,'pending') AS cur_status, COALESCE(c.note,'') AS cur_note, "
            "c.decided_at AS cur_decided_at, tt.zh AS title_zh " + base + f" ORDER BY {order} LIMIT ? OFFSET ?",
            args + [limit, offset],
        )
    ]
    if rows:
        ids = [r["id"] for r in rows]
        marks = ",".join("?" * len(ids))
        tag_map: dict[str, list[str]] = {}
        for tid, tname in con.execute(
            f"SELECT item_id, tag FROM item_tags WHERE item_id IN ({marks})", ids
        ):
            tag_map.setdefault(tid, []).append(tname)
        for r in rows:
            r["tags"] = tag_map.get(r["id"], [])
    con.close()
    return {"day": day, "status": status, "total": total, "items": rows}


def curate_decide(payload: dict) -> dict:
    """单条决定：status 传 picked/later/skipped 打标，传 pending 撤销；不传 status 只更新备注。"""
    item_id = str(payload.get("id") or "").strip()
    if not item_id:
        return {"ok": False, "error": "缺少 id"}
    status = payload.get("status")
    note = payload.get("note")
    con = db()
    row = con.execute("SELECT substr(first_seen,1,10) AS day FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        con.close()
        return {"ok": False, "error": "条目不存在"}
    day = row["day"]
    existing = con.execute("SELECT status, note FROM curation WHERE item_id = ?", (item_id,)).fetchone()
    now = datetime.now().astimezone().isoformat(timespec="seconds")

    if status is None:
        if existing is None:
            con.close()
            return {"ok": False, "error": "缺少 status"}
        con.execute("UPDATE curation SET note = ? WHERE item_id = ?", (str(note or "")[:500], item_id))
        final = existing["status"]
    elif status == "pending":
        con.execute("DELETE FROM curation WHERE item_id = ?", (item_id,))
        final = "pending"
    elif status in CURATION_STATUSES:
        new_note = note if note is not None else (existing["note"] if existing else "")
        con.execute(
            """INSERT INTO curation(item_id, status, note, day, decided_at) VALUES (?,?,?,?,?)
               ON CONFLICT(item_id) DO UPDATE SET status=excluded.status, note=excluded.note,
                                                  day=excluded.day, decided_at=excluded.decided_at""",
            (item_id, status, str(new_note or "")[:500], day, now),
        )
        final = status
    else:
        con.close()
        return {"ok": False, "error": "未知状态"}

    con.commit()
    counts = _day_counts(con, day)
    con.close()
    return {"ok": True, "id": item_id, "status": final, "counts": counts}


def curate_bulk(payload: dict) -> dict:
    """批量决定：ids 列表，或 day + scope=pending（把某天全部待筛选一次性处理）。"""
    status = payload.get("status")
    if status not in ("picked", "later", "skipped", "pending"):
        return {"ok": False, "error": "参数无效"}
    ids = [str(x) for x in (payload.get("ids") or []) if x][:800]
    day = str(payload.get("day") or "").strip()
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    con = db()
    touched: set[str] = set()

    if day and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and payload.get("scope") == "pending":
        if status == "pending":
            con.execute(
                "DELETE FROM curation WHERE item_id IN (SELECT id FROM items WHERE substr(first_seen,1,10)=?)",
                (day,),
            )
        else:
            con.execute(
                """INSERT INTO curation(item_id, status, note, day, decided_at)
                   SELECT i.id, ?, '', ?, ? FROM items i LEFT JOIN curation c ON c.item_id = i.id
                   WHERE substr(i.first_seen,1,10) = ? AND c.item_id IS NULL""",
                (status, day, now, day),
            )
        touched.add(day)
    elif ids:
        marks = ",".join("?" * len(ids))
        for r in con.execute(
            f"SELECT id, substr(first_seen,1,10) AS day FROM items WHERE id IN ({marks})", ids
        ):
            touched.add(r["day"])
            if status == "pending":
                con.execute("DELETE FROM curation WHERE item_id = ?", (r["id"],))
            else:
                con.execute(
                    """INSERT INTO curation(item_id, status, note, day, decided_at) VALUES (?,?,'',?,?)
                       ON CONFLICT(item_id) DO UPDATE SET status=excluded.status, decided_at=excluded.decided_at""",
                    (r["id"], status, r["day"], now),
                )
    else:
        con.close()
        return {"ok": False, "error": "缺少目标"}

    con.commit()
    counts = _day_counts(con, day or sorted(touched)[-1] if touched else _today())
    con.close()
    return {"ok": True, "status": status, "counts": counts}


def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def items_query(params: dict) -> dict:
    q = (params.get("q") or [""])[0].strip()
    source = (params.get("source") or [""])[0].strip()
    board = (params.get("board") or [""])[0].strip()
    tool = (params.get("tool") or [""])[0].strip()
    tag = (params.get("tag") or [""])[0].strip()
    since = (params.get("since") or [""])[0].strip()
    sort = (params.get("sort") or ["smart"])[0].strip()
    bookmarked = (params.get("bookmarked") or ["0"])[0] == "1"
    try:
        limit = min(max(int((params.get("limit") or ["60"])[0]), 1), 300)
        offset = max(int((params.get("offset") or ["0"])[0]), 0)
    except ValueError:
        limit, offset = 60, 0

    where, args = [], []
    if q:
        qn = q.replace("²", "2")
        where.append("(REPLACE(i.title,'²','2') LIKE ? OR i.description LIKE ? OR i.tool LIKE ? OR i.url LIKE ?)")
        like = f"%{qn}%"
        args += [like, like, like, like]
    if source:
        where.append("i.source = ?")
        args.append(source)
    if tool:
        where.append("i.tool = ?")
        args.append(tool)
    if bookmarked:
        where.append("i.bookmarked = 1")
    if since and re.fullmatch(r"\d{4}-\d{2}-\d{2}", since):
        where.append("substr(i.first_seen,1,10) >= ?")
        args.append(since)
    if board:
        where.append("EXISTS (SELECT 1 FROM appearances a WHERE a.item_id = i.id AND a.board = ?)")
        args.append(board)
    if tag:
        where.append("EXISTS (SELECT 1 FROM item_tags it WHERE it.item_id = i.id AND it.tag = ?)")
        args.append(tag)
    wsql = (" WHERE " + " AND ".join(where)) if where else ""

    month_rank = "COALESCE((SELECT a.rank FROM appearances a WHERE a.item_id=i.id AND a.board='本月榜'), 9999)"
    best_rank = "COALESCE((SELECT MIN(a.rank) FROM appearances a WHERE a.item_id=i.id AND a.rank>0), 9999)"
    featured = "'LibTV','观猹','Vibfolio','Awesome Vibe Sites','ThreeJS AI','造梦橱窗','AI 独立制造所','有趣网址之家','W3Cay','Uneed','Fazier','TinyLaunch','BetaList','GitHub Trending','GitTrend','Trendshift','RepoTrending','OSSbeat','GitNova','Terminal Trove','HelloGitHub','AI/TLDR','AIBase','小众软件','One Page Love','Site in One','Awwwards','Lobsters','GitHub 主题发现','GitHub 高星','开源榜','CatCursor 开源替代','有趣图鉴','不可不玩目录','Unwind Kit','少数派','Product Hunt','随手收录','Horizon 每日简报','Horizon 精选','GitHub 新锐项目','掘金创意','抖音创意热点','B站热门','MicroLaunch','Codrops','Land-book','SiteInspire','DEV Community'"
    smart = (
        f"CASE WHEN i.source='VibeTrend' THEN 0 WHEN i.source IN ({featured}) THEN 1 ELSE 2 END, "
        f"CASE WHEN i.source='VibeTrend' THEN {month_rank} ELSE {best_rank} END ASC, "
        f"i.points DESC, i.last_seen DESC"
    )
    order = {
        "smart": smart,
        "points": "i.points DESC, i.last_seen DESC",
        "new": "i.first_seen DESC, i.last_seen DESC",
        "title": "i.title COLLATE NOCASE ASC",
    }.get(sort, smart)

    con = db()
    total = con.execute(f"SELECT COUNT(*) FROM items i{wsql}", args).fetchone()[0]
    sql = f"""
        SELECT i.*, tt.zh AS title_zh,
               (SELECT GROUP_CONCAT(t.board || '#' || COALESCE(t.rank,''), '|')
                FROM (SELECT a.board, a.rank,
                             ROW_NUMBER() OVER (PARTITION BY a.board ORDER BY a.captured_at DESC) AS rn
                      FROM appearances a WHERE a.item_id = i.id) t
                WHERE t.rn = 1) AS boards
        FROM items i
        LEFT JOIN translations tt ON tt.h = i.content_hash
        {wsql}
        ORDER BY {order}
        LIMIT ? OFFSET ?
    """
    rows = [dict(r) for r in con.execute(sql, args + [limit, offset]).fetchall()]
    if rows:
        ids = [r["id"] for r in rows]
        marks = ",".join("?" * len(ids))
        tag_rows = con.execute(
            f"SELECT item_id, tag FROM item_tags WHERE item_id IN ({marks})", ids
        ).fetchall()
        by_id: dict[str, list[str]] = {}
        for tid, tname in tag_rows:
            by_id.setdefault(tid, []).append(tname)
        for r in rows:
            r["tags"] = by_id.get(r["id"], [])
    con.close()
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


def stats_data() -> dict:
    con = db()
    total = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    sources = con.execute("SELECT COUNT(DISTINCT source) FROM items").fetchone()[0]
    today = con.execute("SELECT COUNT(*) FROM items WHERE substr(first_seen,1,10) = substr(datetime('now','localtime'),1,10)").fetchone()[0]
    bookmarks = con.execute("SELECT COUNT(*) FROM items WHERE bookmarked=1").fetchone()[0]
    tools = [dict(r) for r in con.execute(
        "SELECT tool, COUNT(*) AS n FROM items WHERE tool != '' GROUP BY tool ORDER BY n DESC LIMIT 16"
    ).fetchall()]
    boards = [r[0] for r in con.execute("SELECT DISTINCT board FROM appearances ORDER BY board").fetchall()]
    srcs = [r[0] for r in con.execute("SELECT DISTINCT source FROM items ORDER BY source").fetchall()]
    try:
        tag_list = [
            {"tag": r[0], "n": r[1], "color": taglib.TAG_COLORS.get(r[0], "#e0701c")}
            for r in con.execute(
                "SELECT tag, COUNT(*) AS n FROM item_tags GROUP BY tag ORDER BY n DESC"
            ).fetchall()
        ]
    except sqlite3.OperationalError:
        tag_list = []
    logs = [dict(r) for r in con.execute(
        "SELECT * FROM crawl_log ORDER BY id DESC LIMIT 24"
    ).fetchall()]
    try:
        translated = con.execute("SELECT COUNT(*) FROM translations").fetchone()[0]
    except sqlite3.OperationalError:
        translated = 0
    con.close()
    return {
        "total": total, "sources": sources, "today": today, "bookmarks": bookmarks,
        "translated": translated,
        "tools": tools, "boards": boards, "source_names": srcs, "logs": logs,
        "tag_list": tag_list,
        "crawl": CRAWL_STATE,
    }


def _digest_items(rows: list[dict]) -> list[dict]:
    """给看点与焦点卡补齐榜单和玩法标签，复用卡片渲染字段。"""
    if not rows:
        return []
    con = db()
    ids = [r["id"] for r in rows]
    marks = ",".join("?" * len(ids))
    boards: dict[str, str] = {}
    for r in con.execute(
        f"""SELECT item_id, board, rank FROM (
                SELECT a.item_id, a.board, a.rank,
                       ROW_NUMBER() OVER (PARTITION BY a.item_id, a.board ORDER BY a.captured_at DESC) AS rn
                FROM appearances a WHERE a.item_id IN ({marks})
            ) WHERE rn = 1""",
        ids,
    ):
        boards.setdefault(r["item_id"], []).append(f"{r['board']}#{r['rank'] or ''}")
    tags: dict[str, list[str]] = {}
    for r in con.execute(f"SELECT item_id, tag FROM item_tags WHERE item_id IN ({marks})", ids):
        tags.setdefault(r["item_id"], []).append(r["tag"])
    zh: dict[str, str] = {}
    for r in con.execute(
        f"SELECT h, zh FROM translations WHERE h IN ({marks})",
        [r["content_hash"] for r in rows],
    ):
        zh[r["h"]] = r["zh"]
    con.close()
    for r in rows:
        r["boards"] = "|".join(boards.get(r["id"], []))
        r["tags"] = tags.get(r["id"], [])
        r["title_zh"] = zh.get(r["content_hash"], "")
    return rows


def digest_data() -> dict:
    """首页「今日更新」：最近采集批次、今日新增来源分布、跨来源精选看点。"""
    import math

    con = db()
    today = con.execute("SELECT date('now','localtime')").fetchone()[0]
    total_today = con.execute(
        "SELECT COUNT(*) FROM items WHERE substr(first_seen,1,10)=?", (today,)
    ).fetchone()[0]
    by_source = [
        {"source": r[0], "n": r[1]}
        for r in con.execute(
            "SELECT source, COUNT(*) n FROM items WHERE substr(first_seen,1,10)=? "
            "GROUP BY source ORDER BY n DESC LIMIT 12",
            (today,),
        ).fetchall()
    ]
    # 最近一批成功采集（每个来源取最新一次），直接回答「刚刚更新了什么」
    recent = []
    for r in con.execute(
        """SELECT source, board, count, finished_at, status FROM (
               SELECT *, ROW_NUMBER() OVER (PARTITION BY source ORDER BY id DESC) AS rn
               FROM crawl_log WHERE status='ok' AND count>0
           ) WHERE rn=1 ORDER BY finished_at DESC LIMIT 10"""
    ).fetchall():
        recent.append(dict(r))
    failures = con.execute(
        "SELECT COUNT(*) FROM crawl_log WHERE status!='ok'"
    ).fetchone()[0]
    candidates = [
        dict(r)
        for r in con.execute(
            "SELECT * FROM items WHERE substr(first_seen,1,10)=? ORDER BY first_seen DESC LIMIT 4000",
            (today,),
        ).fetchall()
    ]
    con.close()

    def score(it: dict) -> float:
        try:
            stars = int(str(it.get("stars") or "0").replace(",", ""))
        except ValueError:
            stars = 0
        pts = int(it.get("points") or 0)
        s = math.log1p(stars) * 2.4 + math.log1p(pts) * 0.4
        if it.get("image"):
            s += 12
        if it.get("title_zh"):
            s += 2
        if (it.get("description") or "").strip():
            s += 1.5
        title = (it.get("title") or "").lower()
        # 大型合集/学习清单不算「一个有趣作品」，降权
        if re.search(r"awesome|build your own x|roadmap|curated|collection|list of|\b101\b|handbook|course", title):
            s -= 20
        return s

    candidates.sort(key=score, reverse=True)
    # 看点优先来自「具体作品 / 项目」来源，避免资讯与观点文混进首屏
    project_sources = {
        "VibeTrend", "LibTV", "Vibfolio", "Awesome Vibe Sites", "ThreeJS AI",
        "观猹", "AI 独立制造所", "造梦橱窗", "W3Cay", "Uneed", "Fazier",
        "TinyLaunch", "BetaList", "GitHub Trending", "GitTrend", "Trendshift",
        "RepoTrending", "OSSbeat", "GitNova", "Terminal Trove", "HelloGitHub",
        "开源榜", "Show HN", "AIHOT", "Awwwards", "One Page Love", "Site in One",
        "GitHub 高星", "GitHub 主题发现", "GitHub 新锐项目", "有趣图鉴",
        "不可不玩目录", "Unwind Kit", "CatCursor 开源替代", "Product Hunt",
        "MicroLaunch", "Codrops", "Land-book", "SiteInspire", "DEV Community",
        "Horizon 精选", "随手收录",
    }

    def pick(pool: list[dict], limit: int = 6) -> list[dict]:
        out, used = [], set()
        for it in pool:
            if it["source"] in used:
                continue
            out.append(it)
            used.add(it["source"])
            if len(out) >= limit:
                break
        return out

    project_pool = [x for x in candidates if x["source"] in project_sources]
    picked = pick([x for x in project_pool if x.get("image")])
    if len(picked) < 6:
        picked += [x for x in pick(project_pool, 12) if x["id"] not in {y["id"] for y in picked}][: 6 - len(picked)]
    if len(picked) < 6:
        seen = {x["id"] for x in picked}
        picked += [x for x in pick(candidates, 12) if x["id"] not in seen][: 6 - len(picked)]
    return {
        "date": today,
        "today": total_today,
        "by_source": by_source,
        "recent_runs": recent,
        "failures": failures,
        "highlights": _digest_items(picked),
    }


def submit_link(url: str, note: str = "") -> dict:
    """随手收录任意有趣链接：自动抓 OG 标题/简介/封面，图鉴与玩法标签即时生效。"""
    import html as _html
    import os
    import requests
    from bs4 import BeautifulSoup
    from urllib.parse import urlparse as _up

    if not url.startswith(("http://", "https://")):
        return {"ok": False, "error": "请输入 http/https 开头的链接"}
    host = _up(url).netloc
    if not host:
        return {"ok": False, "error": "链接无效"}

    # GitHub 仓库链接：直接走公开 API，补真实简介/星数/许可证
    gh = re.fullmatch(r"https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/?", url.strip())
    if gh:
        full = gh.group(1)
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "trend-radar"}
        token = os.getenv("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            d = requests.get(f"https://api.github.com/repos/{full}", headers=headers, timeout=10).json()
            stars = d.get("stargazers_count") or 0
            lic = (d.get("license") or {}).get("spdx_id") or "未标注"
            raw_desc = (d.get("description") or note or "GitHub 开源项目")[:360]
            row = {
                "title": full, "url": f"https://github.com/{full}",
                "description": f"{raw_desc}｜★{stars} · {lic}",
                "tool": "GitHub", "stars": str(stars),
                "external_id": full.lower(), "points": 950,
                "date": crawl.now_iso()[:10],
                "extra": {
                    "category": "随手收录", "directory": "submit",
                    "license": lic, "language": d.get("language") or "",
                },
            }
            crawl.save_batch("随手收录", "我收到的链接", [row])
            taglib.rebuild_tags(DB_PATH)
            return {"ok": True, "title": row["title"], "url": row["url"], "description": row["description"]}
        except Exception:
            pass

    title, desc, image = host, note, ""
    try:
        r = requests.get(url, timeout=8, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
        })
        soup = BeautifulSoup(r.text[:500000], "html.parser")
        og = lambda key: (soup.find("meta", property=key) or soup.find("meta", attrs={"name": key}))
        t = og("og:title")
        title = _html.unescape((t.get("content", "") if t else "") or (soup.title.get_text(" ", strip=True) if soup.title else "") or host)[:160]
        d = og("og:description") or soup.find("meta", attrs={"name": "description"})
        desc = _html.unescape(d.get("content", "") if d else "").strip()[:400]
        im = og("og:image")
        image = (im.get("content", "") if im else "").strip()[:400]
    except Exception:
        pass
    key = url.split("//", 1)[-1].rstrip("/")
    row = {
        "title": title, "url": url, "description": desc or note or "随手收录的有趣站点，点开看看",
        "tool": host, "image": image, "external_id": key,
        "points": 950, "date": crawl.now_iso()[:10],
        "extra": {"category": "随手收录", "directory": "submit"},
    }
    crawl.save_batch("随手收录", "我收到的链接", [row])
    taglib.rebuild_tags(DB_PATH)
    return {"ok": True, "title": title, "url": url, "description": row["description"]}


def trigger_crawl() -> dict:
    if CRAWL_STATE["running"]:
        return {"started": False, "reason": "already running"}
    CRAWL_STATE["running"] = True
    CRAWL_STATE["started_at"] = crawl.now_iso()
    CRAWL_STATE["last_result"] = None

    def worker():
        try:
            crawl.run()
            con = db()
            total = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            con.close()
            CRAWL_STATE["last_result"] = {"status": "ok", "total": total, "finished_at": crawl.now_iso()}
        except Exception as exc:
            CRAWL_STATE["last_result"] = {"status": "error", "message": str(exc), "finished_at": crawl.now_iso()}
        finally:
            CRAWL_STATE["running"] = False

    threading.Thread(target=worker, daemon=True).start()
    return {"started": True}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[{self.address_string()}] {fmt % args}")

    def send_json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path: Path):
        if not path.is_file():
            self.send_error(404)
            return
        mime = {
            ".html": "text/html; charset=utf-8",
            ".svg": "image/svg+xml",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
            ".gif": "image/gif",
        }.get(path.suffix.lower(), "application/octet-stream")
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        if path.parent == thumbs.THUMB_DIR:
            self.send_header("Cache-Control", "public, max-age=86400")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p == "/" or p == "/index.html":
            self.send_file(STATIC / "index.html")
        elif p in ("/studio", "/studio/"):
            self.send_file(STATIC / "studio.html")
        elif p.startswith("/static/"):
            name = Path(p[len("/static/"):]).name
            self.send_file(STATIC / name)
        elif p.startswith("/thumbs/"):
            name = Path(p[len("/thumbs/"):]).name
            if re.fullmatch(r"[a-f0-9]{8,32}\.(jpg|jpeg|png|webp|gif|svg)", name):
                self.send_file(thumbs.THUMB_DIR / name)
            else:
                self.send_error(404)
        elif p == "/api/thumb":
            item_id = (parse_qs(u.query).get("id") or [""])[0]
            path = thumbs.ensure_thumb(item_id)
            if path and path.is_file():
                self.send_response(302)
                self.send_header("Location", f"/thumbs/{path.name}")
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
            else:
                self.send_error(404)
        elif p == "/api/items":
            self.send_json(items_query(parse_qs(u.query)))
        elif p == "/api/stats":
            self.send_json(stats_data())
        elif p == "/api/digest":
            self.send_json(digest_data())
        elif p == "/api/crawl/status":
            self.send_json(CRAWL_STATE)
        elif p == "/api/curate/overview":
            self.send_json(curate_overview(parse_qs(u.query)))
        elif p == "/api/curate/items":
            self.send_json(curate_items(parse_qs(u.query)))
        else:
            self.send_error(404)

    def do_POST(self):
        p = urlparse(self.path).path
        if p == "/api/crawl":
            if PUBLIC:
                self.send_json({"ok": False, "error": "公开演示站已关闭全量采集，数据由每日自动发现更新"}, 403)
                return
            self.send_json(trigger_crawl())
            return
        if p == "/api/bookmark":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
                item_id = str(data.get("id", ""))
                val = 1 if data.get("bookmarked") else 0
                con = db()
                cur = con.execute("UPDATE items SET bookmarked=? WHERE id=?", (val, item_id))
                con.commit()
                con.close()
                self.send_json({"ok": cur.rowcount > 0, "id": item_id, "bookmarked": bool(val)})
            except Exception as exc:
                self.send_json({"ok": False, "error": str(exc)}, 400)
            return
        if p == "/api/submit":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(min(n, 8192)) or b"{}")
                self.send_json(submit_link(str(data.get("url", "")).strip(), str(data.get("note", "")).strip()))
            except Exception as exc:
                self.send_json({"ok": False, "error": str(exc)}, 400)
            return
        if p == "/api/translate":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(min(n, 65536)) or b"{}")
                pairs = [
                    {"id": str(x.get("id", "")), "text": str(x.get("text", ""))[:200]}
                    for x in (data.get("items") or [])[:60]
                    if x.get("id") and x.get("text")
                ]
                self.send_json(translate.translate_items(pairs))
            except Exception as exc:
                self.send_json({"translations": {}, "error": str(exc)}, 400)
            return
        if p == "/api/curate/decide":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(min(n, 8192)) or b"{}")
                self.send_json(curate_decide(data))
            except Exception as exc:
                self.send_json({"ok": False, "error": str(exc)}, 400)
            return
        if p == "/api/curate/bulk":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(min(n, 200000)) or b"{}")
                self.send_json(curate_bulk(data))
            except Exception as exc:
                self.send_json({"ok": False, "error": str(exc)}, 400)
            return
        self.send_error(404)


def _auto_discover_daemon() -> None:
    """常驻部署时每天自动跑一次增量发现，无需外部定时任务。"""
    import auto_collect

    last_day = ""
    while True:
        if not last_day:
            time.sleep(90)  # 先让 HTTP 服务稳定起来
        else:
            time.sleep(3600)
        today = datetime.now().strftime("%Y-%m-%d")
        if today == last_day:
            continue
        try:
            auto_collect.main()
            last_day = today
        except Exception as exc:
            print("auto discover failed:", exc, flush=True)


if __name__ == "__main__":
    crawl.init_db()
    translate.init_translations()
    curation_init()
    if AUTO_DAEMON:
        threading.Thread(target=_auto_discover_daemon, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Trend Radar 已启动: http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
