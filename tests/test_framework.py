"""安装 AstrBot 4.30.5 后运行，全部数据只写临时目录。"""

import base64
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    import astrbot  # noqa: F401
except ImportError:
    raise unittest.SkipTest("未安装 AstrBot") from None
from aiocqhttp import Event
from astrbot.api.platform import AstrBotMessage, MessageMember, MessageType
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
    AiocqhttpMessageEvent,
)
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_platform_adapter import (
    AiocqhttpAdapter,
)
from astrbot_plugin_qgroup_manager import main


class Framework(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctx = MagicMock()
        self.cfg = {"enabled_groups": ["10001:12345"], "emergency_stop": False}
        with patch.object(main.StarTools, "get_data_dir", return_value=Path(tmp.name)):
            self.plugin = main.QGroupManager(self.ctx, self.cfg)
        await self.plugin.initialize()
        self.addAsyncCleanup(self.plugin.terminate)
        self.api = AsyncMock(side_effect=self.call)

    async def call(self, action, **params):
        if action != "get_group_member_info":
            raise AssertionError(action)
        return dict(params, role="member" if params["user_id"] == 10003 else "admin")

    def event(self, parts):
        obj = AstrBotMessage()
        obj.message = []
        obj.message_str = ""
        obj.type = MessageType.GROUP_MESSAGE
        obj.group_id = "12345"
        obj.self_id = "10001"
        obj.message_id = "123"
        obj.sender = MessageMember(user_id="10002", nickname="管理员")
        obj.raw_message = Event(
            dict(post_type="message", message_type="group", message=parts)
        )
        meta = SimpleNamespace(name="aiocqhttp", id="local")
        return AiocqhttpMessageEvent(
            "",
            obj,
            meta,
            "12345",
            SimpleNamespace(api=SimpleNamespace(call_action=self.api)),
        )

    async def wake_event(self, parts, prefixes=("小七",)):
        """从 OneBot 消息经过真实 AstrBot 唤醒阶段，不手工伪造唤醒标记。"""
        from astrbot.core.pipeline.waking_check.stage import WakingCheckStage

        adapter = object.__new__(AiocqhttpAdapter)
        adapter.metadata = SimpleNamespace(name="aiocqhttp", id="local")
        adapter.bot = SimpleNamespace(
            api=SimpleNamespace(call_action=self.api),
            call_action=AsyncMock(return_value={"card": "测试成员"}),
        )
        raw = Event(
            dict(
                post_type="message",
                message_type="group",
                self_id=10001,
                group_id=12345,
                user_id=10002,
                sender=dict(user_id=10002, nickname="管理者"),
                message_id=523,
                message=parts,
            )
        )
        event = adapter.create_event(await adapter.convert_message(raw))
        ctx = MagicMock()
        ctx.astrbot_config = {"platform_settings": {}, "admins_id": ["10002"]}
        ctx.plugin_manager.context.get_config.return_value = {
            "wake_prefix": list(prefixes),
            "plugin_set": [main.NAME],
        }
        stage = WakingCheckStage()
        await stage.initialize(ctx)
        with patch.object(stage._umo_auto_name_recorder, "schedule"):
            await stage.process(event)
        return event

    async def test_wake_word_kick_stays_with_the_plugin_even_when_closed(self):
        self.cfg.update(dry_run=False, fallback_provider="demo")
        parts = [
            dict(type="text", data={"text": "小七，踢人 "}),
            dict(type="at", data={"qq": "10003"}),
        ]
        event = await self.wake_event(parts, prefixes=("/", "小七"))
        self.assertTrue(event.is_admin())
        self.assertEqual(event.get_extra("_consumed_wake_prefix"), "小七")
        replies = [r async for r in self.plugin.assistant(event)]
        self.assertEqual(len(replies), 1)
        self.assertIn("本群未开放「踢人」", replies[0].chain[0].text)
        self.assertIn("高危指令授权", replies[0].chain[0].text)
        self.assertTrue(event.is_stopped())
        self.assertFalse(event.call_llm)
        self.api.assert_not_awaited()
        self.ctx.llm_generate.assert_not_called()

    async def test_wake_word_mute_and_status_use_real_target_and_modes(self):
        self.cfg.update(dry_run=False)
        writes = []

        async def call(action, **params):
            if action == "set_group_ban":
                writes.append(params)
                return {}
            return await self.call(action, **params)

        self.api.side_effect = call
        parts = [
            dict(type="text", data={"text": "小七，禁言 "}),
            dict(type="at", data={"qq": "10003"}),
            dict(type="text", data={"text": " 2分钟"}),
        ]
        event = await self.wake_event(parts)
        replies = [r async for r in self.plugin.assistant(event)]
        self.assertTrue(replies)
        self.assertFalse(event.call_llm)
        self.assertEqual(
            writes, [dict(self_id=10001, group_id=12345, user_id=10003, duration=120)]
        )
        state = await self.wake_event(
            [dict(type="text", data={"text": "小七，踢人状态"})]
        )
        replies = [r async for r in self.plugin.assistant(state)]
        self.assertIn("踢人 未开放", replies[0].chain[0].text)
        self.assertFalse(state.call_llm)
        self.assertEqual(len(writes), 1)
        self.ctx.llm_generate.assert_not_called()

    async def test_wake_word_preserves_plain_chat_and_other_robot_mentions(self):
        self.cfg.update(
            dry_run=False,
            fallback_provider="demo",
            risk_permissions=["10001:12345:kick"],
        )
        for text, prefix in (
            ("小七，帮忙看看 ", "小七"),
            ("小七，踢人 ", "小八"),
            ("小七，踢人吗 ", "小七"),
        ):
            with self.subTest(text=text, prefix=prefix):
                event = await self.wake_event(
                    [
                        dict(type="text", data={"text": text}),
                        dict(type="at", data={"qq": "10003"}),
                    ],
                    prefixes=(prefix,),
                )
                original_llm = event.call_llm
                replies = [r async for r in self.plugin.assistant(event)]
                self.assertFalse(replies)
                self.assertEqual(event.call_llm, original_llm)
        self.api.assert_not_awaited()
        self.ctx.llm_generate.assert_not_called()

    async def test_rule_book_is_public_text_only_and_needs_a_real_mention(self):
        self.plugin.store.save(
            "10001:12345",
            0,
            dict(
                group_rules="请友善交流，勿刷屏。",
                words=["内部限制词"],
                llm_rules=["拒绝：内部审核说明"],
                review_group="88888",
            ),
        )
        for cmd in ("群规", "查看群规"):
            parts = [
                dict(type="at", data={"qq": "10001"}),
                dict(type="text", data={"text": cmd}),
            ]
            event = self.event(parts)
            event.message_obj.sender.user_id = "10003"
            replies = [r async for r in self.plugin.assistant(event)]
            self.assertEqual(
                replies[0].chain[0].text, "【本群群规】\n请友善交流，勿刷屏。"
            )
            self.assertTrue(event.is_stopped())
        for parts in (
            [dict(type="text", data={"text": "群规"})],
            [
                dict(type="at", data={"qq": "10001"}),
                dict(type="text", data={"text": "/群规"}),
            ],
        ):
            event = self.event(parts)
            self.assertFalse([r async for r in self.plugin.assistant(event)])
            self.assertFalse(event.is_stopped())
        self.cfg["emergency_stop"] = True
        blocked = [
            r
            async for r in self.plugin.assistant(
                self.event(
                    [
                        dict(type="at", data={"qq": "10001"}),
                        dict(type="text", data={"text": "群规"}),
                    ]
                )
            )
        ]
        self.assertNotIn("请友善交流", blocked[0].chain[0].text)
        self.ctx.llm_generate.assert_not_called()
        self.api.assert_not_awaited()

    async def test_dashboard(self):
        self.plugin.store.save("10001:12345", 0, {"stats": True})
        parts = [
            dict(type="at", data={"qq": "10001"}),
            dict(type="text", data={"text": "群聊统计 30天"}),
        ]
        event = self.event(parts)
        with patch(
            "astrbot_plugin_qgroup_manager.dashboard.picture", return_value=b"png"
        ):
            replies = [r async for r in self.plugin.assistant(event)]
        self.assertEqual(type(replies[0].chain[0]).__name__, "Image")
        with patch(
            "astrbot_plugin_qgroup_manager.dashboard.picture", side_effect=OSError
        ):
            replies = [r async for r in self.plugin.assistant(self.event(parts))]
        self.assertIn("近 30 天", replies[0].chain[0].text)
        event = self.event(parts)
        event.message_obj.sender.user_id = "10003"
        replies = [r async for r in self.plugin.assistant(event)]
        self.assertIn("仅本群", replies[0].chain[0].text)
        self.ctx.llm_generate.assert_not_called()

    async def _request_stats(self, command, *, actor="10002", admin=False):
        event = self.event(
            [
                dict(type="at", data={"qq": "10001"}),
                dict(type="text", data={"text": command}),
            ]
        )
        event.message_obj.sender.user_id = actor
        if admin:
            event.role = "admin"
        result = [r async for r in self.plugin.assistant(event)]
        self.assertTrue(event.is_stopped())
        self.ctx.llm_generate.assert_not_called()
        return result

    async def test_send_group_statistics_renders_exactly_one_image_of_this_group(self):
        from PIL import Image

        scope = "10001:12345"
        self.plugin.store.save(scope, 0, dict(stats=True, debug_mode=True))
        self.plugin.panel.group_names[scope] = "方舟交流一群"
        self.plugin.store.speakers[scope, "10003"] = (time.monotonic(), "小鱼")
        with self.plugin.store.db() as db:
            db.executemany(
                "INSERT INTO daily VALUES(?,?,?,?)",
                [
                    (scope, "2025-01-02", 10003, 17),
                    ("10001:22345", "2025-01-02", 10003, 5),
                    ("10002:12345", "2025-01-02", 10003, 20),
                ],
            )
        service = self.plugin.panel.statistics
        with patch.object(service, "render", wraps=service.render) as render:
            for cmd, period in (
                ("发送群聊统计", "总"),
                ("发送群聊统计图 2025-01-02", "日"),
                ("发统计图本周", "周"),
            ):
                replies = await self._request_stats(cmd)
                self.assertEqual(len(replies), 1)
                tag, picture = replies[0].chain
                self.assertIn("【Q群管理工具】", tag.text)
                self.assertEqual(type(picture).__name__, "Image")
                self.assertTrue(picture.file.startswith("base64://"))
                with Image.open(
                    io.BytesIO(base64.b64decode(picture.file[9:], validate=True))
                ) as im:
                    self.assertEqual(im.format, "PNG")
                    im.verify()
                data = render.await_args.args[0]
                self.assertEqual(
                    (data["period"], data["bot"], data["group"]),
                    (period, "10001", "12345"),
                )
                if period != "周":
                    self.assertEqual((data["total"], data["active"]), (17, 1))
        self.assertTrue(
            all(c.args[0] == "get_group_member_info" for c in self.api.await_args_list)
        )

    async def test_send_stats_is_read_only_and_honors_authorization(self):
        scope = "10001:12345"
        self.cfg.update(dry_run=False)
        service = self.plugin.panel.statistics
        cmd = "发送群聊统计"
        reply = await self._request_stats(cmd)
        self.assertIn("开启群聊统计", reply[0].chain[0].text)
        self.assertFalse(self.plugin.store.config(scope)["stats"])
        self.plugin.store.save(scope, 0, dict(stats=True))
        with patch.object(service, "render", return_value=b"png") as render:
            reply = await self._request_stats(cmd + " 关闭")
            self.assertIn("请发送", reply[0].chain[0].text)
            self.assertTrue(self.plugin.store.config(scope)["stats"])
            for word in (cmd, "关闭群聊统计"):
                reply = await self._request_stats(
                    word, actor="10003", admin=word != cmd
                )
                self.assertIn("仅本群", reply[0].chain[0].text)
            render.assert_not_awaited()
            reply = await self._request_stats(cmd, actor="10003", admin=True)
            self.assertEqual(type(reply[0].chain[0]).__name__, "Image")
            self.cfg["action_deny"] = [scope + ":10003:stats"]
            self.assertFalse(await self._request_stats(cmd, actor="10003", admin=True))
            self.cfg["action_deny"] = []
            self.cfg["emergency_stop"] = True
            self.assertFalse(await self._request_stats(cmd))
            render.assert_awaited_once()

    async def test_robot_admin_can_request_image_but_not_after_revocation(self):
        scope = "10001:12345"
        self.plugin.store.save(scope, 0, {"stats": True})
        ledger = self.plugin.store.admins
        ledger.change(self.plugin.manager, scope, 10003, True, -1, rev=0)
        service = self.plugin.panel.statistics

        async def revoke(data):
            ledger.change(
                self.plugin.manager,
                scope,
                10003,
                False,
                -1,
                rev=ledger.snapshot(scope)["rev"],
            )
            return b"png"

        with patch.object(service, "render", return_value=b"png") as render:
            reply = await self._request_stats("群聊统计图", actor="10003")
            self.assertEqual(type(reply[0].chain[0]).__name__, "Image")
            render.side_effect = revoke
            self.assertFalse(
                await self._request_stats("发送群聊统计 本月", actor="10003")
            )

    async def test_group_review_real_mention_quote_and_delete_only_after_admin_reply(
        self,
    ):
        await self._quoted_review(astrbot_admin=False)

    async def test_astrbot_admin_can_quote_violation_on_own_group_message(self):
        await self._quoted_review(astrbot_admin=True)

    async def test_plugin_admin_can_quote_while_qq_member(self):
        await self._quoted_review(astrbot_admin=False, plugin_admin=True)

    async def _quoted_review(self, *, astrbot_admin, plugin_admin=False):
        scope = "10001:12345"
        self.cfg.update(dry_run=False, auto_groups=[scope], message_groups=[scope])
        self.plugin.store.save(
            scope,
            0,
            dict(
                recall=True,
                punish=False,
                debug_mode=True,
                fixed_rules=[
                    dict(
                        scene="message",
                        action="human",
                        mode="template",
                        value="link",
                        enabled=True,
                    )
                ],
            ),
        )
        sent = []
        deleted = []

        async def send(action, **params):
            if action == "send_group_msg":
                sent.append(params)
                return {"data": {"message_id": -710}}
            if action == "delete_msg":
                deleted.append(params)
                return {}
            role = (
                "member"
                if params["user_id"] == 10003
                or (plugin_admin and params["user_id"] == 10002)
                else "admin"
            )
            return {"data": dict(params, role=role)}

        async def quoted_message(action, **params):
            if action == "get_msg":
                self.assertEqual(params["message_id"], -710)
                return dict(
                    time=1700000000,
                    self_id=10001,
                    group_id=12345,
                    user_id=10001,
                    post_type="message",
                    message_type="group",
                    sub_type="normal",
                    message_id=-710,
                    sender=dict(user_id=10001, nickname="小七", card="小七"),
                    message=sent[0]["message"],
                    raw_message="入群管理通知",
                )
            return {"card": "测试成员"}

        self.api.side_effect = send
        adapter = object.__new__(AiocqhttpAdapter)
        adapter.metadata = SimpleNamespace(name="aiocqhttp", id="local")
        adapter.bot = SimpleNamespace(
            api=SimpleNamespace(call_action=self.api),
            call_action=AsyncMock(side_effect=quoted_message),
        )

        async def incoming(user, mid, parts):
            raw = Event(
                dict(
                    self_id=10001,
                    group_id=12345,
                    post_type="message",
                    message_type="group",
                    sender=dict(user_id=user, card="群友"),
                    user_id=user,
                    message_id=mid,
                    message=parts,
                )
            )
            return adapter.create_event(await adapter.convert_message(raw))

        original = await incoming(
            10003,
            524,
            [dict(type="text", data={"text": "帮忙看下 https://example.org/page"})],
        )
        self.assertFalse([r async for r in self.plugin.assistant(original)])
        self.assertEqual(deleted, [])
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["group_id"], 12345)
        self.assertEqual(sent[0]["self_id"], 10001)
        self.assertEqual([p["type"] for p in sent[0]["message"]].count("image"), 1)
        self.assertEqual(
            [p["data"]["qq"] for p in sent[0]["message"] if p["type"] == "at"],
            ["10003"],
        )
        self.assertEqual(sent[0]["message"][0], dict(type="reply", data=dict(id="524")))
        self.assertTrue(
            sent[0]["message"][1]["data"]["text"].startswith("【Q群管理工具】")
        )
        parts = [
            dict(type="reply", data={"id": "-710"}),
            dict(type="at", data={"qq": "10001"}),
            dict(type="text", data={"text": " 违规"}),
        ]
        unprivileged = await incoming(10003, 526, parts)
        failure = [r async for r in self.plugin.assistant(unprivileged)]
        self.assertIn("普通成员", failure[0].chain[0].text)
        self.assertFalse(deleted)
        if plugin_admin:
            self.plugin.panel.directory.calls[scope] = send
            self.plugin.panel.directory.platforms[scope] = {"local"}
            changed = await self.plugin.panel.action(
                dict(
                    action="plugin_admin_change",
                    scope=scope,
                    confirmed=True,
                    rev=0,
                    qq="10002",
                    enabled=True,
                )
            )
            self.assertEqual(changed["members"][0]["qq"], "10002")
        admin = await incoming(10003 if astrbot_admin else 10002, 527, parts)
        if plugin_admin:
            self.assertFalse(admin.is_admin())
        if astrbot_admin:
            # 同一 QQ 在群里仅是普通成员，由 AstrBot 的事件身份赋予审核权。
            admin.role = "admin"
            self.assertTrue(admin.is_admin())
        self.assertTrue(any(type(x).__name__ == "Reply" for x in admin.get_messages()))
        reply = [r async for r in self.plugin.assistant(admin)]
        self.assertIn("已撤回原消息", reply[0].chain[0].text)
        self.assertTrue(admin.is_stopped())
        self.assertEqual(deleted, [dict(message_id=524, self_id=10001)])
        duplicate = await incoming(10002, 528, parts)
        duplicate_result = [r async for r in self.plugin.assistant(duplicate)]
        self.assertIn("重复", duplicate_result[0].chain[0].text)
        self.assertEqual(len(deleted), 1)
        self.ctx.llm_generate.assert_not_called()

    async def test_private_astrbot_admin_review_uses_source_profile(self):
        scope = "10001:12345"
        self.cfg.update(dry_run=False, auto_groups=[scope])
        self.plugin.store.save(
            scope,
            0,
            dict(join_mode="manual", review_mode="none", review_users=["10003"]),
        )
        allowed = ["10003"]
        self.ctx.get_config.side_effect = lambda umo: {
            "admins_id": allowed if umo == "local:GroupMessage:12345" else []
        }
        sent, joins = [], []

        async def action(name, **kw):
            if name == "send_private_msg":
                sent.append(kw["user_id"])
                return {"message_id": 710}
            if name == "set_group_add_request":
                joins.append(kw["approve"])
                return {}
            if name == "get_stranger_info":
                return dict(user_id=10007, nickname="朋友")
            return await self.call(name, **kw)

        self.api.side_effect = action
        await self.plugin.review.receive(
            main._bot_call(self.event([])), 10001, 12345, 10007, "private-join", "申请"
        )
        self.assertEqual(sent, [10003])
        key = next(iter(self.plugin.review.pending))

        async def approve(mid):
            event = self.event([])
            event.message_obj.group_id = ""
            event.message_obj.type = MessageType.FRIEND_MESSAGE
            event.message_obj.raw_message["message_type"] = "private"
            event.message_obj.sender.user_id = "10003"
            event.message_obj.message_id = str(mid)
            event.role = "admin"
            event.message_str = "通过 " + key
            replies = [r async for r in self.plugin.private_command(event)]
            self.assertTrue(event.is_stopped())
            return replies[0].chain[0].text

        allowed.clear()
        self.assertIn("普通成员", await approve(711))
        self.assertFalse(joins)
        allowed.append("10003")
        self.assertIn("已通过", await approve(712))
        self.assertEqual(joins, [True])
        self.ctx.llm_generate.assert_not_called()

    async def test_adapter_compose_manual_join_with_profile_and_comment(self):
        scope = "10001:12345"
        self.cfg.update(dry_run=False, auto_groups=[scope])
        self.plugin.store.save(scope, 0, dict(join_mode="rules"))
        sent = []

        async def api(action, **params):
            if action == "get_stranger_info":
                return dict(user_id=10003, nickname="新朋友", qqLevel=29)
            if action == "send_group_msg":
                sent.append(params)
                return dict(message_id=345)
            raise AssertionError(action)

        self.api.side_effect = api
        adapter = object.__new__(AiocqhttpAdapter)
        adapter.metadata = SimpleNamespace(name="aiocqhttp", id="local")
        adapter.bot = SimpleNamespace(api=SimpleNamespace(call_action=self.api))
        raw = Event(
            dict(
                post_type="request",
                request_type="group",
                sub_type="add",
                flag="private-request",
                self_id=10001,
                group_id=12345,
                user_id=10003,
                comment="问题：来意？\n答案：交流游戏技巧",
            )
        )
        event = adapter.create_event(await adapter.convert_message(raw))
        await self.plugin.notices(event)
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0]["auto_escape"])
        for value in ("新朋友", "29 级", "交流游戏技巧", "无法自主判断"):
            self.assertIn(value, sent[0]["message"])
        self.assertNotIn("private-request", sent[0]["message"])
        self.ctx.llm_generate.assert_not_called()
        ticket = next(iter(self.plugin.review.pending))
        joined = Event(
            dict(
                post_type="notice",
                notice_type="group_increase",
                sub_type="approve",
                self_id=10001,
                group_id=12345,
                user_id=10003,
                operator_id=10004,
            )
        )
        await self.plugin.notices(
            adapter.create_event(await adapter.convert_message(joined))
        )
        self.assertFalse(self.plugin.review.pending)
        self.assertEqual(
            self.plugin.router.queue.get(ticket, 10001, 12345, "join")[0], "joined"
        )
        self.assertEqual(len(sent), 1)

    async def test_group_owner_grant_manage_and_leave_via_adapter(self):
        scope = "10001:12345"
        self.cfg.update(dry_run=False)

        async def member_info(action, **kw):
            self.assertEqual(action, "get_group_member_info")
            self.assertEqual(kw["self_id"], 10001)
            return dict(kw, role={10002: "owner", 10003: "member"}[kw["user_id"]])

        self.api.side_effect = member_info

        async def command(actor, mid, word, mention=False):
            parts = [
                dict(type="at", data={"qq": "10001"}),
                dict(type="text", data={"text": " " + word + " "}),
            ]
            if mention:
                parts.append(dict(type="at", data={"qq": "10003"}))
            ev = self.event(parts)
            ev.message_obj.sender.user_id = str(actor)
            ev.message_obj.message_id = str(mid)
            replies = [r async for r in self.plugin.assistant(ev)]
            self.assertTrue(ev.is_stopped())
            return replies[0].chain[0].text

        self.assertIn("已添加", await command(10002, 500, "添加机器人管理员", True))
        self.assertIn("已开启", await command(10003, 501, "开启群聊统计"))
        self.cfg["action_deny"] = [scope + ":10003:stats_switch"]
        self.assertIn("无法设置", await command(10003, 502, "关闭群聊统计"))
        self.cfg["action_deny"] = []
        adapter = object.__new__(AiocqhttpAdapter)
        adapter.metadata = SimpleNamespace(name="aiocqhttp", id="local")
        adapter.bot = SimpleNamespace(api=SimpleNamespace(call_action=self.api))
        left = Event(
            dict(
                post_type="notice",
                notice_type="group_decrease",
                sub_type="leave",
                self_id=10001,
                group_id=12345,
                user_id=10003,
                operator_id=10003,
            )
        )
        await self.plugin.notices(
            adapter.create_event(await adapter.convert_message(left))
        )
        self.assertFalse(self.plugin.store.admins.grant(scope, 10003))
        self.assertIn("仅本群", await command(10003, 503, "关闭群聊统计"))
        self.assertTrue(self.plugin.store.config(scope)["stats"])
        self.ctx.llm_generate.assert_not_called()

    async def test_quote_from_review_group(self):
        self.cfg.update(dry_run=False, auto_groups=["10001:12345"])
        self.plugin.store.save(
            "10001:12345", 0, dict(join_mode="manual", review_group="88888")
        )

        async def send(action, **params):
            if action == "send_group_msg":
                return {"message_id": 717}
            if action == "set_group_add_request":
                return {}
            return await self.call(action, **params)

        self.api.side_effect = send
        await self.plugin.review.receive(
            self.api, 10001, 12345, 10003, "opaque", "hello"
        )
        event = self.event(
            [
                dict(type="reply", data={"id": "717"}),
                dict(type="text", data={"text": "通过"}),
            ]
        )
        event.message_obj.group_id = "88888"
        replies = [r async for r in self.plugin.assistant(event)]
        self.assertIn("已通过", replies[0].chain[0].text)
        self.assertTrue(event.is_stopped())
        self.ctx.llm_generate.assert_not_called()

    async def test_direct(self):
        event = self.event(
            [
                dict(type="at", data={"qq": "10001"}),
                dict(type="text", data={"text": "禁言"}),
                dict(type="at", data={"qq": "10003"}),
                dict(type="text", data={"text": "10分钟"}),
            ]
        )
        replies = [r async for r in self.plugin.assistant(event)]
        self.assertIn("模拟", replies[0].chain[0].text)
        self.assertTrue(event.is_stopped())
        self.assertEqual(self.api.await_count, 3)
        self.assertTrue(
            all(x.kwargs["self_id"] == 10001 for x in self.api.await_args_list)
        )
        self.ctx.llm_generate.assert_not_called()

    async def test_adapter_converts_message_and_routes_saved_client(self):
        adapter = object.__new__(AiocqhttpAdapter)
        adapter.metadata = SimpleNamespace(name="aiocqhttp", id="local")
        adapter.bot = SimpleNamespace(
            api=SimpleNamespace(call_action=self.api),
            call_action=AsyncMock(return_value={"card": "测试成员"}),
        )
        raw = Event(
            dict(
                self_id=10001,
                group_id=12345,
                post_type="message",
                message_type="group",
                sender=dict(user_id=10002, card="管理员"),
                user_id=10002,
                message_id=372,
                message=[
                    dict(type="at", data={"qq": "10001"}),
                    dict(type="text", data={"text": " 禁言 "}),
                    dict(type="at", data={"qq": "10003"}),
                    dict(type="text", data={"text": " 10分钟"}),
                ],
            )
        )
        event = adapter.create_event(await adapter.convert_message(raw))
        replies = [r async for r in self.plugin.assistant(event)]
        self.assertIn("模拟", replies[0].chain[0].text)
        self.api.side_effect = None
        self.api.return_value = [dict(group_id=12345, group_name="已同步")]
        result = await self.plugin.panel.action(dict(action="sync", scope="*"))
        self.api.assert_awaited_with("get_group_list", self_id=10001)
        self.assertEqual(result["groups"]["10001:12345"]["name"], "已同步")

    async def test_adapter_join_event_approves_from_correct_account(self):
        self.cfg.update(dry_run=False, auto_groups=["10001:12345"])
        self.plugin.store.save(
            "10001:12345", 0, dict(join_mode="rules", join_allow=["同意群规"])
        )
        adapter = object.__new__(AiocqhttpAdapter)
        adapter.metadata = SimpleNamespace(name="aiocqhttp", id="local")
        adapter.bot = SimpleNamespace(api=SimpleNamespace(call_action=self.api))
        raw = Event(
            dict(
                post_type="request",
                request_type="group",
                sub_type="add",
                flag="test",
                self_id=10001,
                group_id=12345,
                user_id=10003,
                comment="同意群规",
            )
        )

        async def send(action, **params):
            if action == "set_group_add_request":
                return {}
            return await self.call(action, **params)

        self.api.side_effect = send
        event = adapter.create_event(await adapter.convert_message(raw))
        await self.plugin.notices(event)
        await self.plugin.notices(event)
        decisions = [
            x for x in self.api.await_args_list if x.args[0] == "set_group_add_request"
        ]
        self.assertEqual(len(decisions), 1)
        self.assertEqual(decisions[0].kwargs["self_id"], 10001)
        self.assertTrue(decisions[0].kwargs["approve"])
        self.ctx.llm_generate.assert_not_called()

    async def test_adapter_welcome_uses_correct_group_and_account(self):
        self.cfg.update(
            dry_run=False,
            enabled_groups=["10001:12345", "10001:12346"],
            auto_groups=["10001:12345", "10001:12346"],
        )
        self.plugin.store.save("10001:12345", 0, {"welcome": "一群欢迎 {提及}"})
        self.plugin.store.save("10001:12346", 0, {"welcome": "二群欢迎 {qq}"})
        adapter = object.__new__(AiocqhttpAdapter)
        adapter.metadata = SimpleNamespace(name="aiocqhttp", id="local")
        adapter.bot = SimpleNamespace(api=SimpleNamespace(call_action=self.api))
        self.api.side_effect = None
        self.api.return_value = {"message_id": 100}
        for gid in (12345, 12345, 12346, 99999):
            raw = Event(
                dict(
                    post_type="notice",
                    notice_type="group_increase",
                    sub_type="approve",
                    self_id=10001,
                    group_id=gid,
                    operator_id=10002,
                    user_id=10003,
                    time=123456,
                )
            )
            event = adapter.create_event(await adapter.convert_message(raw))
            await self.plugin.notices(event)
        calls = self.api.await_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual([c.args[0] for c in calls], ["send_group_msg"] * 2)
        self.assertEqual([c.kwargs["self_id"] for c in calls], [10001, 10001])
        self.assertEqual([c.kwargs["group_id"] for c in calls], [12345, 12346])
        self.assertEqual(
            calls[0].kwargs["message"],
            [
                {"type": "text", "data": {"text": "一群欢迎 "}},
                {"type": "at", "data": {"qq": "10003"}},
            ],
        )
        self.assertEqual(calls[1].kwargs["message"], "二群欢迎 10003")
        self.assertTrue(calls[1].kwargs["auto_escape"])
        self.ctx.llm_generate.assert_not_called()

    async def test_ignore(self):
        event = self.event([dict(type="text", data={"text": "随便聊聊"})])
        self.assertFalse([r async for r in self.plugin.assistant(event)])
        self.assertFalse(event.is_stopped())
        self.api.assert_not_awaited()

    async def test_unrelated_receipts_do_not_consume_chat(self):
        event = self.event(
            [
                dict(type="at", data={"qq": "10001"}),
                dict(type="text", data={"text": "通过 123456789012"}),
            ]
        )
        event.message_obj.group_id = "54321"
        self.assertFalse([r async for r in self.plugin.assistant(event)])
        self.assertFalse(event.is_stopped())
        event.message_obj.group_id = ""
        event.message_obj.type = MessageType.FRIEND_MESSAGE
        event.message_obj.raw_message["message_type"] = "private"
        event.message_str = "拒绝 123456789012"
        self.assertFalse([r async for r in self.plugin.private_command(event)])
        self.assertFalse(event.is_stopped())
        self.api.assert_not_awaited()

    async def test_routes(self):
        self.assertEqual(self.ctx.register_web_api.call_count, 2)
        self.assertIn("10001:12345", self.plugin.panel.state()["groups"])

    async def test_terminate_only_own_routes(self):
        worker = self.plugin.worker
        await self.plugin.initialize()
        self.assertIs(worker, self.plugin.worker)
        other = ("/other/state", AsyncMock(), ["GET"], "其他插件")
        self.ctx.registered_web_apis = [
            other,
            *(x.args for x in self.ctx.register_web_api.call_args_list),
        ]
        await self.plugin.terminate()
        self.assertTrue(worker.cancelled())
        self.assertEqual(self.ctx.registered_web_apis, [other])
        self.assertEqual((await self.plugin.state()).status_code, 503)

    def test_reports(self):
        from astrbot_plugin_qgroup_manager.reports import render

        with tempfile.TemporaryDirectory() as folder:
            path = Path(render("发言日榜", folder, "pdf"))
            self.assertTrue(path.read_bytes().startswith(b"%PDF"))
            if Path("C:/Windows/Fonts/msyh.ttc").exists():
                self.assertTrue(
                    Path(render("发言日榜", folder, "png"))
                    .read_bytes()
                    .startswith(b"\x89PNG")
                )
