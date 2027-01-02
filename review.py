"""人工入群申请短期加密保存，凭据不交给日志、模型或浏览器。"""

import asyncio
import logging
import re
import secrets
import time
from dataclasses import dataclass, field

from . import insights, review_texts
from .community import resolve_fallback
from .fixed import TEMPLATES, first, match_word, position
from .onebot import OneBot, event_time
from .policy import group_allowed, model_authorized, resolve
from .review_queue import Refusal, fingerprint, unavailable
from .rules import actor_rule
from .semantics import LABELS

log = logging.getLogger(__name__)


@dataclass
class Entry:
    uid: int
    bot: int
    group: int
    flag: str = field(repr=False)
    expires: float
    api: OneBot | None
    layer: str = "fixed"
    basis: str = "人工审核"
    policy: dict = field(default_factory=dict, repr=False)
    attempt_id: int | None = None
    left: bool = False
    blocked: bool = False
    requested_at: int = 0
    joined: bool = False
    queued: bool = False
    details: dict = field(default_factory=dict, repr=False)
    hit: str = ""
    level_issue: str = ""


@dataclass(frozen=True)
class JoinRule:
    decision: str
    basis: str
    forced: bool = False
    blocked: bool = False
    index: int | None = None
    hit: str = ""


def join_policy(cfg):
    return {
        k: v
        for k, v in cfg.items()
        if (k.startswith("join_") and k != "join_result_notice")
        or k
        in (
            "review_group",
            "review_users",
            "review_mode",
            "failure_policy",
            "quota_policy",
            "sensitive_policy",
            "leave_review",
        )
    } | {"fixed_rules": [row for row in cfg["fixed_rules"] if row["scene"] == "join"]}


def answer_rule(cfg, text):
    if cfg["join_mode"] != "rules":
        return JoinRule("manual", "仅人工审核", forced=True)
    if word := match_word(cfg["join_deny"], text):
        number = cfg["join_deny"].index(word) + 1
        return JoinRule("reject", "入群回答命中拒绝词", hit=f"「拒绝词」第 {number} 条")
    answer = text.strip().casefold()
    for number, word in enumerate(cfg["join_allow"], 1):
        if word.casefold() == answer:
            return JoinRule(
                "pass", "入群回答符合通过名单", hit=f"「通过回答」第 {number} 条"
            )
    return JoinRule("manual", "硬规则未匹配")


def classify(cfg, text):
    return answer_rule(cfg, text).decision


def hard_join(cfg, uid, text, attempts, left):
    """次数包含本次。人工模式不自动拒绝，但禁止绕过账号和次数限制批准。"""
    mode = cfg["join_mode"]
    if mode == "off":
        return JoinRule("off", "入群审核未开启")
    blocked = str(uid) in cfg["join_block"]
    if blocked or (cfg["join_attempts"] and attempts > cfg["join_attempts"]):
        basis = "入群拒绝名单" if blocked else "24 小时内申请次数超限"
        return JoinRule(
            "reject" if mode == "rules" else "manual",
            basis,
            forced=True,
            blocked=True,
            hit=f"「{basis}」",
        )
    result = answer_rule(cfg, text)
    if mode == "manual":
        return result
    if result.decision == "manual" and (match := first(cfg, "join", text)):
        index, row = match
        action = row["action"]
        number = position(cfg, "join", index)
        name = (
            TEMPLATES[row["value"]][0]
            if row["mode"] == "template"
            else "精确匹配"
            if row["mode"] == "exact"
            else "包含关键词"
        )
        label = f"「{name}」（固定规则第 {number} 条）"
        result = JoinRule(
            {"allow": "pass", "deny": "reject", "human": "manual"}[action],
            label,
            forced=action == "human",
            index=index,
            hit=label,
        )
    if result.decision != "reject" and left and cfg["leave_review"]:
        return JoinRule(
            "manual", "退群后重新申请", forced=True, hit="「退群后重新申请」"
        )
    return result


