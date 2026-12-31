"""审核文案与 QQ 回执。仅使用临时数据库和本地适配器回包，不向外部发送消息。"""

import asyncio
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager import review_texts
from astrbot_plugin_qgroup_manager.community import Community
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.mentions import parse
from astrbot_plugin_qgroup_manager.onebot import OneBot, Rejected
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.policy import resolve
from astrbot_plugin_qgroup_manager.review import Review
from astrbot_plugin_qgroup_manager.routing import Router, receipt
from astrbot_plugin_qgroup_manager.semantics import Semantic

BOT, GROUP, USER, ADMIN, OWNER = 10001, 12345, 10002, 10003, 10004
SCOPE = f"{BOT}:{GROUP}"
REVIEW_GROUP = 88888


def plain(message):
    if isinstance(message, str):
        return message
    return "".join(
        part["data"]["text"] if part["type"] == "text" else "@" + part["data"]["qq"]
        for part in message
        if part["type"] in ("text", "at")
    )


class ReviewFixture(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.config = dict(
            enabled_groups=[SCOPE],
            auto_groups=[SCOPE],
            message_groups=[SCOPE],
            emergency_stop=False,
            dry_run=False,
        )
        self.store = Community(folder / "community.db")
        self.manager = Manager(folder / "audit.db")
        self.review = Review(self.store, self.manager, self.config)
        self.router = self.review.router = self.manager.router = self.store.router = (
            Router(self)
        )
        self.panel = Panel(self)
        self.roles = {BOT: "admin", ADMIN: "admin", OWNER: "owner", USER: "member"}
        self.profile = dict(
            user_id=USER, nickname="小雪", qqLevel="35", sex="female", status=10
        )
        self.calls = []
        self.fail_actions = set()

    def configure(self, **patch):
        rev, data = self.store.current(SCOPE)
        self.store.save(SCOPE, rev, data | patch)

    def use_text(self):
        review_texts.save(
            self.store,
            dict(
                message=dict(
                    rev=0, text=review_texts.SCENES["message"].text, layout="text"
                )
            ),
        )

    def writes(self):
        return [(kind, p) for kind, p in self.calls if not kind.startswith("get_")]

    def sends(self):
        return [p["message"] for kind, p in self.calls if kind.startswith("send_")]

    def actions(self, name):
        return [p for kind, p in self.calls if kind == name]

    async def call(self, action, **params):
        self.calls.append((action, params))
        if action in self.fail_actions:
            raise TimeoutError
        if action == "get_stranger_info":
            return self.profile
        if action == "get_group_member_info":
            return dict(params, role=self.roles[params["user_id"]], nickname="小林")
        if action.startswith("send_"):
            return {"message_id": -888 - len(self.sends())}
        return {}

    async def join(self, text="朋友介绍，想交流游戏攻略", id="request-a"):
        await self.review.receive(self.call, BOT, GROUP, USER, id, text)

    async def flag(self, mid=22, text="一起研究道具交易规则吗？", behavior=True):
        await self.router.flag(
            self.call,
            BOT,
            GROUP,
            USER,
            mid,
            text,
            "固定规则第 1 条" if behavior else "LLM 规则未匹配",
            self.store.config(SCOPE),
            resolve(self.config, BOT, GROUP, "mute"),
            behavior=behavior,
            speaker="小林",
        )
        return next(reversed(self.router.flags))

    async def handle(self, key, word="违规", actor=ADMIN, group=GROUP):
        return await self.router.handle(self.call, BOT, group, actor, [word, key], 123)


class ReviewFlow(ReviewFixture):
    async def test_applicant_detail_and_reason_without_exposing_request(self):
        self.configure(join_mode="rules", debug_mode=True)
        self.config.update(semantic_groups=[SCOPE], fallback_provider="demo")
        model = AsyncMock(return_value=SimpleNamespace(completion_text="0"))
        self.review.semantic = Semantic(
            self.store, SimpleNamespace(llm_generate=model), self.config
        )
        self.configure(join_llm_rules=["允许：主动介绍自己"])
        await self.join()
        model.assert_awaited_once()
        msg = self.sends()[0]
        self.assertEqual(len(self.actions("get_stranger_info")), 1)
        self.assertTrue(msg.startswith("【Q群管理工具】"))
        for token in (
            "小雪",
            str(USER),
            "35 级",
            "性别　女",
            "朋友介绍",
            "无法自主判断",
            "15 分钟",
            "「通过」",
            "「拒绝」",
            "「忽略」",
        ):
            self.assertIn(token, msg)
        self.assertNotIn("request-a", msg)
        self.assertNotIn("未填写", msg)
        self.assertNotIn("请在 QQ 群通知", msg)
        with self.store.db() as db:
            content = "\n".join(db.iterdump())
            for term in ("小雪", "朋友介绍", "request-a"):
                self.assertNotIn(term, content)
        self.assertFalse(self.actions("set_group_add_request"))
        key = next(iter(self.review.pending))
        self.assertIn("仅用于群消息", await self.handle(key))
        self.assertIn("已通过入群", await self.handle(key, "通过"))
        self.assertEqual(len(self.actions("set_group_add_request")), 1)

    async def test_napcat_profile_status_is_not_action_status(self):
        self.configure(join_mode="rules", join_allow=["方舟"], join_level=8)
        for n, data in enumerate(
            (
                dict(user_id=USER, nickname="小雪", status=0, qqLevel=8),
                dict(user_id=str(USER), status=20, qqLevel="9"),
                dict(uin=str(USER), status="10", qq_level=8),
                dict(status="ok", retcode=0, data=self.profile),
            )
        ):
            with self.subTest(case=n):
                self.calls.clear()
                self.profile = data
                await self.join("方舟", f"level-ok-{n}")
                self.assertEqual(
                    self.actions("get_stranger_info"),
                    [dict(user_id=USER, no_cache=True)],
                )
                self.assertEqual(
                    [p["approve"] for p in self.actions("set_group_add_request")],
                    [True],
                )
                self.assertFalse(self.sends())

    async def test_profile_lookup_cannot_override_failed_or_unconfirmed_actions(self):
        api = OneBot(self.call, GROUP)
        for bad in (
            dict(status="failed", retcode=100, data=self.profile),
            dict(status="ok", retcode=100, data=self.profile),
            dict(self.profile, retcode=100),
            dict(status=10, data=self.profile, user_id=USER),
            dict(self.profile, status="async"),
        ):
            with self.subTest(status=bad["status"]):
                self.profile = bad
                with self.assertRaises(ValueError):
                    await api.call_private("get_stranger_info", user_id=USER)
        for status, error in [(0, ValueError), (10, ValueError), ("failed", Rejected)]:
            call = AsyncMock(return_value=dict(status=status, user_id=USER))
            with self.assertRaises(error):
                await OneBot(call, GROUP).request("set_group_kick", user_id=USER)

    async def test_partial_profile_preserves_only_verified_fields(self):
        self.configure(join_mode="rules", join_allow=["方舟"], join_level=8)
        cases = (
            (
                dict(
                    user_id=USER,
                    nickname="晴天",
                    sex="male",
                    status=10,
                    qqLevel=32,
                    isHideQQLevel=True,
                ),
                ("晴天", "性别　男", "已隐藏"),
                ("32 级",),
            ),
            (
                dict(
                    status="ok",
                    retcode=0,
                    data=dict(
                        uin=USER, status=20, nick="小林", sex="female", vip_level=50
                    ),
                ),
                ("小林", "性别　女", "未提供有效的账号等级"),
                ("50 级",),
            ),
            (
                dict(
                    user_id=USER,
                    nickname="林[CQ:at,qq=all]",
                    sex="unknown",
                    status=0,
                    qqLevel=7,
                ),
                ("林", "性别　未知", "7 级", "未达到"),
                ("CQ:",),
            ),
            (
                dict(
                    user_id=OWNER,
                    status=10,
                    nickname="别人的资料",
                    sex="female",
                    qqLevel=66,
                ),
                ("无法核对申请人账号",),
                ("别人的资料", "性别　女", "66 级"),
            ),
            (
                dict(
                    user_id=USER, uin=OWNER, nickname="冲突资料", sex="male", qqLevel=66
                ),
                ("无法核对申请人账号",),
                ("冲突资料", "性别　男", "66 级"),
            ),
            (
                dict(user_id=USER, nickname="晴天", sex="[CQ:at,qq=all]", qqLevel=0),
                ("晴天", "无法核实", "性别　未知"),
                ("CQ:", "0 级"),
            ),
        )
        for n, (raw, wanted, forbidden) in enumerate(cases):
            with self.subTest(case=n):
                self.calls.clear()
                self.profile = raw
                await self.join("方舟", f"partial-{n}")
                self.assertFalse(self.actions("set_group_add_request"))
                self.assertEqual(len(self.sends()), 1)
                for word in wanted:
                    self.assertIn(word, self.sends()[0])
                for word in forbidden:
                    self.assertNotIn(word, self.sends()[0])

    async def test_verified_level_check_is_shared_and_honors_hidden_level(self):
        self.configure(join_mode="rules", join_allow=["通过测试"], join_level=20)
        for n, (raw, expected, allowed) in enumerate(
            (
                (dict(user_id=USER, level=5), "未达到自动通过所需的 20 级", False),
                (
                    dict(user_id=USER, qqLevel=42, level=41, isHideQQLevel=True),
                    "已隐藏",
                    False,
                ),
                (
                    dict(user_id=OWNER, nickname="别人的资料", level=42),
                    "无法核对申请人账号",
                    False,
                ),
                (dict(user_id=USER, level=False), "未提供有效的账号等级", False),
                (None, "QQ 未返回申请人资料", False),
                (dict(data=dict(user_id=str(USER), nick="小雪", qqLevel=25)), "", True),
                (dict(user_id=USER, level="20"), "", True),
            )
        ):
            with self.subTest(n=n):
                self.calls.clear()
                self.profile = raw
                await self.join("通过测试", f"request{n}")
                self.assertEqual(len(self.actions("get_stranger_info")), 1)
                self.assertEqual(bool(self.actions("set_group_add_request")), allowed)
                if not allowed:
                    self.assertIn(expected, self.sends()[0])
                    self.assertNotIn("别人的资料", self.sends()[0])
                    self.assertNotIn("42 级", self.sends()[0])
                else:
                    self.assertTrue(self.actions("set_group_add_request")[0]["approve"])

    async def test_no_approval_on_profile_timeout_even_when_the_answer_is_valid(self):
        self.configure(join_mode="rules", join_allow=["方舟"], join_level=8)
        self.fail_actions.add("get_stranger_info")
        await self.join("方舟")
        self.assertFalse(self.actions("set_group_add_request"))
        self.assertIn("查询 QQ 资料超时", self.sends()[0])
        self.assertIn("无法核实是否达到 8 级", self.sends()[0])

    async def test_missing_profile_hidden_content_and_empty_answer(self):
        self.configure(join_mode="manual")
        self.fail_actions.add("get_stranger_info")
        await self.join("")
        first = self.sends()[0]
        for word in ("本群采用人工审核", "未获取", "未填写", "查询 QQ 资料超时"):
            self.assertIn(word, first)
        self.assertNotIn("模型未匹配", first)
        await self.join("验证码 666666", "request2")
        msg = self.sends()[-1]
        self.assertIn("已隐藏敏感信息", msg)
        self.assertNotIn("666666", msg)

    async def test_silent_and_automatic_paths_do_not_fetch_profile(self):
        self.configure(join_mode="rules", join_allow=["你好"], join_deny=["引流"])
        await self.join("引流")
        await self.join("你好", "b")
        self.configure(join_human=False, join_default="ignore")
        await self.join("随便", "c")
        self.config["dry_run"] = True
        await self.join("继续", "d")
        self.config["emergency_stop"] = True
        await self.join("继续", "e")
        self.assertFalse(self.actions("get_stranger_info"))
        self.assertEqual(
            [r["approve"] for r in self.actions("set_group_add_request")], [False, True]
        )

    async def test_join_blocked_does_not_advertise_approval(self):
        self.configure(join_mode="manual", join_block=[str(USER)])
        await self.join()
        msg = self.sends()[0]
        self.assertIn("只能拒绝或忽略", msg)
        self.assertNotIn("「通过」", msg)
        self.assertIn("@机器人 拒绝", msg)
        self.assertIn(
            "不能批准", await self.handle(next(iter(self.review.pending)), "通过")
        )
        self.assertFalse(self.actions("set_group_add_request"))

    async def test_scope_changes_during_profile_lookup_cancel_old_push(self):
        self.configure(join_mode="manual")

        async def changed(action, **params):
            self.config["auto_groups"] = []
            return await self.call(action, **params)

        await self.review.receive(changed, BOT, GROUP, USER, "changed", "测试")
        self.assertFalse(self.writes())
        self.assertFalse(self.review.pending)

    async def test_structured_mention_and_target_isolation(self):
        self.use_text()
        self.configure(
            debug_mode=True, review_mode="current", review_users=[str(ADMIN)]
        )
        self.config["semantic_groups"] = [SCOPE]
        key = await self.flag(
            text="讨论道具 13500001111 [CQ:at,qq=all] https://example.org/secret",
            behavior=False,
        )
        group = self.actions("send_group_msg")[0]
        private = self.actions("send_private_msg")[0]
        self.assertNotIn("auto_escape", group)
        parts = group["message"]
        self.assertEqual(parts[0], dict(type="reply", data=dict(id="22")))
        self.assertEqual(parts[1]["type"], "text")
        self.assertTrue(parts[1]["data"]["text"].startswith("【Q群管理工具】"))
        self.assertEqual(
            [p for p in parts if p["type"] == "at"],
            [dict(type="at", data=dict(qq=str(USER)))],
        )
        self.assertIn("无法自主判断", plain(parts))
        self.assertIn("「违规」", plain(parts))
        self.assertIn("「正常」", plain(parts))
        self.assertTrue(plain(parts).startswith("【Q群管理工具】"))
        self.assertIsInstance(private["message"], str)
        self.assertIn("小林", private["message"])
        self.assertIn("来源群", private["message"])
        self.assertNotIn("@机器人", private["message"])
        for msg in self.sends():
            for word in ("13500001111", "CQ:at", "example.org", "批准后"):
                self.assertNotIn(word, plain(msg))
            self.assertIn(key, plain(msg))
        self.assertFalse(self.actions("delete_msg"))

    async def test_reply_uses_signed_original_id_and_never_binds_it_to_decision(self):
        self.use_text()
        key = await self.flag(mid=-123)
        self.assertEqual(self.sends()[0][0], dict(type="reply", data=dict(id="-123")))
        for mid, expected in (("-123", None), ("-889", ["违规", key])):
            reply = self.router.quoted(
                BOT, GROUP, ADMIN, [("reply", mid), ("at", str(BOT)), ("text", "违规")]
            )
            self.assertEqual(reply, expected)
        self.assertFalse(self.actions("delete_msg"))
        self.assertIn("正常", await self.handle(key, "正常"))
        self.assertFalse(self.actions("delete_msg"))

    async def test_invalid_message_id_keeps_one_notification_without_a_quote(self):
        self.use_text()
        await self.flag(mid="0")
        self.assertEqual(len(self.sends()), 1)
        self.assertNotIn("reply", [part["type"] for part in self.sends()[0]])
        self.assertIn("「违规」", plain(self.sends()[0]))

    async def test_other_review_room_receives_no_mention_or_back_post(self):
        self.use_text()
        self.configure(review_group=str(REVIEW_GROUP), recall=True)
        key = await self.flag()
        self.assertEqual(
            [x["group_id"] for x in self.actions("send_group_msg")], [REVIEW_GROUP]
        )
        self.assertIsInstance(self.sends()[0], str)
        self.assertIn("小林", self.sends()[0])
        self.assertIn("来源群", self.sends()[0])
        self.assertIsNone(await self.handle(key))
        await self.handle(key, group=REVIEW_GROUP)
        self.assertEqual(self.actions("delete_msg"), [{"message_id": 22}])
        self.assertTrue(
            all(p["group_id"] == GROUP for p in self.actions("get_group_member_info"))
        )

    async def test_admin_in_current_group_can_confirm_by_quote(self):
        self.configure(punish=True, seconds=60, recall=True)
        key = await self.flag()
        self.assertFalse(self.actions("delete_msg"))
        parts = [("reply", "-889"), ("at", str(BOT)), ("text", " 违规")]
        args = self.router.quoted(BOT, GROUP, ADMIN, parts)
        self.assertEqual(args, ["违规", key])
        self.assertTrue(receipt(args))
        self.assertEqual(
            parse([("at", str(BOT)), ("text", " 违规 " + key)], BOT, self.config), args
        )
        result = await self.router.handle(self.call, BOT, GROUP, ADMIN, args, 1234)
        self.assertIn("已撤回原消息", result)
        self.assertIn("执行禁言", result)
        self.assertNotIn("权限不足", result)
        self.assertEqual(self.actions("delete_msg"), [{"message_id": 22}])
        self.assertEqual(len(self.actions("set_group_ban")), 1)
        self.assertIn("重复", await self.handle(key, "违规", OWNER))
        self.assertEqual(len(self.actions("delete_msg")), 1)

    async def test_explicit_normal_or_ignored_does_not_recall(self):
        self.configure(punish=True, recall=True)
        for word in ("正常", "忽略", "拒绝"):
            self.router.flags.clear()
            key = await self.flag()
            self.assertIn("保留原消息", await self.handle(key, word))
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_ban"))

    async def test_concurrent_confirmation_only_deletes_once_without_mute(self):
        self.configure(punish=False, recall=True)
        key = await self.flag()
        replies = await asyncio.gather(
            self.handle(key, "批准"), self.handle(key, "违规", OWNER)
        )
        self.assertEqual(len(self.actions("delete_msg")), 1)
        self.assertFalse(self.actions("set_group_ban"))
        self.assertEqual(sum("已撤回" in text for text in replies), 1)
        self.assertEqual(sum("重复" in text for text in replies), 1)

    async def test_confirmation_below_mute_threshold_still_recalls(self):
        self.configure(punish=True, recall=True, repeat=3)
        key = await self.flag()
        msg = await self.handle(key)
        self.assertIn("未达到禁言门槛", msg)
        self.assertIn("已撤回原消息", msg)
        self.assertEqual(len(self.actions("delete_msg")), 1)
        self.assertFalse(self.actions("set_group_ban"))

    async def test_permission_diagnostics_do_not_consume_a_pending_review(self):
        self.configure(recall=True)
        key = await self.flag()
        self.assertIn("普通成员", await self.handle(key, actor=USER))
        self.roles[USER] = "admin"
        self.assertIn("不能复核自己", await self.handle(key, actor=USER))
        self.roles[USER] = "member"
        self.fail_actions.add("get_group_member_info")
        self.assertIn("查不到", await self.handle(key))
        self.fail_actions.clear()
        self.assertIn("明确回复", await self.handle(key, "通过"))
        for prop, value, expected in (
            ("actor_allow", [SCOPE + ":" + str(OWNER)], "白名单"),
            ("actor_deny", [SCOPE + ":" + str(ADMIN)], "黑名单"),
            ("actor_deny", ["invalid"], "格式有误"),
            ("emergency_stop", True, "全局急停"),
            ("dry_run", True, "模拟运行"),
            ("auto_groups", [], "自动操作"),
        ):
            with self.subTest(prop=prop):
                original = self.config.get(prop)
                self.config[prop] = value
                self.assertIn(expected, await self.handle(key))
                if original is None:
                    del self.config[prop]
                else:
                    self.config[prop] = original
        self.assertFalse(self.actions("delete_msg"))
        self.assertIn("已撤回", await self.handle(key))

    async def test_unrelated_change_does_not_block_admin(self):
        self.configure(recall=True)
        key = await self.flag()
        self.configure(
            welcome="欢迎 {昵称}",
            stats=True,
            join_level=12,
            review_role_watch=True,
            review_reminder=2,
            fixed_rules=[
                dict(
                    scene="join",
                    action="human",
                    mode="template",
                    value="link",
                    enabled=True,
                )
            ],
        )
        self.assertIn("已撤回", await self.handle(key, "批准"))
        self.assertEqual(len(self.actions("delete_msg")), 1)

    async def test_edit_while_reading_qq_role_rechecks_only_message_settings(self):
        self.configure(recall=True)
        original = self.call
        edits = [{"welcome": "你好 {昵称}"}, {"recall": False}]

        async def changing(action, **params):
            if action == "get_group_member_info" and params["user_id"] == USER:
                self.configure(**edits.pop(0))
            return await original(action, **params)

        self.call = changing
        self.assertIn("已撤回原消息", await self.handle(await self.flag()))
        self.router.flags.clear()
        result = await self.handle(await self.flag(mid=23))
        self.assertIn("禁言或撤回设置", result)
        self.assertEqual(self.actions("delete_msg"), [{"message_id": 22}])

    async def test_partial_execution_does_not_claim_nothing_happened(self):
        self.configure(recall=True, punish=True)
        original = self.call

        async def stop_on_delete(action, **params):
            if action == "delete_msg":
                self.config["emergency_stop"] = True
            return await original(action, **params)

        self.call = stop_on_delete
        result = await self.handle(await self.flag())
        self.assertIn("已停止禁言", result)
        self.assertIn("已撤回原消息", result)
        self.assertNotIn("未执行", result)
        self.assertFalse(self.actions("set_group_ban"))

    async def test_notice_and_response_explain_disabled_recall_and_mute_limit(self):
        self.use_text()
        self.config["max_seconds"] = 30
        self.configure(recall=False, punish=True, seconds=60)
        key = await self.flag()
        self.assertIn("未开启撤回", plain(self.sends()[0]))
        self.assertIn("超过上限", plain(self.sends()[0]))
        response = await self.handle(key)
        self.assertIn("超过 30 秒上限", response)
        self.assertIn("未开启「撤回违规消息」", response)
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_ban"))

    async def test_custom_response_keeps_actual_failure_and_outcome(self):
        result = review_texts.save(
            self.store, dict(response=dict(rev=0, text="已处理"))
        )
        self.assertIn("{处理结果}", result["error"])
        review_texts.save(
            self.store, dict(response=dict(rev=0, text="【{任务}】{处理结果}"))
        )
        key = await self.flag()
        failure = await self.handle(key, actor=USER)
        self.assertIn("【群消息复核】", failure)
        self.assertIn("普通成员", failure)
        reply = await self.handle(key, "正常")
        self.assertEqual(reply, "【群消息复核】已判定正常，保留原消息。")
        self.assertFalse(self.actions("delete_msg"))

    async def test_outdated_policy_reports_what_changed(self):
        self.configure(punish=True, recall=True)
        key = await self.flag()
        self.configure(seconds=120)
        self.assertIn("禁言或撤回设置", await self.handle(key))
        self.configure(
            seconds=60,
            fixed_rules=[
                dict(
                    scene="message",
                    action="human",
                    mode="template",
                    value="link",
                    enabled=True,
                )
            ],
        )
        self.assertIn("群消息固定规则", await self.handle(key))
        self.configure(review_mode="none")
        self.assertIn("接收位置", await self.handle(key))
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_ban"))

    async def test_expired_quote_reports_expiry_without_restoring_permission(self):
        self.configure(recall=True)
        key = await self.flag()
        expired = int(time.time()) - 1
        with self.store.db() as db:
            for table in ("routes", "review_quotes"):
                db.execute(f"UPDATE {table} SET expires=?", (expired,))
        self.router.expire()
        parts = [("reply", "-889"), ("text", "批准")]
        self.assertEqual(self.router.quoted(BOT, GROUP, ADMIN, parts), ["批准", key])
        self.assertIn("15 分钟", await self.handle(key, "批准"))
        self.assertFalse(self.actions("delete_msg"))
        with self.store.db() as db:
            for table in ("routes", "review_quotes"):
                db.execute(f"UPDATE {table} SET expires=?", (expired - 3601,))
        self.router.expire()
        self.assertIsNone(self.router.quoted(BOT, GROUP, ADMIN, parts))

    async def test_demotion_and_exemption_are_explicit(self):
        self.configure(punish=True, recall=True)
        self.roles[BOT] = "member"
        self.assertIn("机器人在来源群是普通成员", await self.handle(await self.flag()))
        self.roles[BOT] = "admin"
        self.roles[USER] = "owner"
        self.router.flags.clear()
        self.assertIn("发言人是群主或管理员", await self.handle(await self.flag()))
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_ban"))

    async def test_distinguishes_role_query_failures_and_retries_before_writes(self):
        self.configure(punish=True, recall=True)
        key = await self.flag()
        original = self.call
        failing = [USER, BOT]

        async def flaky_lookup(action, **params):
            if (
                action == "get_group_member_info"
                and failing
                and params["user_id"] == failing[0]
            ):
                failing.pop(0)
                raise TimeoutError
            return await original(action, **params)

        self.call = flaky_lookup
        for expected in ("发言人", "机器人"):
            reply = await self.handle(key)
            self.assertIn(f"核实{expected}在来源群的身份", reply)
            self.assertIn("重新回复", reply)
            self.assertFalse(self.actions("delete_msg"))
            self.assertFalse(self.actions("set_group_ban"))
            with self.store.db() as db:
                self.assertEqual(
                    db.execute("SELECT count(*) FROM violations").fetchone()[0], 0
                )
        self.assertIn("已撤回", await self.handle(key))
        self.assertEqual(self.actions("delete_msg"), [{"message_id": 22}])
        self.assertEqual(len(self.actions("set_group_ban")), 1)

    async def test_missing_grant_and_unverified_recall_are_not_reported_as_success(
        self,
    ):
        self.configure(recall=True)
        self.config["message_groups"] = []
        self.assertIn("未授权", await self.handle(await self.flag()))
        self.assertFalse(self.actions("delete_msg"))
        self.router.flags.clear()
        self.config["message_groups"] = [SCOPE]
        self.fail_actions.add("delete_msg")
        key = await self.flag(mid=-171)
        msg = await self.handle(key)
        self.assertIn("未能确认撤回", msg)
        self.assertNotIn("已撤回", msg)
        self.assertIn("重复", await self.handle(key))
        self.assertEqual(self.actions("delete_msg"), [dict(message_id=-171)])

    async def test_all_default_and_custom_fields_have_safe_previews(self):
        for key, scene in review_texts.SCENES.items():
            with self.subTest(kind=key):
                self.assertEqual(review_texts.validate(key, scene.text), scene.text)
                for target in ("current", "custom", "private"):
                    body = dict(
                        scope="*",
                        action="review_template_preview",
                        kind=key,
                        text=scene.text,
                        target=target,
                    )
                    result = await self.panel.action(body)
                    self.assertTrue(result["parts"], key)
                    if target != "current":
                        self.assertFalse(any(p["mention"] for p in result["parts"]))
        self.assertFalse(self.calls)

    async def test_join_template_upgrade_is_selective_and_runs_only_once(self):
        legacy = "【入群审核】\n申请人　{昵称}（QQ {QQ}）\nQQ 等级　{等级}\n入群申请　{申请内容}\n{原因}"
        custom = "请核实 {昵称}（{QQ}）\n{等级} · {申请内容}\n{原因}"
        for n, text in enumerate((legacy, custom)):
            with self.subTest(case=n):
                store = Community(self.store.path.with_name(f"legacy-{n}.db"))
                review_texts.save(store, dict(join=dict(rev=0, text=text)))
                with store.db() as db:
                    db.execute("PRAGMA user_version=0")
                upgraded = Community(store.path)
                with upgraded.db() as db:
                    rev, body = review_texts.latest(db)["join"]
                    self.assertEqual(
                        db.execute(
                            "SELECT body FROM review_templates WHERE kind='join' AND rev=1"
                        ).fetchone()[0],
                        text,
                    )
                if text == custom:
                    self.assertEqual((rev, body), (1, custom))
                else:
                    self.assertEqual(rev, 2)
                    self.assertIn("{性别}", body)
                    self.assertNotIn("\n\n", body)
                    review_texts.save(upgraded, dict(join=dict(rev=rev, text=legacy)))
                    self.assertEqual(
                        review_texts.active(Community(store.path))["join"], legacy
                    )

    async def test_validation_atomic_edits_conflicts_and_reload(self):
        def save(changes):
            return self.panel.action(
                dict(scope="*", action="review_templates_save", changes=changes)
            )

        join = dict(rev=0, text="审核 {QQ} {昵称} {申请内容} {原因}")
        message = dict(rev=0, text="请核对 {提及} 的发言")
        for bad in (
            "",
            "{QQ} {flag}",
            "{QQ} [CQ:at,qq=all]",
            "{QQ} {未知}",
            "{QQ} {QQ",
            "{QQ}" + "字" * 421,
        ):
            self.assertIn("error", await save(dict(join=dict(rev=0, text=bad))))
        self.assertIn(
            "error", await save(dict(join=join, message=dict(rev=0, text="{QQ}")))
        )
        self.assertFalse(review_texts.active(self.store))
        self.assertIn(
            "error",
            await self.panel.action(
                dict(
                    scope=SCOPE, action="review_templates_save", changes=dict(join=join)
                )
            ),
        )
        self.assertNotIn("error", await save(dict(join=join)))
        conflict = await save(dict(message=message, join=join))
        self.assertEqual(conflict["code"], "conflict")
        self.assertEqual(
            next(
                d["text"] for d in conflict["latest"]["items"] if d["kind"] == "message"
            ),
            review_texts.SCENES["message"].text,
        )
        self.assertNotIn("message", review_texts.active(self.store))
        self.assertEqual(
            review_texts.active(Community(self.store.path))["join"], join["text"]
        )
        self.configure(join_mode="manual")
        await self.join("申请 {昵称} [CQ:at,qq=all]")
        msg = self.sends()[0]
        self.assertIn("审核 10002 小雪", msg)
        self.assertIn("{昵称}", msg)
        self.assertNotIn("CQ:", msg)
        self.assertIn("15 分钟", msg)
        default = review_texts.SCENES["join"].text
        await save(dict(join=dict(rev=1, text=default)))
        self.assertEqual(review_texts.active(self.store)["join"], default)
        with self.store.db() as db:
            self.assertEqual(
                db.execute("SELECT body FROM review_templates WHERE rev=1").fetchone()[
                    0
                ],
                join["text"],
            )
            self.assertIsNone(
                db.execute("SELECT body FROM review_templates WHERE rev=2").fetchone()[
                    0
                ]
            )
