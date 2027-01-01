"""对实际指令入口和临时审计库做回归，所有 QQ 调用留在测试进程。"""

import asyncio
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager import kick_guard
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.mentions import parse

BOT, GROUP, ADMIN, OWNER, OTHER = 10001, 12345, 10002, 10003, 10004
SCOPE = f"{BOT}:{GROUP}"


class KickCommands(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.manager = Manager(Path(directory.name) / "audit.db")
        self.now = 1_800_000_000
        self.enterContext(
            patch.object(kick_guard, "time", SimpleNamespace(time=lambda: self.now))
        )
        self.config = {
            "enabled_groups": [SCOPE],
            "dry_run": False,
            "emergency_stop": False,
            "risk_permissions": [
                f"{SCOPE}:{op}" for op in ("kick", "blacklist", "cleanup")
            ],
        }
        self.mid = 100
        self.roles = {BOT: "admin", ADMIN: "admin", OWNER: "owner", OTHER: "admin"}
        self.people = [{"user_id": OWNER, "role": "owner", "group_id": GROUP}]
        self.moves, self.alerts, self.writes = [], [], []
        self.kick_failure, self.async_hook = None, None

    async def call(self, action, **params):
        if self.async_hook:
            await self.async_hook(action, params)
        if action == "get_group_member_info":
            return dict(params, role=self.roles.get(params["user_id"], "member"))
        if action == "get_group_member_list":
            return {"data": self.people}
        if action == "send_group_msg":
            self.alerts.append(params)
            return {"message_id": -2}
        if action == "set_group_kick":
            self.moves.append(params)
            if self.kick_failure == "rejected":
                return {"retcode": 100, "status": "failed"}
            if self.kick_failure == "timeout":
                raise TimeoutError
        self.writes.append((action, params))
        return {}

    async def command(
        self, *items, actor=ADMIN, mid=None, group=GROUP, superuser=False, manager=None
    ):
        self.mid += 1
        return await (manager or self.manager).handle(
            self.call,
            self.config,
            BOT,
            group,
            actor,
            superuser,
            list(items),
            self.mid if mid is None else mid,
        )

    async def fill(self, count=5):
        for n in range(count):
            self.assertIn("已执行", await self.command("踢人", str(20001 + n)))

    def usage(self, group=GROUP):
        return self.manager.kicks.status(BOT, group)

    async def test_direct_real_mentions_and_text_nicknames_with_optional_reason(self):
        def read(*parts):
            return parse([("at", str(BOT)), *parts], BOT, self.config)

        parts = [("text", " 踢人 "), ("at", "20001")]
        self.assertEqual(read(*parts), ["踢人", "20001"])
        self.assertIn("已执行", await self.command(*read(*parts)))
        self.assertIn(
            "广告 诱导",
            await self.command(
                *read(("text", "拉黑 "), ("at", "20002"), ("text", " 广告 诱导"))
            ),
        )
        self.people.append({"user_id": 20003, "card": "小菜鸡", "nickname": "小 四"})
        await self.command(*read(("text", " 踢人 @小菜鸡")))
        await self.command(*read(("text", " 踢出 小 四")))
        self.assertEqual(
            [p["user_id"] for p in self.moves], [20001, 20002, 20003, 20003]
        )
        self.assertEqual(
            [p["reject_add_request"] for p in self.moves], [False, True, False, False]
        )
        self.assertFalse(self.alerts)
        with closing(sqlite3.connect(self.manager.path)) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM approvals").fetchone()[0], 0
            )

    async def test_ambiguous_name_still_needs_selection(self):
        self.people.extend(
            [
                {"user_id": 20001, "card": "小王"},
                {"user_id": 20002, "card": "小王 测试"},
            ]
        )
        self.assertIn("2 位同名", await self.command("踢人", "小王", "测试"))
        self.assertFalse(self.moves)
        await self.command("选", "2", actor=OTHER)
        self.assertFalse(self.moves)
        self.assertNotIn("（测试）", await self.command("选", "2"))
        self.assertEqual([p["user_id"] for p in self.moves], [20002])

    async def test_sixth_is_blocked_once_shared_by_all_operators(self):
        await self.fill(4)
        self.assertIn("已执行", await self.command("拉黑", "20005", actor=OTHER))
        self.assertEqual(self.usage(), (5, 0))
        self.assertIn("5/5", await self.command("踢人状态"))
        await self.command("踢人", "20006", actor=OWNER)
        self.assertEqual(self.usage(), (5, 600))
        self.assertEqual(len(self.alerts), 1)
        message = self.alerts[0]
        self.assertEqual(message["group_id"], GROUP)
        self.assertEqual(
            message["message"][0], {"type": "at", "data": {"qq": str(OWNER)}}
        )
        self.assertIn("恢复踢人", message["message"][1]["data"]["text"])
        self.now += 130
        self.assertIn("暂停", await self.command("踢出并拉黑", "20007"))
        self.assertEqual(self.usage(), (5, 470))
        self.assertEqual(len(self.moves), 5)
        self.assertEqual(len(self.alerts), 1)
        self.assertIn("已禁言", await self.command("禁言", "20006", "2分钟"))
        self.assertIn("暂停", await self.command("状态"))
        self.assertEqual(self.writes[-1][0], "set_group_ban")

    async def test_restart_rolling_window_boundary_and_automatic_resume(self):
        await self.fill(1)
        self.now += 2
        await self.fill(4)
        self.now += 598
        self.manager = Manager(self.manager.path)
        self.assertEqual(self.usage(), (4, 0))
        self.assertIn("已执行", await self.command("踢人", "20007"))
        await self.command("拉黑", "20008")
        self.manager = Manager(self.manager.path)
        self.now += 599
        self.assertIn("暂停", await self.command("踢人", "20009"))
        self.now += 1
        self.assertEqual(self.usage(), (0, 0))
        self.assertIn("已执行", await self.command("踢人", "20010"))
        self.assertEqual(len(self.moves), 7)
        self.assertEqual(len(self.alerts), 1)

    async def test_only_current_group_owner_can_resume_and_cannot_pre_clear(self):
        await self.fill()
        self.assertIn("计数不变", await self.command("恢复踢人", actor=OWNER))
        await self.command("踢人", "20006", mid=800)
        for actor in (ADMIN, OTHER, 30000):
            self.assertIn(
                "只有本群 QQ 群主",
                await self.command("解禁踢人", actor=actor, superuser=True),
            )
        self.config["dry_run"] = True
        self.assertIn("模拟", await self.command("恢复踢人", actor=OWNER))
        self.config["dry_run"] = False
        self.assertIn("缺少", await self.command("恢复踢人", actor=OWNER, mid=0))
        self.assertEqual(self.usage(), (5, 600))
        self.assertIn(
            "已解除", await self.command("解除踢人限制", actor=OWNER, mid=900)
        )
        self.assertEqual(self.usage(), (0, 0))
        self.assertIsNone(await self.command("踢人", "20006", mid=800))
        await self.fill()
        await self.command("踢人", "20006")
        self.assertEqual(len(self.alerts), 2)
        await self.command("恢复踢人", actor=OWNER, mid=900)
        self.assertEqual(self.usage(), (5, 600))
        self.roles[OWNER] = "admin"
        self.roles[OTHER] = "owner"
        self.assertIn("只有本群 QQ 群主", await self.command("恢复踢人", actor=OWNER))
        self.assertIn("已解除", await self.command("恢复踢人", actor=OTHER))

    async def test_no_cross_group_or_bot_and_no_replay(self):
        other = 12346
        self.config["enabled_groups"].append(f"{BOT}:{other}")
        self.config["risk_permissions"].append(f"{BOT}:{other}:kick")
        await asyncio.gather(
            *(self.command("踢人", "20100", mid=400) for _ in range(5))
        )
        self.assertEqual(self.usage(), (1, 0))
        await self.fill(4)
        await self.command("踢人", "20102")
        self.assertIn(
            "已执行", await self.command("踢人", "20100", mid=400, group=other)
        )
        self.assertEqual(self.usage(other), (1, 0))
        self.assertEqual(self.manager.kicks.status(BOT + 40, GROUP), (0, 0))
        await self.command("恢复踢人", actor=OWNER, group=other)
        self.assertEqual(self.usage(), (5, 600))

    async def test_simulation_denial_and_missing_id_do_not_consume(self):
        for key, value in (
            ("dry_run", True),
            ("commands_enabled", False),
            ("emergency_stop", True),
            ("action_deny", [f"{SCOPE}:{ADMIN}:kick"]),
            ("actor_deny", [f"{SCOPE}:{ADMIN}"]),
        ):
            with patch.dict(self.config, {key: value}):
                await self.command("踢人", "20001")
        with patch.dict(self.config, {"risk_permissions": []}):
            reply = await self.command("踢人", "20001")
            self.assertIn("未开放", reply)
            self.assertNotIn("编号", reply)
        self.assertIn("编号", await self.command("踢人", "20001", mid=0))
        await self.command("踢人", str(BOT))
        await self.command("踢人", str(OWNER))
        await self.command("踢人", str(ADMIN))
        await self.command("踢人", str(OTHER))
        await self.command("踢人", "20001", actor=30001)
        await self.command("踢人", "20001", "[CQ:at,qq=all]")
        self.assertEqual(self.usage(), (0, 0))
        self.assertFalse(self.writes or self.alerts)

    async def test_concurrent_two_managers_and_stalled_qq_calls(self):
        pending = asyncio.Event()
        reached = asyncio.Event()
        send_count = 0

        async def stall(action, params):
            nonlocal send_count
            if action == "set_group_kick":
                send_count += 1
                if send_count == 5:
                    reached.set()
                await pending.wait()

        self.async_hook = stall
        second = Manager(self.manager.path)
        jobs = [
            asyncio.create_task(
                self.command(
                    "踢人", str(22000 + n), manager=second if n % 2 else self.manager
                )
            )
            for n in range(5)
        ]
        try:
            await asyncio.wait_for(reached.wait(), 5)
            await asyncio.gather(
                *(
                    self.command("拉黑", str(23000 + n), manager=second)
                    for n in range(6)
                )
            )
            self.assertEqual(
                (send_count, len(self.alerts), self.usage()), (5, 1, (5, 600))
            )
        finally:
            pending.set()
            await asyncio.gather(*jobs)
        self.assertEqual(len(self.moves), 5)

    async def test_authorization_uses_one_lookup_per_role_and_identifies_the_problem(
        self,
    ):
        reads = []

        async def trace(action, params):
            if action == "get_group_member_info":
                reads.append(params["user_id"])

        self.async_hook = trace
        self.assertIn("已执行", await self.command("踢人", "20501"))
        self.assertCountEqual(reads, [ADMIN, BOT, 20501])
        self.assertIn("目标", await self.command("踢人", str(OTHER)))
        self.roles[BOT] = "member"
        self.assertIn("机器人权限不足", await self.command("踢人", "20502"))
        self.roles[BOT] = "admin"
        self.roles[ADMIN] = "member"
        self.assertIn("机器人管理员", await self.command("踢人", "20503"))
        self.assertEqual(self.usage(), (1, 0))

    async def test_cleanup_rechecks_requester_after_loading_candidates(self):
        self.add_inactive()

        async def revoke(action, params):
            if action == "get_group_member_list":
                self.roles[ADMIN] = "member"

        self.async_hook = revoke
        self.assertIn("权限不足", await self.command("清理不活跃", "30"))
        self.assertFalse(self.moves)
        self.assertEqual(self.usage(), (0, 0))

    async def test_astrbot_admin_can_only_kick_ordinary_members_in_authorized_group(
        self,
    ):
        actor = 10009
        self.roles[BOT] = "owner"
        self.roles[actor] = "member"
        self.config["risk_permissions"].extend([f"{SCOPE}:promote", f"{SCOPE}:demote"])

        async def send(verb, target, admin=True):
            return await self.command(verb, str(target), actor=actor, superuser=admin)

        for identity in (False, "admin", 1):
            self.assertIn("权限不足", await send("踢人", 20801, identity))
        with patch.dict(self.config, {"risk_permissions": [f"{BOT}:98765:kick"]}):
            self.assertIn("未开放", await send("踢人", 20801))
        with patch.dict(self.config, {"action_deny": [f"{SCOPE}:{actor}:kick"]}):
            self.assertIn("没有该操作权限", await send("踢人", 20801))
        self.roles[BOT] = "member"
        self.assertIn("机器人权限不足", await send("踢人", 20801))
        self.roles[BOT] = "owner"
        for protected in (BOT, actor, OWNER, ADMIN):
            self.assertNotIn("已执行", await send("踢人", protected))
        for verb, target in (
            ("拉黑", 20801),
            ("设管理员", 20801),
            ("取消管理员", ADMIN),
            ("清理不活跃", 30),
        ):
            self.assertIn("权限不足", await send(verb, target))
        self.assertFalse(self.moves)
        self.assertEqual(self.usage(), (0, 0))
        self.assertIn("已执行", await send("踢出", 20801))
        self.assertEqual([p["user_id"] for p in self.moves], [20801])
        self.assertFalse(self.moves[0]["reject_add_request"])
        await self.fill(4)
        await send("踢人", 20802)
        self.assertEqual(len(self.moves), 5)
        self.assertEqual(self.usage(), (5, 600))
        self.assertIn(
            "只有本群 QQ 群主",
            await self.command("恢复踢人", actor=actor, superuser=True),
        )

    async def test_astrbot_kick_permission_is_not_transferred_to_legacy_requester(self):
        key = self.manager.approvals.create(
            BOT, GROUP, 10009, "kick", '[20801, "", null]', "pre-upgrade"
        )
        result = await self.command("批准", key, actor=ADMIN, superuser=True)
        self.assertIn("权限不足", result)
        self.assertFalse(self.moves)

    async def test_astrbot_admin_nickname_selection_rechecks_identity(self):
        actor = 10009
        self.people.extend(
            dict(user_id=u, group_id=GROUP, card="小林") for u in (20801, 20802)
        )
        prompt = await self.command("踢人", "小林", actor=actor, superuser=True)
        self.assertIn("2 位同名", prompt)
        self.assertIn(
            "权限", await self.command("选", "2", actor=actor, superuser=False)
        )
        self.assertFalse(self.moves)
        await self.command("踢人", "小林", actor=actor, superuser=True)
        self.assertIn(
            "已执行", await self.command("选", "2", actor=actor, superuser=True)
        )
        self.assertEqual([p["user_id"] for p in self.moves], [20802])

    async def test_cleanup_stops_if_the_next_target_just_spoke(self):
        self.add_inactive()

        async def active(action, params):
            if action == "get_group_member_info" and params["user_id"] == 20032:
                params["last_sent_time"] = int(time.time())

        self.async_hook = active
        text = await self.command("清理不活跃", "30")
        self.assertIn("已移出 1 人", text)
        self.assertIn("最近有发言", text)
        self.assertEqual([v["user_id"] for v in self.moves], [20031])
        self.assertEqual(self.usage(), (1, 0))

    async def test_cleanup_stops_if_admin_loses_qq_role_mid_batch(self):
        self.add_inactive()

        async def demote(action, params):
            if action == "set_group_kick":
                self.roles[ADMIN] = "member"

        self.async_hook = demote
        text = await self.command("清理不活跃", "30")
        self.assertIn("已移出 1 人", text)
        self.assertIn("权限不足", text)
        self.assertEqual(len(self.moves), 1)
        self.assertEqual(self.usage(), (1, 0))

    async def test_reserved_batch_cannot_continue_after_owner_resets_limit(self):
        self.add_inactive()
        await self.fill(2)

        async def pause_then_reset(action, params):
            if action == "set_group_kick" and params["user_id"] == 20031:
                await self.command("踢人", "20299")
                await self.command("恢复踢人", actor=OWNER)

        self.async_hook = pause_then_reset
        self.assertIn("操作已停止", await self.command("清理不活跃", "30"))
        self.assertEqual(len(self.moves), 3)
        self.assertEqual(self.usage(), (0, 0))

    async def test_adapter_rejected_exception_releases_the_reservation(self):
        class Denied(Exception):
            def __init__(self):
                super().__init__()
                self.result = {"status": "failed", "retcode": 100}

        async def reject(action, params):
            if action == "set_group_kick":
                raise Denied()

        self.async_hook = reject
        self.assertIn("QQ 拒绝", await self.command("踢人", "22222"))
        self.assertEqual(self.usage(), (0, 0))

    async def test_debug_notification_is_tagged_and_does_not_forward_parameters(self):
        self.manager.router = SimpleNamespace(
            store=SimpleNamespace(current=lambda scope: (1, {"debug_mode": True}))
        )
        await self.fill()
        await self.command("踢人", "29999", "群内私人理由")
        parts = self.alerts[0]["message"]
        self.assertEqual(parts[0]["type"], "text")
        self.assertIn("【Q群管理工具】", parts[0]["data"]["text"])
        self.assertEqual(parts[1], {"type": "at", "data": {"qq": str(OWNER)}})
        self.assertNotIn("私人理由", str(parts))
        self.assertNotIn("29999", str(parts))

    def add_inactive(self):
        self.people.extend(
            {
                "user_id": u,
                "group_id": GROUP,
                "role": "member",
                "join_time": int(time.time()) - 86400 * 40,
            }
            for u in (20031, 20032, 20033, 20033, ADMIN, BOT)
        )

    async def test_cleanup_is_charged_per_member_and_never_overflows(self):
        self.add_inactive()
        await self.fill(2)
        self.assertIn("共移出 3 人", await self.command("清理不活跃", "30"))
        self.assertEqual([v["user_id"] for v in self.moves[-3:]], [20031, 20032, 20033])
        self.assertEqual(self.usage(), (5, 0))
        await self.command("踢人", "20006")
        self.assertEqual(self.usage(), (5, 600))
        await self.command("恢复踢人", actor=OWNER)
        await self.fill(4)
        size = len(self.moves)
        await self.command("清理不活跃", "30")
        self.assertEqual(len(self.moves), size)
        self.assertEqual(self.usage(), (4, 600))
        self.assertEqual(len(self.alerts), 2)

    async def test_partial_cleanup_releases_unused_slots_and_stops_on_revoke(self):
        self.add_inactive()

        async def revoke(action, params):
            if action == "set_group_kick":
                self.config["risk_permissions"].remove(f"{SCOPE}:cleanup")

        self.async_hook = revoke
        reply = await self.command("清理不活跃", "30")
        self.assertNotIn("已执行", reply)
        self.assertEqual(len(self.moves), 1)
        self.assertEqual(self.usage(), (1, 0))

    async def test_explicit_failure_is_refunded_timeout_is_not_retried(self):
        self.kick_failure = "rejected"
        await self.command("踢人", "20001")
        self.assertEqual(self.usage(), (0, 0))
        self.kick_failure = "timeout"
        self.assertIn("未确认", await self.command("踢人", "20002", mid=501))
        await self.command("踢人", "20002", mid=501)
        self.assertEqual(len(self.moves), 2)
        self.assertEqual(self.usage(), (1, 0))

    async def test_owner_lookup_failure_keeps_the_pause_and_falls_back_once(self):
        self.people = []
        await self.fill()
        self.assertIn("请群主留意", await self.command("踢人", "20006"))
        self.assertNotIn("请群主留意", await self.command("踢人", "20007"))
        self.assertEqual(self.usage(), (5, 600))
        self.assertFalse(self.alerts)

    async def test_owner_notification_failure_never_allows_extra_removals(self):
        async def offline(action, params):
            if action == "send_group_msg":
                raise TimeoutError

        self.async_hook = offline
        await self.fill()
        self.assertIn("恢复踢人", await self.command("踢人", "20006"))
        self.assertEqual(len(self.moves), 5)
        self.assertEqual(self.usage(), (5, 600))

    async def test_legacy_approval_source_cannot_be_replayed_after_upgrade(self):
        mid = 808
        key = self.manager.approvals.create(
            BOT,
            GROUP,
            ADMIN,
            "kick",
            '[20001, "广告", null]',
            f"aiocqhttp:{SCOPE}:{mid}",
        )
        with closing(sqlite3.connect(self.manager.path)) as db, db:
            db.execute("DROP TABLE kick_slots")
            db.execute("DROP TABLE kick_pauses")
            db.execute("PRAGMA user_version=2")
        self.manager = Manager(self.manager.path)
        self.manager = Manager(self.manager.path)
        (backup,) = self.manager.path.parent.glob("audit.db.before-v3-*")
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (2,))
            self.assertEqual(db.execute("SELECT id FROM approvals").fetchone(), (key,))
        await self.command("踢人", "20001", "广告", mid=mid)
        self.assertFalse(self.moves)
        await self.command("批准", key, actor=OWNER, mid=809)
        await self.command("踢人", "20001", "广告", mid=mid)
        self.assertEqual((len(self.moves), self.usage()), (1, (1, 0)))

    async def test_management_parameters_still_required_and_no_approval_for_membership_changes(
        self,
    ):
        operations = ("promote", "demote", "title", "notice", "rename")
        self.config["risk_permissions"].extend(f"{SCOPE}:{key}" for key in operations)
        self.roles[BOT] = "owner"
        for args in (
            ["设管理员"],
            ["改群名"],
            ["发公告"],
            ["设置头衔", "20001"],
            ["清理不活跃"],
            ["清理不活跃", "7"],
        ):
            await self.command(*args)
        self.assertFalse(self.writes)
        await self.command("设管理员", "20001")
        await self.command("取消管理员", str(OTHER))
        await self.command("设置头衔", "20001", "志愿者")
        await self.command("发公告", "群活动说明")
        self.assertEqual(
            [k for k, _ in self.writes],
            [
                "set_group_admin",
                "set_group_admin",
                "set_group_special_title",
                "_send_group_notice",
            ],
        )
        self.assertFalse(self.alerts)
        self.assertEqual(self.usage(), (0, 0))
