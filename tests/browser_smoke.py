"""Run against an already running local server with a consented speech fixture."""

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument("wav", type=Path)
parser.add_argument("--chromium")
parser.add_argument("--url", default="http://127.0.0.1:8000")
args = parser.parse_args()
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(
        executable_path=args.chromium,
        args=[
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            "--use-file-for-fake-audio-capture=" + str(args.wav.resolve(strict=True)),
        ],
    )
    caller = browser.new_page()
    guest = browser.new_page(viewport={"width": 390, "height": 844})
    for page in [caller, guest]:
        page.goto(
            args.url if page == caller else caller.locator(".link input").input_value()
        )
        assert page.locator("button.primary").is_disabled()
        page.select_option("select", "en")
        page.check("input[type=checkbox]")
        page.click("button.primary")
    for page in [caller, guest]:
        page.locator("strong", has_text="Connected").wait_for(timeout=20000)
        page.locator("article").first.wait_for(timeout=90000)
        assert page.evaluate("document.body.scrollWidth<=window.innerWidth")
    caller.get_by_text("Mute", exact=True).click()
    caller.get_by_text("Unmute", exact=True).click()
    caller.get_by_text("End call").click()
    guest.get_by_text("Peer left").wait_for(timeout=5000)
    browser.close()
