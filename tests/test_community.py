import asyncio
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager import review_texts
from astrbot_plugin_qgroup_manager.community import TZ, Community, check, validate
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.review import Review


class Suite(unittest.IsolatedAsyncioTestCase):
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
            emergency_stop=False,
            dry_run=False,
        )
        self.review = Review(self.store, self.manager, self.config)
        self.panel = Panel(self)
        self.calls = []
        self.roles = {10001: "admin", 10002: "admin", 10003: "member", 10004: "owner"}

    async def call(self, action, **kw):
        if action == "get_group_member_info":
            return dict(kw, role=self.roles[kw["user_id"]])
        if action == "get_stranger_info":
            return dict(user_id=kw["user_id"], nickname="小林")
        self.calls.append((action, kw))

    async def message(self, text, uid=10002, mid=1):
        return await self.manager.handle(
            self.call, self.config, 10001, 12345, uid, False, text.split(), mid
        )

    async def test_dashboard_period(self):
        from astrbot_plugin_qgroup_manager.dashboard import snapshot

        now = datetime(2026, 2, 2, 0, 1, tzinfo=TZ)
        with self.store.db() as db:
            db.executemany(
                "INSERT INTO daily VALUES (?,?,?,?)",
                [
                    (self.scope, "2026-02-02", 10002, 4),
                    (self.scope, "2026-01-27", 10002, 6),
                    (self.scope, "2026-01-26", 10003, 20),
                    ("10001:55555", "2026-02-02", 10004, 77),
                ],
            )
        week = snapshot(self.store, self.scope, 7, now)
        self.assertEqual(week["top"], [(10002, 10)])
        self.assertEqual(len(week["daily"]), 7)
        month = snapshot(self.store, self.scope, 30, now)
        self.assertEqual((month["total"], month["active"]), (30, 2))
        with self.assertRaises(ValueError):
            await self.panel.action(dict(action="dashboard", scope=self.scope))

    async def test_kick(self):
        self.config["risk_permissions"] = [self.scope + ":kick"]
        reply = await self.message("踢人 10003 广告")
        key = re.search("[0-9a-f]{12}", reply)[0]
        await self.message("批准 " + key, 10002, 2)
        self.assertFalse(self.calls)
        await asyncio.gather(*(self.message("批准 " + key, 10004, n) for n in (3, 4)))
        self.assertEqual(
            self.calls,
            [
                (
                    "set_group_kick",
                    dict(group_id=12345, user_id=10003, reject_add_request=False),
                )
            ],
        )

    async def test_revoked(self):
        self.config["risk_permissions"] = [self.scope + ":blacklist"]
        reply = await self.message("拉黑 10003 广告")
        key = re.search("[0-9a-f]{12}", reply)[0]
        self.roles[10003] = "admin"
        await self.message("批准 " + key, 10004, 2)
        self.assertFalse(self.calls)

    async def test_group(self):
        self.config["risk_permissions"] = [self.scope + ":rename"]
        reply = await self.message("改群名 测试群")
        key = re.search("[0-9a-f]{12}", reply)[0]
        await self.message("批准 " + key, 10004, 2)
        self.assertEqual(self.calls[0][1]["group_name"], "测试群")

    async def test_disabled(self):
        for cmd in (
            "设管理员 10003 协助",
            "自禁 60",
            "提醒全体 活动",
            "发公告 测试",
            "踢人 10003 广告",
        ):
            await self.message(cmd)
        self.assertFalse(self.calls)

    async def test_selfmute(self):
        self.config["interaction_groups"] = [self.scope]
        await self.message("自禁 60", 10003)
        self.assertEqual(self.calls[0][1]["user_id"], 10003)

    def test_policy(self):
        self.store.save("*", 0, {"stats": True, "words": ["spam"]})
        self.store.save(self.scope, 0, {"night": "23:30-05:00"})
        cfg = self.store.config(self.scope)
        self.assertEqual(check(cfg, 1, "SPAM", 0, "12:00"), "word")
        for clock in ("00:00", "23:30"):
            self.assertEqual(check(cfg, 1, "", 0, clock), "night")
        self.assertEqual(check(cfg, 1, "", 0, "05:00"), "clear")
        self.assertRaises(ValueError, self.store.save, self.scope, 0, {})
        self.assertRaises(ValueError, validate, {"night": "25:00-12:00"})
        self.assertRaises(ValueError, validate, {"punish": 1})
        self.store.save(self.scope, 1, {})
        self.assertTrue(self.store.config(self.scope)["stats"])
        self.assertFalse(self.store.config(self.scope)["night"])

    def test_stats(self):
        now = datetime(2026, 1, 1, 0, 0, tzinfo=TZ)
        cfg = validate({"stats": True})
        for i, dt in enumerate((now - timedelta(seconds=5), now)):
            self.store.observe(self.scope, 10003, i, "", cfg, dt)
        self.store.observe(self.scope, 10003, 1, "", cfg, now)
        for period in ("日", "月", "年"):
            self.assertIn(
                "1次", self.store.report(self.scope, 10003, period, True, now)
            )
        self.assertIn("2次", self.store.report(self.scope, 10003, "总", True, now))

    async def test_flood(self):
        self.store.save(self.scope, 0, dict(flood=2, punish=True))
        for n in range(8):
            await self.store.process(
                self.call, self.config, 10001, 12345, 10003, n + 1, ""
            )
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0], "set_group_ban")

    async def test_protect(self):
        self.store.save(self.scope, 0, dict(words=["spam"], punish=True))
        await self.store.process(self.call, self.config, 10001, 12345, 10002, 1, "spam")
        self.config["dry_run"] = True
        await self.store.process(self.call, self.config, 10001, 12345, 10003, 2, "spam")
        self.assertFalse(self.calls)

    async def test_join(self):
        self.store.save(
            self.scope,
            0,
            dict(join_mode="rules", join_allow=["hello"], join_deny=["hell"]),
        )
        for _ in range(2):
            await self.review.receive(
                self.call, 10001, 12345, 10005, "example", "hello"
            )
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.calls[0][1]["approve"])

    async def test_manual(self):
        self.store.save(self.scope, 0, dict(join_mode="manual"))
        await self.review.receive(
            self.call, 10001, 12345, 10005, "private-example", "hello"
        )
        data = self.panel.state()
        self.assertNotIn("private-example", str(data))
        key = next(iter(self.review.pending))
        self.assertNotIn(key, str(data))
        for action in ("pass", "reject", "ignore"):
            with self.assertRaises(ValueError):
                await self.panel.action(dict(scope=self.scope, key=key, action=action))
        await asyncio.gather(
            self.review.decide(key, 10001, 12345, 10004, False, "pass"),
            self.review.decide(key, 10001, 12345, 10002, False, "reject"),
        )
        self.assertEqual(len(self.calls), 1)

    async def test_preview(self):
        result = await self.panel.action(
            dict(
                scope=self.scope,
                action="test",
                actor="10002",
                values={"words": ["ad"]},
                text="ad",
                clock="12:00",
                count=1,
            )
        )
        self.assertEqual(result["rule"], "word")
        self.assertFalse(self.calls)

    async def test_panel_invalid_config_is_private_and_fail_closed(self):
        self.setup_semantic("1")
        self.config.update(
            enabled_groups=[self.scope, "unparseable", None, self.scope, {}],
            fallback_provider="omitted-provider",
        )
        data = self.panel.state()
        self.assertNotIn("omitted-provider", str(data))
        self.assertNotIn("unparseable", str(data))
        self.assertEqual(data["checks"]["invalid"], [2, 3, 5])
        self.assertEqual(list(data["groups"]), ["*", self.scope])
        self.assertEqual(data["groups"][self.scope]["checks"]["policy"], "invalid")
        self.assertIn("配置无效", await self.message("状态"))
        await self.sample("交易")
        await self.message("禁言 10003 60")
        self.model.assert_not_awaited()
        self.assertFalse(self.calls)

    async def test_panel_detects_conflicts_even_when_stopped(self):
        self.config.update(
            enabled_groups=[self.scope, "10002:12345", "10001:54321"],
            emergency_stop=True,
        )
        data = self.panel.state()
        self.assertTrue(data["stop"])
        self.assertTrue(self.config["emergency_stop"])
        self.assertEqual(data["groups"][self.scope]["checks"]["policy"], "conflict")
        self.assertEqual(data["groups"]["10001:54321"]["checks"]["policy"], "enabled")
        self.assertFalse(data["groups"]["10001:54321"]["checks"]["auto"])
        self.assertFalse(self.calls)

    async def test_grants(self):
        self.config["delegates"] = [
            self.scope + ":10003:member",
            self.scope + ":10003:mute",
        ]
        self.assertIn("本群身份", await self.message("查成员 10002", 10003))
        await self.message("禁言 10002 1", 10003)
        self.assertFalse(self.calls)
        self.config["action_deny"] = [self.scope + ":10003:member"]
        self.assertNotIn("本群身份", await self.message("查成员 10002", 10003))

    async def test_file_guard(self):
        self.config.update(
            risk_permissions=[self.scope + ":upload"],
            asset_root="/media",
            asset_names=["test.png", "../x"],
        )
        self.assertNotIn("批准", await self.message("上传群文件 ../x"))
        answer = await self.message("上传群文件 test.png")
        key = re.search("[0-9a-f]{12}", answer)[0]
        await self.message("批准 " + key, 10004, 2)
        self.assertEqual(self.calls[0][1]["file"], "/media/10001_12345/test.png")

    async def test_poll(self):
        from astrbot_plugin_qgroup_manager.activities import Activities

        act = Activities(self.store, self.manager, self.config)
        self.store.save(self.scope, 0, {"votes": 2})

        async def command(actor, text):
            return await act.handle(
                self.call, 10001, 12345, actor, False, text.split(), 1
            )

        msg = await command(10002, "投票禁言 10003 60")
        key = re.search("[0-9a-f]{8}", msg)[0]
        self.roles[10005] = "member"
        await command(10004, "赞同 " + key)
        self.assertIn("重复", await command(10004, "赞同 " + key))
        self.assertIn("通过", await command(10005, "赞同 " + key))
        self.assertFalse(self.calls)

    async def test_report(self):
        from astrbot_plugin_qgroup_manager.activities import Activities

        act = Activities(self.store, self.manager, self.config)
        act.calls[10001, 12345] = self.call
        self.store.save(self.scope, 0, {"stats": True, "report_at": "20:00"})
        for _ in range(2):
            await act.tick(datetime(2026, 1, 1, 20, 0, tzinfo=TZ))
        self.assertEqual(len(self.calls), 1)

    async def test_quote(self):
        from astrbot_plugin_qgroup_manager.messaging import moderate, quoted
        from astrbot_plugin_qgroup_manager.onebot import OneBot

        self.config["message_groups"] = [self.scope]
        op, mid = quoted([("reply", "81"), ("at", "10001"), ("text", " 撤回")], 10001)

        async def call(action, **kw):
            if action == "get_msg":
                return dict(group_id=12346, message_id=81, sender=dict(user_id=10003))
            return await self.call(action, **kw)

        reply = await moderate(
            self.manager,
            OneBot(call, 12345),
            self.config,
            10001,
            10002,
            False,
            7,
            op,
            mid,
        )
        self.assertIn("原消息", reply)
        self.assertFalse(self.calls)

    async def test_private_confirm(self):
        from astrbot_plugin_qgroup_manager.messaging import Private

        self.config["private_bots"] = ["10001"]
        private = Private(self.manager, self.config)

        async def command(text, actor=10002):
            return await private.handle(self.call, 10001, actor, 11, text)

        reply = await command("群内提醒 12345 10003 测试")
        key = re.search("[0-9a-f]{8}", reply)[0]
        await command("确认指挥 " + key, 10004)
        self.assertFalse(self.calls)
        await command("确认指挥 " + key)
        self.assertEqual(self.calls[0][1]["message"][0]["data"]["qq"], "10003")

    async def test_semantic_budget(self):
        from unittest.mock import AsyncMock

        from astrbot_plugin_qgroup_manager.semantics import Semantic

        ctx = SimpleNamespace(
            llm_generate=AsyncMock(return_value=SimpleNamespace(completion_text="1"))
        )
        self.config.update(
            model_daily=1, semantic_groups=[self.scope], fallback_provider="mock"
        )
        model = Semantic(self.store, ctx, self.config)
        self.assertEqual(
            await model.ask(self.scope, 10002, "message", "spam", ["拒绝：广告"]),
            "deny",
        )
        self.assertEqual(
            await model.ask(self.scope, 10003, "message", "spam", ["拒绝：广告"]),
            "limited",
        )
        ctx.llm_generate.assert_awaited_once()

    async def test_review_level(self):
        self.store.save(
            self.scope, 0, dict(join_mode="rules", join_level=8, join_allow=["yes"])
        )

        async def call(action, **kwargs):
            if action == "get_stranger_info":
                return dict(user_id=10005, level=5)
            return await self.call(action, **kwargs)

        output = await self.review.receive(call, 10001, 12345, 10005, "sample", "yes")
        self.assertIn("申请", output)
        self.assertFalse(self.calls)

    async def test_new_member(self):
        from astrbot_plugin_qgroup_manager.onebot import OneBot

        self.store.save(self.scope, 0, dict(newcomer=10))
        for _ in range(2):
            await self.store.changed_membership(
                OneBot(self.call, 12345),
                self.manager,
                self.config,
                10001,
                10003,
                "welcome",
                1000,
            )
        self.assertEqual(len(self.calls), 1)

    async def test_recall_snapshot(self):
        self.config["risk_permissions"] = [self.scope + ":recall"]
        original = self.call
        messages = [dict(message_id=1, group_id=12345, user_id=10003, time=100)]

        async def call(action, **kw):
            if action == "get_group_msg_history":
                return dict(messages=messages)
            return await original(action, **kw)

        self.call = call
        reply = await self.message("批量撤回 10003 1")
        key = re.search("[0-9a-f]{12}", reply)[0]
        messages[0]["message_id"] = 2
        reply = await self.message("批准 " + key, 10004, 2)
        self.assertIn("变化", reply)
        self.assertFalse(self.calls)

    async def test_profile(self):
        from astrbot_plugin_qgroup_manager.messaging import Private

        self.config.update(
            private_bots=["10001"],
            profile_bindings=['{"bot":"10001","persona":"测试","nickname":"小明"}'],
        )
        private = Private(self.manager, self.config)
        prompt = await private.handle(self.call, 10001, 10002, 1, "同步人格 测试")
        key = re.search("[0-9a-f]{8}", prompt)[0]
        await private.handle(self.call, 10001, 10002, 2, "确认指挥 " + key)
        self.assertEqual(self.calls, [("set_qq_profile", dict(nickname="小明"))])

    async def test_self_card_title(self):
        self.config.update(
            interaction_groups=[self.scope],
            risk_permissions=[self.scope + ":ask_title"],
        )
        self.roles[10001] = "owner"
        await self.message("改自己名片 小明", 10003)
        self.assertEqual(self.calls[0][0], "set_group_card")
        answer = await self.message("申请头衔 群友", 10003, 2)
        key = re.search("[0-9a-f]{12}", answer)[0]
        await self.manager.handle(
            self.call, self.config, 10001, 12345, 10002, True, ["批准", key], 3
        )
        self.assertEqual(self.calls[-1][0], "set_group_special_title")

    async def test_builtin_recall(self):
        self.config["message_groups"] = [self.scope]
        self.store.save(
            self.scope, 0, {"builtin": True, "recall": True, "punish": True}
        )
        await self.store.process(
            self.call, self.config, 10001, 12345, 10003, 11, "兼职刷单返利"
        )
        self.assertEqual([k for k, _ in self.calls], ["delete_msg", "set_group_ban"])

    def test_yesterday(self):
        now = datetime(2026, 1, 1, 0, 0, tzinfo=TZ)
        cfg = validate({"stats": True})
        self.store.observe(self.scope, 10003, 1, "", cfg, now - timedelta(seconds=1))
        self.store.observe(self.scope, 10003, 2, "", cfg, now)
        self.assertIn("1次", self.store.report(self.scope, 10003, "昨日", True, now))

    async def test_concurrent_message(self):
        self.store.save(self.scope, 0, dict(stats=True, words=["spam"], punish=True))
        await asyncio.gather(
            *(
                self.store.process(
                    self.call, self.config, 10001, 12345, 10003, 11, "spam"
                )
                for _ in range(6)
            )
        )
        self.assertEqual(len(self.calls), 1)
        self.assertIn("1次", self.store.report(self.scope, 10003, "日", True))

    def setup_routes(self):
        from astrbot_plugin_qgroup_manager.activities import Activities
        from astrbot_plugin_qgroup_manager.routing import Router

        self.activities = Activities(self.store, self.manager, self.config)
        self.router = self.manager.router = self.review.router = Router(self)
        self.store.save(
            self.scope,
            0,
            dict(
                join_mode="manual",
                review_group="88888",
                review_users=["10002", "10004", "10003"],
            ),
        )
        self.config["whole_ban_groups"] = [self.scope]
        self.roles[10006] = "admin"

    def setup_semantic(self, answer="0", *, text_review=False):
        from unittest.mock import AsyncMock

        from astrbot_plugin_qgroup_manager.semantics import Semantic

        self.setup_routes()
        if text_review:
            review_texts.save(
                self.store,
                dict(
                    message=dict(
                        rev=0, text=review_texts.SCENES["message"].text, layout="text"
                    )
                ),
            )
        self.config.update(
            semantic_groups=[self.scope],
            semantic_triggers=["交易"],
            fallback_provider="mock",
        )
        self.store.save(
            self.scope,
            1,
            dict(
                join_mode="rules",
                review_group="88888",
                review_users=["10002"],
                punish=True,
                words=["刷单"],
                llm_rules=["拒绝：禁止私下交易", "允许：讨论游戏交易"],
                join_llm_rules=["允许：游戏交流", "拒绝：引流广告"],
            ),
        )
        self.model = AsyncMock(return_value=SimpleNamespace(completion_text=answer))
        self.semantic = self.store.semantic = self.review.semantic = Semantic(
            self.store, SimpleNamespace(llm_generate=self.model), self.config
        )
        self.store.router = self.router

    async def sample(self, text):
        await self.store.process(self.call, self.config, 10001, 12345, 10003, 77, text)

    async def test_message_three_layers(self):
        self.setup_semantic(text_review=True)
        await self.sample("交易请联系123456789")
        self.assertIn("禁止私下交易", self.model.await_args.kwargs["system_prompt"])
        self.assertNotIn("123456789", self.model.await_args.kwargs["prompt"])
        self.assertEqual(len(self.calls), 2)
        for cmd, params in self.calls:
            self.assertIn(cmd, ("send_group_msg", "send_private_msg"))
            self.assertNotIn("123456789", params["message"])
        key = next(iter(self.router.flags))
        self.calls.clear()
        await self.router.handle(self.call, 10001, 12345, 10002, ["批准", key], 1)
        self.assertFalse(self.calls)
        await asyncio.gather(
            self.router.handle(self.call, 10001, 88888, 10004, ["批准", key], 2),
            self.router.handle(self.call, 10001, 0, 10002, ["批准", key], 3),
        )
        self.assertEqual([c for c, _ in self.calls], ["set_group_ban"])

    async def test_message_hard_first(self):
        self.setup_semantic()
        await self.sample("刷单交易")
        self.model.assert_not_awaited()
        self.assertEqual(self.calls[0][0], "set_group_ban")

    async def test_message_clear(self):
        self.setup_semantic("2")
        await self.sample("交易系统更新")
        self.model.assert_awaited_once()
        self.assertFalse(self.calls)

    async def test_message_fallback(self):
        self.setup_semantic("other", text_review=True)
        await self.sample("交易")
        self.assertIn("模型返回无效", self.calls[0][1]["message"])
        self.calls.clear()
        await self.router.handle(
            self.call, 10001, 0, 10002, ["拒绝", next(iter(self.router.flags))], 1
        )
        self.assertFalse(self.calls)

    async def test_sensitive_candidate(self):
        self.setup_semantic(text_review=True)
        await self.sample("交易验证码 123456")
        self.model.assert_not_awaited()
        self.assertNotIn("123456", self.calls[0][1]["message"])

    async def test_join_model_advice(self):
        self.setup_semantic("2")
        await self.review.receive(self.call, 10001, 12345, 10003, "secret", "游戏交流")
        self.assertEqual([k for k, _ in self.calls], ["set_group_add_request"])
        self.assertFalse(self.calls[0][1]["approve"])
        self.assertFalse(self.review.pending)

    async def test_join_allow(self):
        self.setup_semantic("1")
        await self.review.receive(self.call, 10001, 12345, 10003, "flag", "游戏交流")
        self.assertEqual([k for k, _ in self.calls], ["set_group_add_request"])
        self.assertTrue(self.calls[0][1]["approve"])

    async def test_join_unmatched(self):
        self.setup_semantic("0")
        await self.review.receive(self.call, 10001, 12345, 10003, "flag", "其他")
        self.assertIn("未匹配", self.calls[0][1]["message"])
        self.assertTrue(self.review.pending)

    async def test_message_deny_no_push(self):
        self.setup_semantic("1")
        await self.sample("私下交易")
        self.assertEqual([k for k, _ in self.calls], ["set_group_ban"])

    async def test_join_model_level_guard(self):
        self.setup_semantic("1")
        self.store.save(
            self.scope, 2, self.store.current(self.scope)[1] | {"join_level": 5}
        )
        await self.review.receive(self.call, 10001, 12345, 10003, "flag", "游戏交流")
        self.assertTrue(self.review.pending)
        self.assertFalse(any(k == "set_group_add_request" for k, _ in self.calls))

    async def test_panel_layers(self):
        self.setup_semantic("0")
        args = dict(
            action="test",
            scope=self.scope,
            actor="10003",
            text="交易",
            values=self.store.config(self.scope),
            count=1,
            clock="12:00",
        )
        await self.panel.action(args)
        self.model.assert_not_awaited()
        result = await self.panel.action(dict(args, use_model=True))
        self.assertIn("未匹配", result["model"])
        self.assertIn("QQ", result["human"])
        self.assertFalse(self.calls)

    async def test_trial_reports_real_delivery_limits(self):
        self.setup_semantic()
        args = dict(
            action="test",
            scope=self.scope,
            actor="10003",
            text="https://example.com",
            values={"fixed_rules": [self.fixed_rule(action="human")]},
            count=1,
            clock="12:00",
            use_model=True,
        )
        self.assertIn("本群", (await self.panel.action(args))["human"])
        args["values"]["review_mode"] = "none"
        self.assertIn("未配置接收人", (await self.panel.action(args))["human"])
        args["values"].pop("review_mode")
        args["values"]["review_group"] = "88888"
        self.config["dry_run"] = True
        self.assertIn("模拟模式", (await self.panel.action(args))["human"])
        self.config.update(dry_run=False, auto_groups=[])
        self.assertIn("auto_groups", (await self.panel.action(args))["human"])
        self.config["auto_groups"] = [self.scope]
        self.assertIn("转 QQ", (await self.panel.action(args))["human"])
        self.model.assert_not_awaited()
        self.assertFalse(self.calls)

    async def test_conflicting_groups_cannot_request_trial_model(self):
        self.setup_semantic()
        self.config["enabled_groups"].append("10002:12345")
        for kind in ("join", "message", "card"):
            result = await self.panel.action(
                dict(
                    action="test",
                    kind=kind,
                    scope=self.scope,
                    actor="10003",
                    text="交易",
                    count=1,
                    clock="12:00",
                    use_model=True,
                    values=self.store.config(self.scope)
                    | {"card_enabled": True, "card_llm_rules": ["拒绝：交易"]},
                )
            )
            self.assertIn("暂停", result["human"])
        self.model.assert_not_awaited()
        self.assertFalse(self.calls)

    async def test_sync_is_scoped_and_reports_empty_accounts(self):
        self.setup_routes()
        args = dict(action="sync", scope="*")
        result = await self.panel.action(args)
        self.assertEqual(result["sync"], dict(bots=0, updated=0, failed=0))

        async def groups(action):
            self.assertEqual(action, "get_group_list")
            return [
                dict(group_id=12345, group_name="目标群"),
                dict(group_id=99999, group_name="范围外"),
            ]

        self.activities.calls[(10001, 12345)] = groups
        self.activities.calls[(10009, 99999)] = self.call
        result = await self.panel.action(args)
        self.assertEqual(result["sync"], dict(bots=1, updated=1, failed=0))
        self.assertEqual(result["groups"][self.scope]["name"], "目标群")
        self.assertNotIn("范围外", str(result))
        self.assertFalse(self.calls)

    async def test_defaults(self):
        self.setup_semantic()
        for i, default in enumerate(("allow", "deny", "ignore")):
            cfg = (
                self.store.current(self.scope)[1]
                | {scene + "_model": False for scene in ("message", "join", "command")}
                | {scene + "_human": False for scene in ("message", "join", "command")}
                | {
                    scene + "_default": default
                    for scene in ("message", "join", "command")
                }
            )
            self.store.save(self.scope, 2 + i, cfg)
            self.calls.clear()
            await self.review.receive(
                self.call, 10001, 12345, 10003, "flag" + str(i), "unknown"
            )
            if default == "ignore":
                self.assertFalse(self.calls)
            else:
                self.assertEqual(self.calls[0][1]["approve"], default == "allow")
            self.calls.clear()
            await self.store.process(
                self.call, self.config, 10001, 12345, 10003, 800 + i, "交易"
            )
            self.assertEqual(
                [c for c, _ in self.calls],
                ["set_group_ban"] if default == "deny" else [],
            )
            reply = await self.manager.handle(
                self.call,
                self.config,
                10001,
                12345,
                10002,
                False,
                ["安静", "10003", "60"],
                900 + i,
                self.model,
            )
            if default == "ignore":
                self.assertIsNone(reply)
            else:
                self.assertIn("未执行" if default == "allow" else "已拒绝", reply)
        self.model.assert_not_awaited()

    async def test_command_manual(self):
        self.setup_semantic()
        await self.manager.handle(
            self.call,
            self.config,
            10001,
            12345,
            10002,
            False,
            ["安静", "10003", "60"],
            980,
            self.model,
        )
        key = next(iter(self.router.commands))
        self.calls.clear()
        result = await self.router.handle(
            self.call, 10001, 88888, 10004, ["批准", key], 10
        )
        self.assertIn("未执行", result)
        self.assertFalse(self.calls)

    def customize(self, **values):
        rev, old = self.store.current(self.scope)
        self.store.save(self.scope, rev, old | values)

    async def test_card_approval_once(self):
        self.setup_semantic()
        self.config["interaction_groups"] = [self.scope]
        self.customize(card_enabled=True, card_deny=["广告"])
        await self.message("改自己名片 广告号", 10003)
        self.assertFalse(self.calls)
        await self.message("改自己名片 小明", 10003, 2)
        key = next(iter(self.router.cards))
        self.calls.clear()
        for i in range(2):
            await self.router.handle(
                self.call, 10001, 88888, 10004, ["批准", key], 100 + i
            )
        self.assertEqual([a for a, _ in self.calls], ["set_group_card"])

    async def test_title_requires_approval(self):
        self.setup_semantic("1")
        self.roles[10001] = "owner"
        self.config.update(
            interaction_groups=[self.scope],
            risk_permissions=[self.scope + ":ask_title"],
        )
        self.customize(title_enabled=True, title_llm_rules=["允许：普通称呼"])
        await self.message("申请头衔 玩家", 10003)
        self.model.assert_awaited_once()
        self.assertTrue(self.calls)
        self.assertTrue(all(a.startswith("send_") for a, _ in self.calls))

    async def test_appeal_no_auto_release(self):
        self.setup_semantic("1")
        self.customize(appeal_enabled=True, appeal_llm_rules=["允许：误判"])
        await self.activities.handle(
            self.call, 10001, 12345, 10003, False, ["申诉", "误判"], 8
        )
        self.model.assert_awaited_once()
        self.assertTrue(self.calls)
        self.assertTrue(all(a.startswith("send_") for a, _ in self.calls))

    async def test_behavior_without_model(self):
        self.setup_semantic(text_review=True)
        self.customize(duplicate_limit=3, behavior_action="human")
        for i in range(3):
            await self.store.process(
                self.call, self.config, 10001, 12345, 10003, 100 + i, "重复文本"
            )
        self.model.assert_not_awaited()
        self.assertIn("重复消息", self.calls[0][1]["message"])
        self.assertTrue(all(a.startswith("send_") for a, _ in self.calls))

    async def test_error_does_not_auto_admit(self):
        self.setup_semantic()
        self.model.side_effect = TimeoutError()
        self.customize(join_human=False, join_default="allow")
        await self.review.receive(self.call, 10001, 12345, 10003, "flag", "请求")
        self.assertFalse(self.calls)

    async def test_quota_policy(self):
        self.setup_semantic()
        self.config["model_daily"] = 0
        self.customize(quota_policy="ignore")
        await self.sample("交易")
        self.model.assert_not_awaited()
        self.assertFalse(self.calls)

    async def test_friend_modes(self):
        from astrbot_plugin_qgroup_manager.messaging import Private

        self.setup_semantic("0")
        self.config.update(
            private_bots=["10001"],
            friend_bots=["10001"],
            friend_deny=["广告"],
            friend_llm_rules=["允许：同学"],
            friend_reviewers=["10002"],
        )
        private = Private(self.manager, self.config)
        await private.receive_friend(
            self.call, 10001, 10003, "f1", "广告", self.semantic
        )
        self.model.assert_not_awaited()
        self.assertFalse(self.calls[0][1]["approve"])
        await private.receive_friend(
            self.call, 10001, 10003, "f2", "其他", self.semantic
        )
        self.model.assert_awaited_once()
        self.assertEqual(self.calls[-1][0], "send_private_msg")
        self.assertEqual(len(private.friends), 1)

    def fixed_rule(self, **fields):
        return (
            dict(
                scene="message",
                mode="template",
                value="link",
                action="human",
                enabled=True,
            )
            | fields
        )

    def test_template_examples(self):
        from astrbot_plugin_qgroup_manager.fixed import TEMPLATES, first

        for key, (_, _, example) in TEMPLATES.items():
            with self.subTest(key=key):
                cfg = validate({"fixed_rules": [self.fixed_rule(value=key)]})
                self.assertTrue(first(cfg, "message", example))
                self.assertIsNone(first(cfg, "message", "今天一起玩游戏吗"))
                self.assertIsNone(first(cfg, "join", example))
        self.assertRaises(
            ValueError, validate, {"fixed_rules": [self.fixed_rule(value="unknown")]}
        )
        self.assertRaises(
            ValueError,
            validate,
            {"fixed_rules": [self.fixed_rule(), self.fixed_rule(action="allow")]},
        )

    async def test_priority_and_conflicts(self):
        self.setup_semantic("1")
        rows = [
            self.fixed_rule(mode="contains", value="交易", action="allow"),
            self.fixed_rule(action="deny"),
        ]
        self.customize(fixed_rules=rows)
        text = "交易 https://example.com"
        await self.sample(text)
        self.model.assert_not_awaited()
        self.assertFalse(self.calls)
        result = await self.panel.action(
            dict(
                scope=self.scope,
                action="test",
                kind="message",
                actor="10003",
                text=text,
                values=self.store.config(self.scope),
                count=1,
                clock="12:00",
            )
        )
        self.assertEqual(len(result["hits"]), 2)
        self.assertEqual(result["rule"], "放行")
        self.customize(fixed_rules=rows[::-1])
        await self.store.process(self.call, self.config, 10001, 12345, 10003, 78, text)
        self.assertEqual(self.calls[-1][0], "set_group_ban")
        self.model.assert_not_awaited()

    async def test_fixed_join(self):
        self.setup_semantic("1")
        self.customize(fixed_rules=[self.fixed_rule(scene="join", action="deny")])
        await self.review.receive(
            self.call, 10001, 12345, 10003, "sample", "https://example.com"
        )
        self.assertFalse(self.calls[0][1]["approve"])
        self.model.assert_not_awaited()

    async def test_fuse(self):
        self.setup_semantic()
        self.customize(fuse_limit=1)
        self.roles.update({10007: "member", 10008: "member"})
        for uid in (10003, 10007, 10008):
            await self.store.process(
                self.call, self.config, 10001, 12345, uid, uid, "刷单"
            )
        self.assertEqual(sum(a == "set_group_ban" for a, _ in self.calls), 1)
        self.assertEqual(sum(a == "send_group_msg" for a, _ in self.calls), 1)
        self.assertTrue(self.panel.state()["groups"][self.scope]["paused_until"])
        with self.store.db() as db:
            self.assertEqual(
                [
                    r[0]
                    for r in db.execute("SELECT result FROM violations ORDER BY rowid")
                ],
                ["success", "tripped", "paused"],
            )
            db.execute("UPDATE breakers SET until=0")
            db.execute("UPDATE violations SET t=0")
        await self.store.process(
            self.call, self.config, 10001, 12345, 10008, 20000, "刷单"
        )
        self.assertEqual(sum(a == "set_group_ban" for a, _ in self.calls), 2)

    async def test_bound_quote(self):
        self.setup_routes()

        async def send(action, **params):
            if action.startswith("send_"):
                return {"message_id": -123 if "group_id" in params else 321}
            return await self.call(action, **params)

        await self.review.receive(send, 10001, 12345, 10003, "opaque", "hello")
        key = next(iter(self.review.pending))
        parts = [("reply", "-123"), ("at", "10001"), ("text", " 通过")]
        self.assertIsNone(self.router.quoted(10001, 12345, 10002, parts))
        self.assertIsNone(
            self.router.quoted(10001, 88888, 10002, parts + [("text", "吧")])
        )
        self.assertIsNone(self.router.quoted(10002, 88888, 10002, parts))
        private = [("reply", "321"), ("text", "拒绝")]
        self.assertIsNone(self.router.quoted(10001, 0, 10003, private))
        self.assertEqual(self.router.quoted(10001, 0, 10002, private), ["拒绝", key])
        args = self.router.quoted(10001, 88888, 10002, parts)
        self.assertEqual(args, ["通过", key])
        await self.router.handle(send, 10001, 88888, 10003, args, 1)
        self.assertFalse(self.calls)
        await self.router.handle(send, 10001, 88888, 10002, args, 2)
        self.assertEqual(self.calls[0][0], "set_group_add_request")

    async def test_push_and_reply(self):
        self.setup_routes()
        reply = await self.review.receive(
            self.call, 10001, 12345, 10005, "secret-test", "hello"
        )
        self.assertIsNone(reply)
        key = next(iter(self.review.pending))
        self.assertEqual(
            {p.get("user_id", p.get("group_id")) for _, p in self.calls},
            {88888, 10002, 10004},
        )
        for _, p in self.calls:
            self.assertIn(key, p["message"])
            self.assertNotIn("secret-test", p["message"])
        self.calls.clear()
        for group, user in [(12345, 10002), (88888, 10003), (0, 10006), (77777, 10004)]:
            await self.router.handle(self.call, 10001, group, user, ["批准", key], 3)
        self.assertFalse(self.calls)
        await asyncio.gather(
            self.router.handle(self.call, 10001, 88888, 10006, ["批准", key], 4),
            self.router.handle(self.call, 10001, 0, 10002, ["拒绝", key], 5),
        )
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][0], "set_group_add_request")

    async def test_routed_risk(self):
        self.setup_routes()
        self.assertIsNone(await self.message("全群禁言 维护"))
        key = re.search("[a-f0-9]{12}", self.calls[0][1]["message"])[0]
        self.calls.clear()
        await self.router.handle(self.call, 10001, 0, 10002, ["批准", key], 2)
        self.assertFalse(self.calls)
        await self.router.handle(self.call, 10001, 88888, 10006, ["批准", key], 3)
        self.assertEqual(
            self.calls, [("set_group_whole_ban", dict(group_id=12345, enable=True))]
        )

    async def test_routed_appeal(self):
        self.setup_routes()
        r = await self.activities.handle(
            self.call, 10001, 12345, 10003, False, ["申诉", "误判"], 7
        )
        self.assertIsNone(r)
        key = re.search("[a-f0-9]{10}", self.calls[0][1]["message"])[0]
        result = await self.router.handle(
            self.call, 10001, 0, 10002, ["处理申诉", key], 10
        )
        self.assertIn("已复核", result)

    async def test_revoked_review_route(self):
        self.setup_routes()
        await self.review.receive(self.call, 10001, 12345, 10005, "example", "hello")
        key = next(iter(self.review.pending))
        self.calls.clear()
        self.roles[10002] = "member"
        await self.router.handle(self.call, 10001, 0, 10002, ["批准", key], 1)
        self.store.save(self.scope, 1, dict(join_mode="manual"))
        await self.router.handle(self.call, 10001, 88888, 10004, ["批准", key], 2)
        self.assertFalse(self.calls)

    async def test_route_settings(self):
        for scope, values in [
            ("*", {"review_group": "77777"}),
            (self.scope, {"review_mode": "custom", "review_group": ""}),
            (self.scope, {"review_users": ["10002", "10002"]}),
        ]:
            self.assertRaises(ValueError, self.store.save, scope, 0, values)

    async def test_no_fallback(self):
        self.setup_routes()

        async def reject(action, **kw):
            if action.startswith("send_"):
                self.assertNotEqual(kw.get("group_id"), 12345)
                raise TimeoutError
            return await self.call(action, **kw)

        self.assertIsNone(
            await self.review.receive(reject, 10001, 12345, 10005, "a", "hello")
        )
        self.assertFalse(self.calls)
        self.assertNotIn(next(iter(self.review.pending)), str(self.panel.state()))
