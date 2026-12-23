"""安装 AstrBot 4.30.5 后运行，全部数据只写临时目录。"""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    import astrbot  # noqa: F401
except ImportError:
    raise unittest.SkipTest("未安装 AstrBot")
from aiocqhttp import Event
from astrbot.api.platform import AstrBotMessage, MessageMember, MessageType
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
    AiocqhttpMessageEvent,
)
from astrbot_plugin_qgroup_manager import main


class Framework(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctx = MagicMock()
        self.cfg = {"enabled_groups": ["10001:12345"], "emergency_stop": False}
        with patch.object(main, "get_astrbot_data_path", return_value=tmp.name):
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
        self.ctx.llm_generate.assert_not_called()

    async def test_ignore(self):
        event = self.event([dict(type="text", data={"text": "随便聊聊"})])
        self.assertFalse([r async for r in self.plugin.assistant(event)])
        self.assertFalse(event.is_stopped())
        self.api.assert_not_awaited()

    async def test_routes(self):
        self.assertEqual(self.ctx.register_web_api.call_count, 2)
        self.assertIn("10001:12345", self.plugin.panel.state()["groups"])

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
