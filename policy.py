import json
import re
from dataclasses import dataclass

from .operations import OTHER, READ, RISK

SCOPE = re.compile(r"[1-9][0-9]{0,11}:[1-9][0-9]{0,11}")


def group_scopes(config, field="enabled_groups"):
    """保留可展示的群和错误行号，避免把配置原文发到面板。"""
    entries = config.get(field, [])
    if not isinstance(entries, list):
        return [], [0]
    groups, invalid = {}, []
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, str) or not SCOPE.fullmatch(entry):
            invalid.append(number)
        else:
            groups[entry] = None
    return list(groups), invalid


def config_list(config, field):
    """名单配置只接受列表，避免把文本子串、字典的键等误认为名单项。"""
    entries = config.get(field)
    return entries if isinstance(entries, list) else ()


def group_allowed(config, scope, field):
    """按完整的机器人和群号匹配。读取单群权限时无需展开或复制整份名单。"""
    return (
        isinstance(scope, str)
        and bool(SCOPE.fullmatch(scope))
        and scope in config_list(config, field)
    )


def model_authorized(config, scope):
    return group_allowed(config, scope, "semantic_groups")


def group_providers(config):
    """按完整机器人和群号取独立模型。重复或空值表示异常，禁止静默换用其他模型。"""
    entries = config.get("group_providers", [])
    if not isinstance(entries, list):
        return None
    result = {}
    for row in entries:
        if not isinstance(row, str):
            continue
        scope, _, value = row.partition("=")
        scope = scope.strip()
        if SCOPE.fullmatch(scope):
            result[scope] = None if scope in result else value.strip() or None
    return result


def model_provider(config, scope=None):
    if isinstance(scope, str) and SCOPE.fullmatch(scope):
        providers = group_providers(config)
        if providers is None:
            return ""
        if scope in providers:
            return providers[scope] or ""
    provider = config.get("fallback_provider")
    return provider.strip() if isinstance(provider, str) else ""


@dataclass(frozen=True)
class Policy:
    enabled: bool
    simulate: bool
    limit: int
    reason: str


def resolve(config, bot, gid, op):
    if config.get("emergency_stop", True) is not False:
        return Policy(False, True, 0, "emergency")
    try:
        return _resolve(config, bot, gid, op)
    except (ValueError, TypeError, RecursionError):
        return Policy(False, True, 0, "invalid")


def _resolve(config, bot, gid, op):
    entries, invalid = group_scopes(config)
    overrides = config.get("overrides", [])
    if invalid or not isinstance(overrides, list):
        raise ValueError
    owners = set()
    for entry in entries:
        account, group = entry.split(":")
        if group == str(gid):
            owners.add(account)
    if owners != {str(bot)}:
        return Policy(False, True, 0, "conflict" if len(owners) > 1 else "disabled")

    ceiling = config.get("max_seconds", 3600)
    if type(ceiling) is not int or not 1 <= ceiling <= 3600:
        raise ValueError
    scopes = {}
    for raw in overrides:
        row = json.loads(raw)
        if not isinstance(row, dict) or set(row) - {
            "bot",
            "group",
            "operation",
            "max_seconds",
            "dry_run",
        }:
            raise ValueError
        key = row.get("bot"), row.get("group"), row.get("operation")
        account, group, action = key
        if not isinstance(account, str) or not account.isdecimal():
            raise ValueError
        if group is not None and (not isinstance(group, str) or not group.isdecimal()):
            raise ValueError
        if action is not None and (
            not group
            or action
            not in {
                "mute",
                "release",
                "card",
                "member",
                "lock",
                "unlock",
                *RISK,
                *READ,
                *OTHER,
            }
        ):
            raise ValueError
        if key in scopes or type(row.get("dry_run", True)) is not bool:
            raise ValueError
        limit = row.get("max_seconds", ceiling)
        if type(limit) is not int or not 1 <= limit <= ceiling:
            raise ValueError
        scopes[key] = row

    effective = {"max_seconds": ceiling, "dry_run": False}
    for group, action in ((None, None), (str(gid), None), (str(gid), op)):
        effective.update(scopes.get((str(bot), group, action), {}))
    simulate = config.get("dry_run", True) is not False or effective["dry_run"]
    return Policy(True, simulate, effective["max_seconds"], "enabled")