def join_fallback(cfg, hint, forced):
    choice = resolve_fallback(cfg, "join", hint)
    if choice == "human":
        return choice
    if cfg["join_mode"] == "manual" or (forced and choice == "allow"):
        return "ignore"
    return choice


@dataclass(frozen=True)
class Applicant:
    nickname: str = "未获取"
    level: int | None = None
    hidden: bool = False
    issue: str = ""
    sex: str = "未获取"

    @property
    def grade(self):
        if self.hidden:
            return "已隐藏"
        return f"{self.level} 级" if self.level is not None else "未获取"

    def fields(self):
        return {"昵称": self.nickname, "等级": self.grade, "性别": self.sex}


async def applicant(api, uid):
    """一次查询同时服务于自动通过的等级限制和人工通知。等级隐藏时不采用协议里的占位值。"""
    try:
        raw = await asyncio.wait_for(
            api.call_private("get_stranger_info", user_id=uid, no_cache=True), 3
        )
        if not isinstance(raw, dict):
            return Applicant(issue="QQ 未返回申请人资料")
        info = raw.get("data", raw)
        if not isinstance(info, dict) or not info:
            return Applicant(issue="QQ 未返回申请人资料")
        ids = {str(info[key]) for key in ("user_id", "uin") if key in info}
        if ids != {str(uid)}:
            return Applicant(issue="QQ 返回的资料无法核对申请人账号")
        nickname = next(
            (
                review_texts.field(info[name], 32)
                for name in ("nickname", "nick", "name", "card")
                if isinstance(info.get(name), str) and info[name].strip()
            ),
            "未获取",
        )
        # 未公开、未知或异常值都不能以原文带入通知。
        sex = {"male": "男", "female": "女", "男": "男", "女": "女"}.get(
            str(info.get("sex", "")).strip().lower(), "未知"
        )
        hidden = any(
            str(info.get(key, "")).strip().lower() not in ("", "0", "false", "none")
            for key in ("isHideQQLevel", "is_hide_qq_level")
        )
        if hidden:
            return Applicant(nickname, hidden=True, sex=sex)
        for key in ("qqLevel", "qq_level", "level"):
            value = str(info.get(key, "")).strip()
            if re.fullmatch("[0-9]{1,3}", value):
                # NapCat 在没有等级资料时也会返回 0，此时不能再采信其他等级。
                if not int(value):
                    break
                return Applicant(nickname, int(value), sex=sex)
        return Applicant(nickname, issue="QQ 资料中未提供有效的账号等级", sex=sex)
    except (TimeoutError, asyncio.TimeoutError):
        return Applicant(issue="查询 QQ 资料超时")
    except Exception:
        return Applicant(issue="QQ 资料查询失败")


def level_reason(profile, minimum):
    if profile.level is not None:
        return f"未达到自动通过所需的 {minimum} 级"
    reason = "申请人隐藏了等级" if profile.hidden else "未能获取 QQ 等级"
    if profile.issue:
        reason += f"（{profile.issue}）"
    return f"{reason}，无法核实是否达到 {minimum} 级"


def manual_reason(rule, cfg, hint, level_issue):
    if level_issue:
        matched = f"命中硬规则{rule.hit}，但" if rule.hit else ""
        return f"{matched}{level_issue}。请管理员审核。"
    if rule.blocked:
        return f"该申请命中{rule.basis}，只能拒绝或忽略。"
    if rule.forced:
        if cfg["join_mode"] == "manual":
            return "本群采用人工审核，请管理员决定是否通过。"
        return f"命中硬规则{rule.hit}，按群规需要管理员审核。"
    if hint == "uncertain":
        reason = "硬规则和模型均未匹配"
    elif hint == "disabled":
        reason = "硬规则未匹配，未使用模型"
    else:
        reason = "硬规则未匹配，" + LABELS[hint].replace("LLM ", "模型")
    return f"{reason}，我无法自主判断。请管理员审核。"


