"""用临时文件和 SQLite 验证分群授权。不连接 QQ 或模型供应商。"""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager.community import Community
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.policy import model_authorized
from astrbot_plugin_qgroup_manager.review import Review
from astrbot_plugin_qgroup_manager.semantics import Semantic, candidate

A = "10001:12345"
B = "10002:23456"
SAME_GROUP = "10003:12345"


class Config(dict):
    failed = False

    def save_config(self):
        if self.failed:
            raise OSError
        self.config_path.write_text(json.dumps(self), encoding="utf8")

    def read(self):
        return json.loads(self.config_path.read_text(encoding="utf8"))


class ModelAccess(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.cfg = Config(
            enabled_groups=[A, B],
            semantic_groups=[B],
            emergency_stop=True,
            dry_run=True,
            auto_groups=[B],
            fallback_provider="local-provider",
            semantic_triggers=["交易"],
            model_daily=20,
        )
        self.cfg.config_path = root / "settings.json"
        self.cfg.save_config()
        self.store = Community(root / "community.db")
        self.model = Semantic(self.store, None, self.cfg)
        manager = Manager(root / "audit.db")
        self.plugin = SimpleNamespace(
            store=self.store,
            manager=manager,
            config=self.cfg,
            review=Review(self.store, manager, self.cfg),
            semantic=self.model,
        )
        self.panel = Panel(self.plugin)

    def access(self, scope=A, enabled=True, expected=False):
        return asyncio.run(
            self.panel.action(
                dict(
                    action="model_access",
                    scope=scope,
                    enabled=enabled,
                    expected=expected,
                )
            )
        )

    def history(self):
        with self.store.db() as db:
            return [
                json.loads(row[0])
                for row in db.execute(
                    "SELECT scopes FROM model_scope_history ORDER BY rowid"
                )
            ]

    def test_persists_only_the_current_account_and_group(self):
        before = self.cfg.read()
        self.assertFalse(self.panel.state()["groups"][A]["checks"]["semantic"])
        self.assertIs(self.access()["semantic"], True)
        self.assertEqual(self.cfg.read(), before | {"semantic_groups": [B, A]})
        self.assertEqual(self.cfg, self.cfg.read())
        self.assertEqual(self.history(), [[B]])
        self.assertTrue(self.panel.state()["groups"][A]["checks"]["semantic"])
        self.assertTrue(candidate(self.cfg, A, "交易"))
        self.assertFalse(candidate(self.cfg, SAME_GROUP, "交易"))
        self.assertIn("error", self.access())
        self.assertIs(self.access(A, False, True)["semantic"], False)
        self.assertEqual(self.cfg.read(), before)
        self.assertEqual(self.history(), [[B], [B, A]])
        self.assertEqual(self.store.current(A), (0, {}))
        self.assertEqual(self.store.current(B), (0, {}))
        state = self.panel.state()
        self.assertEqual(
            [a[4] for a in state["groups"][A]["audit"]], ["revoke_model", "grant_model"]
        )
        self.assertNotIn("local-provider", json.dumps(state))
        self.assertTrue(state["stop"] and state["simulate"])

    def test_rejects_unknown_inactive_or_ambiguous_scope(self):
        old = self.cfg.read()
        for scope in ("*", "12345", SAME_GROUP, "", " " + A, A + " ", None, [A], 0):
            self.assertIn("error", self.access(scope))
        for enabled, expected in (
            (1, False),
            ("yes", False),
            (True, 0),
            (True, True),
            (False, False),
            (None, True),
        ):
            self.assertIn("error", self.access(A, enabled, expected))
        self.plugin.worker = None
        self.assertIn("error", self.access())
        self.plugin.worker = object()
        self.assertEqual(self.cfg.read(), old)
        self.cfg["enabled_groups"].append(SAME_GROUP)
        self.cfg.save_config()
        self.assertIn("error", self.access())
        self.assertEqual(self.cfg["semantic_groups"], [B])

    def test_invalid_lists_cannot_grant_or_match_substrings(self):
        for invalid in (
            None,
            True,
            "9" + A,
            A,
            [A + "0"],
            [A + " "],
            ["12345"],
            ["*"],
            [12345],
        ):
            self.cfg["semantic_groups"] = invalid
            self.assertFalse(model_authorized(self.cfg, A))
            self.assertFalse(candidate(self.cfg, A, "交易"))
            self.assertFalse(self.panel.state()["groups"][A]["checks"]["semantic"])
        self.cfg["semantic_groups"] = [B, "无效格式"]
        self.cfg.save_config()
        self.assertEqual(self.panel.state()["checks"]["model_invalid"], [2])
        self.assertIn("semantic_groups", self.access()["error"])
        self.assertIs(self.access(B, False, True)["semantic"], False)
        self.assertEqual(self.history(), [[B]])
        self.assertEqual(self.cfg.read()["semantic_groups"], ["无效格式"])

    def test_failure_restores_memory_and_preserves_external_changes(self):
        old = self.cfg.read()
        self.cfg.failed = True
        with self.assertLogs(level="WARNING") as logged:
            self.assertIn("error", self.access())
        self.assertNotIn("local-provider", str(logged.output))
        self.assertEqual(self.cfg, old)
        self.assertEqual(self.cfg.read(), old)
        self.assertEqual(self.history(), [[B]])
        self.cfg.failed = False
        external = old | {"model_daily": 3}
        self.cfg.config_path.write_text(json.dumps(external), encoding="utf8")
        with self.assertLogs(level="WARNING"):
            self.assertIn("error", self.access())
        self.assertEqual(self.cfg, old)
        self.assertEqual(self.cfg.read(), external)
        self.assertEqual(self.history(), [[B]])

    def test_missing_field_and_history_retention(self):
        del self.cfg["semantic_groups"]
        self.cfg.save_config()
        self.cfg.failed = True
        with self.assertLogs(level="WARNING"):
            self.assertIn("error", self.access())
        self.assertNotIn("semantic_groups", self.cfg)
        self.cfg.failed = False
        for _ in range(11):
            self.assertIs(self.access()["semantic"], True)
            self.assertIs(self.access(A, False, True)["semantic"], False)
        self.assertEqual(self.history(), [[], [A]] * 10)

    def test_revoke_clears_only_one_cache_and_removes_duplicates(self):
        self.cfg.update(semantic_groups=[B, A, A, SAME_GROUP])
        self.cfg.save_config()
        for scope in (A, B):
            _, index, _ = self.model._allocate(scope, 101, "message", b"example")
            self.model._remember(index, "allow", 1)
        self.assertEqual(len(self.model.cache), 2)
        self.assertIs(self.access(A, False, True)["semantic"], False)
        self.assertEqual(self.cfg.read()["semantic_groups"], [B, SAME_GROUP])
        self.assertEqual([key[0] for key in self.model.cache], [B])

    def test_trial_reports_the_actual_missing_step_without_calling_a_model(self):
        self.cfg.update(emergency_stop=False)
        self.cfg.save_config()

        def trial(**values):
            return asyncio.run(
                self.panel.action(
                    dict(
                        action="test",
                        scope=A,
                        kind="message",
                        actor="34567",
                        text="交易",
                        count=1,
                        clock="12:00",
                        values=dict(llm_rules=["拒绝：交易"], **values),
                    )
                )
            )["model"]

        self.assertIn("授权本群", trial())
        self.assertIs(self.access()["semantic"], True)
        self.assertIn("本次未调用", trial())
        self.assertIn("额度", trial(model_limit=0))
        self.cfg["semantic_triggers"] = ["\u200b"]
        self.assertFalse(self.panel.state()["checks"]["triggers"])
        self.assertIn("预筛", trial())
        self.assertIn("本次未调用", trial(llm_all=True))
        self.cfg["fallback_provider"] = " "
        self.assertIn("fallback_provider", trial(llm_all=True))
        self.assertEqual(
            asyncio.run(self.model.ask(A, 34567, "message", "交易", ["拒绝：交易"])),
            "disabled",
        )
        with self.store.db() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM model_calls").fetchone()[0], 0
            )

    def test_unloaded_provider_does_not_spend_quota(self):
        self.cfg.update(emergency_stop=False, semantic_groups=[A])
        self.model.context = self.plugin.context = SimpleNamespace(
            get_all_providers=list
        )
        checks = self.panel.state()["checks"]
        self.assertTrue(checks["provider"])
        self.assertFalse(checks["provider_loaded"])
        self.assertIn("未加载", self.panel.model_issue(A, self.store.config(A))[1])
        verdict = asyncio.run(self.model.ask(A, 101, "message", "交易", ["拒绝：交易"]))
        self.assertEqual(verdict, "failed")
        with self.store.db() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM model_calls").fetchone()[0], 0
            )
