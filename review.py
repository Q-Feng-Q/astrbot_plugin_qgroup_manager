"""审批请求凭据只驻留内存，不交给日志、模型或浏览器。"""

import logging
import secrets
import time
from dataclasses import dataclass, field

from . import insights
from .community import resolve_fallback
from .fixed import first, match_word
from .onebot import OneBot
from .policy import group_allowed, model_authorized, resolve
from .rules import actor_rule
from .semantics import LABELS, excerpt

log = logging.getLogger(__name__)


@dataclass
class Entry:
    uid: int
    bot: int
    group: int
    flag: str = field(repr=False)
    expires: float
    api: OneBot
    layer: str = "fixed"
    basis: str = "人工审核"
    policy: dict = field(default_factory=dict, repr=False)
    attempt_id: int | None = None
    left: bool = False
    blocked: bool = False


@dataclass(frozen=True)
class JoinRule:
    decision: str
    basis: str
    forced: bool = False
    blocked: bool = False
    index: int | None = None


def join_policy(cfg):
    return {
        k: v
        for k, v in cfg.items()
        if k.startswith("join_")
        or k in ("review_group", "review_users", "review_mode")
        or k.endswith("_policy")
        or k == "leave_review"
    } | {"fixed_rules": [row for row in cfg["fixed_rules"] if row["scene"] == "join"]}


def classify(cfg, text):
    if cfg["join_mode"] != "rules":
        return "manual"
    if match_word(cfg["join_deny"], text):
        return "reject"
    if any(word.casefold() == text.strip().casefold() for word in cfg["join_allow"]):
        return "pass"
    return "manual"


def hard_join(cfg, uid, text, attempts, left):
    """次数包含本次。人工模式不自动拒绝，但禁止绕过账号和次数限制批准。"""
    mode = cfg["join_mode"]
    if mode == "off":
        return JoinRule("off", "入群审核未开启")
    blocked = str(uid) in cfg["join_block"]
    if blocked or (cfg["join_attempts"] and attempts > cfg["join_attempts"]):
        return JoinRule(
            "reject" if mode == "rules" else "manual",
            "入群拒绝名单" if blocked else "24 小时内申请次数超限",
            forced=True,
            blocked=True,
        )
    if mode == "manual":
        return JoinRule("manual", "仅人工审核", forced=True)
    decision = classify(cfg, text)
    result = JoinRule(
        decision,
        {
            "pass": "入群回答符合通过名单",
            "reject": "入群回答命中拒绝词",
            "manual": "硬规则未匹配",
        }[decision],
    )
    if decision == "manual" and (match := first(cfg, "join", text)):
        index, row = match
        action = row["action"]
        result = JoinRule(
            {"allow": "pass", "deny": "reject", "human": "manual"}[action],
            f"固定规则第 {index} 条",
            forced=action == "human",
            index=index,
        )
    if result.decision != "reject" and left and cfg["leave_review"]:
        return JoinRule("manual", "退群后重新申请", forced=True)
    return result


def join_fallback(cfg, hint, forced):
    choice = resolve_fallback(cfg, "join", hint)
    if choice == "human":
        return choice
    if cfg["join_mode"] == "manual" or (forced and choice == "allow"):
        return "ignore"
    return choice


