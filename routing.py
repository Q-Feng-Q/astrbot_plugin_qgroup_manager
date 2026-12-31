"""审核消息投递与回执。来源群、机器人、接收会话三者绑定。"""

import asyncio
import re
import secrets
import time

from . import review_texts
from .delivery import destinations, message_change
from .monitor import ReminderLog
from .onebot import OneBot
from .operations import safe
from .policy import group_allowed, model_authorized, resolve
from .rules import actor_rule

# 过期后只保留一小时的会话关联以说明失败原因，绝不延长处理权限。
EXPIRED_RECEIPT_TTL = 3600
ACCESS_ERRORS = {
    "blacklist": "你在来源群的操作黑名单中，无法审核。请联系群主核对权限。",
    "outside_allowlist": "来源群限制了操作人白名单，你的 QQ 未在名单中。",
    "invalid_list": "操作人名单格式有误，审核已暂停。请检查插件中的权限名单。",
}
POLICY_ERRORS = {
    "emergency": "已开启全局急停，请先在「运行设置」恢复运行。",
    "disabled": "该机器人已关闭来源群的管理，不能处理旧通知。",
    "conflict": "来源群的管理机器人存在冲突，请在「群聊管理」核对。",
    "invalid": "管理范围或权限配置格式有误，请先检查运行设置。",
}


def policy_issue(config, bot, gid, op):
    state = resolve(config, bot, gid, op)
    if not state.enabled:
        return POLICY_ERRORS.get(state.reason, "该群的管理操作已停用。")
    if state.simulate:
        return "当前为模拟运行，不能执行审核。请检查全局模式和本群的模拟设置。"
    return ""


