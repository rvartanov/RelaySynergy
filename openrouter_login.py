"""Sign in with an OpenRouter account: OpenRouter makes a key for this app (OAuth with PKCE).

The key is then stored like one the owner pasted. The browser only carries a one-time code,
which is worth nothing without the verifier that stays on this server.
"""

import asyncio
import base64
import hashlib
import json
import secrets
import time
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

import ai_list
import bridge as b
import providers as pr
import relay_audit
import relay_keys

NAME = "OPENROUTER_API_KEY"
AUTHORIZE = "https://openrouter.ai/auth"
EXCHANGE = "https://openrouter.ai/api/v1/auth/keys"
SECONDS = 600  # as long as the provider's own code lasts
RETURN = "/return/openrouter"


def _hash(text):
    return hashlib.sha256(text.encode()).digest()


async def exchange(code, verifier):
    """Trade the one-time code for a key."""
    body = {"code": code, "code_verifier": verifier, "code_challenge_method": "S256"}
    raw = bytearray()
    async with (
        asyncio.timeout(20),
        httpx.AsyncClient(timeout=15, follow_redirects=False) as client,
        client.stream("POST", EXCHANGE, json=body) as r,
    ):
        if r.status_code != 200:
            raise ValueError("Refused")
        async for part in r.aiter_bytes():
            raw += part
            if len(raw) > 65536:
                raise ValueError("Answer too large")
    key = json.loads(raw)["key"]
    if not isinstance(key, str) or not relay_keys.VALUE.fullmatch(key):
        raise ValueError("No key received")
    return key


def login_router(*, origin, owner, session_id, store):
    """'owner' checks an active session; 'session_id' reads its cookie. Mount before /connect/{key}."""
    router = APIRouter()
    waiting: dict = {}  # at most one sign-in: digest of session and state -> (verifier, end time)

    def available(req):
        return owner(req) and not b.demo and not pr.key_is_elsewhere(ai_list.BY_KEY[NAME])

    def binding(req, state):
        return _hash(session_id(req) + ":" + state)

    @router.post("/connect/openrouter")
    async def start(req: Request):
        # The app's guard already refused a POST from another site.
        if not available(req):
            raise HTTPException(403)
        # Before OpenRouter makes a key that would find no place here.
        if not store.has_room(NAME):
            raise HTTPException(409, "Key storage is full.")
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        waiting.clear()
        waiting[binding(req, state)] = (verifier, time.monotonic() + SECONDS)
        challenge = base64.urlsafe_b64encode(_hash(verifier)).rstrip(b"=").decode()
        return {"url": AUTHORIZE + "?" + urlencode({
            "callback_url": origin + RETURN,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "key_label": "RelaySynergy",
        })}

    @router.get(RETURN)
    async def finish(req: Request, code: str = "", state: str = ""):
        if not available(req):
            raise HTTPException(403)
        # Single use: a second visit to the same address finds nothing.
        verifier, end = waiting.pop(binding(req, state), (None, 0.0))
        outcome = "failed"
        if verifier and code and time.monotonic() < end:
            try:
                key = await exchange(code, verifier)
                if not available(req):  # signed out in the meantime
                    raise HTTPException(403)
                store.add(NAME, key, "OpenRouter")
                pr.history.clear()  # as after any change of key
                outcome = "ok"
            except (httpx.HTTPError, TimeoutError, OSError, ValueError, KeyError, TypeError):
                pass  # the page says it failed; the answer could contain the key
        relay_audit.record("key-sign-in", outcome, target="key:" + NAME)
        return RedirectResponse("/settings.html#openrouter-" + outcome, 303)

    return router
