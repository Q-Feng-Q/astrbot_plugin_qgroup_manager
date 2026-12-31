"""同群精确匹配与短期待选。候选只在当前进程保存。"""

import re
import time
import unicodedata
from dataclasses import dataclass


def display(value):
    clean = "".join(c for c in value if unicodedata.category(c)[0] != "C")
    return clean.replace("[", "［").replace("]", "］")[:32] or "无"


async def members(api):
    rows = await api.request("get_group_member_list", no_cache=True)
    if isinstance(rows, dict):
        rows = rows.get("data")
    if not isinstance(rows, list):
        raise ValueError
    for row in rows:
        if int(row.get("group_id", api.group)) != api.group:
            raise ValueError
        uid = str(row["user_id"])
        if not re.fullmatch(r"[1-9][0-9]{4,11}", uid):
            raise ValueError
    return rows


async def matches(api, name):
    found = {}
    for row in await members(api):
        uid = str(row["user_id"])
        card = (row.get("card") or "").strip()
        nick = (row.get("nickname") or "").strip()
        if name in (card, nick):
            found[uid] = (card, nick)
    return found


async def optional_reason_matches(api, name, reason):
    """纯文本 @、带空格的名字和可选理由有歧义时，列出所有精确候选。"""
    full = f"{name} {reason}".strip()
    forms = {full}
    if full.startswith("@") and not full[1:].isdigit():
        forms.add(full[1:])
    found, reasons = {}, {}
    for row in await members(api):
        card = (row.get("card") or "").strip()
        nick = (row.get("nickname") or "").strip()
        choices = [
            text[len(label) :].strip()
            for label in (card, nick)
            if label
            for text in forms
            if text == label or text.startswith(label + " ")
        ]
        if choices:
            uid = str(row["user_id"])
            found[uid] = (card, nick)
            reasons[uid] = min(choices, key=len)
    return found, reasons


@dataclass
class Choice:
    args: tuple
    operation: str
    members: dict
    expires: float
    source: str
    simulate: bool

    def prompt(self):
        lines = [f"找到 {len(self.members)} 位同名成员，尚未执行。请选择目标："]
        for i, (uid, (card, nick)) in enumerate(self.members.items(), 1):
            lines.append(f"{i}. 群名片 {display(card)}｜昵称 {display(nick)}｜QQ {uid}")
        lines.append(
            "请在 2 分钟内 @机器人 选 1（换成对应序号），或 @机器人 取消选择。"
        )
        return "\n".join(lines)


class Choices:
    def __init__(self):
        self.items = {}

    def get(self, scope):
        now = time.monotonic()
        self.items = {k: v for k, v in self.items.items() if v.expires > now}
        return self.items.get(scope)

    def begin(self, scope, args, operation, members, source, simulate):
        if self.get(scope):
            return "已有待选择的操作，请先 @机器人 取消选择，再重新发送。"
        if len(members) > 10:
            return f"找到 {len(members)} 位同名成员，请直接 @目标群友或填写 QQ 号。"
        item = Choice(
            tuple(args), operation, members, time.monotonic() + 120, source, simulate
        )
        self.items[scope] = item
        return item.prompt()
