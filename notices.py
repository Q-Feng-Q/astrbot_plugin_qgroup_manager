"""只向来源群发送已确认的事件，审核依据单独走审核路由。"""

import asyncio
import logging
import re
import time

from .fixed import TEMPLATES
from .operations import safe
from .policy import group_allowed, resolve

log = logging.getLogger(__name__)

# 模板为空时也视为关闭。兼容旧版本中只有 welcome / farewell 文案的配置。
PRESETS = {
    "welcome": "🎉 欢迎 {提及} 加入本群！\n请先阅读群公告，祝你交流愉快。",
    "farewell": "{昵称}（{qq}）已离开本群。",
    "newcomer_notice": "新成员需等待 {禁言时长}才能发言。",
    "warning_notice": "⚠️ {提及} 因{违规原因}收到提醒，请留意群规。\n近一分钟已记录 {违规次数} 次。{处罚提示}",
    "penalty_notice": "🚫 {提及} 因{违规原因}，{处理结果}。",
}
COMMON = ["提及", "昵称", "qq", "群号", "群规"]
VARIABLES = {
    "welcome": COMMON,
    "farewell": ["昵称", "qq", "群号"],
    "newcomer_notice": [*COMMON, "禁言时长"],
    "warning_notice": [*COMMON, "违规原因", "违规次数", "违规积分", "处罚提示"],
    "penalty_notice": [
        *COMMON,
        "违规原因",
        "违规次数",
        "违规积分",
        "禁言时长",
        "处理结果",
    ],
}
DEFAULTS = {
    **{key: "" for key in PRESETS},
    **{key + "_enabled": True for key in PRESETS},
    "notice_cooldown": 30,
    "join_result_notice": False,
    "group_rules": "",
}
TOKEN = re.compile(r"\{([^{}\r\n]+)\}")
REASONS = {
    "builtin": "发布广告或引流信息",
    "word": "使用群内限制词",
    "night": "在宵禁时段发言",
    "flood": "短时间内连续刷屏",
    "repeated": "连续发送重复消息",
    "human": "违反群规",
    "llm": "违反群消息规则",
    "default": "不符合群消息规则",
}


def active(cfg, key):
    return cfg[key + "_enabled"] and bool(cfg[key].strip())


def reason_text(reason, cfg):
    if reason.startswith("rule:"):
        row = cfg["fixed_rules"][int(reason.split(":")[1]) - 1]
        if row["mode"] == "template":
            return "消息涉及" + TEMPLATES[row["value"]][0]
        return "触发本群内容限制"
    return REASONS.get(reason, "违反群规")


def duration_text(seconds):
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return "".join(
        f"{n} {unit}"
        for n, unit in ((hours, "小时"), (minutes, "分钟"), (seconds, "秒"))
        if n
    )


def render(cfg, keys, uid, gid, nickname, values):
    """只解析管理员模板。昵称和动态字段始终作为纯文本，最多提及一次。"""
    fields = {"qq": str(uid), "群号": str(gid), "昵称": nickname, **values}
    segments = []
    mentioned = False
    rules_shown = False

    def text(value):
        if value:
            segments.append({"type": "text", "data": {"text": value}})

    for index, key in enumerate(keys):
        if index:
            text("\n")
        template = cfg[key].strip()
        start = 0
        for match in TOKEN.finditer(template):
            token = match[1]
            if token not in VARIABLES[key]:
                continue
            text(template[start : match.start()])
            start = match.end()
            if token == "提及" and not mentioned:
                segments.append({"type": "at", "data": {"qq": str(uid)}})
                mentioned = True
            elif token == "群规":
                if not rules_shown:
                    text(cfg["group_rules"].strip() or "请查看本群公告。")
                    rules_shown = True
            else:
                text(nickname if token == "提及" else fields[token])
        text(template[start:])
    return segments


class Notices:
    def __init__(self, store):
        self.store = store
        self.recent = {}
        self.closed = False

    def claim(self, key, ttl):
        now = time.monotonic()
        if self.recent.get(key, 0) > now:
            return False
        if len(self.recent) >= 4096:
            self.recent = {k: v for k, v in self.recent.items() if v > now}
            if len(self.recent) >= 4096:
                self.recent.pop(next(iter(self.recent)))
        self.recent[key] = now + ttl
        return True

    async def send(
        self,
        api,
        config,
        bot,
        uid,
        cfg,
        keys,
        *,
        member=None,
        reason="",
        count=0,
        points=0,
        seconds=0,
        recalled=False,
    ):
        keys = [k for k in keys if active(cfg, k)]
        if not keys or self.closed:
            return
        scope = f"{bot}:{api.group}"
        kind = keys[0]
        op = kind if kind in ("welcome", "farewell") else "mute"

        def allowed():
            state = resolve(config, bot, api.group, op)
            return (
                not self.closed
                and state.enabled
                and not state.simulate
                and group_allowed(config, scope, "auto_groups")
                and self.store.unchanged(scope, cfg)
            )

        try:
            if not allowed():
                return
            if member is None and (
                any("{昵称}" in cfg[k] for k in keys)
                or sum(cfg[k].count("{提及}") for k in keys) > 1
            ):
                try:
                    if kind == "farewell":
                        info = await asyncio.wait_for(
                            api.call_private(
                                "get_stranger_info", user_id=uid, no_cache=True
                            ),
                            3,
                        )
                        if str(info["user_id"]) == str(uid):
                            member = info
                    else:
                        member, _ = await asyncio.wait_for(api.member(uid), 3)
                except Exception:
                    member = None
            member = member or {}
            nickname = safe(
                member.get("card") or member.get("nickname") or "", 32
            ).strip() or str(uid)
            duration = duration_text(seconds)
            result = "已撤回消息" if recalled else ""
            if seconds:
                result += ("并" if recalled else "已") + "禁言 " + duration
            if kind == "penalty_notice" and (
                (not seconds and ("{处理结果}" not in cfg[kind] or "禁言" in cfg[kind]))
                or (not recalled and "撤回" in cfg[kind])
            ):
                # 部分成功时不能把未经确认的操作写入群消息，也不能自行加上 @。
                target = "{提及}" if "{提及}" in cfg[kind] else "{昵称}"
                cfg_for_text = dict(
                    cfg, penalty_notice=target + " 因{违规原因}，{处理结果}。"
                )
            else:
                cfg_for_text = cfg
            values = {
                "违规原因": reason_text(reason, cfg),
                "违规次数": str(count),
                "违规积分": str(points) if cfg["points_enabled"] else "未开启",
                "禁言时长": duration,
                "处理结果": result,
                "处罚提示": (
                    f"近 {cfg['points_hours']} 小时累计 {points} 分。"
                    if cfg["points_enabled"]
                    else f"一分钟内累计 {cfg['repeat']} 次将按群规处理。"
                    if cfg["punish"] and cfg["repeat"] > 1
                    else ""
                ),
            }
            segments = render(cfg_for_text, keys, uid, api.group, nickname, values)
            if not allowed():
                return
            if any(s["type"] == "at" for s in segments):
                await api.request("send_group_msg", message=segments)
            else:
                message = "".join(s["data"]["text"] for s in segments).strip()
                if message:
                    await api.request(
                        "send_group_msg", message=message, auto_escape=True
                    )
        except Exception as exc:
            # 通知投递失败不重试已执行的处罚，也不将原始消息写入日志。
            log.warning("群内通知未确认 %s %s", kind, type(exc).__name__)
