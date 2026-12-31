"""管理范围开关只改变明确选择的一项，所有请求均在本地处理。"""

import asyncio
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager.activities import Activities
from astrbot_plugin_qgroup_manager.community import Community
from astrbot_plugin_qgroup_manager.health import PLUGIN_NAME, routing_status
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.review import Entry, Review
from astrbot_plugin_qgroup_manager.routing import Router


class Config(dict):
    def save_config(self):
        if self.fail:
            raise OSError
        self.config_path.write_text(json.dumps(self), encoding="utf-8")


class Discovery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.scope = "10001:12345"
        self.other = "10002:12345"
        self.config = Config(
            enabled_groups=[],
            emergency_stop=True,
            dry_run=True,
            auto_groups=[self.scope],
        )
        self.config.fail = False
        self.config.config_path = root / "config.json"
        self.config.save_config()
        self.manager = Manager(root / "audit.db")
        self.store = Community(root / "community.db")
        self.review = Review(self.store, self.manager, self.config)
        self.activities = Activities(self.store, self.manager, self.config)
        self.router = Router(self)
        self.role = "admin"
        self.calls = []
        self.client = SimpleNamespace(
            api=SimpleNamespace(call_action=self.call),
            _wsr_api_clients={"10001": None, "10002": None},
        )
        self.adapters = [
            SimpleNamespace(metadata=SimpleNamespace(name="other"), bot=self.client),
            SimpleNamespace(
                metadata=SimpleNamespace(name="aiocqhttp"),
                get_client=lambda: self.client,
            ),
        ]
        self.context = SimpleNamespace(
            platform_manager=SimpleNamespace(platform_insts=self.adapters)
        )
        self.panel = Panel(self)

    async def call(self, action, self_id, **kw):
        self.calls.append((action, self_id))
        if action == "get_login_info":
            return {"data": {"user_id": str(self_id), "nickname": "小舟"}}
        if action == "get_group_list":
            return {"data": [{"group_id": "12345", "group_name": "交流群"}, {}, None]}
        if action == "get_group_member_info":
            self.assertEqual(
                kw, {"group_id": 12345, "user_id": self_id, "no_cache": True}
            )
            return {"data": dict(kw, role=self.role)}
        raise AssertionError(action)

    async def scan(self, force=False):
        return await self.panel.action({"action": "sync", "scope": "*", "force": force})

    async def manage(self, scope, enabled, role="admin"):
        return await self.panel.action(
            {"action": "manage", "scope": scope, "enabled": enabled, "role": role}
        )

    async def health(self, force=False):
        return await self.panel.action(
            {"action": "group_health", "scope": self.scope, "force": force}
        )

    async def test_check_review_qq_reports_astrbot_role_without_sending(self):
        self.adapters[1].metadata.id = "qq-one"
        self.context.get_config = lambda umo: {
            "admins_id": ["10003"] if umo == "qq-one:GroupMessage:12345" else []
        }
        result = await self.panel.directory.review_roles(self.scope, [10003])
        self.assertEqual(result, {10003: "astrbot_admin"})
        self.assertNotIn(("get_group_member_info", 10001), self.calls)
        self.config["actor_deny"] = [self.scope + ":10003"]
        self.assertEqual(
            await self.panel.directory.review_roles(self.scope, [10003]),
            {10003: "blocked"},
        )
        self.assertFalse([k for k, _ in self.calls if k.startswith("send_")])

    async def test_health_checks_the_actual_platform_and_sends_nothing(self):
        self.adapters[1].metadata.id = "qq-one"
        profile = {
            "plugin_set": [PLUGIN_NAME],
            "platform_settings": {"id_whitelist": ["qq-one:GroupMessage:12345"]},
        }
        origins = []

        def get_config(umo):
            origins.append(umo)
            return profile

        self.context.get_config = get_config
        self.assertIn(
            "error", await self.panel.action(dict(action="group_health", scope="*"))
        )
        with self.assertRaises(ValueError):
            await self.health()
        self.assertFalse(self.calls)
        self.config["enabled_groups"] = [self.scope]
        self.config.save_config()
        unchanged = self.config.config_path.read_bytes()
        first = await self.health()
        self.assertEqual(origins, ["qq-one:GroupMessage:12345"])
        self.assertEqual(first["connection"], "connected")
        self.assertEqual(first["role"], "admin")
        self.assertEqual(first["plugin"], "allowed")
        self.assertEqual(first["whitelist"], "included")
        self.assertNotIn("qq-one", json.dumps(first))
        self.assertNotIn(PLUGIN_NAME, json.dumps(first))
        self.role = "member"
        profile["disabled_plugins"] = [PLUGIN_NAME]
        profile["platform_settings"]["id_whitelist"] = ["123456"]
        current = await self.health()
        self.assertEqual(current["plugin"], "disabled")
        self.assertEqual(current["role"], "member")
        self.assertEqual(current["whitelist"], "restricted")
        self.assertEqual(unchanged, self.config.config_path.read_bytes())
        self.assertTrue(
            all(
                action in ("get_group_member_info", "get_group_list", "get_login_info")
                for action, _ in self.calls
            )
        )
        self.client._wsr_api_clients.clear()
        offline = await self.health(force=True)
        self.assertEqual(offline["connection"], "offline")
        self.assertEqual(offline["role"], "unknown")
        self.assertEqual(offline["plugin"], "unknown")

    async def test_check_does_not_guess_between_two_adapters(self):
        self.config["enabled_groups"] = [self.scope]
        self.adapters[1].metadata.id = "first"
        self.adapters.append(
            SimpleNamespace(
                metadata=SimpleNamespace(name="aiocqhttp", id="second"),
                get_client=lambda: self.client,
            )
        )
        info = await self.health()
        self.assertEqual(info["connection"], "ambiguous")
        self.assertEqual(info["plugin"], "unknown")
        self.assertFalse(
            any(action == "get_group_member_info" for action, _ in self.calls)
        )

    async def test_explicit_scan_refreshes_even_in_the_same_clock_tick(self):
        clock = SimpleNamespace(monotonic=lambda: 10.0)
        with patch("astrbot_plugin_qgroup_manager.discovery.time", clock):
            first = await self.scan()
            self.client._wsr_api_clients.clear()
            cached = await self.scan()
            self.assertEqual(first["directory"], cached["directory"])
            self.assertFalse((await self.scan(force=True))["directory"]["entries"])

    async def test_closed_scope_rechecked_after_role_query(self):
        self.config["enabled_groups"] = [self.scope]

        async def close_during_check(action, **kw):
            if action == "get_group_member_info":
                self.config["enabled_groups"] = []
            return await self.call(action, **kw)

        self.client.api.call_action = close_during_check
        self.assertIn("error", await self.health())

    def test_astrbot_scope_status_matches_whitelist_and_session_isolation(self):
        profile = {}
        context = SimpleNamespace(get_config=lambda umo: profile)

        def status():
            return routing_status(context, "main", "12345")

        self.assertEqual(status()["plugin"], "allowed")
        for allowed, expected in (
            ([], "excluded"),
            (["*"], "allowed"),
            (["unrelated"], "excluded"),
            (PLUGIN_NAME, "unknown"),
        ):
            profile["plugin_set"] = allowed
            self.assertEqual(status()["plugin"], expected)
        profile["plugin_set"] = ["*"]
        profile["disabled_plugins"] = ["unrelated"]
        self.assertEqual(status()["plugin"], "allowed")
        settings = profile["platform_settings"] = {}
        for entries, expected in (
            ([], "off"),
            (["  "], "off"),
            ([12345], "included"),
            (["other:GroupMessage:12345"], "restricted"),
            ([" main:GroupMessage:12345 "], "included"),
            ("12345", "unknown"),
        ):
            settings["id_whitelist"] = entries
            self.assertEqual(status()["whitelist"], expected)
        settings.update(id_whitelist=["67890"], wl_ignore_admin_on_group=True)
        self.assertEqual(status()["whitelist"], "admin_only")
        settings["enable_id_white_list"] = False
        self.assertEqual(status()["whitelist"], "off")
        settings["unique_session"] = True
        self.assertTrue(status()["isolated"])
        self.assertEqual(status()["plugin"], "per_sender")
        self.assertEqual(status()["whitelist"], "per_sender")
        self.assertEqual(routing_status(context, None, "12345")["plugin"], "unknown")
        context.get_config = lambda umo: (_ for _ in ()).throw(RuntimeError("内部错误"))
        self.assertEqual(status()["plugin"], "unknown")

    async def test_discovery_and_switch(self):
        data = await self.scan()
        self.assertEqual(set(data["directory"]["entries"]), {self.scope, self.other})
        self.assertEqual(list(data["groups"]), ["*"])
        self.assertEqual(len(self.calls), 4)
        await self.scan()
        self.assertEqual(len(self.calls), 4)
        self.assertIn("error", await self.manage("10001:33333", True))
        self.assertEqual(len(self.calls), 4)
        self.assertIn(self.scope, (await self.manage(self.scope, True))["groups"])
        self.assertTrue(self.config["dry_run"] and self.config["emergency_stop"])
        self.assertEqual(self.config["auto_groups"], [self.scope])
        self.store.save(self.scope, 0, {"stats": True})
        self.client._wsr_api_clients.clear()
        self.assertFalse((await self.scan(True))["directory"]["entries"])
        self.assertNotIn(self.scope, (await self.manage(self.scope, False))["groups"])
        self.assertEqual(
            json.loads(self.config.config_path.read_text())["enabled_groups"], []
        )
        self.assertTrue(self.store.config(self.scope)["stats"])
        self.assertIn("error", await self.manage(self.scope, True))
        with self.store.db() as db:
            rows = db.execute(
                "SELECT scopes FROM scope_history ORDER BY rowid"
            ).fetchall()
        self.assertEqual([json.loads(r[0]) for r in rows], [[], [self.scope]])

    async def test_only_one_bot_can_take_the_group(self):
        await self.scan()
        results = await asyncio.gather(
            self.manage(self.scope, True), self.manage(self.other, True)
        )
        self.assertEqual(sum("error" in result for result in results), 1)
        self.assertEqual(len(self.config["enabled_groups"]), 1)

    async def test_role_changed_or_missing(self):
        await self.scan()
        self.role = "member"
        self.assertIn("error", await self.manage(self.scope, True))
        self.role = "unknown"
        self.assertIn("error", await self.manage(self.scope, True, "unknown"))
        self.assertEqual(self.config["enabled_groups"], [])
        with self.assertRaises(ValueError):
            await self.manage(self.scope, "false")
        with self.assertRaises(ValueError):
            await self.panel.directory.roles([self.scope] * 9)

    async def test_failure_isolated_and_identity_checked(self):
        async def bad(action, self_id, **kw):
            if self_id == 10002:
                raise TimeoutError
            if action == "get_group_member_info":
                return dict(kw, user_id=10002, role="owner")
            return await self.call(action, self_id, **kw)

        self.client.api.call_action = bad
        data = await self.scan()
        self.assertEqual(data["directory"]["failed"], 1)
        self.assertEqual(list(data["directory"]["entries"]), [self.scope])
        self.assertIn("error", await self.manage(self.scope, True, "owner"))
        self.assertEqual(self.config["enabled_groups"], [])

    async def test_no_connection_table(self):
        async def single(action, **kw):
            if action == "get_login_info":
                return {"user_id": 10001}
            return await self.call(action, **kw)

        del self.client._wsr_api_clients
        self.client.api.call_action = single
        self.assertIn(self.scope, (await self.scan())["directory"]["entries"])
        self.assertEqual(await self.panel.directory.role(self.scope), "admin")

    async def test_write_failure_and_external_edit(self):
        await self.scan()
        self.config.fail = True
        with self.assertLogs(level="WARNING"):
            self.assertIn("error", await self.manage(self.scope, True))
        self.assertEqual(self.config["enabled_groups"], [])
        self.config.fail = False
        self.config.config_path.write_text('{"dry_run":false}')
        with self.assertLogs(level="WARNING"):
            self.assertIn("error", await self.manage(self.scope, True))
        self.assertEqual(self.config["enabled_groups"], [])
        self.assertFalse(json.loads(self.config.config_path.read_text())["dry_run"])

    async def test_close_expires_only_own_tasks(self):
        await self.scan()
        await self.manage(self.scope, True)
        self.private = SimpleNamespace(
            pending={(10001, 10003): (0, "id", 12345), (10001, 10004): (0, "id", 99999)}
        )
        keys = []
        for gid in (12345, 99999):
            self.activities.calls[10001, gid] = self.call
            self.review.pending[gid] = Entry(
                10003, 10001, gid, "test", time.time() + 60, None
            )
            self.router.flags[gid] = (time.time(), 10001, gid)
            keys.append(
                self.manager.approvals.create(
                    10001, gid, 10003, "lock", "test", str(gid)
                )
            )
        await self.manage(self.scope, False)
        await self.manage(self.scope, True)
        self.assertIsNone(self.manager.approvals.lookup(keys[0], 10001, 12345))
        self.assertIsNotNone(self.manager.approvals.lookup(keys[1], 10001, 99999))
        self.assertEqual(list(self.review.pending), [99999])
        self.assertEqual(list(self.router.flags), [99999])
        self.assertEqual(list(self.activities.calls), [(10001, 99999)])
        self.assertEqual(list(self.private.pending), [(10001, 10004)])
