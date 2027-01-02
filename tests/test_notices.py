"""隔离 OneBot 回包，检查来源群、审核会话和异常分支的实际消息。"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager.community import Community, validate
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.notices import PRESETS
from astrbot_plugin_qgroup_manager.onebot import OneBot
from astrbot_plugin_qgroup_manager.review import Review
from astrbot_plugin_qgroup_manager.routing import Router
from astrbot_plugin_qgroup_manager.semantics import Semantic


class NoticesTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.manager = Manager(root / "audit.db")
        self.store = Community(root / "community.db")
        self.scope = "10001:12345"
        self.config = dict(
            enabled_groups=[self.scope],
            auto_groups=[self.scope],
            message_groups=[self.scope],
            emergency_stop=False,
            dry_run=False,
        )
        self.review = Review(self.store, self.manager, self.config)
        self.router = self.manager.router = self.review.router = self.store.router = (
            Router(self)
        )
        self.calls = []
        self.member_queries = []
        self.failures = set()
        self.roles = {10001: "admin", 10002: "owner", 10003: "member", 10004: "member"}

    def configure(self, **options):
        rev, values = self.store.current(self.scope)
        self.store.save(self.scope, rev, values | options)

    async def call(self, action, **params):
        if action in self.failures:
            return {"retcode": 100, "status": "failed"}
        if action == "get_group_member_info":
            self.member_queries.append(params["user_id"])
            return dict(
                params, role=self.roles[params["user_id"]], card="小明", nickname="昵称"
            )
        if action == "get_stranger_info":
            return dict(params, nickname="路人")
        self.calls.append((action, params))
        return {"message_id": len(self.calls)}

    async def membership(self, field="welcome", stamp=500):
        await self.store.changed_membership(
            OneBot(self.call, 12345),
            self.manager,
            self.config,
            10001,
            10003,
            field,
            stamp,
        )

    async def message(self, mid=1, uid=10003, text="私下交易"):
        await self.store.process(self.call, self.config, 10001, 12345, uid, mid, text)

    def group_messages(self):
        result = []
        for action, params in self.calls:
            if action != "send_group_msg" or params["group_id"] != 12345:
                continue
            data = params["message"]
            if isinstance(data, list):
                data = "".join(
                    "@" + item["data"]["qq"]
                    if item["type"] == "at"
                    else item["data"]["text"]
                    for item in data
                )
            else:
                self.assertTrue(params["auto_escape"])
            result.append(data)
        return result

    async def test_newcomer_single_at_and_no_replay(self):
        self.configure(
            welcome="欢迎 {提及} {昵称} 加入 {群号}",
            newcomer=65,
            newcomer_notice="{提及} 请等待 {禁言时长}",
        )
        await self.membership()
        await self.membership()
        self.assertEqual(
            [a for a, _ in self.calls], ["set_group_ban", "send_group_msg"]
        )
        self.assertEqual(
            self.group_messages(),
            ["欢迎 @10003 小明 加入 12345\n小明 请等待 1 分钟5 秒"],
        )

    async def test_no_mute_no_false_newcomer_message(self):
        self.configure(**PRESETS, newcomer=65)
        self.failures.add("set_group_ban")
        await self.membership()
        self.assertEqual(len(self.group_messages()), 1)
        self.assertIn("欢迎 @10003", self.group_messages()[0])
        self.assertNotIn("等待", self.group_messages()[0])

    async def test_mute_override_does_not_disable_welcome(self):
        self.configure(**PRESETS, newcomer=60)
        self.config["overrides"] = [
            json.dumps(dict(bot="10001", group="12345", operation="mute", dry_run=True))
        ]
        await self.membership()
        self.assertEqual([a for a, _ in self.calls], ["send_group_msg"])
        self.assertIn("欢迎 @10003", self.group_messages()[0])
        self.assertNotIn("等待", self.group_messages()[0])

    async def test_migration_preserves_old_groups_and_not_new_ones(self):
        previous = dict(welcome="欢迎 {qq}", farewell="{昵称} 离群", stats=True)
        with self.store.db() as db:
            db.execute("INSERT INTO settings VALUES('*',1,?)", (json.dumps(previous),))
        self.store.save("10001:22222", 0, dict(welcome="独立文案", farewell=""))
        self.store.migrate_notices([self.scope])
        self.store.migrate_notices([self.scope, "10001:33333"])
        self.assertEqual(self.store.current("*"), (2, {"stats": True}))
        self.assertEqual(self.store.current(self.scope)[0], 1)
        self.assertEqual(self.store.config("10001:22222")["welcome"], "独立文案")
        self.assertFalse(self.store.config("10001:22222")["farewell"])
        self.assertFalse(self.store.config("10001:33333")["welcome"])
        self.assertTrue(self.store.config("10001:33333")["stats"])
        self.assertEqual(self.store.snapshot([])["*"]["history"][-1][1], previous)
        self.configure(welcome_enabled=False)
        await self.membership()
        await self.membership("farewell")
        self.configure(welcome_enabled=True)
        await self.membership(stamp=None)
        await self.membership(stamp=None)
        self.failures.add("get_stranger_info")
        await self.membership("farewell", 501)
        self.assertEqual(
            self.group_messages(), ["路人 离群", "欢迎 10003", "10003 离群"]
        )

    async def test_independent_per_group_and_per_account(self):
        self.configure(
            welcome="一群欢迎 {qq}", warning_notice="一群提醒", words=["交易"]
        )
        second = "10001:67890"
        self.store.save(
            second,
            0,
            dict(
                welcome="二群欢迎 {昵称}",
                warning_notice="二群提醒",
                words=["交易"],
                notice_cooldown=180,
            ),
        )
        self.config.update(
            enabled_groups=[self.scope, second], auto_groups=[self.scope, second]
        )
        for gid in (12345, 67890):
            await self.store.changed_membership(
                OneBot(self.call, gid),
                self.manager,
                self.config,
                10001,
                10003,
                "welcome",
                1000,
            )
            await self.store.process(
                self.call, self.config, 10001, gid, 10003, 90, "私下交易"
            )
        self.assertEqual(
            [
                (p["group_id"], p["message"])
                for action, p in self.calls
                if action == "send_group_msg"
            ],
            [
                (12345, "一群欢迎 10003"),
                (12345, "一群提醒"),
                (67890, "二群欢迎 小明"),
                (67890, "二群提醒"),
            ],
        )
        self.assertEqual(self.store.config(self.scope)["notice_cooldown"], 30)
        self.assertEqual(self.store.config(second)["notice_cooldown"], 180)
        self.assertFalse(self.store.config("10002:12345")["welcome"])
        for key, value in (
            ("welcome", "统一"),
            ("warning_notice_enabled", False),
            ("notice_cooldown", 50),
            ("join_result_notice", True),
        ):
            with self.assertRaises(ValueError):
                self.store.save("*", 0, {key: value})

    async def test_warning_limit_does_not_hide_success(self):
        self.configure(
            **PRESETS | {"penalty_notice": "{提及} 第{违规次数}次，{处理结果}"},
            words=["私下"],
            repeat=3,
            punish=True,
            recall=True,
        )
        for mid in (1, 1, 2, 3, 4):
            await self.message(mid)
        messages = self.group_messages()
        self.assertEqual(len(messages), 2)
        self.assertIn("使用群内限制词", messages[0])
        self.assertIn("累计 3 次", messages[0])
        self.assertNotIn("私下", messages[0])
        self.assertEqual(messages[1], "@10003 第3次，已撤回消息并禁言 1 分钟")
        self.assertEqual(sum(k == "set_group_ban" for k, _ in self.calls), 1)

    async def test_warning_only_exempts_admin_and_is_per_user(self):
        self.configure(warning_notice="{提及} {违规次数}", words=["交易"])
        for mid, uid in enumerate((10002, 10003, 10003, 10004), 1):
            await self.message(mid, uid)
        self.assertEqual(self.group_messages(), ["@10003 1", "@10004 1"])
        self.assertEqual(self.member_queries, [10002, 10003, 10004])
        self.assertTrue(all(action == "send_group_msg" for action, _ in self.calls))

    async def test_partial_success_uses_group_specific_outcome_template(self):
        self.configure(
            words=["交易"],
            recall=True,
            punish=True,
            penalty_notice="本群提醒 · {昵称} 的消息违反群规，{处理结果}。",
        )
        self.failures.add("set_group_ban")
        await self.message()
        self.assertEqual(
            self.group_messages(), ["本群提醒 · 小明 的消息违反群规，已撤回消息。"]
        )

    async def test_warning_expiry_keeps_the_real_count(self):
        from unittest.mock import patch

        self.configure(
            words=["交易"], warning_notice="{违规次数} 次", notice_cooldown=5
        )
        with patch("astrbot_plugin_qgroup_manager.notices.time") as clock:
            clock.monotonic.side_effect = [100, 104, 105]
            for mid in (1, 2, 3):
                await self.message(mid)
        self.assertEqual(self.group_messages(), ["1 次", "3 次"])

    async def test_custom_values_are_not_qq_actions(self):
        self.configure(welcome="{昵称}，你好 {提及}")
        original = self.call

        async def named(action, **params):
            info = await original(action, **params)
            if action == "get_group_member_info":
                info["card"] = "[CQ:at,qq=all]{提及}"
            return info

        self.call = named
        await self.membership()
        data = self.calls[-1][1]["message"]
        self.assertEqual(
            [p["data"]["qq"] for p in data if p["type"] == "at"], ["10003"]
        )
        self.assertNotIn("[CQ:", self.group_messages()[0])

    async def test_recall_only_does_not_claim_ban_or_add_mention(self):
        self.configure(
            words=["交易"],
            recall=True,
            punish=True,
            penalty_notice="{昵称} 已禁言 {禁言时长}",
        )
        self.failures.add("set_group_ban")
        await self.message()
        self.assertEqual(self.group_messages(), ["小明 因使用群内限制词，已撤回消息。"])

    async def test_mute_only_does_not_claim_recall(self):
        self.configure(
            words=["交易"],
            recall=True,
            punish=True,
            penalty_notice="{提及} 已撤回并禁言",
        )
        self.failures.add("delete_msg")
        await self.message()
        self.assertEqual(
            self.group_messages(), ["@10003 因使用群内限制词，已禁言 1 分钟。"]
        )

    async def test_unconfirmed_and_observe_silent(self):
        self.configure(**PRESETS, words=["交易"], recall=True, punish=True)
        self.failures.update(("set_group_ban", "delete_msg"))
        await self.message()
        self.configure(words=[], flood=2, behavior_action="observe")
        await self.message(2, 10004)
        await self.message(3, 10004)
        self.assertFalse(self.group_messages())

    async def test_disabled_scopes_and_stop_are_silent(self):
        self.configure(**PRESETS, words=["交易"], punish=True, newcomer=30)
        for mid, override in enumerate(
            (
                {"dry_run": True},
                {"emergency_stop": True},
                {"auto_groups": []},
                {"enabled_groups": []},
                {"enabled_groups": [self.scope, "10002:12345"]},
            ),
            1,
        ):
            old = dict(self.config)
            self.config.update(override)
            await self.membership(stamp=mid)
            await self.message(mid)
            self.config.update(old)
        self.assertFalse(self.calls)

    async def test_revoked_during_name_lookup(self):
        self.configure(welcome="欢迎 {昵称}")
        original = self.call

        async def revoke(action, **params):
            self.config["auto_groups"] = []
            return await original(action, **params)

        self.call = revoke
        await self.membership()
        self.assertFalse(self.calls)

    async def test_private_join_results_match_layer_and_no_new_ticket(self):
        self.configure(
            join_mode="rules",
            join_allow=["同意群规"],
            join_result_notice=True,
            join_llm_rules=["拒绝：商业引流"],
            review_group="88888",
            review_users=["10002", "10004"],
            welcome="欢迎 {提及}",
        )
        self.config.update(semantic_groups=[self.scope], fallback_provider="mock")
        llm = AsyncMock(return_value=SimpleNamespace(completion_text="1"))
        self.review.semantic = Semantic(
            self.store, SimpleNamespace(llm_generate=llm), self.config
        )
        await self.review.receive(
            self.call, 10001, 12345, 10003, "request-a", "同意群规"
        )
        llm.assert_not_awaited()
        await self.review.receive(
            self.call, 10001, 12345, 10004, "request-b", "申请测试"
        )
        llm.assert_awaited_once()
        self.assertFalse(self.group_messages())
        self.assertFalse(self.review.pending)
        messages = [p for action, p in self.calls if action.startswith("send_")]
        self.assertEqual(len(messages), 4)
        for index, params in enumerate(messages):
            self.assertIn(
                params.get("group_id") or params.get("user_id"), (88888, 10002)
            )
            body = params["message"]
            self.assertIn("路人（QQ ", body)
            self.assertIn(
                "入群申请　" + ("同意群规" if index < 2 else "申请测试"), body
            )
            self.assertIn(
                "命中硬规则「通过回答」第 1 条\n已通过入群。"
                if index < 2
                else "群助手判断拒绝。",
                body,
            )
            for excluded in ("request-", "批准", "商业引流", "LLM", "15 分钟"):
                self.assertNotIn(excluded, body)
        with self.store.db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM routes").fetchone())
            self.assertFalse(db.execute("SELECT 1 FROM review_quotes").fetchone())
        await self.membership()
        self.assertEqual(self.group_messages(), ["欢迎 @10003"])

    async def test_manual_result_skips_reply_destination(self):
        self.configure(
            join_mode="manual",
            join_result_notice=True,
            review_group="88888",
            review_users=["10002"],
        )
        await self.review.receive(self.call, 10001, 12345, 10003, "request-c", "请通过")
        key = next(iter(self.review.pending))
        self.calls.clear()
        result = await self.router.handle(
            self.call, 10001, 88888, 10002, ["批准", key], 123
        )
        self.assertEqual(result, "已通过入群")
        self.assertEqual(
            [k for k, _ in self.calls], ["set_group_add_request", "send_private_msg"]
        )
        self.assertIn("人工复核", self.calls[-1][1]["message"])
        self.assertIn("路人（QQ 10003）", self.calls[-1][1]["message"])
        self.assertIn("入群申请　请通过", self.calls[-1][1]["message"])

    async def test_unconfirmed_join_does_not_report_success(self):
        self.configure(
            join_mode="rules",
            join_allow=["是"],
            join_result_notice=True,
            review_group="88888",
        )
        self.failures.add("set_group_add_request")
        await self.review.receive(self.call, 10001, 12345, 10003, "request-d", "是")
        self.assertFalse(self.calls)

    def test_invalid_settings(self):
        for options in (
            {"notice_cooldown": 4},
            {"notice_cooldown": 301},
            {"warning_notice": "字" * 301},
            {"welcome_enabled": "true"},
        ):
            with self.assertRaises(ValueError):
                validate(options)
