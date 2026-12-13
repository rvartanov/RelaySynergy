"""Owner choices for speech and agent connections, from fixed lists only.

Every field has a closed list of values. Nothing here is a secret, an address
or a free command. Stored atomically in STATE_DIR/preferences.json (0600).
"""

import json
import logging
import os
import tempfile
import threading
from pathlib import Path

log = logging.getLogger("uvicorn.error")
env = os.getenv

WHISPER_SIZES = {
    # name: (approximate download, relative speed hint)
    "tiny": ("75 MB", "fastest"),
    "base": ("145 MB", "fast"),
    "small": ("480 MB", "balanced"),
    "medium": ("1.5 GB", "slow"),
    "large-v3": ("3 GB", "slowest"),
}
OPENAI_STT = ("gpt-4o-mini-transcribe", "gpt-4o-transcribe", "whisper-1")
OPENAI_TTS = ("gpt-4o-mini-tts", "tts-1", "tts-1-hd")
OPENAI_REALTIME = ("gpt-realtime", "gpt-realtime-mini")
PIPER_SPEED = {"slow": "1.2", "normal": "1.0", "fast": "0.85"}


def muse_chats():
    names = [c.strip() for c in (env("MUSE_CHATS") or "").split(",") if c.strip()]
    default = env("MUSE_CHAT") or "Main chat"
    return list(dict.fromkeys([default, *names]))[:16]


def schema():
    """service -> field -> (default, allowed values)."""
    return {
        "whisper": {"model": (env("WHISPER_MODEL", "base"), tuple(WHISPER_SIZES))},
        "openai": {
            "stt_model": ("gpt-4o-mini-transcribe", OPENAI_STT),
            "tts_model": ("gpt-4o-mini-tts", OPENAI_TTS),
            "realtime_model": (env("OPENAI_REALTIME_MODEL", "gpt-realtime"), OPENAI_REALTIME),
        },
        "piper": {"speed": ("normal", tuple(PIPER_SPEED))},
        "muse": {
            "via": ("mcp" if env("MUSE_MCP_URL") else "sdk", ("mcp", "sdk")),
            "chat": (muse_chats()[0], tuple(muse_chats())),
        },
    }


class Prefs:
    def __init__(self):
        self.path = None
        self.values = {}
        self.downloads = {}  # whisper size -> "running" | "failed"
        self.lock = threading.Lock()

    def load(self, path):
        self.path = Path(path)
        if not self.path.exists():
            return
        if self.path.parent.stat().st_mode & 0o077 or self.path.is_symlink():
            raise ValueError("Preferences storage must be private")
        if self.path.stat().st_size > 16384:
            raise ValueError("Invalid preferences file")
        data = json.loads(self.path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError("Invalid preferences file")
        allowed = schema()
        for service, fields in data.items():
            if service not in allowed or not isinstance(fields, dict):
                continue
            for field, value in fields.items():
                # A value that is no longer offered (e.g. a removed chat) is dropped.
                if field in allowed[service] and value in allowed[service][field][1]:
                    self.values.setdefault(service, {})[field] = value

    def get(self, service, field):
        default, allowed = schema()[service][field]
        value = self.values.get(service, {}).get(field, default)
        return value if value in allowed else default

    def set(self, service, field, value):
        allowed = schema()
        if service not in allowed or field not in allowed[service]:
            raise KeyError(field)
        if value not in allowed[service][field][1]:
            raise ValueError("Value not offered")
        updated = {**self.values, service: {**self.values.get(service, {}), field: value}}
        if self.path is not None:
            self._save(updated)
        self.values = updated

    def _save(self, values):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.path.parent.stat().st_mode & 0o077 or self.path.is_symlink():
            raise ValueError("Preferences storage must be private")
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as file:
            tmp = Path(file.name)
            try:
                os.chmod(tmp, 0o600)
                file.write(json.dumps(values).encode())
                file.flush()
                os.fsync(file.fileno())
                os.replace(tmp, self.path)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise


prefs = Prefs()


def whisper_installed(size):
    """True if the faster-whisper model is in the local Hugging Face cache."""
    home = Path(env("HF_HUB_CACHE") or Path(env("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub")
    folder = home / f"models--Systran--faster-whisper-{size}" / "snapshots"
    try:
        return any((snap / "model.bin").is_file() for snap in folder.iterdir())
    except OSError:
        return False


def download_whisper(size):
    """Fetch a faster-whisper model in the background; one at a time."""
    if not isinstance(size, str) or size not in WHISPER_SIZES:
        raise ValueError("Unknown model")
    with prefs.lock:
        if "running" in prefs.downloads.values():
            raise RuntimeError("busy")
        prefs.downloads[size] = "running"

    def job():
        try:
            from faster_whisper import download_model

            download_model(size)
            prefs.downloads.pop(size, None)
            log.info("action=whisper-download target=%s outcome=ok", size)
        except Exception as exc:  # network, disk; reported in the inventory
            prefs.downloads[size] = "failed"
            log.warning("action=whisper-download target=%s outcome=%s", size, type(exc).__name__)

    threading.Thread(target=job, daemon=True).start()
