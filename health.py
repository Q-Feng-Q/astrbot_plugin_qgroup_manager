"""只读检查 AstrBot 的消息路由。只返回枚举状态，不返回配置内容与会话名单。"""

from collections.abc import Mapping

PLUGIN_NAME = "astrbot_plugin_qgroup_manager"


def _plugin_access(config):
    allowed = config.get("plugin_set", ["*"])
    disabled = config.get("disabled_plugins", [])
    if not isinstance(allowed, list) or not isinstance(disabled, list):
        return "unknown"
    if PLUGIN_NAME in disabled:
        return "disabled"
    # AstrBot 4.30.5 仅对单独的 ["*"] 直接开放所有插件。
    # 配有禁用名单时，框架先按 * 和禁用名单展开为明确的插件列表。
    if allowed == ["*"] or PLUGIN_NAME in allowed or (disabled and "*" in allowed):
        return "allowed"
    return "excluded"


def _whitelist(settings, origin, group_id):
    enabled = settings.get("enable_id_white_list", True)
    if enabled is False:
        return "off"
    entries = settings.get("id_whitelist", [])
    if enabled is not True or not isinstance(entries, list):
        return "unknown"
    if any(type(x) not in (str, int) for x in entries):
        return "unknown"
    allowed = {str(x).strip() for x in entries if str(x).strip()}
    if not allowed:
        return "off"
    if origin in allowed or group_id in allowed:
        return "included"
    return (
        "admin_only"
        if settings.get("wl_ignore_admin_on_group") is True
        else "restricted"
    )


def routing_status(context, platform_id, group_id):
    """按实际适配器 ID 查询群的生效配置，保留分成员会话的不确定性。"""
    unknown = dict(plugin="unknown", whitelist="unknown", isolated=False)
    getter = getattr(context, "get_config", None)
    if (
        not isinstance(platform_id, str)
        or not platform_id
        or ":" in platform_id
        or not callable(getter)
    ):
        return unknown
    origin = f"{platform_id}:GroupMessage:{group_id}"
    try:
        cfg = getter(umo=origin)
        if not isinstance(cfg, Mapping):
            return unknown
        settings = cfg.get("platform_settings", {})
        if not isinstance(settings, Mapping):
            return unknown
        if settings.get("unique_session"):
            # 框架会改用 发送人_群号 重新选择配置，不能由群号推断所有成员。
            return dict(plugin="per_sender", whitelist="per_sender", isolated=True)
        return dict(
            plugin=_plugin_access(cfg),
            whitelist=_whitelist(settings, origin, str(group_id)),
            isolated=False,
        )
    except Exception:
        # 配置不可用时不要输出原始异常，其中可能带有用户配置。
        return unknown
