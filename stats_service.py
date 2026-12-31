"""统计页、群内查询和定时推送。图片只能发回产生该榜单的群。"""

import asyncio
import base64
import contextlib
import secrets
import sqlite3
import time
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass

from . import dashboard
from .names import display
from .onebot import OneBot
from .policy import group_allowed, group_scopes, resolve
from .stats_periods import local_time, period_for


def clean_name(value):
    return display(value.strip()) if isinstance(value, str) and value.strip() else ""


def speaker_name(raw, actor, sender):
    """只读取事件本人名片和昵称，不读取消息内容。"""
    source = raw.get("sender") if isinstance(raw, Mapping) else None
    if isinstance(source, Mapping) and str(source.get("user_id", actor)) == str(actor):
        name = clean_name(source.get("card")) or clean_name(source.get("nickname"))
        if name:
            return name
    if str(getattr(sender, "user_id", "")) == str(actor):
        return clean_name(getattr(sender, "nickname", ""))
    return ""


def member_names(rows, gid):
    """只使用同群名片和昵称，不缓存协议原始成员对象。"""
    result = {}
    if not isinstance(rows, list):
        return result
    for row in rows:
        if not isinstance(row, dict) or str(row.get("group_id", gid)) != str(gid):
            continue
        uid = str(row.get("user_id", ""))
        if not uid.isascii() or not uid.isdigit() or not 0 < len(uid) <= 12:
            continue
        name = clean_name(row.get("card")) or clean_name(row.get("nickname"))
        if name:
            result[uid] = name
    return result


def image_message(png):
    encoded = base64.b64encode(png).decode("ascii")
    return [{"type": "image", "data": {"file": "base64://" + encoded}}]


@dataclass(frozen=True)
class Preview:
    scope: str
    revisions: tuple
    when: float
    png: bytes


