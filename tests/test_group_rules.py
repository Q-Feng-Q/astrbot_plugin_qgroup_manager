"""v0.15 分群规则检查。仅使用临时 SQLite，不连接或模拟 QQ、模型。"""

import asyncio
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager.community import Community, check, validate
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.review import hard_join
from astrbot_plugin_qgroup_manager.rule_checks import conflict_hints
from astrbot_plugin_qgroup_manager.rule_templates import GENERAL, Library, fixed, quote
from astrbot_plugin_qgroup_manager.semantics import (
    Semantic,
    candidate,
    daily_budget,
    excerpt,
    hard_content,
    message_key,
)
from astrbot_plugin_qgroup_manager.template_links import compare

A = "10001:12345"
B = "10002:23456"


class Rules(unittest.TestCase):
    def test_deny_and_prescreen_use_normalized_text(self):
        cfg = validate(
            dict(
                words=["项目ABC"],
                join_mode="rules",
                join_deny=["项目ABC"],
                card_deny=["项目ABC"],
            )
        )
        for text in ["项目abc", "项\u200b目ＡＢＣ", "项目\ufeffABc"]:
            self.assertEqual(check(cfg, 10002, text, 1, "13:00"), "word")
            self.assertEqual(hard_join(cfg, 10002, text, 1, False).decision, "reject")
            self.assertEqual(hard_content(cfg, "card", text), "deny")
            self.assertTrue(
                candidate(
                    dict(semantic_groups=[A], semantic_triggers=["项目ABC"]), A, text
                )
            )
        self.assertEqual(
            check(validate(dict(builtin=True)), 1, "加群领\u200b福利", 1, "19:00"),
            "builtin",
        )
        self.assertEqual(
            check(validate(dict(words=["\u200d"])), 1, "内容", 1, "19:00"), "clear"
        )
        self.assertFalse(excerpt("验\u200b证码"))
        self.assertNotIn("12345", excerpt("１２３４５"))

    def test_allow_not_broadened(self):
        cfg = validate(dict(join_mode="rules", join_allow=["ABC"], title_allow=["ABC"]))
        self.assertEqual(hard_join(cfg, 1, "abc", 1, False).decision, "pass")
        for text in ["ＡＢＣ", "A\u200bBC"]:
            self.assertEqual(hard_join(cfg, 1, text, 1, False).decision, "manual")
            self.assertIsNone(hard_content(cfg, "title", text))

    def test_overlaps_explain_priority(self):
        cfg = validate(
            dict(
                join_allow=["友善交流"],
                join_deny=["交流"],
                words=["广告"],
                llm_rules=["允许：申请帮助", "拒绝: 申请帮助"],
                fixed_rules=fixed("message", "allow", "广告", mode="exact")
                + fixed("message", "deny", "项目", mode="contains")
                + fixed("message", "allow", "项目讨论", mode="exact"),
            )
        )
        warnings = conflict_hints(cfg)
        self.assertEqual(len(warnings), 4)
        self.assertEqual(
            {r["field"] for r in warnings}, {"llm_rules", "fixed_rules", "join_allow"}
        )
        self.assertFalse(conflict_hints(validate({})))

    def test_opposite_action_and_disabled_keep_group(self):
        group = dict(
            fixed_rules=[
                dict(GENERAL["message"][0], action="allow"),
                dict(GENERAL["message"][1], enabled=False),
            ]
        )
        out = quote("general", ["message"], A, {}, group)
        self.assertEqual(len(out["conflicts"]), 2)
        self.assertIn("放行", out["conflicts"][0])
        self.assertIn("停用", out["conflicts"][1])
        self.assertEqual(out["patch"]["fixed_rules"][:2], group["fixed_rules"])
        self.assertEqual(
            out["receipt"]["items"],
            [f"message:{i}" for i in range(2, len(GENERAL["message"]))],
        )

    def test_individual_picks_are_checked_and_keep_order(self):
        out = quote(
            "general",
            ["message", "identity", "llm_rules"],
            A,
            {},
            {},
            picks={"identity": [2], "message": [3, 0], "llm_rules": [1]},
        )
        self.assertEqual(
            [r["scene"] for r in out["patch"]["fixed_rules"]],
            ["message", "message", "title"],
        )
        self.assertEqual(out["patch"]["fixed_rules"][0], GENERAL["message"][0])
        self.assertEqual(out["patch"]["llm_rules"], [GENERAL["llm_rules"][1]])
        for bad in ([], [True], [1.0], [0, 0], [-1], [len(GENERAL["message"])], ["0"]):
            with self.assertRaises(ValueError):
                quote("general", ["message"], A, {}, {}, picks={"message": bad})
        for picks in ({"words": [0]}, {"public": [0]}, []):
            with self.assertRaises(ValueError):
                quote("general", ["public"], A, {}, {}, picks=picks)


