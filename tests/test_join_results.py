"""入群结果使用申请时的资料，审核去向和权限检查与待审通知一致。"""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager import review_texts
from astrbot_plugin_qgroup_manager.community import Community
from astrbot_plugin_qgroup_manager.rule_templates import fixed
from test_review_flows import GROUP, OWNER, SCOPE, USER, ReviewFixture


class JoinResults(ReviewFixture):
    def setUp(self):
        super().setUp()
        self.configure(join_mode="rules", join_result_notice=True)
        self.config.update(semantic_groups=[SCOPE], fallback_provider="demo")
        self.model = AsyncMock(return_value=("allow", 1))
        self.review.semantic = SimpleNamespace(match_rule=self.model)

    async def test_current_group_profile_and_answer_shared_with_grade_check(self):
        self.configure(join_level=8, join_allow=["其他", "同意群规"])
        await self.join("同意群规")
        self.model.assert_not_awaited()
        self.assertEqual(len(self.actions("get_stranger_info")), 1)
        self.assertEqual(len(self.actions("set_group_add_request")), 1)
        self.assertEqual(self.actions("send_group_msg")[0]["group_id"], GROUP)
        self.assertEqual(
            self.sends(),
            [
                (
                    "【入群审核结果】\n申请人　小雪（QQ 10002）\n"
                    "QQ 等级　35 级　·　性别　女\n入群申请　同意群规\n\n"
                    "命中硬规则「通过回答」第 2 条\n已通过入群。"
                )
            ],
        )
        self.assertFalse(self.review.pending)
        sample = await self.panel.join_preview(
            SCOPE, self.store.config(SCOPE), USER, "同意群规", False
        )
        self.assertEqual(sample["basis"], "命中硬规则「通过回答」第 2 条")

    async def test_hard_rules_show_safe_names_and_indices_without_model(self):
        rows = (
            fixed("message", "allow", "bet")
            + fixed("join", "allow", "link")
            + fixed("message", "human", "trade")
            + fixed("join", "deny", "rebate")
            + fixed("join", "allow", "同好", mode="contains")
            + fixed("join", "deny", "违规", mode="exact")
        )
        rows[1]["enabled"] = False
        self.configure(
            join_deny=["交易", "abc"],
            join_allow=["项目ＡＢＣ"],
            fixed_rules=rows,
        )
        cases = (
            ("项目ＡＢＣ", "「拒绝词」第 2 条", False),
            ("做单日结赚佣金", "「刷单返利」（固定规则第 2 条）", False),
            ("游戏同好", "「包含关键词」（固定规则第 3 条）", True),
            ("违规", "「精确匹配」（固定规则第 4 条）", False),
        )
        for n, (text, label, passed) in enumerate(cases):
            with self.subTest(n=n):
                self.calls.clear()
                await self.join(text, str(n))
                self.assertEqual(len(self.sends()), 1)
                body = self.sends()[0]
                self.assertIn("命中硬规则" + label, body)
                self.assertIn("已通过入群" if passed else "已拒绝入群", body)
                self.assertEqual(
                    self.actions("set_group_add_request")[0]["approve"], passed
                )
                self.assertIn("小雪（QQ 10002）", body)
                self.assertEqual(len(self.actions("get_stranger_info")), 1)
        self.model.assert_not_awaited()
        sample = await self.panel.join_preview(
            SCOPE, self.store.config(SCOPE), USER, cases[1][0], False
        )
        self.assertIn("第 2 条 · 刷单返利", sample["basis"])

    async def test_account_and_attempt_limits_take_precedence(self):
        self.configure(join_block=[str(USER)], join_allow=["好"], join_attempts=1)
        await self.join("好")
        self.assertIn("命中硬规则「入群拒绝名单」", self.sends()[0])
        self.configure(join_block=[])
        await self.join("好", "again")
        self.assertIn("命中硬规则「24 小时内申请次数超限」", self.sends()[-1])
        self.model.assert_not_awaited()
        self.assertEqual(
            [r["approve"] for r in self.actions("set_group_add_request")],
            [False, False],
        )

    async def test_model_conclusion_is_brief_on_all_routes(self):
        self.configure(
            join_llm_rules=["允许：内部条件甲", "拒绝：内部条件乙"],
            review_mode="current",
            review_users=[str(OWNER)],
        )
        for hint, number, expected in [
            ("allow", 1, "群助手判断通过。"),
            ("deny", 2, "群助手判断拒绝。"),
        ]:
            self.calls.clear()
            self.model.return_value = (hint, number)
            await self.join("问题：玩的什么游戏？\n答案：方舟", hint)
            self.assertEqual(len(self.actions("get_stranger_info")), 1)
            self.assertEqual(len(self.sends()), 2)
            for body in self.sends():
                self.assertEqual(body.split("\n\n")[-1], expected)
                self.assertIn("小雪（QQ 10002）", body)
                self.assertIn("入群申请　问题：玩的什么游戏？ 答案：方舟", body)
                for token in (
                    "内部条件",
                    "LLM",
                    "第 1 条",
                    "第 2 条",
                    "硬规则",
                    "自动审核",
                ):
                    self.assertNotIn(token, body)
        self.assertEqual(self.model.await_count, 2)

    async def test_level_gate_overrides_model_allow_and_never_claims_success(self):
        self.configure(join_level=40, join_human=False, join_default="deny")
        await self.join()
        self.model.assert_awaited_once()
        self.assertFalse(self.actions("set_group_add_request")[0]["approve"])
        result = self.sends()[0]
        self.assertIn("未达到自动通过所需的 40 级", result)
        self.assertIn("按本群默认设置，已拒绝入群", result)
        for word in ("群助手判断", "已通过入群", "请管理员审核", "命中硬规则"):
            self.assertNotIn(word, result)

    async def test_default_policy_does_not_impersonate_model(self):
        self.configure(join_human=False, join_default="allow")
        self.model.return_value = ("uncertain", None)
        await self.join()
        self.assertIn("按本群默认设置，已通过入群。", self.sends()[0])
        self.assertNotIn("群助手判断", self.sends()[0])
        self.assertNotIn("命中硬规则", self.sends()[0])

    async def test_profile_only_fetched_after_success_when_needed(self):
        self.configure(join_deny=["广告"])
        self.fail_actions.add("set_group_add_request")
        await self.join("广告")
        self.assertFalse(self.actions("get_stranger_info") or self.sends())
        self.fail_actions.clear()
        self.configure(review_mode="none", review_users=[])
        await self.join("广告", "no-dest")
        self.assertFalse(self.actions("get_stranger_info") or self.sends())
        self.configure(review_mode="current")
        self.fail_actions.add("get_stranger_info")
        await self.join("广告", "visible")
        self.assertEqual(
            [k for k, _ in self.calls[-3:]],
            ["set_group_add_request", "get_stranger_info", "send_group_msg"],
        )
        self.assertIn("未获取（QQ 10002）", self.sends()[0])
        self.assertIn("已拒绝入群", self.sends()[0])
        self.assertEqual(len(self.actions("get_stranger_info")), 1)
        self.assertEqual(len(self.actions("set_group_add_request")), 3)

    async def test_receipt_route_changes_during_lookup_cancel_delivery(self):
        self.configure(join_allow=["同意"])
        original = self.call

        async def changed(action, **params):
            if action == "get_stranger_info":
                self.configure(review_mode="custom", review_group="77777")
            return await original(action, **params)

        self.call = changed
        await self.join("同意")
        self.assertEqual(len(self.actions("set_group_add_request")), 1)
        self.assertTrue(self.actions("get_stranger_info"))
        self.assertFalse(self.sends())

    async def test_hidden_level_and_sensitive_inputs_remain_safe(self):
        self.configure(join_deny=["联系方式", "验证码"])
        self.profile.update(isHideQQLevel=True, nickname="小雪[CQ:at,qq=all]")
        await self.join("联系方式 13300000000 https://example.net/test\n[CQ:at,qq=all]")
        msg = self.sends()[0]
        self.assertIn("小雪", msg)
        self.assertIn("QQ 等级　已隐藏", msg)
        self.assertIn("性别　女", msg)
        self.assertIn("链接已隐藏", msg)
        for secret in ("request-a", "13300000000", "https", "35 级", "[CQ:"):
            self.assertNotIn(secret, msg)
        self.assertTrue(self.actions("send_group_msg")[0]["auto_escape"])
        self.profile.update(user_id=OWNER)
        await self.join("验证码 123456", "mismatch")
        msg = self.sends()[-1]
        self.assertIn("已隐藏敏感信息", msg)
        self.assertNotIn("123456", msg)
        self.assertNotIn("小雪", msg)

    async def test_legacy_template_is_kept_and_new_variables_available(self):
        legacy = "原有文案 {QQ} {审核结果} · {审核方式}\n{审核依据}"
        review_texts.save(self.store, {"join_result": {"text": legacy, "rev": 0}})
        self.assertEqual(
            review_texts.active(Community(self.store.path))["join_result"], legacy
        )
        self.configure(join_allow=["同意"])
        await self.join("同意")
        self.assertFalse(self.actions("get_stranger_info"))
        self.assertEqual(
            self.sends(),
            ["原有文案 10002 已通过入群 · 硬规则\n命中硬规则「通过回答」第 1 条"],
        )
        text = "{昵称} {QQ} {性别} {等级} 第{申请次数}次 {申请内容}\n{审核结论}"
        review_texts.save(self.store, {"join_result": {"text": text, "rev": 1}})
        await self.join("同意", "second")
        self.assertIn("小雪 10002 女 35 级 第2次 同意", self.sends()[-1])
        self.assertEqual(len(self.actions("get_stranger_info")), 1)

    async def test_all_preview_templates_use_the_actual_verdict(self):
        options = {
            "scope": "*",
            "action": "review_template_preview",
            "kind": "join_result",
            "text": review_texts.SCENES["join_result"].text,
        }
        for target in ("current", "custom", "private"):
            for key, sample in review_texts.JOIN_EXAMPLES.items():
                preview = await self.panel.action(
                    dict(options, target=target, example=key)
                )
                msg = preview["parts"][0]["text"]
                self.assertTrue(msg.endswith(sample["审核结论"]))
                self.assertIn("山茶（QQ 10002345）", msg)
                self.assertEqual("来源群" in msg, target != "current")
        self.assertIn("error", await self.panel.action(dict(options, example=[])))
        self.assertFalse(self.calls)
