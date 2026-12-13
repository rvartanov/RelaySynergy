"""Owner-managed service keys, encrypted at rest.

The owner enters a key once in Settings; it is stored AES-GCM encrypted with
the same private auth.key that protects the sign-in seed, bound to its name,
and never sent back to the browser. Saving or removing a key needs a fresh
authenticator code. Values only ever reach this process's environment.
"""

import base64
import json
import logging
import os
import re
import secrets
import tempfile
import time
from pathlib import Path

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

import bridge as b
import providers as pr

FIXED = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "ELEVENLABS_KEY",
    "HERMES_KEY",
    "MUSE_MCP_SECRET",
)
VALUE = re.compile(r"[\x21-\x7e]{8,4096}")
NAME = re.compile(r"[A-Z_][A-Z0-9_]{0,127}")
log = logging.getLogger("uvicorn.error")


def names():
    """Fixed keys plus the key variables the operator wrote into provider routes."""
    found = list(FIXED)
    for route in pr.routes.values():
        for key in [route.get("key"), *route.get("settings_keys", [])]:
            if isinstance(key, str) and NAME.fullmatch(key) and key not in found:
                found.append(key)
    return found


def _aad(name):
    return b"relaysynergy-key:" + name.encode()


class KeyStore:
    def __init__(self, path, cipher):
        self._path = path if callable(path) else (lambda: Path(path))
        self.cipher = cipher  # callable returning an AESGCM instance
        self.source = {}  # name -> "app" when set from Settings

    @property
    def path(self):
        return Path(self._path())

    def _private(self):
        parent = self.path.parent
        if parent.stat().st_mode & 0o077 or self.path.is_symlink():
            raise ValueError("Key storage must be private")

    def _read(self):
        if not self.path.exists():
            return {}
        self._private()
        if self.path.stat().st_mode & 0o077 or self.path.stat().st_size > 262144:
            raise ValueError("Invalid key storage")
        data = json.loads(self.path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError("Invalid key storage")
        return data

    def _write(self, data):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._private()
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as file:
            tmp = Path(file.name)
            try:
                os.chmod(tmp, 0o600)
                file.write(json.dumps(data).encode())
                file.flush()
                os.fsync(file.fileno())
                os.replace(tmp, self.path)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise

    def entries(self):
        return {
            name: item.get("at")
            for name, item in self._read().items()
            if isinstance(item, dict)
        }

    def apply(self):
        """Load stored keys into the environment; stored keys win over .env."""
        cipher = self.cipher()
        for name, item in self._read().items():
            if name not in names() or not isinstance(item, dict):
                continue
            try:
                raw = base64.b64decode(item["v"], validate=True)
                value = cipher.decrypt(raw[:12], raw[12:], _aad(name)).decode()
            except (KeyError, ValueError, InvalidTag, TypeError):
                log.warning("ts=%d action=key-load target=%s outcome=unreadable", time.time(), name)
                continue
            os.environ[name] = value
            self.source[name] = "app"
        b.key = os.getenv("OPENAI_API_KEY")

    def set(self, name, value):
        data = self._read()
        nonce = secrets.token_bytes(12)
        sealed = nonce + self.cipher().encrypt(nonce, value.encode(), _aad(name))
        data[name] = {"v": base64.b64encode(sealed).decode(), "at": int(time.time())}
        self._write(data)
        os.environ[name] = value
        self.source[name] = "app"
        b.key = os.getenv("OPENAI_API_KEY")

    def remove(self, name, fallback=None):
        data = self._read()
        data.pop(name, None)
        self._write(data)
        self.source.pop(name, None)
        if fallback is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = fallback
        b.key = os.getenv("OPENAI_API_KEY")


def keys_router(*, origin, owner, confirm, store, server_values):
    """'owner' checks an active session; 'confirm(req, code)' verifies a fresh code.

    'server_values' maps names to values that came from the server's own
    configuration at start-up, so removing an app key falls back to them.
    """
    router = APIRouter()

    def check(req):
        if not owner(req):
            raise HTTPException(401)
        if req.method != "GET":
            if req.headers.get("origin") != origin or req.headers.get("x-relay") != "1":
                raise HTTPException(403)
            if b.demo:
                raise HTTPException(409, "Demo is read-only")

    @router.get("/api/keys")
    async def listing(req: Request):
        check(req)
        try:
            stored = store.entries()
        except (OSError, ValueError):
            raise HTTPException(503, "Key storage unavailable")
        items = []
        for name in names():
            source = "app" if name in stored else ("server" if server_values.get(name) else None)
            items.append({"name": name, "source": source, "updated": stored.get(name)})
        return JSONResponse({"demo": b.demo, "keys": items}, headers={"Cache-Control": "no-store"})

    @router.post("/api/keys")
    async def change(req: Request):
        if req.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise HTTPException(415)
        buf = bytearray()
        async for part in req.stream():
            if len(buf) + len(part) > 8192:
                raise HTTPException(413)
            buf.extend(part)
        check(req)
        try:
            body = json.loads(buf)
        except (ValueError, RecursionError):
            raise HTTPException(400)
        if not isinstance(body, dict) or set(body) - {"name", "value", "code"}:
            raise HTTPException(400)
        name, value, code = body.get("name"), body.get("value"), body.get("code")
        if name not in names() or not (value is None or isinstance(value, str)):
            raise HTTPException(400)
        if value is not None and not VALUE.fullmatch(value):
            raise HTTPException(400, "Paste the key without spaces or line breaks.")
        confirm(req, code)
        try:
            if value is None:
                store.remove(name, server_values.get(name))
            else:
                store.set(name, value)
        except (OSError, ValueError):
            raise HTTPException(503, "Unable to write private key storage")
        # Do not reuse chat context that may have been built with another credential.
        pr.history.clear()
        log.info(
            "ts=%d actor=owner action=%s target=key:%s outcome=ok",
            time.time(),
            "key-remove" if value is None else "key-set",
            name,
        )
        return {"ok": True}

    return router
