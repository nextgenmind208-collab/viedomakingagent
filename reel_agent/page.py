import os
"""Open a site in a headless browser: read its text, take screenshots, and record a screen video."""
import base64
import re
import shutil
import time
from pathlib import Path

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from . import explainer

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

# Recording: frames are grabbed at this multiple of the viewport size (sharp text on phones).
LIGHT = os.getenv("REEL_LIGHT", "") == "1"  # small servers: fewer pixels, fewer frames
REC_SCALE = {"phone": 1.5, "desktop": 1} if LIGHT else {"phone": 2, "desktop": 1}
CHROME_ARGS = ["--disable-dev-shm-usage"] + ([
    "--disable-gpu", "--disable-extensions", "--disable-background-networking", "--disable-sync",
    "--no-zygote", "--renderer-process-limit=1", "--disable-features=site-per-process,TranslateUI,AudioServiceOutOfProcess",
    "--js-flags=--max-old-space-size=128", "--disk-cache-size=1", "--media-cache-size=1",
] if LIGHT else [])
EXPLAIN_SCALE = 1.5 if LIGHT else 2
MIN_FRAME_GAP = 0.05 if LIGHT else 0.04  # at most ~20-25 frames per second
CONSENT_BUTTONS = [
    "button:has-text('Accept all')",
    "button:has-text('Accept All')",
    "button:has-text('I agree')",
    "button:has-text('Got it')",
    "button:has-text('Allow all')",
    "button:has-text('Accept')",
]

# Runs inside every page of the recording: finds the element that really scrolls (some apps scroll an
# inner box, not the window) and draws a visible cursor, because videos do not show the real mouse.
INIT_JS = r"""
(() => {
  window.__rs = () => {
    const se = document.scrollingElement || document.documentElement;
    if (se.scrollHeight > se.clientHeight + 40) return se;
    let best = null, area = 0;
    for (const el of document.querySelectorAll('main,div,section,article,ul')) {
      if (el.scrollHeight > el.clientHeight + 80) {
        const oy = getComputedStyle(el).overflowY;
        if (oy === 'auto' || oy === 'scroll') {
          const a = el.clientWidth * el.clientHeight;
          if (a > area) { area = a; best = el; }
        }
      }
    }
    return best || se;
  };
  if (window.top !== window) return;
  const mk = () => {
    if (document.getElementById('__cur')) return;
    const c = document.createElement('div');
    c.id = '__cur';
    c.style.cssText = 'position:fixed;z-index:2147483647;width:28px;height:28px;border-radius:50%;' +
      'background:rgba(228,73,31,.6);border:3px solid #fff;box-shadow:0 2px 10px rgba(0,0,0,.45);' +
      'pointer-events:none;left:-60px;top:-60px;transform:translate(-50%,-50%) scale(1);transition:transform .1s';
    document.documentElement.appendChild(c);
    addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
    addEventListener('mousedown', () => { c.style.transform = 'translate(-50%,-50%) scale(.6)'; }, true);
    addEventListener('mouseup', () => { c.style.transform = 'translate(-50%,-50%) scale(1)'; }, true);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mk); else mk();
})();
"""

STRUCTURE_JS = r"""
() => {
  const out = [], seen = new Set();
  for (const el of document.querySelectorAll('h1,h2,h3,button,[role=button],[role=tab],summary,nav a')) {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) continue;
    const t = (el.innerText || '').replace(/\s+/g, ' ').trim();
    if (t.length < 2 || t.length > 60 || seen.has(t.toLowerCase())) continue;
    seen.add(t.toLowerCase());
    out.push(el.tagName.toLowerCase() + ': ' + t);
    if (out.length >= 60) break;
  }
  return out;
}
"""

METRICS_JS = r"""
() => {
  const sc = window.__rs();
  const isDoc = sc === document.scrollingElement || sc === document.documentElement;
  return {top: isDoc ? window.scrollY : sc.scrollTop, height: sc.scrollHeight,
          view: isDoc ? window.innerHeight : sc.clientHeight};
}
"""

