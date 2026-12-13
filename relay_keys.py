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
LIMIT = 262144
NAME = re.compile(r"[A-Z_][A-Z0-9_]{0,127}")
log = logging.getLogger("uvicorn.error")


def _route_names():
    found = list(FIXED)
    for route in pr.routes.values():
        for key in [route.get("key"), *route.get("settings_keys", [])]:
            if isinstance(key, str) and NAME.fullmatch(key) and key not in found:
                found.append(key)
    return found


# Taken once from the operator's configuration, before owner selections change
# a route's active key, so a stored key never drops out of the list.
_KNOWN = _route_names()


def names():
    """Fixed keys plus the key variables the operator wrote into provider routes."""
    found = list(_KNOWN)
    for name in _route_names():
        if name not in found:
            found.append(name)
    return found


def _aad(name):
    return b"relaysynergy-key:" + name.encode()


class KeyStore:
    def __init__(self, path, cipher):
        self._path = path if callable(path) else (lambda: Path(path))
        self.cipher = cipher  # callable returning an AESGCM instance
        self.source = {}  # name -> "app" when set from Settings

    @property
    def unreadable(self):
        """Stored but cannot be decrypted (e.g. auth.key replaced); never fall back."""
        return pr.BLOCKED_KEYS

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
        if self.path.stat().st_mode & 0o077 or self.path.stat().st_size > LIMIT:
            raise ValueError("Invalid key storage")
        data = json.loads(self.path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError("Invalid key storage")
        return data

    def _write(self, data):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._private()
        encoded = json.dumps(data).encode()
        if len(encoded) > LIMIT:
            raise ValueError("Key storage would become too large")
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as file:
            tmp = Path(file.name)
            try:
                os.chmod(tmp, 0o600)
                file.write(encoded)
                file.flush()
                os.fsync(file.fileno())
                os.replace(tmp, self.path)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
        folder = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)

    def entries(self):
        return {
            name: item.get("at")
            for name, item in self._read().items()
            if isinstance(item, dict)
        }

    def apply(self):
        """Load stored keys into the environment; stored keys win over .env.

        If the store itself cannot be read, every manageable key is switched off
        rather than silently falling back to other credentials.
        """
        try:
            cipher = self.cipher()
            stored = self._read()
        except (OSError, ValueError, TypeError):
            if not self.path.exists():
                self._changed()
                return
            for name in names():
                os.environ.pop(name, None)
                self.unreadable.add(name)
            self._changed()
            raise
        for name, item in stored.items():
            if name not in names() or not isinstance(item, dict):
                continue
            try:
                raw = base64.b64decode(item["v"], validate=True)
                value = cipher.decrypt(raw[:12], raw[12:], _aad(name)).decode()
            except (KeyError, ValueError, InvalidTag, TypeError):
                # Never fall back silently to another credential: switch the name
                # off until the owner enters it again or removes it.
                log.warning("ts=%d action=key-load target=%s outcome=unreadable", time.time(), name)
                os.environ.pop(name, None)
                self.unreadable.add(name)
                continue
            os.environ[name] = value
            self.source[name] = "app"
        self._changed()

    def _changed(self):
        b.key = os.getenv("OPENAI_API_KEY")
        pr.refresh_builtin()

    def set(self, name, value):
        data = self._read()
        nonce = secrets.token_bytes(12)
        sealed = nonce + self.cipher().encrypt(nonce, value.encode(), _aad(name))
        data[name] = {"v": base64.b64encode(sealed).decode(), "at": int(time.time())}
        self._write(data)
        os.environ[name] = value
        self.source[name] = "app"
        self.unreadable.discard(name)
        self._changed()

    def stored_names(self):
        try:
            return set(self._read())
        except (OSError, ValueError):
            return set()

    def remove(self, name, fallback=None):
        data = self._read()
        data.pop(name, None)
        self._write(data)
        self.source.pop(name, None)
        self.unreadable.discard(name)
        if fallback is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = fallback
        self._changed()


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
            if name in store.unreadable:
                source = "unreadable"
            elif name in stored:
                source = "app"
            else:
                source = "server" if server_values.get(name) else None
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
        if not isinstance(name, str) or not (value is None or isinstance(value, str)):
            raise HTTPException(400)
        if name not in names() and not (value is None and name in store.stored_names()):
            raise HTTPException(400)
        if value is not None and not VALUE.fullmatch(value):
            raise HTTPException(400, "Paste the key without spaces or line breaks.")
        if value is not None and name == "MUSE_MCP_SECRET" and len(value) < 32:
            raise HTTPException(400, "The muse-mcp secret has at least 32 characters.")
        confirm(req, code)
        try:
            if value is None:
                store.remove(name, server_values.get(name))
            else:
                store.set(name, value)
        except ValueError as exc:
            if "too large" in str(exc):
                raise HTTPException(413, "Key storage is full.")
            raise HTTPException(503, "Unable to write private key storage")
        except OSError:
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
