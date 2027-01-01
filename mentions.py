"""从原始消息段识别开头的真实 @机器人 或 AstrBot 已消费的文字唤醒词。"""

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


SEPARATORS = "，,：:、"


def _after_wake(line, prefix):
    """复核原始消息和唤醒词边界，不接受斜杠、手打 @ 或名字的局部匹配。"""
    if (
        not isinstance(prefix, str)
        or not prefix
        or prefix.startswith(("/", "@", "＠"))
        or not any(c.isalpha() for c in prefix)
        or not line.startswith(prefix)
    ):
        return ""
    tail = line[len(prefix) :]
    if tail and not any(c.isspace() or c in SEPARATORS for c in (prefix[-1], tail[0])):
        return ""
    return tail.lstrip()


def parse(parts, bot, config, *, manual=False, wake_prefix=""):
    mentioned = False
    target = None
    text = []
    for kind, value in parts:
        if kind == "text":
            if "\x00" in value:
                return None
            text.append(value)
        elif kind == "at" and value == str(bot):
            if mentioned or target or "".join(text).strip():
                return None
            mentioned = True
        elif (
            kind == "at" and target is None and re.fullmatch(r"[1-9][0-9]{4,11}", value)
        ):
            target = value
            text.append(" \x00 ")
        else:
            return None
    line = "".join(text).lstrip()
    if not mentioned:
        line = _after_wake(line, wake_prefix)
    if line and line[0] in SEPARATORS:
        line = line[1:]
    words = line.split()
    if not words or words[0].startswith("/"):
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
        if (
            action in OPTIONAL_REASON
            and len(words) >= 3
            and (target or re.fullmatch(r"[1-9][0-9]{4,11}", words[1]))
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
    # 文字唤醒只匹配已知指令。未知动词须同时真实提及机器人和成员才进入语义判断。
    if (
        mentioned
        and target
        and (manual or config.get("fallback_provider"))
        and len(words) in (2, 3)
        and re.fullmatch(r"[一-鿿A-Za-z]{1,24}", words[0])
    ):
        return words
    return None
