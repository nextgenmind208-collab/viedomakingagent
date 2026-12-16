"""Open a site in a headless browser, read its text, and take screenshots."""
import re
from pathlib import Path

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

IPHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

PROFILES = {
    # Mobile layout: looks natural in a vertical reel.
    "phone": dict(
        viewport={"width": 414, "height": 620},
        device_scale_factor=2.5,
        is_mobile=True,
        has_touch=True,
        user_agent=IPHONE_UA,
    ),
    # Desktop layout: shown as a card on a blurred background.
    "desktop": dict(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5),
}

CONSENT_BUTTONS = [
    "button:has-text('Accept all')",
    "button:has-text('Accept All')",
    "button:has-text('I agree')",
    "button:has-text('Got it')",
    "button:has-text('Allow all')",
    "button:has-text('Accept')",
]


class Session:
    def __init__(self, url: str, layout: str = "phone"):
        self.url = url
        self.profile = PROFILES[layout]
        self.height = 0

    def __enter__(self):
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch()
        self._ctx = self._browser.new_context(**self.profile)
        self.page = self._ctx.new_page()
        return self

    def __exit__(self, *exc):
        self._browser.close()
        self._pw.stop()

    def load(self) -> dict:
        """Load the page. Returns {'ok': bool, 'title', 'description', 'text', 'height', 'status'}."""
        page = self.page
        try:
            resp = page.goto(self.url, wait_until="domcontentloaded", timeout=30000)
        except Exception as e:
            return {"ok": False, "error": f"{e.__class__.__name__}: {e}"}
        status = resp.status if resp else 0
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except PWTimeout:
            pass
        self._dismiss_consent()
        self._warm_up()
        text = page.evaluate("document.body ? document.body.innerText : ''") or ""
        text = re.sub(r"\s+", " ", text).strip()
        desc = page.evaluate(
            "(document.querySelector('meta[name=description]')||"
            "document.querySelector('meta[property=\"og:description\"]')||{}).content||''"
        )
        self.height = page.evaluate(
            "Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)"
        )
        return {
            "ok": status < 400 and len(text) >= 200,
            "status": status,
            "title": page.title(),
            "description": desc,
            "text": text[:6000],
            "height": self.height,
            "viewport_height": self.profile["viewport"]["height"],
        }

    def _dismiss_consent(self):
        for sel in CONSENT_BUTTONS:
            try:
                btn = self.page.locator(sel).first
                if btn.is_visible(timeout=300):
                    btn.click(timeout=1000)
                    self.page.wait_for_timeout(400)
                    return
            except Exception:
                continue

    def _warm_up(self):
        """Scroll through once so lazy-loaded images appear, then return to top."""
        try:
            h = self.page.evaluate("document.documentElement.scrollHeight")
            step = self.profile["viewport"]["height"]
            y = 0
            while y < min(h, 12000):
                self.page.evaluate(f"window.scrollTo(0,{y})")
                self.page.wait_for_timeout(150)
                y += step
            self.page.evaluate("window.scrollTo(0,0)")
            self.page.wait_for_timeout(400)
        except Exception:
            pass

    def screenshot_at(self, frac: float, path: Path) -> Path:
        """Scroll to a fraction (0 top .. 1 bottom) of the page and capture the viewport."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        vh = self.profile["viewport"]["height"]
        y = int(max(0, self.height - vh) * max(0.0, min(1.0, frac)))
        self.page.evaluate(f"window.scrollTo(0,{y})")
        self.page.wait_for_timeout(900)
        self.page.screenshot(path=str(path))
        return path
