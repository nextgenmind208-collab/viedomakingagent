#!/usr/bin/env python3
"""Local web page for the reel agent.  Run:  python app.py   then open http://127.0.0.1:5000"""
import hmac
import json
import os
import re
import threading
import webbrowser
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_file, send_from_directory

from reel_agent import config
from reel_agent.runner import runner

WEB_DIR = Path(__file__).parent / "web"
ALLOWED_FILES = {"reel.mp4", "cover.png", "post.txt"}
FOLDER_RE = re.compile(r"^[A-Za-z0-9._-]+$")

app = Flask(__name__, static_folder=None)

# ---- access protection (needed when the page is hosted online) ----
# On Render, PORT is always set. Without ACCESS_PASSWORD the page refuses to work, so a public link
# can never burn your AI quota. Locally (no PORT) there is no password unless you set one.
HOSTED = bool(os.getenv("PORT"))


@app.get("/healthz")
def healthz():
    return "ok"


@app.before_request
def require_password():
    if request.path == "/healthz":
        return None
    password = os.getenv("ACCESS_PASSWORD", "")
    if not password:
        if HOSTED:
            return ("Set the ACCESS_PASSWORD environment variable, then reload.", 503)
        return None
    auth = request.authorization
    if auth and auth.password is not None and hmac.compare_digest(
        auth.password.encode(), password.encode()
    ):
        return None
    return Response("Password needed.", 401, {"WWW-Authenticate": 'Basic realm="Reel Agent"'})


@app.get("/")
def index():
    return send_file(WEB_DIR / "index.html")


@app.post("/api/generate")
def generate():
    body = request.get_json(silent=True) or {}
    topic = (body.get("topic") or "").strip()[:80] or None
    layout = body.get("layout") if body.get("layout") in ("phone", "desktop") else "phone"
    try:
        count = max(1, min(3, int(body.get("count", 1))))
    except (TypeError, ValueError):
        count = 1
    voice = bool(body.get("voice", True))
    if not runner.start(topic, count, layout, voice):
        return jsonify({"error": "A reel is already being made. Please wait."}), 409
    return jsonify({"ok": True})


@app.get("/api/status")
def status():
    return jsonify(runner.snapshot())


@app.get("/api/reels")
def reels():
    out = []
    root = config.OUTPUT_DIR
    if root.exists():
        for d in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not (d / "reel.mp4").exists() or not FOLDER_RE.match(d.name):
                continue
            try:
                script = json.loads((d / "script.json").read_text())
            except (OSError, json.JSONDecodeError):
                script = {}
            out.append(
                {
                    "folder": d.name,
                    "app_name": script.get("app_name", d.name),
                    "url": script.get("url", ""),
                    "one_liner": script.get("one_liner", ""),
                    "youtube_title": script.get("youtube_title", ""),
                    "youtube_description": script.get("youtube_description", ""),
                    "instagram_caption": script.get("instagram_caption", ""),
                    "hashtags_youtube": script.get("hashtags_youtube", []),
                    "hashtags_instagram": script.get("hashtags_instagram", []),
                }
            )
    return jsonify(out[:30])


@app.get("/files/<folder>/<name>")
def files(folder, name):
    if not FOLDER_RE.match(folder) or name not in ALLOWED_FILES:
        abort(404)
    download = request.args.get("download") == "1"
    return send_from_directory(
        config.OUTPUT_DIR.resolve(), f"{folder}/{name}", as_attachment=download,
        download_name=f"{folder}-{name}" if download else None,
    )


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5000"))
    if host != "127.0.0.1":
        print("WARNING: this page has no password. Only expose it on a network you trust.")
    if host == "127.0.0.1":
        threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    print(f"Reel agent page: http://{host}:{port}   (Ctrl+C to stop)")
    app.run(host=host, port=port, debug=False, threaded=True)
