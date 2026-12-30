"""审核消息投递与回执。来源群、机器人、接收会话三者绑定。"""

import asyncio
import re
import secrets
import time

from .delivery import destinations
from .monitor import ReminderLog
from .onebot import OneBot
from .operations import safe
from .policy import group_allowed, model_authorized, resolve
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
    if args and args[0] in ("违规记录", "纠正误判"):
        return True
    return bool(
        len(args) == 2
        and args[0] in DECISIONS
        and re.fullmatch("[0-9a-f]{10,12}", args[1])
    )


def review_text(kind, gid, dest, key, body, public_body=None):
    """同群默认只显示安全摘要，私聊或指定审核群可查看复核详情。"""
    if kind in ("reminder", "role_watch"):
        title = "审核即将到期" if kind == "reminder" else "机器人权限异常"
        return f"【{title}】来源群 {gid}\n{safe(body, 420)}"
    if kind == "alert":
        return "【处罚暂停】" + safe(body, 420)
    local = dest == -gid
    detail = (public_body or "请群主或管理员核对原请求。") if local else body
    title = {
        "join": "入群审核",
        "join_result": "入群审核结果",
        "appeal": "申诉复核",
        "risk": "操作审批",
        "message": "群消息复核",
        "command": "指令复核",
        "card": "名片审核",
    }[kind]
    source = "" if local else f"来源群 {gid}\n"
    message = f"【{title}】{source}{safe(detail, 520)}"
    if kind == "join_result":
        return message
    prefix = "@机器人 " if dest < 0 else ""
    if kind == "appeal":
        command, hint = "处理申诉", "24 小时内复核，不自动解除处罚"
        quote = "「处理申诉」"
    else:
        command, hint = "批准", "15 分钟内有效，可将批准换成拒绝或忽略"
        quote = "「批准」「拒绝」或「忽略」"
    return f"{message}\n{prefix}{command} {key}\n{hint}\n可直接引用本条回复{quote}"


