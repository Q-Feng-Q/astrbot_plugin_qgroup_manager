"""审核消息投递与回执。来源群、机器人、接收会话三者绑定。"""

import asyncio
import re
import time

from .onebot import OneBot
from .operations import safe
from .policy import resolve
from .rules import actor_rule

DECISIONS = {
    "批准": "pass",
    "通过": "pass",
    "同意": "pass",
    "拒绝": "reject",
    "忽略": "ignore",
    "通过入群": "pass",
    "拒绝入群": "reject",
    "忽略入群": "ignore",
    "处理申诉": "appeal",
}


def receipt(args):
    return bool(
        len(args) == 2 and args[0] in DECISIONS and re.fullmatch("[0-9a-f]{10,12}", args[1])
    )


class Router:
    def __init__(self, plugin):
        self.p = plugin
        self.store = plugin.store
        with self.store.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS routes(
                bot INTEGER, gid INTEGER, ticket TEXT, kind TEXT, dest INTEGER,
                expires INTEGER, PRIMARY KEY(bot,ticket,dest))""")

    def targets(self, bot, gid):
        cfg = self.store.current(f"{bot}:{gid}")[1]
        result = {int(x) for x in cfg.get("review_users", []) if int(x) != bot}
        group = cfg.get("review_group")
        if group and int(group) != gid:
            result.add(-int(group))
        return result

    def permitted(self, bot, gid, op):
        state = resolve(self.p.config, bot, gid, op)
        return state.enabled and not state.simulate

    async def push(self, call, bot, gid, key, kind, body, op):
        api = OneBot(call, gid)
        ttl = 86400 if kind == "appeal" else 900
        expires = int(time.time()) + ttl

        def log(dest, status):
            self.p.manager.record(
                bot,
                gid,
                0,
                abs(dest),
                "notify",
                0,
                "fixed",
                "review_group" if dest < 0 else "review_user",
                "ignore" if status != "success" else "pass",
                status,
                None,
            )

        if not self.permitted(bot, gid, op):
            return
        dests = self.targets(bot, gid)
        if not dests:
            log(0, "unconfigured")
            return
        with self.store.db() as db:
            db.execute("DELETE FROM routes WHERE expires<=?", (int(time.time()),))

        async def send(dest):
            try:
                if dest > 0 and (
                    actor_rule(self.p.config, bot, gid, dest) or await api.rank(dest) < 2
                ):
                    log(dest, "blocked")
                    return
                if dest not in self.targets(bot, gid) or not self.permitted(bot, gid, op):
                    return
                prefix = "@机器人 " if dest < 0 else ""
                cmd = ("处理申诉 " if kind == "appeal" else "批准 ") + key
                hint = (
                    "24 小时内复核，不自动解除处罚"
                    if kind == "appeal"
                    else "15 分钟内有效，可将批准换成拒绝或忽略"
                )
                message = f"【{dict(join='入群审核', appeal='申诉复核', risk='操作审批')[kind]}】来源群 {gid}\n{safe(body, 520)}\n{prefix}{cmd}\n{hint}"
                if dest < 0:
                    await api.call_private(
                        "send_group_msg", group_id=-dest, message=message, auto_escape=True
                    )
                else:
                    await api.call_private(
                        "send_private_msg", user_id=dest, message=message, auto_escape=True
                    )
                with self.store.db() as db:
                    db.execute(
                        "INSERT OR IGNORE INTO routes VALUES(?,?,?,?,?,?)",
                        (bot, gid, key, kind, dest, expires),
                    )
                log(dest, "success")
            except Exception:
                log(dest, "failed")

        await asyncio.gather(*(send(d) for d in dests))

    async def handle(self, call, bot, chat, actor, args, mid):
        if not receipt(args) or not actor or actor == bot:
            return
        dest = -chat if chat else actor
        cmd, key = args
        with self.store.db() as db:
            row = db.execute(
                "SELECT gid,kind,expires FROM routes WHERE bot=? AND ticket=? AND dest=?",
                (bot, key, dest),
            ).fetchone()
        if not row:
            return
        gid, kind, expires = row

        def valid():
            return (
                expires > time.time()
                and dest in self.targets(bot, gid)
                and not actor_rule(self.p.config, bot, gid, actor)
            )

        try:
            if not valid() or await OneBot(call, gid).rank(actor) < 2 or not valid():
                return "审核已过期、配置已变更或没有原群管理权限"
            decision = DECISIONS[cmd]
            if kind == "appeal":
                if decision != "appeal":
                    return "请使用 处理申诉 编号"
                if not self.permitted(bot, gid, "mute"):
                    return "原群已停用或处于模拟模式"
                return await self.p.activities.handle(call, bot, gid, actor, False, args, mid)
            if decision == "appeal" or (kind != "join" and cmd.endswith("入群")):
                return "审核指令与任务类型不符"
            if kind == "join":
                return await self.p.review.decide(
                    key, bot, gid, actor, False, decision, guard=valid
                )
            action = {"pass": "批准", "reject": "拒绝", "ignore": "忽略"}[decision]
            return await self.p.manager.handle(
                call,
                self.p.config,
                bot,
                gid,
                actor,
                False,
                [action, key],
                f"review:{dest}:{mid}" if mid else None,
                review_guard=valid,
            )
        except Exception:
            return "未确认审核结果，请核对原群权限和审计记录"
