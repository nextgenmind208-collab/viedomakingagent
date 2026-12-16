# Reel Agent

Finds an interesting app or website, records it, writes a short script, adds a voiceover, and
produces a vertical 1080x1920 reel plus a ready-to-paste description and hashtags for
Instagram and YouTube Shorts. **It never posts anything.** You upload the video yourself.

## What it does

1. **Discover** - collects new apps/sites from Hacker News "Show HN", r/InternetIsBeautiful and
   r/SideProject, drops ones it has already used, and asks the AI to pick the best.
2. **Check** - opens the site in a headless browser. If it fails to load or has almost no content, it moves on to the next pick.
3. **Script** - the AI writes a hook, demo scenes and outro using only what is on the page.
4. **Capture** - screenshots at the scroll positions the AI chose.
5. **Edit** - blurred background, screenshot card, big captions, slow zoom, voiceover.
6. **Output** - for each reel a folder in `output/`:

```
output/2026-12-15_example-com/
  reel.mp4     <- upload this
  cover.png    <- optional thumbnail
  post.txt     <- title, descriptions, hashtags for YouTube and Instagram
  script.json  <- the full script
  shots/       <- raw screenshots
```

## AI keys and automatic fallback

Put your keys in the `.env` file (copy `.env.example` if it does not exist yet):

```
GEMINI_API_KEY=...
GROQ_API_KEY=...
LLM_ORDER=gemini,groq,claude
```

The agent tries Gemini first. If that fails (rate limit, quota, outage, broken reply), it tries the next
Gemini model, then Groq, then Claude if you added a key. The console shows which one answered.
Only providers with a key are used. Everything else (voice, video, screenshots) is free and needs no key.

## Run it on your own computer (recommended)

You need Python 3.10+ and ffmpeg.

```bash
# ffmpeg: Windows: winget install ffmpeg | macOS: brew install ffmpeg | Ubuntu: sudo apt install ffmpeg
pip install -r requirements.txt
playwright install chromium
```

### Option A: the web page (easiest)

```bash
python app.py
```

Your browser opens http://127.0.0.1:5000. Press **Generate reel** and wait 1-3 minutes. The agent picks
the app by itself. When it finishes you see the video, copy buttons for the YouTube title, YouTube
description and Instagram caption (hashtags included), and a **Download video** button.
Old reels stay on the page after a restart. The topic box is optional: leave it empty and the agent chooses.

### Option B: command line

```bash
python main.py
```

Examples:

```bash
python main.py                              # find something and make one reel
python main.py --topic "AI tools"           # steer the search
python main.py --count 3                    # make 3 reels, each from a different app
python main.py --url https://example.com    # make a reel for a specific site
python main.py --layout desktop             # for sites that look better wide
python main.py --no-voice                   # text-only reel
python main.py --voice en-US-AriaNeural     # other voice (default en-IN-NeerjaNeural)
python main.py --music song.mp3             # quiet background music (use music you own)
```

## Deploy on Render (no install on your computer)

The project includes a `Dockerfile` (Chromium + ffmpeg inside) and a `render.yaml`.

1. Create a **private** GitHub repository and upload these files. Do **not** upload `.env` (it is in `.gitignore`).
2. On render.com: **New +** -> **Blueprint** -> pick that repository. Render reads `render.yaml`.
3. When asked, fill the three secrets:
   - `GEMINI_API_KEY` and `GROQ_API_KEY`: your keys (create fresh ones if the old ones were ever shared in a chat)
   - `ACCESS_PASSWORD`: any password you choose. Without it the page refuses to open, so strangers cannot use your AI quota.
4. Press **Apply** and wait for the first build (several minutes: it downloads the Chromium image).
5. Open the `https://....onrender.com` link. Your browser asks for a password: type any name and your `ACCESS_PASSWORD`.
6. Press **Generate reel**, then download the video from the page.

Things to know about Render's free plan:
- The service sleeps after 15 minutes without visitors and takes about a minute to wake up.
- Files are deleted on every restart or sleep. **Download each video right after it is made.**
- Free web services get 750 instance hours per month, and Render may restart them at any time.
- Making a video needs a fair amount of memory. If the free instance runs out of memory (the page shows an error or the
  service restarts while making a reel), move the service to a paid instance with more memory in the Render dashboard.
- Reddit and some sites block cloud IPs more than home internet. If Reddit is skipped, Hacker News is still used.
- Do not set `ACCESS_PASSWORD` to something easy: anyone with the link and the password can use your AI quota.

## Before you post

- Watch the reel once and check every claim against the real site. The AI is told to use only the page text, but you are the final check.
- Instagram captions do not make links clickable, so use the link in bio or a comment.
- Trending audio is best added inside the Instagram/YouTube app when you upload.

## Security

- Never share `.env` or upload it to GitHub (`.gitignore` already excludes it).
- If a key was ever pasted somewhere public or in a chat, delete it and create a new one in the provider's dashboard.

## Notes and limits

- Sites that need login, block headless browsers, or load everything late can give weak screenshots. Check `shots/` if a reel looks off.
- Reddit sometimes blocks automated requests; that source is then skipped and the others still work.
- Free AI tiers have daily limits. One reel uses only 2 requests.
- To change the style edit `reel_agent/frames.py` and `reel_agent/video.py`. To change the script tone edit the prompt in `reel_agent/scriptwriter.py`.
