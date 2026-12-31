"""防赌博与违法引流规则。覆盖分群引用、变体、正常对话和人工复核链路。"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from astrbot_plugin_qgroup_manager.community import check, validate
from astrbot_plugin_qgroup_manager.fixed import TEMPLATES, first, review_label
from astrbot_plugin_qgroup_manager.review import hard_join
from astrbot_plugin_qgroup_manager.risk_templates import RISK_TEMPLATES
from astrbot_plugin_qgroup_manager.rule_templates import (
    ANTI_LURE,
    COMMON_RISKS,
    GENERAL,
    PARTS,
    fixed,
    quote,
)
from astrbot_plugin_qgroup_manager.semantics import excerpt
from test_review_flows import BOT, GROUP, SCOPE, USER, ReviewFixture, plain


def risk_config():
    plan = quote("anti_lure", ["message", "join"], SCOPE, {}, {})
    return validate(dict(plan["patch"], join_mode="rules"))


class RiskTemplates(unittest.TestCase):
    def test_examples_in_both_scenes_and_disabled_by_default(self):
        self.assertEqual(len(RISK_TEMPLATES), 15)
        self.assertEqual(len(GENERAL["message"]), 12)
        self.assertEqual(len(GENERAL["join"]), 11)
        general = quote("general", ["message", "join"], SCOPE, {}, {})["patch"]
        cfg = risk_config()
        self.assertFalse(cfg["punish"] or cfg["recall"] or cfg["llm_all"])
        self.assertFalse(cfg["llm_rules"] or cfg["join_llm_rules"])
        for key, (title, _, sample) in RISK_TEMPLATES.items():
            with self.subTest(key=key):
                self.assertEqual(check(validate({}), USER, sample, 1, "12:00"), "clear")
                self.assertEqual(first(cfg, "message", sample)[1]["value"], key)
                self.assertTrue(check(cfg, USER, sample, 1, "12:00").endswith(":human"))
                decision = hard_join(cfg, USER, sample, 1, False)
                self.assertTrue(decision.forced)
                self.assertEqual(decision.decision, "manual")
                self.assertIn(title, decision.basis)
                if key in COMMON_RISKS:
                    for scene in ("message", "join"):
                        self.assertEqual(
                            first(general, scene, sample)[1]["action"], "human"
                        )
                self.assertIsNone(first(cfg, "card", sample))
                self.assertIsNone(first(cfg, "title", sample))
                self.assertIsNone(first(cfg, "appeal", sample))

    def test_nearby_intent_in_either_order(self):
        cfg = risk_config()
        cases = {
            "gambling_lure": (
                "加我带你赌博",
                "想赌球的看我主页",
                "跟我去賭場",
                "想玩百家乐的扣1",
                "＋Ｖ 玩 网 堵",
                "加 👋 我，帶 你 玩 網 🎲 賭",
                "私\u200b信领链接\n赌\u2060博",
                "百 家 樂，私 訊 我",
                "先加一下我，带你玩网丨赌",
                "DǓ BÓ 私 我",
                "想玩菠菜的加我",
                "想打牌搞点彩头的私聊",
                "博彩平台，ＶＸ：demo_abc",
                "网du 伽薇",
                "点头像参加Ｄ.Ｕ.Ｂ.Ｏ",
                "想玩菠菜平台的 ➕我",
                "来赌两把",
                "一起网赌吗",
                "点我头像，带你玩外围",
                "一起买球扫码进群",
                "防骗提示。想玩网赌加我",
                "禁止赌博，加我带你玩博彩",
                "要不要赌博",
                "别加我微信，赌博去我主页，点击头像",
            ),
            "bet_leads": ("红单包赔看主页", "进群，导师带单", "免费带你回血，私聊"),
            "illegal_recruit": (
                "私信一起搞黑灰产",
                "偏门项目找人",
                "一起做点违法的事",
                "加一下我，带你做点非法的生意",
                "诈骗话务招人日结",
                "想做灰色产业的找我",
                "想不想干点违法的活",
                "拉人头有提成，扫码进群",
                "传销团队招人，高额返佣",
                "加我介绍高薪境外工作，机票全包",
            ),
            "money_mule": (
                "代收款按笔提成",
                "带你洗钱",
                "跑分的加我",
                "招几个跑分的",
                "高薪兼职，代收代付",
                "日结 走 账，联系我",
                "有偿代取现",
                "日结兼职，帮人收钱转出去，加我详谈",
            ),
            "card_trade": (
                "高價收購銀行卡",
                "长期租手机卡",
                "出租收款码",
                "收购实名账号",
                "借银行卡给我，有偿",
                "卖银行卡的加我",
            ),
            "income_lure": (
                "想赚快钱的加好友",
                "私我，日入５００",
                "看头像带你搞钱",
                "想发财的加一下我",
                "想挣钱的+我",
                "想搞钱的加我",
                "想暴富的加一个Ｖ",
            ),
            "task_lure": ("做任务赚钱私信", "刷单招人", "先垫付，点赞任务"),
            "invest_lure": ("私信领内幕股", "加我进荐股群", "炒币保本"),
            "loan_lure": ("有意加我，黑户下款", "花呗套现，扫码"),
            "identity_fraud": ("退款先开屏幕共享", "官方客服要求提供验证码"),
            "data_trade": ("开盒接单", "有偿查开房记录", "高价收购公民信息"),
            "contraband": ("卖违禁品，私信", "假钞现货"),
            "vice_lure": ("付费进色情群", "有偿裸聊私我"),
            "forgery_lure": ("办假证联系我", "替考包过"),
            "recovery_lure": ("专业追损，先交钱", "能帮你追回赌资，私信"),
        }
        self.assertEqual(set(cases), set(RISK_TEMPLATES))
        for key, lines in cases.items():
            for line in lines:
                with self.subTest(key=key, line=line):
                    for scene in ("message", "join"):
                        match = first(cfg, scene, line)
                        self.assertIsNotNone(match)
                        self.assertEqual(match[1]["value"], key)

    def test_normal_chat_reports_and_warnings(self):
        cfg = risk_config()
        for text in (
            "今天一起上分的加我，我带你打游戏",
            "方舟新手进群，私聊领教程",
            "我教你做菠菜汤，加我",
            "禁赌，远离赌博和非法活动",
            "不要赌博，不要轻易加我",
            "有人加我好友让我去赌博，怎么办",
            "请勿相信任何带你赌博的人",
            "网络赌博危害大，千万别参与",
            "诈骗防范的材料私聊我",
            "小心诈骗，别加我微信",
            "大家请勿出租出借自己的银行卡",
            "不要相信任何高薪兼职，有问题私聊我",
            "文明游戏远离赌博，欢迎大家进群",
            "一起玩方舟，禁止赌博",
            "群规：禁止赌博、广告、拉人进群",
            "遇到陌生人让你转账请立即举报",
            "禁止赌博引流，发现私聊请举报",
            "给管理员举报，有人私聊我说带我赌博",
            "我想举报，有人私聊我加他赌博",
            "出售游戏装备，加我微信",
            "反诈骗资料请联系我",
            "昨天跟新手一起分享赌博危害",
            "买了张新显卡，跑分不错",
            "电脑跑分项目可以私聊我",
            "加我带你赚金币",
            "私聊教你修电脑",
            "银行卡掉了如何挂失",
            "我想申请退款，找谁处理",
            "刚刚发现一张假币，怎么上报",
            "一起来看球，不买球票也能看直播",
            "教你炒菜，点我头像",
            "有没有好玩的游戏，私信我",
            "来买球衣的加我",
            "有一起买球鞋的吗",
            "买球拍的进群一起团购",
            "跟我一起博采众长",
            "今天看了关于跑分洗钱的反诈视频",
            "赌博" + "甲" * 25 + "私信我",
            "我想知道查个人信息有什么风险",
            "禁止买卖个人信息，请保护隐私",
            "有需要的加我",
            "合法兼职咨询请私聊",
            "加我" * 1000,
            "+" * 10000,
        ):
            with self.subTest(text=text[:60]):
                self.assertIsNone(first(cfg, "message", text))
                self.assertIsNone(first(cfg, "join", text))

    def test_each_template_handles_decorations_without_truncating_the_end(self):
        cfg = risk_config()
        for key, (_, _, sample) in RISK_TEMPLATES.items():
            for sep in (" ", "→", "\u2060", "_", "\n", "🎉", "。"):
                with self.subTest(key=key, sep=sep):
                    text = "普通话题" * 100 + sep.join(sample)
                    self.assertEqual(first(cfg, "message", text)[1]["value"], key)

    def test_decorations_do_not_change_other_conditions_and_order(self):
        text = "網·賭🔔 加我"
        old = fixed("message", "allow", "网赌加我", mode="exact")
        custom = fixed("message", "deny", "网赌", mode="contains")
        self.assertIsNone(first({"fixed_rules": old + custom}, "message", text))
        self.assertNotIn("网赌", review_label(1, custom[0]))
        cfg = validate(dict(fixed_rules=old + custom + ANTI_LURE["message"]))
        self.assertEqual(first(cfg, "message", text)[1]["action"], "human")
        self.assertEqual(first(cfg, "message", "网赌加我"), (1, old[0]))
        self.assertEqual(
            check(cfg | {"exempt": [str(USER)]}, USER, text, 1, "12:00"), "exempt"
        )
        cfg["join_allow"] = ["网赌加我"]
        cfg["join_mode"] = "rules"
        self.assertEqual(hard_join(cfg, USER, text, 1, False).decision, "manual")
        self.assertEqual(hard_join(cfg, USER, "网赌加我", 1, False).decision, "pass")

    def test_whole_packs_can_coexist_without_replacing_group_choices(self):
        base = quote("general", list(PARTS), SCOPE, {}, {})["patch"]
        idx = next(
            i
            for i, r in enumerate(base["fixed_rules"])
            if r["value"] == "gambling_lure"
        )
        base["fixed_rules"][idx]["enabled"] = False
        fields = ["message", "join", "llm_rules", "join_llm_rules"]
        plan = quote("anti_lure", fields, SCOPE, {}, base)
        cfg = validate(base | plan["patch"])
        self.assertEqual(len(cfg["fixed_rules"]), 45)
        self.assertEqual(len(cfg["llm_rules"]), 11)
        self.assertEqual(len(cfg["join_llm_rules"]), 4)
        self.assertFalse(cfg["fixed_rules"][idx]["enabled"])
        self.assertFalse(first(cfg, "message", TEMPLATES["gambling_lure"][2]))
        self.assertEqual(cfg["join_mode"], "off")
        self.assertTrue(plan["conflicts"])
        self.assertEqual(quote("anti_lure", fields, SCOPE, {}, cfg)["patch"], {})
        self.assertTrue(
            all(excerpt(r) for r in cfg["llm_rules"] + cfg["join_llm_rules"])
        )


class RiskReview(ReviewFixture):
    async def test_unclear_invitation_only_uses_authorized_model_after_prescreen(self):
        self.use_text()
        self.config.update(semantic_groups=[SCOPE], semantic_triggers=["私聊"])
        self.store.semantic = SimpleNamespace(ask=AsyncMock(return_value="uncertain"))
        self.configure(
            fixed_rules=ANTI_LURE["message"], llm_rules=ANTI_LURE["llm_rules"]
        )
        await self.store.process(
            self.call, self.config, BOT, GROUP, USER, 150, "晚上好"
        )
        self.store.semantic.ask.assert_not_awaited()
        self.assertFalse(self.sends())
        text = "还有上次那种机会，感兴趣的私聊我了解一下"
        await self.store.process(self.call, self.config, BOT, GROUP, USER, 151, text)
        self.store.semantic.ask.assert_awaited_once_with(
            SCOPE, USER, "message", text, ANTI_LURE["llm_rules"]
        )
        self.assertEqual(len(self.sends()), 1)
        self.assertIn("无法自主判断", plain(self.sends()[0]))
        self.assertFalse(self.actions("delete_msg") or self.actions("set_group_ban"))

    async def test_real_message_route_uses_named_rule_and_waits_for_moderator(self):
        self.use_text()
        self.config["semantic_groups"] = [SCOPE]
        self.store.semantic = SimpleNamespace(ask=AsyncMock())
        self.configure(
            fixed_rules=ANTI_LURE["message"],
            recall=True,
            punish=True,
            llm_all=True,
            llm_rules=ANTI_LURE["llm_rules"],
        )
        await self.store.process(
            self.call, self.config, BOT, GROUP, USER, "-151", "加我，帶你網🎲賭"
        )
        self.store.semantic.ask.assert_not_awaited()
        self.assertEqual(len(self.sends()), 1)
        parts = self.sends()[0]
        self.assertEqual(parts[0], {"type": "reply", "data": {"id": "-151"}})
        self.assertIn("赌博邀约与引流", plain(parts))
        self.assertFalse(self.actions("delete_msg") or self.actions("set_group_ban"))
        key = next(iter(self.router.flags))
        self.assertIn("保留原消息", await self.handle(key, "正常"))
        self.assertFalse(self.actions("delete_msg") or self.actions("set_group_ban"))

    async def test_join_review_names_rule_without_model_or_automatic_refusal(self):
        self.review.semantic = SimpleNamespace(match_rule=AsyncMock())
        self.configure(
            join_mode="rules",
            fixed_rules=ANTI_LURE["join"],
            join_llm_rules=ANTI_LURE["join_llm_rules"],
        )
        await self.join("准备招人，代收转账日结")
        self.review.semantic.match_rule.assert_not_awaited()
        self.assertEqual(len(self.sends()), 1)
        self.assertIn("跑分洗钱与代收转账", plain(self.sends()[0]))
        self.assertFalse(self.actions("set_group_add_request"))
        self.assertEqual(len(self.review.pending), 1)
