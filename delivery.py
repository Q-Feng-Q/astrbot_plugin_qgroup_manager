"""按机器人和群选择审核会话，统一标记插件实际发出的消息。"""

import re
from collections.abc import Mapping

PLUGIN_LABEL = "【Q群管理工具】"
TOOL_KEY = "astrbot_plugin_qgroup_manager.read_origin"
MESSAGE_FIELDS = {
    "send_group_msg": "message",
    "send_private_msg": "message",
    "_send_group_notice": "content",
}


def same_rules(current, previous):
    """调试仅改变发送时的标识，保留正在复核的任务和处罚检查。"""
    return current == previous or (
        isinstance(previous, dict)
        and current | {"debug_mode": False} == previous | {"debug_mode": False}
    )


MESSAGE_FIELDS_TO_CHECK = {
    "群消息匹配条件": (
        "words",
        "builtin",
        "exempt",
        "message_model",
        "llm_rules",
        "llm_all",
    ),
    "刷屏与时段规则": (
        "flood",
        "window",
        "night",
        "duplicate_limit",
        "behavior_action",
    ),
    "群消息审核策略": (
        "message_human",
        "message_default",
        "quota_policy",
        "sensitive_policy",
        "failure_policy",
    ),
    "禁言或撤回设置": (
        "punish",
        "seconds",
        "repeat",
        "escalate",
        "recall",
        "fuse_limit",
        "fuse_minutes",
    ),
    "违规积分规则": (
        "points_enabled",
        "points_hours",
        "points_content",
        "points_behavior",
        "points_review",
        "points_mute",
    ),
}


def message_sections(cfg):
    """与审核相关的配置按用途分组，供运行时核对和重载恢复共用。"""
    for label, keys in MESSAGE_FIELDS_TO_CHECK.items():
        yield label, [cfg.get(k) for k in keys]
    yield (
        "群消息固定规则",
        [
            row
            for row in cfg.get("fixed_rules", [])
            if row["scene"] == "message" and row["enabled"]
        ],
    )


def message_change(current, previous):
    """只比较消息判断和执行所依赖的设置，群统计、欢迎语等不应阻断审核。"""
    old = dict(message_sections(previous))
    for label, section in message_sections(current):
        if old[label] != section:
            return label
    return ""


def review_mode(cfg):
    """兼容旧版指定群和只私聊的配置。新群默认在本群审核。"""
    mode = cfg.get("review_mode", "auto")
    if mode != "auto":
        return mode
    if cfg.get("review_group"):
        return "custom"
    return "none" if cfg.get("review_users") else "current"


def has_review(cfg):
    return bool(review_mode(cfg) != "none" or cfg.get("review_users"))


def destinations(cfg, bot, gid):
    targets = {int(value) for value in cfg.get("review_users", []) if int(value) != bot}
    mode = review_mode(cfg)
    if mode == "current":
        targets.add(-gid)
    elif mode == "custom" and cfg.get("review_group"):
        targets.add(-int(cfg["review_group"]))
    return targets


def source_admin(context, platform_id, gid, uid):
    """跨会话审核和私聊投递只认来源群的 AstrBot 管理员配置。"""
    if not isinstance(platform_id, str) or not platform_id or ":" in platform_id:
        return False
    if type(uid) is not int or uid <= 0 or type(gid) is not int or gid <= 0:
        return False
    try:
        origin = f"{platform_id}:GroupMessage:"
        cfg = context.get_config(umo=origin + str(gid))
        if not isinstance(cfg, Mapping):
            return False
        settings = cfg.get("platform_settings", {})
        if not isinstance(settings, Mapping):
            return False
        if settings.get("unique_session"):
            # 与 AstrBot 的 aiocqhttp 分成员会话规则一致。
            cfg = context.get_config(umo=f"{origin}{uid}_{gid}")
            if not isinstance(cfg, Mapping):
                return False
        admins = cfg.get("admins_id")
        return isinstance(admins, list) and str(uid) in admins
    except Exception:
        # 无法确认平台或来源群配置时，仍可独立检查 QQ 群身份。
        return False


def debugging(store, bot, *groups):
    if store is None or not bot:
        return False
    for gid in dict.fromkeys(groups):
        if (
            gid
            and str(gid).isdigit()
            and store.current(f"{bot}:{gid}")[1].get("debug_mode") is True
        ):
            return True
    return False


def tag_text(value):
    return value if value.startswith(PLUGIN_LABEL) else f"{PLUGIN_LABEL} {value}"


def quote_message(message, mid):
    """仅引用 OneBot 事件的原消息号，不把发言正文、卡片或回执号拼进引用段。"""
    if not re.fullmatch(r"-?[1-9][0-9]{0,19}", str(mid)):
        return message
    if isinstance(message, str):
        message = [{"type": "text", "data": {"text": message}}]
    return [{"type": "reply", "data": {"id": str(mid)}}, *message]


def tag_message(message):
    if isinstance(message, str):
        return tag_text(message)
    if isinstance(message, list):
        # 引用始终是首段，调试标识放在它之后的正文里。
        start = 1 if message and message[0].get("type") == "reply" else 0
        if len(message) > start and message[start].get("type") == "text":
            first = message[start]
            data = first.get("data", {})
            return [
                *message[:start],
                dict(first, data=dict(data, text=tag_text(data.get("text", "")))),
                *message[start + 1 :],
            ]
        return [
            *message[:start],
            {"type": "text", "data": {"text": PLUGIN_LABEL + " "}},
            *message[start:],
        ]
    return message


def tagged_params(store, bot, source, action, params):
    field = MESSAGE_FIELDS.get(action)
    if (
        field
        and field in params
        and debugging(store, bot, source, params.get("group_id"))
    ):
        return {**params, field: tag_message(params[field])}
    return params


def tag_result(result):
    """保留原始图片、文件和提及对象。文字合入第一段，避免独立发送两条消息。"""
    from astrbot.api.message_components import Plain

    if result is None or not result.chain:
        return result
    if isinstance(result.chain[0], Plain):
        result.chain[0].text = tag_text(result.chain[0].text)
    else:
        result.chain.insert(0, Plain(PLUGIN_LABEL + " "))
    return result
