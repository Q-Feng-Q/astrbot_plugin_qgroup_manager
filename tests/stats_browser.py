"""浏览器回归。只使用临时 SQLite 和本地面板接口，不连接 QQ 或模型。"""

import asyncio
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root.parent))

from astrbot_plugin_qgroup_manager.community import Community
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.review import Review
from astrbot_plugin_qgroup_manager.stats_periods import local_time

A, B, C, D, E = (
    "10001:12345678",
    "10002:23456789",
    "10001:34567890",
    "10001:45678901",
    "10002:56789012",
)
GROUPS = {
    A: "星河交流社",
    B: "开源项目讨论组",
    C: "读书与生活",
    D: "周五放映室",
    E: "社团日常",
}
NAMES = ("小鱼干", "Queenie", "半夏", "林间有风", "柚子汽水", "小九", "一只猫")
STATS = root / "views" / "manager"


def fixture(folder):
    cfg = dict(enabled_groups=list(GROUPS), emergency_stop=False, dry_run=True)
    store = Community(folder / "records.db")
    manager = Manager(folder / "audit.db")
    panel = Panel(
        SimpleNamespace(
            store=store, manager=manager, config=cfg, review=Review(store, manager, cfg)
        )
    )
    panel.group_names = dict(GROUPS)
    today = local_time().date()
    rng = random.Random(9796)
    for group in (A, B, C, D):
        store.save(group, 0, dict(stats=True))
    for scope, count, days in ((A, 7, 30), (B, 39, 52), (C, 3, 11)):
        with store.db() as db:
            for day in range(days):
                dt = (today - timedelta(days=day)).isoformat()
                popularity = (
                    1.36 if day in (1, 5, 14, 22) else 0.55 if day % 3 else 0.94
                )
                total = 0
                for j in range(count):
                    uid = 71201 + j
                    name = NAMES[j] if j < len(NAMES) else f"成员 {j + 1}"
                    if scope == B and j == 1:
                        name = "昵称" + "很长" * 13
                    store.speakers[scope, str(uid)] = (time.monotonic(), name)
                    n = int(
                        rng.uniform(0.4, 1.4)
                        * popularity
                        * (40 / (j + 1) if scope == A else 3)
                    )
                    if n and not (scope == A and j % 2 == 0 and day < j // 2):
                        db.execute(
                            "INSERT INTO daily VALUES (?,?,?,?)", (scope, dt, uid, n)
                        )
                        total += n
                if day == 0 and scope == A:
                    for index in range(total):
                        hour = rng.randrange(0, local_time().hour + 1)
                        db.execute(
                            "INSERT INTO speech_hours VALUES(?,?,?,1) ON CONFLICT(scope,day,hour) DO UPDATE SET n=n+1",
                            (scope, dt, hour),
                        )
    return panel


def exercise(folder):
    panel = fixture(folder)
    with sync_playwright() as pw, ThreadPoolExecutor(1) as workers:
        browser = pw.chromium.launch(
            executable_path=os.getenv("QGM_CHROME") or None, headless=True
        )
        page = browser.new_page(
            viewport={"width": 1440, "height": 990}, accept_downloads=True
        )
        page.set_default_timeout(5500)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.expose_function("getData", panel.state)

        def act(body):
            assert body["action"] != "stats_send"
            return asyncio.run(panel.action(body))

        page.expose_function(
            "postData", lambda body: workers.submit(act, body).result()
        )
        page.add_init_script(
            "window.AstrBotPluginView={apiGet:()=>getData(),apiPost:(r,p)=>postData(p)}"
        )

        def serve(route):
            name = route.request.url.rsplit("/", 1)[-1]
            if name in (
                "index.html",
                "style.css",
                "stats.css",
                "app.js",
                "stats.js",
                "logo.png",
            ):
                route.fulfill(path=str(STATS / name))
            else:
                route.abort()

        page.route("**/*", serve)

        def capture(name, full=True):
            if path := os.getenv("QGM_SCREENSHOTS"):
                Path(path).mkdir(parents=True, exist_ok=True)
                page.screenshot(
                    path=Path(path) / (name + ".png"),
                    animations="disabled",
                    full_page=full,
                )

        def press(name, area=None):
            (area or page).get_by_role("button", name=name, exact=True).click()

        def ready():
            page.locator("#statsBoard:not([hidden]):not([aria-busy])").wait_for()

        def size(width, height=950):
            page.set_viewport_size({"width": width, "height": height})
            bad = page.evaluate("""() => Array.from(document.querySelectorAll(
            'body,main,#dashboard,#statsRight,#statsBoard,.stats-picker,.stats-member,.stats-rank,.stats-periods,.stats-date,.stats-legend,.stats-hero,.stats-preview,dialog[open],#statsPager,#statsFoot,.stats-rank-head,.heading,#groupTools,#tabs'
            )).filter(e=>e.offsetWidth&&e.clientWidth+1<e.scrollWidth).map(e=>[e.className,e.id,e.clientWidth,e.scrollWidth])""")
            assert not bad, (width, bad)

        def tab(key):
            page.locator(f'#statsTabs [data-period="{key}"]').click()
            ready()
            assert (
                page.locator(f'#statsTabs [data-period="{key}"]').get_attribute(
                    "aria-pressed"
                )
                == "true"
            )

        page.goto("https://local.test/index.html#dashboard")
        ready()
        page.locator("#statsName", has_text=GROUPS[A]).wait_for()
        assert page.locator(".stats-member").count() == 7
        assert page.locator("#statsMembers b").first.inner_text() == NAMES[0]
        total = page.locator("#statsTotal").inner_text()
        assert (
            total
            == f"{sum(int(t.replace(',', '')) for t in page.locator('.stats-numbers b').all_text_contents()):,}"
        )
        assert page.locator("#statsGroups .stats-group").count() == len(GROUPS)
        capture("stats-overview")
        for width in (
            2200,
            1600,
            1300,
            1152,
            1024,
            990,
            900,
            851,
            850,
            780,
            720,
            540,
            430,
            385,
            360,
            320,
        ):
            size(width)
            if width == 385:
                capture("stats-mobile")
        size(1440)
        page.locator("html").evaluate("el=>el.dataset.theme='dark'")
        assert (
            page.locator("body").evaluate("e=>getComputedStyle(e).backgroundColor")
            == "rgb(14, 25, 41)"
        )
        capture("stats-dark")
        page.locator("html").evaluate("el=>el.dataset.theme='light'")
        for key in ("年", "月", "周", "日"):
            tab(key)
            assert (
                page.locator("#statsDate").input_value()
                == local_time().date().isoformat()
            )
            assert page.locator("#statsNext").is_disabled()
            previous = page.locator("#statsPrev")
            previous.click()
            ready()
            assert not page.locator("#statsNext").is_disabled()
            assert page.locator("#statsNow").is_visible()
            size(320)
            size(1440)
            press("回到本期")
            ready()
        if local_time().hour:
            assert "每小时" in page.locator("#statsTrend").inner_text()
        assert page.locator("#statsRight").bounding_box()["width"] > 850
        for key in ("7天", "30天"):
            page.locator("#statsRolling").select_option(key)
            ready()
            assert page.locator("#statsRolling").input_value() == key
        assert page.locator("#statsTotal").inner_text() == total
        page.locator('#statsTabs [data-period="月"]').click()
        ready()
        page.locator("#statsDate").fill("2024-02-04")
        ready()
        assert page.locator("#statsDate").input_value() == "2024-02-29"
        assert page.locator("#statsTotal").inner_text() == "0"
        assert page.locator("#statsNext").is_enabled()
        page.locator("#statsNext").click()
        ready()
        assert page.locator("#statsDate").input_value() == "2024-03-31"
        tab("总")
        page.locator("#statsMemberQuery").fill(NAMES[-1])
        assert page.locator(".stats-member").count() == 1
        assert page.locator(".stats-number").inner_text() != "1"
        page.locator("#statsMemberQuery").fill("没有这个成员")
        assert "没有找到" in page.locator("#statsMembers").inner_text()
        page.locator("#statsMemberQuery").fill("")
        page.locator("#statsGroupQuery").fill("开源")
        assert page.locator("#statsGroups button").count() == 1
        page.locator("#statsGroups button").click()
        ready()
        assert page.locator("#statsName").inner_text() == GROUPS[B]
        assert page.locator(".stats-member").count() == 15
        press("下一页")
        assert page.locator(".stats-number").first.inner_text() == "16"
        page.locator("#statsGroupQuery").fill("")
        size(385)
        page.locator("#statsSelect").select_option(D)
        ready()
        assert "还没有发言" in page.locator("#statsMembers").inner_text()
        assert page.get_by_role("button", name="发送到本群").is_disabled()
        page.locator("#statsSelect").select_option(E)
        page.get_by_role("button", name="前往发言统计设置").wait_for()
        assert page.locator("#statsBoard").is_hidden()
        page.locator("#statsSelect").select_option(A)
        ready()
        page.get_by_role("button", name="发送到本群", exact=True).click()
        preview = page.locator("#editor")
        preview.locator(".stats-preview img").wait_for()
        assert "模拟模式" in preview.inner_text()
        assert preview.get_by_text("确认发送", exact=True).count() == 0
        assert "12345678" in preview.inner_text()
        for width in (320, 385, 900, 1280):
            size(width)
            if width == 385:
                capture("stats-preview-mobile", False)
        capture("stats-preview", False)
        preview.get_by_role("button", name="关闭", exact=True).last.click()
        with page.expect_download() as save:
            press("下载图片")
        target = Path(os.getenv("QGM_SCREENSHOTS") or folder) / "qq-ranking.png"
        save.value.save_as(target)
        assert target.read_bytes().startswith(b"\x89PNG")
        press("统计设置")
        assert page.locator("#field-stats").is_checked()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp))
    print("群聊统计面板、日历导航、分群搜索、排名分页与图片下载检查通过")
