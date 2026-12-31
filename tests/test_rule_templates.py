"""模板只补充当前群缺少的规则，引用和试跑本身无副作用。"""

import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager.community import Community, check, validate
from astrbot_plugin_qgroup_manager.fixed import TEMPLATES, first
from astrbot_plugin_qgroup_manager.notices import render
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.rule_templates import GENERAL, PARTS, quote
from astrbot_plugin_qgroup_manager.semantics import excerpt

GROUP = "10001:12345"
STANDARD = [p for p in PARTS if p != "join_llm_rules"]


def apply(parts=STANDARD, shared=None, draft=None, scope=GROUP):
    return quote("general", parts, scope, shared or {}, draft or {})


class RuleTemplates(unittest.TestCase):
    def test_safe_baseline_and_normal_messages(self):
        cfg = validate(apply()["patch"])
        self.assertEqual(cfg["group_rules"], GENERAL["public"])
        self.assertEqual(len(cfg["fixed_rules"]), 27)
        self.assertEqual(len(cfg["llm_rules"]), 6)
        self.assertTrue(all(excerpt(r) for r in cfg["llm_rules"]))
        self.assertFalse(cfg["join_llm_rules"])
        self.assertEqual(cfg["join_mode"], "off")
        self.assertEqual(cfg["behavior_action"], "observe")
        for key in (
            "punish",
            "recall",
            "escalate",
            "llm_all",
            "welcome",
            "review_users",
            "review_group",
            "newcomer",
            "join_result_notice",
        ):
            self.assertFalse(cfg[key], key)
        for text in (
            "普通交流，今天谁在线？",
            "https://example.com",
            "大家注意，招募刷单兼职，日结返佣，私聊报名 是骗局",
            "小心刷单返利，不要转账！",
            "请问这份防骗公告能转发吗？",
        ):
            self.assertEqual(check(cfg, 10003, text, 1, "18:00"), "clear", text)
        for k in ("task_offer", "bet_offer"):
            text = TEMPLATES[k][2]
            self.assertEqual(first(cfg, "message", text)[1]["action"], "deny")
            self.assertEqual(first(cfg, "join", text)[1]["action"], "human")
        self.assertEqual(check(cfg, 10003, "好", 8, "18:00"), "flood")
        self.assertEqual(first(cfg, "message", "加群：123456")[1]["action"], "human")
        self.assertEqual(first(cfg, "title", "官方客服")[1]["action"], "human")
        self.assertEqual(first(cfg, "card", "群主助理")[1]["action"], "human")

    def test_merge_keeps_disabled_overrides_and_is_idempotent(self):
        draft = dict(
            group_rules="本群自定义",
            welcome="原欢迎语",
            fixed_rules=[
                dict(GENERAL["message"][0], enabled=False),
                dict(GENERAL["message"][1], action="allow"),
            ],
            words=["已配置"],
            exempt=["10008"],
            review_group="88888",
            llm_rules=[GENERAL["llm_rules"][0].replace("允许：", "拒绝: ")],
        )
        shared = dict(flood=6, window=15, behavior_action="human")
        before = deepcopy(draft)
        result = apply(shared=shared, draft=draft)
        self.assertEqual(draft, before)
        self.assertEqual(set(result["patch"]), {"fixed_rules", "llm_rules"})
        merged = draft | result["patch"]
        self.assertEqual(merged["fixed_rules"][:2], before["fixed_rules"])
        self.assertEqual(len(merged["llm_rules"]), len(GENERAL["llm_rules"]))
        self.assertEqual(merged["llm_rules"][0], draft["llm_rules"][0])
        self.assertFalse(first(merged, "message", TEMPLATES["task_offer"][2]))
        self.assertEqual(
            first(merged, "message", TEMPLATES["bet_offer"][2])[1]["action"], "allow"
        )
        again = apply(shared=shared, draft=merged)
        self.assertFalse(again["patch"])
        self.assertEqual(again["added"], 0)
        self.assertTrue(again["skipped"])

    def test_per_group_and_global_scope(self):
        self.assertEqual(apply(["public"])["patch"], {"group_rules": GENERAL["public"]})
        with self.assertRaises(ValueError):
            apply(["public"], scope="*")
        patch = apply(["message", "join"], scope="*")["patch"]
        self.assertEqual(set(patch), {"fixed_rules"})
        self.assertFalse(apply(["message"], shared=patch)["patch"])
        rules = apply(["join_llm_rules"])["patch"]
        self.assertEqual(set(rules), {"join_llm_rules"})
        self.assertTrue(
            all(r.startswith("拒绝：") and excerpt(r) for r in rules["join_llm_rules"])
        )

    def test_inherited_priority_and_no_aliasing(self):
        row = dict(
            scene="message",
            mode="contains",
            action="allow",
            enabled=True,
            value="私聊报名",
        )
        shared = {"fixed_rules": [row]}
        patch = apply(["message"], shared=shared)["patch"]
        self.assertEqual(first(patch, "message", TEMPLATES["task_offer"][2]), (1, row))
        patch["fixed_rules"][1]["value"] = "changed"
        self.assertEqual(GENERAL["message"][0]["value"], "task_offer")
        self.assertEqual(shared["fixed_rules"], [row])

    def test_capacity_preserves_the_draft(self):
        rows = [
            dict(
                scene="message",
                mode="exact",
                action="human",
                enabled=True,
                value=str(i),
            )
            for i in range(47)
        ]
        for draft in (
            {"fixed_rules": rows},
            {"llm_rules": [f"允许：已有规则{i}" for i in range(10)]},
        ):
            before = deepcopy(draft)
            with self.assertRaises(ValueError):
                apply(draft=draft)
            self.assertEqual(draft, before)
        for parts in (
            [],
            ["message", "message"],
            ["risk_permissions"],
            ["wrong"],
            "public",
        ):
            with self.assertRaises(ValueError):
                apply(parts)

    def test_notice_expands_only_the_chosen_public_text_once(self):
        cfg = validate(
            dict(
                welcome="欢迎 {提及}\n{群规}",
                newcomer_notice="{群规}",
                group_rules="专属内容 {提及}",
                llm_rules=["拒绝：不公开"],
            )
        )
        parts = render(cfg, ["welcome", "newcomer_notice"], 10003, 12345, "小明", {})
        self.assertEqual(sum(p["type"] == "at" for p in parts), 1)
        text = "".join(p["data"].get("text", "") for p in parts)
        self.assertEqual(text.count("专属内容 {提及}"), 1)
        self.assertNotIn("不公开", text)


