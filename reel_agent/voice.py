"""Text-to-speech (free Microsoft Edge voices via edge-tts) and audio helpers."""
import asyncio
import subprocess
from pathlib import Path


def synth(text: str, path: Path, voice: str, rate: str = "+5%") -> Path:
    try:
        import edge_tts
    except ImportError:
        raise SystemExit("edge-tts is not installed. Run: pip install -r requirements.txt")

    async def _go():
        await edge_tts.Communicate(text, voice, rate=rate).save(str(path))

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    asyncio.run(_go())
    return Path(path)


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return float(out)
