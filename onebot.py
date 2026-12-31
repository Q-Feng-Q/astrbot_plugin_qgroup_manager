"""OneBot v11 适配。禁止对写请求自动重试。"""

import asyncio
import re

from .delivery import tagged_params

RANK = {"owner": 3, "admin": 2, "member": 1}


def event_time(value):
    """只接受 OneBot 的秒级时间戳。缺失或异常时由调用方决定是否使用。"""
    raw = str(value)
    return int(raw) if re.fullmatch(r"[1-9][0-9]{8,10}", raw) else 0


class OneBot:
    def __init__(self, call, group, store=None, bot=None):
        self.call = call
        self.group = group
        self.store, self.bot = store, bot
        self._grants = {}

    async def request(self, action, **params):
        return await self.call_private(action, group_id=self.group, **params)

    async def call_private(self, action, **params):
        params = tagged_params(self.store, self.bot, self.group, action, params)
        result = await asyncio.wait_for(self.call(action, **params), timeout=10)
        if isinstance(result, dict) and (
            result.get("retcode", 0) != 0 or result.get("status", "ok") != "ok"
        ):
            raise ValueError("OneBot request failed")
        return result

    async def member(self, uid):
        info = await self.request("get_group_member_info", user_id=uid, no_cache=True)
        if isinstance(info, dict) and isinstance(info.get("data"), dict):
            info = info["data"]
        if str(info["user_id"]) != str(uid) or str(info["group_id"]) != str(self.group):
            raise ValueError("Member mismatch")
        return info, RANK[info["role"]]

    async def rank(self, uid):
        return (await self.member(uid))[1]

    async def management_rank(self, uid):
        """只用于操作者。机器人、目标和群主身份始终检查 QQ 原始角色。"""
        member, rank = await self.member(uid)
        ledger = getattr(self.store, "admins", None)
        if rank == 1 and ledger and self.bot and uid != self.bot:
            rev = ledger.grant(f"{self.bot}:{self.group}", uid, member)
            if rev and self._grants.setdefault(uid, rev) == rev:
                return 2
        return rank

    def grants_current(self):
        """网络请求期间被撤销再重新授予的角色也不允许继续执行旧操作。"""
        return all(
            self.store.admins.grant(f"{self.bot}:{self.group}", uid) == rev
            for uid, rev in self._grants.items()
        )

    def delegated_admin(self, uid):
        return uid in self._grants

    async def permitted(self, actor, bot, target, superuser, query=False):
        sender = await self.management_rank(actor)
        if not superuser and sender < 2:
            return False
        if query:
            return True
        return (
            await self.rank(target)
            < min(4 if superuser else sender, await self.rank(bot))
            and self.grants_current()
        )

    async def change(self, op, target, seconds, card):
        if op in ("mute", "release"):
            return await self.request("set_group_ban", user_id=target, duration=seconds)
        if op == "card":
            return await self.request("set_group_card", user_id=target, card=card)
        if op in ("lock", "unlock"):
            return await self.request("set_group_whole_ban", enable=op == "lock")
        raise ValueError("Unknown operation")
