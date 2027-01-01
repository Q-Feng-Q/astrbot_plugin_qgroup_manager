"""临时目录下的运行设置、授权范围、模型目录和并发写入检查。"""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager.community import Community, resolve_fallback
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.policy import model_provider, resolve
from astrbot_plugin_qgroup_manager.review import Review
from astrbot_plugin_qgroup_manager.semantics import Semantic, candidate, provider_loaded

A = "10001:12345"
B = "10002:23456"


class Config(dict):
    failed = False

    def save_config(self):
        if self.failed:
            return False
        self.config_path.write_text(json.dumps(self), encoding="utf-8-sig")

    def read(self):
        return json.loads(self.config_path.read_text(encoding="utf-8-sig"))


def entry(key, model):
    return SimpleNamespace(meta=lambda: SimpleNamespace(id=key, model=model))


def broken():
    raise RuntimeError("目录暂不可用")


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.cfg = Config(
            enabled_groups=[A, B],
            semantic_groups=[A],
            auto_groups=[B],
            emergency_stop=True,
            dry_run=True,
            commands_enabled=True,
            fallback_provider="",
            model_daily=30,
            semantic_triggers=[],
            extra=["保留项"],
        )
        self.cfg.config_path = root / "plugin.json"
        self.cfg.save_config()
        self.catalog = [entry("local-a", "测试模型"), entry("local-b", "测试模型")]
        ctx = SimpleNamespace(get_all_providers=lambda: self.catalog)
        store = Community(root / "community.db")
        manager = Manager(root / "audit.db")
        self.plugin = SimpleNamespace(
            store=store,
            manager=manager,
            context=ctx,
            config=self.cfg,
            semantic=Semantic(store, ctx, self.cfg),
            review=Review(store, manager, self.cfg),
        )
        self.panel = Panel(self.plugin)

    def action(self, **body):
        return asyncio.run(self.panel.action(body))

    def options(self, scope=A):
        return self.action(action="runtime_options", scope=scope)

    def apply(self, patch, scope=A, options=None, confirmed=True):
        return self.action(
            action="runtime_save",
            scope=scope,
            patch=patch,
            confirmed=confirmed,
            revision=(options or self.options(scope))["revision"],
        )

    def test_risk_grants_are_scoped_backed_up_and_cannot_reset_kicks(self):
        self.cfg.update(
            risk_permissions=[f"{B}:kick", f"{A}:notice"], whole_ban_groups=[B]
        )
        self.cfg.save_config()
        before = self.options()
        self.assertFalse(before["values"]["risk_kick"])
        groups = self.panel.state()["groups"]
        self.assertFalse(groups[A]["checks"]["kick_authorized"])
        self.assertTrue(groups[B]["checks"]["kick_authorized"])
        self.assertTrue(before["values"]["risk_notice"])
        self.assertNotIn("risk_kick", self.options("*")["values"])
        self.assertIn("error", self.apply({"risk_kick": True}, "*"))
        for invalid in [
            {"risk_kick": 1},
            {"risk_permissions": [f"{B}:kick"]},
            {"risk_unsupported": True},
            {"kick_status": {}},
            {"resume_kick": True},
        ]:
            self.assertIn("error", self.apply(invalid))
        self.assertIn("error", self.apply({"risk_kick": True}, confirmed=False))
        self.assertFalse(
            self.apply({"risk_kick": True, "whole_ban": True})["global_changed"]
        )
        self.assertEqual(
            self.cfg["risk_permissions"], [f"{B}:kick", f"{A}:notice", f"{A}:kick"]
        )
        self.assertEqual(self.cfg["whole_ban_groups"], [B, A])
        self.assertEqual(self.cfg, self.cfg.read())
        self.assertTrue(self.cfg["emergency_stop"])
        self.assertEqual(
            self.apply({"risk_cleanup": True}, options=before)["code"],
            "settings_changed",
        )
        with self.plugin.store.db() as db:
            self.assertEqual(
                json.loads(
                    db.execute("SELECT scopes FROM risk_scope_history").fetchone()[0]
                ),
                [f"{B}:kick", f"{A}:notice"],
            )
            self.assertEqual(
                json.loads(
                    db.execute("SELECT scopes FROM whole_ban_scope_history").fetchone()[
                        0
                    ]
                ),
                [B],
            )
        guard = self.plugin.manager.kicks
        guard.reserve(10001, 12345, "full", 5)
        guard.reserve(10001, 12345, "pause", 1)
        self.apply({"risk_kick": False, "whole_ban": False})
        self.assertEqual(self.cfg["whole_ban_groups"], [B])
        self.assertEqual(self.cfg["risk_permissions"], [f"{B}:kick", f"{A}:notice"])
        self.assertGreater(self.options()["kick_status"]["remaining"], 0)
        self.assertEqual(self.options(B)["kick_status"]["remaining"], 0)

    def test_release_stop_together_with_model_and_specific_grants(self):
        before = self.options()
        self.assertEqual(before["values"]["mode"], "stop")
        self.assertTrue(before["values"]["semantic"])
        self.assertFalse(before["values"]["auto"])
        self.assertEqual(before["counts"]["auto"], 1)
        model = before["models"][1]
        self.assertIn("local-b", model["label"])
        self.assertNotIn("local-b", model["value"])
        result = self.apply(
            dict(
                mode="live",
                auto=True,
                messages=True,
                provider=model["value"],
                triggers=[" 返利 ", "返利", "抽奖"],
                limit=45,
            )
        )
        state = result["state"]
        self.assertFalse(state["stop"] or state["simulate"])
        self.assertTrue(state["checks"]["provider_loaded"])
        self.assertNotIn("local-b", json.dumps(state, ensure_ascii=False))
        self.assertEqual(self.cfg, self.cfg.read())
        self.assertEqual(self.cfg["auto_groups"], [B, A])
        self.assertEqual(self.cfg["message_groups"], [A])
        self.assertEqual(self.cfg["semantic_groups"], [A])
        self.assertEqual(self.cfg["extra"], ["保留项"])
        self.assertEqual(self.cfg["fallback_provider"], "local-b")
        self.assertEqual(self.cfg["model_daily"], 45)
        self.assertEqual(self.cfg["semantic_triggers"], ["返利", "抽奖"])
        self.assertTrue(candidate(self.cfg, A, "抽奖"))
        self.assertFalse(candidate(self.cfg, B, "抽奖"))
        self.assertTrue(resolve(self.cfg, *A.split(":"), "join").enabled)
        self.assertFalse(resolve(self.cfg, *A.split(":"), "join").simulate)
        self.assertTrue(state["groups"][A]["checks"]["messages"])
        self.assertFalse(state["groups"][B]["checks"]["messages"])
        self.assertEqual(self.options()["values"]["provider"], model["value"])
        with self.plugin.store.db() as db:
            row = db.execute("SELECT scopes FROM runtime_history").fetchone()
            self.assertEqual(json.loads(row[0])["emergency_stop"], True)
            self.assertEqual(
                json.loads(
                    db.execute("SELECT scopes FROM auto_scope_history").fetchone()[0]
                ),
                [B],
            )
            self.assertEqual(
                json.loads(
                    db.execute("SELECT scopes FROM message_scope_history").fetchone()[0]
                ),
                [],
            )
        self.assertIn("error", self.apply(dict(mode="simulate"), options=before))

    def test_mode_alone_never_grants_anything(self):
        before = dict(self.cfg)
        result = self.apply({"mode": "simulate"}, scope="*")
        self.assertFalse(result["state"]["stop"])
        self.assertTrue(result["state"]["simulate"])
        self.assertEqual(self.cfg.read(), before | {"emergency_stop": False})
        self.apply({"mode": "live"}, scope="*")
        self.assertEqual(
            self.cfg.read(), before | {"emergency_stop": False, "dry_run": False}
        )
        self.apply({"mode": "stop"}, scope="*")
        self.assertFalse(resolve(self.cfg, *A.split(":"), "mute").enabled)
        self.assertEqual(self.cfg["auto_groups"], [B])
        self.assertFalse(self.cfg.get("message_groups"))

    def test_only_the_current_scope_can_change_permissions(self):
        before = self.cfg.read()
        self.assertIn("error", self.apply({"auto": True}, scope="*"))
        self.assertIn("error", self.apply({"auto": True}, options=self.options(B)))
        self.assertIn("error", self.apply({"auto": True}, confirmed=False))
        self.assertIn("error", self.apply({"auto": True}, confirmed="true"))
        self.assertEqual(self.cfg, before)
        with self.assertRaises(ValueError):
            self.options("10001:23456")
        self.cfg["enabled_groups"].append("10005:12345")
        self.cfg.save_config()
        self.assertIn("error", self.apply({"auto": True}))
        self.assertNotIn("error", self.apply({"semantic": False}))
        self.assertFalse(self.cfg["semantic_groups"])
        self.assertEqual(self.cfg["auto_groups"], [B])

    def test_mutations_are_validated_before_any_write(self):
        original = self.cfg.read()
        for patch in (
            {},
            None,
            [],
            {"mode": "run"},
            {"mode": False},
            {"mode": "live", "limit": -1},
            {"commands": 1},
            {"enabled_groups": []},
            {"semantic": "false"},
            {"auto": 0},
            {"messages": None},
            {"emergency_stop": False},
            {"fallback_provider": "local-a"},
            {"limit": True},
            {"limit": 100001},
            {"triggers": "招募"},
            {"triggers": [""]},
            {"triggers": ["词" * 81]},
            {"triggers": ["词"] * 201},
            {"provider": "local-b"},
            {"provider": "missing"},
            {"provider": None},
            {"provider": []},
        ):
            with self.subTest(key=type(patch).__name__):
                self.assertIn("error", self.apply(patch))
                self.assertEqual(original, self.cfg)
                self.assertEqual(original, self.cfg.read())
        self.plugin.worker = None
        self.assertIn("error", self.apply({"mode": "live"}))
        self.assertEqual(original, self.cfg)

    def test_empty_unavailable_and_broken_model_entries(self):
        self.catalog = [
            SimpleNamespace(meta=broken),
            entry("local-c", "model-c"),
            entry("https://invalid.example", "test"),
            entry("local-d", "https://invalid.example"),
        ]
        data = self.options()
        self.assertEqual(len(data["models"]), 2)
        self.assertNotIn("invalid.example", json.dumps(data))
        self.assertTrue(provider_loaded(self.plugin.context, "local-c"))
        self.catalog = []
        self.assertIn(
            "error", self.apply({"provider": data["models"][0]["value"]}, options=data)
        )
        self.assertTrue(self.options()["catalog_available"])
        self.assertFalse(self.options()["models"])
        self.plugin.context.get_all_providers = broken
        self.cfg["fallback_provider"] = "local-c"
        self.cfg.save_config()
        self.assertFalse(self.options()["catalog_available"])
        self.assertEqual(self.options()["values"]["provider"], "missing")
        self.assertNotIn("error", self.apply({"commands": False}))
        self.assertEqual(self.cfg["fallback_provider"], "local-c")
        self.assertNotIn("error", self.apply({"provider": ""}))
        self.assertFalse(self.cfg["fallback_provider"])

    def test_provider_selection_does_not_release_stop_or_authorize_group(self):
        selected = self.options(B)["models"][0]["value"]
        result = self.apply({"provider": selected}, B)
        self.assertTrue(result["state"]["stop"])
        self.assertTrue(result["state"]["simulate"])
        self.assertFalse(result["state"]["groups"][B]["checks"]["semantic"])
        self.assertEqual(self.cfg["semantic_groups"], [A])

    def test_overrides_are_preserved(self):
        self.cfg["overrides"] = [
            json.dumps({"bot": "10001", "group": "12345", "dry_run": True})
        ]
        self.cfg.save_config()
        state = self.apply({"mode": "live"})["state"]
        self.assertFalse(state["simulate"])
        self.assertTrue(state["groups"][A]["checks"]["join_simulated"])
        self.assertFalse(state["groups"][B]["checks"]["message_simulated"])

    def test_independent_provider_works_without_default_and_follows_on_reset(self):
        info = self.options()
        a, b = [m["value"] for m in info["models"]]
        self.assertEqual(info["values"]["group_provider"], "")
        self.assertNotIn("group_provider", self.options("*")["values"])
        result = self.apply({"group_provider": b})
        self.assertFalse(result["global_changed"])
        state = result["state"]
        self.assertTrue(state["stop"])
        self.assertTrue(state["groups"][A]["checks"]["custom_provider"])
        self.assertTrue(state["groups"][A]["checks"]["provider_loaded"])
        self.assertFalse(state["groups"][B]["checks"]["provider"])
        self.assertFalse(state["checks"]["provider"])
        self.assertEqual(self.cfg.read()["group_providers"], [A + "=local-b"])
        self.assertEqual(self.options()["values"]["group_provider"], b)
        self.assertEqual(self.options()["counts"]["custom"], 1)
        self.assertNotIn("local-b", json.dumps(state))
        self.assertEqual(self.cfg["semantic_groups"], [A])
        self.assertEqual(model_provider(self.cfg, A), "local-b")
        self.assertEqual(model_provider(self.cfg, B), "")
        self.assertEqual(self.plugin.semantic._provider(A, "verb"), "")
        self.apply({"provider": a}, scope="*")
        self.assertEqual(model_provider(self.cfg, A), "local-b")
        self.assertEqual(model_provider(self.cfg, B), "local-a")
        self.assertEqual(self.plugin.semantic._provider(A, "join"), "local-b")
        self.assertEqual(self.plugin.semantic._provider(A, "verb"), "local-a")
        self.assertEqual(
            self.plugin.semantic._provider("10001:friend", "friend"), "local-a"
        )
        self.apply({"group_provider": ""})
        self.assertEqual(model_provider(self.cfg, A), "local-a")
        self.assertFalse(self.cfg.read()["group_providers"])
        with self.plugin.store.db() as db:
            old = db.execute(
                "SELECT scopes FROM group_provider_history ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(json.loads(old[0]), [A + "=local-b"])

    def test_default_model_change_keeps_independent_group_cache(self):
        self.cfg.update(group_providers=[A + "=local-b"], friend_bots=["10001"])
        self.cfg.save_config()
        cache = self.plugin.semantic.cache
        cache[(A, 1)] = cache[(B, 1)] = "old"
        new = self.options("*")["models"][0]["value"]
        self.assertNotIn("error", self.apply({"provider": new}, scope="*"))
        self.assertEqual(list(cache), [(A, 1)])
        self.assertNotIn(A, self.plugin.semantic._access_versions)
        self.assertIn(B, self.plugin.semantic._access_versions)
        self.assertIn("10001:friend", self.plugin.semantic._access_versions)
        self.assertNotIn(
            "error", self.apply({"provider": "", "semantic": False}, scope=A)
        )
        self.assertFalse(cache)
        self.assertIn(A, self.plugin.semantic._access_versions)

    def test_group_model_cannot_be_submitted_for_all_groups_or_as_a_raw_id(self):
        value = self.options()["models"][0]["value"]
        original = self.cfg.read()
        for patch, scope in (
            ({"group_provider": value}, "*"),
            ({"group_provider": None}, A),
            ({"group_provider": "local-a"}, A),
            ({"group_providers": []}, B),
        ):
            self.assertIn("error", self.apply(patch, scope))
        self.assertEqual(original, self.cfg.read())
        self.assertIn(
            "error", self.apply({"group_provider": value}, B, options=self.options(A))
        )
        self.assertNotIn("error", self.apply({"group_provider": value}, B))
        self.assertEqual(self.cfg["semantic_groups"], [A])
        self.assertEqual(self.cfg["auto_groups"], [B])
        self.assertEqual(self.cfg.read()["group_providers"], [B + "=local-a"])
        self.assertFalse(self.panel.state()["groups"][B]["checks"]["semantic"])

    def test_missing_model_is_not_silently_replaced_and_does_not_use_quota(self):
        self.cfg.update(
            emergency_stop=False,
            fallback_provider="local-a",
            group_providers=[A + "=retired", B + "=local-b"],
        )
        self.cfg.save_config()
        self.assertEqual(self.options()["values"]["group_provider"], "missing")
        self.assertFalse(self.panel.state()["groups"][A]["checks"]["provider_loaded"])
        result = asyncio.run(
            self.plugin.semantic.ask(A, 12345, "join", "申请", ["允许：申请"])
        )
        self.assertEqual(result, "failed")
        with self.plugin.store.db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM model_calls").fetchone())
        self.apply({"group_provider": ""})
        self.assertEqual(self.cfg.read()["group_providers"], [B + "=local-b"])
        self.assertEqual(model_provider(self.cfg, A), "local-a")
        self.assertEqual(model_provider(self.cfg, B), "local-b")

    def test_malformed_scope_binding_has_no_unintended_fallback(self):
        self.cfg.update(
            fallback_provider="local-a",
            group_providers=[A + "=local-a", A + "=local-b"],
        )
        self.cfg.save_config()
        self.assertEqual(model_provider(self.cfg, A), "")
        self.assertEqual(model_provider(self.cfg, B), "local-a")
        self.assertTrue(self.panel.state()["groups"][A]["checks"]["provider_invalid"])
        self.apply({"group_provider": self.options()["models"][1]["value"]})
        self.assertEqual(self.cfg.read()["group_providers"], [A + "=local-b"])
        self.cfg["group_providers"] = A + "=local-a"
        self.cfg.save_config()
        self.assertEqual(model_provider(self.cfg, A), "")
        self.assertIn("error", self.apply({"group_provider": ""}))

    def test_switch_during_request_discards_old_judgment_and_preserves_budget(self):
        self.cfg.update(
            emergency_stop=False,
            fallback_provider="local-a",
            group_providers=[A + "=local-b"],
        )
        self.cfg.save_config()
        before = self.options()
        calls = []

        async def finish_after_switch(**kw):
            calls.append(kw["chat_provider_id"])
            saved = await self.panel.action(
                dict(
                    action="runtime_save",
                    scope=A,
                    revision=before["revision"],
                    confirmed=True,
                    patch={"group_provider": ""},
                )
            )
            self.assertNotIn("error", saved)
            return SimpleNamespace(completion_text="1")

        self.plugin.context.llm_generate = finish_after_switch
        result = asyncio.run(
            self.plugin.semantic.match_rule(
                A,
                12345,
                "message",
                "招募",
                ["拒绝：招募"],
            )
        )
        self.assertEqual(calls, ["local-b"])
        self.assertEqual(model_provider(self.cfg, A), "local-a")
        self.assertEqual(result, ("stale", None))
        self.assertEqual(
            resolve_fallback(
                {"message_default": "deny", "message_human": False},
                "message",
                result[0],
            ),
            "ignore",
        )
        self.assertEqual(
            self.action(action="group_health", scope=A)["model_calls"]["stale"], 1
        )
        self.assertFalse(self.plugin.semantic.cache)
        with self.plugin.store.db() as db:
            count = db.execute(
                "SELECT count(*) FROM model_calls WHERE scope=?", (A,)
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_join_switch_does_not_trigger_default_rejection_or_manual_review(self):
        self.cfg.update(
            emergency_stop=False,
            dry_run=False,
            auto_groups=[A],
            fallback_provider="local-a",
            group_providers=[A + "=local-b"],
        )
        self.cfg.save_config()
        self.plugin.store.save(
            A,
            0,
            dict(
                join_mode="rules",
                join_model=True,
                join_llm_rules=["允许：同意规则"],
                join_human=False,
                join_default="deny",
            ),
        )
        self.plugin.review.semantic = self.plugin.semantic
        before = self.options()
        calls = []
        models = []

        async def finish_after_switch(**kw):
            models.append(kw["chat_provider_id"])
            await self.panel.action(
                dict(
                    action="runtime_save",
                    scope=A,
                    revision=before["revision"],
                    confirmed=True,
                    patch={"group_provider": ""},
                )
            )
            return SimpleNamespace(completion_text="1")

        async def api(action, **kw):
            calls.append(action)

        self.plugin.context.llm_generate = finish_after_switch
        asyncio.run(
            self.plugin.review.receive(
                api, 10001, 12345, 12346, "request1", "我接受本群规则"
            )
        )
        self.assertEqual(models, ["local-b"])
        self.assertEqual(model_provider(self.cfg, A), "local-a")
        self.assertEqual(calls, [])
        self.assertFalse(self.plugin.review.pending)
        self.assertEqual(
            self.action(action="group_health", scope=A)["model_calls"]["stale"], 1
        )

    def test_health_counts_only_this_group_today_without_reporting_members(self):
        with self.plugin.store.db() as db:
            db.executemany(
                """INSERT INTO model_calls VALUES(?,date('now','+8 hours'),987654,1,?,?,0)""",
                [
                    (A, "join", "invalid"),
                    (A, "card", "failed"),
                    (A, "message", "pending"),
                    (B, "message", "failed"),
                    (A, "verb", "failed"),
                ],
            )
            db.execute(
                "INSERT INTO model_calls VALUES(?,'2020-01-01',987654,1,'message','failed',0)",
                (A,),
            )
        result = self.action(action="group_health", scope=A)
        self.assertEqual(
            result["model_calls"],
            dict(total=3, failed=1, invalid=1, pending=1, stale=0),
        )
        self.assertNotIn("987654", json.dumps(result))
        self.assertNotIn("local-a", json.dumps(result))

    def test_failure_restores_missing_and_existing_keys(self):
        original = self.cfg.read()
        self.cfg.failed = True
        self.assertIn("error", self.apply(dict(mode="live", messages=True, auto=True)))
        self.assertNotIn("message_groups", self.cfg)
        self.assertEqual(original, self.cfg)
        self.assertEqual(original, self.cfg.read())
        self.cfg.failed = False
        self.cfg.config_path.write_text(
            json.dumps(original | {"extra": []}), encoding="utf8"
        )
        self.assertIn("error", self.apply({"mode": "live"}))
        self.assertEqual(original, self.cfg)
        self.assertEqual(self.cfg.read()["extra"], [])
        self.plugin.config = dict(original)
        self.assertFalse(self.options()["writable"])
        self.assertIn("error", self.apply({"mode": "live"}))

    def test_global_and_local_cache_invalidation(self):
        cache = self.plugin.semantic.cache
        previews = self.panel.statistics._previews
        previews["a"] = SimpleNamespace(scope=A)
        previews["b"] = SimpleNamespace(scope=B)
        self.plugin.store.speakers[(A, "10004")] = (1, "小明")
        cache[(A, 1)] = cache[(B, 1)] = "old"
        self.apply({"semantic": False})
        self.assertEqual(list(cache), [(B, 1)])
        self.assertEqual(list(previews), ["b"])
        self.apply({"mode": "simulate"})
        self.assertFalse(cache)
        self.assertFalse(previews)
        self.assertIn((A, "10004"), self.plugin.store.speakers)
        self.assertGreater(self.plugin.semantic._access_versions[B], 0)

    def test_backups_are_bounded_and_do_not_copy_the_whole_config(self):
        for n in range(22):
            self.assertNotIn("error", self.apply({"limit": n}))
        with self.plugin.store.db() as db:
            rows = db.execute(
                "SELECT scopes FROM runtime_history ORDER BY rowid"
            ).fetchall()
        self.assertEqual(len(rows), 20)
        self.assertEqual(json.loads(rows[-1][0]), {"model_daily": 20})


if __name__ == "__main__":
    unittest.main()