class TemplateAPI(unittest.IsolatedAsyncioTestCase):
    async def test_global_library_and_group_scopes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Community(Path(tmp) / "community.db")
            config = {"enabled_groups": []}
            panel = Panel(SimpleNamespace(store=store, config=config))
            create = dict(
                action="save_template",
                scope="*",
                name="默认群规",
                values={"group_rules": "友善"},
            )
            key = (await panel.action(create))["template"]
            config["enabled_groups"] = [GROUP]
            req = dict(
                scope="*",
                template=key,
                parts=["public"],
                rev=0,
                shared_rev=0,
                values={},
                targets={GROUP: 0},
            )
            for action in (
                "create_template",
                "quote_template",
                "batch_preview",
                "batch_apply",
            ):
                self.assertIn("error", await panel.action(req | {"action": action}))
            for action in ("save_template", "remove_template"):
                self.assertIn(
                    "error",
                    await panel.action(
                        create | {"scope": GROUP, "action": action, "template": key}
                    ),
                )
            preview = await panel.action(
                req | {"action": "quote_template", "scope": GROUP}
            )
            self.assertEqual(preview["patch"], {"group_rules": "友善"})
            self.assertIn(
                "error",
                await panel.action(
                    req | {"action": "batch_preview", "scope": GROUP, "targets": {}}
                ),
            )
            self.assertNotIn(
                "error", await panel.action(req | {"action": "remove_template"})
            )
            self.assertEqual(store.current(GROUP), (0, {}))
            self.assertEqual(store.current("*"), (0, {}))

    async def test_preview_is_read_only_and_rejects_stale_or_unmanaged_groups(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Community(Path(tmp) / "community.db")
            model = AsyncMock()
            panel = Panel(
                SimpleNamespace(
                    store=store, config={"enabled_groups": [GROUP]}, semantic=model
                )
            )
            request = dict(
                action="quote_template",
                scope=GROUP,
                shared_rev=0,
                rev=0,
                template="general",
                parts=STANDARD,
                values={},
            )
            plan = await panel.action(request)
            self.assertIn("group_rules", plan["patch"])
            self.assertEqual(store.current(GROUP), (0, {}))
            self.assertEqual(store.current("*"), (0, {}))
            with self.assertRaises(ValueError):
                await panel.action(request | {"scope": "10002:12345"})
            self.assertIn("error", await panel.action(request | {"template": "wrong"}))
            store.save("*", 0, dict(duplicate_limit=3))
            self.assertIn("error", await panel.action(request))
            store.save(GROUP, 0, dict(group_rules="原内容"))
            self.assertIn("error", await panel.action(request | {"shared_rev": 1}))
            self.assertEqual(store.config(GROUP)["group_rules"], "原内容")
            model.assert_not_awaited()
