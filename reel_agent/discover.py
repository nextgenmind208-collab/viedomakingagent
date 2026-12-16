"""Find candidate apps/websites from public sources and let Claude pick the best ones."""
import json
import time
from urllib.parse import urlparse

import requests

from . import config
from .llm import ask_json

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; reel-agent/1.0)"}

# Pages that make boring reels (repos, social posts, articles, app stores...).
SKIP_DOMAINS = {
    "github.com", "gitlab.com", "youtube.com", "youtu.be", "twitter.com", "x.com",
    "reddit.com", "redd.it", "medium.com", "arxiv.org", "linkedin.com",
    "news.ycombinator.com", "wikipedia.org", "apps.apple.com", "play.google.com",
    "substack.com", "facebook.com", "instagram.com", "imgur.com", "t.me", "discord.gg",
}


def _domain(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _skippable(url: str) -> bool:
    d = _domain(url)
    if not d:
        return True
    return any(d == s or d.endswith("." + s) for s in SKIP_DOMAINS)


# ---------- history (so the same app is never picked twice) ----------

def load_history() -> list:
    if config.HISTORY_FILE.exists():
        try:
            return json.loads(config.HISTORY_FILE.read_text())
        except json.JSONDecodeError:
            return []
    return []


def add_to_history(url: str, name: str) -> None:
    hist = load_history()
    hist.append({"url": url, "domain": _domain(url), "name": name, "date": time.strftime("%Y-%m-%d")})
    config.HISTORY_FILE.write_text(json.dumps(hist, indent=2))


# ---------- sources ----------

def from_hacker_news(days: int = 7, min_points: int = 20) -> list:
    since = int(time.time()) - days * 86400
    r = requests.get(
        "https://hn.algolia.com/api/v1/search",
        params={
            "tags": "show_hn",
            "numericFilters": f"created_at_i>{since},points>{min_points}",
            "hitsPerPage": 50,
        },
        headers=HEADERS,
        timeout=20,
    )
    r.raise_for_status()
    out = []
    for h in r.json().get("hits", []):
        url = h.get("url")
        if not url:
            continue
        title = (h.get("title") or "").replace("Show HN:", "").strip()
        out.append({"title": title, "url": url, "source": "Hacker News (Show HN)", "score": h.get("points") or 0})
    return out


def from_reddit(sub: str, period: str = "week", limit: int = 30) -> list:
    r = requests.get(
        f"https://www.reddit.com/r/{sub}/top.json",
        params={"t": period, "limit": limit},
        headers=HEADERS,
        timeout=20,
    )
    r.raise_for_status()
    out = []
    for child in r.json()["data"]["children"]:
        d = child["data"]
        if d.get("is_self"):
            continue
        url = d.get("url_overridden_by_dest") or d.get("url")
        if not url:
            continue
        out.append({"title": d.get("title", ""), "url": url, "source": f"r/{sub}", "score": d.get("score", 0)})
    return out


SOURCES = [
    ("Hacker News", from_hacker_news),
    ("r/InternetIsBeautiful", lambda: from_reddit("InternetIsBeautiful")),
    ("r/SideProject", lambda: from_reddit("SideProject")),
]


def gather() -> list:
    """Collect candidates from every source; a failing source is skipped, not fatal."""
    seen_domains = {h["domain"] for h in load_history()}
    cands, domains = [], set()
    for name, fn in SOURCES:
        try:
            found = fn()
            print(f"  {name}: {len(found)} items")
        except Exception as e:  # network errors, rate limits, blocked by site
            print(f"  {name}: skipped ({e.__class__.__name__}: {e})")
            continue
        for c in found:
            d = _domain(c["url"])
            if _skippable(c["url"]) or d in seen_domains or d in domains:
                continue
            domains.add(d)
            cands.append(c)
    cands.sort(key=lambda c: c["score"], reverse=True)
    return cands[:40]


# ---------- Claude picks ----------

PICK_SYSTEM = """You curate apps and websites for a short-form "cool tools" video channel.
Pick the ones that are visual, understandable in 10 seconds, genuinely useful or fun, and that work
in a browser WITHOUT login. Avoid: crypto or get-rich schemes, adult content, anything that looks
like a scam or tracker, developer libraries, docs, blog posts, news articles, and products that need
sign-up before showing any value."""


def pick(cands: list, topic: str | None = None, n: int = 3) -> list:
    if not cands:
        return []
    listing = [
        {"index": i, "title": c["title"], "url": c["url"], "source": c["source"], "score": c["score"]}
        for i, c in enumerate(cands)
    ]
    user = (
        f"Preferred topic: {topic or 'anything interesting'}\n\n"
        f"Candidates:\n{json.dumps(listing, indent=1)}\n\n"
        f"Choose up to {n}, best first. Reply with JSON only:\n"
        '{"picks": [{"index": 0, "reason": "one short sentence"}]}'
    )
    data = ask_json(PICK_SYSTEM, user, max_tokens=800)
    chosen = []
    for p in data.get("picks", []):
        i = p.get("index")
        if isinstance(i, int) and 0 <= i < len(cands):
            c = dict(cands[i])
            c["reason"] = p.get("reason", "")
            chosen.append(c)
    return chosen
