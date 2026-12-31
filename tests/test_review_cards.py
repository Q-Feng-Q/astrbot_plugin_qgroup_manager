"""群消息复核卡片和文字模式。只在本机生成图片，不连接 QQ。"""

import base64
import io
import threading
from unittest.mock import patch

from astrbot_plugin_qgroup_manager import review_card, review_texts
from astrbot_plugin_qgroup_manager.community import Community
from astrbot_plugin_qgroup_manager.stats_image import BUNDLED
from PIL import Image
from test_review_flows import (
    ADMIN,
    BOT,
    GROUP,
    OWNER,
    REVIEW_GROUP,
    SCOPE,
    USER,
    ReviewFixture,
    plain,
)

DEFAULT = review_texts.SCENES["message"].text


def settings(response):
    return next(item for item in response["items"] if item["kind"] == "message")


def images(message):
    if isinstance(message, str):
        return []
    return [p["data"]["file"] for p in message if p["type"] == "image"]


def mentions(message):
    if isinstance(message, str):
        return []
    return [p["data"]["qq"] for p in message if p["type"] == "at"]


class ReviewCards(ReviewFixture):
    async def test_one_image_with_real_at_and_numbered_reply_only_in_origin(self):
        self.config["semantic_groups"] = [SCOPE]
        self.configure(
            recall=True,
            punish=True,
            seconds=60,
            debug_mode=True,
            review_mode="current",
            review_users=[str(ADMIN), str(OWNER), str(USER)],
        )
        with patch.object(review_card, "render", wraps=review_card.render) as draw:
            key = await self.flag(
                text="返利 13312345678 [CQ:at,qq=all] https://example.org/test",
                behavior=False,
            )
        draw.assert_called_once()
        summary, reason, consequences = draw.call_args.args
        self.assertIn("返利", summary)
        for phrase in ("数字已隐藏", "链接已隐藏"):
            self.assertIn(phrase, summary)
        for phrase in ("13312345678", "CQ:at", "example.org", key):
            self.assertNotIn(phrase, summary)
        self.assertIn("无法自主判断", reason)
        self.assertEqual(consequences[0], "尝试撤回原消息")
        self.assertIn("达到处罚条件", consequences[1])
        self.assertIn("60 秒", consequences[1])
        self.assertEqual(len(self.sends()), 3)
        self.assertEqual(
            {p["user_id"] for p in self.actions("send_private_msg")}, {ADMIN, OWNER}
        )
        group = self.actions("send_group_msg")[0]["message"]
        self.assertEqual(group[0], dict(type="reply", data=dict(id="22")))
        self.assertEqual(sum(p["type"] == "reply" for p in group), 1)
        self.assertTrue(group[1]["data"]["text"].startswith("【Q群管理工具】"))
        self.assertEqual(mentions(group), [str(USER)])
        self.assertIn("@机器人 违规 " + key, plain(group))
        self.assertEqual(len(images(group)), 1)
        payload = images(group)[0]
        self.assertTrue(payload.startswith("base64://"))
        with Image.open(io.BytesIO(base64.b64decode(payload[9:], validate=True))) as im:
            self.assertEqual(im.format, "PNG")
            self.assertEqual(im.width, 820)
            im.verify()
        for msg in self.sends():
            self.assertTrue(plain(msg).startswith("【Q群管理工具】"))
            for word in ("15 分钟", "「违规」", "「正常」", "「忽略」", key):
                self.assertIn(word, plain(msg))
            self.assertEqual(images(msg), [payload])
        for private in self.actions("send_private_msg"):
            msg = private["message"]
            self.assertNotIn("reply", [p["type"] for p in msg])
            self.assertFalse(mentions(msg))
            self.assertIn("来源群 " + str(GROUP), plain(msg))
            self.assertIn("小林", plain(msg))
            self.assertNotIn("@机器人", plain(msg))
        with self.store.db() as db:
            dump = "\n".join(db.iterdump())
            for s in ("base64://", "返利", "13312345678", "example.org"):
                self.assertNotIn(s, dump)
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_ban"))

    async def test_other_group_keeps_source_identity_and_quote_binding(self):
        self.configure(review_group=str(REVIEW_GROUP), recall=True)
        key = await self.flag()
        self.assertEqual(len(self.sends()), 1)
        msg = self.sends()[0]
        self.assertEqual(len(images(msg)), 1)
        self.assertFalse(mentions(msg))
        self.assertNotIn("reply", [p["type"] for p in msg])
        self.assertIn("来源群 " + str(GROUP), plain(msg))
        self.assertIn("小林", plain(msg))
        parts = [("reply", "-889"), ("text", "正常")]
        self.assertIsNone(self.router.quoted(BOT, GROUP, ADMIN, parts))
        self.assertEqual(
            self.router.quoted(BOT, REVIEW_GROUP, ADMIN, parts), ["正常", key]
        )
        self.assertIn("保留原消息", await self.handle(key, "正常", group=REVIEW_GROUP))
        self.assertFalse(self.actions("delete_msg"))

    async def test_actual_rule_explanation_and_unsupported_actions(self):
        self.config["max_seconds"] = 30
        self.configure(recall=False, punish=True, seconds=60)
        with patch.object(review_card, "render", wraps=review_card.render) as draw:
            await self.flag(text="活动咨询")
        _, why, steps = draw.call_args.args
        self.assertIn("固定规则第 1 条", why)
        self.assertIn("未开启撤回", steps[0])
        self.assertIn("超过上限", steps[1])
        self.assertIn("不执行禁言", steps[1])
        self.assertEqual(len(images(self.sends()[0])), 1)

    async def test_missing_font_uses_saved_text_and_never_posts_twice(self):
        review_texts.save(
            self.store,
            dict(
                message=dict(rev=0, text="备用 {提及} {消息摘要} {原因}", layout="card")
            ),
        )
        with patch.object(review_card, "font_family", side_effect=OSError):
            key = await self.flag(text="测试一下")
        self.assertEqual(len(self.sends()), 1)
        msg = self.sends()[0]
        self.assertFalse(images(msg))
        self.assertEqual(msg[0], dict(type="reply", data=dict(id="22")))
        self.assertEqual(mentions(msg), [str(USER)])
        for word in ("备用", "测试一下", "固定规则", key):
            self.assertIn(word, plain(msg))
        self.assertIn("保留原消息", await self.handle(key, "忽略"))

    async def test_failed_delivery_is_not_repeated_or_bound(self):
        self.fail_actions.add("send_group_msg")
        await self.flag()
        self.assertEqual(len(self.sends()), 1)
        self.assertEqual(len(images(self.sends()[0])), 1)
        with self.store.db() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM review_quotes").fetchone()[0], 0
            )
            self.assertEqual(db.execute("SELECT COUNT(*) FROM routes").fetchone()[0], 0)

    async def test_render_off_event_loop_and_recheck_stop_before_delivery(self):
        origin = threading.get_ident()
        workers = []

        def stop(*args):
            workers.append(threading.get_ident())
            self.config["emergency_stop"] = True
            return b"test"

        with patch.object(review_card, "render", side_effect=stop):
            await self.flag()
        self.assertEqual(len(workers), 1)
        self.assertNotEqual(workers[0], origin)
        self.assertFalse(self.sends())

    async def test_busy_renderer_keeps_original_text_and_does_not_wait(self):
        async with self.router._card_slots, self.router._card_slots:
            with patch.object(review_card, "render") as draw:
                key = await self.flag(text="测试触发")
        draw.assert_not_called()
        msg = self.sends()[0]
        self.assertFalse(images(msg))
        self.assertIn("测试触发", plain(msg))
        self.assertIn(key, plain(msg))

    async def test_font_subset_long_text_and_missing_glyph(self):
        values = review_texts.SAMPLES["message"]
        with patch.object(
            review_card, "font_family", return_value=(str(BUNDLED), str(BUNDLED), 0)
        ):
            small = review_card.picture(values)
            long = review_card.picture({**values, "消息摘要": "交流规则" * 30})
            self.assertIsNone(review_card.picture({**values, "消息摘要": "返利🧩"}))
        heights = []
        for encoded in (small, long):
            self.assertTrue(encoded)
            with Image.open(io.BytesIO(base64.b64decode(encoded))) as im:
                heights.append(im.height)
                self.assertEqual(im.width, 820)
                self.assertLessEqual(im.height, 1400)
                self.assertLess(len(encoded), 1024 * 1024)
        self.assertLess(heights[0], heights[1])

    async def test_legacy_template_kept_until_explicit_switch_and_conflict(self):
        custom = "旧版 {提及} {消息摘要}"
        with self.store.db() as db:
            db.execute(
                "INSERT INTO review_templates VALUES(?,?,?)", ("message", 1, custom)
            )
        active = review_texts.active(self.store)
        self.assertEqual(review_texts.message_layout(active), "text")
        with patch.object(review_card, "render") as draw:
            await self.flag(text="交流规则")
        draw.assert_not_called()
        self.assertIn("旧版", plain(self.sends()[0]))
        changes = dict(message=dict(rev=1, text=custom, layout="card"))
        item = settings(review_texts.save(self.store, changes))
        self.assertEqual(
            (item["rev"], item["layout"], item["text"]), (2, "card", custom)
        )
        conflict = review_texts.save(self.store, changes)
        self.assertEqual(conflict["code"], "conflict")
        self.assertEqual(settings(conflict["latest"])["layout"], "card")
        restored = review_texts.active(Community(self.store.path))
        self.assertEqual(review_texts.message_layout(restored), "card")
        self.assertEqual(restored["message"], custom)
        self.router.flags.clear()
        await self.flag(mid=26)
        self.assertEqual(len(images(self.sends()[-1])), 1)
        # 旧面板保存了新文案时，不能无声忽略编辑。
        new = review_texts.save(
            self.store, dict(message=dict(rev=2, text="更新 {提及}"))
        )
        self.assertEqual(settings(new)["layout"], "text")

    async def test_layout_input_and_batch_atomicity(self):
        for change in (
            dict(message=dict(rev=0, text=DEFAULT, layout="bad")),
            dict(message=dict(rev=0, text=DEFAULT, layout=None)),
            dict(join=dict(rev=0, text="{QQ}", layout="text")),
            dict(message=dict(rev=0, text="{QQ}", layout="card")),
            dict(message=dict(rev=0, text=DEFAULT, layout="text", extra=True)),
        ):
            result = await self.panel.action(
                dict(
                    action="review_templates_save",
                    scope="*",
                    changes=dict(
                        response=dict(rev=0, text="新回复 {处理结果}"), **change
                    ),
                )
            )
            self.assertIn("error", result)
            self.assertEqual(review_texts.active(self.store), {})

    async def test_preview_matches_real_card_and_custom_actions_in_each_chat(self):
        sample = dict(
            scope="*",
            action="review_template_preview",
            kind="message",
            text=DEFAULT,
            actions="{有效期}内{回复方式}{选项}\n备用指令 {指令}",
        )
        for target in ("current", "custom", "private"):
            result = await self.panel.action(dict(sample, target=target, debug=True))
            p = result["parts"]
            self.assertEqual(
                sum(item["mention"] for item in p), int(target == "current")
            )
            self.assertEqual(
                [x["image"] for x in p if x.get("image")],
                [review_card.picture(review_texts.SAMPLES["message"])],
            )
            msg = "".join(x["text"] for x in p)
            self.assertTrue(msg.startswith("【Q群管理工具】"))
            self.assertIn("备用指令", msg)
            self.assertIn("可引用回复", msg)
            self.assertEqual("@机器人" in msg, target != "private")
        with patch.object(review_texts, "_sample_picture", return_value=None):
            result = await self.panel.action(dict(sample, numbered=True))
            self.assertTrue(result["fallback"])
            self.assertFalse(any(p.get("image") for p in result["parts"]))
            msg = "".join(p["text"] for p in result["parts"])
            self.assertIn("返利", msg)
            self.assertNotIn("引用", msg)
        self.assertFalse(self.calls)
