"""Browser load generator (local) — real page loads + clicks, so Dynatrace RUM records
user sessions and links each click to the backend trace.

  uv run python -m loadgen.browser --sessions 5
On AWS the same journey runs as a Dynatrace browser clickpath synthetic monitor
(see docs/SYNTHETIC_MONITOR.md), so no browser is hosted on AWS.
"""

from __future__ import annotations

import argparse
import os
import random
import time

from playwright.sync_api import sync_playwright

BUTTONS = ["q-storm", "q-flood", "q-hail", "q-missing"]


def session(page, url: str) -> None:
    page.goto(url, wait_until="networkidle")
    for testid in random.sample(BUTTONS, k=2):  # nosec B311 - load shaping, not security
        before = page.locator('[data-testid="trace-id"]').count()
        page.click(f'[data-testid="{testid}"]')
        # Poll with locators, not a string predicate: Playwright runs string predicates through eval,
        # which the app's CSP (script-src nonce + strict-dynamic) blocks.
        answers = page.locator('[data-testid="trace-id"], .msg.err')
        deadline = time.monotonic() + 90
        while answers.count() <= before:
            if time.monotonic() > deadline:
                raise TimeoutError(f"no answer for {testid} within 90 s")
            time.sleep(0.5)
        time.sleep(random.uniform(2, 5))  # nosec B311 - load shaping, not security


def main(sessions: int, pause: float) -> None:
    from src.common import settings

    url = os.environ.get("APP_URL") or settings.load().app_url
    code = settings.load().secret("demo_access_code")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for i in range(sessions):
            ctx = browser.new_context()  # new context = new RUM session
            ctx.add_init_script(f"sessionStorage.setItem('accessCode', {code!r})")
            try:
                session(ctx.new_page(), url)
                print(f"browser session {i + 1}/{sessions} ok", flush=True)
            except Exception as exc:  # keep going; failures are telemetry too
                print(f"browser session {i + 1} failed: {exc}", flush=True)
            finally:
                ctx.close()
            time.sleep(pause)
        browser.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", type=int, default=3)
    ap.add_argument("--pause", type=float, default=10)
    a = ap.parse_args()
    main(a.sessions, a.pause)
