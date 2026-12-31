"""本插件的群内授权。独立于群规模板、QQ 的官方角色和 AstrBot 的系统管理权限。"""

import re
import sqlite3
import time

from .names import display, matches, members
from .onebot import OneBot, event_time
from .policy import group_scopes, resolve

WORDS = {
    "添加机器人管理员": "grant_admin",
    "设置机器人管理员": "grant_admin",
    "移除机器人管理员": "revoke_admin",
    "取消机器人管理员": "revoke_admin",
    "删除机器人管理员": "revoke_admin",
    "机器人管理员": "list_admins",
    "机器人管理员列表": "list_admins",
    "查看机器人管理员": "list_admins",
}
# v0.22 旧指令仍映射到相同的本群授权。名单和审计中的操作标识保持不变。
WORDS.update(
    {word.replace("机器人管理员", "插件管理员"): op for word, op in WORDS.items()}
)
ACCOUNT = re.compile(r"[1-9][0-9]{4,11}")


class Admins:
    """按机器人和群分开追加变更记录。授权不随导入、回滚或跨群复制群规而传播。"""

    def __init__(self, store):
        self.store = store

    @staticmethod
    def migrate(db):
        db.executescript("""
        CREATE TABLE IF NOT EXISTS plugin_admin_changes(
            revision INTEGER PRIMARY KEY,scope TEXT NOT NULL,uid INTEGER NOT NULL,
            enabled INTEGER NOT NULL,actor INTEGER NOT NULL,created INTEGER NOT NULL,
            joined INTEGER NOT NULL DEFAULT 0,request TEXT UNIQUE);
        CREATE INDEX IF NOT EXISTS plugin_admin_scope
            ON plugin_admin_changes(scope,uid,revision);
        """)

    def snapshot(self, scope, *, by_qq=None):
        with self.store.db() as db:
            rows = db.execute(
                """SELECT uid,enabled,actor,created,revision,joined FROM plugin_admin_changes
                WHERE revision IN (SELECT max(revision) FROM plugin_admin_changes
                    WHERE scope=? GROUP BY uid) ORDER BY revision DESC""",
                (scope,),
            ).fetchall()
        people = []
        for uid, active, actor, created, _, joined in rows:
            if not active:
                continue
            person = dict(
                qq=str(uid), origin="panel" if actor == -1 else "owner", created=created
            )
            if by_qq is not None:
                info = by_qq.get(str(uid))
                if not info:
                    person["issue"] = "未在群内找到"
                elif not self._same_membership(info, joined, created):
                    person["issue"] = "入群时间已变，请移除后重新授权"
            people.append(person)
        return dict(rev=rows[0][4] if rows else 0, members=people)

    @staticmethod
    def _same_membership(member, joined, created):
        # 离线期间若退群重进，旧授权不能跟随回来。
        current = event_time(member.get("join_time"))
        return not current or (current == joined if joined else current <= created)

    def grant(self, scope, uid, member=None):
        with self.store.db() as db:
            row = db.execute(
                """SELECT revision,enabled,joined,created FROM plugin_admin_changes
                WHERE scope=? AND uid=? ORDER BY revision DESC LIMIT 1""",
                (scope, uid),
            ).fetchone()
        if not row or not row[1]:
            return 0
        if member is not None and not self._same_membership(member, row[2], row[3]):
            return 0
        return row[0]

    def change(
        self, manager, scope, uid, enabled, actor, *, rev, request=None, joined=0
    ):
        bot, gid = map(int, scope.split(":"))
        if (
            type(enabled) is not bool
            or type(rev) is not int
            or type(uid) is not int
            or not ACCOUNT.fullmatch(str(uid))
            or uid == bot
        ):
            raise ValueError("请选择有效的本群成员")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if (
                request
                and db.execute(
                    "SELECT 1 FROM plugin_admin_changes WHERE request=?", (request,)
                ).fetchone()
            ):
                raise ValueError("该授权指令已处理，请勿重复操作")
            current = db.execute(
                "SELECT coalesce(max(revision),0) FROM plugin_admin_changes WHERE scope=?",
                (scope,),
            ).fetchone()[0]
            if rev != current:
                raise ValueError("本群机器人管理员名单已变化，请刷新后重试")
            previous = db.execute(
                "SELECT enabled FROM plugin_admin_changes WHERE scope=? AND uid=? ORDER BY revision DESC LIMIT 1",
                (scope, uid),
            ).fetchone()
            if bool(previous and previous[0]) == enabled:
                raise ValueError(
                    "该成员已经是机器人管理员"
                    if enabled
                    else "该成员不在机器人管理员名单中"
                )
            db.execute(
                """INSERT INTO plugin_admin_changes(scope,uid,enabled,actor,created,joined,request)
                VALUES(?,?,?,?,?,?,?)""",
                (scope, uid, int(enabled), actor, int(time.time()), joined, request),
            )
        # 变更表是授权事实来源，即使审计库不可用也不重复执行已经成功的操作。
        op = "grant_admin" if enabled else "revoke_admin"
        rule = "后台授权管理" if actor == -1 else "群主授权管理"
        try:
            manager.record(
                bot, gid, actor, uid, op, 0, "fixed", rule, "pass", "success", request
            )
        except sqlite3.Error:
            return "名单已更新，操作审计暂时不可用"
        return ""

    def membership_changed(self, manager, bot, gid, uid, stamp, *, arrived=False):
        """只撤销当前成员的旧授权。机器人离群时，一次提交全群撤销。"""
        scope = f"{bot}:{gid}"
        when = event_time(stamp)
        # 没有可信时间的入群事件可能是重放，不能据此撤销新授予的权限。
        if arrived and not when:
            return
        if uid != bot and not self.grant(scope, uid):
            return
        now = int(time.time())
        cutoff = (when or now) - int(arrived)
        with self.store.db() as db:
            removed = db.execute(
                """INSERT INTO plugin_admin_changes(scope,uid,enabled,actor,created)
                SELECT scope,uid,0,0,? FROM plugin_admin_changes
                WHERE enabled=1 AND created<=? AND revision IN (
                    SELECT max(revision) FROM plugin_admin_changes
                    WHERE scope=? AND (? OR uid=?) GROUP BY uid
                ) RETURNING uid""",
                (now, cutoff, scope, uid == bot, uid),
            ).fetchall()
        rule = "重新入群移除旧授权" if arrived else "退群自动移除"
        for (member,) in removed:
            manager.record(
                bot,
                gid,
                0,
                member,
                "revoke_admin",
                0,
                "fixed",
                rule,
                "pass",
                "success",
                None,
            )