class Statistics:
    """在插件运行期间缓存短期名片和待确认的统计图，不落盘。"""

    def __init__(self, panel):
        self.panel = panel
        self.p = panel.plugin
        self._members = OrderedDict()
        self._previews = OrderedDict()
        self._drawing = asyncio.Semaphore(2)
        self._sending = set()

    def clear(self, scope=None):
        speakers = getattr(self.p.store, "speakers", {})
        for key in list(speakers):
            if scope is None or key[0] == scope:
                speakers.pop(key)
        for key in list(self._members):
            if scope is None or key == scope:
                self._members.pop(key)
        self.clear_previews(scope)

    def clear_previews(self, scope=None):
        """权限或模式变动后要求重新预览，保留统计面板正在使用的群昵称。"""
        for key, image in list(self._previews.items()):
            if scope is None or image.scope == scope:
                self._previews.pop(key)

    def connection(self, scope):
        bot, gid = map(int, scope.split(":"))
        calls = getattr(getattr(self.p, "activities", None), "calls", {})
        return self.panel.directory.calls.get(scope) or calls.get((bot, gid))

    def _enabled(self, scope):
        return (
            getattr(self.p, "worker", True) is not None
            and group_allowed(self.p.config, scope, "enabled_groups")
            and self.p.store.config(scope)["stats"]
        )

    def _revisions(self, scope):
        with self.p.store.db() as db:
            return tuple(self.p.store.current(k, db)[0] for k in ("*", scope))

    def toggle(self, scope, actor, enabled, *, rank):
        """入口已核实当前群的管理身份。使用与群设置相同的版本化保存。"""
        from .rules import action_denied, actor_rule

        bot, gid = map(int, scope.split(":"))
        state = resolve(self.p.config, bot, gid, "stats")
        if (
            rank not in (2, 3)
            or not state.enabled
            or type(enabled) is not bool
            or getattr(self.p, "worker", True) is None
            or self.p.config.get("commands_enabled", True) is not True
            or actor_rule(self.p.config, bot, gid, actor)
            or action_denied(self.p.config, bot, gid, actor, "stats", "stats_switch")
        ):
            return "当前无法设置本群统计。"
        if state.simulate:
            return "当前为模拟模式，未更改统计开关。可在面板的「群管理」中设置。"
        verb = "开启" if enabled else "关闭"
        with self.p.store.db() as db:
            db.execute("BEGIN")
            shared_rev, defaults = self.p.store.current("*", db)
            rev, values = self.p.store.current(scope, db)
        if values.get("stats", defaults.get("stats", False)) is enabled:
            return f"本群已{verb}发言统计。"
        try:
            self.p.store.save(
                scope, rev, values | {"stats": enabled}, shared_rev=shared_rev
            )
        except (ValueError, sqlite3.Error):
            return "设置未保存，请检查最新群配置后重试。"
        self.clear(scope)
        with contextlib.suppress(sqlite3.Error):
            self.p.manager.record(
                bot,
                gid,
                actor,
                gid,
                "stats_switch",
                0,
                "fixed",
                "stats_on" if enabled else "stats_off",
                "pass",
                "success",
                None,
            )
        if enabled:
            return "本群已开启发言统计。发送「@机器人 发送群聊统计」获取总榜图片，也可以加「今天」「本周」「本月」等周期。"
        return "本群已关闭发言统计，停止记录和榜单推送，历史数据保留。"

    def blocked(self, scope):
        bot, gid = scope.split(":")
        config = self.p.config
        if not self._enabled(scope):
            return "请先开启本群的发言统计。"
        state = resolve(config, bot, gid, "report")
        if not state.enabled:
            return (
                "全局急停中，暂停发图。"
                if state.reason == "emergency"
                else "管理范围有冲突，请核对本群的机器人。"
            )
        if state.simulate:
            return "当前为模拟模式，面板不会主动发送。"
        if not group_allowed(config, scope, "auto_groups"):
            return "面板推送需要本群的自动操作授权（auto_groups）。"
        if not self.connection(scope):
            return "机器人未连接本群，请在「群聊管理」重新发现。"
        return ""

    async def _profiles(self, scope, data, call):
        data["group_name"] = clean_name(self.panel.group_names.get(scope))
        self.expire()
        now = time.monotonic()
        recent = self.p.store.speakers
        for row in data["members"]:
            row["name"] = recent.get((scope, row["uid"]), (0, ""))[1]
        need_names = any(not row["name"] for row in data["members"])
        if not call or not data["total"] or (data["group_name"] and not need_names):
            return
        bot, gid = map(int, scope.split(":"))
        if (
            not self._enabled(scope)
            or not resolve(self.p.config, bot, gid, "stats").enabled
        ):
            return
        if scope in self._members:
            _, names, group_name = self._members[scope]
        else:
            api = OneBot(call, gid)

            async def query(action):
                try:
                    row = await asyncio.wait_for(api.request(action), timeout=2.5)
                    if isinstance(row, dict) and "data" in row:
                        row = row["data"]
                    return row
                except Exception:
                    # 离线、超时、协议不支持均使用已记录的 QQ 号。
                    return None

            group_name = data["group_name"]
            if group_name:
                rows = await query("get_group_member_list")
            else:
                if need_names:
                    rows, info = await asyncio.gather(
                        query("get_group_member_list"), query("get_group_info")
                    )
                else:
                    rows, info = [], await query("get_group_info")
                if isinstance(info, dict) and str(info.get("group_id")) == str(gid):
                    group_name = clean_name(info.get("group_name"))
            if (
                not self._enabled(scope)
                or not resolve(self.p.config, bot, gid, "stats").enabled
            ):
                return
            names = member_names(rows, gid)
            self._members[scope] = (now + (300 if names else 30), names, group_name)
            while len(self._members) > 32:
                self._members.popitem(last=False)
        data["group_name"] = data["group_name"] or group_name
        for row in data["members"]:
            row["name"] = row["name"] or names.get(row["uid"], "")

    async def read(self, scope, span, call=None, now=None):
        if not self._enabled(scope):
            raise ValueError("请先为本群开启发言统计")
        data = await asyncio.to_thread(
            dashboard.snapshot, self.p.store, scope, span, now
        )
        await self._profiles(scope, data, call or self.connection(scope))
        if not self._enabled(scope):
            raise ValueError("本群已关闭统计")
        return data

    async def render(self, data):
        async with self._drawing:
            return await asyncio.to_thread(dashboard.picture, data)

    async def action(self, body):
        scope = body["scope"]
        action = body["action"]
        if action == "stats_send":
            return await self.send(scope, body.get("preview"))
        now = local_time()
        key = body.get("period", "总")
        if action == "dashboard" and "period" not in body:
            days = body.get("days", 7)
            if type(days) is not int or days not in (7, 30):
                raise ValueError("统计周期无效")
            key = f"{days}天"
        span = period_for(key, body.get("date"), now)
        if action == "stats_view":
            scopes = group_scopes(self.p.config)[0]
            groups, data = await asyncio.to_thread(
                dashboard.board_snapshot, self.p.store, scopes, scope, span, now
            )
            if data is not None:
                await self._profiles(scope, data, self.connection(scope))
                if not self._enabled(scope):
                    raise ValueError("本群已关闭统计")
            # 读取名片时可能有群退出管理。旧请求不能把这些群的摘要传回面板。
            current = set(group_scopes(self.p.config)[0])
            groups = {k: v for k, v in groups.items() if k in current}
            if data is None:
                return dict(groups=groups, data=None)
            return dict(
                groups=groups,
                data={k: v for k, v in data.items() if k not in ("daily", "top")},
                blocked=self.blocked(scope),
                limit=dashboard.IMAGE_LIMIT,
            )
        if scope == "*":
            raise ValueError("请先选择具体群")
        revision = self._revisions(scope)
        data = await self.read(scope, span, now=now)
        result = dict(
            text=dashboard.summary(data),
            png="",
            title=data["title"],
            period_text=dashboard.period_text(data),
            total=data["total"],
        )
        try:
            png = await self.render(data)
        except (ImportError, OSError, ValueError):
            result["error"] = "生成图片需要 Pillow 和中文字体，现已提供文字榜。"
            return result
        if not self._enabled(scope) or revision != self._revisions(scope):
            return {"error": "群设置已变化，请重新生成统计图。"}
        result["png"] = base64.b64encode(png).decode("ascii")
        if action == "stats_preview":
            result["blocked"] = self.blocked(scope)
            if not data["total"]:
                result["blocked"] = "本期暂无记录。"
            if not result["blocked"]:
                result["preview"] = self._remember(scope, revision, png)
        return result

    def _remember(self, scope, revision, png):
        self.expire()
        ticket = secrets.token_urlsafe(18)
        self._previews[ticket] = Preview(scope, revision, time.monotonic(), png)
        while len(self._previews) > 12:
            self._previews.popitem(last=False)
        return ticket

    def expire(self):
        """即使面板已经关闭，也由插件的定时清理移除过期名片和图片。"""
        now = time.monotonic()
        recent = self.p.store.speakers
        while recent and now - next(iter(recent.values()))[0] >= 3600:
            recent.popitem(last=False)
        for scope, entry in list(self._members.items()):
            if entry[0] <= now:
                self._members.pop(scope)
        for key, item in list(self._previews.items()):
            if now - item.when >= 120:
                self._previews.pop(key)

    async def send(self, scope, ticket):
        """只发送已预览的服务端图片。确认前复核范围，不接受自定义目标或图文。"""
        self.expire()
        item = self._previews.get(ticket) if isinstance(ticket, str) else None
        if not item or scope != item.scope:
            return {"error": "图片已失效或群聊不符，请重新预览。"}
        if scope in self._sending:
            return {"error": "本群正在发送统计图，请稍候。"}
        self._previews.pop(ticket)
        if item.revisions != self._revisions(scope):
            return {"error": "群设置已变化，请重新预览。"}
        if reason := self.blocked(scope):
            return {"error": reason}
        bot, gid = map(int, scope.split(":"))
        api = OneBot(self.connection(scope), gid, self.p.store, bot)
        self._sending.add(scope)
        try:
            try:
                response = await api.request(
                    "send_group_msg", message=image_message(item.png)
                )
                if isinstance(response, dict) and "data" in response:
                    response = response["data"]
                ok = isinstance(response, dict) and bool(response.get("message_id"))
            except Exception:
                ok = False
            with contextlib.suppress(sqlite3.Error):
                self.p.manager.record(
                    bot,
                    gid,
                    -1,
                    gid,
                    "stats_share",
                    0,
                    "fixed",
                    "stats_image",
                    "pass",
                    "success" if ok else "unconfirmed",
                    None,
                )
            if not ok:
                return {"error": "未收到发送确认，请在 QQ 中核实。系统不会自动重发。"}
            return {"sent": True}
        finally:
            self._sending.discard(scope)
