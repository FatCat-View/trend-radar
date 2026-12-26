"""轻量批量中文翻译：MyMemory 免费接口 + SQLite 持久化缓存。

一次请求把多条短文本用换行拼接（<500 字符），按行拆回，减少请求数与配额消耗。
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests

DB_PATH = Path(__file__).resolve().parent / "data" / "radar.db"
API = "https://api.mymemory.translated.net/get"
CN_RE = re.compile(r"[\u4e00-\u9fff]")
TIMEOUT = 18
MAX_CHARS = 480
MAX_LINES = 12
DE_EMAIL = "trendradar@example.com"  # MyMemory 匿名 5k/天；带标识可到 50k/天


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def init_translations() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute(
        """CREATE TABLE IF NOT EXISTS translations (
             h          TEXT PRIMARY KEY,
             zh         TEXT NOT NULL,
             created_at TEXT NOT NULL
           )"""
    )
    con.commit()
    con.close()


def tkey(text: str) -> str:
    return hashlib.sha256((text or "").strip().lower().encode("utf-8")).hexdigest()[:16]


def needs_translation(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 5:
        return False
    return len(CN_RE.findall(t)) / len(t) < 0.15


def get_cached(texts: list[str]) -> dict[str, str]:
    if not texts:
        return {}
    keys = {tkey(t): t for t in texts}
    con = sqlite3.connect(DB_PATH)
    out = {}
    for h, zh in con.execute(
        f"SELECT h, zh FROM translations WHERE h IN ({','.join('?' * len(keys))})", list(keys)
    ):
        out[keys[h]] = zh
    con.close()
    return out


def save_cache(pairs: dict[str, str]) -> None:
    if not pairs:
        return
    con = sqlite3.connect(DB_PATH)
    ts = now_iso()
    con.executemany(
        "INSERT OR REPLACE INTO translations (h, zh, created_at) VALUES (?,?,?)",
        [(tkey(t), zh, ts) for t, zh in pairs.items() if zh and zh != t],
    )
    con.commit()
    con.close()


def translate_batch(texts: list[str]) -> tuple[dict[str, str], str]:
    """返回 (译文映射, 错误信息)。"""
    pending = [t.strip() for t in texts if needs_translation(t) and "\n" not in t]
    pending = list(dict.fromkeys(pending))
    done: dict[str, str] = {}
    error = ""
    batch: list[str] = []
    chars = 0

    def flush() -> None:
        nonlocal batch, chars, error
        if not batch:
            return
        q = "\n".join(batch)
        for attempt in range(2):
            try:
                r = requests.get(
                    API,
                    params={"q": q, "langpair": "en|zh-CN", "de": DE_EMAIL},
                    timeout=TIMEOUT,
                    headers={"User-Agent": "TrendRadar/1.0 (local leaderboard aggregator)"},
                )
                r.raise_for_status()
                data = r.json()
                if data.get("quotaFinished") or data.get("responseStatus") != 200:
                    error = "翻译额度已用尽或接口限流"
                    break
                zh_text = (data.get("responseData") or {}).get("translatedText") or ""
                lines = zh_text.split("\n")
                if len(lines) == len(batch):
                    for src, dst in zip(batch, lines):
                        dst = dst.strip()
                        if dst and dst != src:
                            done[src] = dst
                else:
                    error = "译文行数和输入不匹配，已跳过该批"
                break
            except Exception as exc:
                error = f"{type(exc).__name__}: {str(exc)[:70]}"
        batch, chars = [], 0

    for t in pending:
        # 单条太长则截断，避免超 MyMemory 500 字符上限
        t = t[:200]
        if batch and (chars + len(t) + 1 > MAX_CHARS or len(batch) >= MAX_LINES):
            flush()
        batch.append(t)
        chars += len(t) + 1
    flush()
    if done:
        save_cache(done)
    return done, error


def translate_items(pairs: list[dict]) -> dict:
    """pairs: [{"id": "...", "text": "..."}] -> {"translations": {id: zh}, "error": ""}"""
    cached = get_cached([p["text"] for p in pairs])
    result = {p["id"]: cached[p["text"]] for p in pairs if p["text"] in cached}
    todo = [p for p in pairs if p["text"] not in cached and needs_translation(p["text"])]
    error = ""
    if todo:
        # 按 id 去重文本，避免重复请求
        uniq = list(dict.fromkeys(p["text"][:200] for p in todo))
        zh_map, error = translate_batch(uniq)
        for p in todo:
            zh = zh_map.get(p["text"][:200])
            if zh:
                result[p["id"]] = zh
    return {"translations": result, "cached": len(cached), "error": error}
