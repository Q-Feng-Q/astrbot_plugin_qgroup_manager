"""审核恢复、回执与审计。在临时目录模拟 QQ 返回值，不连接真实账号。"""

import asyncio
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_review_flows as flow
from astrbot_plugin_qgroup_manager import review_queue, review_texts
from astrbot_plugin_qgroup_manager.activities import Activities
from astrbot_plugin_qgroup_manager.messaging import Private
from astrbot_plugin_qgroup_manager.monitor import Monitor
from astrbot_plugin_qgroup_manager.review import Review
from astrbot_plugin_qgroup_manager.routing import Router
from test_review_flows import ADMIN, BOT, GROUP, OWNER, REVIEW_GROUP, SCOPE, USER, plain


class Recovery(flow.ReviewFixture):
    def setUp(self):
        super().setUp()
        self.secret = secrets.token_bytes(32).hex()
        # 不依赖开发机环境中的任何真实配置。
        env = patch.dict(os.environ, {"QGM_REVIEW_SECRET": ""})
        env.start()
        self.addCleanup(env.stop)
        self.context = SimpleNamespace(
            get_config=lambda: {"dashboard": {"jwt_secret": self.secret}}
        )
        self.reload()
        self.configure(join_mode="manual", punish=True, recall=True)

    def reload(self):
        self.review = Review(self.store, self.manager, self.config)
        self.router = self.review.router = self.manager.router = self.store.router = (
            Router(self)
        )
        return self.router

    def audit(self):
        with closing(sqlite3.connect(self.manager.path)) as db:
            return db.execute(
                "SELECT actor,target,operation,rule_id,action,result FROM audit ORDER BY id"
            ).fetchall()

    def task(self, ticket):
        with self.store.db() as db:
            return db.execute(
                "SELECT state,expires,payload FROM review_tasks WHERE ticket=?",
                (ticket,),
            ).fetchone()

    async def test_denials_are_specific_and_searchable_without_ticket_or_text(self):
        key = await self.flag(text="测试用原消息不应进审计")
        await self.handle(key, actor=USER)
        self.roles[USER] = "admin"
        await self.handle(key, actor=USER)
        self.roles[USER] = "member"
        self.fail_actions.add("get_group_member_info")
        await self.handle(key)
        self.fail_actions.clear()
        self.configure(seconds=75)
        await self.handle(key)
        log = [x for x in self.audit() if x[2] == "review_message"]
        self.assertEqual(len(log), 4)
        self.assertEqual(log[0][:2], (USER, USER))
        self.assertEqual(log[-1][:2], (ADMIN, USER))
        self.assertEqual(
            [r[3] for r in log],
            [
                "审核人是普通成员",
                "审核人是发言人本人",
                "审核人身份查询失败",
                "禁言或撤回设置已修改",
            ],
        )
        self.assertEqual(log[-1][4:], ("违规", "stale"))
        view = json.dumps(self.panel.state(), ensure_ascii=False)
        self.assertIn("审核人是普通成员", view)
        self.assertNotIn(key, view)
        self.assertNotIn("测试用原消息不应进审计", view)
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_ban"))
        before = len(self.audit())
        self.assertIsNone(await self.handle(key, group=REVIEW_GROUP))
        self.assertEqual(len(self.audit()), before)

    async def test_reconnect_keeps_deadline_and_uses_new_bot_connection(self):
        request = secrets.token_hex(16)
        await self.join(text="报名内容不入库", id=request)
        key = next(iter(self.review.pending))
        old = self.task(key)
        self.assertTrue(self.router.queue.stable)
        self.assertEqual(old[0], "waiting")
        self.assertNotIn(request.encode(), old[2])
        self.assertNotIn(self.secret.encode(), old[2])
        self.assertNotIn("报名内容不入库".encode(), old[2])
        for file in self.store.path.parent.glob("*.db*"):
            self.assertFalse(
                any(
                    needle in file.read_bytes()
                    for needle in (
                        request.encode(),
                        self.secret.encode(),
                        "报名内容不入库".encode(),
                    )
                )
            )
        prior = len(self.calls)
        self.reload()
        self.assertEqual(prior, len(self.calls))
        self.assertEqual(self.review.pending[key].expires, old[1])
        await self.join(id=request)
        self.assertEqual(prior, len(self.calls))
        self.assertEqual(list(self.review.pending), [key])
        parts = [("reply", "-889"), ("at", str(BOT)), ("text", "通过")]
        args = self.router.quoted(BOT, GROUP, ADMIN, parts)
        self.assertEqual(args, ["通过", key])
        called = []

        async def replacement(action, **kw):
            called.append(action)
            if action == "set_group_add_request":
                self.assertTrue(kw["flag"] == request)
            return await self.call(action, **kw)

        reply = await self.router.handle(replacement, BOT, GROUP, ADMIN, args, 17)
        self.assertIn("已通过", reply)
        self.assertEqual(called.count("set_group_add_request"), 1)
        self.assertEqual(self.task(key), ("done", old[1], None))
        self.reload()
        self.assertIn("重复", await self.handle(key, "拒绝"))
        self.assertEqual(len(self.actions("set_group_add_request")), 1)
        self.assertNotIn(request, str(self.audit()))

    async def test_restored_join_uses_encrypted_snapshot_without_new_lookup(self):
        self.configure(
            join_mode="rules",
            join_allow=["玩家交流"],
            join_level=40,
            join_result_notice=True,
            review_mode="current",
            review_users=[str(OWNER)],
        )
        await self.join("玩家交流")
        key = next(iter(self.review.pending))
        task = self.task(key)
        self.assertNotIn("小雪".encode(), task[2])
        self.assertNotIn("玩家交流".encode(), task[2])
        self.assertIn("命中硬规则「通过回答」第 1 条", self.sends()[0])
        self.reload()
        self.profile.update(nickname="新昵称", qqLevel=50)
        self.calls.clear()
        self.assertEqual(await self.handle(key, "通过"), "已通过入群")
        self.assertFalse(self.actions("get_stranger_info"))
        self.assertEqual(len(self.sends()), 1)
        self.assertEqual(self.actions("send_private_msg")[0]["user_id"], OWNER)
        msg = self.sends()[0]
        for part in (
            "小雪",
            "35 级",
            "玩家交流",
            "通过回答",
            "40 级",
            "经人工复核，已通过入群",
        ):
            self.assertIn(part, msg)
        for part in ("新昵称", "50 级", "请管理员审核", "群助手判断", key):
            self.assertNotIn(part, msg)
        self.assertEqual(self.task(key), ("done", task[1], None))
        self.assertNotIn("玩家交流", str(self.audit()))

    async def test_pending_without_saved_details_can_still_be_reviewed(self):
        self.configure(review_mode="current", review_users=[str(OWNER)])
        await self.join("之前提交的说明")
        key = next(iter(self.review.pending))
        self.configure(join_result_notice=True)
        self.reload()
        self.calls.clear()
        self.assertEqual(await self.handle(key, "拒绝"), "已拒绝入群")
        self.assertEqual(len(self.sends()), 1)
        self.assertIn("小雪", self.sends()[0])
        self.assertIn("请查看原申请", self.sends()[0])
        self.assertIn("经人工复核，已拒绝入群", self.sends()[0])

    async def test_restored_review_checks_roles_permissions_and_policy(self):
        key = await self.flag(mid=-412)
        original_expiry = self.task(key)[1]
        self.configure(welcome="欢迎加入", stats=True)
        self.reload()
        self.assertIn(key, self.router.flags)
        self.roles[ADMIN] = "member"
        self.assertIn("普通成员", await self.handle(key))
        self.roles[ADMIN] = "admin"
        self.config["emergency_stop"] = True
        self.assertIn("急停", await self.handle(key))
        self.config["emergency_stop"] = False
        self.config["auto_groups"] = []
        self.assertIn("自动操作", await self.handle(key))
        self.config["auto_groups"] = [SCOPE]
        self.assertFalse(self.actions("delete_msg"))
        self.assertEqual(self.task(key)[1], original_expiry)
        self.assertIn("已撤回", await self.handle(key))
        self.assertEqual(self.actions("delete_msg"), [{"message_id": -412}])
        self.reload()
        self.assertIn("重复", await self.handle(key))
        self.assertEqual(len(self.actions("set_group_ban")), 1)

    async def test_changed_policy_after_restart_stops_old_work(self):
        key = await self.flag()
        await self.join()
        join = next(iter(self.review.pending))
        self.configure(join_mode="off", seconds=180)
        self.reload()
        self.assertIn("禁言或撤回", await self.handle(key))
        self.assertIn("修改", await self.handle(join, "通过"))
        self.configure(join_mode="manual", seconds=60)
        self.reload()
        self.assertNotIn(key, self.router.flags)
        self.assertNotIn(join, self.review.pending)
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_add_request"))

    async def test_competing_instances_and_two_destinations_only_once(self):
        self.configure(review_users=[str(OWNER)], review_mode="current")
        key = await self.flag(mid=99)
        old = self.router
        self.reload()
        results = await asyncio.gather(
            old.handle(self.call, BOT, GROUP, ADMIN, ["违规", key], 42),
            self.router.handle(self.call, BOT, 0, OWNER, ["批准", key], 43),
        )
        self.assertEqual(sum("已撤回" in x for x in results), 1)
        self.assertEqual(sum("重复" in x for x in results), 1)
        self.assertEqual(self.actions("delete_msg"), [{"message_id": 99}])
        self.assertEqual(len(self.actions("set_group_ban")), 1)

    async def test_interrupted_write_and_unknown_status_never_replay(self):
        key = await self.flag()
        self.assertTrue(self.router.queue.claim(key, BOT, GROUP, "message"))
        self.reload()
        self.assertIn("已被认领", await self.handle(key))
        self.assertFalse(self.actions("delete_msg"))
        await self.join()
        join = next(iter(self.review.pending))
        self.fail_actions.add("set_group_add_request")
        self.assertIn("未知", await self.handle(join, "通过"))
        self.reload()
        self.assertIn("未确认", await self.handle(join, "通过"))
        self.assertEqual(len(self.actions("set_group_add_request")), 1)
        self.assertEqual(self.task(join)[0], "unknown")
        self.assertIsNone(self.task(join)[2])

    async def test_corrupt_payload_or_changed_key_does_not_allow_an_approval(self):
        await self.join()
        key = next(iter(self.review.pending))
        msg = await self.flag()
        with self.store.db() as db:
            db.execute(
                "UPDATE review_tasks SET payload=? WHERE ticket=?", (b"not a task", key)
            )
        self.reload()
        self.assertIn("无法安全恢复", await self.handle(key, "通过"))
        self.assertIsNone(self.task(key)[2])
        self.assertIn(msg, self.router.flags)
        self.secret = secrets.token_hex(32)
        self.reload()
        self.assertIn("无法安全恢复", await self.handle(msg))
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_add_request"))

    async def test_deactivation_and_reenable_does_not_revive_old_tasks(self):
        key = await self.flag()
        await self.join()
        join = next(iter(self.review.pending))
        # 活动表由 AstrBot 插件初始化时建立。
        self.activities = Activities(self.store, self.manager, self.config)
        self.panel._deactivate(BOT, GROUP)
        self.reload()
        self.assertIsNone(self.task(key))
        self.assertIsNone(self.task(join))
        self.assertIsNone(await self.handle(key))
        self.assertIsNone(await self.handle(join, "通过"))
        self.assertIsNone(
            self.router.quoted(BOT, GROUP, ADMIN, [("reply", "-889"), ("text", "违规")])
        )

    async def test_expiry_across_restart_is_audited_exactly_once(self):
        key = await self.flag()
        await self.join()
        join = next(iter(self.review.pending))
        with patch("time.time", return_value=time.time() + 902):
            self.reload()
            self.router.expire()
            self.review.expire()
            self.reload()
            self.router.expire()
            self.assertEqual(
                len([row for row in self.audit() if row[5] == "expired"]), 2
            )
            for ticket in (key, join):
                self.assertEqual(self.task(ticket)[0], "expired")
                self.assertIsNone(self.task(ticket)[2])
            self.assertIn("15 分钟", await self.handle(key))
            self.assertNotIn(join, self.review.pending)
        with patch("time.time", return_value=time.time() + 4510):
            self.router.expire()
            self.assertIsNone(self.task(join))
            self.assertIsNone(self.task(key))

    async def test_join_notice_closes_only_matching_pending_request_once(self):
        now = int(time.time())
        await self.review.receive(self.call, BOT, GROUP, USER, "first", "", stamp=now)
        key = next(iter(self.review.pending))
        self.reload()
        for bot, gid, uid, stamp in (
            (BOT + 7, GROUP, USER, now),
            (BOT, GROUP + 8, USER, now),
            (BOT, GROUP, USER + 9, now),
            (BOT, GROUP, USER, now - 1),
        ):
            self.review.joined(bot, gid, uid, dict(time=stamp))
        self.assertIn(key, self.review.pending)
        self.assertEqual(self.task(key)[0], "waiting")
        msg = dict(time=now + 7, operator_id=ADMIN, sub_type="approve")
        for _ in range(2):
            self.review.joined(BOT, GROUP, USER, msg)
        self.assertNotIn(key, self.review.pending)
        self.assertEqual(self.task(key)[0], "joined")
        self.assertIsNone(self.task(key)[2])
        self.assertEqual(
            [r[:4] for r in self.audit() if r[-1] == "joined"],
            [(ADMIN, USER, "join", "QQ 通知同意入群，关闭待办")],
        )
        self.reload()
        self.assertIn("已通知该成员入群", await self.handle(key, "通过"))
        self.assertNotIn(key, self.review.pending)
        self.assertFalse(self.actions("set_group_add_request"))
        with patch("time.time", return_value=now + 901):
            self.router.expire()
            self.review.expire()
            self.assertFalse([r for r in self.audit() if r[-1] == "expired"])
        await self.join(id="next")
        second = next(iter(self.review.pending))
        self.assertNotEqual(key, second)
        self.review.joined(BOT, GROUP, USER, dict(operator_id=USER, sub_type="invite"))
        self.assertEqual(
            self.audit()[-1][:4], (0, USER, "join", "QQ 通知邀请入群，关闭待办")
        )

    async def test_join_during_profile_or_automatic_role_check_prevents_writes(self):
        for step in ("get_stranger_info", "get_group_member_info"):
            with self.subTest(step=step):
                self.configure(join_mode="rules", join_allow=["同意"], join_level=8)
                self.calls.clear()

                async def notify(action, expected=step, **params):
                    if action == expected:
                        self.review.joined(BOT, GROUP, USER, {})
                    return await self.call(action, **params)

                await self.review.receive(notify, BOT, GROUP, USER, step, "同意")
                self.assertTrue(self.actions(step))
                self.assertFalse(self.writes())
                self.assertFalse(self.review.pending or self.review.evaluating)
                self.assertEqual(self.audit()[-1][-1], "joined")

    async def test_join_during_manual_role_check_stops_approval(self):
        await self.join()
        key = next(iter(self.review.pending))
        old = self.call

        async def notify(action, **params):
            if action == "get_group_member_info" and params["user_id"] == BOT:
                self.review.joined(BOT, GROUP, USER, {})
            return await old(action, **params)

        self.call = notify
        self.assertIn("已通知该成员入群", await self.handle(key, "通过"))
        self.assertFalse(self.actions("set_group_add_request"))
        self.assertEqual(self.task(key)[0], "joined")

    async def test_superseded_join_cannot_be_restored(self):
        await self.join(id="one")
        first = next(iter(self.review.pending))
        await self.join(id="two")
        second = next(iter(self.review.pending))
        self.reload()
        self.assertIn("重新提交", await self.handle(first, "通过"))
        self.assertEqual(self.task(first)[0], "superseded")
        self.assertIn("已拒绝", await self.handle(second, "拒绝"))
        self.assertEqual(len(self.actions("set_group_add_request")), 1)

    async def test_restored_card_and_command_still_require_different_reviewer(self):
        self.config["interaction_groups"] = [SCOPE]
        self.configure(card_enabled=True)
        cfg = self.store.config(SCOPE)
        await self.router.card(
            self.call, BOT, GROUP, USER, USER, "selfcard", "新名片", cfg, 765
        )
        card = next(iter(self.router.cards))
        await self.router.command(
            self.call, BOT, GROUP, ADMIN, "安静", USER, "禁言 小明 60", "mute", cfg
        )
        command = next(iter(self.router.commands))
        self.reload()
        self.assertIn("其他管理员", await self.handle(command, "批准"))
        self.assertIn("未执行", await self.handle(command, "批准", OWNER))
        self.assertFalse(self.actions("set_group_ban"))
        await self.handle(card, "批准")
        self.assertEqual(len(self.actions("set_group_card")), 1)
        self.reload()
        self.assertIn("重复", await self.handle(card, "批准", OWNER))
        self.assertIn("重复", await self.handle(command, "批准", OWNER))
        self.assertEqual(len(self.actions("set_group_card")), 1)

    async def test_friend_request_is_sealed_and_not_replayed(self):
        self.config["private_bots"] = [str(BOT)]
        private = Private(self.manager, self.config)
        flag = secrets.token_hex(16)
        await private.receive_friend(self.call, BOT, USER, flag, "", None)
        key = next(iter(private.friends))
        self.assertNotIn(flag.encode(), self.task(key)[2])
        self.reload()
        private = Private(self.manager, self.config)
        self.assertEqual(list(private.friends), [key])
        await private.receive_friend(self.call, BOT, USER, flag, "", None)
        self.assertEqual(len(private.friends), 1)
        self.assertIn(
            "已执行",
            await private.handle(self.call, BOT, ADMIN, 555, "同意好友 " + key),
        )
        self.reload()
        private = Private(self.manager, self.config)
        self.assertFalse(private.friends)
        self.assertEqual(len(self.actions("set_friend_add_request")), 1)

    async def test_no_id_and_invalid_id_show_only_numbered_actions(self):
        original = self.call
        returns = iter([{}, None, {"message_id": 0}, {"data": {"message_id": "bad"}}])

        async def no_mid(action, **kw):
            result = await original(action, **kw)
            return next(returns) if action == "send_group_msg" else result

        self.call = no_mid
        review_texts.save(
            self.store,
            dict(actions=dict(text="{有效期}内引用回复{选项} 或发 {指令}", rev=0)),
        )
        for mid in range(4):
            self.router.flags.clear()
            key = await self.flag(mid=30 + mid)
            text = plain(self.sends()[-1])
            self.assertNotIn("引用", text)
            self.assertIn("@机器人 违规 " + key, text)
            self.assertIsNone(
                self.router.quoted(
                    BOT, GROUP, ADMIN, [("reply", "0"), ("text", "正常")]
                )
            )
            self.assertIn("正常", await self.handle(key, "正常"))
        self.assertFalse(self.actions("delete_msg"))
        self.assertEqual(len(self.sends()), 4)

    async def test_quote_instructions_follow_each_chat_and_ignore_collisions(self):
        self.configure(review_mode="current", review_users=[str(OWNER)])
        old = self.call

        async def send(action, **kw):
            result = await old(action, **kw)
            if action == "send_private_msg":
                return {}
            if action == "send_group_msg":
                return {"data": {"message_id": "-808"}}
            return result

        self.call = send
        first = await self.flag()
        parts = [("reply", "-808"), ("text", "正常")]
        self.assertEqual(self.router.quoted(BOT, GROUP, ADMIN, parts), ["正常", first])
        self.router.flags.clear()
        second = await self.flag(mid=23)
        self.assertIn("引用", plain(self.actions("send_group_msg")[-1]["message"]))
        self.assertNotIn("引用", plain(self.actions("send_private_msg")[-1]["message"]))
        self.assertIsNone(self.router.quoted(BOT, GROUP, ADMIN, parts))
        self.router.flags.clear()
        await self.flag(mid=24)
        self.assertNotIn("引用", plain(self.actions("send_group_msg")[-1]["message"]))
        self.reload()
        self.assertIn("正常", await self.handle(second, "正常", OWNER, 0))

    async def test_restored_reminder_preserves_expiry_and_binds_own_reply(self):
        self.configure(review_reminder=3)
        key = await self.flag()
        end = self.task(key)[1]
        self.reload()
        self.panel.directory.calls[SCOPE] = self.call
        monitor = Monitor(self)
        with patch("time.time", return_value=end - 150):
            args = monitor.journal.due(end - 150)[0]
            await monitor.remind(*args)
            await monitor.remind(*args)
            self.assertEqual(len(self.sends()), 2)
            self.assertIn("@机器人 违规 " + key, plain(self.sends()[-1]))
            self.assertEqual(
                self.sends()[-1][0], dict(type="reply", data=dict(id="22"))
            )
            self.assertNotIn("引用", plain(self.sends()[-1]))
            self.assertEqual(
                self.router.quoted(
                    BOT, GROUP, ADMIN, [("reply", "-890"), ("text", "正常")]
                ),
                ["正常", key],
            )
            self.assertEqual(self.task(key)[1], end)
            with self.store.db() as db:
                self.assertEqual(
                    db.execute(
                        "SELECT expires FROM review_quotes WHERE mid='-890'"
                    ).fetchone()[0],
                    end,
                )
            self.assertIn("正常", await self.handle(key, "正常"))
            self.assertFalse(
                monitor.pending(BOT, GROUP, key, "message", self.store.config(SCOPE))
            )

    async def test_changed_grant_scopes_checked_after_reload(self):
        self.config["semantic_groups"] = [SCOPE]
        key = await self.flag(behavior=False)
        self.reload()
        self.config["semantic_groups"] = []
        self.assertIn("授权已撤销", await self.handle(key))
        self.assertFalse(self.actions("delete_msg"))
        self.configure(review_mode="custom", review_group=str(REVIEW_GROUP))
        self.assertIn("接收位置", await self.handle(key))
        self.assertIsNone(await self.handle(key, group=REVIEW_GROUP))

    async def test_unbound_reply_never_selects_another_waiting_task(self):
        original = self.call

        async def drop_id(action, **kw):
            result = await original(action, **kw)
            return {} if action == "send_group_msg" else result

        self.call = drop_id
        key = await self.flag()
        parts = [("reply", "-9999"), ("at", str(BOT)), ("text", "违规")]
        args = self.router.quoted(BOT, GROUP, ADMIN, parts)
        self.assertIn(
            "原通知", await self.router.handle(self.call, BOT, GROUP, ADMIN, args, 123)
        )
        self.assertFalse(self.actions("delete_msg"))
        self.assertEqual(self.task(key)[0], "waiting")
        self.assertIsNone(self.router.quoted(BOT, REVIEW_GROUP, ADMIN, parts))
        self.assertIsNone(self.router.quoted(BOT, GROUP, ADMIN, [parts[0], parts[2]]))
        self.reload()
        self.assertIn("已撤回", await self.handle(key))
        self.assertEqual(len(self.actions("delete_msg")), 1)

    async def test_conflicting_quoted_and_explicit_tickets_are_rejected(self):
        key = await self.flag()
        await self.join()
        join = next(iter(self.review.pending))
        parts = [("reply", "-889"), ("at", str(BOT)), ("text", "通过 " + join)]
        args = self.router.quoted(BOT, GROUP, ADMIN, parts)
        self.assertIn(
            "无法对应",
            await self.router.handle(self.call, BOT, GROUP, ADMIN, args, 321),
        )
        self.assertEqual([self.task(k)[0] for k in (key, join)], ["waiting", "waiting"])
        self.assertFalse(self.actions("set_group_add_request"))

    async def test_legacy_receipt_only_does_not_recreate_a_task(self):
        key = await self.flag()
        with self.store.db() as db:
            db.execute("DELETE FROM review_tasks WHERE ticket=?", (key,))
        self.reload()
        self.assertIn("旧版本", await self.handle(key))
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_ban"))

    async def test_lookup_failure_can_retry_once_after_restart_before_any_write(self):
        original = self.call

        async def fail_member(action, **kw):
            if action == "get_group_member_info" and kw["user_id"] == USER:
                raise TimeoutError
            return await original(action, **kw)

        key = await self.flag()
        end = self.task(key)[1]
        self.call = fail_member
        self.assertIn("重新回复", await self.handle(key))
        self.assertEqual(self.task(key)[:2], ("waiting", end))
        self.assertFalse(self.actions("delete_msg"))
        with self.store.db() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM violations").fetchone(), (0,)
            )
        self.call = original
        self.reload()
        self.assertIn("已撤回", await self.handle(key))
        self.assertIn("重复", await self.handle(key))
        self.assertEqual(len(self.actions("delete_msg")), 1)
        with self.store.db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT reason,result FROM violations ORDER BY rowid"
                ).fetchall(),
                [("human", "success"), ("recall", "recall_success")],
            )

    async def test_appeal_refusal_and_success_include_actor_and_target(self):
        self.activities = Activities(self.store, self.manager, self.config)
        await self.activities.handle(
            self.call, BOT, GROUP, USER, False, ["申诉", "仅供申诉核对"], 47
        )
        with self.store.db() as db:
            key = db.execute("SELECT id FROM appeals").fetchone()[0]
        self.roles[USER] = "admin"
        self.assertIn("自己的申诉", await self.handle(key, "处理申诉", USER))
        self.reload()
        self.assertIn("已复核", await self.handle(key, "处理申诉"))
        self.assertIn("重复处理", await self.handle(key, "处理申诉", OWNER))
        rows = [r for r in self.audit() if r[2] in ("review_appeal", "appeal")]
        self.assertEqual(
            [(r[0], r[1], r[-1]) for r in rows],
            [
                (USER, USER, "blocked"),
                (ADMIN, USER, "success"),
                (OWNER, USER, "skipped"),
            ],
        )
        self.assertNotIn("仅供申诉核对", str(rows))
        self.assertNotIn(key, str(rows))

    async def test_no_persistent_key_limits_only_sensitive_tasks(self):
        self.context = None
        self.reload()
        self.assertFalse(self.router.queue.stable)
        await self.join(id="test-only-join-request")
        join = next(iter(self.review.pending))
        message = await self.flag(text="仅在审核通知展示")
        self.assertNotIn(b"test-only-join-request", self.task(join)[2])
        self.assertNotIn("仅在审核通知展示".encode(), self.task(message)[2])
        with patch.object(review_queue, "_PROCESS_KEY", secrets.token_bytes(32)):
            self.reload()
            self.assertIn("无法安全恢复", await self.handle(join, "通过"))
            self.assertIn("正常", await self.handle(message, "正常"))
        self.assertFalse(self.actions("set_group_add_request"))
        self.assertFalse(self.actions("delete_msg"))

    async def test_stable_install_does_not_accept_plaintext_replacement(self):
        key = await self.flag()
        with self.store.db() as db:
            db.execute("UPDATE review_tasks SET payload=? WHERE ticket=?", (b"{}", key))
        self.reload()
        self.assertEqual(self.task(key)[0], "unreadable")
        self.assertIn("无法安全恢复", await self.handle(key))
        self.assertFalse(self.actions("delete_msg"))

    async def test_expired_appeal_does_not_change_reviewer(self):
        self.activities = Activities(self.store, self.manager, self.config)
        await self.activities.handle(
            self.call, BOT, GROUP, USER, False, ["申诉", "超时测试"], 48
        )
        with self.store.db() as db:
            key = db.execute("SELECT id FROM appeals").fetchone()[0]
            db.execute("UPDATE appeals SET t=t-86400")
        self.assertIn("24 小时", await self.handle(key, "处理申诉"))
        with self.store.db() as db:
            self.assertIsNone(db.execute("SELECT reviewer FROM appeals").fetchone()[0])
        self.assertEqual(self.audit()[-1][-1], "expired")

    def test_legacy_upgrade_backs_up_committed_wal_once(self):
        path = self.store.path.with_name("legacy.db")
        with closing(sqlite3.connect(path)) as old:
            old.execute("PRAGMA journal_mode=WAL")
            old.execute(
                "CREATE TABLE settings(scope TEXT,rev INTEGER,data TEXT,PRIMARY KEY(scope,rev))"
            )
            old.execute(
                "INSERT INTO settings VALUES(?,?,?)", (SCOPE, 9, '{"stats":true}')
            )
            old.commit()
            flow.Community(path)
            upgraded = flow.Community(path)
            self.assertTrue(upgraded.config(SCOPE)["stats"])
        backups = list(path.parent.glob(path.name + ".bak-before-0.20.0-*"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as db:
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone(), ("ok",))
            self.assertEqual(
                db.execute("SELECT rev,data FROM settings").fetchone(),
                (9, '{"stats":true}'),
            )
            self.assertFalse(db.execute("PRAGMA table_info(review_tasks)").fetchall())

    def test_process_boundary(self):
        program = Path(__file__).with_name("review_process.py")
        env = dict(os.environ, QGM_REVIEW_SECRET=self.secret)
        for stage in ("create", "reply", "verify"):
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    str(program),
                    stage,
                    str(self.store.path.parent),
                ],
                env=env,
                capture_output=True,
                timeout=25,
            )
            self.assertEqual(result.returncode, 0, f"独立进程 {stage} 检查失败")
