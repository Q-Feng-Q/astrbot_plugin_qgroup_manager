import asyncio
import base64
import re
import sqlite3
from contextlib import closing

from .community import DEFAULT, check, resolve_fallback, validate
from .discovery import Directory
from .fixed import ACTIONS, TEMPLATES, explain, first
from .notices import DEFAULTS as NOTICE_DEFAULTS
from .notices import PRESETS, VARIABLES
from .policy import group_scopes, resolve
from .review import classify
from .rule_templates import RULE_TEMPLATES, quote


class Panel:
    def __init__(self, plugin):
        self.plugin = plugin
        self.group_names = {}
        self.directory = Directory(plugin)

    def review_preview(self, scope, scene, cfg):
        """解释已命中的人工规则，不发通知，也不尝试替用户授权。"""
        if not cfg["review_group"] and not cfg["review_users"]:
            return "需要人工复核，未配置接收人"
        if scope == "*":
            return "审核通知需要逐群配置"
        config = self.plugin.config
        op = {"message": "mute", "appeal": "mute"}.get(scene, scene)
        policy = resolve(config, *scope.split(":"), op)
        if not policy.enabled:
            return "当前群管理已暂停，不推送"
        if policy.simulate:
            return "当前为模拟模式，不推送"
        if scene in ("message", "join") and scope not in config.get("auto_groups", []):
            return "本群未加入 auto_groups，不推送"
        return "转 QQ 人工复核，实际投递时校验权限"

    async def sync(self, force=False):
        from .onebot import OneBot

        p = self.plugin
        directory = await self.directory.discover(force)
        scopes = set(group_scopes(p.config)[0])
        if directory["bots"] or directory["failed"]:
            self.group_names = {
                **{k: v for k, v in self.group_names.items() if k in scopes},
                **directory["entries"],
            }
            return self.state() | {
                "directory": directory,
                "sync": {
                    "bots": len(directory["bots"]),
                    "updated": len(scopes.intersection(directory["entries"])),
                    "failed": directory["failed"],
                },
            }
        # 旧适配器只提供事件回调时，仍支持同步已管理的群名。
        calls = {
            b: call
            for (b, g), call in getattr(
                getattr(p, "activities", None), "calls", {}
            ).items()
            if f"{b}:{g}" in scopes
        }
        updated = set()
        failed = 0
        for bot, call in calls.items():
            try:
                groups = await OneBot(call, 0).call_private("get_group_list")
                for row in groups:
                    key = f"{bot}:{row['group_id']}"
                    if key in scopes and isinstance(row.get("group_name"), str):
                        self.group_names[key] = row["group_name"]
                        updated.add(key)
            except Exception:
                # 协议端还可能抛出自己的断线异常。保留其他账号成功的结果。
                failed += 1
        return self.state() | {
            "directory": directory,
            "sync": dict(bots=len(calls), updated=len(updated), failed=failed),
        }

    def _deactivate(self, bot, gid):
        """关闭后不再接收旧审核回执，重新开启时也不能重放。"""
        p = self.plugin
        pair = bot, gid
        if hasattr(p, "activities"):
            p.activities.calls.pop(pair, None)
        if hasattr(p, "private"):
            for key, task in list(p.private.pending.items()):
                if (key[0], task[2]) == pair:
                    p.private.pending.pop(key)
        for key, entry in list(p.review.pending.items()):
            if (entry.bot, entry.group) == pair:
                p.review.pending.pop(key)
        for key in list(p.manager.choices.items):
            if key[:2] == pair:
                p.manager.choices.items.pop(key)
        if hasattr(p, "router"):
            for tasks in (p.router.flags, p.router.cards, p.router.commands):
                for key, task in list(tasks.items()):
                    if task[1:3] == pair:
                        tasks.pop(key)
            with p.store.db() as db:
                db.execute(
                    """DELETE FROM review_quotes WHERE bot=? AND ticket IN
                    (SELECT ticket FROM routes WHERE bot=? AND gid=?)""",
                    (bot, bot, gid),
                )
                db.execute("DELETE FROM routes WHERE bot=? AND gid=?", pair)
                db.execute(
                    "UPDATE appeals SET reviewer=0 WHERE scope=? AND reviewer IS NULL",
                    (f"{bot}:{gid}",),
                )
                db.execute(
                    "UPDATE polls SET state='expired' WHERE scope=? AND state='open'",
                    (f"{bot}:{gid}",),
                )
        with closing(sqlite3.connect(p.manager.path)) as db, db:
            db.execute(
                """UPDATE approvals SET state='expired'
                WHERE bot=? AND gid=? AND state='waiting'""",
                pair,
            )

    def state(self):
        p = self.plugin
        p.review.expire()
        scopes, invalid = group_scopes(p.config)
        groups = p.store.snapshot(scopes)
        # 急停期间也能发现配置冲突。只读计算，不向外暴露供应商或配置原文。
        check_config = {**p.config, "emergency_stop": False}
        daily = p.config.get("model_daily", 30)
        provider = p.config.get("fallback_provider", "")
        with closing(sqlite3.connect(p.manager.path)) as db:
            for scope, item in groups.items():
                if scope == "*":
                    continue
                ids = scope.split(":")
                item["name"] = self.group_names.get(scope, "")
                policy = resolve(check_config, *ids, "mute")
                item["checks"] = dict(
                    policy=policy.reason,
                    auto=scope in (p.config.get("auto_groups") or []),
                    semantic=scope in (p.config.get("semantic_groups") or []),
                    join_simulated=resolve(check_config, *ids, "join").simulate,
                    message_simulated=policy.simulate,
                )
                item["audit"] = db.execute(
                    """SELECT created,actor,target,operation,rule_id,result
                    FROM audit WHERE bot=? AND gid=? ORDER BY id DESC LIMIT 50""",
                    ids,
                ).fetchall()
                item["usage"] = db.execute(
                    """SELECT hit_layer,count(*) FROM audit WHERE bot=? AND gid=?
                    AND result NOT IN ('pending','fallback') GROUP BY hit_layer""",
                    ids,
                ).fetchall()
                with p.store.db() as community:
                    item["today_rules"] = community.execute(
                        """SELECT count(*) FROM violations WHERE scope=? AND t>=
                        strftime('%s','now','+8 hours','start of day','-8 hours')""",
                        (scope,),
                    ).fetchone()[0]
                    if hasattr(p, "semantic"):
                        item["models"] = community.execute(
                            """SELECT day,purpose,count(*),sum(tokens)
                            FROM model_calls WHERE scope=? GROUP BY day,purpose ORDER BY day DESC LIMIT 30""",
                            (scope,),
                        ).fetchall()
        return dict(
            groups=groups,
            defaults=DEFAULT,
            notice_fields=list(NOTICE_DEFAULTS),
            templates=TEMPLATES,
            rule_templates=RULE_TEMPLATES,
            notice_templates=PRESETS,
            notice_variables=VARIABLES,
            stop=p.config.get("emergency_stop", True) is not False,
            simulate=p.config.get("dry_run", True) is not False,
            checks=dict(
                invalid=invalid,
                commands=p.config.get("commands_enabled", True) is True,
                provider=isinstance(provider, str) and bool(provider.strip()),
                budget=daily if type(daily) is int and daily > 0 else 0,
                triggers=any(
                    isinstance(word, str) and word.strip()
                    for word in (p.config.get("semantic_triggers") or [])
                ),
            ),
        )

    async def action(self, body):
        p = self.plugin
        scope = body["scope"]
        action = body["action"]
        if action == "manage":
            enabled = body["enabled"]
            error = await self.directory.manage(scope, enabled, body.get("role"))
            if error:
                return {"error": error}
            bot, gid = map(int, scope.split(":"))
            if not enabled:
                self._deactivate(bot, gid)
            p.manager.record(
                bot,
                gid,
                -1,
                bot,
                "management",
                0,
                "fixed",
                "enable" if enabled else "disable",
                "pass",
                "success",
                None,
            )
            return self.state()
        if action == "roles" and scope == "*":
            return await self.directory.roles(body["scopes"])
        if scope != "*" and scope not in group_scopes(p.config)[0]:
            raise ValueError("群不在管理范围")
        if action == "quote_template":
            # 返回表单差异，仍需管理员使用原有保存入口提交。
            rev = p.store.current(scope)[0]
            shared_rev, shared = p.store.current("*")
            if body.get("rev") != rev or body.get("shared_rev") != shared_rev:
                return {"error": "群设置或默认模板已变化，请刷新后重新引用"}
            try:
                return quote(
                    body.get("template"),
                    body.get("parts"),
                    scope,
                    shared if scope != "*" else {},
                    body.get("values"),
                )
            except ValueError as exc:
                return {"error": str(exc)}
        if action == "fixed_preview":
            # 单条试跑仅判断条件，不使用保存的配置，不触发外部调用。
            row = body["rule"]
            if not isinstance(row, dict) or not isinstance(body["text"], str):
                raise ValueError
            cfg = validate({"fixed_rules": [dict(row, enabled=True)]})
            return dict(matched=bool(first(cfg, row["scene"], body["text"])))
        if action == "dashboard":
            from .dashboard import picture, snapshot, summary

            if scope == "*" or not p.store.config(scope)["stats"]:
                raise ValueError("请先为本群开启发言统计")
            data = await asyncio.to_thread(
                snapshot, p.store, scope, body.get("days", 7)
            )
            try:
                png = base64.b64encode(await asyncio.to_thread(picture, data)).decode(
                    "ascii"
                )
            except (ImportError, OSError):
                png = ""
            return dict(png=png, text=summary(data))
        if action == "sync":
            return await self.sync(body.get("force") is True)
        elif action == "save":
            p.store.save(scope, body["rev"], body["values"])
        elif action == "test":
            cfg = validate(body["values"])
            from .semantics import LABELS, candidate

            text = body["text"]
            actor = str(body["actor"])
            kind = body.get("kind", "message")
            if (
                not isinstance(text, str)
                or not re.fullmatch("[1-9][0-9]{0,11}", actor)
                or kind not in ("message", "join", "card", "title", "appeal")
            ):
                raise ValueError
            authorized = (
                scope != "*"
                and resolve(p.config, *scope.split(":"), "mute").enabled
                and scope in p.config.get("semantic_groups", [])
                and bool(p.config.get("fallback_provider"))
            )
            rule = check(cfg, actor, text, int(body["count"]), body["clock"])
            if (
                (rule == "clear" or rule.startswith("rule:"))
                and cfg["duplicate_limit"]
                and int(body.get("streak", 0)) >= cfg["duplicate_limit"]
            ):
                rule = "repeated"
            join = classify(cfg, text)
            if rule.startswith("rule:") and kind == "message":
                action = rule.split(":")[-1]
                return dict(
                    rule=ACTIONS[action],
                    join=join,
                    model="跳过",
                    human=self.review_preview(scope, kind, cfg)
                    if action == "human"
                    else "无需推送",
                    hits=explain(cfg, kind, text),
                )
            if kind in ("card", "title", "appeal"):
                from .semantics import hard_content

                if not cfg[kind + "_enabled"]:
                    return dict(
                        rule="未开启内容检查",
                        join=join,
                        model="跳过",
                        human="沿用原有操作权限与审批",
                    )
                fixed = hard_content(cfg, kind, text)
                if fixed:
                    return dict(
                        hits=explain(cfg, kind, text)
                        if not hard_content({**cfg, "fixed_rules": []}, kind, text)
                        else [],
                        rule=ACTIONS[fixed],
                        join=join,
                        model="硬规则已判定",
                        human=self.review_preview(scope, kind, cfg)
                        if fixed == "human"
                        else "保留必要的权限检查及安全确认",
                    )
                if (
                    authorized
                    and cfg[kind + "_model"]
                    and cfg[kind + "_llm_rules"]
                    and body.get("use_model") is not True
                ):
                    return dict(
                        rule="clear",
                        join=join,
                        model="本次未调用",
                        human="未匹配时按本群策略处理",
                    )
                if authorized and body.get("use_model") is True:
                    decision, layer = await p.semantic.content(
                        scope, int(actor), kind, text, cfg
                    )
                else:
                    decision, layer = resolve_fallback(cfg, kind, "disabled"), "default"
                return dict(
                    rule="clear",
                    join=join,
                    model=LABELS[decision] if layer == "llm" else "未使用或未匹配",
                    human={
                        "human": self.review_preview(scope, kind, cfg),
                        "allow": "内容放行，保留必要确认",
                        "deny": "拒绝",
                        "ignore": "忽略",
                    }[decision],
                )
            is_join = kind == "join"
            if (
                is_join
                and cfg["join_mode"] == "rules"
                and str(actor) in cfg["join_block"]
            ):
                join = "reject"
            if is_join and cfg["join_mode"] == "off":
                join = "off"
            if is_join and join == "manual" and cfg["join_mode"] == "rules":
                match = first(cfg, kind, text)
                if match:
                    action = match[1]["action"]
                    return dict(
                        rule=ACTIONS[action],
                        join=join,
                        model="跳过",
                        human=self.review_preview(scope, kind, cfg)
                        if action == "human"
                        else "仍检查入群限制",
                        hits=explain(cfg, kind, text),
                    )
            needed = join == "manual" if is_join else False
            eligible = (
                (needed and cfg["join_mode"] == "rules")
                if is_join
                else (
                    rule == "clear" and candidate(p.config, scope, text, cfg["llm_all"])
                )
            )
            model = "硬规则已判定，跳过模型"
            if not is_join and rule == "clear":
                model = "未进入预筛范围，跳过模型"
            if is_join and cfg["join_mode"] == "manual":
                model = "仅人工审核"
            scene = "join" if is_join else "message"
            answer = "disabled"
            if eligible:
                rules = cfg["join_llm_rules" if is_join else "llm_rules"]
                if not cfg[scene + "_model"]:
                    model = "本群关闭了此场景的 LLM 判断"
                    needed = True
                elif not rules:
                    model = LABELS["empty"]
                    needed = True
                elif not authorized:
                    model = "模型未授权或群管理已暂停"
                    needed = True
                elif body.get("use_model") is True:
                    answer = await p.semantic.ask(
                        scope,
                        int(actor),
                        "join" if is_join else "message",
                        text,
                        rules,
                    )
                    model = LABELS[answer]
                    needed = answer not in ("allow", "deny")
                else:
                    model = "符合模型判断条件，本次未调用"
                    needed = None
            human = "无需推送"
            if not is_join and rule in ("flood", "night", "repeated"):
                human = {
                    "enforce": "按处罚设置处理",
                    "observe": "仅记录",
                    "human": self.review_preview(scope, kind, cfg),
                }[cfg["behavior_action"]]
            if needed is None:
                human = "未匹配时 · " + self.review_preview(scope, kind, cfg)
            if needed:
                human = self.review_preview(scope, kind, cfg)
            default = resolve_fallback(cfg, scene, answer)
            if is_join and cfg["join_mode"] == "manual" and default != "human":
                default = "ignore"
            if needed is not False and default != "human":
                human = (
                    ("未匹配时" if needed is None else "")
                    + "使用默认方式 · "
                    + {"allow": "放行", "deny": "拒绝", "ignore": "忽略"}[default]
                )
            return dict(rule=rule, join=join, model=model, human=human)
        else:
            raise ValueError("未知请求")
        return self.state()
