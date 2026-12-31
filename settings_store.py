"""插件配置的受限写入。沿用 AstrBot 配置对象，以便所有处理器立即读到新值。"""

import json
import re
import time
from pathlib import Path

from .operations import RISK
from .policy import SCOPE, config_list, group_scopes

SCOPE_TABLES = {
    "enabled_groups": "scope_history",
    "semantic_groups": "model_scope_history",
    "auto_groups": "auto_scope_history",
    "message_groups": "message_scope_history",
    "whole_ban_groups": "whole_ban_scope_history",
}
RUNTIME_FIELDS = {
    "emergency_stop",
    "dry_run",
    "commands_enabled",
    "fallback_provider",
    "model_daily",
    "semantic_triggers",
}
GROUP_MODEL_FIELD = "group_providers"
RISK_FIELD = "risk_permissions"


def public_name(value):
    """仅展示模型目录中可读的短名称，不暴露连接串、凭据及其片段。"""
    if (
        not isinstance(value, str)
        or len(value) > 160
        or re.search(
            r"(?i)://|bearer|password|secret|token|api[ _-]?key|\bsk[-_]|[a-z0-9]{32,}|[\x00-\x1f?=@&\\]",
            value,
        )
    ):
        return ""
    return value.strip()


def _backup(plugin, changes):
    config = plugin.config
    snapshots = []
    for field, table in SCOPE_TABLES.items():
        if field in changes:
            snapshots.append((table, group_scopes(config, field)[0]))
    if RISK_FIELD in changes:
        entries = []
        for row in config_list(config, RISK_FIELD):
            if isinstance(row, str):
                scope, _, op = row.rpartition(":")
                if SCOPE.fullmatch(scope) and op in RISK:
                    entries.append(row)
        snapshots.append(("risk_scope_history", entries))
    if GROUP_MODEL_FIELD in changes:
        before = []
        for row in config.get(GROUP_MODEL_FIELD, []):
            if isinstance(row, str):
                scope, _, provider = row.partition("=")
                if SCOPE.fullmatch(scope.strip()) and public_name(provider):
                    before.append(scope.strip() + "=" + public_name(provider))
        snapshots.append(("group_provider_history", before))
    runtime = {}
    for key in RUNTIME_FIELDS.intersection(changes):
        value = config.get(key)
        if key == "fallback_provider":
            runtime[key] = public_name(value)
        elif key == "semantic_triggers":
            runtime[key] = (
                [public_name(x) for x in value] if isinstance(value, list) else []
            )
        else:
            runtime[key] = value if type(value) in (int, bool) else None
    if runtime:
        snapshots.append(("runtime_history", runtime))
    with plugin.store.db() as db:
        for table, snapshot in snapshots:
            db.execute(f"CREATE TABLE IF NOT EXISTS {table}(t INTEGER, scopes TEXT)")
            db.execute(
                f"INSERT INTO {table} VALUES(?,?)",
                (int(time.time()), json.dumps(snapshot, ensure_ascii=False)),
            )
            db.execute(
                f"""DELETE FROM {table} WHERE rowid NOT IN
                (SELECT rowid FROM {table} ORDER BY rowid DESC LIMIT 20)"""
            )


def save_settings(plugin, changes):
    """备份后一次保存，不替换原有配置对象。检查、更新、回读间均不让出事件循环。"""
    if not changes or changes.keys() - SCOPE_TABLES.keys() - RUNTIME_FIELDS - {
        GROUP_MODEL_FIELD,
        RISK_FIELD,
    }:
        raise ValueError("设置字段无效")
    config = plugin.config
    save = getattr(config, "save_config", None)
    if not callable(save):
        raise TypeError("缺少 AstrBot 配置保存接口")
    path = getattr(config, "config_path", None)
    original = dict(config)
    if path and json.loads(Path(path).read_text("utf-8-sig")) != original:
        raise ValueError("磁盘配置已变化")
    _backup(plugin, changes)
    try:
        config.update(changes)
        if save() is False:
            raise OSError("配置保存失败")
        if path:
            written = json.loads(Path(path).read_text("utf-8-sig"))
            if any(
                k not in written or written[k] != value for k, value in changes.items()
            ):
                raise OSError("写入后的设置与预期不一致")
    except Exception:
        for key in changes:
            if key in original:
                config[key] = original[key]
            else:
                config.pop(key, None)
        raise