class Router:
    def __init__(self, plugin):
        self.p = plugin
        self.flags = {}
        self.cards = {}
        self.commands = {}
        self.store = plugin.store
        self.reminders = ReminderLog(self.store)
        with self.store.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS review_quotes(
              bot INTEGER,dest INTEGER,mid TEXT,ticket TEXT,expires INTEGER,
              PRIMARY KEY(bot,dest,mid))""")

    def quoted(self, bot, chat, actor, parts):
        replies = [value for kind, value in parts if kind == "reply"]
        if len(replies) != 1 or any(
            kind not in ("reply", "at", "text")
            or (kind == "at" and str(value) != str(bot))
            for kind, value in parts
        ):
            return
        word = "".join(value for kind, value in parts if kind == "text").strip()
        if word not in DECISIONS:
            return
        with self.store.db() as db:
            row = db.execute(
                "SELECT ticket FROM review_quotes WHERE bot=? AND dest=? AND mid=? AND expires>?",
                (bot, -chat if chat else actor, str(replies[0]), int(time.time())),
            ).fetchone()
        return [word, row[0]] if row and row[0] else None

    def targets(self, bot, gid):
        cfg = self.store.current(f"{bot}:{gid}")[1]
        return destinations(cfg, bot, gid)

    def source(self, bot, chat, actor, args):
        """响应跨群或私聊回执时，沿用发起审核的群的调试设置。"""
        if args[0] in ("违规记录", "纠正误判"):
            return (
                int(args[1])
                if len(args) == 3 and re.fullmatch("[1-9][0-9]{4,11}", args[1])
                else 0
            )
        with self.store.db() as db:
            row = db.execute(
                "SELECT gid FROM routes WHERE bot=? AND ticket=? AND dest=?",
                (bot, args[1], -chat if chat else actor),
            ).fetchone()
        return row[0] if row else 0

    def permitted(self, bot, gid, op):
        state = resolve(self.p.config, bot, gid, op)
        return state.enabled and not state.simulate

    def expire(self):
        now = time.time()
        for table, op in (
            (self.flags, "message"),
            (self.cards, "card"),
            (self.commands, "command"),
        ):
            for key, task in list(table.items()):
                if task[0] + 900 > now:
                    continue
                table.pop(key)
                _, bot, gid, uid = task[:4]
                if op == "message" and task[4] is None:
                    continue
                if self.store.config(f"{bot}:{gid}")["timeout_policy"] == "audit":
                    self.p.manager.record(
                        bot,
                        gid,
                        0,
                        uid,
                        op,
                        0,
                        "human",
                        "review",
                        "ignore",
                        "expired",
                        None,
                    )
        with self.store.db() as db:
            db.execute("DELETE FROM routes WHERE expires<=?", (int(now),))
            db.execute("DELETE FROM review_quotes WHERE expires<=?", (int(now),))

    async def command(self, call, bot, gid, actor, word, target, command, op, cfg):
        now = time.time()
        self.commands = {k: v for k, v in self.commands.items() if v[0] > now - 900}
        if any(
            v[1:4] == (bot, gid, actor) and v[0] > now - 15
            for v in self.commands.values()
        ):
            return
        key = secrets.token_hex(6)
        self.commands[key] = (now, bot, gid, actor, target, command, op, cfg)
        await self.push(
            call,
            bot,
            gid,
            key,
            "command",
            f"申请人 QQ {actor} · 未识别动词「{word}」 · 候选指令 {command} · 批准只返回标准写法，不执行操作",
            op,
            public_body=f"申请人 QQ {actor} · 请核对原指令，批准只返回标准写法。",
        )

    def decide_command(self, bot, gid, actor, key, decision):
        task = self.commands.get(key)
        if not task or task[1:3] != (bot, gid) or task[0] + 900 <= time.time():
            return "指令已处理或已过期"
        _, _, _, requester, target, command, op, cfg = task
        if (
            actor in (requester, target)
            or not self.permitted(bot, gid, op)
            or not self.store.unchanged(f"{bot}:{gid}", cfg)
            or actor_rule(self.p.config, bot, gid, requester)
        ):
            return "不能自批或配置已变化"
        self.commands.pop(key)
        self.p.manager.record(
            bot,
            gid,
            actor,
            target,
            op,
            0,
            "human",
            "unmatched",
            decision,
            "suggested" if decision == "pass" else "ignored",
            None,
        )
        return {
            "pass": f"已确认写法，未执行。请在原群发送 @机器人 {command}",
            "reject": "已拒绝",
            "ignore": "已忽略",
        }[decision]

    async def card(self, call, bot, gid, actor, target, op, value, cfg, mid):
        now = time.time()
        self.cards = {k: t for k, t in self.cards.items() if t[0] > now - 900}
        if any(t[1:4] == (bot, gid, actor) for t in self.cards.values()):
            return
        key = secrets.token_hex(6)
        self.cards[key] = (now, bot, gid, actor, target, op, value, cfg, mid)
        await self.push(
            call,
            bot,
            gid,
            key,
            "card",
            f"申请人 QQ {actor} · 目标 QQ {target} · 新名片 {value}",
            op,
            public_body=f"申请人 QQ {actor} · 目标 QQ {target} · 请核对原名片修改请求。",
        )

    async def decide_card(self, call, bot, gid, key, actor, decision, valid):
        task = self.cards.get(key)
        if not task or task[1:3] != (bot, gid) or task[0] + 900 <= time.time():
            return "名片申请已处理或过期"
        _, _, _, requester, target, op, value, cfg, mid = task

        def guard():
            return (
                valid()
                and self.permitted(bot, gid, op)
                and self.store.unchanged(f"{bot}:{gid}", cfg)
            )

        if actor in (target, requester) or not guard():
            return "不能自批或配置已更改"
        self.cards.pop(key)
        self.p.manager.record(
            bot,
            gid,
            actor,
            target,
            op,
            0,
            "human",
            "review",
            decision,
            "confirmed" if decision == "pass" else "ignored",
            None,
        )
        if decision != "pass":
            return "已拒绝" if decision == "reject" else "已忽略"
        args = (
            ["改自己名片", value]
            if op == "selfcard"
            else ["改名片", str(target), value]
        )
        return await self.p.manager.handle(
            call, self.p.config, bot, gid, requester, False, args, mid, card_guard=guard
        )

    async def flag(
        self,
        call,
        bot,
        gid,
        uid,
        mid,
        text,
        label,
        cfg,
        state,
        behavior=False,
        source="human",
    ):
        from .semantics import excerpt

        if not cfg["message_human"] or not self.targets(bot, gid):
            return
        now = time.time()
        self.flags = {k: v for k, v in self.flags.items() if v[0] > now - 900}
        recent = [
            v[3]
            for v in self.flags.values()
            if v[1:3] == (bot, gid) and v[0] > now - 60
        ]
        if uid in recent or len(recent) >= 3:
            self.p.manager.record(
                bot,
                gid,
                0,
                uid,
                "message",
                0,
                "llm",
                "review",
                "ignore",
                "limited",
                None,
            )
            return
        key = secrets.token_hex(6)
        self.flags[key] = (now, bot, gid, uid, mid, cfg, state, behavior, source)
        self.p.manager.record(
            bot,
            gid,
            0,
            uid,
            "message",
            0,
            "fixed" if behavior else "llm",
            "review",
            "undecided",
            "waiting",
            None,
        )
        effect = "批准仅记录违规"
        if cfg["punish"] and cfg["seconds"] <= state.limit:
            effect = f"批准后按群规检查处罚门槛，基础禁言 {cfg['seconds']} 秒"
            if cfg["recall"] and group_allowed(
                self.p.config, f"{bot}:{gid}", "message_groups"
            ):
                effect += "，可能撤回原消息"
        body = f"发言人 QQ {uid} · {label} · {effect} · 拒绝表示正常 · 摘要：{excerpt(text)[:160] or '已隐藏'}"
        scope = f"{bot}:{gid}"
        await self.push(
            call,
            bot,
            gid,
            key,
            "message",
            body,
            "mute",
            public_body=f"发言人 QQ {uid} · 请核对原消息。{effect}，拒绝表示正常。",
            guard=lambda: (
                key in self.flags
                and self.flags[key][4] is not None
                and time.time() < now + 900
                and self.store.unchanged(scope, cfg)
                and group_allowed(self.p.config, scope, "auto_groups")
                and (behavior or model_authorized(self.p.config, scope))
            ),
        )

    async def decide_message(self, call, bot, gid, key, actor, decision, valid):
        item = self.flags.get(key)
        if not item or item[1:3] != (bot, gid):
            return "消息已处理或已失效"
        created, _, _, uid, mid, cfg, state, behavior, source = item
        scope = f"{bot}:{gid}"

        def guard():
            return (
                valid()
                and time.time() < created + 900
                and actor != uid
                and group_allowed(self.p.config, scope, "auto_groups")
                and (behavior or model_authorized(self.p.config, scope))
                and self.store.unchanged(scope, cfg)
                and resolve(self.p.config, bot, gid, "mute") == state
                and self.permitted(bot, gid, "mute")
            )

        if not guard():
            return "审核权限不足或群配置已变化"
        # 同一事件循环内先认领再等待协议调用，防止多人重复处罚。
        self.flags[key] = (created, bot, gid, uid, None, cfg, state, behavior, source)
        if mid is None:
            return "消息已处理"
        result = "ignored" if decision == "ignore" else "dismissed"
        if decision == "pass":
            result = await self.store.enforce(
                call,
                self.p.config,
                bot,
                gid,
                uid,
                mid,
                cfg,
                state,
                source,
                guard,
                approved=True,
            )
        self.p.manager.record(
            bot,
            gid,
            actor,
            uid,
            "message",
            0,
            "human",
            "review",
            decision,
            result,
            None,
        )
        return {
            "ignored": "已忽略",
            "dismissed": "已判定正常",
            "success": "已确认违规并执行禁言",
            "observed": "已记录违规，未执行处罚",
            "counting": "已记录违规，未达到处罚门槛",
            "warning": "已记录违规，未执行禁言",
            "warning_cooldown": "已记录，提醒处于冷却期",
            "limited": "已记录违规，触发处罚限流",
            "protected": "已记录违规，成员受保护或机器人权限不足",
            "blocked": "配置已变化，未执行",
            "tripped": "已触发处罚熔断，本次未执行",
            "paused": "处罚暂停中，本次未执行",
        }.get(result, "处罚结果待核实，请查看审计记录")

    async def alert(self, call, bot, gid, minutes):
        await self.push(
            call,
            bot,
            gid,
            None,
            "alert",
            f"群 {gid} 已达到一分钟内的处罚上限。暂停消息禁言和撤回 {minutes} 分钟，请检查近期命中记录。",
            "mute",
        )

    async def push(
        self,
        call,
        bot,
        gid,
        key,
        kind,
        body,
        op,
        *,
        skip_dest=None,
        snapshot=None,
        only_dest=None,
        guard=None,
        public_body=None,
    ):
        api = OneBot(call, gid, self.store, bot)
        ttl = 86400 if kind == "appeal" else 900
        expires = int(time.time()) + ttl
        if kind == "join" and key in self.p.review.pending:
            expires = min(expires, int(self.p.review.pending[key].expires))

        def log(dest, status):
            if (
                status in ("failed", "blocked", "unconfigured")
                and self.store.config(f"{bot}:{gid}")["delivery_policy"] == "ignore"
            ):
                return
            self.p.manager.record(
                bot,
                gid,
                0,
                abs(dest),
                kind if kind in ("reminder", "role_watch") else "notify",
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
        dests.discard(skip_dest)
        if only_dest is not None:
            dests.intersection_update({only_dest})
        with self.store.db() as db:
            db.execute("DELETE FROM routes WHERE expires<=?", (int(time.time()),))

        async def send(dest):
            try:
                if dest > 0 and (
                    actor_rule(self.p.config, bot, gid, dest)
                    or await api.rank(dest) < 2
                ):
                    log(dest, "blocked")
                    return
                if dest not in self.targets(bot, gid) or not self.permitted(
                    bot, gid, op
                ):
                    return
                if dest > 0 and actor_rule(self.p.config, bot, gid, dest):
                    log(dest, "blocked")
                    return
                if guard and not guard():
                    return
                if kind == "join_result" and (
                    not self.p.review.enabled(bot, gid)
                    or not self.store.unchanged(f"{bot}:{gid}", snapshot)
                ):
                    return
                message = review_text(kind, gid, dest, key, body, public_body)
                if dest < 0:
                    result = await api.call_private(
                        "send_group_msg",
                        group_id=-dest,
                        message=message,
                        auto_escape=True,
                    )
                else:
                    result = await api.call_private(
                        "send_private_msg",
                        user_id=dest,
                        message=message,
                        auto_escape=True,
                    )
                if kind in ("alert", "join_result", "role_watch", "reminder"):
                    log(dest, "success")
                    return
                mid = result.get("message_id") if isinstance(result, dict) else None
                with self.store.db() as db:
                    if mid is not None and re.fullmatch(
                        r"-?[1-9][0-9]{0,19}", str(mid)
                    ):
                        db.execute(
                            """INSERT INTO review_quotes VALUES(?,?,?,?,?)
                            ON CONFLICT(bot,dest,mid) DO UPDATE SET ticket=NULL
                            WHERE ticket!=excluded.ticket""",
                            (bot, dest, str(mid), key, expires),
                        )
                    db.execute(
                        "INSERT OR IGNORE INTO routes VALUES(?,?,?,?,?,?)",
                        (bot, gid, key, kind, dest, expires),
                    )
                log(dest, "success")
            except Exception:
                log(dest, "failed")

        await asyncio.gather(*(send(d) for d in dests))

    async def discipline(self, call, bot, dest, actor, args):
        from .discipline import correct, history

        if len(args) != 3 or not re.fullmatch("[1-9][0-9]{4,11}", args[1]):
            return
        gid = int(args[1])
        scope = f"{bot}:{gid}"

        def authorized():
            return (
                dest in self.targets(bot, gid)
                and self.permitted(bot, gid, "mute")
                and not actor_rule(self.p.config, bot, gid, actor)
            )

        if not authorized():
            return
        if await OneBot(call, gid).rank(actor) < 2 or not authorized():
            return "请由来源群群主或管理员复核"
        value = args[2].lower()
        if args[0] == "违规记录":
            if not re.fullmatch("[1-9][0-9]{4,11}", value):
                return "请使用 违规记录 来源群号 成员QQ"
            return history(self.store, scope, int(value))
        if not re.fullmatch("[0-9a-f]{10}", value):
            return "请使用 纠正误判 来源群号 违规编号"
        try:
            uid, score = correct(self.store, scope, value, actor)
        except ValueError as exc:
            return str(exc)
        self.p.manager.record(
            bot,
            gid,
            actor,
            uid,
            "correction",
            0,
            "human",
            value,
            "pass",
            "success",
            None,
        )
        points = (
            f"当前 {score} 分。" if self.store.config(scope)["points_enabled"] else ""
        )
        return f"已纠正 {value}，不再计入后续处罚。{points}已有禁言需另行解除。"

    async def handle(self, call, bot, chat, actor, args, mid):
        if not receipt(args) or not actor or actor == bot:
            return
        dest = -chat if chat else actor
        if args[0] in ("违规记录", "纠正误判"):
            try:
                return await self.discipline(call, bot, dest, actor, args)
            except Exception:
                return "未确认复核结果，请检查原群权限和审计记录"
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
                return await self.p.activities.handle(
                    call, bot, gid, actor, False, args, mid
                )
            if decision == "appeal" or (kind != "join" and cmd.endswith("入群")):
                return "审核指令与任务类型不符"
            if kind == "card":
                return await self.decide_card(
                    call, bot, gid, key, actor, decision, valid
                )
            if kind == "command":
                return self.decide_command(bot, gid, actor, key, decision)
            if kind == "message":
                return await self.decide_message(
                    call, bot, gid, key, actor, decision, valid
                )
            if kind == "join":
                return await self.p.review.decide(
                    key, bot, gid, actor, False, decision, guard=valid, reply_dest=dest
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