DECISIONS = {
    "违规": "pass",
    "正常": "reject",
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


def review_text(
    kind,
    gid,
    dest,
    key,
    body,
    public_body=None,
    *,
    bot=0,
    templates=None,
    blocked=False,
):
    """只允许审核目的会话使用对应的字段，旧式文本参数仍按本群摘要投递。"""
    if isinstance(body, str):
        detail = (public_body or "请群主或管理员核对原请求。") if dest == -gid else body
        title = review_texts.SCENES[kind].name
        return review_texts.render(
            kind,
            {**(templates or {}), kind: "【" + title + "】\n{正文}"},
            gid,
            dest,
            key,
            {"正文": safe(detail, 520)},
            bot=bot,
            blocked=blocked,
        )
    fields = body if dest != -gid else {**body, **(public_body or {})}
    return review_texts.render(
        kind, templates or {}, gid, dest, key, fields, bot=bot, blocked=blocked
    )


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
                (
                    bot,
                    -chat if chat else actor,
                    str(replies[0]),
                    int(time.time()) - EXPIRED_RECEIPT_TTL,
                ),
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
            db.execute(
                "DELETE FROM routes WHERE expires<=?", (int(now) - EXPIRED_RECEIPT_TTL,)
            )
            db.execute(
                "DELETE FROM review_quotes WHERE expires<=?",
                (int(now) - EXPIRED_RECEIPT_TTL,),
            )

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
            dict(
                QQ=str(actor),
                指令内容=review_texts.field(
                    f"未识别的动词「{word}」 · 建议使用「{command}」", 130
                ),
            ),
            op,
            public_body={"指令内容": "请核对原指令。"},
        )

    def decide_command(self, bot, gid, actor, key, decision):
        task = self.commands.get(key)
        if not task or task[1:3] != (bot, gid) or task[0] + 900 <= time.time():
            return "指令已处理或已过期"
        _, _, _, requester, target, command, op, cfg = task
        if actor in (requester, target):
            return "你是指令发起人或目标成员，请其他管理员复核。"
        if error := policy_issue(self.p.config, bot, gid, op):
            return error
        if actor_rule(self.p.config, bot, gid, requester):
            return "指令发起人受到操作名单限制，不能执行。"
        if not self.store.unchanged(f"{bot}:{gid}", cfg):
            return "提交指令后群设置发生变化，请按最新规则重新提交指令。"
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
            dict(QQ=str(actor), 目标QQ=str(target), 新名片=review_texts.field(value)),
            op,
            public_body={"新名片": "请核对原申请"},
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

        if actor in (target, requester):
            return "你是名片申请人或目标成员，请其他管理员复核。"
        if error := policy_issue(self.p.config, bot, gid, op):
            return error
        if not guard():
            return "提交名片申请后群设置发生变化，请重新提交名片申请。"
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
        speaker="",
    ):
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
        scope = f"{bot}:{gid}"
        effect = []
        if not cfg["recall"]:
            effect.append("保留原消息（未开启撤回）")
        elif not group_allowed(self.p.config, scope, "message_groups"):
            effect.append("保留原消息（未授权撤回）")
        else:
            effect.append("尝试撤回原消息")
        if not cfg["punish"]:
            effect.append("不自动禁言")
        elif cfg["seconds"] > state.limit:
            effect.append("禁言时长超过上限，不执行禁言")
        else:
            effect.append(f"达到处罚条件时禁言，基础时长 {cfg['seconds']} 秒")
        reason = (
            label
            if behavior or source != "human"
            else label.replace("LLM ", "模型") + "，我无法自主判断是否违规"
        )
        if behavior and label.startswith("固定规则"):
            reason = f"命中{label}，需要管理员判断是否违规"
        body = dict(
            QQ=str(uid),
            昵称=review_texts.field(speaker, 32),
            消息摘要=review_texts.snippet(text, 120, empty="非文字消息"),
            原因=reason,
            处理说明="确认违规后，" + "，".join(effect) + "。",
        )
        await self.push(
            call,
            bot,
            gid,
            key,
            "message",
            body,
            "mute",
            guard=lambda: (
                key in self.flags
                and self.flags[key][4] is not None
                and time.time() < now + 900
                and not message_change(self.store.config(scope), cfg)
                and group_allowed(self.p.config, scope, "auto_groups")
                and (behavior or model_authorized(self.p.config, scope))
            ),
        )

    async def decide_message(self, call, bot, gid, key, actor, decision, route_issue):
        item = self.flags.get(key)
        if not item or item[1:3] != (bot, gid):
            return "找不到这条消息的复核任务。插件重载后旧通知会失效，请核对原消息。"
        created, _, _, uid, mid, cfg, state, behavior, source = item
        if mid is None:
            return "已有管理员处理了这条消息，请勿重复审核。"
        if actor == uid:
            return "你不能复核自己发出的消息。请其他管理员或群主处理。"
        scope = f"{bot}:{gid}"

        def issue():
            if error := route_issue():
                return error
            if time.time() >= created + 900:
                return "这条群消息复核已超过 15 分钟，请核对原消息。"
            if error := policy_issue(self.p.config, bot, gid, "mute"):
                return error
            if not group_allowed(self.p.config, scope, "auto_groups"):
                return "本群未授权自动操作，无法执行群消息复核。请检查「运行设置 → 本群授权」。"
            if not behavior and not model_authorized(self.p.config, scope):
                return "本群的模型判断授权已撤销，旧的模型复核任务已失效。"
            if resolve(self.p.config, bot, gid, "mute") != state:
                return "本群禁言时长上限已变化，请核对原消息后重新处理。"
            changed = message_change(self.store.config(scope), cfg)
            if changed:
                return f"送审后，本群的{changed}已修改。旧通知已失效，请核对原消息后单独处理。"
            return ""

        if error := issue():
            return error
        # 在等待协议前认领，同一通知即使发到多个接收位置也只执行一次。
        claimed = (created, bot, gid, uid, None, cfg, state, behavior, source)
        self.flags[key] = claimed
        result = "ignored" if decision == "ignore" else "dismissed"
        recall = None
        explanation = ""
        if decision == "pass":
            result, recall, explanation = await self.store.enforce(
                call,
                self.p.config,
                bot,
                gid,
                uid,
                mid,
                self.store.config(scope),
                state,
                source,
                lambda: not issue(),
                approved=True,
            )
            if result == "lookup_failed":
                if error := issue():
                    explanation = error
                elif self.flags.get(key) is claimed:
                    self.flags[key] = item
                    explanation += "请核对群成员状态，在有效期内重新回复原通知。"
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
        if result == "blocked":
            explanation = issue() or "执行时设置发生变化，已停止后续操作。"
            if recall in ("success", "unknown"):
                explanation = "撤回请求发出后审核条件发生变化，已停止禁言。"
        if result == "observed" and cfg["punish"] and cfg["seconds"] > state.limit:
            explanation = f"已确认违规，禁言时长超过 {state.limit} 秒上限，未执行禁言。"
        reply = explanation or {
            "ignored": "已忽略，保留原消息。",
            "dismissed": "已判定正常，保留原消息。",
            "success": "已确认违规并执行禁言。",
            "observed": "已确认违规，未开启自动禁言。",
            "counting": "已记录违规，未达到禁言门槛。",
            "warning": "已记录违规，未执行禁言。",
            "warning_cooldown": "已记录违规，提醒处于冷却期。",
            "limited": "已触发处罚限流，没有重复处理。",
            "tripped": "已达到本群每分钟处罚上限，暂停执行。",
            "paused": "本群处罚暂停中，本次未执行。",
            "unknown": "未能确认禁言结果，请核对群成员状态。",
        }.get(result, "未能确认本次处理结果，请查看操作审计。")
        return reply + {
            "success": "已撤回原消息。",
            "unknown": "未能确认撤回结果，请在 QQ 核对原消息。",
            "unauthorized": "本群未授权「撤回与精华」，没有撤回原消息。",
            "disabled": "本群未开启「撤回违规消息」，保留原消息。",
            "paused": "本群处罚暂停中，未撤回原消息。",
        }.get(recall, "")

    async def alert(self, call, bot, gid, minutes):
        await self.push(
            call,
            bot,
            gid,
            None,
            "alert",
            dict(暂停分钟=str(minutes)),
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
        blocked=False,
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
            db.execute(
                "DELETE FROM routes WHERE expires<=?",
                (int(time.time()) - EXPIRED_RECEIPT_TTL,),
            )

        templates = review_texts.active(self.store)
        # 非本群接收人看不到真实提及。仅在事件没有携带昵称、模板又需要它时查一次。
        template = templates.get(kind, review_texts.SCENES[kind].text)
        if (
            isinstance(body, dict)
            and "QQ" in body
            and not body.get("昵称")
            and ("{昵称}" in template or ("{提及}" in template and dests - {-gid}))
        ):
            try:
                member, _ = await asyncio.wait_for(api.member(int(body["QQ"])), 3)
                name = review_texts.field(
                    member.get("card") or member.get("nickname"), 32
                )
                body = {**body, "昵称": name}
            except Exception:
                pass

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
                message = review_text(
                    kind,
                    gid,
                    dest,
                    key,
                    body,
                    public_body,
                    bot=bot,
                    templates=templates,
                    blocked=blocked,
                )
                params = {"message": message}
                if isinstance(message, str):
                    params["auto_escape"] = True
                if dest < 0:
                    result = await api.call_private(
                        "send_group_msg", group_id=-dest, **params
                    )
                else:
                    result = await api.call_private(
                        "send_private_msg", user_id=dest, **params
                    )
                if kind in ("alert", "join_result", "role_watch", "reminder"):
                    log(dest, "success")
                    return
                if isinstance(result, dict) and isinstance(result.get("data"), dict):
                    result = result["data"]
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
        gid, kind, _ = row
        result = await self._handle_task(call, bot, dest, actor, cmd, key, mid, row)
        if not isinstance(result, str) or not result:
            return result
        # 实际处理结果由程序给出，文案只能改变显示方式，不能跳过失败原因。
        return review_texts.render(
            "response",
            review_texts.active(self.store),
            gid,
            dest,
            None,
            dict(任务=review_texts.SCENES[kind].name, 处理结果=result),
            bot=bot,
        )

    async def _handle_task(self, call, bot, dest, actor, cmd, key, mid, row):
        gid, kind, expires = row

        def route_issue():
            if expires <= time.time():
                limit = "24 小时" if kind == "appeal" else "15 分钟"
                return f"这条审核已超过 {limit} 的有效期，未执行。请核对原申请或消息。"
            if dest not in self.targets(bot, gid):
                return "审核接收位置已更改，请在当前指定的群或私聊中处理。"
            denied = actor_rule(self.p.config, bot, gid, actor)
            if denied:
                return ACCESS_ERRORS.get(denied, "你的账号不在允许审核的范围内。")
            if self.p.config.get("emergency_stop", True) is not False:
                return POLICY_ERRORS["emergency"]
            return ""

        def valid():
            return not route_issue()

        if error := route_issue():
            return error
        try:
            rank = await OneBot(call, gid).rank(actor)
        except Exception:
            return "暂时查不到你在来源群的身份，尚未处理。请检查机器人连接后重试。"
        if error := route_issue():
            return error
        if rank < 2:
            group = "本群" if dest == -gid else f"来源群 {gid}"
            return f"QQ 返回你在{group}的身份是普通成员。只有该群群主或管理员可以审核。"
        try:
            if cmd in ("违规", "正常") and kind != "message":
                return "「违规」和「正常」仅用于群消息复核"
            if kind == "message" and cmd in ("通过", "同意"):
                return "请明确回复「违规」「正常」或「忽略」，尚未处理原消息"
            decision = DECISIONS[cmd]
            if kind == "appeal":
                if decision != "appeal":
                    return "请使用 处理申诉 编号"
                if not self.permitted(bot, gid, "mute"):
                    return policy_issue(self.p.config, bot, gid, "mute")
                return await self.p.activities.handle(
                    call, bot, gid, actor, False, [cmd, key], mid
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
                    call, bot, gid, key, actor, decision, route_issue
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
            return "执行审核时遇到异常，暂时无法确认结果。请先查看本群操作审计，避免重复处理。"
