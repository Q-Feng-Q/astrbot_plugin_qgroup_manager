from .names import matches

"""引用消息及私聊入口。群内消息编号必须由平台回查。"""

import asyncio
import json
import re
import secrets
import time

from . import review_texts
from .onebot import OneBot
from .operations import safe
from .policy import config_list, group_allowed, resolve
from .resources import asset
from .review_queue import fingerprint, unavailable
from .rules import action_denied, actor_rule

QUOTED = {
    "撤回": "delete_msg",
    "设精华": "set_essence_msg",
    "取消精华": "delete_essence_msg",
}


def quoted(parts, bot):
    if (
        not parts
        or parts[0][0] != "reply"
        or not re.fullmatch("-?[0-9]{1,20}", parts[0][1])
    ):
        return None
    rest = [(k, v) for k, v in parts[1:] if k != "text" or v.strip()]
    if len(rest) != 2 or rest[0] != ("at", str(bot)) or rest[1][0] != "text":
        return None
    action = QUOTED.get(rest[1][1].strip())
    return (action, int(parts[0][1])) if action else None


async def moderate(manager, api, config, bot, actor, admin, request, op, mid):
    gid = api.group
    scope = f"{bot}:{gid}"
    state = resolve(config, bot, gid, op)

    def allowed():
        return (
            state.enabled
            and state == resolve(config, bot, gid, op)
            and group_allowed(config, scope, "message_groups")
            and api.grants_current()
            and not action_denied(config, bot, gid, actor, op)
            and not actor_rule(config, bot, gid, actor)
        )

    if not allowed():
        return "本群未授权消息管理"
    role = await api.management_rank(actor)
    if role < 2 and not admin:
        return "需要群管理权限"
    data = await api.call_private("get_msg", message_id=mid)
    if (
        int(data["group_id"]) != gid
        or data.get("message_type", "group") != "group"
        or int(data["message_id"]) != mid
    ):
        return "无法核实原消息所在群"
    uid = int(data["sender"]["user_id"])
    robot = await api.rank(bot)
    if robot < 2:
        return "机器人需要管理权限"
    if op == "delete_msg" and uid != bot:
        rank = await api.rank(uid)
        if robot <= rank or (actor != uid and not admin and role <= rank):
            return "不可撤回该成员的消息"
    if not allowed():
        return "配置已变化"
    return await manager.invoke(
        api, bot, actor, uid, request, op, dict(message_id=mid), state.simulate
    )


