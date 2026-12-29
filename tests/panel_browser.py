"""本地浏览器直接连接 Panel 与临时 SQLite。默认无 QQ 协议端、无模型。"""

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
        page.on(
            "pageerror", lambda exc: (errors.append(str(exc)), print("页面错误", exc))
        )
        page.expose_function("getData", panel.state)

        def capture(label):
            if destination := os.getenv("QGM_SCREENSHOTS"):
                page.screenshot(
                    path=Path(destination) / f"{label}.png",
                    animations="disabled",
                    full_page=label.startswith("v013-"),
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

            def press(name, area=None):
                (area or page).get_by_role("button", name=name, exact=True).click()

            def group(n=0):
                page.locator("#groups button").nth(n).click()

            def tab(name):
                press(name, page.locator("#categories"))

            def save():
                page.locator("#save").click()
                page.locator("#save").wait_for(state="hidden")

            def sizes(label):
                for width in (
                    1440,
                    1100,
                    1041,
                    960,
                    851,
                    800,
                    768,
                    661,
                    540,
                    385,
                    360,
                    320,
                ):
                    page.set_viewport_size({"width": width, "height": 920})
                    assert page.evaluate("document.body.scrollWidth<=innerWidth"), (
                        label,
                        width,
                    )
                    assert page.evaluate("""() => Array.from(document.querySelectorAll(
                        '.config-card,.mini-rule,#categories,.segments,.option-row,.template-grid,.heading,#tabs'
                    )).every(el=>el.scrollWidth<=el.clientWidth+1)"""), (
                        label,
                        width,
                        page.evaluate("""() => Array.from(document.querySelectorAll(
                        '.config-card,.mini-rule,#categories,.segments,.option-row,.template-grid,.heading,#tabs'
                    )).filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>[el.className,el.id,el.scrollWidth,el.clientWidth])"""),
                    )
                    if width in (1440, 385):
                        capture(f"{label}-{width}")
                page.set_viewport_size({"width": 1440, "height": 920})

            assert page.locator("#tabs button").count() == 5
            assert page.get_by_text("配置备份与版本恢复").count() == 0
            press("通用模板库", page.locator("#tabs"))
            assert page.locator("#apply-template").is_disabled()
            sizes("catalog-empty")
            a, b = "10001:12345", "10002:23456"
            cfg["enabled_groups"] = [a, b]
            panel.group_names = {a: "方舟交流一群", b: "新手互助群"}
            page.reload()
            page.locator("#groups button").first.wait_for()
            group()
            assert page.locator("#title").inner_text() == "方舟交流一群"
            assert page.locator("#categories button").all_text_contents() == [
                "入群规则",
                "内容审核",
                "审核通知",
                "群管理",
            ]
            assert page.locator("#field-debug_mode").is_checked() is False
            assert page.locator("#field-welcome_enabled").is_checked() is False
            assert not page.locator("#field-words").count()
            sizes("join")
            tab("审核通知")
            assert (
                page.locator(".segments [aria-pressed=true]").inner_text() == "本群"
            ), (
                page.locator("#status").text_content(),
                page.locator(".segments").inner_text(),
                page.locator("#categories").inner_text(),
            )
            assert page.locator("#field-review_users").input_value() == ""
            assert page.locator("#field-review_group").is_hidden()
            sizes("routing")
            press("指定群")
            page.locator("#field-review_group").fill("34567")
            page.locator("#field-review_users").fill("90123\n90124")
            page.locator("#field-debug_mode").check()
            group(1)
            assert page.locator("#title").inner_text() == "新手互助群"
            assert (
                page.locator(".segments [aria-pressed=true]").inner_text() == "本群"
            ), (
                page.locator("#status").text_content(),
                page.locator(".segments").inner_text(),
                page.locator("#categories").inner_text(),
            )
            assert not page.locator("#field-debug_mode").is_checked()
            page.locator("#field-review_users").fill("90125")
            assert (
                page.locator(".destination-summary")
                .inner_text()
                .endswith("本群 + 1 个 QQ")
            )
            assert page.locator(".unsaved-dot").count() == 2
            save()
            assert store.current(a) == (0, {})
            assert store.config(b)["review_mode"] == "current"
            group()
            assert page.locator("#field-debug_mode").is_checked()
            assert page.locator("#field-review_group").input_value() == "34567"
            save()
            assert store.config(a)["debug_mode"]
            assert store.config(a)["review_users"] == ["90123", "90124"]
            tab("入群规则")
            press("规则优先")
            page.locator("#field-welcome_enabled").check()
            page.locator("#field-welcome").fill("欢迎 {提及}")
            press("＋群规", page.locator(".notice-block").first)
            assert "友善交流" in page.locator(".notice-example").first.inner_text()
            page.locator("#templateQuick").click()
            assert page.locator(".part-row input:checked").count() == 1
            assert not page.get_by_label("入群 LLM 规则", exact=True).is_checked()
            page.get_by_label("入群 LLM 规则", exact=True).check()
            page.locator("#apply-template").click()
            page.locator("#fixed-join .mini-rule").first.wait_for()
            assert page.locator("#fixed-join .mini-rule").count() == 5
            assert (
                page.locator("#field-join_llm_rules").input_value().startswith("拒绝")
            )
            sizes("join-rules")
            save()
            assert store.config(a)["join_mode"] == "rules"
            assert store.config(b)["welcome"] == ""
            tab("内容审核")
            assert page.locator("#field-warning_notice_enabled").count()
            assert not page.locator("#field-welcome_enabled").count()
            page.locator("#templateQuick").click()
            sizes("library")
            page.locator("#apply-template").click()
            page.locator("#fixed-message .mini-rule").first.wait_for()
            assert page.locator("#fixed-message .mini-rule").count() == 6
            first = page.locator("#fixed-message .mini-rule").first
            label = first.locator("b").inner_text()
            first.locator(".down").click()
            assert first.locator("b").inner_text() != label
            first.locator("input").uncheck()
            press("添加规则", page.locator("#fixed-message"))
            page.get_by_label("匹配文本").fill("额外关键字")
            press("添加规则", page.locator("#editor"))
            assert page.locator("#fixed-message .mini-rule").count() == 7
            page.evaluate("window.scrollTo(0,0)")
            sizes("content")
            page.locator("html").evaluate("el=>el.dataset.theme='dark'")
            capture("content-dark")
            page.locator("html").evaluate("el=>el.dataset.theme='light'")
            save()
            assert len(store.config(a)["fixed_rules"]) == 12
            assert not store.config(a)["fixed_rules"][5]["enabled"]
            assert store.config(b)["fixed_rules"] == []
            tab("群管理")
            assert "友善交流" in page.locator("#field-group_rules").input_value()
            sizes("manage")
            page.set_viewport_size({"width": 385, "height": 860})
            page.locator("#mobileGroups").select_option(b)
            assert page.locator("#field-group_rules").input_value() == ""
            tab("审核通知")
            press("不发群聊")
            page.locator("#field-review_users").fill("")
            save()
            assert store.config(b)["review_mode"] == "none"
            assert store.config(b)["review_users"] == []
            page.locator("#mobileGroups").select_option(a)
            assert page.locator("#field-review_group").input_value() == "34567"
            assert not errors, errors

            page.set_viewport_size({"width": 1440, "height": 920})
            group(1)
            tab("入群规则")
            page.locator("#fixed-join .empty-rules").click()
            page.locator("#fixed-join .mini-rule").first.wait_for()
            assert page.locator("#fixed-join .mini-rule").count() == 5
            assert page.locator("#field-join_llm_rules").input_value() == ""
            assert page.locator(".segments [aria-pressed=true]").inner_text() == "关闭"
            assert store.config(b)["fixed_rules"] == []
            tab("审核通知")
            press("指定群")
            page.locator("#save").click()
            page.locator("#field-review_group[aria-invalid=true]").wait_for()
            assert store.config(b)["review_mode"] == "none"
            press("本群")
            save()
            assert store.config(b)["review_mode"] == "current"
            assert len(store.config(b)["fixed_rules"]) == 5
            assert not store.config(b)["debug_mode"]
            assert store.config(b)["join_mode"] == "off"
            tab("内容审核")
            page.locator("#templateQuick").click()
            page.get_by_label("搜索模板名称或示例").fill("外部网址")
            page.locator(".preset-row button").click()
            press("添加规则", page.locator("#editor"))
            page.locator("#fixed-message .mini-rule").wait_for()
            assert (
                page.locator("#fixed-message .mini-rule b").inner_text() == "外部网址"
            )
            page.locator("#field-punish").check()
            page.locator("#field-seconds").fill("4001")
            tab("入群规则")
            page.locator("#save").click()
            page.locator("#field-seconds[aria-invalid=true]").wait_for()
            assert not store.config(b)["punish"]
            page.once("dialog", lambda d: d.accept())
            page.locator("#discard").click()
            assert not page.locator("#field-punish").is_checked()
            assert page.locator("#fixed-message .mini-rule").count() == 0
            group()
            press("通用模板库", page.locator("#tabs"))
            press("存为模板")
            page.get_by_label("模板名称", exact=True).fill("只复制规则")
            press("保存模板")
            page.locator("#editor").wait_for(state="hidden")
            assert (
                "只复制规则"
                in page.locator("#library-select option:checked").inner_text()
            )
            assert not page.get_by_label("入群固定规则", exact=True).is_checked()
            press("批量引用")
            page.locator(".batch-targets input").last.check()
            press("预览变更")
            page.locator(".batch-card").wait_for()
            assert store.config(b)["fixed_rules"] == store.config(a)["fixed_rules"][:5]
            press("确认保存")
            page.locator("#editor").wait_for(state="hidden")
            assert len(store.config(b)["fixed_rules"]) == 12
            assert not store.config(b)["debug_mode"]
            assert not store.config(b)["review_users"]
            assert not store.config(b)["welcome"]
            assert store.config(b)["review_mode"] == "current"
            assert store.config(a)["review_mode"] == "custom"
            assert "history" not in panel.state()["groups"][a]
            press("群聊统计", page.locator("#tabs"))
            press("前往发言统计设置")
            assert page.locator("#field-stats").is_visible()
            tab("内容审核")
            page.locator("#field-message_model").uncheck()
            assert page.locator("#field-llm_all").is_visible()
            page.locator("#field-message_model").check()
            assert not page.locator("#save").is_visible()
            page.locator("#trial").click()
            assert not page.locator("#useModel").is_checked()
            page.locator("#back").click()
            assert page.locator("#fixed-message").is_visible()
            if os.getenv("QGM_SCREENSHOTS"):
                page.set_viewport_size({"width": 1440, "height": 1240})
                tab("入群规则")
                capture("v013-join")
                tab("内容审核")
                capture("v013-content")
                group(1)
                tab("审核通知")
                page.set_viewport_size({"width": 1440, "height": 860})
                capture("v013-routing")
                press("通用模板库", page.locator("#tabs"))
                page.locator("#library-select").select_option("general")
                page.set_viewport_size({"width": 1440, "height": 950})
                capture("v013-library")
                page.set_viewport_size({"width": 385, "height": 880})
                assert page.locator("#mobileGroups").is_hidden()
                assert page.locator("#scope").is_visible()
                page.set_viewport_size({"width": 1440, "height": 920})
            assert not errors, errors

            if os.getenv("QGM_TEST_DISCOVERY"):
                # 同群多机器人、无预填群号、角色失败与旧群恢复。
                async def call(action, self_id, **kw):
                    if action == "get_login_info":
                        return dict(
                            user_id=self_id,
                            nickname="小舟" if self_id == 10001 else "晚风",
                        )
                    if action == "get_group_list":
                        return [
                            dict(group_id=12345, group_name="方舟交流一群"),
                            dict(group_id=12346, group_name="新手互助群"),
                            dict(group_id=12347, group_name="活动通知群"),
                            dict(group_id=12348, group_name="开发与测试群"),
                            dict(group_id=12349, group_name="游戏交流群"),
                        ]
                    assert (
                        action == "get_group_member_info" and kw["user_id"] == self_id
                    )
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
                    assert listing.evaluate("el=>el.scrollWidth<=el.clientWidth+1"), (
                        width
                    )
                    if width in (385, 1440):
                        capture(f"directory-{width}")
                page.locator("html").evaluate("el=>el.dataset.theme='dark'")
                capture("directory-dark")
                page.locator("#managed").select_option("on")
                listing.get_by_role("button", name="配置", exact=True).click()
                page.get_by_role("button", name="审核通知", exact=True).click()
                press("指定群")
                choices = page.get_by_label("选择审核群")
                assert choices.locator('option[value="12345"]').count() == 0
                assert choices.locator("option").count() == 5
                choices.select_option("12346")
                assert page.locator("#field-review_group").input_value() == "12346"
                page.once("dialog", lambda dialog: dialog.accept())
                page.locator("#discard").click()
                assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp))
    print("面板检查通过")
