"""审批请求凭据只驻留内存，不交给日志、模型或浏览器。"""

import secrets
import time
from dataclasses import dataclass

from .community import resolve_fallback
from .fixed import first
from .onebot import OneBot
from .policy import resolve
from .rules import actor_rule
from .semantics import LABELS, excerpt


@dataclass
class Entry:
    uid: int
    bot: int
    group: int
    flag: str
    expires: float
    api: OneBot
    layer: str = "fixed"


def classify(cfg, text):
    if cfg["join_mode"] != "rules":
        return "manual"
    if any(word.casefold() in text.casefold() for word in cfg["join_deny"]):
        return "reject"
    if any(word.casefold() == text.strip().casefold() for word in cfg["join_allow"]):
        return "pass"
    return "manual"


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
            and f"{bot}:{gid}" in self.config.get("auto_groups", [])
            and self.store.config(f"{bot}:{gid}")["join_mode"] != "off"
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
        decision = classify(cfg, text)
        item = Entry(uid, bot, gid, flag, time.time() + 900, OneBot(call, gid))
        self.seen[bot, flag] = time.time() + 86400
        if not self.enabled(bot, gid):
            self.audit(item, 0, decision, "simulated")
            return
        key = secrets.token_hex(6)
        attempts = self.store.attempt(scope, uid)
        with self.store.db() as db:
            left = db.execute(
                "SELECT 1 FROM departed WHERE scope=? AND uid=?", (scope, uid)
            ).fetchone()
        forced = False
        if decision == "manual" and cfg["join_mode"] == "rules":
            match = first(cfg, "join", text)
            if match:
                action = match[1]["action"]
                decision = {"allow": "pass", "deny": "reject", "human": "manual"}[
                    action
                ]
                forced = action == "human"
        if str(uid) in cfg["join_block"] or (
            cfg["join_attempts"] and attempts > cfg["join_attempts"]
        ):
            forced = True
            decision = "reject" if cfg["join_mode"] == "rules" else "manual"
        elif decision != "reject" and left and cfg["leave_review"]:
            forced = True
            decision = "manual"
        hint = "disabled"
        label = "强制人工审核" if forced else "人工审核"
        if (
            decision == "manual"
            and not forced
            and cfg["join_mode"] == "rules"
            and cfg["join_model"]
            and hasattr(self, "semantic")
        ):
            hint = await self.semantic.ask(
                scope, uid, "join", text, cfg["join_llm_rules"]
            )
            if not self.enabled(bot, gid) or self.store.config(scope) != cfg:
                return
            label = LABELS[hint]
            if hint in ("allow", "deny"):
                if scope not in self.config.get("semantic_groups", []):
                    return
                item.layer = "llm"
                decision = "pass" if hint == "allow" else "reject"
        default = (
            resolve_fallback(cfg, "join", hint) if hasattr(self, "router") else "human"
        )
        if (cfg["join_mode"] == "manual" or forced) and default != "human":
            default = "ignore"
        if decision == "manual" and default != "human":
            item.layer = "default"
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
                label = "等级不足或查询失败"
                if default != "human":
                    decision = "reject" if default == "deny" else "ignore"
        if self.store.config(scope) != cfg or not self.enabled(bot, gid):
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
                    self.store.config(scope) == cfg
                    and (
                        item.layer != "llm"
                        or scope in self.config.get("semantic_groups", [])
                    )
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
            )
            return
        return f"有新的入群申请 {uid}。请管理员在15分钟内 @机器人 通过入群 {key}，或使用拒绝入群、忽略入群。"

    async def decide(self, key, bot, gid, actor, admin, decision, guard=None):
        self.expire()
        item = self.pending.get(key)
        if not item or (item.bot, item.group) != (bot, gid):
            return "申请已失效或不在本群"
        if actor < 0 or (actor > 0 and hasattr(self, "router") and not guard):
            return "请由原群管理员在 QQ 审核"
        if actor > 0 and (
            actor == item.uid
            or await item.api.rank(actor) < 2
            or actor_rule(self.config, bot, gid, actor)
        ):
            return "没有审批权限"
        snapshot = self.store.config(f"{bot}:{gid}")
        if (
            await item.api.rank(bot) < 2
            or not self.enabled(bot, gid)
            or self.store.config(f"{bot}:{gid}") != snapshot
            or (actor > 0 and actor_rule(self.config, bot, gid, actor))
        ):
            return "未开放审核或机器人权限不足"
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
        return "已通过入群" if decision == "pass" else "已拒绝入群"
