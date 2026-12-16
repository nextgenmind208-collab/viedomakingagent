"""AI text access with automatic fallback.

Providers are tried in order (default: Gemini -> Groq -> Claude). Only providers whose key is set
in .env are used. If a call fails (rate limit, quota, outage, bad JSON), the next model or
provider is tried automatically.
"""
import json
import os

import requests

from . import config

TIMEOUT = 90


def _csv(name: str, default: str) -> list:
    return [m.strip() for m in os.getenv(name, default).split(",") if m.strip()]


def _check(r: requests.Response):
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")


# ---------- providers (plain REST, no SDKs needed) ----------

def _gemini(model, system, user, max_tokens):
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"], "Content-Type": "application/json"},
        json={
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "maxOutputTokens": max(max_tokens, 4096),  # thinking models spend part of this
                "temperature": 0.7,
                "responseMimeType": "application/json",
            },
        },
        timeout=TIMEOUT,
    )
    _check(r)
    parts = r.json()["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def _groq(model, system, user, max_tokens):
    r = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},
        json={
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max(max_tokens, 4000),  # reasoning models spend part of this
            "temperature": 0.7,
            "response_format": {"type": "json_object"},
        },
        timeout=TIMEOUT,
    )
    _check(r)
    return r.json()["choices"][0]["message"]["content"] or ""


def _claude(model, system, user, max_tokens):
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": os.environ["ANTHROPIC_API_KEY"],
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={"model": model, "max_tokens": max_tokens, "system": system,
              "messages": [{"role": "user", "content": user}]},
        timeout=TIMEOUT,
    )
    _check(r)
    return "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")


PROVIDERS = {
    # name: (key env var, function, models env var, default models in order of preference)
    "gemini": ("GEMINI_API_KEY", _gemini, "GEMINI_MODELS",
               "gemini-3.5-flash-lite,gemini-3.8-flash,gemini-3.1-flash-lite"),
    "groq": ("GROQ_API_KEY", _groq, "GROQ_MODELS", "openai/gpt-oss-120b,openai/gpt-oss-20b"),
    "claude": ("ANTHROPIC_API_KEY", _claude, "CLAUDE_MODELS", config.MODEL),
}


def _attempts() -> list:
    out = []
    for name in _csv("LLM_ORDER", "gemini,groq,claude"):
        if name not in PROVIDERS:
            continue
        key_var, fn, models_var, default_models = PROVIDERS[name]
        if not os.getenv(key_var):
            continue
        for model in _csv(models_var, default_models):
            out.append((name, model, fn))
    return out


# ---------- JSON helpers ----------

def extract_json(text: str):
    """Pull the first JSON object or array out of a model reply."""
    text = text.strip()
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        raise ValueError("No JSON found in model reply")
    start = min(starts)
    closer = "}" if text[start] == "{" else "]"
    end = text.rfind(closer)
    if end <= start:
        raise ValueError("Unterminated JSON in model reply")
    return json.loads(text[start : end + 1])


def ask_json(system: str, user: str, max_tokens: int = 3000):
    attempts = _attempts()
    if not attempts:
        raise SystemExit(
            "No AI key found. Put GEMINI_API_KEY and/or GROQ_API_KEY (or ANTHROPIC_API_KEY) in the .env file."
        )
    errors = []
    for provider, model, fn in attempts:
        prompt = user
        for _ in range(2):  # one retry on the same model if the reply is not valid JSON
            try:
                data = extract_json(fn(model, system, prompt, max_tokens))
                print(f"    (AI used: {provider} / {model})")
                return data
            except (ValueError, json.JSONDecodeError) as e:
                errors.append(f"{provider}/{model}: bad JSON ({e})")
                prompt = user + "\n\nYour previous reply was not valid JSON. Reply with JSON only."
            except Exception as e:
                errors.append(f"{provider}/{model}: {str(e)[:200]}")
                break  # go to the next model / provider
        print(f"    ({provider}/{model} failed, trying next...)")
    raise RuntimeError("All AI providers failed:\n  " + "\n  ".join(errors))
