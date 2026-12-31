"""使用真实的本地存储与消息组件，检查审核和调试设置。无协议端调用。"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager.community import Community, fallback, validate
from astrbot_plugin_qgroup_manager.delivery import (
    PLUGIN_LABEL,
    debugging,
    destinations,
    has_review,
    review_mode,
    tag_message,
    tag_result,
    tagged_params,
)
from astrbot_plugin_qgroup_manager.review import join_policy
from astrbot_plugin_qgroup_manager.routing import review_text

BOT, GROUP = 10001, 12345
A = f"{BOT}:{GROUP}"
B = f"{BOT}:23456"


class ReviewDelivery(unittest.TestCase):
    def test_default_is_current_group_with_no_private_messages(self):
        for cfg in ({}, validate({}), {"review_group": "", "review_users": []}):
            self.assertTrue(has_review(cfg))
            self.assertEqual(review_mode(cfg), "current")
            self.assertEqual(destinations(cfg, BOT, GROUP), {-GROUP})
        self.assertEqual(fallback(validate({}), "join"), "human")
        self.assertEqual(fallback(validate({"join_human": False}), "join"), "ignore")

    def test_old_routes_are_preserved(self):
        cases = (
            ({"review_group": "23456"}, {-23456}),
            ({"review_group": "12345"}, {-GROUP}),
            ({"review_users": ["55555"]}, {55555}),
            ({"review_group": "23456", "review_users": ["55555"]}, {-23456, 55555}),
        )
        for cfg, expected in cases:
            with self.subTest(cfg=cfg):
                self.assertEqual(destinations(cfg, BOT, GROUP), expected)
                self.assertEqual(destinations(validate(cfg), BOT, GROUP), expected)

    def test_explicit_route_overrides_legacy_fields(self):
        cfg = {"review_group": "23456", "review_users": ["34567", "45678"]}
        for mode, expected in [
            ("current", {-GROUP, 34567, 45678}),
            ("custom", {-23456, 34567, 45678}),
            ("none", {34567, 45678}),
        ]:
            self.assertEqual(
                destinations(validate(dict(cfg, review_mode=mode)), BOT, GROUP),
                expected,
            )
        silent = validate(dict(cfg, review_mode="none", review_users=[]))
        self.assertFalse(has_review(silent))
        self.assertEqual(destinations(silent, BOT, GROUP), set())
        self.assertEqual(fallback(silent, "message"), "allow")
        self.assertEqual(fallback(silent, "join"), "ignore")

    def test_source_chat_only_receives_safe_summary(self):
        detail = "待审核正文不应回到来源群"
        for kind in (
            "join",
            "join_result",
            "appeal",
            "risk",
            "command",
            "message",
            "card",
        ):
            with self.subTest(kind=kind):
                for public in (None, "安全摘要"):
                    output = review_text(
                        kind, GROUP, -GROUP, "abcde12345", detail, public
                    )
                    self.assertNotIn(detail, output)
                    if public:
                        self.assertIn(public, output)
                    if kind != "join_result":
                        self.assertIn("@机器人 ", output)
                        self.assertIn("abcde12345", output)
                        action = {
                            "appeal": "处理申诉",
                            "message": "违规",
                            "join": "通过",
                        }.get(kind, "批准")
                        self.assertIn(f"@机器人 {action} abcde12345", output)
                        self.assertEqual(output.count("忽略"), int(kind != "appeal"))
                for dest in (-23456, 34567):
                    output = review_text(
                        kind, GROUP, dest, "abcde12345", detail, "安全摘要"
                    )
                    self.assertIn(detail, output)
                    self.assertIn(str(GROUP), output)
                    if dest > 0:
                        self.assertNotIn("@机器人", output)


class DebugSettings(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Community(Path(directory.name) / "community.db")

    def test_scope_and_validation(self):
        for scope, cfg in [
            ("*", {"debug_mode": True}),
            ("*", {"review_mode": "current"}),
            (A, {"debug_mode": 1}),
            (A, {"review_mode": "custom"}),
            (A, {"review_mode": "unknown"}),
            (A, {"review_users": [str(BOT)]}),
        ]:
            with self.subTest(scope=scope, cfg=cfg), self.assertRaises(ValueError):
                self.store.save(scope, 0, cfg)
        self.store.save(A, 0, {"review_group": str(GROUP), "debug_mode": True})
        self.assertTrue(debugging(self.store, BOT, GROUP))
        self.assertFalse(debugging(self.store, BOT, 23456))
        self.assertFalse(debugging(self.store, BOT + 1, GROUP))
        self.assertFalse(debugging(self.store, BOT, 0, None))
        self.assertNotIn("history", self.store.snapshot([A], include_history=False)[A])

    def test_debug_does_not_expire_pending_work(self):
        previous = self.store.config(A)
        self.store.save(A, 0, {"debug_mode": True})
        self.assertTrue(self.store.unchanged(A, previous))
        self.assertEqual(join_policy(self.store.config(A)), join_policy(previous))
        for rev, change in enumerate(
            [
                {"review_mode": "none"},
                {"message_human": False},
                {"punish": True},
                {"join_mode": "manual"},
            ],
            1,
        ):
            self.store.save(A, rev, change)
            self.assertFalse(self.store.unchanged(A, previous))

    def test_direct_messages_notices_and_review_forwarding(self):
        self.store.save(A, 0, {"debug_mode": True})
        text = {"message": "已完成", "group_id": 23456, "auto_escape": True}
        for action, src, params, key in [
            ("send_group_msg", GROUP, text, "message"),
            ("send_group_msg", 23456, dict(text, group_id=GROUP), "message"),
            (
                "send_private_msg",
                GROUP,
                dict(user_id=34567, message="已完成"),
                "message",
            ),
            (
                "_send_group_notice",
                GROUP,
                dict(group_id=GROUP, content="已完成", image="logo.png"),
                "content",
            ),
        ]:
            with self.subTest(action=action, src=src):
                actual = tagged_params(self.store, BOT, src, action, params)
                self.assertEqual(actual, params | {key: PLUGIN_LABEL + " 已完成"})
                self.assertEqual(
                    tagged_params(self.store, BOT, src, action, actual), actual
                )
                self.assertEqual(params[key], "已完成")
        self.assertIs(
            tagged_params(self.store, BOT, 23456, "send_group_msg", text), text
        )
        self.assertIs(
            tagged_params(self.store, BOT, GROUP, "set_group_ban", text), text
        )
        self.store.save(A, 1, {"debug_mode": False})
        self.assertIs(
            tagged_params(self.store, BOT, GROUP, "send_group_msg", text), text
        )

    def test_preserve_onebot_segments(self):
        at = {"type": "at", "data": {"qq": "34567"}}
        segment = {"type": "text", "data": {"text": "欢迎 "}}
        for original in (
            [at, segment],
            [segment, at],
            [{"type": "image", "data": {"file": "logo.png"}}],
        ):
            result = tag_message(original)
            self.assertTrue(result[0]["data"]["text"].startswith(PLUGIN_LABEL))
            self.assertEqual(result, tag_message(result))
            self.assertEqual(
                [x for x in original if x["type"] != "text"],
                [x for x in result if x["type"] != "text"],
            )
        self.assertEqual(segment["data"]["text"], "欢迎 ")

    def test_astrbot_text_and_images(self):
        try:
            import astrbot  # noqa: F401
        except ImportError:
            self.skipTest("未安装 AstrBot")
        from astrbot.api.message_components import At, Image, Plain
        from astrbot.core.message.message_event_result import MessageEventResult

        message = MessageEventResult().message("今日榜单")
        tag_result(tag_result(message))
        self.assertEqual(len(message.chain), 1)
        self.assertEqual(message.chain[0].text, PLUGIN_LABEL + " 今日榜单")
        for medium in (Image(file="logo.png"), At(qq="34567")):
            result = MessageEventResult(chain=[medium])
            tag_result(tag_result(result))
            self.assertEqual(len(result.chain), 2)
            self.assertIsInstance(result.chain[0], Plain)
            self.assertEqual(result.chain[0].text.strip(), PLUGIN_LABEL)
            self.assertIs(result.chain[1], medium)
        self.assertFalse(tag_result(MessageEventResult()).chain)
