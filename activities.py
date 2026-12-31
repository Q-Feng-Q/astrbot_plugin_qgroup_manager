"""分群投票、申诉和定时推送。投票不直接授予群权限。"""

import asyncio
import re
import secrets
import time
from datetime import datetime

from . import review_texts
from .community import TZ
from .onebot import OneBot
from .policy import group_allowed, resolve
from .review_queue import Refusal
from .stats_periods import local_time

WORDS = {
    "群规": "group_rules",
    "查看群规": "group_rules",
    "投票禁言": "vote",
    "赞同": "vote",
    "反对": "vote",
    "申诉": "appeal",
    "处理申诉": "appeal",
    "不活跃成员": "inactive",
    "管理日报": "daily",
    "管理榜": "daily",
}


class Activities:
    def __init__(self, store, manager, config):
        self.store, self.manager, self.config = store, manager, config
        self.calls = {}
        self.statistics = None
        with store.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS polls(id TEXT PRIMARY KEY,scope TEXT,actor INTEGER,
                  target INTEGER,seconds INTEGER,expires INTEGER,state TEXT,source TEXT UNIQUE);
                CREATE TABLE IF NOT EXISTS ballots(id TEXT,uid INTEGER,vote INTEGER,PRIMARY KEY(id,uid));
                CREATE TABLE IF NOT EXISTS appeals(id TEXT PRIMARY KEY,scope TEXT,uid INTEGER,
                  t INTEGER,reason TEXT,reviewer INTEGER);
                CREATE TABLE IF NOT EXISTS reports(scope TEXT,day TEXT,PRIMARY KEY(scope,day));
            """)

    def daily(self, bot, gid):
        import sqlite3
        from contextlib import closing

        with closing(sqlite3.connect(self.manager.path)) as db:
            rows = db.execute(
                """SELECT actor,count(*) FROM audit WHERE bot=? AND gid=?
                AND result='success' AND operation!='member'
                AND date(created,'+8 hours')=date('now','+8 hours')
                GROUP BY actor ORDER BY count(*) DESC LIMIT 10""",
                (bot, gid),
            ).fetchall()
        return "今日操作榜\n" + (
            "\n".join(f"{u} · {n}次" for u, n in rows) or "暂无操作"
        )

    async def tick(self, now):
        now = local_time(now)
        day = str(now.date())
        for (bot, gid), call in list(self.calls.items()):
            scope = f"{bot}:{gid}"
            try:
                if not group_allowed(self.config, scope, "auto_groups"):
                    continue
                state = resolve(self.config, bot, gid, "report")
                if not state.enabled or state.simulate:
                    continue
                cfg = self.store.config(scope)
                if not cfg["stats"] or cfg["report_at"] != now.strftime("%H:%M"):
                    continue
                with self.store.db() as db:
                    if not db.execute(
                        "INSERT OR IGNORE INTO reports VALUES(?,?)", (scope, day)
                    ).rowcount:
                        continue
                api = OneBot(call, gid, self.store, bot)
                if cfg["report_image"] and self.statistics is not None:
                    from .dashboard import summary
                    from .stats_periods import parse_period
                    from .stats_service import image_message

                    data = await self.statistics.read(
                        scope, parse_period(cfg["period"], now), call, now
                    )
                    try:
                        png = await self.statistics.render(data)
                    except (ImportError, OSError, ValueError):
                        png = None
                    if (
                        not group_allowed(self.config, scope, "auto_groups")
                        or resolve(self.config, bot, gid, "report") != state
                        or self.store.config(scope) != cfg
                        or (bot, gid) not in self.calls
                    ):
                        continue
                    api = OneBot(self.calls[bot, gid], gid, self.store, bot)
                    if png:
                        await api.request("send_group_msg", message=image_message(png))
                    else:
                        await api.request(
                            "send_group_msg", message=summary(data), auto_escape=True
                        )
                    continue
                text = (
                    self.store.report(scope, 0, cfg["period"], now=now)
                    + "\n"
                    + self.daily(bot, gid)
                )
                await api.request("send_group_msg", message=text, auto_escape=True)
            except Exception as exc:
                from astrbot.api import logger

                logger.warning(f"群管定时推送未确认 {type(exc).__name__}")

    async def run(self):
        while True:
            if self.statistics is not None:
                self.statistics.expire()
            if hasattr(self.manager, "router"):
                try:
                    self.manager.router.expire()
                    self.manager.router.p.review.expire()
                except Exception as exc:
                    from astrbot.api import logger

                    logger.warning(f"清理过期审核失败 {type(exc).__name__}")
            await self.tick(datetime.now(TZ))
            await asyncio.sleep(25)

    def resolve_appeal(self, bot, gid, actor, key):
        """调用方已核验来源群管理员身份。申诉复核只登记处理人，不解除处罚。"""
        scope = f"{bot}:{gid}"
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT uid,t,reviewer FROM appeals WHERE scope=? AND id=?",
                (scope, key),
            ).fetchone()
            if not row:
                return Refusal(
                    "申诉记录不存在", "未找到对应的申诉，请核对原通知。", "skipped"
                )
            uid, created, reviewer = row
            if created + 86400 <= time.time() or reviewer == 0:
                return Refusal(
                    "申诉已过期", "这条申诉已超过 24 小时，请成员重新提交。", "expired"
                )
            if actor == uid:
                return Refusal(
                    "审核人是申诉人本人", "不能复核自己的申诉，请其他管理员或群主处理。"
                )
            if reviewer is not None:
                return Refusal(
                    "申诉已复核", "已有管理员复核了这条申诉，请勿重复处理。", "skipped"
                )
            db.execute(
                "UPDATE appeals SET reviewer=? WHERE scope=? AND id=? AND reviewer IS NULL",
                (actor, scope, key),
            )
        self.manager.record(
            bot,
            gid,
            actor,
            uid,
            "appeal",
            0,
            "human",
            "review",
            "处理申诉",
            "success",
            None,
        )
        return "已复核，处罚未改变"

    async def handle(self, call, bot, gid, actor, admin, args, mid):
        from .rules import action_denied, actor_rule

        scope = f"{bot}:{gid}"
        state = resolve(self.config, bot, gid, "mute")
        if not state.enabled or actor_rule(self.config, bot, gid, actor):
            return "管理功能未开放"
        cfg = self.store.config(scope)
        api = OneBot(call, gid, self.store, bot)
        cmd = args[0]
        if action_denied(self.config, bot, gid, actor, WORDS.get(cmd, cmd)):
            return "没有该操作权限"
        now = int(time.time())
        if cmd in ("群规", "查看群规"):
            if len(args) != 1:
                return "请直接 @机器人 群规"
            public = cfg["group_rules"].strip()
            return (
                "【本群群规】\n" + public
                if public
                else "本群尚未设置公开群规，请查看群公告。"
            )
        if cmd == "申诉":
            if len(args) < 2 or len(" ".join(args[1:])) > 120:
                return "请附上不超过120字的理由"
            if cfg["appeal_enabled"] and hasattr(self.manager, "router"):
                verdict, layer = await self.manager.router.p.semantic.content(
                    scope, actor, "appeal", " ".join(args[1:]), cfg
                )
                if (
                    not self.store.unchanged(scope, cfg)
                    or resolve(self.config, bot, gid, "mute") != state
                ):
                    return
                self.manager.record(
                    bot,
                    gid,
                    actor,
                    actor,
                    "appeal",
                    0,
                    layer,
                    "content",
                    verdict,
                    "selected",
                    None,
                )
                if verdict in ("deny", "ignore"):
                    return "申诉不符合受理条件" if verdict == "deny" else None
            key = secrets.token_hex(5)
            with self.store.db() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "UPDATE appeals SET reviewer=0 WHERE reviewer IS NULL AND t<=?",
                    (now - 86400,),
                )
                if db.execute(
                    "SELECT 1 FROM appeals WHERE scope=? AND uid=? AND reviewer IS NULL",
                    (scope, actor),
                ).fetchone():
                    return "已有未处理的申诉"
                db.execute(
                    "INSERT INTO appeals VALUES(?,?,?,?,?,NULL)",
                    (key, scope, actor, now, " ".join(args[1:])),
                )
            if hasattr(self.manager, "router"):
                await self.manager.router.push(
                    call,
                    bot,
                    gid,
                    key,
                    "appeal",
                    dict(
                        QQ=str(actor), 申诉理由=review_texts.snippet(" ".join(args[1:]))
                    ),
                    "mute",
                    public_body={"申诉理由": "已隐藏，请私下核实"},
                )
                return
            return f"申诉已登记 {key}，等待管理员复核"
        if cmd in ("赞同", "反对") and len(args) == 2:
            if not cfg["votes"]:
                return "投票未开放"
            await api.rank(actor)
            with self.store.db() as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    """SELECT actor,target,seconds FROM polls WHERE id=? AND scope=?
                                AND expires>? AND state='open'""",
                    (args[1], scope, now),
                ).fetchone()
                if not row or actor in row[:2]:
                    return "投票已结束或不能参与本次投票"
                if not db.execute(
                    "INSERT OR IGNORE INTO ballots VALUES(?,?,?)",
                    (args[1], actor, int(cmd == "赞同")),
                ).rowcount:
                    return "请勿重复投票"
                yes, total = db.execute(
                    "SELECT sum(vote),count(*) FROM ballots WHERE id=?", (args[1],)
                ).fetchone()
                if max(yes, total - yes) < cfg["votes"]:
                    return f"赞同 {yes} · 反对 {total - yes}"
                passed = yes > total - yes
                db.execute(
                    "UPDATE polls SET state=? WHERE id=?",
                    ("passed" if passed else "failed", args[1]),
                )
            return (
                f"投票通过。请管理员核实后 @机器人 禁言 {row[1]} {row[2]}秒"
                if passed
                else "投票未通过"
            )
        if await api.management_rank(actor) < 2 and not admin:
            return "需要群管理权限"
        if cmd in ("管理日报", "管理榜"):
            return self.daily(bot, gid)
        if cmd == "处理申诉" and len(args) == 2:
            return self.resolve_appeal(bot, gid, actor, args[1])
        if cmd == "不活跃成员":
            days = (
                int(args[1])
                if len(args) == 2 and re.fullmatch("[1-9][0-9]?", args[1])
                else 30
            )
            members = await api.request("get_group_member_list", no_cache=True)
            if not api.grants_current():
                return "机器人管理员权限已变化，请重新核实"
            result = [
                str(m["user_id"])
                for m in members
                if m.get("role") == "member"
                and 0
                < max(int(m.get("last_sent_time", 0)), int(m.get("join_time", 0)))
                < now - days * 86400
            ]
            return f"{days}天未发言 {len(result)} 人（前20位）" + "、".join(result[:20])
        if cmd == "投票禁言" and cfg["votes"] and len(args) == 3 and mid:
            from .manager import duration

            seconds = duration(args[2])
            target = int(args[1])
            if (
                target in (actor, bot)
                or seconds > state.limit
                or not await api.permitted(actor, bot, target, admin)
            ):
                return "目标或时长不允许"
            key = secrets.token_hex(4)
            with self.store.db() as db:
                if not db.execute(
                    "INSERT OR IGNORE INTO polls VALUES(?,?,?,?,?,?,?,?)",
                    (
                        key,
                        scope,
                        actor,
                        target,
                        seconds,
                        now + 300,
                        "open",
                        f"{scope}:{mid}",
                    ),
                ).rowcount:
                    return "投票已发起"
            return f"提议禁言 {target} 共 {seconds} 秒，5 分钟内 @机器人 赞同 {key} 或 反对 {key}，先达 {cfg['votes']} 票结束。"
        return "请检查命令参数和投票设置"
