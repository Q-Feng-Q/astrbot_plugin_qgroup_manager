"""踢人、拉黑、清理共用同一滚动窗口。先在 SQLite 预留人数，再调用 QQ。"""

import math
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass

from .names import members
from .onebot import Rejected

LIMIT = 5
WINDOW = 10 * 60
COOLDOWN = 10 * 60


class Stopped(Exception):
    """批次中途停止时只报告确切已完成的数量，不包含目标信息。"""

    def __init__(self, completed, reason):
        self.completed = completed
        self.reason = reason


@dataclass(frozen=True)
class Pause:
    until: float
    first: bool = False

    def text(self):
        seconds = max(1, math.ceil(self.until - time.time()))
        return (
            f"本群踢人、拉黑和清理已暂停，约 {math.ceil(seconds / 60)} 分钟后自动恢复。"
            "本次未执行，不会自动重试。"
        )


class KickGuard:
    def __init__(self, path):
        self.path = path

    @staticmethod
    def migrate(db):
        db.execute("""CREATE TABLE IF NOT EXISTS kick_slots(
            bot INTEGER NOT NULL, gid INTEGER NOT NULL, request TEXT NOT NULL,
            seq INTEGER NOT NULL, stamp REAL NOT NULL, sent INTEGER NOT NULL,
            PRIMARY KEY(request,seq))""")
        db.execute("CREATE INDEX IF NOT EXISTS kick_time ON kick_slots(stamp)")
        db.execute("""CREATE TABLE IF NOT EXISTS kick_pauses(
            bot INTEGER NOT NULL, gid INTEGER NOT NULL, until REAL NOT NULL,
            PRIMARY KEY(bot,gid))""")

    def status(self, bot, gid):
        now = time.time()
        with closing(sqlite3.connect(self.path)) as db:
            count, until = db.execute(
                """SELECT (SELECT count(*) FROM kick_slots
                    WHERE bot=? AND gid=? AND stamp>?),
                    coalesce((SELECT until FROM kick_pauses WHERE bot=? AND gid=?),0)""",
                (bot, gid, now - WINDOW, bot, gid),
            ).fetchone()
        return count, max(0, math.ceil(until - now))

    def reserve(self, bot, gid, request, size):
        """整批预留，超额时整批拒绝。并发超限仅首次创建暂停和提醒。"""
        if not request or not 1 <= size <= LIMIT:
            raise ValueError("无效的踢人请求")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            db.execute("DELETE FROM kick_slots WHERE stamp<=?", (now - WINDOW,))
            db.execute("DELETE FROM kick_pauses WHERE until<=?", (now,))
            row = db.execute(
                "SELECT until FROM kick_pauses WHERE bot=? AND gid=?", (bot, gid)
            ).fetchone()
            if row:
                return Pause(row[0])
            used = db.execute(
                "SELECT count(*) FROM kick_slots WHERE bot=? AND gid=?", (bot, gid)
            ).fetchone()[0]
            if used + size > LIMIT:
                until = now + COOLDOWN
                db.execute("INSERT INTO kick_pauses VALUES(?,?,?)", (bot, gid, until))
                return Pause(until, True)
            db.executemany(
                "INSERT INTO kick_slots VALUES(?,?,?,?,?,0)",
                [(bot, gid, request, seq, now) for seq in range(size)],
            )
        return None

    def resume(self, bot, gid):
        """只有解除一轮尚未到期的暂停才清空该群的旧计数。"""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "DELETE FROM kick_pauses WHERE bot=? AND gid=? AND until>?",
                (bot, gid, time.time()),
            ).rowcount:
                return False
            db.execute("DELETE FROM kick_slots WHERE bot=? AND gid=?", (bot, gid))
            return True

    async def execute(self, api, request, targets, op, guard, check_cleanup):
        """仅核销已发出的请求，超时无法确认结果时保留名额，不重试。"""
        sent = 0
        try:
            for seq, uid in enumerate(targets):
                if op == "cleanup" and (issue := await check_cleanup(uid)):
                    raise Stopped(sent, issue)
                if not guard():
                    raise Stopped(sent, "授权已变化")
                with closing(sqlite3.connect(self.path)) as db, db:
                    # 群主恢复时清掉旧的预留，旧批次不能再占用新一轮名额。
                    now = time.time()
                    updated = db.execute(
                        """UPDATE kick_slots SET stamp=?, sent=1
                        WHERE request=? AND seq=? AND sent=0 AND bot=? AND gid=?
                        AND stamp>? AND NOT EXISTS (SELECT 1 FROM kick_pauses
                        WHERE bot=? AND gid=? AND until>?)""",
                        (
                            now,
                            request,
                            seq,
                            api.bot,
                            api.group,
                            now - WINDOW,
                            api.bot,
                            api.group,
                            now,
                        ),
                    )
                    if not updated.rowcount:
                        raise Stopped(sent, "踢人已暂停或预留名额已失效")
                sent += 1
                try:
                    await api.request(
                        "set_group_kick",
                        user_id=uid,
                        reject_add_request=op == "blacklist",
                    )
                except Rejected:
                    sent -= 1
                    raise
        finally:
            if sent < len(targets):
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.execute(
                        "DELETE FROM kick_slots WHERE request=? AND seq>=?",
                        (request, sent),
                    )

    async def warn(self, api, pause, guard):
        """仅在来源群真实提及群主，投递失败时让调用方用常规回复兜底。"""
        if not pause.first:
            return pause.text()
        text = (
            f" 本次操作将超过 {WINDOW // 60} 分钟内移出 {LIMIT} 人的上限。\n"
            f"{pause.text()}\n群主是否需要提前恢复？如需恢复，请发「@机器人 恢复踢人」。"
        )
        try:
            owners = {
                int(m["user_id"])
                for m in await members(api)
                if m.get("role") == "owner"
            }
            if owners == {api.bot}:
                return "机器人是本群群主。" + pause.text()
            if len(owners) != 1:
                raise ValueError("无法确定唯一群主")
            owner = owners.pop()
            if not guard() or not self.status(api.bot, api.group)[1]:
                return "本次操作超过踢人上限，未执行。"
            await api.request(
                "send_group_msg",
                message=[
                    {"type": "at", "data": {"qq": str(owner)}},
                    {"type": "text", "data": {"text": text}},
                ],
            )
        except Exception:  # noqa: BLE001 - 通知失败时保留暂停，用群回复兜底
            return "【请群主留意】" + text
        return None
