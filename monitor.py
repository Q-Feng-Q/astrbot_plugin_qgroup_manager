"""复核临期提醒和群身份巡检。不创建新审批，不延长原任务期限。"""

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from .delivery import message_change, same_rules
from .policy import group_allowed, group_scopes, model_authorized
from .review_texts import choice_text

log = logging.getLogger(__name__)
TASKS = {
    "appeal": "成员申诉",
    "join": "入群申请",
    "risk": "操作审批",
    "message": "群消息复核",
    "command": "指令复核",
    "card": "名片复核",
}
ISSUES = {
    "member": "当前是普通成员，无法执行禁言等管理操作。",
    "missing": "最新群列表中没有此群，请核对机器人是否已退群。",
    "unknown": "暂时无法核对群内身份，请检查协议连接和群权限。",
    "offline": "未获取到该账号的在线连接或群列表。",
}


class ReminderLog:
    def __init__(self, store):
        self.store = store
        with self.store.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS routes(
                    bot INTEGER,gid INTEGER,ticket TEXT,kind TEXT,dest INTEGER,
                    expires INTEGER,PRIMARY KEY(bot,ticket,dest));
                CREATE TABLE IF NOT EXISTS review_reminders(
                    bot INTEGER,ticket TEXT,dest INTEGER,expires INTEGER,
                    PRIMARY KEY(bot,ticket,dest));
                CREATE TABLE IF NOT EXISTS role_checks(
                    scope TEXT PRIMARY KEY,role TEXT,checked INTEGER,alerted INTEGER);
                CREATE INDEX IF NOT EXISTS review_due ON routes(expires);
            """)

    def due(self, now):
        with self.store.db() as db:
            db.execute("DELETE FROM review_reminders WHERE expires<=?", (now,))
            return db.execute(
                """SELECT r.bot,r.gid,r.ticket,r.kind,r.dest,r.expires FROM routes r
                LEFT JOIN review_reminders m ON m.bot=r.bot AND m.ticket=r.ticket AND m.dest=r.dest
                WHERE r.expires>? AND r.expires<=? AND m.ticket IS NULL ORDER BY r.expires""",
                (now, now + 14 * 60),
            ).fetchall()

    def claim(self, bot, gid, key, kind, dest, expires, now):
        with self.store.db() as db:
            return (
                db.execute(
                    """INSERT OR IGNORE INTO review_reminders
                SELECT bot,ticket,dest,expires FROM routes
                WHERE bot=? AND gid=? AND ticket=? AND kind=? AND dest=? AND expires=? AND expires>?""",
                    (bot, gid, key, kind, dest, expires, now),
                ).rowcount
                == 1
            )

    def record_role(self, scope, role, now, *, can_send=True):
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT role,alerted FROM role_checks WHERE scope=?", (scope,)
            ).fetchone()
            alerted = old[1] if old and old[0] == role else 0
            notify = (
                can_send
                and role in ISSUES
                and role != "offline"
                and (not alerted or now - alerted >= 3600)
            )
            db.execute(
                "INSERT OR REPLACE INTO role_checks VALUES(?,?,?,?)",
                (scope, role, now, now if notify else alerted),
            )
            return notify


class Monitor:
    def __init__(self, plugin):
        self.p = plugin
        self.router = plugin.router
        self.store = plugin.store
        self.directory = plugin.panel.directory
        self.next_scan = 0
        self.journal = self.router.reminders

    def authorized(self, bot, gid, op):
        return group_allowed(
            self.p.config, f"{bot}:{gid}", "auto_groups"
        ) and self.router.permitted(bot, gid, op)

    def pending(self, bot, gid, key, kind, cfg):
        """返回原操作名。路由仍存在并不表示审批尚未被其他接收人处理。"""
        scope = f"{bot}:{gid}"
        now = time.time()
        if kind in ("join", "message", "card", "command"):
            status = self.router.queue.get(key, bot, gid, kind)
            if not status or status[0] != "waiting" or status[2] <= now:
                return None
        if kind == "join":
            item = self.p.review.pending.get(key)
            if (
                item
                and item.expires > now
                and (item.bot, item.group) == (bot, gid)
                and self.p.review.current(item)
            ):
                return "join"
        elif kind == "appeal":
            with self.store.db() as db:
                if db.execute(
                    "SELECT 1 FROM appeals WHERE id=? AND scope=? AND reviewer IS NULL AND t>?",
                    (key, scope, now - 86400),
                ).fetchone():
                    return "mute"
        elif kind == "risk":
            row = self.p.manager.approvals.lookup(key, bot, gid)
            if row:
                return row[1]
        elif kind in ("command", "card", "message"):
            tasks = {
                "command": self.router.commands,
                "card": self.router.cards,
                "message": self.router.flags,
            }
            item = tasks[kind].get(key)
            if not item or item[1:3] != (bot, gid) or item[0] + 900 <= now:
                return None
            if kind == "message":
                if (
                    item[4] is not None
                    and not message_change(cfg, item[5])
                    and (item[7] or model_authorized(self.p.config, scope))
                ):
                    return "mute"
            elif same_rules(cfg, item[7]):
                return item[6] if kind == "command" else item[5]
        return None

    async def remind(self, bot, gid, key, kind, dest, expires):
        scope = f"{bot}:{gid}"
        cfg = self.store.config(scope)
        minutes = cfg["review_reminder"]
        if not minutes or not 0 < expires - time.time() <= minutes * 60:
            return
        op = self.pending(bot, gid, key, kind, cfg)
        if (
            not op
            or not self.authorized(bot, gid, op)
            or dest not in self.router.targets(bot, gid)
        ):
            return
        call = self.directory.calls.get(scope) or self.p.activities.calls.get(
            (bot, gid)
        )
        if not call:
            await self.directory.discover()
            call = self.directory.calls.get(scope)
        if not call:
            return

        def valid():
            return (
                time.time() < expires
                and self.authorized(bot, gid, op)
                and self.store.unchanged(scope, cfg)
                and self.pending(bot, gid, key, kind, cfg) == op
            )

        if not valid():
            return
        if not self.journal.claim(bot, gid, key, kind, dest, expires, int(time.time())):
            return
        deadline = datetime.fromtimestamp(expires, timezone(timedelta(hours=8)))
        blocked = kind == "join" and getattr(
            self.p.review.pending.get(key), "blocked", False
        )
        body = dict(
            task_kind=kind,
            任务=TASKS[kind],
            编号=key,
            到期时间=f"{deadline:%H:%M:%S}",
            选项=choice_text(kind, blocked),
        )
        await self.router.push(
            call,
            bot,
            gid,
            key,
            "reminder",
            body,
            op,
            only_dest=dest,
            guard=valid,
            blocked=blocked,
        )

    async def check_role(self, scope, bots):
        bot, gid = map(int, scope.split(":"))
        if not self.authorized(bot, gid, "mute"):
            return
        if str(bot) not in bots:
            role = "offline"
        elif scope not in self.directory.entries:
            role = "missing"
        else:
            role = await self.directory.role(scope)
        cfg = self.store.config(scope)

        def valid():
            return (
                self.authorized(bot, gid, "mute")
                and self.store.config(scope)["review_role_watch"]
            )

        if not cfg["review_role_watch"] or not valid():
            return
        call = self.directory.bot_calls.get(bot)
        if self.journal.record_role(
            scope,
            role,
            int(time.time()),
            can_send=bool(call and self.router.targets(bot, gid)),
        ):
            await self.router.push(
                call,
                bot,
                gid,
                None,
                "role_watch",
                dict(异常说明=ISSUES[role]),
                "mute",
                guard=valid,
            )

    async def roles(self):
        managed, invalid = group_scopes(self.p.config)
        if invalid or self.p.config.get("emergency_stop", True) is not False:
            return
        watching = [
            k
            for k in managed
            if self.authorized(*map(int, k.split(":")), "mute")
            and self.store.config(k)["review_role_watch"]
        ]
        if not watching:
            return
        directory = await self.directory.discover()
        for i in range(0, len(watching), 4):
            await asyncio.gather(
                *(self.check_role(k, directory["bots"]) for k in watching[i : i + 4])
            )

    async def run(self):
        while True:
            try:
                if self.p.config.get("emergency_stop", True) is False:
                    due = self.journal.due(int(time.time()))
                    for i in range(0, len(due), 4):
                        await asyncio.gather(
                            *(self.remind(*row) for row in due[i : i + 4])
                        )
                    if time.monotonic() >= self.next_scan:
                        self.next_scan = time.monotonic() + 300
                        await self.roles()
            except Exception as exc:
                log.warning("审核提醒或群身份检查未完成 %s", type(exc).__name__)
            await asyncio.sleep(25)
