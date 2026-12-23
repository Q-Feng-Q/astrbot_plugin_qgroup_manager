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
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.review import Review


def exercise(folder):
    store = Community(folder / "community.db")
    manager = Manager(folder / "audit.db")
    cfg = {"enabled_groups": ["10001:12345"]}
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
            for width in (320, 385, 768, 900):
                page.set_viewport_size({"width": width, "height": 800})
                assert page.evaluate("document.body.scrollWidth<=innerWidth")
            page.get_by_role("button", name="查看规则模板").click()
            page.get_by_role("button", name="新增规则").wait_for()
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
            assert page.locator(".tile").count() == 12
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
            assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp))
    print("panel smoke passed")
