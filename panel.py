import asyncio
import base64
import sqlite3
from contextlib import closing

from .community import DEFAULT, check, resolve_fallback, validate
from .fixed import ACTIONS, TEMPLATES, explain, first
from .review import classify


class Panel:
    def __init__(self, plugin):
        self.plugin = plugin
        self.group_names = {}

    def state(self):
        p = self.plugin
        p.review.expire()
        groups = p.store.snapshot(p.config.get("enabled_groups", []))
        with closing(sqlite3.connect(p.manager.path)) as db:
            for scope, item in groups.items():
                if scope == "*":
                    continue
                ids = scope.split(":")
                item["name"] = self.group_names.get(scope, "")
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
            templates=TEMPLATES,
            stop=p.config.get("emergency_stop", True),
            simulate=p.config.get("dry_run", True),
        )

    async def action(self, body):
        p = self.plugin
        scope = body["scope"]
        if scope != "*" and scope not in p.config.get("enabled_groups", []):
            raise ValueError("群不在管理范围")
        action = body["action"]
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
            from .onebot import OneBot

            for bot in {k[0] for k in p.activities.calls}:
                call = next(c for (b, _), c in p.activities.calls.items() if b == bot)
                groups = await OneBot(call, 0).call_private("get_group_list")
                for row in groups:
                    k = f"{bot}:{row['group_id']}"
                    if k in p.config.get("enabled_groups", []):
                        self.group_names[k] = row["group_name"]
        elif action == "save":
            p.store.save(scope, body["rev"], body["values"])
        elif action == "test":
            cfg = validate(body["values"])
            from .semantics import LABELS, candidate

            text = body["text"]
            actor = body["actor"]
            rule = check(cfg, actor, text, int(body["count"]), body["clock"])
            if (
                (rule == "clear" or rule.startswith("rule:"))
                and cfg["duplicate_limit"]
                and int(body.get("streak", 0)) >= cfg["duplicate_limit"]
            ):
                rule = "repeated"
            join = classify(cfg, text)
            kind = body.get("kind", "message")
            if rule.startswith("rule:") and kind == "message":
                action = rule.split(":")[-1]
                return dict(
                    rule=ACTIONS[action],
                    join=join,
                    model="跳过",
                    human="转 QQ 人工复核" if action == "human" else "无需推送",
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
                        human="保留必要的权限检查及安全确认",
                    )
                if (
                    cfg[kind + "_model"]
                    and cfg[kind + "_llm_rules"]
                    and body.get("use_model") is not True
                ):
                    return dict(
                        rule="clear",
                        join=join,
                        model="本次未调用",
                        human="未匹配时按本群策略处理",
                    )
                decision, layer = await p.semantic.content(
                    scope, int(actor), kind, text, cfg
                )
                return dict(
                    rule="clear",
                    join=join,
                    model=LABELS[decision] if layer == "llm" else "未使用或未匹配",
                    human={
                        "human": "转 QQ 复核",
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
                        human="转 QQ 人工复核"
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
                elif (
                    scope == "*"
                    or scope not in p.config.get("semantic_groups", [])
                    or not p.config.get("fallback_provider")
                    or p.config.get("emergency_stop", True)
                ):
                    model = "模型未启用或已急停"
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
                    "human": "转 QQ 人工复核",
                }[cfg["behavior_action"]]
            if needed is None:
                human = "仅在 LLM 未匹配时转人工"
            if needed:
                human = "将转 QQ 人工复核"
                if not cfg["review_group"] and not cfg["review_users"]:
                    human = "需要人工复核，未配置接收人"
                elif (
                    scope not in p.config.get("auto_groups", [])
                    or p.config.get("dry_run", True)
                    or p.config.get("emergency_stop", True)
                ):
                    human = "需要人工复核，当前未授权实际推送"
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