SCROLL_TO_JS = r"""
([target, ms]) => new Promise(res => {
  const sc = window.__rs();
  const isDoc = sc === document.scrollingElement || sc === document.documentElement;
  const get = () => isDoc ? window.scrollY : sc.scrollTop;
  const set = v => isDoc ? window.scrollTo({top: v, behavior: 'instant'}) : sc.scrollTo({top: v, behavior: 'instant'});
  const start = get(), delta = target - start, t0 = performance.now();
  if (Math.abs(delta) < 2 || ms < 60) { set(target); return res(get()); }
  const ease = t => t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
  const step = now => {
    const t = Math.min(1, (now - t0) / ms);
    set(start + delta * ease(t));
    t < 1 ? requestAnimationFrame(step) : res(get());
  };
  requestAnimationFrame(step);
})
"""

SCROLL_START_JS = "(a) => { (" + SCROLL_TO_JS + ")(a); }"

FOCUS_JS = r"""
(txt) => {
  const needle = (txt || '').toLowerCase().trim();
  if (!needle) return null;
  const sc = window.__rs();
  const isDoc = sc === document.scrollingElement || sc === document.documentElement;
  const base = isDoc ? 0 : sc.getBoundingClientRect().top;
  const cur = isDoc ? window.scrollY : sc.scrollTop;
  let best = null, bestLen = 1e9;
  for (const el of document.querySelectorAll('h1,h2,h3,h4,h5,button,a,label,summary,li,p,span,div,section')) {
    const t = (el.innerText || '').trim().toLowerCase();
    if (!t || t.length > 300 || !t.includes(needle)) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) continue;
    if (t.length < bestLen) { best = r; bestLen = t.length; }
  }
  return best ? best.top - base + cur : null;
}
"""

# Things worth showing on screen. "safe" = harmless to click in a demo. Anything that could buy, delete,
# send, sign up, log in or download is never clicked (hover only).
CANDIDATES_JS = r"""
() => {
  const DENY = /\b(delete|remove|buy|purchase|pay|payment|checkout|order|sign ?(in|up|out)|log ?(in|out)|register|subscribe|submit|send|upgrade|download|install|cancel|unsubscribe|share|post|publish|reset|donate|account|password|contact|clear|logout|trash|reject|decline)\b/i;
  const out = [], seen = new Set(), vh = innerHeight, vw = innerWidth;
  for (const el of document.querySelectorAll('button,[role=button],[role=tab],summary,a[href],input[type=checkbox],input[type=radio],select')) {
    const r = el.getBoundingClientRect();
    if (r.width < 28 || r.height < 18 || r.bottom < 40 || r.top > vh - 40 || r.right < 0 || r.left > vw) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || st.pointerEvents === 'none') continue;
    const text = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().slice(0, 40);
    const label = [text, el.getAttribute('aria-label'), el.id, el.name, typeof el.className === 'string' ? el.className : ''].join(' ');
    const tag = el.tagName.toLowerCase(), role = el.getAttribute('role') || '';
    let safe = tag === 'button' || role === 'button' || role === 'tab' || tag === 'summary' || tag === 'input';
    if (DENY.test(label)) safe = false;
    const form = el.closest('form');
    if (form && (el.type === 'submit' || form.querySelector('input[type=password],input[type=email]'))) safe = false;
    if (tag === 'a' && el.hasAttribute('download')) safe = false;
    const key = Math.round(r.left / 10) + ',' + Math.round(r.top / 10);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({x: r.left + r.width / 2, y: r.top + r.height / 2, text, tag, safe});
  }
  return out.slice(0, 12);
}
"""