class Review:
    def __init__(self, community, manager, config):
        self.store = community
        self.manager = manager
        self.config = config
        self.pending = {}
        self.evaluating = {}
        self.seen = {}

    def restore(self, key, bot, gid, uid, expires, data, cfg):
        policy = join_policy(cfg)
        if fingerprint(policy) != data["policy"]:
            return False
        self.pending[key] = Entry(
            uid,
            bot,
            gid,
            data["flag"],
            expires,
            None,
            layer=data["layer"],
            basis=data["basis"],
            policy=policy,
            attempt_id=data["attempt_id"],
            left=data["left"],
            blocked=data["blocked"],
            requested_at=int(data.get("requested_at", expires - 900)),
            queued=True,
            details=data.get("details", {}),
            hit=data.get("hit", ""),
            level_issue=data.get("level_issue", ""),
        )
        return True

    def expire(self):
        now = time.time()
        for key, item in list(self.pending.items()):
            if item.expires <= now:
                self.pending.pop(key)
                if (
                    not hasattr(self, "router")
                    and self.store.config(f"{item.bot}:{item.group}")["timeout_policy"]
                    == "audit"
                ):
                    self.audit(item, 0, "ignore", "expired")
        self.seen = {k: t for k, t in self.seen.items() if t > now}

    def audit(self, item, actor, action, result):
        self.manager.record(
            item.bot,
            item.group,
            actor,
            item.uid,
            "join",
            0,
            "human" if actor else item.layer,
            "join_review",
            action,
            result,
            None,
        )

    def enabled(self, bot, gid):
        state = resolve(self.config, bot, gid, "join")
        return (
            state.enabled
            and not state.simulate
            and group_allowed(self.config, f"{bot}:{gid}", "auto_groups")
            and self.store.config(f"{bot}:{gid}")["join_mode"] != "off"
        )

    def current_issue(self, item):
        if item.joined:
            return unavailable("joined")
        scope = f"{item.bot}:{item.group}"
        state = resolve(self.config, item.bot, item.group, "join")
        if not state.enabled:
            if state.reason == "emergency":
                return Refusal("全局急停", "全局急停已开启，无法处理入群申请。")
            return Refusal("来源群管理已停用", "本群管理已停用，请先核对管理机器人。")
        if state.simulate:
            return Refusal(
                "模拟运行", "当前为模拟运行，无法处理真实入群申请。", "blocked"
            )
        if not group_allowed(self.config, scope, "auto_groups"):
            return Refusal(
                "未授权自动操作",
                "本群未授权自动操作，无法处理入群申请。请检查「运行设置 → 本群授权」。",
            )
        cfg = self.store.config(scope)
        if cfg["join_mode"] == "off":
            return Refusal(
                "入群审核已关闭", "本群已关闭入群审核，请在 QQ 群通知中处理。", "stale"
            )
        if join_policy(cfg) != item.policy:
            return Refusal(
                "入群规则或去向已修改",
                "入群规则或审核去向在送审后被修改，请在 QQ 群通知中重新核对申请。",
                "stale",
            )
        _, latest, left = self.store.join_facts(scope, item.uid)
        if latest != item.attempt_id:
            return Refusal(
                "申请已被替换", "申请人已重新提交，请处理最新的入群通知。", "superseded"
            )
        if cfg["leave_review"] and item.left != bool(left):
            return Refusal(
                "退群状态已变化",
                "申请人的退群状态已变化，请在 QQ 群通知中核实。",
                "stale",
            )
        return ""

    def current(self, item):
        return not self.current_issue(item)

    def joined(self, bot, gid, uid, notice):
        """来自 QQ 的入群事实只关闭同一成员的未执行申请，不推断谁在插件中批准。"""
        marker = (bot, gid, uid)
        stamp = event_time(notice.get("time"))
        candidates = [
            (key, item)
            for key, item in self.pending.items()
            if (item.bot, item.group, item.uid) == marker
        ]
        if marker in self.evaluating:
            candidates.append((None, self.evaluating[marker]))
        for key, item in candidates:
            if item.joined or item.expires <= time.time():
                continue
            if stamp and stamp < item.requested_at:
                continue
            # 自动审核在查询机器人身份时也可能收到入群事件，此时没有人工队列记录。
            if key and item.queued and not self.router.queue.discard(key, "joined"):
                continue
            item.joined = True
            if key:
                self.pending.pop(key, None)
            operator = str(notice.get("operator_id") or "")
            actor = (
                int(operator)
                if re.fullmatch(r"[1-9][0-9]{4,11}", operator) and operator != str(uid)
                else 0
            )
            how = {"invite": "邀请入群", "approve": "同意入群"}.get(
                notice.get("sub_type"), "已入群"
            )
            self.manager.record(
                bot,
                gid,
                actor,
                uid,
                "join",
                0,
                "fixed",
                "QQ 通知" + how + "，关闭待办",
                "ignore",
                "joined",
                None,
            )

    async def receive(self, call, bot, gid, uid, flag, text, *, stamp=None):
        self.expire()
        if not flag or (bot, flag) in self.seen:
            return
        scope = f"{bot}:{gid}"
        cfg = self.store.config(scope)
        if (
            cfg["join_mode"] == "off"
            or not resolve(self.config, bot, gid, "join").enabled
        ):
            return
        if hasattr(self, "router") and not self.router.queue.first_request(
            "join", bot, flag, 86400
        ):
            return
        item = Entry(uid, bot, gid, flag, time.time() + 900, OneBot(call, gid))
        self.seen[bot, flag] = time.time() + 86400
        if not self.enabled(bot, gid):
            self.audit(item, 0, classify(cfg, text), "simulated")
            return
        key = secrets.token_hex(6)
        marker = (bot, gid, uid)
        item.requested_at = event_time(stamp) or int(time.time())
        self.evaluating[marker] = item
        try:
            return await self._evaluate(call, item, scope, cfg, key, text)
        finally:
            if self.evaluating.get(marker) is item:
                self.evaluating.pop(marker)

    async def _evaluate(self, call, item, scope, cfg, key, text):
        bot, gid, uid = item.bot, item.group, item.uid
        attempts, item.attempt_id, left = self.store.join_facts(scope, uid, record=True)
        item.left = bool(left)
        item.policy = join_policy(cfg)
        rule = hard_join(cfg, uid, text, attempts, left)
        decision, forced = rule.decision, rule.forced
        item.basis, item.blocked, item.hit = rule.basis, rule.blocked, rule.hit
        if cfg["join_mode"] == "rules" and (rule.forced or rule.decision != "manual"):
            label = insights.fixed_label(cfg, rule.index) if rule.index else rule.basis
            action = {"pass": "allow", "reject": "deny", "manual": "human"}[
                rule.decision
            ]
            insights.record(
                self.store,
                self.config,
                scope,
                "join",
                label,
                action,
                cfg=cfg,
                text=text,
            )
        for previous, old in list(self.pending.items()):
            if (old.bot, old.group, old.uid) == (bot, gid, uid):
                self.pending.pop(previous)
                if hasattr(self, "router"):
                    self.router.queue.discard(previous, "superseded")
                self.audit(old, 0, "ignore", "superseded")
        hint = "disabled"
        if (
            decision == "manual"
            and not forced
            and cfg["join_mode"] == "rules"
            and cfg["join_model"]
            and hasattr(self, "semantic")
        ):
            hint, _ = await self.semantic.match_rule(
                scope, uid, "join", text, cfg["join_llm_rules"]
            )
            if hint == "stale" or not self.current(item):
                return
            if hint in ("allow", "deny"):
                if not model_authorized(self.config, scope):
                    return
                item.layer = "llm"
                decision = "pass" if hint == "allow" else "reject"
        default = (
            join_fallback(cfg, hint, forced)
            if hasattr(self, "router") or not cfg["join_human"]
            else "human"
        )
        if decision == "manual" and default != "human":
            item.layer = "default"
            decision = {"allow": "pass", "deny": "reject", "ignore": "ignore"}[default]
        grade_check = decision == "pass" and bool(cfg["join_level"])
        profile = Applicant()
        if grade_check or decision == "manual":
            profile = await applicant(item.api, uid)
            if not self.current(item) or item.expires <= time.time():
                return
            item.details.update(profile.fields())
        if grade_check and (profile.level is None or profile.level < cfg["join_level"]):
            decision = (
                "manual"
                if default == "human"
                else ("reject" if default == "deny" else "ignore")
            )
            item.level_issue = level_reason(profile, cfg["join_level"])
        if not self.current(item) or item.expires <= time.time():
            return
        if decision == "ignore":
            self.audit(item, 0, "ignore", "ignored")
            return
        if decision == "manual" or cfg["join_result_notice"]:
            item.details.update(
                申请内容=review_texts.snippet(text), 申请次数=str(attempts)
            )
        self.evaluating.pop((bot, gid, uid), None)
        self.pending[key] = item
        if decision != "manual":
            return await self.decide(
                key,
                bot,
                gid,
                0,
                False,
                decision,
                auto_guard=lambda: (
                    self.store.unchanged(scope, cfg)
                    and (item.layer != "llm" or model_authorized(self.config, scope))
                ),
            )
        self.audit(item, 0, "undecided", "waiting")
        reason = manual_reason(rule, cfg, hint, item.level_issue)
        if not grade_check and profile.issue:
            reason = f"{profile.issue}。{reason}"
        fields = dict(item.details, QQ=str(uid), 原因=reason)
        if hasattr(self, "router"):
            self.router.queue.add(
                key,
                bot,
                gid,
                "join",
                uid,
                item.expires,
                dict(
                    flag=item.flag,
                    layer=item.layer,
                    basis=item.basis,
                    policy=fingerprint(item.policy),
                    attempt_id=item.attempt_id,
                    requested_at=item.requested_at,
                    left=item.left,
                    blocked=item.blocked,
                    hit=item.hit,
                    level_issue=item.level_issue,
                    # 仅在启用回执时随待办短期加密保留展示字段，认领或过期即清除。
                    details=item.details if cfg["join_result_notice"] else {},
                ),
            )
            item.queued = True
            await self.router.push(
                call,
                bot,
                gid,
                key,
                "join",
                fields,
                "join",
                blocked=item.blocked,
                guard=lambda: (
                    self.pending.get(key) is item
                    and self.current(item)
                    and item.expires > time.time()
                ),
            )
            return
        return review_texts.render(
            "join",
            review_texts.active(self.store),
            gid,
            -gid,
            key,
            fields,
            bot=bot,
            blocked=item.blocked,
        )

    async def decide(
        self,
        key,
        bot,
        gid,
        actor,
        admin,
        decision,
        auto_guard=None,
        reply_dest=None,
        call=None,
        route_issue=None,
    ):
        self.expire()
        item = self.pending.get(key)
        if not item or (item.bot, item.group) != (bot, gid):
            return Refusal(
                "入群申请不可用",
                "找不到对应的入群申请，请在 QQ 群通知中核对。",
                "skipped",
            )
        if decision not in ("pass", "reject", "ignore"):
            return "无效审核方式"
        if actor < 0 or (actor > 0 and hasattr(self, "router") and not route_issue):
            return "请由来源群群主、群管理员、机器人管理员或 AstrBot 管理员在 QQ 审核"
        if actor == item.uid and actor > 0:
            return Refusal(
                "审核人是申请人", "不能审核自己的入群申请，请其他管理员处理。"
            )
        # 恢复后的旧回调已经失效，始终优先使用收到本次回复的机器人连接。
        api = OneBot(call, gid, self.store, bot) if call is not None else item.api
        if api is None:
            return Refusal(
                "未连接到原机器人", "未连接到原机器人，请在 QQ 群通知中处理。", "failed"
            )
        queue = self.router.queue if actor > 0 and hasattr(self, "router") else None
        if actor > 0 and admin is not True:
            try:
                if await api.management_rank(actor) < 2:
                    return Refusal(
                        "审核人是普通成员",
                        "你在来源群是普通成员，未获机器人管理员授权，也未识别为该群的 AstrBot 管理员。请其他管理员审核。",
                    )
            except Exception:
                return Refusal(
                    "审核人身份查询失败",
                    "无法读取你在来源群的身份，尚未处理申请。请稍后重试。",
                    "failed",
                )
        try:
            if await api.rank(bot) < 2:
                return Refusal(
                    "机器人是普通成员",
                    "机器人在来源群是普通成员，无法审批入群。请先为机器人授予管理员权限。",
                )
        except Exception:
            return Refusal(
                "机器人身份查询失败",
                "无法读取机器人在来源群的身份，尚未处理申请。请核对机器人连接。",
                "failed",
            )
        if actor > 0 and actor_rule(self.config, bot, gid, actor):
            return Refusal(
                "审核人受操作名单限制", "你的账号受到来源群操作名单限制，不能审核。"
            )
        if not api.grants_current():
            return Refusal(
                "机器人管理员授权变化",
                "你的来源群机器人管理员权限已变化，尚未处理申请。",
            )
        # 等待协议期间，原申请可能已被替换或其他管理员抢先处理。
        if issue := self.current_issue(item):
            if queue:
                if issue.result in ("superseded", "stale"):
                    queue.discard(key, issue.result)
                    self.pending.pop(key, None)
                return issue
            if self.pending.pop(key, None) is item:
                self.audit(item, actor, "ignore", "stale")
            return issue
        snapshot = self.store.config(f"{bot}:{gid}")
        if decision == "pass" and item.blocked:
            return Refusal(
                "入群限制禁止批准", f"命中{item.basis}，不能批准，可拒绝或忽略"
            )
        if route_issue and (problem := route_issue()):
            return problem
        if auto_guard and not auto_guard():
            return Refusal(
                "自动审批条件已变化", "自动审批条件已变化，未处理入群申请。", "stale"
            )
        if item.expires <= time.time():
            return unavailable("expired")
        if self.pending.get(key) is not item:
            return unavailable("done")
        if queue and not queue.claim(key, bot, gid, "join"):
            return self.router.unavailable(key, bot, gid, "join")
        self.pending.pop(key)
        if decision == "ignore":
            if queue:
                queue.complete(key)
            self.audit(item, actor, "ignore", "ignored")
            return "已忽略"
        self.audit(item, actor, decision, "pending")
        try:
            await api.call_private(
                "set_group_add_request",
                flag=item.flag,
                sub_type="add",
                approve=decision == "pass",
                reason="",
            )
        except Exception:
            if queue:
                queue.complete(key, "unknown")
            self.audit(item, actor, decision, "unconfirmed")
            return "审批结果未知，请在 QQ 核实"
        if queue:
            queue.complete(key)
        self.audit(item, actor, decision, "success")
        result = "已通过入群" if decision == "pass" else "已拒绝入群"
        if snapshot["join_result_notice"] and hasattr(self, "router"):
            try:
                # 旧版待办没有申请摘要，不猜测当时填写的内容。
                body = {"申请内容": "请查看原申请", "申请次数": "未记录"}
                body.update(item.details, QQ=str(item.uid))
                body.update(
                    review_texts.join_verdict(
                        decision,
                        "human" if actor else item.layer,
                        item.hit,
                        item.level_issue,
                    )
                )
                await self.router.push(
                    api.call,
                    bot,
                    gid,
                    None,
                    "join_result",
                    body,
                    "join",
                    skip_dest=reply_dest,
                    snapshot=snapshot,
                )
            except Exception as exc:
                log.warning("入群回执投递失败 %s", type(exc).__name__)
        return result
