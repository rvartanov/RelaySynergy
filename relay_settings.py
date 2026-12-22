"""Owner-only settings. Never fetch a destination or accept a secret from the UI."""

import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

import ai_list
import bridge as b
import muse_mcp
import providers as pr
import relay_audit
import relay_prefs as rp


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


def _choice(value, available=True, reason=None, hint=None):
    return {"value": value, "available": available, "reason": reason, "hint": hint}


def _option(service, field, choices):
    return {"service": service, "field": field, "value": rp.prefs.get(service, field), "choices": choices}


def _via(current, reasons):
    """How an AI provider is reached: api, oauth or mcp (plus sdk for Muse).

    'reasons' maps a method to why it is not possible; others are offered.
    """
    return {
        "value": current,
        "choices": [
            _choice(m, m not in reasons, reasons.get(m))
            for m in ("api", "oauth", "mcp")
        ],
    }


def _route_via(name, r, oauth):
    if r["kind"] not in ("chat", "anthropic", "mcp"):
        return None
    current = "oauth" if oauth else "mcp" if r["kind"] == "mcp" else "api"
    if name in pr.BUILTIN:
        return _via(current, {"oauth": NO_OAUTH, "mcp": NO_MCP})
    # Operator routes have one fixed way in; another needs a new route on the server.
    return _via(current, {m: "provider-fixed" for m in ("api", "oauth", "mcp") if m != current})


def _pref_ready(service, field, value):
    """Refuse choices the page shows greyed out."""
    if service == "muse" and field == "via":
        return muse_mcp.configured() if value == "mcp" else bool(shutil.which("musegadget"))
    if service == "whisper" and field == "model" and value in rp.WHISPER_SIZES:
        return rp.whisper_installed(value) or os.getenv("WHISPER_LOCAL_ONLY", "1") == "0"
    return True


NO_OAUTH = "provider-no-oauth"  # catalogue keys the page turns into plain words
NO_MCP = "provider-no-mcp"
NO_API = "provider-no-api"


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
        other.setdefault("options", [])
        items.append(dict(kind=kind, label=label, setup=setup, status=status, **other))

    via = rp.prefs.get("muse", "via")
    mcp_ready = muse_mcp.configured()
    sdk_ready = bool(shutil.which("musegadget"))
    muse_via = {
        "value": via,
        "choices": [
            _choice("mcp", mcp_ready, None if mcp_ready else "muse-mcp-missing"),
            _choice("sdk", sdk_ready, None if sdk_ready else "muse-sdk-missing"),
            _choice("api", False, NO_API),
            _choice("oauth", False, NO_OAUTH),
        ],
    }
    if via == "mcp":
        secret = os.getenv("MUSE_MCP_SECRET") or os.getenv("MUSE_MCP_SECRET_FILE")
        muse = ("configured" if secret else "key") if mcp_ready else "missing"
        options = [_option("muse", "chat", [_choice(c) for c in rp.muse_chats()])]
    else:
        muse = "unverified" if sdk_ready else "missing"
        options = []
    add(
        "chat",
        "Muse",
        "musemcp" if via == "mcp" else "muse",
        muse,
        id="pref:muse",
        via=muse_via,
        options=options,
        env=["MUSE_MCP_SECRET"] if via == "mcp" else [],
    )
    add(
        "chat",
        "Muse Live",
        "native",
        "unverified" if b.vm and installed("musegadget") else "missing",
    )
    for label, title, setup, name in (
        *((p.name, p.title, "apikey", p.key) for p in ai_list.PROVIDERS),
        ("Hermes", "Hermes", "hermes", "HERMES_KEY"),
        ("Local", None, "local", "LOCAL_AI_KEY"),
    ):
        provider = ai_list.BY_KEY.get(name)
        if provider and pr.key_is_elsewhere(provider):
            continue
        route = pr.routes.get(label)
        if route is not None and route is not pr.BUILTIN.get(label):
            continue  # the operator's own provider of that name is listed with the others
        # A key that is switched off (unreadable) leaves a route without its key.
        ready = route is not None and not (route.get("key") and not os.getenv(route["key"]))
        add(
            "chat", label, setup, "configured" if ready else "missing" if route is None else "key",
            title=title, env=[name], model=route["model"] if route else None,
            via=_via("api", {"oauth": NO_OAUTH, "mcp": NO_MCP}),
        )
    sizes = []
    for size, (download, speed) in rp.WHISPER_SIZES.items():
        ready = rp.whisper_installed(size)
        state = rp.prefs.downloads.get(size)
        sizes.append(
            _choice(
                size,
                ready,
                None if ready else ("downloading" if state == "running" else "download-failed" if state else "not-downloaded"),
                {"size": download, "speed": speed},
            )
        )
    custom = rp.whisper_default()
    if custom not in rp.WHISPER_SIZES:
        sizes.append(_choice(custom, True, None, {"size": "server", "speed": "server"}))
    add(
        "stt",
        "Whisper",
        "whisper",
        "installed" if installed("faster_whisper") else "missing",
        id="pref:whisper",
        options=[_option("whisper", "model", sizes)],
        download=installed("faster_whisper") and not b.demo,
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
        id="pref:piper",
        options=[_option("piper", "speed", [_choice(v) for v in rp.PIPER_SPEED])] if piper else [],
    )
    add(
        "audio",
        "OpenAI",
        "audio",
        "configured" if b.key else "missing",
        env=["OPENAI_API_KEY"],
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
        items = _inventory(oidc, incoming())
        links = {
            name: key
            for key, name in connections.items()
            if re.fullmatch(r"route[0-9]+", key)
        }
        for ident, (name, options) in catalog.items():
            if name in pr.BUILTIN or name not in pr.routes:  # built-in: listed above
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
                    "via": _route_via(name, r, oauth),
                    "options": [],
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
        if isinstance(body, dict) and str(body.get("id", "")).startswith("pref:"):
            return apply_pref(req, body)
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

    def apply_pref(req, body):
        service = body["id"][5:]
        audio_lock = getattr(req.app.state, "audio_lock", None)
        if body.get("action") == "download":
            if set(body) != {"id", "action", "value"} or service != "whisper":
                raise HTTPException(400)
            try:
                rp.download_whisper(body["value"])
            except ValueError:
                raise HTTPException(400)
            except RuntimeError:
                raise HTTPException(409, "A download is already running")
            action, target = "download", body["value"]
        else:
            if set(body) != {"id", "field", "value"} or not all(
                isinstance(body[k], str) for k in ("field", "value")
            ):
                raise HTTPException(400)
            if (audio_lock and audio_lock.locked()) or (service == "muse" and b.lock.locked()):
                raise HTTPException(409)
            if not _pref_ready(service, body["field"], body["value"]):
                raise HTTPException(409, "Not available on this server")
            try:
                rp.prefs.set(service, body["field"], body["value"])
            except (KeyError, ValueError):
                raise HTTPException(400)
            except OSError:
                raise HTTPException(503, "Unable to write private settings")
            if service == "muse":
                for key in list(pr.history):
                    if key[1] == "Muse":
                        pr.history.pop(key, None)
            action, target = "prefer", service + "." + body["field"]
        relay_audit.record(action, "ok", target=target)
        return {"ok": True}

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
        relay_audit.record(action, "ok", target="provider:" + ident[:12])
        return {"ok": True}

    return router