# Animated ring around the thing the narration is talking about. It follows the element while scrolling.
HIGHLIGHT_JS = r"""
(txt) => {
  const needle = (txt || '').toLowerCase().trim();
  if (!needle) return false;
  let best = null, bestLen = 1e9;
  for (const el of document.querySelectorAll('h1,h2,h3,h4,h5,button,a,label,summary,li,p,span,div,section,img')) {
    const t = (el.innerText || el.alt || '').trim().toLowerCase();
    if (!t || t.length > 300 || !t.includes(needle)) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) continue;
    if (t.length < bestLen) { best = el; bestLen = t.length; }
  }
  if (!best) return false;
  const r0 = best.getBoundingClientRect();
  if (r0.width > innerWidth * 0.97 && r0.height > innerHeight * 0.45) return false;  // a whole section: skip
  const old = document.getElementById('__hl'); if (old) old.remove();
  const d = document.createElement('div');
  d.id = '__hl';
  d.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483645;border:4px solid #ff6a3d;border-radius:14px;' +
    'box-shadow:0 0 0 6px rgba(255,106,61,.25),0 0 28px rgba(255,106,61,.6)';
  document.documentElement.appendChild(d);
  const upd = () => {
    if (!document.getElementById('__hl')) return;
    const r = best.getBoundingClientRect(), pad = 8;
    d.style.left = (r.left - pad) + 'px'; d.style.top = (r.top - pad) + 'px';
    d.style.width = (r.width + 2 * pad) + 'px'; d.style.height = (r.height + 2 * pad) + 'px';
    requestAnimationFrame(upd);
  };
  upd();
  d.animate([{opacity: 0, transform: 'scale(1.18)'}, {opacity: 1, transform: 'scale(1)'}], {duration: 380, easing: 'ease-out'});
  d.animate([{boxShadow: '0 0 0 4px rgba(255,106,61,.2),0 0 16px rgba(255,106,61,.45)'},
             {boxShadow: '0 0 0 12px rgba(255,106,61,.05),0 0 36px rgba(255,106,61,.85)'}],
            {duration: 700, iterations: Infinity, direction: 'alternate', easing: 'ease-in-out'});
  return true;
}
"""

CLEAR_HIGHLIGHT_JS = "() => { const d = document.getElementById('__hl'); if (d) d.remove(); }"


class _Grabber:
    """Takes sharp screenshots of the page again and again and remembers when each one was taken."""

    def __init__(self, cdp, out_dir: Path, viewport: dict, scale: float):
        self.cdp, self.dir, self.n = cdp, Path(out_dir), 0
        self.params = {
            "format": "jpeg", "quality": 82, "optimizeForSpeed": True,
            "clip": {"x": 0, "y": 0, "width": viewport["width"], "height": viewport["height"], "scale": scale},
        }
        self.frames, self.last = [], None  # frames = [(wall-clock time, jpg path)]
        self.mx = self.my = 0.0  # where the on-screen cursor is

    def grab(self) -> float:
        t1 = time.time()
        # The clip is in page coordinates, so it has to follow the current scroll position.
        params = dict(self.params)
        try:
            vv = self.cdp.send("Page.getLayoutMetrics")["cssVisualViewport"]
            params["clip"] = dict(self.params["clip"], x=vv["pageX"], y=vv["pageY"])
        except Exception:
            pass
        data = base64.b64decode(self.cdp.send("Page.captureScreenshot", params)["data"])
        t2 = time.time()
        if data != self.last:  # unchanged picture = no new file, the previous one just stays on screen
            path = self.dir / f"{self.n:06d}.jpg"
            path.write_bytes(data)
            self.n += 1
            self.frames.append(((t1 + t2) / 2, path))
            self.last = data
        return t2 - t1

    def idle(self, page, ms: float):
        """Wait `ms` milliseconds while grabbing frames the whole time."""
        end = time.time() + ms / 1000.0
        while True:
            took = self.grab()
            left = end - time.time()
            if left <= 0:
                break
            page.wait_for_timeout(max(1, min(int(left * 1000), int((MIN_FRAME_GAP - took) * 1000))))


