"""群聊入口只接受真实的首位机器人提及。"""

import re
from collections.abc import Mapping

from .operations import GROUP, MEMBER, OPTIONAL_REASON
from .rules import ACTIONS, commands
from .stats_periods import short_command


def segments(event, at_type, plain_type):
    raw = getattr(event.message_obj, "raw_message", None)
    chain = (
        raw.get("message")
        if isinstance(raw, Mapping)
        else getattr(raw, "message", None)
    )
    if isinstance(chain, list) and chain and isinstance(chain[0], Mapping):
        for part in chain:
            if not isinstance(part, Mapping) or not isinstance(
                part.get("data"), Mapping
            ):
                yield "invalid", ""
                return
            kind, data = part.get("type"), part["data"]
            yield kind, str(data.get({"at": "qq", "reply": "id"}.get(kind, "text"), ""))
        return
    for part in event.get_messages():
        if isinstance(part, at_type):
            yield "at", str(part.qq)
        elif type(part).__name__ == "Reply":
            yield "reply", str(part.id)
        elif isinstance(part, plain_type):
            yield "text", part.text
        else:
            yield "invalid", ""


def parse(parts, bot, config, *, manual=False):
    addressed = False
    target = None
    text = []
    for kind, value in parts:
        if not addressed:
            if kind == "text" and not value.strip():
                continue
            if kind != "at" or value != str(bot):
                return None
            addressed = True
        elif kind == "text":
            text.append(value)
        elif (
            kind == "at"
            and target is None
            and value != str(bot)
            and re.fullmatch(r"[1-9][0-9]{4,11}", value)
        ):
            target = value
            text.append(" \x00 ")
        else:
            return None
    words = "".join(text).split()
    if not addressed or not words or words[0].startswith("/"):
        return None
    if len(words) == 1 and not target and (args := short_command(words[0])):
        return args
    if (
        len(words) == 2
        and words[0] in ("同意", "通过", "违规", "正常")
        and re.fullmatch("[0-9a-f]{12}", words[1])
    ):
        return words
    if words in (["帮助"], ["状态"], ["取消选择"]) or words[0] in ("选", "选择"):
        return words
    try:
        action = commands(config).get(words[0])
    except ValueError:
        action = ACTIONS.get(words[0])
    if target:
        if words.count("\x00") != 1:
            return None
        index = words.index("\x00")
        if index == 2 and len(words) == 3 and action == "mute":
            words[1], words[2] = words[2], words[1]
        elif index != 1:
            return None
        words[1] = target
    if action:
        if not target and action in ("lock", "unlock") and len(words) > 1:
            return [words[0], " ".join(words[1:])]
        if action in OPTIONAL_REASON and len(words) >= 3 and (
            target or re.fullmatch(r"[1-9][0-9]{4,11}", words[1])
        ):
            return [*words[:2], " ".join(words[2:])]
        if not target and action in GROUP:
            return [words[0], " ".join(words[1:])]
        if not target and action in MEMBER and len(words) >= 3:
            return [words[0], " ".join(words[1:-1]), words[-1]]
        if not target and action in (
            "member",
            "release",
            "mute",
            "card",
            "grant_admin",
            "revoke_admin",
        ):
            end = -1 if action in ("mute", "card") else len(words)
            if end != -1 or len(words) >= 3:
                words = [words[0], " ".join(words[1:end]), *words[end:]]
        return words
    # 普通 @ 对话交回 AstrBot。未知动词仅在明确指定成员时进入可选语义判断。
    if (
        target
        and (manual or config.get("fallback_provider"))
        and len(words) in (2, 3)
        and re.fullmatch(r"[一-鿿A-Za-z]{1,24}", words[0])
    ):
        return words
    return None
