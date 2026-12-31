import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.policy import resolve


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.manager = Manager(Path(tmp.name) / "test.db")
        self.roles = {10001: "admin", 10002: "admin", 10003: "member"}
        self.config = {"enabled_groups": ["10001:12345"], "emergency_stop": False, "dry_run": False}
        self.writes = []
        self.fail = False

    async def call(self, action, **kw):
        if action == "get_group_member_info":
            return dict(kw, role=self.roles[kw["user_id"]])
        self.writes.append((action, kw))
        if self.fail:
            raise TimeoutError

    async def send(self, cmd, admin=False):
        return await self.manager.handle(
            self.call, self.config, 10001, 12345, 10002, admin, cmd.split(), len(self.writes) + 1
        )

    async def test_allow(self):
        await self.send("禁言 10003 半小时")
        await self.send("解除禁言 10003")
        self.assertEqual(
            self.writes,
            [("set_group_ban", dict(group_id=12345, user_id=10003, duration=t)) for t in (1800, 0)],
        )

    async def test_disabled(self):
        self.config.clear()
        await self.send("禁言 10003 60", True)
        self.assertFalse(self.writes)

    async def test_limits(self):
        for arg in ("0", "-1", "2小时", "3601", "1分钟 多余"):
            await self.send("禁言 10003 " + arg)
        self.assertFalse(self.writes)

    async def test_hierarchy(self):
        self.roles[10002] = "member"
        await self.send("解禁 10003")
        self.roles[10003] = "admin"
        await self.send("解禁 10003", True)
        self.roles[10001] = "owner"
        self.roles[10002] = "admin"
        await self.send("解禁 10003")
        self.assertFalse(self.writes)

    async def test_lookup_failure(self):
        await self.send("解禁 11111")
        self.assertFalse(self.writes)

    async def test_audit(self):
        self.assertIsNone(await self.send("随便禁言 10003 60"))
        self.fail = True
        await self.send("禁言 10003 5分钟")
        with closing(sqlite3.connect(self.manager.path)) as db:
            rows = db.execute("select action,result from audit order by id").fetchall()
        self.assertEqual(
            rows, [("ignore", "skipped"), ("pass", "pending"), ("pass", "unconfirmed")]
        )
        self.assertEqual(len(self.writes), 1)

    async def test_emergency(self):
        self.config.pop("emergency_stop")
        await self.send("解禁 10003")
        self.assertFalse(self.writes)

    async def test_dry_run(self):
        self.config.pop("dry_run")
        self.assertIn("模拟", await self.send("禁言 10003 10秒"))
        self.assertFalse(self.writes)

    async def test_scope(self):
        self.assertFalse(resolve(self.config, 10002, 12345, "mute").enabled)
        self.assertFalse(resolve(self.config, 10001, 12346, "mute").enabled)
        self.config["enabled_groups"].append("10002:12345")
        await self.send("解禁 10003")
        self.assertFalse(self.writes)

    async def test_override(self):
        self.config["overrides"] = [
            '{"bot":"10001","dry_run":true}',
            '{"bot":"10001","group":"12345","max_seconds":90}',
            '{"bot":"10001","group":"12345","operation":"mute","dry_run":false}',
        ]
        await self.send("禁言 10003 91")
        await self.send("解禁 10003")
        self.assertFalse(self.writes)
        await self.send("禁言 10003 90")
        self.assertEqual(len(self.writes), 1)

    async def test_invalid_config(self):
        self.config["overrides"] = ["oops"]
        await self.send("禁言 10003 10")
        self.assertFalse(self.writes)

    async def test_replay(self):
        for msg in (None, 0, 55, 55):
            manager = Manager(self.manager.path)
            await manager.handle(
                self.call, self.config, 10001, 12345, 10002, False, ["解禁", "10003"], msg
            )
        self.assertEqual(len(self.writes), 1)

    async def test_stop_during_lookup(self):
        async def stop(action, **kw):
            self.config["emergency_stop"] = True
            return await self.call(action, **kw)

        await self.manager.handle(
            stop, self.config, 10001, 12345, 10002, False, ["解禁", "10003"], 99
        )
        self.assertFalse(self.writes)

    async def test_migration(self):
        path = self.manager.path.parent / "old.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE audit(result TEXT)")
            db.execute("INSERT INTO audit VALUES ('success')")
            db.commit()
        Manager(path)
        self.assertEqual(len(list(path.parent.glob("old.db.before-v3-*"))), 1)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(
                db.execute("SELECT result, request_id FROM audit").fetchone(), ("success", None)
            )

    async def probe(self, cmd, answer="mute"):
        from unittest.mock import AsyncMock

        self.model = AsyncMock(return_value=answer)
        self.config["fallback_provider"] = "test"
        return await self.manager.handle(
            self.call, self.config, 10001, 12345, 10002, False, cmd.split(), 123, self.model
        )

    async def test_exact_no_model(self):
        self.config["mute_aliases"] = ["闭麦"]
        self.config["actor_allow"] = ["10001:12345:10002"]
        await self.probe("闭麦 10003 60")
        self.model.assert_not_awaited()
        self.assertEqual(len(self.writes), 1)

    async def test_blacklist_first(self):
        self.config["actor_allow"] = self.config["actor_deny"] = ["10001:12345:10002"]
        for cmd in ("禁言 10003 60", "安静 10003 60"):
            await self.probe(cmd)
            self.model.assert_not_awaited()
        self.assertFalse(self.writes)

    async def test_allowlist_scope(self):
        self.config["actor_allow"] = ["10001:12345:10009"]
        await self.probe("安静 10003 60")
        self.model.assert_not_awaited()
        self.config["actor_allow"] = ["10001:12346:10009"]
        await self.probe("安静 10003 60")
        self.model.assert_awaited_once_with("test", "安静")

    async def test_invalid_no_model(self):
        for cmd in ("禁言 10003", "安静 10003 9999", "安静 10001 5", "状态", "帮助"):
            await self.probe(cmd)
            self.model.assert_not_awaited()
        self.roles[10002] = "member"
        self.config["actor_allow"] = ["10001:12345:10002"]
        await self.probe("安静 10003 60")
        self.model.assert_not_awaited()
        self.assertFalse(self.writes)

    async def test_semantic_suggest_only(self):
        reply = await self.probe("安静 10003 60")
        self.model.assert_awaited_once_with("test", "安静")
        self.assertIn("@机器人 禁言 10003 60", reply)
        for answer in ("release", "ignore", "not valid", None):
            self.assertIsNone(await self.probe("安静 10003 60", answer))
        self.assertFalse(self.writes)

    async def test_conflicting_alias(self):
        self.config["release_aliases"] = ["禁言"]
        await self.probe("禁言 10003 60")
        self.model.assert_not_awaited()
        self.assertFalse(self.writes)

    async def manage(self, text, user=10002, msg=15, group=12345, superuser=False):
        return await self.manager.handle(
            self.call, self.config, 10001, group, user, superuser, text.split(), msg
        )

    async def legacy_lock(self, action="全群禁言"):
        """升级前产生的待办仍绑定原操作人与来源。"""
        self.config["whole_ban_groups"] = ["10001:12345", "10001:12346"]
        self.roles[10004] = "owner"
        return self.manager.approvals.create(
            10001, 12345, 10002, "lock" if action == "全群禁言" else "unlock",
            "维护", "aiocqhttp:10001:12345:15"
        )

    async def test_lock_and_unlock_direct(self):
        self.config["whole_ban_groups"] = ["10001:12345"]
        self.assertIn("开启", await self.manage("全群禁言"))
        self.assertIn("活动结束", await self.manage("解除全群禁言 活动结束", msg=16))
        self.assertEqual(self.writes, [
            ("set_group_whole_ban", {"group_id": 12345, "enable": True}),
            ("set_group_whole_ban", {"group_id": 12345, "enable": False}),
        ])

    async def test_query_role(self):
        self.assertIn("管理员", await self.manage("查成员 10001"))
        self.assertNotIn("本群身份", await self.manage("查成员 10001", 10003))
        self.assertFalse(self.writes)

    async def test_card_scope(self):
        await self.manage("改名片 10003 新成员")
        self.config["card_groups"] = ["10001:12345"]
        await self.manage("改名片 10003 [CQ:at]")
        await self.manage("改名片 10003 新成员", 10003)
        self.assertFalse(self.writes)
        await self.manage("改名片 10003 新成员")
        self.assertEqual(
            self.writes, [("set_group_card", dict(group_id=12345, user_id=10003, card="新成员"))]
        )

    async def test_risk_closed(self):
        self.assertIn("未开放", await self.manage("全群禁言 维护"))
        self.config["whole_ban_groups"] = ["10001:12345"]
        self.config["dry_run"] = True
        self.assertIn("模拟", await self.manage("全群禁言 维护"))
        self.assertFalse(self.writes)

    async def test_review_bound(self):
        key = await self.legacy_lock()
        cmd = "批准 " + key
        self.config["enabled_groups"].append("10001:12346")
        await self.manage(cmd, 10004, 16, 12346)
        await self.manage(cmd, 10002, 17, superuser=True)
        await self.manage(cmd, 10003, 18)
        self.roles[10002] = "member"
        await self.manage(cmd, 10004, 19)
        self.assertFalse(self.writes)

    async def test_review_race(self):
        import asyncio

        key = await self.legacy_lock()
        self.manager = Manager(self.manager.path)
        await asyncio.gather(*(self.manage("批准 " + key, 10004, i) for i in (16, 17)))
        self.assertEqual(self.writes, [("set_group_whole_ban", dict(group_id=12345, enable=True))])

    async def test_review_rejected(self):
        key = await self.legacy_lock()
        await self.manage("拒绝 " + key, 10004, 16)
        await self.manage("批准 " + key, 10004, 17)
        self.assertFalse(self.writes)

    async def test_expired(self):
        key = await self.legacy_lock()
        with closing(sqlite3.connect(self.manager.path)) as db, db:
            db.execute("UPDATE approvals SET expires=0")
        await self.manage("批准 " + key, 10004, 16)
        self.assertFalse(self.writes)

    async def test_unlock_timeout(self):
        key = await self.legacy_lock("解除全群禁言")
        self.fail = True
        self.assertIn("未确认", await self.manage("批准 " + key, 10004, 16))
        await self.manage("批准 " + key, 10004, 17)
        self.assertEqual(self.writes, [("set_group_whole_ban", dict(group_id=12345, enable=False))])

    async def test_adapter_error(self):
        async def bad_response(action, **kw):
            if action == "set_group_ban":
                return {"status": "failed", "retcode": 100}
            return await self.call(action, **kw)

        reply = await self.manager.handle(
            bad_response, self.config, 10001, 12345, 10002, False, ["解禁", "10003"], 1
        )
        self.assertIn("QQ 拒绝", reply)

    async def test_upgrade_v1(self):
        path = self.manager.path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DROP TABLE approvals")
            db.execute("PRAGMA user_version=1")
            db.execute("INSERT INTO audit(result) VALUES ('success')")
        Manager(path)
        Manager(path)
        snapshots = list(path.parent.glob("test.db.before-v3-*"))
        self.assertEqual(len(snapshots), 1)
        with closing(sqlite3.connect(snapshots[0])) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT result FROM audit").fetchone(), ("success",))
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (3,))
            self.assertEqual(db.execute("SELECT count(*) FROM approvals").fetchone(), (0,))

    def names(self):
        self.roles[10005] = "member"
        self.rows = [
            dict(user_id=10003, nickname="小明", card="张 三"),
            dict(user_id=10005, nickname="阿飞", card="小明"),
        ]
        original = self.call

        async def listed(action, **kw):
            if action == "get_group_member_list":
                return self.rows
            return await original(action, **kw)

        self.call = listed

    async def test_names_unique(self):
        self.names()
        await self.manage("解禁 阿飞")
        self.assertEqual(self.writes[0][1]["user_id"], 10005)
        await self.manage("解禁 小")
        self.assertEqual(len(self.writes), 1)

    async def test_duplicate_names(self):
        self.names()
        prompt = await self.manage("禁言 小明 60")
        for text in ("2 位", "10003", "10005", "阿飞"):
            self.assertIn(text, prompt)
        await self.manage("选 2", user=10003, msg=16)
        await self.manage("选 2", group=12346, msg=17)
        await self.manage("选 3", msg=18)
        self.assertFalse(self.writes)
        self.rows.reverse()
        await self.manage("选 2", msg=19)
        await self.manage("选 1", msg=20)
        self.assertEqual(
            self.writes, [("set_group_ban", dict(group_id=12345, user_id=10005, duration=60))]
        )

    async def test_changed_name(self):
        self.names()
        await self.manage("解禁 小明")
        self.rows.pop()
        await self.manage("选 2", msg=16)
        self.assertFalse(self.writes)

    async def test_cancel_and_expiry(self):
        self.names()
        await self.manage("解禁 小明")
        await self.manage("取消选择", msg=16)
        await self.manage("选 1", msg=17)
        await self.manage("解禁 小明", msg=18)
        self.manager.choices.get((10001, 12345, 10002)).expires = 0
        await self.manage("选 1", msg=19)
        self.assertFalse(self.writes)

    async def test_permission_changed(self):
        self.names()
        await self.manage("解禁 小明")
        self.roles[10002] = "member"
        await self.manage("选 1", msg=16)
        self.assertFalse(self.writes)