def grant_issue(config, bot, gid, uid, rank):
    from .rules import actor_rule

    if uid == bot:
        return "不能给机器人自身授权"
    if rank != 1:
        return "该成员已经是 QQ 群主或群管理员，无需额外授权"
    if actor_rule(config, bot, gid, uid):
        return "该成员受本群操作名单限制，请先核对黑白名单"
    return ""


async def command(
    manager, api, config, bot, actor, args, op, request, state, chosen, selected
):
    """群内管理授权只认 QQ 实时群主。私聊、AstrBot 管理员和已获授权者不能代授。"""
    from .rules import action_denied, actor_rule

    gid = api.group
    scope = f"{bot}:{gid}"
    ledger = api.store.admins
    target = 0

    def reject(reason):
        manager.record(
            bot,
            gid,
            actor,
            target,
            op,
            0,
            "fixed",
            "机器人管理员",
            "reject",
            "blocked",
            request,
        )
        return reason

    def valid():
        return (
            not action_denied(config, bot, gid, actor, op)
            and not actor_rule(config, bot, gid, actor)
            and config.get("commands_enabled", True) is True
            and state == resolve(config, bot, gid, op)
        )

    try:
        if not valid() or await api.rank(actor) != 3:
            return reject(
                "只有本群 QQ 群主能用群指令维护机器人管理员名单。后台可在「群管理」中操作。"
            )
        data = ledger.snapshot(scope)
        if op == "list_admins":
            if not valid():
                return reject("群管理设置已变化")
            members = [m["qq"] for m in data["members"]]
            if not members:
                return "本群暂无机器人管理员。可发送 @机器人 添加机器人管理员 @群友"
            return (
                "本群机器人管理员（共 "
                + str(len(members))
                + " 人）\n"
                + "、".join(members[:40])
                + ("\n完整名单请在后台查看。" if len(members) > 40 else "")
            )
        if len(args) != 2 or not args[1].strip() or len(args[1]) > 80 or not request:
            return reject(
                "请直接 @机器人 添加机器人管理员 @群友 或 移除机器人管理员 QQ号"
            )
        name = args[1].strip()
        if ACCOUNT.fullmatch(name):
            target = int(name)
        else:
            name = name.removeprefix("昵称:").removeprefix("昵称：").strip()
            if not name:
                return reject("请输入成员昵称或群名片")
            found = await matches(api, name)
            if not valid():
                return reject("群管理设置已变化")
            if chosen:
                # 序号来自第一次显示的名单，QQ 返回顺序变化时仍按选中的账号执行。
                if (
                    found != chosen.members
                    or chosen.simulate != state.simulate
                    or chosen.expires <= time.monotonic()
                ):
                    return reject("候选成员或模式已变化，请重新发送")
                target = int(selected)
            elif not found:
                return reject("没有找到该成员，请直接 @群友 或填写 QQ 号")
            elif len(found) > 1:
                return manager.choices.begin(
                    (bot, gid, actor), args, op, found, request, state.simulate
                )
            else:
                target = int(next(iter(found)))
        enable = op == "grant_admin"
        joined = 0
        if enable:
            member, rank = await api.member(target)
            error = grant_issue(config, bot, gid, target, rank)
            if error:
                return reject(error)
            joined = event_time(member.get("join_time"))
        if await api.rank(actor) != 3 or not valid():
            return reject("群主身份或管理设置已变化，未更改授权")
        if enable and actor_rule(config, bot, gid, target):
            return reject("该成员的操作权限已变化，未授权")
        if state.simulate:
            manager.record(
                bot,
                gid,
                actor,
                target,
                op,
                0,
                "fixed",
                "群主授权管理",
                "pass",
                "simulated",
                request,
            )
            return "当前为模拟模式，未更改本群机器人管理员。"
    except Exception:
        return reject("暂时无法核实本群群主或目标成员身份，未更改授权。")
    try:
        warning = ledger.change(
            manager,
            scope,
            target,
            enable,
            actor,
            rev=data["rev"],
            request=request,
            joined=joined,
        )
    except ValueError as exc:
        return reject(str(exc))
    except sqlite3.Error:
        return "授权保存失败，请核对本群机器人管理员名单。"
    if enable:
        result = f"已添加本群机器人管理员 QQ {target}。可使用本群已开放的管理指令和审核功能，不占 QQ 群管理员名额。"
    else:
        result = f"已移除 QQ {target} 在本群的机器人管理员权限。"
    return result + warning


