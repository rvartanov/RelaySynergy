"""Owner-managed service keys, encrypted at rest.

The owner adds one or more keys per key name (for example two OpenAI keys) in
Settings, under the service that uses them, and picks the active one. Keys are
stored AES-GCM encrypted with a subkey of the private auth.key that protects the
sign-in seed, each bound to its key name and id. Only the signed-in owner can
read them back. The active value reaches this process's environment only.
"""

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import tempfile
import time
from functools import partial
from pathlib import Path

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

import ai_list
import bridge as b
import providers as pr
import relay_audit

FIXED = (
    "OPENAI_API_KEY",
    *(p.key for p in ai_list.PROVIDERS),
    "ELEVENLABS_KEY",
    "HERMES_KEY",
    "LOCAL_AI_KEY",
    "MUSE_MCP_SECRET",
)
VALUE = re.compile(r"[\x21-\x7e]{8,4096}")
LABEL = re.compile(r"[^\x00-\x1f\x7f]{0,60}")
ID = re.compile(r"[0-9a-f]{16}")
LIMIT = 262144
MAX_PER_NAME = 10
NAME = re.compile(r"[A-Z_][A-Z0-9_]{0,127}")
SERVER = "server"
MODEL = re.compile(r"[~a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,99}")

# Model choices that belong to a key: key name -> field -> starting value.
KEY_FIELDS = {p.key: {"model": partial(ai_list.start_model, p)} for p in ai_list.PROVIDERS} | {
    "OPENAI_API_KEY": {
        "stt_model": lambda: "gpt-4o-mini-transcribe",
        "realtime_model": lambda: os.getenv("OPENAI_REALTIME_MODEL", "gpt-realtime"),
    },
}
MODEL_URLS = {p.key: p.models_url for p in ai_list.PROVIDERS} | {"OPENAI_API_KEY": "https://api.openai.com/v1/models"}
MAX_MODELS = 500
LIST_AGE = 12 * 3600  # seconds before a provider's model list is asked for again


def _voice_models(ids):
    def picked(some, never):
        return [i for i in ids if any(w in i for w in some) and not any(w in i for w in never)][:80]

    return {
        "stt_model": picked(("transcribe", "whisper-1"), ("live", "realtime")),
        "realtime_model": picked(("realtime",), ("transcribe", "whisper", "translate")),
    }


def _fields(name):
    """The model choices a key offers; none for a key that belongs to the operator's own service."""
    provider = ai_list.BY_KEY.get(name)
    return {} if provider and pr.key_is_elsewhere(provider) else KEY_FIELDS.get(name, {})


async def fetch_models(name, value):
    """Ask the provider which models this key may use. Only model ids and thinking levels are kept."""
    import httpx

    provider = ai_list.BY_KEY.get(name)
    if provider and provider.kind == "anthropic":
        headers = {"x-api-key": value, "anthropic-version": "2023-06-01"}
    else:
        headers = {"Authorization": "Bearer " + value}
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(MODEL_URLS[name], headers=headers)
    if r.is_error:
        raise RuntimeError(f"model list returned {r.status_code}")
    found = {}
    for m in r.json().get("data", []):
        if isinstance(m, dict) and isinstance(m.get("id"), str):
            ident = m["id"].removeprefix("models/")  # Google's prefix
            if MODEL.fullmatch(ident):
                found[ident] = m
    if provider is None:
        return _voice_models(sorted(found, reverse=True))
    ids = [i for i in found if ai_list.is_chat_model(provider, i)]
    # Newest version first; a long list of many makers reads better from A to Z.
    ids = sorted(ids, reverse=provider.name != "OpenRouter")[:MAX_MODELS]
    levels = {i: ai_list.reported_levels(provider, found[i]) for i in ids}
    return {"model": ids, "levels": {i: v for i, v in levels.items() if v is not None}}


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


def _aad(name, ident=None):
    base = b"relaysynergy-key:" + name.encode()
    return base if ident is None else base + b":" + ident.encode()


def _migrate(data):
    """Version 1 stored one key per name; keep it as that name's active key."""
    if data.get("v") == 2:
        return data
    out = {"v": 2, "names": {}}
    for name, item in data.items():
        if not isinstance(item, dict) or not isinstance(item.get("v"), str):
            continue
        # Stable across reads, so the listed id still matches on the next request.
        ident = hashlib.sha256(b"relaysynergy-legacy:" + name.encode()).hexdigest()[:16]
        out["names"][name] = {
            "items": [{"id": ident, "label": "", "at": item.get("at"), "v": item["v"], "legacy": True}],
            "active": ident,
        }
    return out


