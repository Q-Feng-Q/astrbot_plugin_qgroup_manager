"""只处理管理指令。名单不能授予 QQ 权限。"""

import asyncio
import re

from .activities import WORDS as ACTIVITY_WORDS
from .group_admins import WORDS as ADMIN_WORDS
from .operations import WORDS
from .stats_periods import STAT_COMMANDS, STAT_SWITCHES

ACTIONS = {
    **WORDS,
    **ACTIVITY_WORDS,
    **ADMIN_WORDS,
    **dict.fromkeys(STAT_COMMANDS, "stats"),
    **dict.fromkeys(STAT_SWITCHES, "stats_switch"),
    "发言榜": "stats",
    "我的统计": "stats",
    "通过入群": "join",
    "拒绝入群": "join",
    "忽略入群": "join",
    "违规记录": "violations",
    "纠正误判": "correction",
    "查成员": "member",
    "改名片": "card",
    "全群禁言": "lock",
    "解除全群禁言": "unlock",
    "恢复踢人": "resume_kick",
    "解禁踢人": "resume_kick",
    "解除踢人限制": "resume_kick",
    "踢人状态": "kick_status",
    "批准": "approve",
    "拒绝": "reject",
    "忽略": "ignore",
    "禁言": "mute",
    "禁言成员": "mute",
    "解禁": "release",
    "解除禁言": "release",
}


def actor_rule(config, bot, group, actor):
    scope = f"{bot}:{group}:"
    for field, deny in (("actor_deny", True), ("actor_allow", False)):
        rows = config.get(field, [])
        if not isinstance(rows, list):
            return "invalid_list"
        local = set()
        for row in rows:
            if not isinstance(row, str) or not re.fullmatch(
                r"[1-9][0-9]*:[1-9][0-9]*:[1-9][0-9]*", row
            ):
                return "invalid_list"
            if row.startswith(scope):
                local.add(row[len(scope) :])
        if deny and str(actor) in local:
            return "blacklist"
        if not deny and local and str(actor) not in local:
            return "outside_allowlist"
    return None


def action_denied(config, bot, group, actor, *operations):
    rows = config.get("action_deny", [])
    return not isinstance(rows, list) or any(
        f"{bot}:{group}:{actor}:{op}" in rows for op in operations
    )


def commands(config):
    table = ACTIONS.copy()
    for field, action in (("mute_aliases", "mute"), ("release_aliases", "release")):
        aliases = config.get(field, [])
        if not isinstance(aliases, list):
            raise ValueError
        for word in aliases:
            if (
                not isinstance(word, str)
                or not re.fullmatch(r"[\u4e00-\u9fffA-Za-z]{1,24}", word)
                or word in ("状态", "帮助", "选", "选择", "取消选择")
                or table.setdefault(word, action) != action
            ):
                raise ValueError
    return table


async def classify(model, provider, word):
    # 仅传动词，不提供身份、目标、聊天上下文或工具。
    try:
        answer = await asyncio.wait_for(model(provider, word), timeout=6)
        label = answer.strip()
    except Exception:
        return "failed"
    return (
        label
        if label in ("mute", "release", "ignore", "failed", "limited", "invalid")
        else "invalid"
    )