class Private:
    def __init__(self, manager, config):
        self.manager = manager
        self.config = config
        self.pending = {}
        self.friends = {}
        self.seen_friends = {}
        self.policies = {}
        self.queue = getattr(getattr(manager, "router", None), "queue", None)
        if self.queue:
            for key, bot, gid, _, uid, expires, data in self.queue.restore(
                friends=True
            ):
                if (
                    gid
                    or str(bot) not in config_list(config, "private_bots")
                    or data.get("policy") != self.friend_policy()
                ):
                    self.queue.discard(key, "stale")
                elif data.get("flag"):
                    self.friends[key] = (expires, bot, uid, data["flag"])
                    self.policies[key] = data["policy"]

    def friend_policy(self):
        return fingerprint(
            {k: v for k, v in self.config.items() if k.startswith("friend_")}
        )

    def clean(self):
        now = time.time()
        for table in (self.pending, self.friends):
            for k, v in list(table.items()):
                if v[0] < now:
                    del table[k]
                    if table is self.friends:
                        self.policies.pop(k, None)

    def enabled(self, bot):
        return self.config.get("emergency_stop", True) is False and str(
            bot
        ) in config_list(self.config, "private_bots")

    def friend(self, bot, uid, flag):
        self.clean()
        if (
            flag
            and self.enabled(bot)
            and not any(v[1:] == (bot, uid, flag) for v in self.friends.values())
        ):
            key, expires = secrets.token_hex(6), int(time.time()) + 900
            policy = self.friend_policy()
            if self.queue:
                self.queue.add(
                    key, bot, 0, "friend", uid, expires, dict(flag=flag, policy=policy)
                )
            self.friends[key] = (expires, bot, uid, flag)
            self.policies[key] = policy

    async def receive_friend(self, call, bot, uid, flag, text, semantic):
        from copy import deepcopy

        from .community import ISSUES
        from .semantics import hard_content

        if not self.enabled(bot) or not flag or uid == bot:
            return
        if self.queue and not self.queue.first_request("friend", bot, flag, 900):
            return
        if str(bot) not in config_list(self.config, "friend_bots"):
            self.friend(bot, uid, flag)
            return
        now = time.time()
        self.seen_friends = {k: t for k, t in self.seen_friends.items() if t > now}
        if (bot, flag) in self.seen_friends:
            return
        self.seen_friends[bot, flag] = now + 900

        def snapshot():
            return deepcopy(
                {k: v for k, v in self.config.items() if k.startswith("friend_")}
            )

        cfg = snapshot()

        def current():
            return (
                self.enabled(bot)
                and self.config.get("dry_run", True) is False
                and snapshot() == cfg
            )

        if not current():
            return
        rules = cfg.get("friend_llm_rules", [])
        if len(rules) > 12 or any(
            not re.fullmatch(r"(允许|拒绝)[：:]\s*\S.{0,76}", w) for w in rules
        ):
            return
        verdict = hard_content(
            {
                "friend_allow": cfg.get("friend_allow", []),
                "friend_deny": cfg.get("friend_deny", []),
            },
            "friend",
            text,
        )
        if not verdict and rules:
            verdict = await semantic.ask(f"{bot}:friend", uid, "friend", text, rules)
        if verdict == "stale" or not current():
            return
        if verdict not in ("allow", "deny"):
            if cfg.get("friend_human", True):
                self.friend(bot, uid, flag)
                key = next(
                    k for k, v in self.friends.items() if v[1:] == (bot, uid, flag)
                )
                templates = review_texts.active(
                    getattr(getattr(self.manager, "router", None), "store", None)
                )
                body = dict(QQ=str(uid), 申请内容=review_texts.snippet(text, 120))
                for dest in dict.fromkeys(cfg.get("friend_reviewers", [])[:20]):
                    if (
                        not current()
                        or not re.fullmatch("[1-9][0-9]{4,11}", str(dest))
                        or int(dest) in (uid, bot)
                    ):
                        continue
                    try:
                        await OneBot(call, 0).call_private(
                            "send_private_msg",
                            user_id=int(dest),
                            auto_escape=True,
                            message=review_texts.render(
                                "friend", templates, 0, int(dest), key, body, bot=bot
                            ),
                        )
                    except Exception:
                        self.manager.record(
                            bot,
                            0,
                            0,
                            int(dest),
                            "friend",
                            0,
                            "human",
                            "notify",
                            "ignore",
                            "failed",
                            None,
                        )
                return
            verdict = (
                "ignore" if verdict in ISSUES else cfg.get("friend_default", "ignore")
            )
        if verdict in ("allow", "deny"):
            await self.manager.invoke(
                OneBot(call, 0),
                bot,
                0,
                uid,
                "friend-" + secrets.token_hex(8),
                "set_friend_add_request",
                dict(flag=flag, approve=verdict == "allow", remark=""),
                False,
            )

    async def handle(self, call, bot, actor, request, text):
        self.clean()
        if not self.enabled(bot):
            return "私聊管理未启用"
        words = text.split(maxsplit=2)
        if not words:
            return
        cmd = words[0]
        api = OneBot(call, 0)
        if cmd == "好友申请":
            return (
                "\n".join(
                    f"{k} · QQ {v[2]}" for k, v in self.friends.items() if v[1] == bot
                )
                or "暂无待处理申请"
            )
        if cmd in ("同意好友", "拒绝好友") and len(words) >= 2:
            entry = self.friends.get(words[1])
            if not entry or entry[1] != bot:
                row = self.queue.get(words[1], bot, 0, "friend") if self.queue else None
                return unavailable(row[0]) if row else "申请已失效"
            if entry[2] == actor:
                return "不能审核自己的好友申请。"
            if self.policies.get(words[1]) != self.friend_policy():
                if self.queue:
                    self.queue.discard(words[1], "stale")
                self.friends.pop(words[1])
                self.policies.pop(words[1], None)
                return unavailable("stale")
            if self.config.get("dry_run", True) is not False:
                return "模拟审批，未处理"
            if not request or str(request) == "0":
                return "消息编号缺失，请重新发送审核指令。"
            if self.queue and not self.queue.claim(words[1], bot, 0, "friend"):
                row = self.queue.get(words[1], bot, 0, "friend")
                return unavailable(row[0] if row else None)
            self.friends.pop(words[1])
            self.policies.pop(words[1], None)
            status = await self.manager.invoke_status(
                api,
                bot,
                actor,
                entry[2],
                request,
                "set_friend_add_request",
                dict(
                    flag=entry[3],
                    approve=cmd == "同意好友",
                    remark=safe(words[2], 30) if len(words) > 2 else "",
                ),
                False,
            )
            if self.queue:
                self.queue.complete(
                    words[1], "done" if status == "success" else "unknown"
                )
            return {"success": "已执行", "duplicate": "该请求已处理"}.get(
                status, "结果未知，请在 QQ 核实"
            )
        if cmd == "输入提示":
            if self.config.get("dry_run", True) is not False:
                return "模拟输入提示"
            try:
                await api.call_private("set_input_status", user_id=actor, event_type=1)
                await asyncio.sleep(2)
            finally:
                await api.call_private("set_input_status", user_id=actor, event_type=2)
            return "已结束输入提示"
        if cmd == "连接状态":
            info = await api.call_private("get_status")
            return "QQ 连接在线" if info.get("online") else "未确认在线"
        if cmd == "机器人资料":
            info = await api.call_private("get_login_info")
            return f"{bot} · {safe(info['nickname'])}"
        if cmd == "取消指挥":
            self.pending.pop((bot, actor), None)
            return "已取消"
        if cmd == "确认指挥" and len(words) == 2:
            item = self.pending.get((bot, actor))
            if not item or words[1] != item[1]:
                return "编号错误或已过期"
            _, _, gid, uid, op, params = item
            self.pending.pop((bot, actor))
            api = OneBot(
                call,
                gid,
                getattr(getattr(self.manager, "router", None), "store", None),
                bot,
            )
            if gid:
                state = resolve(self.config, bot, gid, op)
                if (
                    not state.enabled
                    or state.simulate
                    or actor_rule(self.config, bot, gid, actor)
                ):
                    return "目标群未允许执行"
                if uid:
                    await api.rank(uid)
                if state != resolve(self.config, bot, gid, op) or actor_rule(
                    self.config, bot, gid, actor
                ):
                    return "目标群设置已变化"
            if not self.enabled(bot):
                return "私聊管理已停用"
            if op == "persona":
                if params["binding"] not in config_list(
                    self.config, "profile_bindings"
                ):
                    return "绑定已变更，请重新发起"
                for index, (method, data) in enumerate(params["changes"]):
                    if (
                        not self.enabled(bot)
                        or self.config.get("dry_run", True) is not False
                    ):
                        return "设置变化，已停止"
                    answer = await self.manager.invoke(
                        api, bot, actor, uid, f"{request}:{index}", method, data, False
                    )
                    if answer != "已执行":
                        return "部分资料可能已生效，请检查"
                return "已同步资料"
            return await self.manager.invoke(
                api,
                bot,
                actor,
                uid,
                request,
                op,
                params,
                self.config.get("dry_run", True) is not False,
            )
        gid = uid = 0
        if cmd in ("发群消息", "发私信", "群内提醒") and len(words) == 3:
            if not re.fullmatch(r"[1-9]\d{4,11}", words[1]):
                if cmd == "发私信":
                    friends = await api.call_private("get_friend_list")
                    ids = {
                        str(row["user_id"])
                        for row in friends
                        if words[1] in (row.get("nickname"), row.get("remark"))
                    }
                else:
                    groups = await api.call_private("get_group_list")
                    ids = {
                        str(row["group_id"])
                        for row in groups
                        if row["group_name"] == words[1]
                        and resolve(self.config, bot, row["group_id"], "send").enabled
                    }
                if not ids:
                    return "没有匹配的好友或已授权群"
                if len(ids) > 1:
                    return "找到多个匹配，请改用对应编号重发：" + "、".join(
                        sorted(ids)[:10]
                    )
                words[1] = ids.pop()
            value = words[2]
            if not 1 <= len(value) <= 500:
                return "消息长度为 1 至 500 字"
            if cmd == "发私信":
                uid = int(words[1])
                op = "send_private_msg"
                params = dict(user_id=uid, message=value, auto_escape=True)
            else:
                gid = int(words[1])
                if not resolve(self.config, bot, gid, "send").enabled:
                    return "目标群未开放"
                op = "send_group_msg"
                chain = []
                if cmd == "群内提醒":
                    first, _, value = value.partition(" ")
                    if not re.fullmatch(r"[1-9]\d{4,11}", first):
                        found = await matches(OneBot(call, gid), first)
                        if not found:
                            return "本群无同名成员"
                        if len(found) > 1:
                            return "找到多个成员，请使用 QQ 号重发：" + "、".join(
                                list(found)[:10]
                            )
                        first = next(iter(found))
                    if not value:
                        return "格式为 群内提醒 群号 QQ号 内容"
                    uid = int(first)
                    chain.append(dict(type="at", data={"qq": first}))
                params = dict(
                    group_id=gid,
                    message=chain + [dict(type="text", data={"text": value})],
                )
        elif cmd == "改头像" and len(words) == 2:
            if not words[1].lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                return "需要图片素材"
            op, params = (
                "set_qq_avatar",
                dict(file=asset(self.config, f"{bot}:profile", words[1])),
            )
        elif cmd == "同步人格" and len(words) == 2:
            for binding in config_list(self.config, "profile_bindings"):
                row = json.loads(binding)
                if row.get("bot") == str(bot) and row.get("persona") == words[1]:
                    changes = []
                    if row.get("nickname"):
                        changes.append(
                            ("set_qq_profile", dict(nickname=safe(row["nickname"], 30)))
                        )
                    if row.get("avatar"):
                        changes.append(
                            (
                                "set_qq_avatar",
                                dict(
                                    file=asset(
                                        self.config, f"{bot}:profile", row["avatar"]
                                    )
                                ),
                            )
                        )
                    if not changes:
                        return "未配置资料"
                    op, params = "persona", dict(binding=binding, changes=changes)
                    break
            else:
                return "未找到该人格的资料绑定"
        elif cmd in ("改昵称", "改签名", "在线状态") and len(words) >= 2:
            value = safe(" ".join(words[1:]), 60)
            if cmd == "在线状态":
                if value not in ("11", "31", "41", "50", "60", "70"):
                    return "请使用支持的状态编号"
                op, params = "set_online_status", dict(status=int(value))
            elif cmd == "改签名":
                op, params = "set_self_longnick", dict(longNick=value)
            else:
                op, params = "set_qq_profile", dict(nickname=value)
        else:
            return "私聊指挥：发群消息 群号 内容｜群内提醒 群号 QQ号 内容｜发私信 QQ号 内容｜好友申请｜机器人资料｜改昵称｜改签名｜在线状态｜连接状态｜输入提示｜改头像｜同步人格"
        if self.config.get("dry_run", True) is not False:
            return "模拟通过，未执行"
        key = secrets.token_hex(4)
        self.pending[bot, actor] = (time.time() + 120, key, gid, uid, op, params)
        return f"待执行 {safe(text, 550)}（群 {gid or '-'} · QQ {uid or '-'}）。2 分钟内回复 确认指挥 {key} 或 取消指挥"
