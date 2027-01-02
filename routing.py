"""审核消息投递与回执。来源群、机器人、接收会话三者绑定。"""

import asyncio
import re
import secrets
import time
from typing import NamedTuple

from . import review_card, review_texts
from .delivery import (
    destinations,
    message_change,
    message_sections,
    quote_message,
    source_admin,
)
from .monitor import ReminderLog
from .onebot import OneBot
from .operations import safe
from .policy import Policy, group_allowed, model_authorized, resolve
from .review import applicant
from .review_queue import RECEIPT_TTL, Refusal, ReviewQueue, fingerprint, unavailable
from .rules import action_denied, actor_rule

# 过期后只保留一小时的会话关联以说明失败原因，绝不延长处理权限。
EXPIRED_RECEIPT_TTL = RECEIPT_TTL
ACCESS_ERRORS = {
    "blacklist": Refusal(
        "审核人在黑名单", "你在来源群的操作黑名单中，无法审核。请联系群主核对权限。"
    ),
    "outside_allowlist": Refusal(
        "审核人不在白名单", "来源群限制了操作人白名单，你的 QQ 未在名单中。"
    ),
    "invalid_list": Refusal(
        "操作名单配置无效", "操作人名单格式有误，审核已暂停。请检查插件中的权限名单。"
    ),
}
POLICY_ERRORS = {
    "emergency": Refusal("全局急停", "已开启全局急停，请先在「运行设置」恢复运行。"),
    "disabled": Refusal(
        "来源群管理已停用", "该机器人已关闭来源群的管理，不能处理旧通知。"
    ),
    "conflict": Refusal(
        "管理机器人冲突", "来源群的管理机器人存在冲突，请在「群聊管理」核对。"
    ),
    "invalid": Refusal(
        "权限配置无效", "管理范围或权限配置格式有误，请先检查运行设置。"
    ),
}


def policy_issue(config, bot, gid, op):
    state = resolve(config, bot, gid, op)
    if not state.enabled:
        return POLICY_ERRORS.get(
            state.reason, Refusal("管理操作已停用", "该群的管理操作已停用。")
        )
    if state.simulate:
        return Refusal(
            "模拟运行",
            "当前为模拟运行，不能执行审核。请检查全局模式和本群的模拟设置。",
            "blocked",
        )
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


class QuoteHint(NamedTuple):
    group: int
    text: str


def receipt(args):
    if isinstance(args, QuoteHint):
        return True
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
    can_quote=True,
    picture=None,
):
    """只允许审核目的会话使用对应的字段，旧式文本参数仍按本群摘要投递。"""
    if isinstance(body, str):
        detail = (
            (
                public_body
                or "请群主、群管理员、机器人管理员或 AstrBot 管理员核对原请求。"
            )
            if dest == -gid
            else body
        )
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
            can_quote=can_quote,
        )
    fields = body if dest != -gid else {**body, **(public_body or {})}
    return review_texts.render(
        kind,
        templates or {},
        gid,
        dest,
        key,
        fields,
        bot=bot,
        blocked=blocked,
        can_quote=can_quote,
        picture=picture,
    )


def message_fingerprints(cfg):
    return {label: fingerprint(values) for label, values in message_sections(cfg)}


def settings_fingerprint(cfg):
    return fingerprint(cfg | {"debug_mode": False})


