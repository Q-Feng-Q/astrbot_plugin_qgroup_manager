import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager.mentions import parse, segments


class At:
    def __init__(self, qq):
        self.qq = qq


class Plain:
    def __init__(self, text):
        self.text = text


class Mentions(unittest.TestCase):
    def read(self, *chain, raw=None, **cfg):
        event = SimpleNamespace(
            message_obj=SimpleNamespace(raw_message=raw), get_messages=lambda: chain
        )
        return parse(segments(event, At, Plain), 10001, cfg)

    def test_both_orders(self):
        for chain in (
            (Plain("禁言"), At(10002), Plain("10分钟")),
            (Plain(" 禁言 10分钟 "), At("10002")),
        ):
            self.assertEqual(self.read(At(10001), *chain), ["禁言", "10002", "10分钟"])

    def test_raw_before_normalized(self):
        raw = {
            "message": [
                {"type": "at", "data": {"qq": "10001"}},
                {"type": "text", "data": {"text": "解禁"}},
                {"type": "at", "data": {"qq": 10002}},
            ]
        }
        self.assertEqual(self.read(Plain("解禁"), raw=raw), ["解禁", "10002"])
        raw["message"].insert(0, {"type": "reply", "data": {"id": 1}})
        self.assertIsNone(self.read(At(10001), Plain("解禁 10002"), raw=raw))

    def test_exact_target(self):
        self.assertEqual(
            self.read(Plain(" "), At(10001), Plain("查成员 10002")), ["查成员", "10002"]
        )
        self.assertEqual(
            self.read(At(10001), Plain("改名片"), At(10002), Plain("阿明")),
            ["改名片", "10002", "阿明"],
        )
        self.assertEqual(
            self.read(At(10001), Plain("闭麦 60"), At(10002), mute_aliases=["闭麦"]),
            ["闭麦", "10002", "60"],
        )

    def test_unaddressed(self):
        for start in (Plain("@机器人"), At(10002), object(), At("all")):
            self.assertIsNone(self.read(start, Plain("禁言 10002 60")))
        self.assertIsNone(self.read(Plain("禁言 10002 60"), At(10001)))
        self.assertIsNone(self.read(At(10001), Plain("/禁言 10002 60")))

    def test_wake_word_needs_a_separator_and_an_exact_command(self):
        for word, parts, expected in (
            ("小七", [("text", "小七，踢人 "), ("at", "10002")], ["踢人", "10002"]),
            (
                "小七",
                [("text", "小七,禁言"), ("at", "10002"), ("text", "2分钟")],
                ["禁言", "10002", "2分钟"],
            ),
            (
                "小七",
                [("text", " 小"), ("text", "七 ： 禁言 2分钟 "), ("at", "10002")],
                ["禁言", "10002", "2分钟"],
            ),
            ("阿鱼", [("text", "阿鱼 踢人 小明")], ["踢人", "小明"]),
            ("阿鱼，", [("text", "阿鱼，踢人状态")], ["踢人状态"]),
            ("小七", [("text", "小七：选 2")], ["选", "2"]),
            ("小七", [("text", "小七，闭麦 10002 30秒")], ["闭麦", "10002", "30秒"]),
        ):
            with self.subTest(parts=parts):
                self.assertEqual(
                    parse(parts, 10001, dict(mute_aliases=["闭麦"]), wake_prefix=word),
                    expected,
                )
        self.assertEqual(
            self.read(At(10001), Plain("，踢人"), At(10002)), ["踢人", "10002"]
        )

    def test_plain_chat_and_invalid_targets_are_not_wake_word_commands(self):
        target = ("at", "10002")
        for word, parts in (
            ("", [("text", "小七，踢人 "), target]),
            ("阿鱼", [("text", "小七，踢人 "), target]),
            ("小七", [("text", "群里说小七，踢人 "), target]),
            ("小七", [("text", "小七号，踢人 "), target]),
            ("小七", [("text", "小七，踢人吗 "), target]),
            ("小七", [("text", "小七，看看 "), target]),
            ("小七", [("text", "小七，/踢人 "), target]),
            ("小七", [("reply", "234"), ("text", "小七，踢人 "), target]),
            ("小七", [target, ("text", "小七，踢人 10003")]),
            ("小七", [("text", "小七，踢人 "), target, ("at", "10003")]),
            ("小七", [("text", "小七，踢人 "), ("at", "all")]),
            ("小七", [("text", "小七，踢人 "), ("at", "10001")]),
            ("/", [("text", "/ 踢人 "), target]),
            ("@小七", [("text", "@小七 踢人 "), target]),
        ):
            with self.subTest(parts=parts):
                self.assertIsNone(
                    parse(
                        parts,
                        10001,
                        dict(fallback_provider="test"),
                        wake_prefix=word,
                        manual=True,
                    )
                )

    def test_chat_passes(self):
        for text in ("早上好", "今天吃什么", "帮忙看看这张图", " "):
            self.assertIsNone(
                self.read(At(10001), Plain(text), fallback_provider="test")
            )
        self.assertIsNone(self.read(At(10001), Plain("你好"), At(10002)))

    def test_target_protection(self):
        for tail in ((At("all"),), (At(10001),), (At(10002), At(10003)), (object(),)):
            self.assertIsNone(self.read(At(10001), Plain("解禁"), *tail))

    def test_approval_and_help(self):
        for text in ("批准 123456abcdef", "帮助", "状态", "全群禁言 维护"):
            self.assertEqual(self.read(At(10001), Plain(text)), text.split())

    def test_fallback(self):
        self.assertEqual(
            self.read(
                At(10001),
                Plain("安静"),
                At(10002),
                Plain("5分钟"),
                fallback_provider="model",
            ),
            ["安静", "10002", "5分钟"],
        )

    def test_names(self):
        self.assertEqual(
            self.read(At(10001), Plain("禁言 张 三 60")), ["禁言", "张 三", "60"]
        )
        self.assertEqual(self.read(At(10001), Plain("选 2")), ["选", "2"])
        self.assertEqual(self.read(At(10001), Plain("取消选择")), ["取消选择"])
