import asyncio
import json
from collections.abc import Mapping
from functools import partial
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import At, Plain
from astrbot.api.star import Context, Star, StarTools, register
from astrbot.api.web import json_response, request

from .activities import WORDS as ACTIVITY_WORDS
from .activities import Activities
from .community import Community
from .delivery import TOOL_KEY, debugging, tag_result
from .health import PLUGIN_NAME as NAME
from .manager import Manager
from .mentions import parse, segments
from .messaging import Private, moderate, quoted
from .monitor import Monitor
from .onebot import OneBot
from .panel import Panel
from .policy import config_list, group_allowed, group_scopes, resolve
from .review import Review
from .routing import Router, receipt
from .rules import action_denied, actor_rule
from .semantics import Semantic
from .stats_periods import (
    STAT_COMMANDS,
    STAT_QUERIES,
    STAT_SWITCHES,
    USAGE,
    parse_period,
)
from .stats_service import speaker_name


def _bot_call(event):
    """显式指定接收事件的 QQ，保证延时审核和定时任务仍走同一个连接。"""
    call = partial(event.bot.api.call_action, self_id=int(event.get_self_id()))
    # 保留适配器实例 ID 以核对审核接收人。该属性不会作为 OneBot 请求参数发送。
    call.qgm_platform_id = getattr(getattr(event, "platform_meta", None), "id", None)
    return call


