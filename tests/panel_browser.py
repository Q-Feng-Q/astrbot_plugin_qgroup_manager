"""本地页面冒烟测试。使用空白浏览器上下文和模拟的 AstrBot 桥。"""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root.parent))
import asyncio

from astrbot_plugin_qgroup_manager.community import Community
from astrbot_plugin_qgroup_manager.fixed import TEMPLATES
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.review import Review


def exercise(folder):
    store = Community(folder / "community.db")
    manager = Manager(folder / "audit.db")

    class Config(dict):
        def save_config(self):
            self.saved = list(self["enabled_groups"])

    cfg = Config(enabled_groups=["10001:12345"])
    panel = Panel(
        SimpleNamespace(
            store=store, manager=manager, config=cfg, review=Review(store, manager, cfg)
        )
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("QGM_CHROME") or None, headless=True
        )
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        page.set_default_timeout(4000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.expose_function("getData", panel.state)

        def capture(label):
            if destination := os.getenv("QGM_SCREENSHOTS"):
                page.screenshot(
                    path=Path(destination) / f"{label}.png", animations="disabled"
                )

        def act(payload):
            return asyncio.run(panel.action(payload))

        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(1) as workers:
            page.expose_function(
                "postData", lambda body: workers.submit(act, body).result()
            )
            page.add_init_script(
                "window.AstrBotPluginView={apiGet:()=>getData(),apiPost:(r,p)=>postData(p)}"
            )

            def serve(route):
                filename = route.request.url.rsplit("/", 1)[-1]
                if filename in ("index.html", "style.css", "app.js", "logo.png"):
                    route.fulfill(path=str(root / "views" / "manager" / filename))
                else:
                    route.abort()

            page.route("**/*", serve)
            cfg["enabled_groups"] = []
            page.goto("https://local.test/index.html")
            page.get_by_text("开始管理第一个群").wait_for()
            capture("start")
            page.get_by_role("button", name="群内通知", exact=True).click()
            page.get_by_text("请选择管理群", exact=True).wait_for()
            assert not page.locator("textarea[name=welcome]").count()
            page.get_by_role("button", name="工作台", exact=True).click()
            for width in (320, 385, 768, 900):
                page.set_viewport_size({"width": width, "height": 800})
                assert page.evaluate("document.body.scrollWidth<=innerWidth")
            page.get_by_role("button", name="查看规则模板").click()
            page.get_by_role("button", name="引用到默认模板").wait_for()
            assert (
                page.get_by_label("公开群规", exact=True).get_attribute("readonly")
                is not None
            )
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="引用到默认模板").click()
            page.locator(".pack-result").wait_for()
            assert store.current("*") == (0, {})
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#discard").click()
            cfg["enabled_groups"] = ["10001:12345", "wrong", "10001:12345"]
            page.reload()
            page.get_by_text("管理范围配置无效").wait_for()
            assert page.locator(".roster-row").count() == 1
            cfg["enabled_groups"] = ["10001:12345", "10002:12345"]
            page.locator("#refresh").click()
            page.get_by_text("账号冲突", exact=True).first.wait_for()
            page.get_by_role("button", name="配置检查").click()
            page.get_by_text("同一群配置了多个主账号", exact=False).wait_for()
            page.get_by_label("选择检查的群").select_option("10002:12345")
            page.keyboard.press("Escape")
            cfg["enabled_groups"] = ["10001:12345"]
            page.set_viewport_size({"width": 1200, "height": 900})
            page.reload()
            page.get_by_role("heading", name="群管概览").wait_for()
            assert page.locator(".stat").count() == 4
            assert page.locator(".brand img").evaluate("el=>el.naturalWidth>0")
            page.locator("#groups button").last.click()
            page.get_by_role("button", name="行为检测", exact=True).click()
            page.locator("[name=fuse_limit]").fill("4")
            page.locator("#save").click()
            page.locator(".field-error").wait_for()
            page.locator("[name=fuse_limit]").fill("3")
            page.get_by_role("button", name="消息风控", exact=True).click()
            page.locator("textarea[name=words]").fill("spam")
            page.locator("#save").click()
            page.get_by_text("保存成功").wait_for()
            assert store.config("10001:12345")["words"] == ["spam"]
            for section in (
                "内容审核",
                "行为检测",
                "操作授权",
                "默认处理策略",
                "消息风控",
            ):
                page.get_by_role("button", name=section, exact=True).click()
                if section == "内容审核":
                    for scene in ("群名片", "头衔", "申诉", "好友申请", "入群申请"):
                        page.get_by_role("button", name=scene, exact=True).click()
                    assert page.locator("[name=join_default]").input_value() == "ignore"
            page.get_by_role("button", name="规则试跑").click()
            page.locator("#text").fill("spam")
            page.locator("#run").click()
            page.get_by_text("命中违禁词", exact=False).wait_for()
            assert page.get_by_role("button", name="待审批").count() == 0
            for name in ("操作审计", "群设置", "审核通知"):
                page.get_by_role("button", name=name).click()
            page.locator("input[name=review_group]").fill("87654")
            page.locator("textarea[name=review_users]").fill("123456\n123457")
            page.locator("#save").click()
            page.wait_for_function(
                "document.getElementById('save').disabled && !document.getElementById('settings').inert"
            )
            assert store.config("10001:12345")["review_users"] == ["123456", "123457"]
            page.get_by_role("button", name="固定规则", exact=True).click()
            page.get_by_role("button", name="新增规则").click()
            assert page.locator(".tile").count() == len(TEMPLATES)
            page.get_by_role("button", name="外部网址").click()
            page.get_by_role("button", name="添加规则", exact=True).click()
            page.get_by_role("button", name="查看未保存修改").click()
            page.get_by_role("button", name="继续编辑").click()
            page.get_by_role("searchbox", name="搜索固定规则").fill("不存在")
            assert page.get_by_text("没有符合条件的规则").is_visible()
            page.get_by_role("button", name="清除筛选").click()
            page.get_by_role("button", name="单条试跑").click()
            page.get_by_role("button", name="检查匹配").click()
            page.get_by_text("已匹配 · 人工复核").wait_for()
            assert not page.get_by_role("switch", name="启用第 1 条").is_checked()
            page.get_by_role("switch", name="启用第 1 条").check()
            page.get_by_role("button", name="试跑当前列表").click()
            page.get_by_text("第 1 条 · 外部网址 · 人工复核").wait_for()
            page.locator("#back").click()
            assert page.get_by_role("switch", name="启用第 1 条").is_checked()
            page.locator("#save").click()
            page.wait_for_function(
                "document.getElementById('save').disabled && !document.getElementById('settings').inert"
            )
            assert store.config("10001:12345")["fixed_rules"][0]["enabled"]
            page.set_viewport_size({"width": 385, "height": 812})
            assert page.evaluate("document.body.scrollWidth<=innerWidth")
            for btn in page.locator("#tabs button").all():
                assert btn.evaluate("b=>b.scrollWidth <= b.clientWidth+1")
            page.get_by_role("button", name="工作台", exact=True).click()
            assert page.locator("#home").is_visible()
            page.get_by_role("button", name="配置检查").click()
            page.get_by_text("群消息 LLM", exact=True).wait_for()
            assert page.get_by_text("已配置", exact=True).count() == 1
            for width in (320, 360, 385, 768, 960, 1140, 1440):
                page.set_viewport_size({"width": width, "height": 830})
                assert page.evaluate("document.body.scrollWidth<=innerWidth")
                assert page.locator("#editor").evaluate(
                    "el=>el.scrollWidth<=el.clientWidth+1"
                )
                if width in (385, 1440):
                    capture(f"checks-{width}")
            page.get_by_role("button", name="完成", exact=True).click()
            page.locator("html").evaluate("el=>el.dataset.theme='dark'")
            page.wait_for_function(
                "getComputedStyle(document.querySelector('.stat')).backgroundColor === 'rgb(21, 35, 55)'"
            )
            capture("dark-home")
            page.get_by_role("button", name="群设置", exact=True).click()
            page.get_by_role("button", name="固定规则", exact=True).click()
            page.get_by_role("button", name="新增规则").click()
            capture("dark-rules")
            page.keyboard.press("Escape")
            page.locator("html").evaluate("el=>el.dataset.theme='light'")

            # 同群多机器人、无预填群号、角色失败与旧群恢复。
            async def call(action, self_id, **kw):
                if action == "get_login_info":
                    return dict(
                        user_id=self_id, nickname="小舟" if self_id == 10001 else "晚风"
                    )
                if action == "get_group_list":
                    return [
                        dict(group_id=12345, group_name="方舟交流一群"),
                        dict(group_id=12346, group_name="新手互助群"),
                        dict(group_id=12347, group_name="活动通知群"),
                        dict(group_id=12348, group_name="开发与测试群"),
                        dict(group_id=12349, group_name="游戏交流群"),
                    ]
                assert action == "get_group_member_info" and kw["user_id"] == self_id
                if kw["group_id"] == 12348:
                    raise TimeoutError
                return dict(
                    kw,
                    role="member"
                    if self_id == 10002
                    else "owner"
                    if kw["group_id"] == 12346
                    else "admin",
                )

            client = SimpleNamespace(
                api=SimpleNamespace(call_action=call),
                _wsr_api_clients={"10001": None, "10002": None},
            )
            adapter = SimpleNamespace(
                metadata=SimpleNamespace(name="aiocqhttp"), bot=client
            )
            panel.plugin.context = SimpleNamespace(
                platform_manager=SimpleNamespace(platform_insts=[adapter])
            )
            panel.directory._last = None
            cfg["enabled_groups"] = []
            page.goto("https://local.test/index.html#directory")
            page.reload()
            listing = page.locator("#discovered")
            listing.get_by_text("管理员", exact=True).first.wait_for()
            assert not cfg["enabled_groups"]
            assert listing.locator(".directory-row").count() == 8
            assert (
                listing.get_by_text("身份待核实")
                .first.locator("../..")
                .get_by_role("button", name="开启管理")
                .is_disabled()
            )
            page.get_by_role("button", name="下一页").click()
            assert listing.locator(".directory-row").count() == 2
            page.locator("#account").select_option("10002")
            page.locator("#groupQuery").fill("方舟")
            listing.get_by_role("button", name="开启管理").click()
            page.get_by_text("机器人是普通成员", exact=False).wait_for()
            page.get_by_role("button", name="取消", exact=True).click()
            page.locator("#account").select_option("10001")
            listing.get_by_role("button", name="开启管理").click()
            page.get_by_role("button", name="确认开启管理").click()
            listing.get_by_role("button", name="关闭管理").wait_for()
            assert cfg.saved == ["10001:12345"]
            page.locator("#groupQuery").fill("")
            page.locator("#account").select_option("all")
            listing.get_by_text("由 10001 管理").wait_for()
            page.locator("#groupQuery").blur()
            page.locator("#status").wait_for(state="hidden", timeout=6000)
            for width in (320, 385, 650, 768, 960, 1041, 1440):
                page.set_viewport_size({"width": width, "height": 880})
                assert page.evaluate("document.body.scrollWidth<=innerWidth")
                assert listing.evaluate("el=>el.scrollWidth<=el.clientWidth+1"), width
                if width in (385, 1440):
                    capture(f"directory-{width}")
            page.locator("html").evaluate("el=>el.dataset.theme='dark'")
            capture("directory-dark")
            page.locator("#managed").select_option("on")
            listing.get_by_role("button", name="设置", exact=True).click()
            page.get_by_role("button", name="审核通知", exact=True).click()
            choices = page.get_by_label("选择独立审核群")
            assert choices.locator('option[value="12345"]').count() == 0
            assert choices.locator("option").count() == 5
            choices.select_option("12346")
            assert page.locator("#field-review_group").input_value() == "12346"
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#discard").click()
            page.get_by_role("button", name="群内通知", exact=True).click()
            welcome = page.get_by_role("switch", name="开启入群欢迎")
            assert not welcome.is_checked()
            welcome.check()
            page.locator("textarea[name=welcome]").fill("欢迎 ")
            page.get_by_role("button", name="{提及}", exact=True).click()
            assert page.locator(".notice-bubble").inner_text() == "欢迎 @小明"
            page.get_by_role("button", name="违规警告", exact=True).click()
            page.get_by_role("switch", name="开启违规警告").check()
            assert "连续刷屏" in page.locator(".notice-bubble").inner_text()
            page.get_by_role("switch", name="入群审核结果回执").check()
            page.locator("#field-notice_cooldown").fill("4")
            page.locator("#save").click()
            page.locator("#field-notice_cooldown[aria-invalid=true]").wait_for()
            page.locator("#field-notice_cooldown").fill("20")
            page.locator("#save").click()
            page.wait_for_function(
                "document.getElementById('save').disabled && !document.getElementById('settings').inert"
            )
            saved = store.config("10001:12345")
            assert saved["welcome"] == "欢迎 {提及}" and saved["welcome_enabled"]
            assert saved["notice_cooldown"] == 20 and saved["warning_notice"]
            assert saved["join_result_notice"] and not saved["penalty_notice"]
            assert not store.config("*")["welcome"]
            page.locator("#status").wait_for(state="hidden", timeout=6000)
            capture("notices-dark")
            page.locator("html").evaluate("el=>el.dataset.theme='light'")
            for width in (320, 385, 650, 768, 960, 1041, 1440):
                page.set_viewport_size({"width": width, "height": 970})
                assert page.evaluate("document.body.scrollWidth<=innerWidth"), width
                assert page.locator(".notice-layout").evaluate(
                    "el=>el.scrollWidth<=el.clientWidth+1"
                ), width
                if width in (385, 1440):
                    capture(f"notices-{width}")
            page.get_by_role("button", name="入群欢迎", exact=True).click()
            welcome.uncheck()
            assert page.locator("textarea[name=welcome]").input_value() == "欢迎 {提及}"
            page.locator(".notice-tools").get_by_text("重置并关闭").click()
            assert not welcome.is_checked()
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#discard").click()
            assert welcome.is_checked()
            cfg["enabled_groups"] = ["10001:12345", "10001:12346"]
            page.locator("#refresh").click()
            page.locator('#scope option[value="10001:12346"]').wait_for(
                state="attached"
            )
            assert not page.locator('#scope option[value="*"]').count()
            page.locator("#scope").select_option("10001:12346")
            assert not welcome.is_checked()
            assert not page.get_by_role("switch", name="入群审核结果回执").is_checked()
            assert page.locator("#field-notice_cooldown").input_value() == "30"
            welcome.check()
            page.locator("textarea[name=welcome]").fill("这是二群，欢迎 {昵称}")
            page.once("dialog", lambda dialog: dialog.dismiss())
            page.locator("#scope").select_option("10001:12345")
            assert page.locator("#scope").input_value() == "10001:12346"
            page.get_by_role("button", name="保存本群设置").click()
            page.wait_for_function(
                "document.getElementById('save').disabled && !document.getElementById('settings').inert"
            )
            assert store.config("10001:12346")["welcome"] == "这是二群，欢迎 {昵称}"
            page.locator("#scope").select_option("10001:12345")
            assert page.locator("textarea[name=welcome]").input_value() == "欢迎 {提及}"
            assert store.config("10001:12345") == saved
            cfg["enabled_groups"] = ["10001:12345"]
            page.locator("#refresh").click()
            page.locator('#scope option[value="10001:12346"]').wait_for(
                state="detached"
            )
            page.get_by_role("button", name="群聊管理", exact=True).click()
            listing.get_by_role("button", name="通知", exact=True).click()
            assert page.locator("#scope").input_value() == "10001:12345"
            page.get_by_role("button", name="群聊管理", exact=True).click()
            listing.get_by_role("button", name="关闭管理").click()
            page.get_by_role("button", name="确认关闭管理").click()
            listing.get_by_role("button", name="开启管理").first.wait_for()
            assert cfg.saved == []
            assert store.config("10001:12345")["fixed_rules"][0]["enabled"]
            cfg["enabled_groups"] = ["10001:12345", "10001:23456"]
            page.reload()
            page.locator("#groups button").last.click()
            page.get_by_role("button", name="规则模板", exact=True).click()
            assert page.locator("#scope").input_value() == "10001:23456"
            quote = page.get_by_role("button", name="引用到本群", exact=True)
            assert not page.get_by_label("引用入群 LLM 拒绝规则").is_checked()
            assert page.get_by_label("引用群消息防护").is_checked()
            assert "友善交流" in page.get_by_label("公开群规", exact=True).input_value()
            page.locator(".pack-part details").first.locator("summary").click()
            page.get_by_text("群消息 · 招募刷单返佣", exact=True).wait_for()
            for width in (320, 385, 660, 768, 900, 960, 1041, 1440):
                page.set_viewport_size({"width": width, "height": 980})
                assert page.evaluate("document.body.scrollWidth<=innerWidth"), width
                assert page.locator(".rule-pack").evaluate(
                    "el=>el.scrollWidth<=el.clientWidth+1"
                ), width
                if width in (385, 1440):
                    capture(f"templates-{width}")
            page.locator("html").evaluate("el=>el.dataset.theme='dark'")
            capture("templates-dark")
            page.locator(".pack-part details").first.locator("summary").click()
            await_text = page.locator(".pack-result")
            await_text.wait_for(state="hidden")
            quote.click()
            await_text.wait_for()
            assert store.current("10001:23456") == (0, {})
            page.get_by_role("button", name="刷单招募").click()
            page.get_by_text("第 1 条 · 招募刷单返佣 · 拒绝", exact=True).wait_for()
            assert not page.locator("#useModel").is_checked()
            page.locator("#back").click()
            quote.click()
            page.get_by_text(
                "已保留现有配置，没有需要补充的项。", exact=True
            ).wait_for()
            page.get_by_role("button", name="插入欢迎语").click()
            assert not page.get_by_role("switch", name="开启入群欢迎").is_checked()
            assert "友善交流" in page.locator(".notice-bubble").inner_text()
            assert (
                page.locator("textarea[name=welcome]").input_value().endswith("{群规}")
            )
            page.get_by_role("button", name="编辑群规", exact=True).click()
            page.get_by_label("公开群规", exact=True).fill("本群只讨论学习，禁止刷屏。")
            page.locator("#save").click()
            page.wait_for_function(
                "document.getElementById('save').disabled && !document.getElementById('settings').inert"
            )
            imported = store.config("10001:23456")
            assert imported["group_rules"] == "本群只讨论学习，禁止刷屏。"
            assert len(imported["fixed_rules"]) == 15
            assert len(imported["llm_rules"]) == 5 and not imported["join_llm_rules"]
            assert not imported["welcome_enabled"] and not imported["punish"]
            assert (
                imported["join_mode"] == "off"
                and imported["behavior_action"] == "observe"
            )
            assert store.config("10001:12345") == saved
            assert store.current("*") == (0, {})
            page.get_by_role("button", name="群内通知", exact=True).click()
            assert "本群只讨论学习" in page.locator(".notice-bubble").inner_text()
            page.locator("#scope").select_option("10001:12345")
            assert "本群只讨论学习" not in page.locator(".notice-bubble").inner_text()
            page.get_by_role("button", name="{群规}", exact=True).click()
            assert "友善交流" in page.locator(".notice-bubble").inner_text()
            assert store.config("10001:12345") == saved
            assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp))
    print("panel smoke passed")
