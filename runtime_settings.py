"""面板运行设置。全局运行模式与单个管理账号的群授权分开提交。"""

import hashlib
import json
import sqlite3

from .policy import group_allowed, group_scopes, model_provider, resolve
from .semantics import provider_catalog, trigger_terms
from .settings_store import RUNTIME_FIELDS, SCOPE_TABLES, public_name, save_settings

GRANTS = {
    "auto": "auto_groups",
    "semantic": "semantic_groups",
    "messages": "message_groups",
}
GLOBAL = {"mode", "commands", "provider", "limit", "triggers"}
REVISION_FIELDS = RUNTIME_FIELDS | SCOPE_TABLES.keys() | {"overrides", "max_seconds"}


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _revision(cfg, scope):
    return _digest([scope, {key: cfg[key] for key in REVISION_FIELDS if key in cfg}])


def _mode(cfg):
    if cfg.get("emergency_stop", True) is not False:
        return "stop"
    return "live" if cfg.get("dry_run", True) is False else "simulate"


def _models(context):
    catalog = provider_catalog(context)
    options = {}
    for key, model in (catalog or {}).items():
        name = public_name(key)
        if not name:
            continue
        model_name = public_name(model)
        label = f"{model_name} · {name}" if model_name and model_name != name else name
        options[_digest([key, model_name])] = (key, label)
    return catalog is not None, options


def _triggers(terms):
    if not isinstance(terms, list) or len(terms) > 200:
        raise ValueError("最多设置 200 条预筛词")
    cleaned = {}
    for term in terms:
        if not isinstance(term, str) or len(term) > 80 or not public_name(term):
            raise ValueError("每条预筛词请填写 1 至 80 个普通字符，避免链接或敏感内容")
        cleaned[term.strip()] = None
    return list(cleaned)


class RuntimeSettings:
    def __init__(self, plugin):
        self.plugin = plugin

    def options(self, scope):
        p = self.plugin
        cfg = p.config
        groups = group_scopes(cfg)[0]
        if scope != "*" and scope not in groups:
            raise ValueError("群不在管理范围")
        available, models = _models(getattr(p, "context", None))
        current = model_provider(cfg)
        selected = next((k for k, (key, _) in models.items() if key == current), None)
        terms = trigger_terms(cfg)
        visible = [term for term in terms if public_name(term)]
        limit = cfg.get("model_daily", 30)
        values = dict(
            mode=_mode(cfg),
            provider=selected or ("missing" if current else ""),
            commands=cfg.get("commands_enabled", True) is True,
            limit=max(0, limit) if type(limit) is int else 0,
            triggers=visible,
        )
        counts = {}
        for key, field in GRANTS.items():
            allowed = set(group_scopes(cfg, field)[0])
            counts[key] = len(allowed.intersection(groups))
            if scope != "*":
                values[key] = scope in allowed
        return dict(
            scope=scope,
            values=values,
            revision=_revision(cfg, scope),
            writable=callable(getattr(cfg, "save_config", None)),
            groups=len(groups),
            counts=counts,
            models=[dict(value=k, label=label) for k, (_, label) in models.items()],
            catalog_available=available,
            hidden_terms=len(terms) != len(visible),
        )

    def _changes(self, scope, patch):
        p = self.plugin
        cfg = p.config
        if (
            not isinstance(patch, dict)
            or not patch
            or patch.keys() - GLOBAL - GRANTS.keys()
        ):
            raise ValueError("请先选择要更改的运行设置")
        changes = {}
        if "mode" in patch:
            mode = patch["mode"]
            if mode not in ("stop", "simulate", "live"):
                raise ValueError("运行模式无效")
            changes["emergency_stop"] = mode == "stop"
            if mode != "stop":
                changes["dry_run"] = mode == "simulate"
        if "commands" in patch:
            if type(patch["commands"]) is not bool:
                raise ValueError("群指令开关无效")
            changes["commands_enabled"] = patch["commands"]
        if "provider" in patch:
            key = patch["provider"]
            if key == "":
                changes["fallback_provider"] = ""
            else:
                _, models = _models(getattr(p, "context", None))
                if not isinstance(key, str) or key not in models:
                    raise ValueError("该文本模型已不可用，请刷新模型列表后重新选择")
                changes["fallback_provider"] = models[key][0]
        if "limit" in patch:
            limit = patch["limit"]
            if type(limit) is not int or not 0 <= limit <= 100000:
                raise ValueError("每日模型上限应为 0 至 100000 的整数")
            changes["model_daily"] = limit
        if "triggers" in patch:
            if any(not public_name(term) for term in trigger_terms(cfg)):
                raise ValueError("当前含未展示的预筛词，请在插件配置中处理")
            changes["semantic_triggers"] = _triggers(patch["triggers"])
        for key, field in GRANTS.items():
            if key not in patch:
                continue
            enabled = patch[key]
            if scope == "*" or type(enabled) is not bool:
                raise ValueError("请在具体群内单独修改授权")
            if group_allowed(cfg, scope, field) == enabled:
                continue
            original = cfg.get(field, [])
            if enabled:
                if group_scopes(cfg, field)[1]:
                    raise ValueError(f"请先在插件配置中修正 {field} 中的机器人和群号")
                check = dict(cfg, emergency_stop=False)
                if not resolve(check, *scope.split(":"), "mute").enabled:
                    raise ValueError("管理范围存在冲突或配置异常，请先核对管理机器人")
                changes[field] = [*original, scope]
            else:
                changes[field] = [s for s in original if s != scope]
        return {
            k: v
            for k, v in changes.items()
            if type(cfg.get(k)) is not type(v) or cfg.get(k) != v
        }

    def apply(self, body):
        p = self.plugin
        scope = body["scope"]
        if getattr(p, "worker", True) is None:
            return {"error": "插件已停用"}
        groups = group_scopes(p.config)[0]
        if scope != "*" and scope not in groups:
            return {"error": "群不在管理范围"}
        if body.get("confirmed") is not True:
            return {"error": "请确认运行设置的影响范围后再保存"}
        if body.get("revision") != _revision(p.config, scope):
            return {
                "error": "运行设置或群授权已变化，请重新打开运行设置后核对",
                "code": "settings_changed",
            }
        try:
            changes = self._changes(scope, body.get("patch"))
        except ValueError as exc:
            return {"error": str(exc)}
        if not changes:
            return {"error": "运行设置没有变化"}
        if not callable(getattr(p.config, "save_config", None)):
            return {"error": "当前环境无法保存，请在 AstrBot 插件配置中修改"}
        try:
            save_settings(p, changes)
        except Exception:
            return {
                "error": "保存失败，未应用更改。请检查配置文件权限，若已在外部修改请重载插件"
            }
        global_change = bool(changes.keys() & RUNTIME_FIELDS)
        affected = groups if global_change else [scope]
        if semantic := getattr(p, "semantic", None):
            for group in affected:
                semantic.invalidate(group)
        result = {"global_changed": global_change}
        try:
            for group in affected:
                bot, gid = map(int, group.split(":"))
                p.manager.record(
                    bot,
                    gid,
                    -1,
                    bot,
                    "runtime_settings",
                    0,
                    "fixed",
                    "update_runtime" if global_change else "update_access",
                    "pass",
                    "success",
                    None,
                )
        except sqlite3.Error:
            result["warning"] = "运行设置已保存，但操作审计暂时不可用"
        return result