async def _roster(plugin, directory, scope):
    """群名片只在当前请求展示，离线仍能按 QQ 撤销。"""
    from .rules import actor_rule

    ledger = plugin.store.admins
    snapshot = ledger.snapshot(scope)
    if not snapshot["members"]:
        return snapshot
    bot, gid = map(int, scope.split(":"))
    try:
        if scope not in directory.calls:
            await directory.discover()
        call = directory.calls.get(scope)
        if not call or len(directory.platforms.get(scope, set())) > 1:
            raise ConnectionError
        rows = await members(OneBot(call, gid, plugin.store, bot))
        if (
            call is not directory.calls.get(scope)
            or len(directory.platforms.get(scope, set())) > 1
        ):
            raise ConnectionError
        by_qq = {str(row["user_id"]): row for row in rows}
        snapshot = ledger.snapshot(scope, by_qq=by_qq)
        for member in snapshot["members"]:
            info = by_qq.get(member["qq"])
            if not info:
                continue
            value = info.get("card") or info.get("nickname")
            if isinstance(value, str) and value.strip():
                member["name"] = display(value)
            uid = int(member["qq"])
            if not member.get("issue") and actor_rule(plugin.config, bot, gid, uid):
                member["issue"] = "操作名单受限"
    except Exception:
        return dict(
            **ledger.snapshot(scope), warning="暂时无法获取昵称，仍可按 QQ 号移除。"
        )
    return snapshot


