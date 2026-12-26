#!/usr/bin/env python3
"""持续发现线：每天增量抓取「全类型有趣网站」目录，重建玩法标签并输出新增摘要。"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import crawl
import tags

BASE = Path(__file__).resolve().parent
DB = BASE / "data" / "radar.db"
REPORT = BASE / "data" / "daily_discovery.md"

# 每日增量发现线：中文趣站全库、创意目录、解压玩具、图鉴精选
DISCOVERY_KEYS = [
    "youquhome_daily",
    "bukebuwan",
    "unwindkit_fun",
    "unwindkit_toys",
    "fun_atlas",
    "github_fresh",
    "juejin_ai",
    "douyin_hot",
    "bilibili_popular",
    "sspai",
    "producthunt",
    "microlaunch",
    "codrops",
    "landbook",
    "siteinspire",
    "devto",
]

# 每日按日期轮换 4 个 GitHub 兴趣主题，持续捞取开源作品（含 cat-cursor 这类项目）
GH_TOPIC_KEYS = [
    "cat_cursor", "desktop_pet", "pixel_cat",
    "creative_coding", "interactive_atlas", "web_toy",
    "ai_extension", "generative_art", "vibe_coding", "ai_playground",
]


def discovery_keys() -> list[str]:
    today = datetime.now().timetuple().tm_yday
    picked = [GH_TOPIC_KEYS[(today + i) % len(GH_TOPIC_KEYS)] for i in range(4)]
    return DISCOVERY_KEYS + [f"gh_topic:{k}" for k in picked]


def snapshot() -> set[str]:
    con = sqlite3.connect(DB)
    ids = {r[0] for r in con.execute("SELECT id FROM items")}
    con.close()
    return ids


def main() -> None:
    before = snapshot()
    keys = discovery_keys()
    print("今日发现线:", ", ".join(keys))
    crawl.run(keys)
    tag_counts = tags.rebuild_tags(DB)
    after = snapshot()
    new_ids = sorted(after - before)

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    new_rows = []
    for nid in new_ids:
        r = con.execute("SELECT title,url,description,source,date FROM items WHERE id=?", (nid,)).fetchone()
        if r:
            new_rows.append(dict(r))
    total = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    sources = con.execute("SELECT COUNT(DISTINCT source) FROM items").fetchone()[0]
    con.close()

    today = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        f"# 有趣网站自动发现 · {today}",
        "",
        f"本次新增 **{len(new_rows)}** 个，图鉴库累计 **{total}** 个 / **{sources}** 个来源。",
        "",
    ]
    for r in new_rows[:40]:
        lines.append(f"- **{r['title']}**（{r['source']}）— {r['description'][:90]} · {r['url']}")
    if len(new_rows) > 40:
        lines.append(f"- …另有 {len(new_rows)-40} 个")
    lines += ["", "## 玩法标签分布", ""]
    for k, v in sorted(tag_counts.items(), key=lambda kv: -kv[1]):
        lines.append(f"- {k}: {v}")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps({
        "date": today, "new": len(new_rows), "total": total, "sources": sources,
        "tag_types": len(tag_counts), "report": str(REPORT),
        "samples": [{"title": r["title"], "url": r["url"], "source": r["source"]} for r in new_rows[:15]],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
