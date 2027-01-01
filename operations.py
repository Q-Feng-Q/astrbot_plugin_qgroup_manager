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
OPTIONAL_REASON = {"kick", "blacklist", "promote", "demote"}
REMOVALS = {"kick", "blacklist", "cleanup"}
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


async def authorization_issue(
    api, op, actor, bot, target, reviewer=None, superuser=False, routed=False
):
    """返回明确的拒绝原因。普通管理员与受托机器人管理员不能变更同级或更高身份。"""
    official = op in ("promote", "demote")
    rank_for = api.rank if official else api.management_rank
    actor_rank = await rank_for(actor)
    if actor == bot:
        return "机器人不能向自己发起管理操作。"
    # 旧审批中 superuser 属于审核人，不能转给原发起人。直接踢人仅可操作普通成员。
    if op == "kick" and reviewer is None and actor_rank == 1:
        if superuser is not True:
            return "权限不足。踢人需要本群群主、群管理员、机器人管理员或 AstrBot 管理员身份。"
        actor_rank = 2
    if op != "ask_title" and actor_rank < 2:
        if official:
            return "权限不足。只有 QQ 群主或 QQ 群管理员能发起官方管理员变更。"
        return "权限不足。请由本群群主、群管理员或已获本群授权的机器人管理员操作。"
    robot = await api.rank(bot)
    if (official or op in ("title", "ask_title")) and robot != 3:
        return "机器人权限不足。任免 QQ 群管理员和设置头衔需要机器人是 QQ 群主。"
    if robot < 2:
        return "机器人权限不足。请先在 QQ 中把机器人设为本群管理员。"
    if reviewer is not None:
        if reviewer in (actor, target, bot):
            return "发起人、操作目标和机器人不能审核这项申请。"
        if superuser is not True and (
            (op == "ask_title" and not routed)
            or await rank_for(reviewer) < (2 if routed else 3)
        ):
            return "审核人缺少来源群管理权限。"
    if op == "ask_title":
        return "" if target == actor else "只能为自己申请头衔。"
    if op in MEMBER:
        if target in (actor, bot):
            return "不能操作机器人或自己。"
        rank = await api.rank(target)
        if op == "demote":
            return "" if rank == 2 else "只能取消 QQ 群管理员的管理员身份。"
        if op in ("promote", "title"):
            return "" if rank == 1 else "该指令只能用于普通群成员。"
        if rank >= min(actor_rank, robot):
            return "权限不足。目标的 QQ 群身份不低于操作者或机器人，无法执行。"
    return ""


async def apply(api, op, target, value):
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
