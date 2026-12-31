"""处分计数与积分共用一条命中记录，纠错保留原始执行结果。"""

import secrets
import sqlite3
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .delivery import has_review

BEHAVIOR = {"night": "宵禁", "flood": "刷屏", "repeated": "重复消息"}
DEFAULTS = {
    "points_enabled": False,
    "points_hours": 24,
    "points_content": 2,
    "points_behavior": 1,
    "points_mute": 4,
    "points_review": 6,
}
# 已发出或尚未确认的操作始终参与物理限流，即使事后被标为误判。
LIVE = {"pending", "success", "unknown"}
COUNTED = LIVE | {"counting"}
RESULTS = {
    "counting": "未达门槛",
    "warning": "仅记违规",
    "success": "已禁言",
    "unknown": "处罚待核实",
    "pending": "处理中",
}


def backup_legacy(db, path):
    """旧版首次升级时在线备份一次，包含 WAL 中已提交的页。"""
    columns = {r[1] for r in db.execute("PRAGMA table_info(violations)")}
    tables = {
        r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if columns and "ticket" not in columns:
        version = "0.12.0"
    elif "settings" in tables and "review_tasks" not in tables:
        version = "0.20.0"
    else:
        return
    original = Path(path)
    backup = original.with_name(
        f"{original.name}.bak-before-{version}-{time.time_ns()}"
    )
    with tempfile.TemporaryDirectory(dir=original.parent) as folder:
        copy = Path(folder) / "community.db"
        with closing(sqlite3.connect(copy)) as target:
            db.backup(target)
            if target.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise sqlite3.DatabaseError("旧版群设置备份校验失败")
        copy.chmod(0o600)
        copy.replace(backup)


def migrate(db):
    # 老版本的 violations 表保留所有行，不把历史观察追记为积分。
    db.execute("BEGIN IMMEDIATE")
    existing = {r[1] for r in db.execute("PRAGMA table_info(violations)")}
    for name, sql_type in (
        ("ticket", "TEXT"),
        ("points", "INTEGER NOT NULL DEFAULT 0"),
        ("corrected_by", "INTEGER"),
        ("corrected_at", "INTEGER"),
    ):
        if name not in existing:
            db.execute(f"ALTER TABLE violations ADD COLUMN {name} {sql_type}")
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS violation_id ON violations(ticket) WHERE ticket IS NOT NULL"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS violation_member ON violations(scope, uid, t)"
    )


def total(db, scope, uid, cfg, now):
    return db.execute(
        """SELECT coalesce(sum(points),0) FROM violations
        WHERE scope=? AND uid=? AND t>? AND corrected_at IS NULL AND points>0""",
        (scope, uid, now - 3600 * cfg["points_hours"]),
    ).fetchone()[0]


@dataclass(frozen=True)
class Plan:
    row: int
    result: str
    seconds: int
    count: int
    score: int


def reserve(db, scope, uid, cfg, state, reason, result, approved=False):
    """在同一写事务里先校验限流，再决定记分、警告、处罚或转交复核。"""
    now = int(time.time())
    db.execute("BEGIN IMMEDIATE")
    duration = cfg["seconds"]
    if cfg["escalate"] and result == "pending":
        strikes = db.execute(
            """SELECT count(*) FROM violations WHERE scope=? AND uid=? AND t>?
            AND result='success' AND corrected_at IS NULL""",
            (scope, uid, now - 86400),
        ).fetchone()[0]
        duration = min(state.limit, duration * 2 ** min(strikes, 6))
    previous = db.execute(
        """SELECT uid,result,corrected_at FROM violations
        WHERE scope=? AND t>? AND result IN ('pending','success','unknown','counting','warning','warning_cooldown','review')""",
        (scope, now - 60),
    ).fetchall()
    live = [u for u, r, _ in previous if r in LIVE]
    valid = COUNTED if result == "pending" else {"warning", "warning_cooldown"}
    count = 1 + sum(
        u == uid and r in valid and not corrected for u, r, corrected in previous
    )
    score = delta = 0
    if result in ("warning", "pending"):
        if (
            result == "pending"
            and db.execute(
                "SELECT 1 FROM breakers WHERE scope=? AND until>?", (scope, now)
            ).fetchone()
        ):
            result = "paused"
        elif uid in live:
            result = "limited"
        elif cfg["points_enabled"]:
            delta = cfg["points_behavior" if reason in BEHAVIOR else "points_content"]
            score = total(db, scope, uid, cfg, now) + delta
            if score >= cfg["points_review"] and not approved:
                if any(u == uid and r == "review" for u, r, _ in previous):
                    result = "limited"
                elif cfg["message_human"] and has_review(cfg):
                    result = "review"
                else:
                    result = "held"
            elif result == "pending" and score < cfg["points_mute"]:
                result = "counting"
        elif result == "pending" and count < cfg["repeat"]:
            result = "counting"
        if result == "pending" and len(live) >= cfg["fuse_limit"]:
            db.execute(
                "INSERT OR REPLACE INTO breakers VALUES(?,?)",
                (scope, now + cfg["fuse_minutes"] * 60),
            )
            result = "tripped"
    eligible = result in ("pending", "warning", "counting")
    row = db.execute(
        """INSERT INTO violations(scope,uid,t,reason,result,ticket,points)
        VALUES(?,?,?,?,?,?,?)""",
        (
            scope,
            uid,
            now,
            reason,
            result,
            secrets.token_hex(5) if eligible else None,
            delta if eligible else 0,
        ),
    ).lastrowid
    return Plan(row, result, duration, count, score)


def history(store, scope, uid):
    cfg = store.config(scope)
    now = int(time.time())
    with store.db() as db:
        score = total(db, scope, uid, cfg, now)
        rows = db.execute(
            """SELECT ticket,t,points,result,corrected_at FROM violations
            WHERE scope=? AND uid=? AND ticket IS NOT NULL
            ORDER BY t DESC,rowid DESC LIMIT 6""",
            (scope, uid),
        ).fetchall()
    title = f"来源群 {scope.split(':')[1]} · QQ {uid}"
    if cfg["points_enabled"]:
        title += f" · 近 {cfg['points_hours']} 小时 {score} 分"
    lines = [title]
    for ticket, stamp, points, result, corrected in rows:
        clock = datetime.fromtimestamp(stamp, timezone(timedelta(hours=8)))
        status = "已纠正" if corrected else RESULTS.get(result, "已记录")
        points_label = f" · +{points} 分" if points and not corrected else ""
        lines.append(f"{clock:%m-%d %H:%M} · {ticket} · {status}{points_label}")
    if not rows:
        return title + "\n暂无可复核记录"
    lines.append(f"纠正误判 {scope.split(':')[1]} 编号")
    return "\n".join(lines)


def correct(store, scope, ticket, actor):
    """必须先在 QQ 入口复核来源群权限。编号不可跨群使用，重复纠正不重复扣分。"""
    cfg = store.config(scope)
    now = int(time.time())
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT uid,result,corrected_at FROM violations WHERE scope=? AND ticket=?",
            (scope, ticket),
        ).fetchone()
        if not row:
            raise ValueError("未找到本群的违规记录")
        uid, result, corrected = row
        if uid == actor:
            raise ValueError("不能自行纠正本人的记录")
        if corrected:
            raise ValueError("此记录已纠正")
        if result not in ("success", "unknown", "warning", "counting"):
            raise ValueError("此记录还在处理中，请稍后核实")
        db.execute(
            "UPDATE violations SET corrected_by=?,corrected_at=? WHERE scope=? AND ticket=?",
            (actor, now, scope, ticket),
        )
        return uid, total(db, scope, uid, cfg, now)
