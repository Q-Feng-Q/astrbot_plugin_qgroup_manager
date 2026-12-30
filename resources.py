"""审批时绑定资源标识，群聊不能提供本地路径或远程 URL。"""

import re
from pathlib import PurePosixPath

from .policy import config_list


def asset(config, scope, name):
    if not re.fullmatch(r"[\w.-]{1,80}", name) or name in (".", ".."):
        raise ValueError
    if name.startswith(".") or name not in config_list(config, "asset_names"):
        raise ValueError
    root = config.get("asset_root", "")
    path = PurePosixPath(root)
    if not root or not path.is_absolute() or ".." in path.parts or str(path) == "/":
        raise ValueError
    return str(path / scope.replace(":", "_") / name)


async def prepare(api, config, bot, op, value, target):
    if op in ("upload", "portrait", "photo_notice"):
        if op != "upload" and not value.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            raise ValueError
        return asset(config, f"{bot}:{api.group}", value)
    if op == "remove_file":
        files = (await api.request("get_group_root_files"))["files"]
        found = [str(f["file_id"]) for f in files if f["file_name"] == value]
        if len(found) != 1:
            raise ValueError
        return found[0]
    if op == "recall":
        if not re.fullmatch("[1-5]", value):
            raise ValueError
        records = (await api.request("get_group_msg_history", count=50))["messages"]
        ids = [
            int(row["message_id"])
            for row in sorted(records, key=lambda r: int(r["time"]), reverse=True)
            if int(row["group_id"]) == api.group and int(row["user_id"]) == target
        ]
        if not ids:
            raise ValueError
        return ids[: int(value)]
    if op == "cleanup":
        import time

        if not re.fullmatch("[1-9][0-9]{1,2}", value) or int(value) < 30:
            raise ValueError
        rows = await api.request("get_group_member_list", no_cache=True)
        cutoff = int(time.time()) - 86400 * int(value)
        candidates = sorted(
            int(m["user_id"])
            for m in rows
            if m.get("role") == "member"
            and int(m.get("group_id", api.group)) == api.group
            and int(m["user_id"]) != bot
            and 0 < max(int(m.get("last_sent_time", 0)), int(m.get("join_time", 0))) < cutoff
        )
        if not candidates:
            raise ValueError
        return candidates[:3]
    return None


async def execute(api, op, value, resource, guard):
    if not guard():
        raise ValueError
    if op == "upload":
        return await api.request("upload_group_file", file=resource, name=value)
    if op == "portrait":
        return await api.request("set_group_portrait", file=resource)
    if op == "photo_notice":
        return await api.request("_send_group_notice", content="图片公告", image=resource)
    if op == "remove_file":
        return await api.request("delete_group_file", file_id=resource)
    if op in ("recall", "cleanup"):
        for item in resource:
            if op == "cleanup":
                if await api.rank(item) != 1 or not guard():
                    raise ValueError
                await api.request("set_group_kick", user_id=item, reject_add_request=False)
            else:
                if not guard():
                    raise ValueError
                await api.call_private("delete_msg", message_id=item)
        return
    raise ValueError
