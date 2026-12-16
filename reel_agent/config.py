"""Settings, read from environment variables or a .env file."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass

MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "output"))
HISTORY_FILE = Path(os.getenv("HISTORY_FILE", "history.json"))
DEFAULT_VOICE = os.getenv("TTS_VOICE", "en-IN-NeerjaNeural")