class Review:
    def __init__(self, community, manager, config):
        self.store = community
        self.manager = manager
        self.config = config
        self.pending = {}
        self.seen = {}

    def expire(self):
        now = time.time()
        for key, item in list(self.pending.items()):
            if item.expires <= now:
                self.pending.pop(key)
                if (
                    self.store.config(f"{item.bot}:{item.group}")["timeout_policy"]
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

    def current(self, item):
        scope = f"{item.bot}:{item.group}"
        cfg = self.store.config(scope)
        if not self.enabled(item.bot, item.group) or join_policy(cfg) != item.policy:
            return False
        _, latest, left = self.store.join_facts(scope, item.uid)
        return latest == item.attempt_id and (
            not cfg["leave_review"] or item.left == bool(left)
        )

    async def receive(self, call, bot, gid, uid, flag, text):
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
        item = Entry(uid, bot, gid, flag, time.time() + 900, OneBot(call, gid))
        self.seen[bot, flag] = time.time() + 86400
        if not self.enabled(bot, gid):
            self.audit(item, 0, classify(cfg, text), "simulated")
            return
        key = secrets.token_hex(6)
        attempts, item.attempt_id, left = self.store.join_facts(scope, uid, record=True)
        item.left = bool(left)
        item.policy = join_policy(cfg)
        rule = hard_join(cfg, uid, text, attempts, left)
        decision, forced = rule.decision, rule.forced
        item.basis, item.blocked = rule.basis, rule.blocked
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
                self.audit(old, 0, "ignore", "superseded")
        hint = "disabled"
        label = item.basis
        if (
            decision == "manual"
            and not forced
            and cfg["join_mode"] == "rules"
            and cfg["join_model"]
            and hasattr(self, "semantic")
        ):
            hint, number = await self.semantic.match_rule(
                scope, uid, "join", text, cfg["join_llm_rules"]
            )
            if hint == "stale" or not self.current(item):
                return
            label = LABELS[hint]
            if number is not None:
                # 先按模型输入的标准脱敏，仅在中文回执里恢复规则前缀的全角标点。
                rule = excerpt(cfg["join_llm_rules"][number - 1]).replace(":", "：", 1)
                label = f"LLM 第 {number} 条 · {rule}"
            item.basis = label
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
            item.basis = "按默认策略处理 · " + label
            decision = {"allow": "pass", "deny": "reject", "ignore": "ignore"}[default]
        if decision == "pass" and cfg["join_level"]:
            try:
                info = await item.api.call_private(
                    "get_stranger_info", user_id=uid, no_cache=True
                )
                if (
                    int(info["user_id"]) != uid
                    or int(info["level"]) < cfg["join_level"]
                ):
                    decision = "manual"
            except Exception:
                decision = "manual"
            if decision == "manual":
                label = "等级不足或查询失败 · " + item.basis
                item.basis = label
                if default != "human":
                    decision = "reject" if default == "deny" else "ignore"
        if not self.current(item) or item.expires <= time.time():
            return
        if decision == "ignore":
            self.audit(item, 0, "ignore", "ignored")
            return
        self.pending[key] = item
        if decision != "manual":
            return await self.decide(
                key,
                bot,
                gid,
                0,
                False,
                decision,
                guard=lambda: (
                    self.store.unchanged(scope, cfg)
                    and (item.layer != "llm" or model_authorized(self.config, scope))
                ),
            )
        self.audit(item, 0, "undecided", "waiting")
        if hasattr(self, "router"):
            await self.router.push(
                call,
                bot,
                gid,
                key,
                "join",
                f"申请人 QQ {uid} · {label} · 入群回答：{excerpt(text)[:160] or '未填写或已隐藏'}",
                "join",
                public_body=f"申请人 QQ {uid} · 请在 QQ 群通知核实申请详情。"
                + ("命中限制，只能拒绝或忽略。" if item.blocked else ""),
                guard=lambda: (
                    self.pending.get(key) is item
                    and self.current(item)
                    and item.expires > time.time()
                ),
            )
            return
        return f"有新的入群申请 {uid}。请管理员在15分钟内 @机器人 通过入群 {key}，或使用拒绝入群、忽略入群。"

    async def decide(
        self, key, bot, gid, actor, admin, decision, guard=None, reply_dest=None
    ):
        self.expire()
        item = self.pending.get(key)
        if not item or (item.bot, item.group) != (bot, gid):
            return "申请已失效或不在本群"
        if decision not in ("pass", "reject", "ignore"):
            return "无效审核方式"
        if actor < 0 or (actor > 0 and hasattr(self, "router") and not guard):
            return "请由原群管理员在 QQ 审核"
        if actor > 0 and (
            actor == item.uid
            or await item.api.rank(actor) < 2
            or actor_rule(self.config, bot, gid, actor)
        ):
            return "没有审批权限"
        if await item.api.rank(bot) < 2 or (
            actor > 0 and actor_rule(self.config, bot, gid, actor)
        ):
            return "未开放审核或机器人权限不足"
        # 所有协议查询之后重新读取最初的审批条件，不用新配置给旧任务放行。
        if not self.current(item):
            if self.pending.pop(key, None) is item:
                self.audit(item, actor, "ignore", "stale")
            return "审核配置或申请状态已变化，旧任务已失效，请在 QQ 核实"
        snapshot = self.store.config(f"{bot}:{gid}")
        if decision == "pass" and item.blocked:
            return f"命中{item.basis}，不能批准，可拒绝或忽略"
        if guard and not guard():
            return "审核配置已变化"
        if item.expires <= time.time() or self.pending.pop(key, None) is not item:
            return "任务已过期或已处理"
        if decision == "ignore":
            self.audit(item, actor, "ignore", "ignored")
            return "已忽略"
        self.audit(item, actor, decision, "pending")
        try:
            await item.api.call_private(
                "set_group_add_request",
                flag=item.flag,
                sub_type="add",
                approve=decision == "pass",
                reason="",
            )
        except Exception:
            self.audit(item, actor, decision, "unconfirmed")
            return "审批结果未知，请在 QQ 核实"
        self.audit(item, actor, decision, "success")
        result = "已通过入群" if decision == "pass" else "已拒绝入群"
        if snapshot["join_result_notice"] and hasattr(self, "router"):
            method = "人工复核" if actor else "自动审核"
            body = f"申请人 QQ {item.uid} · {result} · {method} · {item.basis}"
            try:
                await self.router.push(
                    item.api.call,
                    bot,
                    gid,
                    None,
                    "join_result",
                    body,
                    "join",
                    skip_dest=reply_dest,
                    snapshot=snapshot,
                    public_body=f"申请人 QQ {item.uid} · {result} · {method}",
                )
            except Exception as exc:
                log.warning("入群回执投递失败 %s", type(exc).__name__)
        return result
