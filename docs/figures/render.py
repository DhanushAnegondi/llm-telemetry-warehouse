"""Render every docs/figures/*.svg to PNG with headless Chromium (scale 1 = 1200 px wide).

Usage: uv run --no-project --with playwright==1.65.2 python render.py <fonts dir> [svg ...]
The fonts dir holds Geist.woff2 and JetBrainsMono.woff2 (stack-diagram skill assets/fonts).
"""

import base64
import sys
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent


def face(fonts: Path, family: str, name: str) -> str:
    data = base64.b64encode((fonts / name).read_bytes()).decode()
    return (
        f'@font-face{{font-family:"{family}";font-weight:100 900;'
        f'src:url(data:font/woff2;base64,{data}) format("woff2")}}'
    )


def main(fonts: Path, names: list[str]) -> None:
    css = face(fonts, "Geist", "Geist.woff2") + face(fonts, "JetBrains Mono", "JetBrainsMono.woff2")
    svgs = [HERE / n for n in names] or sorted(HERE.glob("*.svg"))
    stack = HERE / "src" / "stack.html"
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except PlaywrightError:  # no bundled Chromium: use the system Chrome
            browser = p.chromium.launch(channel="chrome")
        for svg in svgs:
            page = browser.new_page(viewport={"width": 1200, "height": 700})
            html = f"<style>{css}body{{margin:0}}</style>{svg.read_text()}"
            page.set_content(html)
            page.evaluate("document.fonts.ready")
            page.locator("svg").screenshot(path=str(svg.with_suffix(".png")))
            page.close()
        if stack.exists() and not names:
            url = stack.resolve().as_uri()
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            page.goto(url)
            width = page.locator(".page").bounding_box()["width"]
            page.close()
            page = browser.new_page(
                viewport={"width": 1500, "height": 900}, device_scale_factor=1200 / width
            )
            page.goto(url)
            page.evaluate("document.fonts.ready")
            page.locator(".page").screenshot(path=str(HERE / "stack.png"))
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