class Router:
    def __init__(self, plugin):
        self.p = plugin
        self.flags = {}
        self.cards = {}
        self.commands = {}
        self.store = plugin.store
        self.reminders = ReminderLog(self.store)
        self.queue = ReviewQueue(self.store, getattr(plugin, "context", None))
        self.quote_support = {}
        self._card_slots = asyncio.Semaphore(2)
        self.restore_issues = {}
        with self.store.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS review_quotes(
              bot INTEGER,dest INTEGER,mid TEXT,ticket TEXT,expires INTEGER,
              PRIMARY KEY(bot,dest,mid))""")

        self._restore()

    def _restore(self):
        """只重建等待项，不在启动时调用 QQ 或模型。规则只从当前群读取。"""
        for key, bot, gid, kind, uid, expires, data in self.queue.restore():
            scope = f"{bot}:{gid}"
            if not group_allowed(self.p.config, scope, "enabled_groups"):
                self.queue.discard(key, "stale")
                continue
            cfg = self.store.config(scope)
            head = (expires - 900, bot, gid, uid)
            try:
                if kind == "join":
                    if not self.p.review.restore(
                        key, bot, gid, uid, expires, data, cfg
                    ):
                        self.queue.discard(key, "stale")
                elif kind == "message":
                    changed = next(
                        (
                            name
                            for name, value in message_fingerprints(cfg).items()
                            if data["policy"].get(name) != value
                        ),
                        None,
                    )
                    if changed:
                        self.restore_issues[key] = Refusal(
                            changed + "已修改",
                            f"送审后，本群的{changed}已修改。请核对原消息后重新处理。",
                            "stale",
                        )
                        self.queue.discard(key, "stale")
                        continue
                    if not re.fullmatch(r"-?[1-9][0-9]{0,19}", str(data["mid"])):
                        raise ValueError
                    state = Policy(True, False, data["limit"], "enabled")
                    self.flags[key] = (
                        *head,
                        data["mid"],
                        cfg,
                        state,
                        data["behavior"],
                        data["source"],
                    )
                elif kind in ("card", "command"):
                    if data["policy"] != settings_fingerprint(cfg):
                        self.queue.discard(key, "stale")
                    elif kind == "card":
                        self.cards[key] = (
                            *head,
                            data["target"],
                            data["op"],
                            data["value"],
                            cfg,
                            data["mid"],
                        )
                    else:
                        self.commands[key] = (
                            *head,
                            data["target"],
                            data["command"],
                            data["op"],
                            cfg,
                        )
                else:
                    raise ValueError
            except (ValueError, KeyError, TypeError, AttributeError):
                self.queue.discard(key, "unreadable")

    def unavailable(self, key, bot, gid, kind):
        row = self.queue.get(key, bot, gid, kind)
        if row and row[2] <= time.time():
            return unavailable("expired")
        return self.restore_issues.get(key) or unavailable(row[0] if row else None)

    def quoted(self, bot, chat, actor, parts):
        replies = [value for kind, value in parts if kind == "reply"]
        if len(replies) != 1 or any(
            kind not in ("reply", "at", "text")
            or (kind == "at" and str(value) != str(bot))
            for kind, value in parts
        ):
            return
        words = "".join(value for kind, value in parts if kind == "text").split()
        if not words or words[0] not in DECISIONS or len(words) > 2:
            return
        dest = -chat if chat else actor
        addressed = not chat or sum(k == "at" for k, _ in parts) == 1
        now = int(time.time())
        with self.store.db() as db:
            row = db.execute(
                """SELECT ticket FROM review_quotes
                WHERE bot=? AND dest=? AND mid=? AND expires>?""",
                (bot, dest, str(replies[0]), now - EXPIRED_RECEIPT_TTL),
            ).fetchone()
            if len(words) == 2:
                if not addressed or not receipt(words):
                    return
                if row and row[0] != words[1]:
                    return QuoteHint(
                        0,
                        "引用和审核编号无法对应，未执行。请核对原通知后单独发送带编号的指令。",
                    )
                return words
            if row and row[0]:
                return [words[0], row[0]]
            # 没有可验证的引用绑定，永远不能按“最近一条待办”猜测目标。
            if not addressed or self.p.config.get("emergency_stop", True) is not False:
                return
            groups = db.execute(
                """SELECT DISTINCT r.gid FROM routes r
                LEFT JOIN review_tasks t ON t.ticket=r.ticket AND t.bot=r.bot AND t.gid=r.gid
                WHERE r.bot=? AND r.dest=? AND r.expires>?
                AND (t.state='waiting' OR r.kind IN ('risk','appeal'))
                AND NOT EXISTS (SELECT 1 FROM review_quotes q WHERE q.bot=r.bot
                  AND q.dest=r.dest AND q.ticket=r.ticket AND q.expires>?) LIMIT 2""",
                (bot, dest, now, now),
            ).fetchall()
        if not groups:
            return
        source = groups[0][0] if len(groups) == 1 else 0
        if source and (
            dest not in self.targets(bot, source)
            or not self.permitted(bot, source, "mute")
        ):
            return
        example = ("@机器人 " if chat else "") + words[0] + " 编号"
        return QuoteHint(
            source,
            f"无法识别这条引用，未执行。请查看原通知中的编号，单独发送「{example}」。",
        )

    def targets(self, bot, gid):
        cfg = self.store.current(f"{bot}:{gid}")[1]
        return destinations(cfg, bot, gid)

    def _source_admin(self, call, bot, gid, uid):
        """不能将指定审核群或私聊中的管理员身份直接带入另一个群。"""
        directory = getattr(getattr(self.p, "panel", None), "directory", None)
        platforms = getattr(directory, "platforms", {}).get(f"{bot}:{gid}", set())
        platform_id = getattr(call, "qgm_platform_id", None)
        if not isinstance(platform_id, str):
            platform_id = next(iter(platforms)) if len(platforms) == 1 else None
        if platforms and platforms != {platform_id}:
            return False
        return source_admin(getattr(self.p, "context", None), platform_id, gid, uid)

    def _review_admin(self, call, bot, gid, dest, actor, astrbot_admin):
        if dest == -gid:
            # 本群采用框架已认证的事件身份，不解析聊天文字、名片或 QQ 角色字段。
            return astrbot_admin is True
        return self._source_admin(call, bot, gid, actor)

    def source(self, bot, chat, actor, args):
        """响应跨群或私聊回执时，沿用发起审核的群的调试设置。"""
        if isinstance(args, QuoteHint):
            return args.group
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
        for table in (self.flags, self.cards, self.commands):
            for key, task in list(table.items()):
                if task[0] + 900 <= now:
                    table.pop(key, None)
        for bot, gid, kind, uid in self.queue.expire():
            if gid and self.store.config(f"{bot}:{gid}")["timeout_policy"] == "audit":
                self.p.manager.record(
                    bot,
                    gid,
                    0,
                    uid,
                    kind,
                    0,
                    "human",
                    "review",
                    "ignore",
                    "expired",
                    None,
                )
        self.quote_support = {
            pair: until for pair, until in self.quote_support.items() if until > now
        }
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
        self.queue.add(
            key,
            bot,
            gid,
            "command",
            actor,
            now + 900,
            dict(
                target=target, command=command, op=op, policy=settings_fingerprint(cfg)
            ),
        )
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
            return self.unavailable(key, bot, gid, "command")
        _, _, _, requester, target, command, op, cfg = task
        if actor in (requester, target):
            return Refusal(
                "不能自审管理指令",
                "你是指令发起人或目标成员，请其他管理员复核。",
                "blocked",
            )
        if error := policy_issue(self.p.config, bot, gid, op):
            return error
        if actor_rule(self.p.config, bot, gid, requester):
            return Refusal(
                "指令发起人受限", "指令发起人受到操作名单限制，不能执行。", "blocked"
            )
        if not self.store.unchanged(f"{bot}:{gid}", cfg):
            return Refusal(
                "指令设置已修改",
                "提交指令后群设置发生变化，请按最新规则重新提交指令。",
                "stale",
            )
        if not self.queue.claim(key, bot, gid, "command"):
            return self.unavailable(key, bot, gid, "command")
        self.commands.pop(key)
        self.queue.complete(key)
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
        self.queue.add(
            key,
            bot,
            gid,
            "card",
            actor,
            now + 900,
            dict(
                target=target,
                op=op,
                value=value,
                mid=mid,
                policy=settings_fingerprint(cfg),
            ),
        )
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
            return self.unavailable(key, bot, gid, "card")
        _, _, _, requester, target, op, value, cfg, mid = task

        def guard():
            return (
                valid()
                and self.permitted(bot, gid, op)
                and self.store.unchanged(f"{bot}:{gid}", cfg)
            )

        if actor in (target, requester):
            return Refusal(
                "不能自审名片申请",
                "你是名片申请人或目标成员，请其他管理员复核。",
                "blocked",
            )
        if error := policy_issue(self.p.config, bot, gid, op):
            return error
        if not guard():
            return Refusal(
                "名片设置已修改",
                "提交名片申请后群设置发生变化，请重新提交名片申请。",
                "stale",
            )
        if not self.queue.claim(key, bot, gid, "card"):
            return self.unavailable(key, bot, gid, "card")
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
            self.queue.complete(key)
            return "已拒绝" if decision == "reject" else "已忽略"
        args = (
            ["改自己名片", value]
            if op == "selfcard"
            else ["改名片", str(target), value]
        )
        reply = await self.p.manager.handle(
            call, self.p.config, bot, gid, requester, False, args, mid, card_guard=guard
        )
        self.queue.complete(key)
        return reply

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
        self.queue.add(
            key,
            bot,
            gid,
            "message",
            uid,
            now + 900,
            dict(
                mid=mid,
                policy=message_fingerprints(cfg),
                limit=state.limit,
                behavior=behavior,
                source=source,
            ),
        )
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
            else label.replace("LLM ", "模型") + "，无法自主判断是否违规"
        )
        if behavior and label.startswith("固定规则"):
            reason = f"命中{label}，需要管理员判断是否违规"
        body = dict(
            QQ=str(uid),
            昵称=review_texts.field(speaker, 32),
            消息摘要=review_texts.snippet(text, 120, empty="非文字消息"),
            原因=reason,
            处理说明="确认违规后，" + "，".join(effect) + "。",
            处理项=tuple(effect),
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

    async def decide_message(
        self,
        call,
        bot,
        gid,
        key,
        actor,
        decision,
        route_issue,
        *,
        astrbot_admin=False,
        plugin_admin=False,
    ):
        item = self.flags.get(key)
        if not item or item[1:3] != (bot, gid):
            return self.unavailable(key, bot, gid, "message")
        created, _, _, uid, mid, cfg, state, behavior, source = item
        if mid is None:
            return self.unavailable(key, bot, gid, "message")
        if actor == uid and astrbot_admin is not True:
            return Refusal(
                "审核人是发言人本人",
                "你不能复核自己发出的消息。只有 AstrBot 管理员可自审群消息，请其他管理员或群主处理。",
                "blocked",
            )
        scope = f"{bot}:{gid}"

        def issue():
            if error := route_issue():
                return error
            if time.time() >= created + 900:
                return Refusal(
                    "已超过有效期",
                    "这条群消息复核已超过 15 分钟，请核对原消息。",
                    "expired",
                )
            if error := policy_issue(self.p.config, bot, gid, "mute"):
                return error
            if not group_allowed(self.p.config, scope, "auto_groups"):
                return Refusal(
                    "未授权自动操作",
                    "本群未授权自动操作，无法执行群消息复核。请检查「运行设置 → 本群授权」。",
                    "blocked",
                )
            if not behavior and not model_authorized(self.p.config, scope):
                return Refusal(
                    "模型授权已撤销",
                    "本群的模型判断授权已撤销，旧的模型复核任务已失效。",
                    "stale",
                )
            if resolve(self.p.config, bot, gid, "mute") != state:
                return Refusal(
                    "禁言时长上限已变化",
                    "本群禁言时长上限已变化，请核对原消息后重新处理。",
                    "stale",
                )
            changed = message_change(self.store.config(scope), cfg)
            if changed:
                return Refusal(
                    changed + "已修改",
                    f"送审后，本群的{changed}已修改。旧通知已失效，请核对原消息后单独处理。",
                    "stale",
                )
            return ""

        if error := issue():
            return error
        # 在等待协议前认领，同一通知即使发到多个接收位置也只执行一次。
        if not self.queue.claim(key, bot, gid, "message"):
            return self.unavailable(key, bot, gid, "message")
        claimed = (created, bot, gid, uid, None, cfg, state, behavior, source)
        self.flags[key] = claimed
        result = "ignored" if decision == "ignore" else "dismissed"
        recall = None
        explanation = ""
        audit_reason = "review"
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
                lambda: self.flags.get(key) is claimed and not issue(),
                approved=True,
            )
            if isinstance(explanation, Refusal):
                audit_reason = explanation.reason
            if result in ("lookup_failed", "precheck_blocked"):
                error = issue()
                if error or result == "precheck_blocked":
                    result = "blocked"
                    explanation = error or "审核条件发生变化，未执行。"
                if (
                    (not error or error.result == "blocked")
                    and self.flags.get(key) is claimed
                    and self.queue.release_lookup(key)
                ):
                    self.flags[key] = item
                    if result == "lookup_failed":
                        explanation += "请核对群成员状态，在有效期内重新回复原通知。"
        if self.flags.get(key) is not item:
            self.queue.complete(
                key, "unknown" if "unknown" in (recall, result) else "done"
            )
        if result == "blocked":
            explanation = issue() or "执行时设置发生变化，已停止后续操作。"
            if recall in ("success", "unknown"):
                explanation = "撤回请求发出后审核条件发生变化，已停止禁言。"
        if result == "observed" and cfg["punish"] and cfg["seconds"] > state.limit:
            explanation = f"已确认违规，禁言时长超过 {state.limit} 秒上限，未执行禁言。"
        if isinstance(explanation, Refusal):
            audit_reason = explanation.reason
        elif result == "blocked":
            audit_reason = "执行中审核条件变化"
        elif result == "observed" and cfg["punish"] and cfg["seconds"] > state.limit:
            audit_reason = "禁言时长超过上限"
        if result not in ("protected", "lookup_failed"):
            detail = {
                "success": "已撤回原消息",
                "unknown": "撤回结果待核实",
                "unauthorized": "未授权撤回",
                "disabled": "未开启撤回",
                "paused": "暂停撤回",
            }.get(recall)
            if detail:
                audit_reason = (
                    audit_reason + " · " if audit_reason != "review" else ""
                ) + detail
        if astrbot_admin or plugin_admin:
            identity = "机器人管理员复核"
            if astrbot_admin:
                identity = (
                    "AstrBot 管理员自审" if actor == uid else "AstrBot 管理员复核"
                )
            audit_reason = (
                identity if audit_reason == "review" else f"{identity} · {audit_reason}"
            )
        self.p.manager.record(
            bot,
            gid,
            actor,
            uid,
            "message",
            0,
            "human",
            audit_reason,
            decision,
            result,
            None,
        )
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
        if kind in ("join", "message", "command", "card"):
            task = self.queue.get(key, bot, gid, kind)
            if task:
                if task[0] != "waiting" or task[2] <= time.time():
                    return
                expires = min(expires, task[2])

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
        if kind == "join_result" and isinstance(body, dict):
            # 不设等级门槛时先确认审批成功，再按回执需要补查资料。拒绝后申请人也不是群成员。
            if (
                dests
                and "昵称" not in body
                and any(token in template for token in ("{昵称}", "{等级}", "{性别}"))
                and self.p.review.enabled(bot, gid)
                and self.store.unchanged(f"{bot}:{gid}", snapshot)
            ):
                profile = await applicant(api, int(body["QQ"]))
                body = {**body, **profile.fields()}
        elif (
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

        # 只复用所有接收人都能看到的脱敏字段。若本群另有公开摘要，沿用各自文字模板。
        # 并发槽用尽时立即发送文字，避免绘图积压影响审核。发送前仍须重新检查权限。
        picture = None
        if (
            kind == "message"
            and dests
            and isinstance(body, dict)
            and not public_body
            and review_texts.message_layout(templates) == "card"
            and not self._card_slots.locked()
        ):
            async with self._card_slots:
                picture = await asyncio.to_thread(review_card.picture, body)

        async def send(dest):
            try:
                if dest > 0 and (
                    actor_rule(self.p.config, bot, gid, dest)
                    or (
                        not self._source_admin(call, bot, gid, dest)
                        and await api.management_rank(dest) < 2
                    )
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
                    can_quote=self.quote_support.get((bot, dest), 0) > time.time(),
                    picture=picture,
                )
                # 同群复核可直接定位发言。审核群和私聊不能引用另一个会话的消息号。
                if dest == -gid and (
                    kind == "message"
                    or (
                        kind == "reminder"
                        and isinstance(body, dict)
                        and body.get("task_kind") == "message"
                    )
                ):
                    original = self.flags.get(key)
                    if original and original[1:3] == (bot, gid):
                        message = quote_message(message, original[4])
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
                if kind in ("alert", "join_result", "role_watch"):
                    log(dest, "success")
                    return
                if isinstance(result, dict) and isinstance(result.get("data"), dict):
                    result = result["data"]
                mid = result.get("message_id") if isinstance(result, dict) else None
                self._bind_receipt(bot, gid, key, kind, dest, mid, expires)
                log(dest, "success")
            except Exception:
                log(dest, "failed")

        await asyncio.gather(*(send(d) for d in dests))

    def _bind_receipt(self, bot, gid, key, kind, dest, mid, expires):
        # 用户第一次收到通知时无法预知协议是否会返回消息号，始终保留可用的编号。
        self.quote_support.pop((bot, dest), None)
        now = time.time()
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if kind == "reminder":
                route = db.execute(
                    "SELECT expires FROM routes WHERE bot=? AND gid=? AND ticket=? AND dest=?",
                    (bot, gid, key, dest),
                ).fetchone()
                if not route or route[0] <= now:
                    return
                expires = route[0]
            else:
                if (
                    kind in ("join", "message", "card", "command")
                    and not db.execute(
                        "SELECT 1 FROM review_tasks WHERE ticket=? AND bot=? AND gid=? AND kind=? AND state='waiting' AND expires>?",
                        (key, bot, gid, kind, now),
                    ).fetchone()
                ):
                    return
                db.execute(
                    "INSERT OR IGNORE INTO routes VALUES(?,?,?,?,?,?)",
                    (bot, gid, key, kind, dest, expires),
                )
            if not re.fullmatch(r"-?[1-9][0-9]{0,19}", str(mid)):
                return
            # 相同会话重复使用消息号时，宁可要求输入编号也不能串单。
            db.execute(
                """INSERT INTO review_quotes VALUES(?,?,?,?,?)
                ON CONFLICT(bot,dest,mid) DO UPDATE SET ticket=NULL,
                expires=max(review_quotes.expires,excluded.expires)
                WHERE review_quotes.ticket IS NOT excluded.ticket""",
                (bot, dest, str(mid), key, expires),
            )
            if db.execute(
                "SELECT 1 FROM review_quotes WHERE bot=? AND dest=? AND mid=? AND ticket=?",
                (bot, dest, str(mid), key),
            ).fetchone():
                self.quote_support[bot, dest] = now + 1800

    async def discipline(self, call, bot, dest, actor, args, *, astrbot_admin=False):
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
        admin = self._review_admin(call, bot, gid, dest, actor, astrbot_admin)
        if (
            not admin
            and await OneBot(call, gid, self.store, bot).management_rank(actor) < 2
        ) or not authorized():
            return "请由来源群群主、群管理员、机器人管理员或 AstrBot 管理员复核"
        if action_denied(
            self.p.config,
            bot,
            gid,
            actor,
            "violations" if args[0] == "违规记录" else "correction",
        ):
            return "你的账号没有该操作权限"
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

    async def handle(self, call, bot, chat, actor, args, mid, *, astrbot_admin=False):
        if not receipt(args) or not actor or actor == bot:
            return
        dest = -chat if chat else actor
        if isinstance(args, QuoteHint):
            if args.group:
                self.p.manager.record(
                    bot,
                    args.group,
                    actor,
                    0,
                    "review_receipt",
                    0,
                    "human",
                    "引用未能绑定审核编号",
                    "ignore",
                    "blocked",
                    None,
                )
            return args.text
        if args[0] in ("违规记录", "纠正误判"):
            try:
                return await self.discipline(
                    call, bot, dest, actor, args, astrbot_admin=astrbot_admin
                )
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
        result = await self._handle_task(
            call, bot, dest, actor, cmd, key, mid, row, astrbot_admin
        )
        if isinstance(result, Refusal):
            # 只为有实际投递记录的回执记账，禁止把申请内容、凭据或可操作编号写进审计。
            task = self.queue.get(key, bot, gid, kind)
            target = task[1] if task else 0
            if kind == "appeal" and hasattr(self.p, "activities"):
                with self.store.db() as db:
                    appeal = db.execute(
                        "SELECT uid FROM appeals WHERE scope=? AND id=?",
                        (f"{bot}:{gid}", key),
                    ).fetchone()
                    target = appeal[0] if appeal else 0
            self.p.manager.record(
                bot,
                gid,
                actor,
                target,
                "review_" + kind,
                0,
                "human",
                result.reason,
                cmd,
                result.result,
                None,
            )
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

    async def _handle_task(
        self, call, bot, dest, actor, cmd, key, mid, row, astrbot_admin
    ):
        gid, kind, expires = row
        admin = False
        reviewer = OneBot(call, gid, self.store, bot)

        def route_issue():
            if expires <= time.time():
                limit = "24 小时" if kind == "appeal" else "15 分钟"
                return Refusal(
                    "已超过有效期",
                    f"这条审核已超过 {limit} 的有效期，未执行。请核对原申请或消息。",
                    "expired",
                )
            if dest not in self.targets(bot, gid):
                return Refusal(
                    "审核接收位置已修改",
                    "审核接收位置已更改，请在当前指定的群或私聊中处理。",
                    "stale",
                )
            denied = actor_rule(self.p.config, bot, gid, actor)
            if denied:
                return ACCESS_ERRORS.get(
                    denied, Refusal("审核人受限", "你的账号不在允许审核的范围内。")
                )
            if self.p.config.get("emergency_stop", True) is not False:
                return POLICY_ERRORS["emergency"]
            if not reviewer.grants_current():
                return Refusal(
                    "机器人管理员授权变化",
                    "你的来源群机器人管理员权限已变化，已停止后续操作。",
                )
            checks = [kind, "review_" + kind]
            if kind == "message" and DECISIONS[cmd] == "pass":
                cfg = self.store.config(f"{bot}:{gid}")
                if cfg["punish"]:
                    checks.append("mute")
                if cfg["recall"]:
                    checks.append("delete_msg")
            if action_denied(self.p.config, bot, gid, actor, *checks):
                return Refusal(
                    "单项操作被禁止", "你的账号受来源群单项操作限制，请其他管理员审核。"
                )
            if admin and dest != -gid and not self._source_admin(call, bot, gid, actor):
                return Refusal(
                    "AstrBot 管理员身份变化",
                    "来源群的 AstrBot 管理员身份已变化，请重新核对权限后再处理。",
                    "blocked",
                )
            return ""

        def valid():
            return not route_issue()

        if error := route_issue():
            return error
        admin = self._review_admin(call, bot, gid, dest, actor, astrbot_admin)
        if not admin:
            try:
                rank = await reviewer.management_rank(actor)
            except Exception:
                return Refusal(
                    "审核人身份查询失败",
                    "未识别到来源群的 AstrBot 管理员身份，也暂时查不到你的 QQ 群身份。请检查机器人连接后重试。",
                    "lookup_failed",
                )
            if error := route_issue():
                return error
            if rank < 2:
                group = "本群" if dest == -gid else f"来源群 {gid}"
                return Refusal(
                    "审核人是普通成员",
                    f"你在{group}是普通成员，未获本群机器人管理员授权，也未识别为该群的 AstrBot 管理员。请群主、群管理员、机器人管理员或 AstrBot 管理员审核。",
                )
        try:
            if kind in ("message", "join", "command", "card"):
                row = self.queue.get(key, bot, gid, kind)
                if not row or row[0] != "waiting":
                    return self.unavailable(key, bot, gid, kind)
            if cmd in ("违规", "正常") and kind != "message":
                return Refusal(
                    "错用群消息复核指令",
                    "「违规」和「正常」仅用于群消息复核",
                    "blocked",
                )
            if kind == "message" and cmd in ("通过", "同意"):
                return Refusal(
                    "未明确违规或正常",
                    "请明确回复「违规」「正常」或「忽略」，尚未处理原消息",
                    "blocked",
                )
            decision = DECISIONS[cmd]
            if kind == "appeal":
                if decision != "appeal":
                    return Refusal("错用申诉指令", "请使用 处理申诉 编号", "blocked")
                if not self.permitted(bot, gid, "mute"):
                    return policy_issue(self.p.config, bot, gid, "mute")
                return self.p.activities.resolve_appeal(bot, gid, actor, key)
            if decision == "appeal" or (kind != "join" and cmd.endswith("入群")):
                return Refusal("审核指令类型不符", "审核指令与任务类型不符", "blocked")
            if kind == "card":
                return await self.decide_card(
                    call, bot, gid, key, actor, decision, valid
                )
            if kind == "command":
                return self.decide_command(bot, gid, actor, key, decision)
            if kind == "message":
                return await self.decide_message(
                    call,
                    bot,
                    gid,
                    key,
                    actor,
                    decision,
                    route_issue,
                    astrbot_admin=admin,
                    plugin_admin=reviewer.delegated_admin(actor),
                )
            if kind == "join":
                return await self.p.review.decide(
                    key,
                    bot,
                    gid,
                    actor,
                    admin,
                    decision,
                    route_issue=route_issue,
                    reply_dest=dest,
                    call=call,
                )
            action = {"pass": "批准", "reject": "拒绝", "ignore": "忽略"}[decision]
            return await self.p.manager.handle(
                call,
                self.p.config,
                bot,
                gid,
                actor,
                admin,
                [action, key],
                f"review:{dest}:{mid}" if mid else None,
                review_guard=valid,
            )
        except Exception:
            return Refusal(
                "审核执行异常",
                "执行审核时遇到异常，暂时无法确认结果。请先查看本群操作审计，避免重复处理。",
                "unconfirmed",
            )