class Storage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Community(Path(temp.name) / "community.db")
        self.library = Library(self.store)
        self.config = {
            "enabled_groups": [A, B],
            "model_daily": 5,
            "emergency_stop": False,
            "semantic_groups": [A, B],
            "fallback_provider": "local-test",
        }
        self.manager = Manager(Path(temp.name) / "audit.db")
        self.panel = Panel(
            SimpleNamespace(config=self.config, store=self.store, manager=self.manager)
        )

    def action(self, action, scope=A, **kw):
        return asyncio.run(self.panel.action(dict(action=action, scope=scope, **kw)))

    def report(self, key=A):
        with self.store.db() as db:
            return compare(
                db, key, self.library.catalog(db), self.store.config(key), details=True
            )

    def test_source_update_plan_is_explicit_and_versioned(self):
        first = self.library.save(
            dict(
                name="课业",
                values=dict(
                    fixed_rules=fixed("message", "human", "invite", "trade"),
                    words=["项目"],
                ),
            )
        )["template"]
        self.assertFalse(self.report())
        plan = self.action(
            "quote_template",
            rev=0,
            shared_rev=0,
            values={},
            parts=["message", "words"],
            template=first,
            picks={"message": [0]},
        )
        self.assertFalse(self.report())
        self.store.save(A, 0, plan["patch"], sources=[plan["receipt"]])
        self.assertEqual(self.report()[0]["total"], 2)
        self.assertFalse(self.report(B))
        update = self.action(
            "save_template",
            "*",
            name="新版课业",
            template=first,
            values=dict(
                fixed_rules=fixed("message", "deny", "invite", "trade", "loan"),
                words=["项目", "新词"],
            ),
        )
        second = update["template"]
        self.assertEqual(update["source_states"][A][0]["updates"], 3)
        group = self.store.current(A)[1]
        params = dict(family=first, rev=1, shared_rev=0, values=group)
        difference = self.action("template_diff", **params)
        self.assertEqual(difference["name"], "新版课业")
        self.assertEqual(difference["updates"], 3)
        picked = [row["ref"] for row in difference["rows"] if row["ref"]]
        self.assertNotIn("message:1", picked)
        self.assertIn(
            "error",
            self.action("template_diff", **params, template=first, items=picked),
        )
        latest = self.action(
            "template_diff", **params, template=second, items=["message:0"]
        )
        self.assertEqual(self.store.config(A)["fixed_rules"][0]["action"], "human")
        self.store.save(A, 1, group | latest["patch"], sources=[latest["receipt"]])
        group = self.store.current(A)[1]
        remaining = self.report()[0]
        self.assertEqual(remaining["updates"], 2)
        self.assertEqual(
            {r["ref"] for r in remaining["rows"] if r["ref"]}, {"message:2", "words:1"}
        )
        rest = self.action(
            "template_diff",
            family=first,
            rev=2,
            shared_rev=0,
            values=group,
            template=second,
            items=["message:2", "words:1"],
        )
        self.store.save(A, 2, group | rest["patch"], sources=[rest["receipt"]])
        self.assertEqual(
            self.store.config(A)["fixed_rules"],
            fixed("message", "deny", "invite", "loan"),
        )
        self.assertEqual(self.report()[0]["updates"], 0)
        self.library.remove(second)
        self.assertIsNone(self.report()[0]["template"])
        self.assertEqual(self.store.config(A)["words"], ["项目", "新词"])

    def test_local_edits_are_protected_even_in_a_draft(self):
        first = self.library.save(
            dict(name="原模板", values={"group_rules": "原群规", "flood": 5})
        )["template"]
        plan = self.action(
            "quote_template",
            rev=0,
            shared_rev=0,
            values={},
            parts=["public", "behavior"],
            template=first,
        )
        self.store.save(A, 0, plan["patch"], sources=[plan["receipt"]])
        second = self.library.save(
            dict(
                template=first,
                name="新版",
                values={"group_rules": "新群规", "flood": 8},
            )
        )["template"]
        params = dict(
            family=first,
            rev=1,
            shared_rev=0,
            values=plan["patch"] | {"group_rules": "手工调整"},
        )
        report = self.action("template_diff", **params)
        self.assertEqual((report["local"], report["updates"]), (1, 1))
        self.assertIn(
            "error",
            self.action("template_diff", **params, template=second, items=["public:0"]),
        )
        self.assertEqual(
            self.action(
                "template_diff", **params, template=second, items=["behavior:0"]
            )["patch"]["flood"],
            8,
        )
        self.assertEqual(self.store.current(A)[0], 1)

    def test_bad_reference_rolls_back_group_save(self):
        for value in (
            [dict(template="custom_gone", items=["public:0"])],
            [dict(template="general", items=["public:1"])],
            {"template": "general"},
        ):
            with self.assertRaises(ValueError):
                self.store.save(A, 0, dict(group_rules="本群"), sources=value)
            self.assertEqual(self.store.current(A), (0, {}))
            self.assertFalse(self.report())

    def test_batch_rollback_includes_sources(self):
        body = dict(
            template="general",
            parts=["identity"],
            picks={"identity": [1]},
            shared_rev=0,
            targets={A: 0, B: 1},
            confirmed=True,
        )
        with self.assertRaises(ValueError):
            self.library.batch(body, [A, B], commit=True)
        self.assertFalse(self.report())
        body["targets"][B] = 0
        self.library.batch(body, [A, B], commit=True)
        for scope in (A, B):
            self.assertEqual(self.report(scope)[0]["total"], 1)
            self.assertEqual(
                self.store.config(scope)["fixed_rules"], [GENERAL["identity"][1]]
            )

    def test_delivery_records_respect_destination_kind_and_group(self):
        for gid, kind, result in [
            (12345, "review_user", "failed"),
            (12345, "review_user", "success"),
            (12345, "review_group", "blocked"),
            (98765, "review_user", "failed"),
        ]:
            self.manager.record(
                10001, gid, 0, 45678, "notify", 0, "fixed", kind, "ignore", result, None
            )
        data = dict(review_users=["45678"], review_mode="custom", review_group="45678")
        out = self.action("review_status", values=data)
        self.assertEqual([r["last"][1] for r in out["rows"]], ["blocked", "success"])
        self.assertTrue(all(r["role"] is None for r in out["rows"]))
        offline = self.action("review_status", values=data, check=True)
        self.assertEqual([r["role"] for r in offline["rows"]], ["offline", "offline"])
        self.assertIn(
            "error", self.action("review_status", values=dict(review_users=["10001"]))
        )
        self.assertEqual(
            self.action("review_status", values={"review_mode": "none"})["rows"], []
        )

    def test_daily_budget_never_increases_global_limit(self):
        self.assertEqual(daily_budget(self.config, {}), 5)
        self.assertEqual(daily_budget(self.config, dict(model_limit=100)), 5)
        self.assertEqual(daily_budget(self.config, dict(model_limit=0)), 0)
        for invalid in [-2, True, 100001]:
            with self.assertRaises(ValueError):
                validate(dict(model_limit=invalid))
        self.store.save(A, 0, dict(model_limit=1))
        model = Semantic(self.store, None, self.config)
        self.assertTrue(model.reserve(A, 101, "join"))
        self.assertIsNone(model.reserve(A, 102, "message"))
        self.assertTrue(model.reserve(B, 102, "message"))
        self.store.save(B, 0, dict(model_limit=0))
        self.assertIsNone(model.reserve(B, 103, "message"))

    def test_reuse_checks_message_scope_rules_expiry_and_revision(self):
        model = Semantic(self.store, None, self.config)
        rules = ["拒绝：广告"]
        text = "仅在内存中判断的重复文本"
        key = message_key(A, "local-test", text, rules)
        for args in [
            (B, "local-test", text, rules),
            (A, "other", text, rules),
            (A, "local-test", text, ["允许：广告"]),
            (A, "local-test", text + "2", rules),
        ]:
            self.assertNotEqual(key, message_key(*args))
        _, index, _ = model._allocate(A, 100, "message", key)
        model._remember(index, "failed", None)
        self.assertFalse(model.cache)
        model._remember(index, "deny", 1)
        self.assertNotIn(text, repr(model.cache))
        result = asyncio.run(model.ask(A, 101, "message", text, rules))
        self.assertEqual(result, "deny")
        with self.store.db() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM model_calls").fetchone()[0], 1
            )
            self.assertEqual(
                db.execute("SELECT hits FROM model_reuse").fetchone()[0], 1
            )
        self.assertIsNone(model._allocate(A, 102, "join", key)[2])
        self.assertIsNone(model._allocate(B, 103, "message", key)[2])
        self.store.save(A, 0, dict(llm_all=True))
        self.assertIsNone(model._allocate(A, 104, "message", key)[2])
        _, new_key, _ = model._allocate(A, 105, "message", key)
        model.cache[new_key] = (time.monotonic() - 1, ("deny", 1))
        self.assertIsNone(model._allocate(A, 106, "message", key)[2])
        self.store.save(B, 0, dict(model_cache_seconds=0))
        self.assertIsNone(model._allocate(B, 107, "message", key)[1])
