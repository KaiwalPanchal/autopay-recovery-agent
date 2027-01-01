"""Record the fictional dashboard against a disposable backend on loopback."""
from pathlib import Path
import sys

from playwright.sync_api import expect, sync_playwright

stage = sys.argv[1]
if stage not in {"before", "after"}:
    raise SystemExit("Use before or after")
output = Path(sys.argv[2]) / stage
output.mkdir(parents=True, exist_ok=True)
with sync_playwright() as browser_api:
    browser = browser_api.chromium.launch()
    context = browser.new_context(record_video_dir=output, viewport={"width": 1280, "height": 900})
    page = context.new_page()
    writes = []
    page.on("request", lambda req: writes.append(req.method) if req.method == "POST" else None)
    page.goto("http://127.0.0.1:3000/")
    label = "Call" if stage == "before" else "Simulate"
    buttons = page.get_by_role("button", name=label, exact=True)
    expect(buttons).to_have_count(10, timeout=30000)
    page.screenshot(path=output / "dashboard.png")
    buttons.first.click()
    page.get_by_text("Branch B: Card Expired", exact=True).wait_for()
    page.screenshot(path=output / "dialog.png")
    if stage == "after":
        page.get_by_text("Branch B: Card Expired", exact=True).click()
        page.get_by_text("No SMS sent", exact=True).wait_for()
        page.get_by_text("Cancel subscription", exact=False).last.click()
        page.get_by_text("Review requested", exact=True).wait_for()
        page.get_by_role("tab", name="Session record", exact=False).click()
        expect(page.get_by_role("button", name="Create record only")).to_be_visible()
        page.get_by_role("tab", name="Phone calls", exact=False).click()
        expect(page.get_by_role("button", name="Dial", exact=False)).to_have_count(0)
        page.screenshot(path=output / "unavailable.png")
    assert not writes, "Scripted previews must not submit actions"
    context.close()
    browser.close()
