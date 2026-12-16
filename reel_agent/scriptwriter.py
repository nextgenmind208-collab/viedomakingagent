"""Ask Claude to write the reel script, captions and hashtags, grounded in the page text."""
import json

from .llm import ask_json

SYSTEM = """You write scripts for 25-40 second vertical "cool app / website" Reels and YouTube Shorts.

Rules:
- Use ONLY facts visible in the provided page text. Never invent features, numbers, prices, user counts
  or awards. If you are unsure about something, leave it out.
- Spoken style: casual, energetic, plain words, short sentences. No emoji. No cliches like "game changer".
- Structure: scene 1 is the hook (curiosity-driven, under 12 words, type "hook"). Then 3-5 demo scenes
  (type "demo"), each showing ONE feature or benefit, in the order they appear on the page. The last scene
  is the outro (type "outro") naming the app and saying the link is in the description.
- Each scene has:
    "narration": 8-16 spoken words
    "on_screen_text": at most 7 words, no emoji, no quotation marks
    "scroll": number from 0.0 (top of page) to 1.0 (bottom) saying where on the page the screenshot should
              be taken. The page text is in page order, so a feature mentioned about 40% of the way through
              the text is near scroll 0.4. Hook and outro use 0.
- Total narration 60-90 words.
- Do not mention pricing unless the page states it. Do not make health, money or legal claims.

Reply with JSON only:
{
 "app_name": "...",
 "one_liner": "what it does in one sentence",
 "scenes": [{"type": "hook", "narration": "...", "on_screen_text": "...", "scroll": 0}, ...],
 "youtube_title": "under 70 characters",
 "youtube_description": "2-3 short sentences about the app, no hashtags, no link",
 "instagram_caption": "hook line, 2-3 short sentences, a call to action to save/share, no hashtags, no link",
 "hashtags_instagram": ["8 to 12 tags mixing niche and broad, with # prefix"],
 "hashtags_youtube": ["3 to 5 tags with # prefix, including #Shorts"]
}"""


def write_script(url: str, info: dict, cand: dict | None = None) -> dict:
    user = (
        f"URL: {url}\n"
        f"Page title: {info.get('title', '')}\n"
        f"Meta description: {info.get('description', '')}\n"
        f"Found via: {(cand or {}).get('source', 'manual')} - {(cand or {}).get('title', '')}\n\n"
        f"Page text (in page order, truncated):\n{info['text']}"
    )
    data = ask_json(SYSTEM, user, max_tokens=2500)
    return _normalise(data, info)


def _tag_list(tags, extra=()):
    out = []
    for t in list(tags or []) + list(extra):
        t = str(t).strip().replace(" ", "")
        if not t:
            continue
        if not t.startswith("#"):
            t = "#" + t
        if t.lower() not in [x.lower() for x in out]:
            out.append(t)
    return out


def _normalise(data: dict, info: dict) -> dict:
    scenes = []
    for s in data.get("scenes", []):
        narr = str(s.get("narration", "")).strip()
        if not narr:
            continue
        try:
            scroll = float(s.get("scroll", 0))
        except (TypeError, ValueError):
            scroll = 0.0
        scenes.append(
            {
                "type": s.get("type", "demo"),
                "narration": narr,
                "on_screen_text": str(s.get("on_screen_text", "")).strip(),
                "scroll": max(0.0, min(1.0, scroll)),
            }
        )
    if len(scenes) < 3:
        raise RuntimeError("Script came back with too few scenes: " + json.dumps(data)[:300])

    scenes[0]["type"], scenes[0]["scroll"] = "hook", 0.0
    if scenes[-1]["type"] != "outro":
        scenes.append(
            {
                "type": "outro",
                "narration": f"That's {data.get('app_name', 'this app')}. Link is in the description.",
                "on_screen_text": "Link in description",
                "scroll": 0.0,
            }
        )
    scenes[-1]["scroll"] = 0.0
    data["scenes"] = scenes
    data["app_name"] = data.get("app_name") or info.get("title", "App")
    data["hashtags_instagram"] = _tag_list(data.get("hashtags_instagram"))[:15]
    data["hashtags_youtube"] = _tag_list(data.get("hashtags_youtube"), extra=["#Shorts"])[:5]
    return data
