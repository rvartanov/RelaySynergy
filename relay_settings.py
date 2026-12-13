"""Owner-only settings. Never fetch a destination or accept a secret from the UI."""

import hashlib
import importlib.util
import json
import logging
import math
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

import bridge as b
import providers as pr


def _options(route):
    """Only operator-authorized *alternatives*, and only for this exact route."""
    choices = {}
    for field, pattern in (
        ("model", r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,127}"),
        ("key", r"[A-Z_][A-Z0-9_]{0,127}"),
    ):
        extra = route.get("settings_" + field + "s", [])
        if extra == []:
            continue
        if (
            not isinstance(extra, list)
            or len(extra) > 32
            or (field == "key" and "oauth" in route)
            or (field == "model" and route["kind"] == "mcp")
        ):
            raise ValueError("Invalid settings options")
        values = [route.get(field)] + extra
        if not all(isinstance(s, str) and re.fullmatch(pattern, s) for s in values):
            raise ValueError("Invalid settings option or missing default")
        choices[field] = list(dict.fromkeys(values))
    return choices


def _id(name, route):
    # A new owner configuration invalidates overrides (even if the label is reused).
    encoded = json.dumps([name, route], sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def _allowed(changes, options):
    return (
        isinstance(changes, dict)
        and bool(changes)
        and all(value in options.get(field, ()) for field, value in changes.items())
    )


def _private(path):
    if path.parent.stat().st_mode & 0o077 or path.is_symlink():
        raise ValueError("Settings storage must be private")


def _save(path, values):
    _private(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write(json.dumps(values).encode())
            file.flush()
            os.fsync(file.fileno())
            os.replace(tmp, path)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise


def _oauth_status(token):
    if not isinstance(token, dict) or not token.get("access_token"):
        return "authorize"
    if "expires_at" in token:
        try:
            expiry = float(token["expires_at"])
        except (ValueError, TypeError, OverflowError):
            return "renew"
        if not math.isfinite(expiry) or expiry <= time.time():
            return "renew"
    return "token"  # not a claim that the provider will accept the token


def _inventory(oidc, incoming):
    def installed(module):
        return importlib.util.find_spec(module) is not None

    def voice_present(path):
        try:
            return Path(path).is_file() and Path(str(path) + ".json").is_file()
        except (OSError, ValueError, TypeError):
            return False

    items = []

    def add(kind, label, setup, status, **other):
        other.setdefault("env", [])
        items.append(dict(kind=kind, label=label, setup=setup, status=status, **other))

    if os.getenv("MUSE_MCP_URL"):
        muse = "configured" if (os.getenv("MUSE_MCP_SECRET") or os.getenv("MUSE_MCP_SECRET_FILE")) else "key"
        add("chat", "Muse", "musemcp", muse, env=["MUSE_MCP_SECRET"])
    else:
        add(
            "chat",
            "Muse",
            "muse",
            "unverified" if shutil.which("musegadget") else "missing",
        )
    add(
        "chat",
        "Muse Live",
        "native",
        "unverified" if b.vm and installed("musegadget") else "missing",
    )
    for label, setup, name in (
        ("GPT", "gpt", "OPENAI_API_KEY"),
        ("Claude", "claude", "ANTHROPIC_API_KEY"),
        ("Hermes", "hermes", "HERMES_KEY"),
    ):
        if label not in pr.routes:
            add("chat", label, setup, "missing", env=[name])
    add(
        "stt",
        "Whisper",
        "whisper",
        "installed" if installed("faster_whisper") else "missing",
    )
    add("tts", "Device", "device", "device")
    piper = bool(
        pr.piper
        and installed("piper")
        and shutil.which("ffmpeg")
        and all(map(voice_present, pr.piper.values()))
    )
    add(
        "tts",
        "Piper",
        "piper",
        "configured" if piper else "missing",
        count=len(pr.piper),
    )
    add(
        "audio", "OpenAI", "audio", "configured" if b.key else "missing", env=["OPENAI_API_KEY"]
    )
    add("inbound", "MCP · HTTP", "inbound", "configured" if incoming else "missing")
    add("identity", "ChatGPT", "oidc", "configured" if oidc else "missing")
    return items


def settings_router(*, origin, owner, connections, oidc, incoming):
    """Mount before static files. 'owner' checks a fully authenticated session."""
    router = APIRouter()
    path = (
        Path(__file__).resolve().parent / (os.getenv("STATE_DIR") or "state")
    ).resolve() / "settings.json"
    catalog = {_id(name, r): (name, _options(r)) for name, r in pr.routes.items()}
    saved = {}
    if path.exists():
        _private(path)
        if path.stat().st_mode & 0o077 or path.stat().st_size > 65536:
            raise ValueError("Invalid settings file")
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError("Invalid settings file")
        for ident, changes in data.items():
            if ident in catalog:
                name, options = catalog[ident]
                if not _allowed(changes, options):
                    raise ValueError("Unexpected provider settings")
                saved[ident] = changes
                pr.routes[name].update(changes)

    def check(req):
        if not owner(req):
            raise HTTPException(401)
        if req.method != "GET":
            if req.headers.get("origin") != origin or req.headers.get("x-relay") != "1":
                raise HTTPException(403)
            if b.demo:
                raise HTTPException(409, "Demo is read-only")

    @router.get("/api/settings")
    async def inventory(req: Request):
        check(req)
        items = _inventory(oidc, incoming)
        links = {
            name: key
            for key, name in connections.items()
            if re.fullmatch(r"route[0-9]+", key)
        }
        for ident, (name, options) in catalog.items():
            if name not in pr.routes:  # a built-in route whose key was removed
                continue
            r = pr.routes[name]
            oauth = "oauth" in r
            key = r.get("key")
            status = "configured"
            if oauth:
                status = (
                    _oauth_status(pr.tokens.get(name)) if name in links else "client"
                )
            if key and not os.getenv(key):
                status = "key"
            items.append(
                {
                    "id": ident,
                    "kind": r["kind"],
                    "label": name,
                    "setup": "provider",
                    "status": status,
                    "model": r.get("model") if r["kind"] != "mcp" else None,
                    "models": options.get("model", []),
                    "env": list(
                        dict.fromkeys(
                            k for k in [key, *options.get("key", [])] if k and not oauth
                        )
                    ),
                    "slots": [
                        {
                            "index": i,
                            "selected": k == key,
                            "available": bool(os.getenv(k)),
                        }
                        for i, k in enumerate(options.get("key", []))
                    ],
                    "oauth": links.get(name) if oauth and not b.demo else None,
                    "forget": bool(oauth and name in pr.tokens and not b.demo),
                }
            )
        return JSONResponse(
            {"demo": b.demo, "services": items}, headers={"Cache-Control": "no-store"}
        )

    @router.post("/api/settings")
    async def update(req: Request):
        if (
            req.headers.get("content-type", "").split(";")[0].strip()
            != "application/json"
        ):
            raise HTTPException(415)
        buf = bytearray()
        async for part in req.stream():
            if len(buf) + len(part) > 2048:
                raise HTTPException(413)
            buf.extend(part)
        check(req)
        try:
            body = json.loads(buf)
        except (ValueError, RecursionError):
            raise HTTPException(400)
        if (
            not isinstance(body, dict)
            or not isinstance(body.get("id"), str)
            or body["id"] not in catalog
            or catalog[body["id"]][0] not in pr.routes
        ):
            raise HTTPException(400)
        ident = body.pop("id")
        name, options = catalog[ident]
        audio_lock = getattr(req.app.state, "audio_lock", None)
        if pr.locks[name].locked() or (audio_lock and audio_lock.locked()):
            raise HTTPException(409)
        # One process, one event loop. Keep the critical section free of awaits.
        async with pr.locks[name]:
            return apply_changes(req, ident, name, options, body)

    def apply_changes(req, ident, name, options, body):
        if body == {"action": "forget"} and "oauth" in pr.routes[name]:
            pr.tokens.pop(name, None)
            action = "forget"
        else:
            if "key" in body:
                slot = body["key"]
                if type(slot) is not int or not 0 <= slot < len(options.get("key", [])):
                    raise HTTPException(400)
                body["key"] = options["key"][slot]
            if not _allowed(body, options) or (
                "key" in body and not os.getenv(body["key"])
            ):
                raise HTTPException(400)
            updated = {**saved.get(ident, {}), **body}
            try:
                _save(path, {**saved, ident: updated})
            except (OSError, ValueError):
                raise HTTPException(503, "Unable to write private settings")
            saved[ident] = updated
            pr.routes[name].update(updated)
            action = "select"
        if hasattr(req.app.state, "oauth_pending"):
            req.app.state.oauth_pending.pop(name, None)
        # Do not forward prior turns to another model or credential on any channel.
        for key in list(pr.history):
            if key[1] == name:
                pr.history.pop(key, None)
        logging.getLogger("uvicorn.error").info(
            "ts=%d actor=owner action=%s target=provider:%s outcome=ok",
            time.time(),
            action,
            ident[:12],
        )
        return {"ok": True}

    return router
