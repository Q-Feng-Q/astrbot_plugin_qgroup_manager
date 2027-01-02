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
from astrbot_plugin_qgroup_manager.rule_templates import GENERAL


def exercise(folder):
    join_count = len(GENERAL["join"])
    message_count = len(GENERAL["message"])
    combined = join_count + message_count + 1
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
                    full_page=label.startswith("v015-")
                    and not page.locator("dialog[open]").count(),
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
                if filename in (
                    "index.html",
                    "style.css",
                    "stats.css",
                    "app.js",
                    "stats.js",
                    "drafts.js",
                    "runtime.js",
                    "health.js",
                    "runtime.css",
                    "admins.js",
                    "review-texts.js",
                    "review-texts.css",
                    "logo.png",
                ):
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
                        '.config-card,.mini-rule,#categories,.segments,.option-row,.catalog-grid,.heading,#tabs,dialog[open],.quote-body,.catalog-title,.pack-editor,.part-row,.model-access,.access-target,.access-body,.copy-main,.copy-edit,.copy-bubble,.copy-tools,.copy-scenes,.admin-search,.admin-row,.admin-tip'
                    )).every(el=>el.scrollWidth<=el.clientWidth+1)"""), (
                        label,
                        width,
                        page.evaluate("""() => Array.from(document.querySelectorAll(
                        '.config-card,.mini-rule,#categories,.segments,.option-row,.catalog-grid,.heading,#tabs,dialog[open],.quote-body,.catalog-title,.pack-editor,.part-row,.model-access,.access-target,.access-body,.copy-main,.copy-edit,.copy-bubble,.copy-tools,.copy-scenes,.admin-search,.admin-row,.admin-tip'
                    )).filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>[el.className,el.id,el.scrollWidth,el.clientWidth])"""),
                    )
                    if width in (1440, 385):
                        capture(f"{label}-{width}")
                page.set_viewport_size({"width": 1440, "height": 920})

            assert page.locator("#tabs button").count() == 6
            assert page.get_by_text("配置备份与版本恢复").count() == 0
            # 全局文案可在没有托管群的情况下设置，预览不会向外发消息。
            press("审核文案", page.locator("#tabs"))
            copy = page.locator("#reviewTexts")
            area = copy.locator("#reviewText")
            bubble = copy.locator("#copyBubble")
            bubble.filter(has_text="我无法自主判断").wait_for()
            assert page.locator("#scope").is_hidden()
            assert copy.locator(".copy-scenes button").count() == 13
            assert "32 级" in bubble.inner_text() and "山茶" in bubble.inner_text()
            assert "性别　女" in bubble.inner_text() and "{性别}" in area.input_value()
            sizes("copy-join")
            press("入群审核结果", copy)
            result_sample = copy.get_by_label("预览入群判定")
            bubble.filter(has_text="命中硬规则「通过回答」第 2 条").wait_for()
            for word in (
                "山茶",
                "10002345",
                "32 级",
                "性别　女",
                "朋友推荐",
                "已通过入群",
            ):
                assert word in bubble.inner_text()
            assert "{审核结论}" in area.input_value()
            assert "15 分钟" not in bubble.inner_text()
            sizes("copy-result")
            for value, text in (
                ("template", "「刷单返利」（固定规则第 3 条）"),
                ("assistant", "群助手判断通过。"),
                ("denied", "群助手判断拒绝。"),
                ("human", "人工复核"),
                ("default", "本群默认设置"),
            ):
                result_sample.select_option(value)
                bubble.filter(has_text=text).wait_for()
                assert "LLM" not in bubble.inner_text()
                assert copy.locator("#saveReviewTexts").is_disabled()
                if (destination := os.getenv("QGM_SCREENSHOTS")) and value in (
                    "template",
                    "assistant",
                ):
                    copy.locator(".copy-chat").screenshot(
                        path=Path(destination) / f"join-result-{value}.png"
                    )
            press("群消息复核", copy)
            assert not result_sample.count()
            copy.locator(".copy-mention").wait_for()
            image = bubble.locator(".copy-card")
            image.wait_for()
            assert image.evaluate("img=>img.naturalWidth===820&&img.naturalHeight>400")
            assert "返利" in image.get_attribute("alt")
            assert "备用文字" in copy.inner_text()
            assert "违规" in bubble.inner_text() and "正常" in bubble.inner_text()
            assert "批准" not in bubble.inner_text()
            sizes("copy-message")
            if destination := os.getenv("QGM_SCREENSHOTS"):
                copy.locator(".copy-chat").screenshot(
                    path=Path(destination) / "review-bubble.png"
                )
                copy.locator(".copy-main").screenshot(
                    path=Path(destination) / "review-layout.png"
                )
            press("简洁文字", copy)
            bubble.filter(has_text="返利").wait_for()
            assert not image.count() and "通知正文" in copy.inner_text()
            assert not copy.locator("#saveReviewTexts").is_disabled()
            capture("copy-text")
            press("彩色卡片", copy)
            image.wait_for()
            assert copy.locator("#saveReviewTexts").is_disabled()
            number_only = copy.get_by_label("仅支持编号")
            number_only.check()
            bubble.filter(has_text="请选择").wait_for()
            assert (
                "@机器人 违规" in bubble.inner_text()
                and "引用" not in bubble.inner_text()
            )
            capture("copy-numbered")
            number_only.uncheck()
            bubble.filter(has_text="可引用回复").wait_for()
            copy.get_by_label("预览接收位置").select_option("private")
            bubble.filter(has_text="来源群").wait_for()
            assert not copy.locator(".copy-mention").count()
            assert "@机器人" not in bubble.inner_text()
            copy.get_by_label("预览调试标记").check()
            bubble.filter(has_text="【Q群管理工具】").wait_for()
            capture("copy-private")
            page.evaluate("document.documentElement.setAttribute('data-theme','dark')")
            capture("copy-dark")
            page.evaluate("document.documentElement.removeAttribute('data-theme')")
            copy.get_by_label("预览调试标记").uncheck()
            copy.get_by_label("预览接收位置").select_option("current")
            press("入群申请", copy)
            base_text = area.input_value()
            area.fill("测试 {无效变量}")
            copy.locator(".copy-invalid", has_text="不支持").wait_for()
            assert copy.locator("#saveReviewTexts").is_disabled()
            area.fill("【群主请核对】\n{QQ} ")
            press("{昵称}", copy)
            press("{性别}", copy)
            bubble.filter(has_text="山茶女").wait_for()
            assert "山茶" in bubble.inner_text()
            assert page.locator("#tabs .has-changes").count() == 1
            press("群消息复核", copy)
            press("简洁文字", copy)
            bubble.filter(has_text="返利").wait_for()
            press("编辑通用回复提示", copy)
            area.fill("请在{有效期}内回复{选项}\n也可以发 {指令}")
            bubble.filter(has_text="也可以发").wait_for()
            assert not image.count()
            press("通用模板库", page.locator("#tabs"))
            press("审核文案", page.locator("#tabs"))
            bubble.filter(has_text="也可以发").wait_for()
            press("保存全局文案", copy)
            press("确认保存", page.locator("dialog[open]"))
            copy.locator(".copy-status", has_text="全局生效").wait_for()
            press("入群申请", copy)
            bubble.filter(has_text="请核对").wait_for()
            assert "也可以发" in bubble.inner_text()
            page.reload()
            page.locator("#tabs button").first.wait_for()
            press("审核文案", page.locator("#tabs"))
            bubble.filter(has_text="群主请核对").wait_for()
            press("恢复默认", copy)
            assert area.input_value() == base_text
            press("群消息复核", copy)
            bubble.filter(has_text="返利").wait_for()
            assert not image.count()
            press("恢复默认", copy)
            image.wait_for()
            press("通用回复提示", copy)
            press("恢复默认", copy)
            press("保存全局文案", copy)
            press("确认保存", page.locator("dialog[open]"))
            copy.locator(".copy-status", has_text="全局生效").wait_for()
            assert not copy.locator('.copy-scenes button[data-state="已修改"]').count()
            print("全局文案默认值、变量、分会话预览、草稿、保存及恢复检查通过")
            press("通用模板库", page.locator("#tabs"))
            assert page.locator("#scope").is_hidden()
            assert (
                page.locator("#apply-template,#library input[type=checkbox]").count()
                == 0
            )
            assert "批量引用" not in page.locator("#library").inner_text()
            assert "存为模板" not in page.locator("#library").inner_text()
            sizes("catalog-empty")
            press("新建模板")
            editor = page.locator("#editor")
            editor.get_by_label("模板名称").fill("学习交流群")
            editor.get_by_label("公开群规").fill("只讨论项目问题。")
            press("添加规则", editor)
            nested = page.locator("dialog:not(#editor)[open]")
            nested.get_by_label("匹配文本").fill("测试广告")
            press("添加规则", nested)
            assert editor.locator(".mini-rule b").inner_text() == "测试广告"
            sizes("pack-editor")
            press("保存模板", editor)
            editor.wait_for(state="hidden")
            assert "学习交流群" in page.locator(".catalog-title").inner_text()
            press("编辑", page.locator("#library"))
            assert editor.locator(".mini-rule b").inner_text() == "测试广告"
            editor.get_by_label("公开群规").fill("友善讨论学习问题。")
            press("保存模板", editor)
            editor.wait_for(state="hidden")
            assert "友善讨论学习问题" in page.locator(".catalog-detail").inner_text()
            press("复制为新模板")
            press("保存模板", editor)
            editor.wait_for(state="hidden")
            assert "学习交流群 副本" in page.locator(".catalog-title").inner_text()
            page.once("dialog", lambda d: d.accept())
            press("删除", page.locator("#library"))
            page.locator(".catalog-title", has_text="通用交流群").wait_for()
            assert len(panel.library.catalog()) == 3
            assert store.current("*") == (0, {})
            search = page.get_by_label("搜索名称、规则或示例")
            search.fill("防赌博与违法引流")
            assert "内置" in page.locator(".catalog-title").inner_text()
            assert "赌博邀约与引流" in page.locator(".catalog-detail").inner_text()
            assert page.locator(".catalog-title button").count() == 1
            page.locator("#status").wait_for(state="hidden", timeout=8000)
            sizes("risk-library")
            search.fill("开盒查档")
            page.locator('[data-key="regex:data_trade"]').click()
            assert "有偿查户籍" in page.locator(".sample-text").inner_text()
            page.locator(".preset-detail summary").click()
            assert page.locator(".preset-detail code").is_visible()
            search.fill("外部网址")
            assert page.locator(".catalog-detail code").is_visible()
            search.fill("入群欢迎")
            assert "提及" in page.locator(".sample-text").inner_text()
            search.fill("不存在的规则名称")
            assert "没有匹配" in page.locator(".catalog-detail").inner_text()
            search.fill("")
            a, b, c = "10001:12345", "10002:23456", "10003:39456"
            cfg["enabled_groups"] = [a, b, c]
            manager.record(
                10001,
                12345,
                10009,
                10003,
                "review_message",
                0,
                "human",
                "审核人是普通成员",
                "违规",
                "blocked",
                None,
            )
            manager.record(
                10001,
                12345,
                10002,
                10003,
                "review_message",
                0,
                "human",
                "禁言或撤回设置已修改",
                "违规",
                "stale",
                None,
            )
            manager.record(
                10001,
                12345,
                10002,
                10004,
                "review_join",
                0,
                "human",
                "机器人身份查询失败",
                "通过",
                "failed",
                None,
            )
            manager.record(
                10001,
                12345,
                0,
                71113,
                "join",
                0,
                "fixed",
                "QQ 通知同意入群，关闭待办",
                "ignore",
                "joined",
                None,
            )
            panel.group_names = {a: "方舟交流一群", b: "新手互助群", c: "活动通知群"}
            page.reload()
            page.locator("#groups button").first.wait_for()
            page.locator("#home .check-btn").click()
            assert editor.locator("#dialogTitle").inner_text() == "配置检查"
            assert "全局急停" in editor.locator(".check-list").inner_text()
            editor.locator(".check-body select").select_option(b)
            editor.locator(".health-box[aria-busy=false]").wait_for()
            assert editor.locator(".health-cell").count() == 4
            assert "未发现" in editor.locator(".health-grid").inner_text()
            cfg["semantic_groups"] = [b]
            press("重新检查", editor)
            editor.locator(".health-box[aria-busy=false]").wait_for()
            editor.locator(".check-list", has_text="已授权 模型判断").wait_for()
            cfg["semantic_groups"] = []
            press("重新检查", editor)
            editor.locator(".check-list", has_text="按需单独授予权限").wait_for()
            sizes("runtime-checks")
            press("设置本群授权", editor)
            assert "23456" in editor.locator(".runtime-target").inner_text()
            press("取消", editor)
            page.locator("#home .check-btn").click()
            press("设置群消息 LLM", editor)
            editor.locator("#runtime-provider").wait_for()
            press("取消", editor)
            page.locator("#home .check-btn").click()
            press("设置管理指令", editor)
            assert editor.locator("#runtime-stop").is_checked()
            press("取消", editor)
            for caption in ("内容审核", "规则试跑", "审核通知"):
                page.locator("#home .line").filter(has_text=caption).click()
                assert editor.locator(".managed-choices button").count() == 3
                assert caption in editor.locator("h2").inner_text()
                press("取消", editor)
            page.locator("#home .line").filter(has_text="内容审核").click()
            editor.get_by_role("searchbox").fill("23456")
            editor.locator(".managed-choices button").click()
            assert page.locator("#title").inner_text() == "新手互助群"
            assert page.locator("#fixed-message").is_visible()
            group()
            tab("入群规则")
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
            press("通用模板库", page.locator("#tabs"))
            assert page.locator("#scope").is_hidden()
            assert page.locator("#groupTools").is_hidden()
            assert page.locator("#library input[type=checkbox]").count() == 0
            press("新建模板")
            editor.get_by_label("模板名称").fill("不保存的模板")
            press("取消", editor)
            group(1)
            assert page.locator("#field-review_users").input_value() == "90125"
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
            assert page.locator(".part-row>input:checked").count() == 1
            assert page.locator("#library").is_hidden()
            assert "方舟交流一群" in page.locator(".quote-context").inner_text()
            assert "10001" in page.locator(".quote-context").inner_text()
            assert not editor.get_by_label("入群 LLM 规则", exact=True).is_checked()
            editor.get_by_label("入群 LLM 规则", exact=True).check()
            page.locator("#apply-template").click()
            page.locator("#fixed-join .mini-rule").first.wait_for()
            assert page.locator("#fixed-join .mini-rule").count() == join_count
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
            sizes("quote")
            capture("v015-quote")
            page.locator("#apply-template").click()
            page.locator("#fixed-message .mini-rule").first.wait_for()
            assert page.locator("#fixed-message .mini-rule").count() == message_count
            first = page.locator("#fixed-message .mini-rule").first
            label = first.locator("b").inner_text()
            first.locator(".down").click()
            assert first.locator("b").inner_text() != label
            first.locator("input").uncheck()
            press("添加规则", page.locator("#fixed-message"))
            page.get_by_label("匹配文本").fill("额外关键字")
            press("添加规则", page.locator("#editor"))
            assert (
                page.locator("#fixed-message .mini-rule").count() == message_count + 1
            )
            page.evaluate("window.scrollTo(0,0)")
            sizes("content")
            page.locator("html").evaluate("el=>el.dataset.theme='dark'")
            capture("content-dark")
            page.locator("html").evaluate("el=>el.dataset.theme='light'")
            save()
            assert len(store.config(a)["fixed_rules"]) == combined
            assert not store.config(a)["fixed_rules"][join_count]["enabled"]
            assert store.config(b)["fixed_rules"] == []

            async def group_members(action, **params):
                assert params["group_id"] == 12345
                people = [
                    dict(
                        user_id=71111,
                        card="小林",
                        nickname="林一",
                        group_id=12345,
                        role="member",
                    ),
                    dict(
                        user_id=71112,
                        card="林二",
                        nickname="小林",
                        group_id=12345,
                        role="member",
                    ),
                ]
                if action == "get_group_member_list":
                    return people
                assert action == "get_group_member_info"
                return next(p for p in people if p["user_id"] == params["user_id"])

            panel.directory.calls[a] = group_members
            panel.directory.platforms[a] = {"local"}
            tab("群管理")
            assert "友善交流" in page.locator("#field-group_rules").input_value()
            page.get_by_text("踢人未授权", exact=True).wait_for()
            press("高危指令授权")
            editor.locator(".risk-summary").wait_for()
            assert "0 / 5" in editor.inner_text() and "恢复踢人" in editor.inner_text()
            assert editor.get_by_role("button", name="保存本群授权").is_disabled()
            editor.locator("#runtime-risk_kick").check()
            capture("kick-permissions")
            page.set_viewport_size({"width": 385, "height": 815})
            assert editor.evaluate("d => d.scrollWidth<=d.clientWidth+1")
            capture("kick-mobile")
            page.set_viewport_size({"width": 1200, "height": 900})
            press("保存本群授权", editor)
            confirm_risk = page.locator("dialog[open]").last
            assert (
                "开启「踢人」" in confirm_risk.inner_text()
                and "AstrBot 管理员" in confirm_risk.inner_text()
                and "12345" in confirm_risk.inner_text()
            )
            press("确认保存", confirm_risk)
            editor.wait_for(state="hidden")
            assert cfg["risk_permissions"] == [f"{a}:kick"]
            page.get_by_text("踢人已授权", exact=True).wait_for()
            assert "友善交流" in page.locator("#field-group_rules").input_value()
            manager.kicks.reserve(10001, 12345, "test-batch", 5)
            manager.kicks.reserve(10001, 12345, "test-block", 1)
            press("高危指令授权")
            assert "踢人已暂停" in editor.locator(".risk-summary").inner_text()
            page.locator("html").evaluate("el=>el.dataset.theme='dark'")
            capture("kick-paused-dark")
            page.locator("html").evaluate("el=>el.dataset.theme='light'")
            assert editor.locator("#runtime-risk_kick").is_checked()
            assert not editor.locator("#runtime-risk_blacklist").is_checked()
            editor.locator("#runtime-risk_kick").uncheck()
            press("保存本群授权", editor)
            press("确认保存", page.locator("dialog[open]").last)
            editor.wait_for(state="hidden")
            assert cfg["risk_permissions"] == []
            page.get_by_text("踢人未授权", exact=True).wait_for()
            assert manager.kicks.resume(10001, 12345)
            box = page.locator("#pluginAdmins")
            box.locator("summary").click()
            assert "@机器人 添加机器人管理员 @群友" in box.inner_text()
            assert "@机器人 移除机器人管理员 @群友" in box.inner_text()
            assert "@机器人 机器人管理员列表" in box.inner_text()
            assert "插件管理员" not in box.inner_text()
            assert "@机器人 发送群聊统计" in page.locator("body").inner_text()
            box.locator("summary").click()
            search = box.get_by_label("查找机器人管理员候选人")
            search.fill("小林")
            press("查找", box)
            rows = box.locator(".admin-candidates .admin-row")
            rows.nth(1).wait_for()
            assert rows.count() == 2 and "同名" in box.inner_text()
            modal = page.locator("dialog[open]")
            press("添加 QQ 71112", box)
            assert "71112" in modal.inner_text() and "12345" in modal.inner_text()
            press("取消", modal)
            assert not store.admins.snapshot(a)["members"]
            press("添加 QQ 71111", box)
            press("确认添加", modal)
            roster = box.locator(".admin-roster .admin-row")
            roster.first.wait_for()
            assert "71111" in roster.inner_text() and "小林" in roster.inner_text()
            assert store.admins.grant(a, 71111) and not store.admins.grant(b, 71111)
            if destination := os.getenv("QGM_SCREENSHOTS"):
                box.screenshot(
                    path=Path(destination) / "plugin-admins.png", animations="disabled"
                )
            page.evaluate("window.scrollTo(0,0)")
            sizes("manage")
            page.set_viewport_size({"width": 385, "height": 860})
            page.locator("#mobileGroups").select_option(b)
            assert page.locator("#field-group_rules").input_value() == ""
            box.get_by_text("还没有机器人管理员", exact=False).wait_for()
            assert not roster.count()
            page.locator("#mobileGroups").select_option(a)
            press("移除 QQ 71111", box)
            press("确认移除", modal)
            box.get_by_text("还没有机器人管理员", exact=False).wait_for()
            assert not store.admins.grant(a, 71111)
            panel.directory.calls.pop(a, None)
            panel.directory.platforms.pop(a, None)
            page.locator("#mobileGroups").select_option(b)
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
            press("防赌与反引流", page.locator("#fixed-join"))
            assert page.locator("#library-select").input_value() == "anti_lure"
            assert editor.get_by_label("入群固定规则", exact=True).is_checked()
            assert editor.locator(".part-row>input:checked").count() == 1
            press("取消", editor)
            page.locator("#fixed-join .empty-rules").click()
            page.locator("#fixed-join .mini-rule").first.wait_for()
            assert page.locator("#fixed-join .mini-rule").count() == join_count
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
            assert len(store.config(b)["fixed_rules"]) == join_count
            assert not store.config(b)["debug_mode"]
            assert store.config(b)["join_mode"] == "off"
            tab("内容审核")
            page.locator("#templateQuick").click()
            editor.get_by_label("模板类型").select_option("regex")
            page.locator("#library-select").select_option("regex:link")
            assert editor.get_by_label("规则场景").input_value() == "message"
            page.locator("#apply-template").click()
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
            press("防赌与反引流", page.locator("#fixed-message"))
            assert page.locator("#library-select").input_value() == "anti_lure"
            assert editor.get_by_label("群消息固定规则", exact=True).is_checked()
            for label in ("群消息 LLM 规则", "入群固定规则", "入群 LLM 规则"):
                assert not editor.get_by_label(label, exact=True).is_checked()
            editor.locator(".part-row summary").first.click()
            sizes("risk-quote")
            page.locator("#apply-template").click()
            page.locator("#fixed-message .mini-rule").first.wait_for()
            assert page.locator("#fixed-message .mini-rule").count() == 15
            assert not page.locator("#field-llm_rules").input_value()
            page.locator("#trial").click()
            page.locator("#useModel").check()
            page.locator("#trialSample").select_option("gambling_lure")
            assert "网赌" in page.locator("#text").input_value()
            assert not page.locator("#useModel").is_checked()
            page.locator("#text").fill("加我，帶你玩網🎲賭")
            page.locator("#run").click()
            page.locator("#result", has_text="赌博邀约与引流").wait_for()
            assert "人工复核" in page.locator("#result").inner_text()
            assert "跳过" in page.locator("#result").inner_text()
            sizes("risk-trial")
            page.locator("#back").click()
            assert len(store.config(b)["fixed_rules"]) == join_count
            page.once("dialog", lambda d: d.accept())
            page.locator("#discard").click()
            press("添加规则", page.locator("#fixed-message"))
            editor.get_by_label("匹配方式").select_option("template")
            editor.get_by_label("搜索正则模板").fill("跑分")
            assert editor.locator(".sample-box").is_hidden()
            press("添加规则", editor)
            assert "请点选" in editor.locator(".fixed-error").inner_text()
            press("跑分洗钱与代收转账", editor)
            assert editor.locator(".fixed-error").is_hidden()
            assert "按笔提成" in editor.locator(".sample-box").inner_text()
            sizes("risk-search")
            press("添加规则", editor)
            assert "跑分洗钱" in page.locator("#fixed-message .mini-rule").inner_text()
            page.once("dialog", lambda d: d.accept())
            page.locator("#discard").click()
            assert not page.locator("#fixed-message .mini-rule").count()
            group(2)
            tab("群管理")
            page.locator("#field-group_rules").fill("尚未提交的独立群规")
            group()
            tab("内容审核")
            page.locator("#templateQuick").click()
            press("本群规则存为模板", editor)
            page.get_by_label("模板名称", exact=True).fill("项目讨论群守则")
            press("保存模板")
            page.locator("#editor").wait_for(state="hidden")
            assert page.locator("#settings").is_visible()
            page.locator("#templateQuick").click()
            saved = next(
                k
                for k, t in panel.library.catalog().items()
                if t["name"] == "项目讨论群守则"
            )
            page.locator("#library-select").select_option(saved)
            assert not editor.get_by_label("入群固定规则", exact=True).is_checked()
            press("批量引用")
            press("返回", editor)
            assert page.locator("#library-select").input_value() == saved
            assert not editor.get_by_label("入群固定规则", exact=True).is_checked()
            press("批量引用")
            assert page.locator(".batch-targets input").first.is_checked()
            assert page.locator(".batch-targets input").first.is_disabled()
            assert page.locator(".batch-targets input").last.is_disabled()
            assert "有未保存草稿" in page.locator(".batch-targets").inner_text()
            assert page.get_by_role("button", name="预览变更").is_disabled()
            page.locator(".batch-targets input").nth(1).check()
            sizes("batch-select")
            press("预览变更")
            page.locator(".batch-card").first.wait_for()
            assert page.locator(".batch-card").count() == 2
            assert "10 秒内达到 8 条" in page.locator(".batch-preview").inner_text()
            assert "宵禁" not in page.locator(".batch-preview").inner_text()
            sizes("batch-preview")
            assert (
                store.config(b)["fixed_rules"]
                == store.config(a)["fixed_rules"][:join_count]
            )
            press("确认保存")
            page.locator("#editor").wait_for(state="hidden")
            assert len(store.config(b)["fixed_rules"]) == combined
            assert not store.config(b)["debug_mode"]
            assert not store.config(b)["review_users"]
            assert not store.config(b)["welcome"]
            assert store.config(b)["review_mode"] == "current"
            assert store.config(a)["review_mode"] == "custom"
            assert store.current(c) == (0, {})
            group(2)
            tab("群管理")
            assert (
                page.locator("#field-group_rules").input_value() == "尚未提交的独立群规"
            )
            page.once("dialog", lambda d: d.accept())
            page.locator("#discard").click()
            assert "history" not in panel.state()["groups"][a]
            before = store.current(a)
            group(1)
            tab("审核通知")
            page.locator("#templateQuick").click()
            assert page.locator("#apply-template").is_disabled()
            assert "新手互助群" in editor.locator(".quote-context").inner_text()
            editor.get_by_label("模板类型").select_option("notice")
            page.locator("#library-select").select_option("notice:welcome")
            assert editor.get_by_text("批量引用", exact=True).is_hidden()
            sizes("notice-template")
            page.locator("#apply-template").click()
            assert page.locator("#field-welcome_enabled").is_visible()
            assert not page.locator("#field-welcome_enabled").is_checked()
            assert store.config(b)["welcome"] == ""
            save()
            assert not store.config(b)["welcome_enabled"]
            assert (
                store.config(b)["welcome"]
                == panel.state()["notice_templates"]["welcome"]
            )
            assert store.current(a) == before
            tab("群管理")
            page.locator("#templateQuick").click()
            assert editor.get_by_label("公开群规", exact=True).is_checked()
            assert editor.locator(".part-row>input:checked").count() == 1
            press("取消", editor)
            tab("内容审核")
            page.locator("#templateQuick").click()
            page.locator("#library-select").select_option(saved)
            page.locator("#apply-template").click()
            editor.locator(".inline-error", has_text="没有需要补充").wait_for()
            press("取消", editor)
            assert page.locator("#save").is_hidden()
            group()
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
            # 先从一组规则中只抽取一条，再追踪来自另一套模板的群规。
            group(2)
            tab("群管理")
            page.locator("#templateQuick").click()
            editor.get_by_label("公开群规", exact=True).uncheck()
            assert page.locator("#apply-template").is_disabled()
            row = editor.locator(".part-row").filter(has_text="群名片固定规则")
            row.locator("summary").click()
            row.locator(".pick-line input").nth(1).check()
            assert row.locator(":scope>input").evaluate("el=>el.indeterminate")
            assert not editor.get_by_label("头衔固定规则", exact=True).is_checked()
            sizes("pick-rule")
            page.locator("#apply-template").click()
            editor.wait_for(state="hidden")
            assert store.current(c) == (0, {})
            save()
            assert [r["value"] for r in store.config(c)["fixed_rules"]] == ["群主助理"]
            tab("群管理")
            page.locator("#templateQuick").click()
            study = next(
                k
                for k, t in panel.library.catalog().items()
                if t["name"] == "学习交流群"
            )
            page.locator("#library-select").select_option(study)
            page.locator("#apply-template").click()
            editor.wait_for(state="hidden")
            save()
            assert store.config(c)["group_rules"] == "友善讨论学习问题。"
            assert len(panel.state()["groups"][c]["sources"]) == 2
            press("通用模板库", page.locator("#tabs"))
            page.locator(".catalog-item").filter(has_text="学习交流群").click()
            press("编辑", page.locator("#library"))
            editor.get_by_label("公开群规").fill("讨论前请先阅读置顶公告。")
            press("保存模板", editor)
            editor.wait_for(state="hidden")
            group(2)
            tab("群管理")
            page.locator(".source-update").click()
            editor.locator(".source-link").filter(has_text="学习交流群").click()
            choice = editor.locator(".source-row input")
            assert not choice.is_checked()
            assert "友善讨论学习问题。" in editor.inner_text()
            assert "讨论前请先阅读置顶公告。" in editor.inner_text()
            choice.check()
            sizes("template-diff")
            press("加入本群草稿", editor)
            editor.wait_for(state="hidden")
            assert (
                page.locator("#field-group_rules").input_value()
                == "讨论前请先阅读置顶公告。"
            )
            assert store.config(c)["group_rules"] == "友善讨论学习问题。"
            save()
            assert store.config(c)["group_rules"] == "讨论前请先阅读置顶公告。"
            assert not page.locator(".source-update").count()
            tab("入群规则")
            page.locator("#field-join_allow").fill("正常交流")
            page.locator("#field-join_deny").fill("交流")
            page.locator("#save").click()
            page.locator(".warning-list").wait_for()
            assert "拒绝词" in page.locator(".warning-list").inner_text()
            press("回去调整")
            assert not store.config(c)["join_deny"]
            page.once("dialog", lambda d: d.accept())
            page.locator("#discard").click()
            tab("审核通知")
            page.get_by_text(
                "只有 AstrBot 管理员能复核自己发的群消息", exact=False
            ).wait_for()
            press("检查接收人")
            page.locator(".recipient-list", has_text="机器人离线或无法查询").wait_for()
            tab("群管理")
            page.get_by_label("自定义本群上限").check()
            page.locator("#field-model_limit").fill("7")
            page.locator("#field-model_cache_seconds").fill("30")
            save()
            assert store.config(c)["model_limit"] == 7
            assert store.config(c)["model_cache_seconds"] == 30
            assert store.current(a) == before
            group()
            tab("内容审核")
            # 实际提交授权与规则草稿分离，取消、跨群切换和撤销都不能写入草稿。
            access = page.locator(".model-access[data-scene=message]")
            assert "本群未授权" in access.inner_text()
            assert "本群未获得模型授权" not in page.locator("#fields").inner_text()
            draft_rule = "拒绝：明确诱导私下转账"
            page.locator("#field-llm_rules").fill(draft_rule)
            access.evaluate("el=>el.scrollIntoView({block:'center'})")
            capture("model-access")
            press("授权本群", access)
            assert "10001" in editor.inner_text() and "12345" in editor.inner_text()
            assert "模拟模式" in editor.inner_text()
            assert "当前草稿会保留" in editor.inner_text()
            sizes("model-confirm")
            press("取消", editor)
            assert not cfg.get("semantic_groups")
            press("授权本群", access)
            press("确认授权", editor)
            editor.wait_for(state="hidden")
            assert cfg["semantic_groups"] == [a]
            assert "本群已授权" in access.inner_text()
            assert "暂不调用" in access.inner_text()
            assert "fallback_provider" in access.inner_text()
            assert page.locator("#field-llm_rules").input_value() == draft_rule
            assert store.current(a) == before
            access.locator("summary").click()
            assert "semantic_triggers" in access.inner_text()
            access.evaluate("el=>el.scrollIntoView({block:'center'})")
            capture("model-active")
            page.locator("#field-llm_all").check()
            assert "semantic_triggers" not in access.inner_text()
            group(1)
            tab("群管理")
            assert "本群未授权" in page.locator(".model-access").inner_text()
            group()
            tab("入群规则")
            join_access = page.locator(".model-access[data-scene=join]")
            assert "本群已授权" in join_access.inner_text()
            press("撤销授权", join_access)
            press("取消", editor)
            assert cfg["semantic_groups"] == [a]
            tab("群管理")
            press("撤销授权", page.locator(".model-access"))
            press("确认撤销", editor)
            editor.wait_for(state="hidden")
            assert cfg["semantic_groups"] == []
            assert cfg["enabled_groups"] == [a, b, c]
            press("操作审计", page.locator("#tabs"))
            assert "撤销授权" in page.locator("#audit .records").inner_text()
            audit_view = page.locator("#audit .records").inner_text()
            for text in (
                "QQ 已通知入群",
                "未获知",
                "添加机器人管理员",
                "移除机器人管理员",
            ):
                assert text in audit_view, text
            only_issues = page.get_by_label("只看审核异常")
            only_issues.check()
            records = page.locator("#audit .records")
            assert "撤销授权" not in records.inner_text()
            assert "审核人是普通成员" in records.inner_text()
            assert "禁言或撤回设置已修改" in records.inner_text()
            assert "机器人身份查询失败" in records.inner_text()
            records.scroll_into_view_if_needed()
            capture("review-audit")
            search = page.get_by_label("搜索群名、QQ 号、操作、原因或结果")
            search.fill("普通成员")
            assert "审核人是普通成员" in records.inner_text()
            assert "机器人身份查询失败" not in records.inner_text()
            search.fill("")
            only_issues.uncheck()
            assert "撤销授权" in records.inner_text()
            group()
            tab("内容审核")
            assert "本群未授权" in access.inner_text()
            assert page.locator("#field-llm_rules").input_value() == draft_rule
            assert store.current(a) == before
            page.once("dialog", lambda d: d.accept())
            page.locator("#discard").click()
            tab("入群规则")
            join_access.evaluate("el=>el.scrollIntoView({block:'center'})")
            capture("model-join")
            page.set_viewport_size({"width": 385, "height": 844})
            join_access.evaluate("el=>el.scrollIntoView({block:'center'})")
            capture("model-mobile")
            page.locator("html").evaluate("el=>el.dataset.theme='dark'")
            capture("model-mobile-dark")
            page.locator("html").evaluate("el=>el.dataset.theme='light'")
            page.set_viewport_size({"width": 1440, "height": 920})
            tab("内容审核")
            if os.getenv("QGM_SCREENSHOTS"):
                page.set_viewport_size({"width": 1440, "height": 1240})
                tab("入群规则")
                capture("v015-join")
                tab("内容审核")
                capture("v015-content")
                group(1)
                tab("审核通知")
                page.set_viewport_size({"width": 1440, "height": 860})
                capture("v015-routing")
                press("通用模板库", page.locator("#tabs"))
                assert page.locator("#scope").is_hidden()
                page.set_viewport_size({"width": 1440, "height": 950})
                capture("v015-library")
                page.locator("html").evaluate("el=>el.dataset.theme='dark'")
                capture("v015-library-dark")
                page.locator("html").evaluate("el=>el.dataset.theme='light'")
                page.set_viewport_size({"width": 385, "height": 880})
                assert page.locator("#mobileGroups").is_hidden()
                assert page.locator("#scope").is_hidden()
                assert page.locator(".catalog-select").is_visible()
                capture("v015-mobile")
                page.locator(".catalog-select").select_option("regex:link")
                assert page.locator(".catalog-detail code").is_visible()
                page.locator(".catalog-select").select_option("notice:welcome")
                assert "提及" in page.locator(".sample-text").inner_text()
                page.set_viewport_size({"width": 1440, "height": 920})
            assert not errors, errors

            # 使用临时配置检查状态提示，不执行模型或 QQ 请求。
            previous_cfg = dict(cfg)
            cfg.update(
                emergency_stop=False,
                dry_run=True,
                semantic_groups=[a],
                semantic_triggers=["交易"],
                fallback_provider="local-provider",
            )
            page.reload()
            page.locator("#groups button").first.wait_for()
            group()
            tab("内容审核")
            assert "本群已授权 · 已配置" in access.inner_text()
            assert access.get_attribute("data-ready") == "true"
            page.locator("#field-llm_rules").fill("")
            assert "至少一条模型规则" in access.inner_text()
            assert access.get_attribute("data-ready") == "false"
            page.once("dialog", lambda d: d.accept())
            page.locator("#discard").click()
            assert access.get_attribute("data-ready") == "true"
            # 另一个窗口刚撤销授权。旧窗口不能盲目提交，错误留在确认框中。
            cfg["semantic_groups"] = [b]
            press("撤销授权", access)
            press("确认撤销", editor)
            editor.locator(".inline-error", has_text="已变化").wait_for()
            press("取消", editor)
            assert cfg["semantic_groups"] == [b]
            cfg.clear()
            cfg.update(previous_cfg)
            assert not errors, errors
            # 从用户看到的急停、未选模型状态直接操作，使用临时的模型目录元数据。
            cfg.update(emergency_stop=True, dry_run=True, semantic_groups=[a])
            panel.plugin.context = SimpleNamespace(get_all_providers=list)
            page.reload()
            page.locator("#groups button").first.wait_for()
            press("解除急停", page.locator("#home"))
            assert not editor.locator("#runtime-auto").count()
            assert "暂无可选模型" in editor.inner_text()
            assert editor.locator("#runtime-save").is_disabled()
            press("取消", editor)
            group()
            tab("内容审核")
            page.locator("#field-llm_rules").fill(draft_rule)
            press("检查本群", page.locator("#groupStatus"))
            assert editor.locator(".check-body select").input_value() == a
            editor.locator(".health-box[aria-busy=false]").wait_for()
            press("重新检查", editor)
            editor.locator(".health-box[aria-busy=false]").wait_for()
            press("完成", editor)
            assert page.locator("#field-llm_rules").input_value() == draft_rule
            assert page.locator("#groupStatus").inner_text().count("全局急停") == 1
            page.evaluate("window.scrollTo(0,0)")
            capture("group-stopped")
            page.locator("#groupStatus button", has_text="全局急停").first.click()
            assert editor.locator("#runtime-stop").is_checked()
            assert not editor.locator("#runtime-auto").is_checked()
            assert editor.locator("#runtime-semantic").is_checked()
            assert "10001" in editor.inner_text() and "12345" in editor.inner_text()
            sizes("runtime-stopped")
            page.set_viewport_size({"width": 385, "height": 844})
            page.locator("html").evaluate("el=>el.dataset.theme='dark'")
            capture("runtime-dark")
            page.locator("html").evaluate("el=>el.dataset.theme='light'")
            page.set_viewport_size({"width": 1440, "height": 920})
            panel.plugin.context.get_all_providers = lambda: [
                SimpleNamespace(
                    meta=lambda: SimpleNamespace(id="本地文本", model="对话模型 A")
                ),
                SimpleNamespace(
                    meta=lambda: SimpleNamespace(id="备用文本", model="对话模型 B")
                ),
            ]
            press("刷新列表", editor)
            provider = editor.locator("#runtime-provider")
            provider.locator("option").nth(2).wait_for(state="attached")
            assert provider.input_value() == ""
            provider.select_option(label="对话模型 B · 备用文本")
            group_model = editor.locator("#runtime-group-provider")
            assert "跟随默认模型" in group_model.locator("option:checked").inner_text()
            assert "备用文本" in group_model.locator("option:checked").inner_text()
            group_model.select_option(label="对话模型 A · 本地文本")
            assert "本群规则使用独立模型" in editor.inner_text()
            editor.locator("#runtime-simulate").check()
            editor.locator("#runtime-limit").fill("45")
            editor.locator("#runtime-auto").check()
            editor.locator(".runtime-terms summary").click()
            editor.locator("#runtime-triggers").fill("交易")
            press("添加常用词", editor)
            assert "兼职" in editor.locator("#runtime-triggers").input_value()
            press("添加反引流词", editor)
            press("添加反引流词", editor)
            terms = editor.locator("#runtime-triggers").input_value().splitlines()
            assert terms.count("赌博") == 1 and "兼职" in terms and "交易" in terms
            editor.locator(".runtime-terms summary").click()
            editor.evaluate("el=>el.scrollTop=0")
            capture("runtime-settings")
            press("保存运行设置", editor)
            assert "3 个群" in nested.inner_text() and "12345" in nested.inner_text()
            assert "本群规则指定使用" in nested.inner_text()
            press("回去调整", nested)
            assert cfg["emergency_stop"] and not cfg.get("fallback_provider")
            press("保存运行设置", editor)
            press("确认保存", nested)
            editor.wait_for(state="hidden")
            assert not cfg["emergency_stop"] and cfg["dry_run"]
            assert cfg["fallback_provider"] == "备用文本" and cfg["model_daily"] == 45
            assert cfg["semantic_triggers"] == terms
            assert cfg["group_providers"] == [a + "=本地文本"]
            assert cfg["auto_groups"] == [a] and not cfg.get("message_groups")
            assert cfg["semantic_groups"] == [a] and cfg["enabled_groups"] == [a, b, c]
            assert "模拟运行" in page.locator("#mode").inner_text()
            assert page.locator("#save").is_enabled()
            assert page.locator("#discard").is_enabled()
            assert page.locator("#field-llm_rules").input_value() == draft_rule
            assert store.current(a) == before
            assert access.get_attribute("data-ready") == "true"
            assert "本群独立模型" in access.inner_text()
            press("更换模型", access)
            assert "备用文本" in provider.locator("option:checked").inner_text()
            assert "本地文本" in group_model.locator("option:checked").inner_text()
            assert editor.locator("#runtime-save").is_disabled()
            editor.locator("#runtime-live").check()
            editor.locator("#runtime-messages").check()
            press("保存运行设置", editor)
            assert "1 个群授权" in nested.inner_text()
            press("确认保存", nested)
            editor.wait_for(state="hidden")
            assert not cfg["emergency_stop"] and not cfg["dry_run"]
            assert cfg["message_groups"] == [a]
            capture("runtime-active")
            save()
            assert store.config(a)["llm_rules"] == [draft_rule]
            page.reload()
            page.locator("#mode", has_text="正式运行").wait_for()
            group(1)
            page.locator("#groupStatus button", has_text="模型").first.click()
            assert group_model.input_value() == ""
            assert "备用文本" in group_model.locator("option:checked").inner_text()
            press("取消", editor)
            group()
            page.locator("#groupStatus button", has_text="模型").first.click()
            assert "本地文本" in group_model.locator("option:checked").inner_text()
            group_model.select_option(value="")
            press("保存运行设置", editor)
            assert (
                "恢复跟随" in nested.inner_text()
                and "影响所有" not in nested.inner_text()
            )
            press("确认保存", nested)
            editor.wait_for(state="hidden")
            assert (
                cfg["group_providers"] == [] and cfg["fallback_provider"] == "备用文本"
            )
            page.locator("#mode").click()
            assert editor.locator("#runtime-live").is_checked()
            assert "备用文本" in provider.locator("option:checked").inner_text()
            editor.locator("#runtime-stop").check()
            cfg["model_daily"] = 42
            press("保存运行设置", editor)
            press("确认保存", nested)
            editor.locator(".runtime-error", has_text="已变化").wait_for()
            assert not cfg["emergency_stop"] and cfg["model_daily"] == 42
            press("取消", editor)
            page.locator("#mode").click()
            editor.locator("#runtime-stop").check()
            press("保存运行设置", editor)
            press("确认保存", nested)
            editor.wait_for(state="hidden")
            assert cfg["emergency_stop"] and cfg["auto_groups"] == [a]
            assert "全局急停" in page.locator("#mode").inner_text()
            cfg.clear()
            cfg.update(previous_cfg)
            del panel.plugin.context
            assert not errors, errors
            print("运行设置、模型目录、分群授权、未保存草稿与过期提交保护检查通过")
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