async def panel_action(plugin, directory, scope, body):
    """后台可独立管理本群授权，关闭急停前也能准备名单。"""
    ledger = plugin.store.admins
    bot, gid = map(int, scope.split(":"))
    action = body["action"]

    def available():
        return (
            getattr(plugin, "worker", True) is not None
            and scope in group_scopes(plugin.config)[0]
        )

    if not available():
        return {"error": "该群或插件已停用"}
    if action == "plugin_admins":
        snapshot = await _roster(plugin, directory, scope)
        return snapshot if available() else {"error": "管理范围已变化"}
    change = action == "plugin_admin_change"
    if change:
        enabled = body.get("enabled")
        target = body.get("qq")
        if (
            type(enabled) is not bool
            or body.get("confirmed") is not True
            or type(body.get("rev")) is not int
            or not isinstance(target, str)
            or not ACCOUNT.fullmatch(target)
        ):
            return {"error": "请核对群、目标 QQ 和授权方式后确认"}
        uid = int(target)
    else:
        term = body.get("term")
        if not isinstance(term, str) or not 0 < len(term.strip()) <= 80:
            return {"error": "请填写成员 QQ、昵称或群名片"}
        term = term.strip()

    joined = 0
    if not change or enabled:

        def valid():
            return (
                available()
                and resolve(
                    {**plugin.config, "emergency_stop": False}, bot, gid, "mute"
                ).enabled
            )

        if not valid():
            return {"error": "请先核对该群的管理机器人和权限配置"}
        try:
            if scope not in directory.calls:
                await directory.discover(force=True)
            call = directory.calls.get(scope)
            if not call or len(directory.platforms.get(scope, set())) > 1:
                return {"error": "机器人离线或连接不唯一，请重新发现群聊后再试"}
            api = OneBot(call, gid, plugin.store, bot)
            if not change and not ACCOUNT.fullmatch(term):
                matches_by_id = await matches(api, term)
                if len(matches_by_id) > 10:
                    return {"error": "同名成员超过 10 位，请改用 QQ 号查找"}
                candidates = [
                    dict(qq=qq, name=display(card or nick), nick=display(nick))
                    for qq, (card, nick) in matches_by_id.items()
                    if int(qq) != bot
                ]
            else:
                if not change:
                    uid = int(term)
                member, rank = await api.member(uid)
                if error := grant_issue(plugin.config, bot, gid, uid, rank):
                    return {"error": error}
                joined = event_time(member.get("join_time"))
                candidates = [
                    dict(
                        qq=str(uid),
                        name=display(
                            member.get("card") or member.get("nickname") or "群成员"
                        ),
                        nick=display(member.get("nickname") or ""),
                    )
                ]
            if (
                not valid()
                or directory.calls.get(scope) is not call
                or len(directory.platforms.get(scope, set())) > 1
            ):
                return {"error": "管理范围或连接已变化，请重新核对"}
            if not change:
                return {"candidates": candidates}
        except Exception:
            return {"error": "无法核实成员，请确认该 QQ 仍在群内且机器人在线"}
    try:
        warning = ledger.change(
            plugin.manager, scope, uid, enabled, -1, rev=body["rev"], joined=joined
        )
    except ValueError as exc:
        return {"error": str(exc), "latest": ledger.snapshot(scope)}
    except sqlite3.Error:
        return {"error": "未能更新授权，请刷新后核对名单"}
    return dict(**ledger.snapshot(scope), warning=warning)
