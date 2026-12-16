#!/usr/bin/env python3
"""Reel agent: find a cool app/website, make a vertical reel, write the description + hashtags.

It never posts anything. You upload the video yourself.
"""
import argparse
from pathlib import Path

from reel_agent import config, discover, pipeline


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--topic", help='What to look for, e.g. "AI tools", "productivity", "fun websites"')
    ap.add_argument("--url", help="Skip discovery and make a reel for this site")
    ap.add_argument("--count", type=int, default=1, help="How many reels to make (default 1)")
    ap.add_argument("--layout", choices=["phone", "desktop"], default="phone",
                    help="phone = mobile site view (default), desktop = wide site as a card")
    ap.add_argument("--no-voice", action="store_true", help="Text-only reel, no voiceover")
    ap.add_argument("--voice", default=config.DEFAULT_VOICE,
                    help="edge-tts voice, e.g. en-IN-NeerjaNeural, en-US-AriaNeural, en-IN-PrabhatNeural")
    ap.add_argument("--music", type=Path, help="Optional background music file (use music you have rights to)")
    args = ap.parse_args()

    if args.url:
        candidates = [{"title": args.url, "url": args.url, "source": "manual", "score": 0}]
    else:
        print("Searching for interesting apps and sites...")
        found = discover.gather()
        print(f"{len(found)} candidates. Asking AI to pick the best...")
        candidates = discover.pick(found, args.topic, n=max(3, args.count * 3))
        for c in candidates:
            print(f"  - {c['url']}  ({c.get('reason', '')})")
        if not candidates:
            raise SystemExit("No candidates found. Try --url, or check your internet connection.")

    made = 0
    for cand in candidates:
        if made >= args.count:
            break
        out = pipeline.make_reel(cand, args.layout, not args.no_voice, args.voice, args.music)
        if out:
            made += 1
    if made == 0:
        raise SystemExit("Could not make a reel from any candidate.")
    print(f"\nFinished {made} reel(s). Look in: {config.OUTPUT_DIR}/")


if __name__ == "__main__":
    main()
