"""Runs the whole agent in a background thread so the web page can start it and watch progress."""
import contextlib
import io
import threading
import time

from . import config, discover, pipeline

MAX_LOG_LINES = 400


class _LogWriter(io.TextIOBase):
    """Turns print() output into log lines the web page can show."""

    def __init__(self, runner):
        self.runner = runner
        self.buf = ""

    def write(self, s):
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.runner._add(line.rstrip())
        return len(s)


class Runner:
    def __init__(self):
        self._lock = threading.Lock()
        self.state = "idle"  # idle | running | done | error
        self.log = []
        self.started = None
        self.finished = None
        self.made = []
        self.error = None
        self.count = 1

    def _add(self, line: str):
        self.log.append(line)
        if len(self.log) > MAX_LOG_LINES:
            del self.log[: len(self.log) - MAX_LOG_LINES]

    def snapshot(self) -> dict:
        end = self.finished or time.time()
        return {
            "state": self.state,
            "log": list(self.log),
            "elapsed": int(end - self.started) if self.started else 0,
            "made": list(self.made),
            "count": self.count,
            "error": self.error,
        }

    def start(self, topic=None, count=1, layout="phone", voice=True) -> bool:
        """Returns False if a job is already running."""
        with self._lock:
            if self.state == "running":
                return False
            self.state = "running"
            self.log, self.made, self.error = [], [], None
            self.started, self.finished = time.time(), None
            self.count = count
        threading.Thread(
            target=self._run, args=(topic, count, layout, voice), daemon=True
        ).start()
        return True

    def _run(self, topic, count, layout, voice):
        try:
            with contextlib.redirect_stdout(_LogWriter(self)):
                print("Searching for interesting apps and sites...")
                found = discover.gather()
                print(f"{len(found)} candidates. Asking AI to pick the best...")
                cands = discover.pick(found, topic, n=max(3, count * 3))
                if not cands:
                    raise RuntimeError("No candidates found. Check your internet connection.")
                for c in cands:
                    print(f"  - {c['url']}  ({c.get('reason', '')})")

                for cand in cands:
                    if len(self.made) >= count:
                        break
                    try:
                        out = pipeline.make_reel(cand, layout, voice, config.DEFAULT_VOICE, None)
                    except Exception as e:  # one bad site must not stop the whole run
                        print(f"  failed on this site: {e.__class__.__name__}: {str(e)[:200]}")
                        continue
                    if out:
                        self.made.append(out.name)
                if not self.made:
                    raise RuntimeError("Could not make a reel from any candidate. See the log above.")
            self.state = "done"
        except BaseException as e:  # includes SystemExit raised for a missing AI key
            self.error = str(e) or e.__class__.__name__
            self._add(f"ERROR: {self.error}")
            self.state = "error"
        finally:
            self.finished = time.time()


runner = Runner()