class Session:
    def __init__(self, url: str, layout: str = "phone"):
        self.url = url
        self.layout = layout
        self.profile = PROFILES[layout]
        self.height = 0

    def __enter__(self):
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(args=CHROME_ARGS)
        self._ctx = self._browser.new_context(**self.profile)
        self.page = self._ctx.new_page()
        return self

    def release(self):
        """Close the first page before recording so only one page uses memory."""
        try:
            self._ctx.close()
        except Exception:
            pass

    def __exit__(self, *exc):
        self._browser.close()
        self._pw.stop()

    # ---------- reading the page ----------

    def load(self) -> dict:
        """Load the page. Returns {'ok': bool, 'title', 'description', 'text', 'structure', 'height', 'status'}."""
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
        self._dismiss_consent(page)
        self._warm_up(page)
        text = page.evaluate("document.body ? document.body.innerText : ''") or ""
        text = re.sub(r"\s+", " ", text).strip()
        desc = page.evaluate(
            "(document.querySelector('meta[name=description]')||"
            "document.querySelector('meta[property=\"og:description\"]')||{}).content||''"
        )
        try:
            structure = page.evaluate(STRUCTURE_JS)
        except Exception:
            structure = []
        self.height = page.evaluate(
            "Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)"
        )
        return {
            "ok": status < 400 and len(text) >= 200,
            "status": status,
            "title": page.title(),
            "description": desc,
            "text": text[:6000],
            "structure": structure,
            "height": self.height,
            "viewport_height": self.profile["viewport"]["height"],
        }

    def _dismiss_consent(self, page):
        for sel in CONSENT_BUTTONS:
            try:
                btn = page.locator(sel).first
                if btn.is_visible(timeout=300):
                    btn.click(timeout=1000)
                    page.wait_for_timeout(400)
                    return
            except Exception:
                continue

    def _warm_up(self, page):
        """Scroll through once so lazy-loaded images appear, then return to top."""
        try:
            h = page.evaluate("document.documentElement.scrollHeight")
            step = self.profile["viewport"]["height"]
            y = 0
            while y < min(h, 12000):
                page.evaluate(f"window.scrollTo(0,{y})")
                page.wait_for_timeout(150)
                y += step
            page.evaluate("window.scrollTo(0,0)")
            page.wait_for_timeout(400)
        except Exception:
            pass

    def _capture(self, path: Path, clip: dict | None = None, jpeg: bool = False):
        """Screenshot that survives heavy/animated pages: Playwright first (animations frozen, short wait),
        then the browser's own capture call, which does not wait for the page to be 'stable'."""
        kw = dict(path=str(path), animations="disabled", timeout=12000)
        if jpeg:
            kw.update(type="jpeg", quality=90)
        if clip:
            kw.update(full_page=True, clip=clip)
        try:
            self.page.screenshot(**kw)
            return
        except Exception as e:
            print(f"    (screenshot is slow on this page: {e.__class__.__name__}, using the fast way)")
        import base64
        cdp = self.page.context.new_cdp_session(self.page)
        try:
            dsf = self.profile.get("device_scale_factor", 1)
            if not clip:  # the current screen, in page coordinates
                vp = self.profile["viewport"]
                clip = {"x": self.page.evaluate("scrollX"), "y": self.page.evaluate("scrollY"),
                        "width": vp["width"], "height": vp["height"]}
            params = {"format": "jpeg" if jpeg else "png", "captureBeyondViewport": True, "fromSurface": True}
            if jpeg:
                params["quality"] = 90
            params["clip"] = dict(clip, scale=dsf)
            data = cdp.send("Page.captureScreenshot", params)["data"]
        finally:
            try:
                cdp.detach()
            except Exception:
                pass
        Path(path).write_bytes(base64.b64decode(data))

    def screenshot_at(self, frac: float, path: Path) -> Path:
        """Scroll to a fraction (0 top .. 1 bottom) of the page and capture the viewport."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        vh = self.profile["viewport"]["height"]
        y = int(max(0, self.height - vh) * max(0.0, min(1.0, frac)))
        self.page.evaluate(f"window.scrollTo(0,{y})")
        self.page.wait_for_timeout(900)
        self._capture(path)
        return path

    def tall_shot(self, frac: float, path: Path, extra: float = 0.6) -> Path:
        """Screenshot of one screen plus `extra` screens below it (used to fake a smooth scroll, no recording)."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        vh = self.profile["viewport"]["height"]
        vw = self.profile["viewport"]["width"]
        want = int(vh * (1 + extra))
        y = int(max(0, self.height - vh) * max(0.0, min(1.0, frac)))
        y = max(0, min(y, self.height - want))
        self.page.evaluate(f"window.scrollTo(0,{y})")
        self.page.wait_for_timeout(900)
        h = max(vh, min(want, self.height - y))
        self._capture(path, clip={"x": 0, "y": y, "width": vw, "height": h}, jpeg=True)
        return path

    # ---------- recording a screen video ----------

    @staticmethod
    def _ev(page, js, arg=None, default=None):
        try:
            return page.evaluate(js, arg) if arg is not None else page.evaluate(js)
        except Exception:
            return default

    def record(self, scenes: list, durations: list, rec_dir: Path, interact: bool = True, animate: bool = True) -> dict:
        """Open the site again and act out every scene for its duration while grabbing frames.

        Returns {'frames': [(time, jpg path)], 'starts': [wall-clock time each scene begins],
                 'explain': {scene index: its own frames}}.
        """
        rec_dir = Path(rec_dir)
        if rec_dir.exists():
            shutil.rmtree(rec_dir)
        rec_dir.mkdir(parents=True)
        vp = self.profile["viewport"]
        prof = dict(self.profile)
        prof["device_scale_factor"] = REC_SCALE[self.layout]
        ctx = self._browser.new_context(**prof)
        try:
            ctx.add_init_script(INIT_JS)
            page = ctx.new_page()
            cap = _Grabber(ctx.new_cdp_session(page), rec_dir, vp, REC_SCALE[self.layout])
            page.on("dialog", lambda d: d.dismiss())
            ctx.on("page", lambda p: p.close())  # pop-ups / new tabs are closed at once
            page.goto(self.url, wait_until="domcontentloaded", timeout=30000)
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except PWTimeout:
                pass
            self._dismiss_consent(page)
            self._warm_up(page)
            self._ev(page, "window.__rs && window.__rs().scrollTo({top:0,behavior:'instant'})")
            cap.mx, cap.my = vp["width"] * 0.6, vp["height"] * 0.55
            page.mouse.move(cap.mx, cap.my)
            page.wait_for_timeout(500)

            starts, explain_frames, ectx = [], {}, None
            try:
                for idx, (sc, dur) in enumerate(zip(scenes, durations)):
                    starts.append(time.time())
                    if sc.get("type") == "explain" and sc.get("visual"):
                        try:
                            if ectx is None:  # the animated card has its own full-screen 9:16 "screen"
                                ectx = self._browser.new_context(viewport={"width": 540, "height": 960}, device_scale_factor=EXPLAIN_SCALE)
                            explain_frames[idx] = self._play_explainer(ectx, sc["visual"], dur, rec_dir / f"explain_{idx}")
                        except Exception:
                            explain_frames[idx] = None
                        continue
                    self._perform(page, cap, sc, dur, interact, animate)
            finally:
                if ectx is not None:
                    ectx.close()
        finally:
            ctx.close()
        if len(cap.frames) < 2:
            raise RuntimeError("the browser gave no usable frames")
        return {"frames": cap.frames, "starts": starts, "explain": explain_frames}

    def _play_explainer(self, ectx, visual: dict, dur: float, out_dir: Path) -> list:
        """Show the animated explainer card for `dur` seconds while grabbing frames."""
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        pg = ectx.new_page()
        try:
            cap = _Grabber(ectx.new_cdp_session(pg), out_dir, {"width": 540, "height": 960}, EXPLAIN_SCALE)
            end = time.time() + dur
            pg.set_content(explainer.build_html(visual, dur), wait_until="load")
            cap.grab()
            if end - time.time() > 0:
                cap.idle(pg, (end - time.time()) * 1000)
            return cap.frames
        finally:
            pg.close()

    def _metrics(self, page) -> dict:
        m = self._ev(page, METRICS_JS, default=None) or {}
        return {"top": m.get("top", 0), "height": m.get("height", 0), "view": m.get("view", 620)}

    def _scroll_to(self, page, cap, y, ms):
        """Smooth scroll to y; frames are grabbed while it moves."""
        ms = int(ms)
        if ms < 80:
            self._ev(page, SCROLL_TO_JS, [int(y), 0])
            cap.grab()
            return
        self._ev(page, SCROLL_START_JS, [int(y), ms])
        cap.idle(page, ms + 60)

    def _perform(self, page, cap, scene: dict, dur: float, interact: bool, animate: bool = True):
        """Show one scene on screen for exactly `dur` seconds."""
        end = time.time() + dur
        left = lambda: end - time.time()
        kind = scene.get("type", "demo")
        cap.grab()
        fy = None
        try:
            m = self._metrics(page)
            max_y = max(0, m["height"] - m["view"])
            if kind == "hook":
                y = 0
            else:
                fy = self._ev(page, FOCUS_JS, scene.get("focus") or "")
                y = (fy - m["view"] * 0.3) if fy is not None else max_y * float(scene.get("scroll", 0))
            y = max(0, min(max_y, y))
            self._scroll_to(page, cap, y, min(1500, dur * 350))
            if animate and kind != "hook" and fy is not None:
                self._ev(page, HIGHLIGHT_JS, scene.get("focus") or "")

            used, clicks_left = set(), (2 if interact and kind != "hook" else 0)
            while left() > 0.7:
                acted = False
                if interact and kind != "hook":
                    acted = self._interact_once(page, cap, used, clicks_left > 0)
                    if acted == "click":
                        clicks_left -= 1
                if not acted:
                    self._drift(page, cap, min(1200, left() * 700))
        except Exception:
            pass  # one odd page must not stop the whole reel
        if left() > 0:
            cap.idle(page, left() * 1000)
        self._ev(page, CLEAR_HIGHLIGHT_JS)

    def _drift(self, page, cap, ms):
        """Slow scroll so the picture is never frozen."""
        m = self._metrics(page)
        max_y = max(0, m["height"] - m["view"])
        if max_y < 10:
            cap.idle(page, ms)
            return
        step = min(240, m["view"] * 0.35)
        target = m["top"] + step if m["top"] + step <= max_y else max(0, m["top"] - step)
        self._scroll_to(page, cap, target, ms)

    def _glide(self, page, cap, x, y, ms=450):
        """Move the cursor smoothly (frames are grabbed on the way)."""
        n = max(3, int(ms / 40))
        x0, y0 = cap.mx, cap.my
        for i in range(1, n + 1):
            f = i / n
            f = f * f * (3 - 2 * f)
            page.mouse.move(x0 + (x - x0) * f, y0 + (y - y0) * f)
            cap.idle(page, ms / n)
        cap.mx, cap.my = x, y

    def _interact_once(self, page, cap, used: set, can_click: bool):
        """Move the cursor to the next interesting element; click it only if it is safe."""
        cands = self._ev(page, CANDIDATES_JS, default=[]) or []
        for c in cands:
            key = (c.get("text"), c.get("tag"))
            if key in used:
                continue
            used.add(key)
            self._glide(page, cap, c["x"], c["y"])
            cap.idle(page, 300)
            if can_click and c.get("safe"):
                before = page.url
                page.mouse.down()
                cap.idle(page, 130)
                page.mouse.up()
                cap.idle(page, 800)
                if page.url.split("#")[0] != before.split("#")[0]:
                    try:
                        page.go_back(wait_until="domcontentloaded", timeout=8000)
                        cap.idle(page, 500)
                    except Exception:
                        pass
                return "click"
            return "hover"
        return None
