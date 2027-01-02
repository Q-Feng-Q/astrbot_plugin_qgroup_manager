import asyncio
import re
import sqlite3
from contextlib import closing

from . import group_admins, review_texts
from .community import (
    DEFAULT,
    SettingsChanged,
    check,
    fallback,
    resolve_fallback,
    validate,
)
from .delivery import destinations, has_review, review_mode
from .discovery import Directory
from .fixed import ACTIONS, TEMPLATES, explain, first
from .notices import DEFAULTS as NOTICE_DEFAULTS
from .notices import PRESETS, VARIABLES
from .policy import (
    config_list,
    group_allowed,
    group_providers,
    group_scopes,
    model_authorized,
    model_provider,
    resolve,
)
from .review import hard_join, join_fallback
from .review_queue import ReviewQueue
from .risk_templates import RISK_TEMPLATES
from .rule_checks import conflict_hints
from .rule_templates import RULE_TEMPLATES, Library
from .runtime_settings import RuntimeSettings
from .semantics import daily_budget, provider_catalog, provider_loaded, trigger_terms
from .stats_service import Statistics
from .template_links import compare


class Panel:
    def __init__(self, plugin):
        self.plugin = plugin
        self.group_names = {}
        self.directory = Directory(plugin)
        self.runtime = RuntimeSettings(plugin)
        self.statistics = Statistics(self)
        self.library = Library(plugin.store)

    def review_preview(self, scope, scene, cfg, choice=None):
        """解释已命中的人工规则，不发通知，也不尝试替用户授权。"""
        choice = choice or fallback(cfg, scene)
        if choice != "human":
            issue = (
                "人工复核已关闭"
                if not cfg[scene + "_human"]
                else ("未配置接收人" if not has_review(cfg) else "按本群策略")
            )
            return (
                issue
                + "，"
                + {"allow": "放行", "deny": "拒绝", "ignore": "忽略"}[choice]
            )
        if scope == "*":
            return "审核通知需要逐群配置"
        config = self.plugin.config
        op = {"message": "mute", "appeal": "mute"}.get(scene, scene)
        policy = resolve(config, *scope.split(":"), op)
        if not policy.enabled:
            return "当前群管理已暂停，不推送"
        if policy.simulate:
            return "当前为模拟模式，不推送"
        if scene in ("message", "join") and not group_allowed(
            config, scope, "auto_groups"
        ):
            return "本群未加入 auto_groups，不推送"
        mode = review_mode(cfg)
        location = {"current": "本群", "custom": "指定审核群", "none": "指定 QQ"}[mode]
        if mode != "none" and cfg.get("review_users"):
            location += "及指定 QQ"
        return f"转 QQ 人工复核 · {location}，实际投递时校验权限"

    def model_issue(self, scope, cfg, operation="mute"):
        """试跑说明只展示缺少的条件，不回传供应商、预筛词或其他群的授权列表。"""
        config = self.plugin.config
        if scope == "*" or not resolve(config, *scope.split(":"), operation).enabled:
            return "disabled", "群管理已暂停或配置冲突"
        if not model_authorized(config, scope):
            return "disabled", "请在本群「LLM 判断」下点击「授权本群」"
        provider = model_provider(config, scope)
        if not provider:
            return (
                "disabled",
                "请在「运行设置」中选择本群模型或默认文本模型（fallback_provider）",
            )
        if provider_loaded(getattr(self.plugin, "context", None), provider) is False:
            return "failed", "所选文本模型未加载，请检查 AstrBot 供应商和插件配置"
        if not daily_budget(config, cfg):
            return "limited", "每日模型额度已关闭，请检查插件配置和本群额度"
        if not daily_budget(config, self.plugin.store.config(scope)):
            return "limited", "本群已保存的模型额度为 0，请先保存新的额度"
        return "disabled", ""

    async def join_preview(self, scope, cfg, uid, text, use_model):
        from .semantics import LABELS

        p = self.plugin
        count, _, left = p.store.join_facts(scope, uid)
        rule = hard_join(cfg, uid, text, count + 1, left)
        label = f"命中硬规则{rule.hit}" if rule.hit else rule.basis
        if cfg["join_attempts"] and scope != "*" and cfg["join_mode"] != "off":
            label += (
                f" · 本次为 24 小时内第 {count + 1} 次，上限 {cfg['join_attempts']} 次"
            )
        data = dict(
            join=rule.decision, rule=label, basis=label, model="跳过", human="无需推送"
        )
        if rule.index:
            data["hits"] = explain(cfg, "join", text)
            data["basis"] = data["hits"][0]
        if rule.decision == "off":
            return data
        if scope != "*":
            policy = resolve(p.config, *scope.split(":"), "join")
            if (
                not policy.enabled
                or policy.simulate
                or not group_allowed(p.config, scope, "auto_groups")
            ):
                data["human"] = (
                    "群管理已暂停"
                    if not policy.enabled
                    else "当前为模拟模式，不处理申请"
                    if policy.simulate
                    else "本群未加入 auto_groups，不处理申请"
                )
                return data
        choice = {"pass": "allow", "reject": "deny"}.get(rule.decision)
        hint = "disabled"
        if not choice and not rule.forced:
            status, issue = self.model_issue(scope, cfg, "join")
            if not cfg["join_model"]:
                data["model"] = "本群已关闭入群模型判断"
            elif not cfg["join_llm_rules"]:
                data["model"] = LABELS["empty"]
                hint = "empty"
            elif issue:
                data["model"] = issue
                hint = status
            elif not use_model:
                data["model"] = "符合模型判断条件，本次未调用"
                data["human"] = "未匹配时 · " + self.review_preview(
                    scope, "join", cfg, join_fallback(cfg, "uncertain", False)
                )
                if cfg["join_level"]:
                    data["human"] += f"。自动通过前需核实 QQ 等级 ≥ {cfg['join_level']}"
                return data
            else:
                hint = await p.semantic.ask(
                    scope, uid, "join", text, cfg["join_llm_rules"], preview=True
                )
                data["model"] = LABELS[hint]
                if hint in ("allow", "deny"):
                    choice = hint
        choice = choice or join_fallback(cfg, hint, rule.forced)
        if choice == "allow" and cfg["join_level"]:
            next_step = self.review_preview(
                scope, "join", cfg, join_fallback(cfg, hint, True)
            )
            data["human"] = (
                f"自动通过需协议确认 QQ 等级 ≥ {cfg['join_level']}。不足或查询失败时，{next_step}"
            )
        elif choice == "human":
            data["human"] = self.review_preview(scope, "join", cfg)
            if rule.blocked:
                data["human"] += "，只能拒绝或忽略"
        else:
            data["human"] = {
                "allow": "允许入群",
                "deny": "拒绝入群",
                "ignore": "忽略申请",
            }[choice]
        return data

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
        self.statistics.clear(f"{bot}:{gid}")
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
                if hasattr(p, "monitor"):
                    db.execute(
                        "DELETE FROM role_checks WHERE scope=?", (f"{bot}:{gid}",)
                    )
                db.execute(
                    """DELETE FROM review_quotes WHERE bot=? AND ticket IN
                    (SELECT ticket FROM routes WHERE bot=? AND gid=?)""",
                    (bot, bot, gid),
                )
                ReviewQueue.deactivate(db, bot, gid)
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

    @staticmethod
    def recent_audit(db, ids):
        return db.execute(
            """SELECT created,actor,target,operation,rule_id,result,
            CASE WHEN hit_layer='human' AND (operation GLOB 'review_*'
                OR operation IN ('message','join','command','card','appeal'))
                THEN action ELSE NULL END
            FROM audit WHERE bot=? AND gid=? ORDER BY id DESC LIMIT 50""",
            ids,
        ).fetchall()

    def state(self):
        p = self.plugin
        p.review.expire()
        scopes, invalid = group_scopes(p.config)
        groups = p.store.snapshot(scopes, include_history=False)
        # 急停期间也能发现配置冲突。只读计算，不向外暴露供应商或配置原文。
        check_config = {**p.config, "emergency_stop": False}
        risk_grants = {
            row
            for row in config_list(p.config, "risk_permissions")
            if isinstance(row, str)
        }
        daily = p.config.get("model_daily", 30)
        _, model_invalid = group_scopes(p.config, "semantic_groups")
        _, auto_invalid = group_scopes(p.config, "auto_groups")
        provider = model_provider(p.config)
        overrides = group_providers(p.config)
        loaded = (
            provider_catalog(getattr(p, "context", None))
            if provider or overrides
            else None
        )
        with closing(sqlite3.connect(p.manager.path)) as db, p.store.db() as community:
            catalog = self.library.catalog(community)
            for scope, item in groups.items():
                if scope == "*":
                    continue
                ids = scope.split(":")
                item["name"] = self.group_names.get(scope, "")
                policy = resolve(check_config, *ids, "mute")
                selected = (
                    overrides.get(scope, provider) if overrides is not None else None
                )
                item["checks"] = dict(
                    policy=policy.reason,
                    kick_authorized=f"{scope}:kick" in risk_grants,
                    auto=group_allowed(p.config, scope, "auto_groups"),
                    messages=group_allowed(p.config, scope, "message_groups"),
                    semantic=model_authorized(p.config, scope),
                    provider=bool(selected),
                    provider_loaded=(
                        selected in loaded if selected and loaded is not None else None
                    ),
                    custom_provider=overrides is None or scope in overrides,
                    provider_invalid=selected is None,
                    join_simulated=resolve(check_config, *ids, "join").simulate,
                    message_simulated=policy.simulate,
                )
                item["audit"] = self.recent_audit(db, ids)
                item["usage"] = db.execute(
                    """SELECT hit_layer,count(*) FROM audit WHERE bot=? AND gid=?
                    AND result NOT IN ('pending','fallback') GROUP BY hit_layer""",
                    ids,
                ).fetchall()
                item["sources"] = compare(community, scope, catalog, item["effective"])
                if hasattr(p, "semantic"):
                    reused = community.execute(
                        "SELECT hits FROM model_reuse WHERE scope=? AND day=date('now','+8 hours')",
                        (scope,),
                    ).fetchone()
                    item["cache_hits"] = reused[0] if reused else 0
                if hasattr(p, "monitor") and item["effective"]["review_role_watch"]:
                    item["role_check"] = community.execute(
                        "SELECT role,checked FROM role_checks WHERE scope=?",
                        (scope,),
                    ).fetchone()
                item["today_rules"] = community.execute(
                    """SELECT coalesce(sum(hits),0) FROM rule_daily
                    WHERE scope=? AND day=date('now','+8 hours')""",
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
            risk_templates=list(RISK_TEMPLATES),
            builtin_templates=list(RULE_TEMPLATES),
            rule_templates=catalog,
            notice_templates=PRESETS,
            notice_variables=VARIABLES,
            stop=p.config.get("emergency_stop", True) is not False,
            simulate=p.config.get("dry_run", True) is not False,
            checks=dict(
                review_recovery=getattr(
                    getattr(getattr(p, "router", None), "queue", None), "stable", None
                ),
                invalid=invalid,
                commands=p.config.get("commands_enabled", True) is True,
                provider=bool(provider),
                provider_loaded=provider in loaded
                if provider and loaded is not None
                else None,
                model_invalid=model_invalid,
                auto_invalid=auto_invalid,
                model_writable=callable(getattr(p.config, "save_config", None)),
                budget=daily if type(daily) is int and daily > 0 else 0,
                triggers=bool(trigger_terms(p.config)),
            ),
        )

    async def review_status(self, scope, body):
        """查询指定接收位置最近一次审核通知结果。无消息正文或审批编号。"""
        bot, gid = map(int, scope.split(":"))
        data = body.get("values")
        if not isinstance(data, dict) or data.keys() - {
            "review_group",
            "review_mode",
            "review_users",
        }:
            raise ValueError("审核接收位置无效")
        cfg = validate(data)
        if str(bot) in cfg["review_users"]:
            raise ValueError("不能将机器人自身设为审核 QQ")
        targets = sorted(destinations(cfg, bot, gid))
        roles = {}
        if targets and body.get("check") is True:
            roles = await self.directory.review_roles(scope, targets)
            if scope not in group_scopes(self.plugin.config)[0]:
                raise ValueError("群管理范围已变化")
        rows = []
        with closing(sqlite3.connect(self.plugin.manager.path)) as db:
            last = {
                (kind, target): (created, status)
                for kind, target, created, status in db.execute(
                    """SELECT rule_id,target,created,result FROM audit WHERE id IN (
                SELECT max(id) FROM audit WHERE bot=? AND gid=? AND operation='notify'
                AND rule_id IN ('review_group','review_user') GROUP BY rule_id,target)""",
                    (bot, gid),
                )
            }
        for dest in targets:
            kind = "review_group" if dest < 0 else "review_user"
            rows.append(
                dict(dest=dest, role=roles.get(dest), last=last.get((kind, abs(dest))))
            )
        return dict(rows=rows)

    async def group_health(self, scope, *, force=False):
        """按需核对群的入口和实际模型调用结果，不发送消息或执行模型试跑。"""
        p = self.plugin
        report = await self.directory.health(scope, force=force)
        if getattr(p, "worker", True) is None or not group_allowed(
            p.config, scope, "enabled_groups"
        ):
            return {"error": "本群管理已关闭或插件已停用，请刷新面板"}
        if hasattr(p, "semantic"):
            with p.store.db() as db:
                total, rejected, failed, pending, stale = db.execute(
                    """SELECT count(*),coalesce(sum(result='invalid'),0),
                       coalesce(sum(result='failed'),0),coalesce(sum(result='pending'),0),
                       coalesce(sum(result='stale'),0)
                       FROM model_calls WHERE scope=? AND day=date('now','+8 hours')
                       AND purpose IN ('message','join','card','title','appeal')""",
                    (scope,),
                ).fetchone()
            report["model_calls"] = dict(
                total=total,
                invalid=rejected,
                failed=failed,
                pending=pending,
                stale=stale,
            )
        return report

    def template_result(self, result):
        states = {}
        with self.plugin.store.db() as db:
            groups = set(group_scopes(self.plugin.config)[0])
            for (key,) in db.execute("SELECT DISTINCT scope FROM template_links"):
                if key in groups:
                    states[key] = compare(
                        db, key, result["rule_templates"], self.plugin.store.config(key)
                    )
        return {**result, "source_states": states}

    async def action(self, body):
        p = self.plugin
        scope = body["scope"]
        action = body["action"]
        if action == "model_access":
            enabled = body.get("enabled")
            error = self.directory.model_access(scope, enabled, body.get("expected"))
            if error:
                return {"error": error}
            bot, gid = map(int, scope.split(":"))
            result = {"semantic": model_authorized(p.config, scope)}
            try:
                p.manager.record(
                    bot,
                    gid,
                    -1,
                    bot,
                    "model_access",
                    0,
                    "fixed",
                    "grant_model" if enabled else "revoke_model",
                    "pass",
                    "success",
                    None,
                )
                with closing(sqlite3.connect(p.manager.path)) as db:
                    result["audit"] = self.recent_audit(db, (bot, gid))
            except sqlite3.Error:
                result["warning"] = "授权状态已更新，但操作审计暂时不可用"
            return result
        if action == "manage":
            enabled = body["enabled"]
            error = await self.directory.manage(scope, enabled, body.get("role"))
            if error:
                return {"error": error}
            bot, gid = map(int, scope.split(":"))
            if not enabled:
                self._deactivate(bot, gid)
                if semantic := getattr(p, "semantic", None):
                    semantic.invalidate(scope)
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
        if action in ("plugin_admins", "plugin_admin_search", "plugin_admin_change"):
            if scope == "*":
                return {"error": "请先选择一个已开启管理的群"}
            return await group_admins.panel_action(p, self.directory, scope, body)
        if action in (
            "review_templates",
            "review_template_preview",
            "review_templates_save",
        ):
            if getattr(p, "worker", True) is None:
                return {"error": "插件已停用"}
            if action == "review_template_preview":
                return await asyncio.to_thread(review_texts.panel_action, p.store, body)
            return review_texts.panel_action(p.store, body)
        if action == "runtime_options":
            return self.runtime.options(scope)
        if action == "group_health":
            if scope == "*":
                return {"error": "请选择一个已开启管理的群"}
            return await self.group_health(scope, force=body.get("force") is True)
        if action == "runtime_save":
            result = self.runtime.apply(body)
            if "error" not in result:
                self.statistics.clear_previews(
                    None if result["global_changed"] else scope
                )
                result["state"] = self.state()
            return result
        if action == "insights":
            from .insights import report

            scopes = group_scopes(p.config)[0] if scope == "*" else [scope]
            return await asyncio.to_thread(report, p.store, scopes, body.get("days", 7))
        if action == "review_status" and scope != "*":
            try:
                return await self.review_status(scope, body)
            except ValueError as error:
                return {"error": str(error)}
        if action == "rule_check":
            try:
                validate(body.get("values"), partial=True)
                return dict(
                    issues=conflict_hints(
                        validate(
                            (p.store.current("*")[1] if scope != "*" else {})
                            | body["values"]
                        )
                    )
                )
            except ValueError as error:
                return {"error": str(error)}
        if action in ("save_template", "remove_template"):
            if scope != "*":
                return {"error": "请在通用模板库中管理模板"}
            try:
                if action == "save_template":
                    return self.template_result(self.library.save(body))
                return self.template_result(self.library.remove(body.get("template")))
            except ValueError as error:
                return {"error": str(error)}
        if action in (
            "create_template",
            "quote_template",
            "template_diff",
            "batch_preview",
            "batch_apply",
        ):
            if scope == "*":
                return {"error": "请先进入具体群聊的设置"}
            try:
                if action == "create_template":
                    return self.template_result(self.library.create(scope, body))
                if action in ("quote_template", "template_diff"):
                    return self.library.preview(scope, body)
                targets = body.get("targets")
                if (
                    not isinstance(targets, dict)
                    or scope not in targets
                    or len(targets) < 2
                ):
                    return {"error": "批量引用必须包含当前群和至少一个其他群"}
                managed, invalid = group_scopes(p.config)
                if invalid:
                    return {"error": "群管理范围有误，请先修正配置"}
                allowed = [
                    key
                    for key in managed
                    if resolve(
                        {**p.config, "emergency_stop": False}, *key.split(":"), "mute"
                    ).enabled
                ]
                plan = self.library.batch(body, allowed, commit=action == "batch_apply")
                if action == "batch_apply":
                    return dict(changed=plan["changed"], state=self.state())
                return plan
            except ValueError as error:
                return {"error": str(error)}
        if action == "fixed_preview":
            # 单条试跑仅判断条件，不使用保存的配置，不触发外部调用。
            row = body["rule"]
            if not isinstance(row, dict) or not isinstance(body["text"], str):
                raise ValueError
            cfg = validate({"fixed_rules": [dict(row, enabled=True)]})
            return dict(matched=bool(first(cfg, row["scene"], body["text"])))
        if action in ("dashboard", "stats_view", "stats_preview", "stats_send"):
            return await self.statistics.action(body)
        if action == "sync":
            return await self.sync(body.get("force") is True)
        elif action == "save":
            try:
                p.store.save(
                    scope,
                    body["rev"],
                    body["values"],
                    sources=body.get("sources"),
                    shared_rev=body.get("shared_rev"),
                )
                if scope == "*" or not p.store.config(scope)["stats"]:
                    self.statistics.clear(None if scope == "*" else scope)
            except SettingsChanged as error:
                return {"error": str(error), "code": "settings_changed"}
            except ValueError as error:
                return {"error": str(error)}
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
            if kind == "join":
                return await self.join_preview(
                    scope, cfg, int(actor), text, body.get("use_model") is True
                )
            status, issue = self.model_issue(scope, cfg)
            authorized = not issue
            rule = check(
                cfg,
                actor,
                text,
                int(body["count"]),
                body["clock"],
                int(body.get("streak", 0)),
            )
            if rule.startswith("rule:") and kind == "message":
                action = rule.split(":")[-1]
                return dict(
                    rule=ACTIONS[action],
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
                        model="本次未调用",
                        human="未匹配时按本群策略处理",
                    )
                if authorized and body.get("use_model") is True:
                    decision, layer = await p.semantic.content(
                        scope, int(actor), kind, text, cfg, preview=True
                    )
                else:
                    decision, layer = resolve_fallback(cfg, kind, status), "default"
                return dict(
                    rule="clear",
                    model=LABELS[decision]
                    if layer == "llm"
                    else issue or "未使用或未匹配",
                    human={
                        "human": self.review_preview(scope, kind, cfg),
                        "allow": "内容放行，保留必要确认",
                        "deny": "拒绝",
                        "ignore": "忽略",
                    }[decision],
                )
            eligible = rule == "clear" and candidate(
                p.config, scope, text, cfg["llm_all"]
            )
            model = (
                issue or "未进入预筛范围，请检查预筛词或「检查全部文本」"
                if rule == "clear"
                else "硬规则已判定，跳过模型"
            )
            needed = False
            answer = "disabled"
            if eligible:
                needed = True
                if not cfg["message_model"]:
                    model = "本群关闭了此场景的 LLM 判断"
                elif not cfg["llm_rules"]:
                    model = LABELS["empty"]
                    answer = "empty"
                elif not authorized:
                    model = issue
                    answer = status
                elif body.get("use_model") is True:
                    answer = await p.semantic.ask(
                        scope,
                        int(actor),
                        "message",
                        text,
                        cfg["llm_rules"],
                        preview=True,
                    )
                    model = LABELS[answer]
                    needed = answer not in ("allow", "deny")
                else:
                    model = "符合模型判断条件，本次未调用"
                    needed = None
            human = "无需推送"
            if rule in ("flood", "night", "repeated"):
                human = {
                    "enforce": "按处罚设置处理",
                    "observe": "仅记录",
                    "human": self.review_preview(scope, kind, cfg),
                }[cfg["behavior_action"]]
            if needed is not False:
                human = ("未匹配时 · " if needed is None else "") + self.review_preview(
                    scope, kind, cfg, resolve_fallback(cfg, kind, answer)
                )
            return dict(rule=rule, model=model, human=human)
        else:
            raise ValueError("未知请求")
        return self.state()
