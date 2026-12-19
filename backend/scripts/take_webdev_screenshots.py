"""为 README 截取前端开发竞技场页面截图（docs/screenshots/）。

用法：backend/.venv/Scripts/python scripts/take_webdev_screenshots.py
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        page.goto(f"{BASE}/webdev", wait_until="networkidle")
        page.wait_for_timeout(4000)
        page.screenshot(path=str(OUT / "webdev-arena.png"), full_page=False)
        print("saved webdev-arena.png")

        # 切到作品集 tab
        tab = page.get_by_role("tab", name="作品集")
        if tab.count():
            tab.click()
            page.wait_for_timeout(5000)
            page.screenshot(path=str(OUT / "webdev-works.png"), full_page=False)
            print("saved webdev-works.png")
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
