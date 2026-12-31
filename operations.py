"""操作规格、权限和协议参数。仅允许表内动作。"""

import re

MEMBER = {
    "recall": "批量撤回",
    "kick": "踢出",
    "blacklist": "拉黑",
    "promote": "设管理员",
    "demote": "取消管理员",
    "title": "设置头衔",
    "ask_title": "申请头衔",
}
GROUP = {
    "cleanup": "清理不活跃",
    "upload": "上传群文件",
    "remove_file": "删除群文件",
    "portrait": "改群头像",
    "photo_notice": "发图片公告",
    "rename": "改群名",
    "notice": "发公告",
    "everyone": "提醒全体",
}
RISK = {**MEMBER, **GROUP}
READ = {"files": "群文件", "notices": "群公告", "essence": "群精华", "info": "群信息"}
OTHER = {"selfcard": "改自己名片", "like": "点赞", "poke": "戳一戳", "selfmute": "自禁"}
WORDS = {v: k for k, v in {**RISK, **READ, **OTHER}.items()}
WORDS.update(
    {
        "踢人": "kick",
        "踢出并拉黑": "blacklist",
        "禁言自己": "selfmute",
        "设置管理员": "promote",
        "查看群公告": "notices",
        "查看群精华": "essence",
    }
)


def safe(value, limit=80):
    return re.sub(r"[\x00-\x1f\[\]\u202a-\u202e\u2066-\u2069]", "", str(value))[:limit]


async def summary(api, op):
    action = {
        "info": "get_group_info",
        "files": "get_group_root_files",
        "notices": "_get_group_notice",
        "essence": "get_essence_msg_list",
    }[op]
    data = await api.request(action)
    if op == "info":
        return f"{safe(data['group_name'])} · {data['member_count']}/{data['max_member_count']} 人"
    if op == "files":
        data = data["files"]
    if not isinstance(data, list):
        raise ValueError
    lines = []
    for row in data[:10]:
        if op == "files":
            value = row["file_name"]
        elif op == "notices":
            value = row["message"]["text"]
        else:
            value = f"{row.get('sender_nick', '')} · 消息 {row['message_id']}"
        lines.append(safe(value))
    return READ[op] + "（前十条）\n" + ("\n".join(lines) or "暂无记录")


async def authorized(
    api, op, actor, bot, target, reviewer=None, superuser=False, routed=False
):
    # 插件授权不能任免 QQ 官方管理员，包括审批环节。
    rank_for = api.rank if op in ("promote", "demote") else api.management_rank
    actor_rank = await rank_for(actor)
    robot = await api.rank(bot)
    if op == "ask_title":
        if robot != 3 or target != actor or actor == bot:
            return False
        if reviewer is None:
            return True
        return reviewer not in (bot, actor) and (
            superuser is True or (routed and await rank_for(reviewer) >= 2)
        )
    if actor_rank < 2 or robot < 2:
        return False
    if reviewer is not None:
        if reviewer in (actor, target, bot):
            return False
        if superuser is not True and await rank_for(reviewer) < (2 if routed else 3):
            return False
    if op in MEMBER:
        if target in (actor, bot):
            return False
        rank = await api.rank(target)
        if op in ("promote", "demote", "title"):
            # 机器人是 QQ 群主时，由具备群管理身份的申请人与 AstrBot 超管双签。
            return robot == 3 and rank == (2 if op == "demote" else 1)
        return rank < min(actor_rank, robot)
    return True


async def apply(api, op, target, value):
    if op in ("kick", "blacklist"):
        return await api.request(
            "set_group_kick", user_id=target, reject_add_request=op == "blacklist"
        )
    if op in ("promote", "demote"):
        return await api.request(
            "set_group_admin", user_id=target, enable=op == "promote"
        )
    if op in ("title", "ask_title"):
        return await api.request(
            "set_group_special_title", user_id=target, special_title=value, duration=-1
        )
    if op == "rename":
        return await api.request("set_group_name", group_name=value)
    if op == "notice":
        return await api.request("_send_group_notice", content=value)
    if op == "everyone":
        return await api.request(
            "send_group_msg",
            message=[
                {"type": "at", "data": {"qq": "all"}},
                {"type": "text", "data": {"text": " " + value}},
            ],
        )
    if op == "selfcard":
        return await api.request("set_group_card", user_id=target, card=value)
    if op == "poke":
        return await api.request("group_poke", user_id=target)
    if op == "like":
        return await api.call_private("send_like", user_id=target, times=1)
    raise ValueError