class KeyStore:
    def __init__(self, path, cipher):
        self._path = path if callable(path) else (lambda: Path(path))
        self.cipher = cipher  # callable returning an AESGCM instance
        self.server = {}  # name -> value from the server's own configuration

    @property
    def unreadable(self):
        """Active key stored but cannot be decrypted; never fall back."""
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
            return {"v": 2, "names": {}}
        self._private()
        if self.path.stat().st_mode & 0o077 or self.path.stat().st_size > LIMIT:
            raise ValueError("Invalid key storage")
        data = json.loads(self.path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError("Invalid key storage")
        data = _migrate(data)
        if not isinstance(data.get("names"), dict):
            raise ValueError("Invalid key storage")
        return data

    def _write(self, data):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._private()
        encoded = json.dumps(data).encode()
        if len(encoded) > LIMIT:
            # Model lists can be fetched again, so those of keys not in use make room.
            for entry in data["names"].values():
                for item in self._items(entry):
                    if item["id"] != entry.get("active"):
                        item.pop("catalog", None)
                        item.pop("fetched", None)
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

    def _open(self, cipher, name, item):
        raw = base64.b64decode(item["v"], validate=True)
        aad = _aad(name) if item.get("legacy") else _aad(name, item["id"])
        return cipher.decrypt(raw[:12], raw[12:], aad).decode()

    @staticmethod
    def _items(entry):
        items = entry.get("items") if isinstance(entry, dict) else None
        return [i for i in items if isinstance(i, dict) and isinstance(i.get("id"), str)] if isinstance(items, list) else []

    def _active(self, name, entry):
        """The chosen key id, SERVER, or None. Default: newest app key, else server."""
        items = self._items(entry)
        chosen = entry.get("active") if isinstance(entry, dict) else None
        if chosen == SERVER:
            # An explicit choice that can no longer be honoured switches the name off.
            return SERVER if self.server.get(name) else None
        if any(i["id"] == chosen for i in items):
            return chosen
        if items:
            return items[-1]["id"]
        return SERVER if self.server.get(name) else None

    def listing(self):
        """Every manageable name with its keys, values readable for the owner."""
        data = self._read()
        try:
            cipher = self.cipher()
        except (OSError, ValueError, TypeError):
            cipher = None
        stored = data["names"]
        out = []
        for name in [*names(), *(n for n in stored if n not in names())]:
            entry = stored.get(name, {})
            items = []
            for item in self._items(entry):
                try:
                    value = self._open(cipher, name, item) if cipher else None
                except (KeyError, ValueError, InvalidTag, TypeError):
                    value = None
                items.append(
                    {
                        "id": item["id"],
                        "label": item.get("label") or "",
                        "at": item.get("at"),
                        "value": value,
                        "readable": value is not None,
                        "models": self._models(name, item),
                        "catalog": item.get("catalog") if isinstance(item.get("catalog"), dict) else {},
                        "fetched": item.get("fetched"),
                        "old": self._old(name, item),
                        "defaults": {f: d() for f, d in _fields(name).items()},
                        "levels": self._levels(name, item),
                    }
                )
            out.append(
                {
                    "name": name,
                    "items": items,
                    "server": bool(self.server.get(name)),
                    "active": self._active(name, entry),
                    "blocked": name in self.unreadable,
                    "stale": name not in names(),
                    "account": name == "OPENROUTER_API_KEY" and bool(_fields(name)),
                }
            )
        return out

    def apply(self):
        """Put each name's active key into the environment; app keys win over .env.

        If the store itself cannot be read, every manageable key is switched off
        rather than silently falling back to other credentials.
        """
        try:
            cipher = self.cipher()
            stored = self._read()["names"]
        except (OSError, ValueError, TypeError):
            if not self.path.exists():
                self._changed()
                return
            for name in names():
                os.environ.pop(name, None)
                self.unreadable.add(name)
            self._changed()
            raise
        for name in names():
            self._load(cipher, name, stored.get(name, {}))
        self._changed()

    @staticmethod
    def _models(name, item):
        chosen = item.get("models") if isinstance(item, dict) and isinstance(item.get("models"), dict) else {}
        models = {f: chosen.get(f) or default() for f, default in _fields(name).items()}
        # The level belongs to the model: one the model does not take becomes the nearest it does.
        level = ai_list.nearest(chosen.get("effort"), KeyStore._levels(name, item))
        return models | ({"effort": level} if level else {})

    @staticmethod
    def _old(name, item):
        """Whether this key's model list is missing or due for a fresh look."""
        if not _fields(name):
            return False
        fetched = item.get("fetched")
        age = time.time() - fetched if isinstance(fetched, int) else -1
        return not 0 <= age < LIST_AGE

    @staticmethod
    def _levels(name, item):
        """The thinking levels of this key's chosen model."""
        provider = ai_list.BY_KEY.get(name)
        if provider is None or not isinstance(item, dict) or not _fields(name):
            return []
        chosen = item.get("models") if isinstance(item.get("models"), dict) else {}
        catalog = item.get("catalog") if isinstance(item.get("catalog"), dict) else {}
        return ai_list.levels(provider, chosen.get("model") or ai_list.start_model(provider), catalog.get("levels"))

    def _load(self, cipher, name, entry):
        self.unreadable.discard(name)
        active = self._active(name, entry)
        item = next((i for i in self._items(entry) if i["id"] == active), None)
        if name in KEY_FIELDS:
            pr.KEY_MODELS[name] = self._models(name, item) if item else {}
        if active is None:
            os.environ.pop(name, None)
            return
        if active == SERVER:
            os.environ[name] = self.server[name]
            return
        item = next(i for i in self._items(entry) if i["id"] == active)
        try:
            os.environ[name] = self._open(cipher, name, item)
        except (KeyError, ValueError, InvalidTag, TypeError):
            # Never fall back silently to another credential: switch the name
            # off until the owner picks another key or enters it again.
            relay_audit.record("key-load", "unreadable", target="key:" + name, actor="server", level=logging.WARNING)
            os.environ.pop(name, None)
            self.unreadable.add(name)

    def _changed(self):
        b.key = os.getenv("OPENAI_API_KEY")
        pr.refresh_builtin()

    def _update(self, name, change):
        cipher = self.cipher()  # before writing, so a failure leaves nothing half-done
        data = self._read()
        entry = data["names"].get(name)
        if not isinstance(entry, dict):
            entry = data["names"][name] = {"items": [], "active": None}
        entry["items"] = self._items(entry)
        change(entry)
        if not entry["items"] and entry.get("active") != SERVER:
            data["names"].pop(name)
        self._write(data)
        if name in names():  # a name no service uses never reaches the environment
            self._load(cipher, name, data["names"].get(name, {}))
        self._changed()

    def has_room(self, name):
        try:
            return len(self._items(self._read()["names"].get(name))) < MAX_PER_NAME
        except (OSError, ValueError):
            return False

    def add(self, name, value, label=""):
        cipher = self.cipher()
        ident = secrets.token_hex(8)
        nonce = secrets.token_bytes(12)
        sealed = nonce + cipher.encrypt(nonce, value.encode(), _aad(name, ident))

        def change(entry):
            if len(entry["items"]) >= MAX_PER_NAME:
                raise ValueError("Key storage would become too large")
            entry["items"].append(
                {"id": ident, "label": label, "at": int(time.time()), "v": base64.b64encode(sealed).decode()}
            )
            entry["active"] = ident

        self._update(name, change)
        return ident

    def select(self, name, ident):
        def change(entry):
            if ident == SERVER:
                if not self.server.get(name):
                    raise LookupError
            elif not any(i["id"] == ident for i in entry["items"]):
                raise LookupError
            entry["active"] = ident

        self._update(name, change)

    def set_model(self, name, ident, field, model):
        def change(entry):
            item = next((i for i in entry["items"] if i["id"] == ident), None)
            level = field == "effort" and name in ai_list.BY_KEY
            if item is None or not (level or field in _fields(name)):
                raise LookupError
            catalog = item.get("catalog") if isinstance(item.get("catalog"), dict) else {}
            offered = self._levels(name, item) if level else [*(catalog.get(field) or []), KEY_FIELDS[name][field]()]
            if model not in offered:
                raise KeyError(model)
            item["models"] = {**(item.get("models") or {}), field: model}

        self._update(name, change)

    def set_catalog(self, name, ident, catalog):
        def change(entry):
            item = next((i for i in entry["items"] if i["id"] == ident), None)
            if item is None:
                raise LookupError
            item["catalog"] = catalog
            item["fetched"] = int(time.time())

        self._update(name, change)

    def value_of(self, name, ident):
        entry = self._read()["names"].get(name, {})
        item = next((i for i in self._items(entry) if i["id"] == ident), None)
        if item is None:
            raise LookupError
        return self._open(self.cipher(), name, item)

    def relabel(self, name, ident, label):
        def change(entry):
            item = next((i for i in entry["items"] if i["id"] == ident), None)
            if item is None:
                raise LookupError
            item["label"] = label

        self._update(name, change)

    def remove(self, name, ident):
        def change(entry):
            before = len(entry["items"])
            entry["items"] = [i for i in entry["items"] if i["id"] != ident]
            if len(entry["items"]) == before:
                raise LookupError
            if entry.get("active") == ident:
                entry["active"] = None  # falls back to the newest key, then the server

        self._update(name, change)

    def stored_names(self):
        try:
            return set(self._read()["names"])
        except (OSError, ValueError):
            return set()


def keys_router(*, origin, owner, store):
    """'owner' checks an active session. Values are only returned to the owner."""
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
            items = store.listing()
        except (OSError, ValueError):
            raise HTTPException(503, "Key storage unavailable")
        if b.demo:
            for entry in items:
                for item in entry["items"]:
                    item["value"] = None  # "readable" stays, so demo does not look broken
        elif any(item["value"] for entry in items for item in entry["items"]):
            relay_audit.record("keys-read", "ok", target="key:all")
        return JSONResponse(
            {"demo": b.demo, "names": items},
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )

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
        fields = {
            "add": {"action", "name", "value", "label"},
            "select": {"action", "name", "id"},
            "label": {"action", "name", "id", "label"},
            "remove": {"action", "name", "id"},
            "model": {"action", "name", "id", "field", "model"},
            "models": {"action", "name", "id"},
        }
        if not isinstance(body, dict) or body.get("action") not in fields:
            raise HTTPException(400)
        action = body["action"]
        if set(body) - fields[action] or not isinstance(body.get("name"), str):
            raise HTTPException(400)
        name = body["name"]
        known = name in names()
        if not known and not (action == "remove" and name in store.stored_names()):
            raise HTTPException(400)
        label = body.get("label", "")
        if not isinstance(label, str) or not LABEL.fullmatch(label):
            raise HTTPException(400, "Use a shorter name, without line breaks.")
        label = label.strip()
        ident = body.get("id")
        if action != "add" and not (
            isinstance(ident, str) and (ID.fullmatch(ident) or (action == "select" and ident == SERVER))
        ):
            raise HTTPException(400)
        try:
            if action == "add":
                value = body.get("value")
                if not isinstance(value, str) or not VALUE.fullmatch(value.strip()):
                    raise HTTPException(400, "Paste the key without spaces or line breaks.")
                value = value.strip()
                if name == "MUSE_MCP_SECRET" and len(value) < 32:
                    raise HTTPException(400, "The muse-mcp secret has at least 32 characters.")
                ident = store.add(name, value, label)
            elif action == "select":
                store.select(name, ident)
            elif action == "label":
                store.relabel(name, ident, label)
            elif action == "model":
                field, model = body.get("field"), body.get("model")
                if not (isinstance(field, str) and isinstance(model, str) and MODEL.fullmatch(model)):
                    raise HTTPException(400)
                store.set_model(name, ident, field, model)
            elif action == "models":
                if name not in MODEL_URLS or not _fields(name):
                    raise HTTPException(400)
                value = store.value_of(name, ident)
                try:
                    catalog = await fetch_models(name, value)
                except Exception:
                    # Never echo the provider's answer: it could contain the key.
                    raise HTTPException(502, "The provider did not return a model list.")
                store.set_catalog(name, ident, catalog)
            else:
                store.remove(name, ident)
        except KeyError:
            raise HTTPException(400, "Model not offered for this key.")
        except LookupError:
            raise HTTPException(404)
        except (InvalidTag, TypeError):
            raise HTTPException(409, "The key cannot be read. Add it again.")
        except ValueError as exc:
            if "too large" in str(exc):
                raise HTTPException(413, "Key storage is full.")
            raise HTTPException(503, "Unable to write private key storage")
        except OSError:
            raise HTTPException(503, "Unable to write private key storage")
        if action not in ("label", "models"):
            # Do not reuse chat context that may have been built with another credential.
            pr.history.clear()
        relay_audit.record("key-" + action, "ok", target="key:" + name)
        return {"ok": True, "id": ident}

    return router
