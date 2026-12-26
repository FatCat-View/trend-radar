"""玩法主题标签：从标题/描述自动推断，供图鉴与卡片墙按玩法筛选。"""
import json
import re
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).with_name("data").joinpath("radar.db")

# (标签名, 强调色, 正则)
TAGS = [
    ("猫咪宠物", "#e0701c", r"猫|喵|neko|kitten|\bcat\b|\bcats\b|桌宠|宠物|\bdog\b|\bdogs\b|小狗"),
    ("收藏图鉴", "#7048e8", r"图鉴|收集|收藏|卡片|卡册|档案|atlas|collect|gallery|catalog|archive|稀有度|编号"),
    ("每日开卡", "#d6336c", r"抽卡|开包|卡包|盲盒|gacha|card pack|每日.{0,6}(?:抽|卡|包)|零点更新|每\s*10\s*分钟一包|一日一卡"),
    ("像素世界", "#0ca678", r"像素|pixel|16×16|16x16|8-bit|等距|isometric|retro|dos 时代|低分辨率"),
    ("互动地图", "#1c7ed6", r"地图|世界地图|map\b|world|世界|城市漫游|缩放|坐标"),
    ("治愈解压", "#2f9e44", r"解压|治愈|放松|舒缓|暖心|温柔|asmr|relax|satisfying|fidget|squish|捏|泡泡|洗车|削|冥想|呼吸|白噪音|soundscape"),
    ("小屋建造", "#e67700", r"小屋|微缩|tiny|miniature|diorama|建造|建城|家园|村庄|小镇|town|city builder"),
    ("创作 DIY", "#ae3ec9", r"壁纸|头像|捏脸|画画|绘制|涂鸦|编辑器|生成|custom|draw|paint|maker|diy|捏一只|自制|设计"),
    ("互动玩具", "#e8590c", r"玩具|互动|点击|鼠标|追|恶搞|整蛊|沙雕|趣味|toy|interactive|meme|恶作剧|鼠标|整活"),
    ("文字冒险", "#495057", r"文字冒险|解谜|剧情|故事|小说|闯关|puzzle|adventure|rpg|放置"),
    ("AI 玩法", "#3b5bdb", r"\bAI\b|AI(?=[A-Z])|gpt|llm|agent|大模型|人工智能|图像生成|孵化"),
]
TAGS = [(name, color, re.compile(pat, re.I)) for name, color, pat in TAGS]
TAG_COLORS = {name: color for name, color, _ in TAGS}


def infer_tags(title: str, description: str, extra: str = "") -> list[str]:
    text = f"{title or ''} {description or ''} {extra or ''}"
    hit = [name for name, _, pat in TAGS if pat.search(text)]
    # 避免一面全("<所有>")：最多保留 3 个最贴切标签
    return hit[:3] if hit else ["其他创意"]


def ensure_table(con: sqlite3.Connection) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS item_tags (
             item_id TEXT NOT NULL,
             tag TEXT NOT NULL,
             PRIMARY KEY (item_id, tag),
             FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE
           )"""
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_item_tags_tag ON item_tags(tag)")


def rebuild_tags(db: Path = DB_PATH) -> dict:
    con = sqlite3.connect(db)
    ensure_table(con)
    rows = con.execute("SELECT id, title, description, extra, tool FROM items").fetchall()
    con.execute("DELETE FROM item_tags")
    counts: dict[str, int] = {}
    for item_id, title, desc, extra, tool in rows:
        for tag in infer_tags(title, desc, extra or tool or ""):
            con.execute("INSERT OR IGNORE INTO item_tags (item_id, tag) VALUES (?,?)", (item_id, tag))
            counts[tag] = counts.get(tag, 0) + 1
    con.commit()
    con.close()
    return counts


if __name__ == "__main__":
    c = rebuild_tags()
    for k, v in sorted(c.items(), key=lambda kv: -kv[1]):
        print(f"{k:8s} {v}")
