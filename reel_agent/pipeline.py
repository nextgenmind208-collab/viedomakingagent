"""End to end: one app URL in, reel.mp4 + post.txt out. Nothing is ever posted."""
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from . import config, discover, frames, page, scriptwriter, video, voice


def _slug(url: str) -> str:
    host = urlparse(url).netloc.lower().removeprefix("www.")
    return re.sub(r"[^a-z0-9]+", "-", host).strip("-") or "app"


def write_post_text(script: dict, url: str, path: Path):
    yt_tags = " ".join(script["hashtags_youtube"])
    ig_tags = " ".join(script["hashtags_instagram"])
    text = f"""APP: {script['app_name']}
LINK: {url}
WHAT IT IS: {script.get('one_liner', '')}

==================== YOUTUBE SHORTS ====================
TITLE:
{script.get('youtube_title', script['app_name'])}

DESCRIPTION (paste as is):
{script.get('youtube_description', '')}

Try it: {url}

{yt_tags}

(YouTube shows the first 3 hashtags above the title.)

==================== INSTAGRAM REEL ====================
CAPTION (paste as is):
{script.get('instagram_caption', '')}

Link in bio / first comment: {url}

{ig_tags}

(Links in Instagram captions are not clickable. Put the link in your bio, a comment, or a story.)

==================== BEFORE YOU POST ====================
- Watch the reel once and check every claim against the real site.
- If you add trending audio inside Instagram/YouTube, lower or remove the voiceover music mix as you prefer.
"""
    path.write_text(text)


def make_reel(cand: dict, layout: str, use_voice: bool, voice_name: str, music: Path | None):
    url = cand["url"]
    out_dir = config.OUTPUT_DIR / f"{time.strftime('%Y-%m-%d')}_{_slug(url)}"
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)

    print(f"\n=== {url} ===")
    with page.Session(url, layout) as s:
        print("  loading site...")
        info = s.load()
        if not info.get("ok"):
            print(f"  skipped: could not load properly ({info.get('error') or info.get('status')}, "
                  f"{len(info.get('text', ''))} chars of text)")
            return None

        print("  writing script with AI...")
        script = scriptwriter.write_script(url, info, cand)

        print("  capturing screenshots...")
        shots = []
        for i, sc in enumerate(script["scenes"]):
            shots.append(s.screenshot_at(sc["scroll"], out_dir / "shots" / f"{i:02d}.png"))

    domain = urlparse(url).netloc.removeprefix("www.")
    clips = []
    for i, (sc, shot) in enumerate(zip(script["scenes"], shots)):
        frame = frames.make_frame(
            shot, sc["on_screen_text"], sc["type"], layout,
            work / f"frame_{i:02d}.png", app_name=script["app_name"], domain=domain,
        )
        audio, dur = None, max(2.5, len(sc["narration"].split()) * 0.38)
        if use_voice:
            print(f"  voiceover {i + 1}/{len(shots)}")
            audio = voice.synth(sc["narration"], work / f"voice_{i:02d}.mp3", voice_name)
            dur = voice.duration(audio) + 0.4
        clips.append((frame, audio, dur))

    print("  editing video...")
    reel = video.build(clips, out_dir / "reel.mp4", work, music)
    (out_dir / "cover.png").write_bytes(Path(clips[0][0]).read_bytes())
    script["url"] = url
    (out_dir / "script.json").write_text(json.dumps(script, indent=2))
    write_post_text(script, url, out_dir / "post.txt")
    discover.add_to_history(url, script["app_name"])

    total = sum(c[2] for c in clips)
    print(f"  done: {reel}  (~{total:.0f}s)\n  post text: {out_dir / 'post.txt'}")
    return out_dir