@register(NAME, "Q-Feng-Q", "Q群管理工具", "v0.27.0")
class QGroupManager(Star):
    def __init__(self, context: Context, config=None):
        super().__init__(context)
        self.context = context
        self.config = config if config is not None else {}
        folder = StarTools.get_data_dir(NAME)
        self.manager = Manager(folder / "audit.db")

        self.store = Community(folder / "community.db")
        self.store.migrate_notices(group_scopes(self.config)[0])
        self.review = Review(self.store, self.manager, self.config)
        self.semantic = Semantic(self.store, self.context, self.config)
        self.review.semantic = self.store.semantic = self.semantic
        self.activities = Activities(self.store, self.manager, self.config)
        self.worker = None
        self.router = self.store.router = self.manager.router = self.review.router = (
            Router(self)
        )
        self.panel = Panel(self)
        self.activities.statistics = self.panel.statistics
        self.monitor = Monitor(self)
        self.private = Private(self.manager, self.config)

    async def initialize(self):
        if self.worker and not self.worker.done():
            return
        self.store.notices.closed = False
        self.context.register_web_api(f"/{NAME}/state", self.state, ["GET"], "群管面板")
        self.context.register_web_api(
            f"/{NAME}/action", self.action, ["POST"], "群管操作"
        )

        self.worker = asyncio.create_task(self.background())

    async def background(self):
        await asyncio.gather(self.activities.run(), self.monitor.run())

    async def terminate(self):
        # AstrBot 4.30 的 Web 路由随 Context 保留。只回收当前实例注册的回调。
        routes = getattr(self.context, "registered_web_apis", None)
        if isinstance(routes, list):
            routes[:] = [
                row for row in routes if getattr(row[1], "__self__", None) is not self
            ]
        worker, self.worker = self.worker, None
        if worker:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        self.activities.calls.clear()
        self.panel.statistics.clear()
        self.panel.directory.calls.clear()
        self.panel.directory.bot_calls.clear()
        self.store.notices.closed = True

    async def state(self):
        if self.worker is None:
            return json_response(
                {"status": "error", "message": "插件已停用"}, status_code=503
            )
        return json_response({"status": "ok", "data": self.panel.state()})

    async def action(self):
        try:
            data = await request.body()
            if self.worker is None:
                return json_response(
                    {"status": "error", "message": "插件已停用"}, status_code=503
                )
            if len(data) > 65536:
                raise ValueError
            result = await self.panel.action(json.loads(data))
            return json_response({"status": "ok", "data": result})
        except Exception:
            return json_response(
                {
                    "status": "error",
                    "message": "请求失败，请检查配置、权限或刷新后重试",
                },
                status_code=400,
            )

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def notices(self, event: AstrMessageEvent):
        if event.get_platform_name() != "aiocqhttp":
            return
        raw = getattr(event.message_obj, "raw_message", None)
        if not isinstance(raw, Mapping):
            raw = getattr(raw, "raw_message", None)
        if not isinstance(raw, Mapping) or raw.get("post_type") not in (
            "request",
            "notice",
        ):
            return
        if raw.get("request_type") == "friend" and raw.get("user_id"):
            bot = int(event.get_self_id())
            if raw.get("self_id") and str(raw["self_id"]) != str(bot):
                return
            try:
                await self.private.receive_friend(
                    _bot_call(event),
                    bot,
                    int(raw["user_id"]),
                    raw.get("flag"),
                    raw.get("comment") or "",
                    self.semantic,
                )
            except Exception as exc:
                logger.warning(f"好友申请处理失败 {type(exc).__name__}")
            return
        if not raw.get("group_id") or not raw.get("user_id"):
            return
        bot, gid, uid = (
            int(event.get_self_id()),
            int(raw["group_id"]),
            int(raw["user_id"]),
        )
        if raw.get("self_id") and int(raw["self_id"]) != bot:
            return
        scope = f"{bot}:{gid}"
        notice = raw.get("notice_type") if raw.get("post_type") == "notice" else None
        if notice in ("group_decrease", "group_increase"):
            try:
                self.store.admins.membership_changed(
                    self.manager,
                    bot,
                    gid,
                    uid,
                    raw.get("time"),
                    arrived=notice == "group_increase",
                )
            except Exception as exc:
                logger.warning(f"成员授权清理失败 {type(exc).__name__}")
        if bot == uid:
            return
        if not group_allowed(self.config, scope, "enabled_groups"):
            return
        try:
            call = _bot_call(event)
            if raw.get("request_type") == "group" and raw.get("sub_type") == "add":
                await self.review.receive(
                    call,
                    bot,
                    gid,
                    uid,
                    raw.get("flag"),
                    raw.get("comment") or "",
                    stamp=raw.get("time"),
                )
                return
            else:
                if notice == "group_increase":
                    self.review.joined(bot, gid, uid, raw)
                field = {"group_increase": "welcome", "group_decrease": "farewell"}.get(
                    notice
                )
                if not field or not group_allowed(self.config, scope, "auto_groups"):
                    return
                state = resolve(self.config, bot, gid, field)
                if not state.enabled or state.simulate:
                    return
                await self.store.changed_membership(
                    OneBot(call, gid, self.store, bot),
                    self.manager,
                    self.config,
                    bot,
                    uid,
                    field,
                    raw.get("time"),
                )
        except Exception as exc:
            logger.warning(f"群管事件处理失败 {type(exc).__name__}")

    def tagged(self, event, result, source=0):
        if debugging(self.store, event.get_self_id(), source, event.get_group_id()):
            return tag_result(result)
        return result

    def reply(self, event, text, source=0):
        return self.tagged(event, event.plain_result(text), source)

    @filter.on_decorating_result()
    async def mark_tool_result(self, event: AstrMessageEvent):
        # 仅标记实际调用本插件群查询工具的回复，不改其他插件的事件。
        origin = event.get_extra(TOOL_KEY)
        if origin and event.get_platform_name() == "aiocqhttp":
            result = event.get_result()
            if result and result.is_llm_result():
                self.tagged(event, result, origin)

    @filter.event_message_type(filter.EventMessageType.ALL, priority=2)
    async def private_command(self, event: AstrMessageEvent):
        if event.get_platform_name() != "aiocqhttp" or event.get_group_id():
            return
        raw = getattr(event.message_obj, "raw_message", None)
        if (
            not isinstance(raw, Mapping)
            or raw.get("message_type") != "private"
            or raw.get("post_type") != "message"
        ):
            return
        text = (event.message_str or "").strip()
        args = (
            self.router.quoted(
                int(event.get_self_id()),
                0,
                int(event.get_sender_id()),
                list(segments(event, At, Plain)),
            )
            or text.split()
        )
        bot, actor = int(event.get_self_id()), int(event.get_sender_id())
        if receipt(args):
            source = self.router.source(bot, 0, actor, args)
            reply = await self.router.handle(
                _bot_call(event),
                bot,
                0,
                actor,
                args,
                getattr(event.message_obj, "message_id", None),
                astrbot_admin=event.is_admin(),
            )
            if reply:
                event.should_call_llm(False)
                event.stop_event()
                yield self.reply(event, reply, source)
            return
        if (
            not event.is_admin()
            or not text
            or text.split()[0]
            not in {
                "私聊指挥",
                "改头像",
                "同步人格",
                "连接状态",
                "输入提示",
                "发群消息",
                "群内提醒",
                "发私信",
                "好友申请",
                "同意好友",
                "拒绝好友",
                "机器人资料",
                "改昵称",
                "改签名",
                "在线状态",
                "确认指挥",
                "取消指挥",
            }
        ):
            return
        if str(event.get_self_id()) not in config_list(self.config, "private_bots"):
            return
        event.should_call_llm(False)
        event.stop_event()
        pending = self.private.pending.get((bot, actor))
        words = text.split(maxsplit=2)
        source = 0
        if words[0] in ("确认指挥", "取消指挥") and pending:
            source = pending[2]
        elif (
            words[0] in ("发群消息", "群内提醒")
            and len(words) > 1
            and words[1].isdigit()
        ):
            source = words[1]
        try:
            result = await self.private.handle(
                _bot_call(event),
                int(event.get_self_id()),
                int(event.get_sender_id()),
                getattr(event.message_obj, "message_id", None),
                text,
            )
        except Exception:
            result = "无法处理，请核实目标及协议支持"
        if result:
            current = self.private.pending.get((bot, actor))
            if current and current is not pending:
                source = current[2]
            yield self.reply(event, result, source)

    @filter.llm_tool()
    async def qgroup_read(self, event: AstrMessageEvent, query: str):
        """读取当前群的管理状态或统计，不可执行处罚或改变配置。

        Args:
            query(string): 状态、我的统计、发言榜、群信息之一。
        """
        if event.get_platform_name() != "aiocqhttp" or not event.get_group_id():
            return "当前会话不可用"
        bot, gid, actor = (
            int(event.get_self_id()),
            int(event.get_group_id()),
            int(event.get_sender_id()),
        )
        scope = f"{bot}:{gid}"
        if (
            not group_allowed(self.config, scope, "tool_groups")
            or not resolve(self.config, bot, gid, "stats").enabled
            or actor_rule(self.config, bot, gid, actor)
            or action_denied(self.config, bot, gid, actor, "stats")
        ):
            return "未授权"
        if debugging(self.store, bot, gid):
            event.set_extra(TOOL_KEY, gid)
        if query in ("我的统计", "发言榜") and self.store.config(scope)["stats"]:
            return self.store.report(scope, actor, "日", query == "我的统计")
        if query in ("群信息", "状态"):
            return await self.manager.handle(
                _bot_call(event),
                self.config,
                bot,
                gid,
                actor,
                event.is_admin(),
                [query],
            )
        return "查询不可用"

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE, priority=2)
    async def assistant(self, event: AstrMessageEvent):
        """群内真实提及机器人或使用当前会话的 AstrBot 唤醒词。"""
        if event.get_platform_name() != "aiocqhttp" or not event.get_group_id():
            return
        raw = getattr(event.message_obj, "raw_message", None)
        if isinstance(raw, Mapping) and raw.get("post_type", "message") != "message":
            return
        parts = list(segments(event, At, Plain))
        # 唤醒阶段已经从 message_str 去除了前缀。原始段保留前缀、提及顺序和真实 QQ。
        wake_prefix = (
            event.get_extra("_consumed_wake_prefix")
            if getattr(event, "is_at_or_wake_command", False) is True
            else ""
        )
        args = parse(parts, event.get_self_id(), self.config, wake_prefix=wake_prefix)
        bot, gid, actor = (
            int(event.get_self_id()),
            int(event.get_group_id()),
            int(event.get_sender_id()),
        )
        if not actor or actor == bot:
            return
        scope = f"{bot}:{gid}"
        if (
            args is None
            and not self.config.get("fallback_provider")
            and group_allowed(self.config, scope, "enabled_groups")
            and sum(k == "at" for k, _ in parts) == 2
        ):
            from .community import fallback

            if fallback(self.store.config(scope), "command") != "ignore":
                args = parse(parts, bot, self.config, manual=True)
        args = self.router.quoted(bot, gid, actor, parts) or args
        if args and receipt(args):
            source = self.router.source(bot, gid, actor, args)
            reply = await self.router.handle(
                _bot_call(event),
                bot,
                gid,
                actor,
                args,
                getattr(event.message_obj, "message_id", None),
                astrbot_admin=event.is_admin(),
            )
            if reply:
                event.should_call_llm(False)
                event.stop_event()
                yield self.reply(event, reply, source)
            return
        if not group_allowed(self.config, scope, "enabled_groups"):
            return
        self.activities.calls[bot, gid] = _bot_call(event)
        if self.config.get("commands_enabled", True) is not True:
            args = None
        reply_action = quoted(parts, bot)
        if reply_action and self.config.get("commands_enabled", True) is True:
            event.should_call_llm(False)
            event.stop_event()
            try:
                reply = await moderate(
                    self.manager,
                    OneBot(_bot_call(event), gid, self.store, bot),
                    self.config,
                    bot,
                    actor,
                    event.is_admin(),
                    getattr(event.message_obj, "message_id", None),
                    *reply_action,
                )
            except Exception:
                reply = "无法读取原消息，请核实机器人权限和协议支持"
            yield self.reply(event, reply)
            return
        if args is None:
            if group_allowed(self.config, scope, "enabled_groups"):
                try:
                    note = await self.store.process(
                        _bot_call(event),
                        self.config,
                        bot,
                        gid,
                        actor,
                        getattr(event.message_obj, "message_id", None),
                        event.message_str or "",
                        speaker=speaker_name(
                            raw, actor, getattr(event.message_obj, "sender", None)
                        ),
                    )
                    if note:
                        yield self.reply(event, note)
                except Exception as exc:
                    logger.warning(f"群管规则处理失败 {type(exc).__name__}")
            return
        event.should_call_llm(False)
        event.stop_event()
        if args[0] in ACTIVITY_WORDS:
            try:
                reply = await self.activities.handle(
                    _bot_call(event),
                    bot,
                    gid,
                    actor,
                    event.is_admin(),
                    args,
                    getattr(event.message_obj, "message_id", None),
                )
            except Exception:
                reply = "请检查指令参数、群权限和协议支持"
            if reply:
                yield self.reply(event, reply)
            return
        if args[0] in ("发言榜", "我的统计", *STAT_COMMANDS, *STAT_SWITCHES):

            def stats_allowed():
                return (
                    self.worker is not None
                    and self.config.get("commands_enabled", True) is True
                    and resolve(self.config, bot, gid, "stats").enabled
                    and not actor_rule(self.config, bot, gid, actor)
                    and not action_denied(self.config, bot, gid, actor, "stats")
                )

            if not stats_allowed():
                return
            if args[0] in STAT_COMMANDS or args[0] in STAT_SWITCHES:
                from astrbot.api.message_components import Image

                from .dashboard import summary

                action = STAT_SWITCHES.get(args[0])
                if args[0] in STAT_QUERIES and args[1:] in (["开启"], ["关闭"]):
                    action = args[1] == "开启"
                # 本群已认证的 AstrBot 管理员也能查询图片。统计开关仍核对实时群权限。
                read_as_admin = action is None and event.is_admin() is True
                call = _bot_call(event)
                admin_api = OneBot(call, gid, self.store, bot)
                rank = 0
                if not read_as_admin:
                    try:
                        rank = await admin_api.management_rank(actor)
                    except Exception:
                        if stats_allowed():
                            yield self.reply(
                                event, "无法核实你在本群的管理身份，请稍后重试。"
                            )
                        return
                if not stats_allowed():
                    return
                if not read_as_admin and rank < 2:
                    why = (
                        "仅本群群主、群管理员、机器人管理员或 AstrBot 管理员可以查看统计图。"
                        if action is None
                        else "仅本群群主、群管理员或机器人管理员可以开关发言统计。"
                    )
                    yield self.reply(event, why)
                    return
                if args[0] in STAT_SWITCHES and len(args) > 1:
                    yield self.reply(
                        event, "请直接说「开启群聊统计」或「关闭群聊统计」。"
                    )
                    return
                if action is not None:
                    yield self.reply(
                        event,
                        self.panel.statistics.toggle(scope, actor, action, rank=rank),
                    )
                    return
                if not self.store.config(scope)["stats"]:
                    yield self.reply(
                        event, "本群未开启统计。群主或管理员可 @机器人 开启群聊统计。"
                    )
                    return
                try:
                    span = parse_period("".join(args[1:]))
                except ValueError:
                    yield self.reply(event, USAGE)
                    return
                try:
                    data = await self.panel.statistics.read(scope, span, call)
                except Exception:
                    if stats_allowed():
                        yield self.reply(
                            event, "统计暂不可用，请检查本群统计开关后重试。"
                        )
                    return
                try:
                    png = await self.panel.statistics.render(data)
                    result = event.chain_result([Image.fromBytes(png)])
                except Exception:
                    result = event.plain_result(
                        "统计图片生成失败，以下为文字榜单。\n" + summary(data)
                    )
                if (
                    stats_allowed()
                    and admin_api.grants_current()
                    and (not read_as_admin or event.is_admin() is True)
                    and self.store.config(scope)["stats"]
                ):
                    yield self.tagged(event, result)
                return
            if self.store.config(scope)["stats"]:
                reply = self.store.report(
                    scope,
                    actor,
                    args[1].removesuffix("榜") if len(args) > 1 else "日",
                    args[0] == "我的统计",
                )
                if len(args) > 2 and args[2] in ("图片", "PDF", "pdf"):
                    from astrbot.api.message_components import File

                    from .reports import render

                    kind = "png" if args[2] == "图片" else "pdf"
                    try:
                        path = await asyncio.to_thread(
                            render,
                            reply,
                            Path(self.manager.path).parent / "reports",
                            kind,
                            args[3] if len(args) > 3 else "海蓝",
                        )
                        result = (
                            event.image_result(path)
                            if kind == "png"
                            else event.chain_result(
                                [File(name="发言统计.pdf", file=path)]
                            )
                        )
                    except Exception:
                        result = event.plain_result(reply)
                    yield self.tagged(event, result)
                    return
            else:
                reply = "本群未开启统计"
            yield self.reply(event, reply)
            return
        reply = await self.manager.handle(
            _bot_call(event),
            self.config,
            int(event.get_self_id()),
            int(event.get_group_id()),
            int(event.get_sender_id()),
            event.is_admin(),
            args,
            getattr(event.message_obj, "message_id", None),
            lambda provider, word: self.semantic.ask(scope, actor, "verb", word),
        )
        if reply:
            yield self.reply(event, reply)
