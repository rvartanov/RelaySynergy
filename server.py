import asyncio
import importlib.util
import logging
import math
import mimetypes
import time
import secrets
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from authlib.integrations.starlette_client import OAuth
from fastapi import (
    FastAPI,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.sessions import SessionMiddleware

import ai_list
import auth
import bridge as b
import openrouter_login
import providers as pr
import relay_audit
import relay_keys
import relay_prefs
from relay_settings import settings_router

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)  # MCP and OAuth clients
logging.getLogger("websockets").setLevel(logging.WARNING)
origin = b.env("ORIGIN", "http://127.0.0.1:8787").rstrip("/")
token_hash = b.env("MCP_TOKEN_SHA256", "")


def end_of_day(day):
    """The moment after a YYYY-MM-DD day in UTC; no day is no end, an unreadable day is already over."""
    if not day:
        return math.inf
    try:
        return (datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=1)).timestamp()
    except (ValueError, OverflowError):
        logging.getLogger("uvicorn.error").error("MCP_TOKEN_EXPIRES is not a YYYY-MM-DD date; incoming MCP is off")
        return 0


token_end = end_of_day(b.env("MCP_TOKEN_EXPIRES"))
email = b.env("OWNER_EMAIL", "")
cid = b.env("OPENAI_CLIENT_ID")
oidc = bool(cid and email)
oauth = OAuth()
if oidc:
    secret = b.env("OPENAI_CLIENT_SECRET")
    oauth.register(
        "chatgpt",
        client_id=cid,
        client_secret=secret,
        server_metadata_url="https://auth.openai.com/.well-known/openid-configuration",
        client_kwargs={
            "scope": "openid profile email",
            "code_challenge_method": "S256",
            "token_endpoint_auth_method": "client_secret_post" if secret else "none",
        },
    )
mcp = MCPServer("RelaySynergy")


async def relay(text, agent="Muse"):
    """Ask for an MCP client. Only our own messages, such as "Delivery uncertain", reach it."""
    try:
        return await b.ask(text, agent, "mcp")
    except b.Problem as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
async def ask_muse(text: str) -> str:
    """Send one user-authorized message to the personal Muse main chat. May trigger actions. Never retry automatically."""
    return await relay(text)


@mcp.tool()
async def list_agents() -> list[str]:
    """List configured conversation targets."""
    return agents()


@mcp.tool()
async def ask_agent(agent: str, text: str) -> str:
    """Forward an explicitly requested turn. May trigger agent actions. Do not retry."""
    if agent not in agents():
        raise ToolError("Unknown agent")
    return await relay(text, agent)


def agents():
    if b.demo:
        return ["Demo"]
    found = pr.names("chat", "anthropic", "mcp")
    known = [p.name for p in ai_list.PROVIDERS if p.name in found]
    return ["Muse", *known, *(n for n in found if n not in known)]


def speech():
    inputs = ["Whisper"]
    outputs = {"Device": []}
    if pr.piper:
        outputs["Piper"] = list(pr.piper)
    if not b.demo:
        if b.key:
            inputs.append("OpenAI")
            outputs["OpenAI"] = b.voices
        inputs.extend(pr.names("stt"))
        for name in pr.names("tts", "eleven"):
            outputs[name] = pr.routes[name]["voices"]
    return inputs, outputs


connections = {}
for index, (name, r) in enumerate(pr.routes.items()):
    if "oauth" not in r or b.demo:
        continue
    cfg = r["oauth"]
    client = b.env(cfg["client_id"])
    secret = b.env(cfg.get("client_secret", ""))
    if not client:
        continue
    key = "route" + str(index)
    connections[key] = name
    oauth.register(
        key,
        client_id=client,
        client_secret=secret,
        authorize_url=cfg["authorize_url"],
        access_token_url=cfg["access_token_url"],
        client_kwargs={
            "scope": cfg["scope"],
            "code_challenge_method": "S256",
            "token_endpoint_auth_method": cfg.get(
                "auth_method", "client_secret_basic" if secret else "none"
            ),
        },
    )


remote = mcp.streamable_http_app(
    streamable_http_path="/",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[urlsplit(origin).netloc],
        allowed_origins=[origin],
    ),
)


@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield


# Longest message (8000 characters) with every character escaped in JSON, and room to spare.
BODY_LIMIT = 131072
BODY_SECONDS = 30


class WholeBody:
    """Read a request body, bounded in size and time, before any route runs.

    Routes check the session first and then act on the body; with the body already here,
    a session that ends during a slow upload cannot still act.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        body = bytearray()
        try:
            async with asyncio.timeout(BODY_SECONDS):
                more = True
                while more:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return await JSONResponse({}, 400)(scope, receive, send)
                    body += message.get("body", b"")
                    more = message.get("more_body", False)
                    if len(body) > BODY_LIMIT:
                        return await JSONResponse({}, 413)(scope, receive, send)
        except TimeoutError:
            return await JSONResponse({}, 408)(scope, receive, send)
        pending = [{"type": "http.request", "body": bytes(body), "more_body": False}]

        async def replay():
            return pending.pop() if pending else await receive()

        await self.app(scope, replay, send)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.state.auth = auth.OwnerAuth.configured(Path(__file__).resolve().parent)
app.state.oauth_pending = {}
relay_audit.state_dir = lambda: app.state.auth.db.parent
app.include_router(auth.router)
key_store = relay_keys.KeyStore(
    lambda: app.state.auth.db.parent / "keys.json", lambda: app.state.auth.subcipher(b"relaysynergy-keys")
)
try:
    relay_prefs.prefs.load(app.state.auth.db.parent / "preferences.json")
except (OSError, ValueError) as exc:
    logging.getLogger("uvicorn.error").warning("Preferences not loaded: %s", type(exc).__name__)
key_store.server = {n: b.env(n) for n in relay_keys.names() if b.env(n)}
try:
    key_store.apply()
except (OSError, ValueError) as exc:
    logging.getLogger("uvicorn.error").warning("Stored keys not loaded: %s", type(exc).__name__)
app.include_router(
    relay_keys.keys_router(
        origin=origin,
        owner=lambda req: req.app.state.auth.phase(req) == "active",
        store=key_store,
    )
)
app.include_router(
    openrouter_login.login_router(
        origin=origin,
        owner=lambda req: req.app.state.auth.phase(req) == "active",
        session_id=lambda req: req.cookies.get(req.app.state.auth.cookie, ""),
        store=key_store,
    )
)
app.include_router(
    settings_router(
        origin=origin,
        owner=lambda req: req.app.state.auth.phase(req) == "active",
        connections=connections,
        oidc=oidc,
        incoming=lambda: len(token_hash) == 64
        and all(c in "0123456789abcdef" for c in token_hash)
        and time.time() < token_end,
    )
)
app.add_middleware(WholeBody)
# This short-lived cookie is only for OAuth state and PKCE, never authorization.
app.add_middleware(
    SessionMiddleware,
    secret_key=secrets.token_hex(32),
    https_only=origin.startswith("https:"),
    session_cookie="__Host-relay-oauth" if app.state.auth.secure else "relay-oauth",
    max_age=600,
    same_site="lax",
)


@app.exception_handler(RequestValidationError)
async def bad_request(req, exc):
    # Never echo passwords, assertions or other invalid request fields.
    return JSONResponse({"detail": "Invalid request"}, 400)


@app.middleware("http")
async def guard(req, call_next):
    if req.headers.get("host") != urlsplit(origin).netloc:
        return JSONResponse({}, 400)
    if req.url.path == "/mcp" or req.url.path.startswith("/mcp/"):
        scheme, _, credential = req.headers.get("authorization", "").partition(" ")
        if (
            scheme.lower() != "bearer"
            or len(credential) < 32
            or time.time() >= token_end
            or not secrets.compare_digest(
                auth.digest(credential).hex().encode(), token_hash.encode()
            )
        ):
            return JSONResponse({}, 401)
    elif req.method not in ("GET", "HEAD", "OPTIONS"):
        if req.headers.get("origin") != origin or req.headers.get("x-relay") != "1":
            return JSONResponse({}, 403)
        if req.url.path.startswith("/auth/"):
            size = req.headers.get("content-length", "")
            if (
                not size.isascii()
                or not size.isdecimal()
                or len(size) > 6
                or int(size) > 65536
            ):
                return JSONResponse({}, 413)
            if req.headers.get("content-type", "").split(";")[0] != "application/json":
                return JSONResponse({}, 415)
    r = await call_next(req)
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["X-Robots-Tag"] = "noindex, nofollow"
    r.headers["X-Content-Type-Options"] = "nosniff"
    if origin.startswith("https:"):
        r.headers["Strict-Transport-Security"] = "max-age=31536000"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; connect-src 'self' "
        + origin.replace("http", "ws", 1)
        + "; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'"
    )
    return r


@app.get("/health")
def health(req: Request):
    ready = req.app.state.auth.ready()
    status = "pass" if ready else "fail"
    # The shape of application/health+json; anybody can read it, so only a status and a part
    # name. "ready" is what the installer and the updater read.
    return JSONResponse(
        {"ready": ready, "status": status, "checks": {"sign-in": [{"status": status}]}},
        200 if ready else 503,
    )


@app.get("/login")
async def login(req: Request):
    if not oidc:
        raise HTTPException(404)
    return await oauth.chatgpt.authorize_redirect(req, origin + "/callback")


@app.get("/callback")
async def callback(req: Request):
    if not oidc:
        raise HTTPException(404)
    try:
        claims = (await oauth.chatgpt.authorize_access_token(req))["userinfo"]
    except Exception:
        auth.audit("oidc-callback", "rejected", actor="unknown")
        raise HTTPException(403, "Sign-in failed") from None
    if (
        not isinstance(claims, dict)
        or claims.get("email_verified") is not True
        or not isinstance(claims.get("email"), str)
        or claims["email"].casefold() != email.casefold()
    ):
        with req.app.state.auth.attempt(req, "oidc"):
            raise auth.InvalidLogin
    response = RedirectResponse("/")
    await asyncio.to_thread(req.app.state.auth.primary, req, response, valid_oidc=True)
    return response


@app.post("/logout")
async def logout(req: Request, response: Response):
    owner = req.app.state.auth
    if owner.phase(req) == "active":
        req.app.state.oauth_pending.clear()
        pr.tokens.clear()
        pr.history.clear()
        auth.audit("disconnect-providers", "ok")
    owner.revoke(req, response)
    req.session.clear()
    return {}


def pending_key(req, key):
    # The OAuth state cookie alone cannot bind a callback to the active owner session.
    session_id = req.cookies.get(req.app.state.auth.cookie, "")
    request_id = req.session.get("pending-" + key, "")
    return auth.digest(session_id + ":" + request_id)


@app.post("/connect/{key}")
async def connect(req: Request, key: str):
    if req.app.state.auth.phase(req) != "active" or key not in connections:
        raise HTTPException(403)
    req.session["pending-" + key] = secrets.token_urlsafe(32)
    req.app.state.oauth_pending[connections[key]] = pending_key(req, key)
    # The page follows this address itself: a POST with our header proves the owner clicked.
    response = await oauth.create_client(key).authorize_redirect(
        req, origin + "/return/" + key
    )
    return {"url": response.headers["location"]}


@app.get("/return/{key}")
async def complete(req: Request, key: str):
    if req.app.state.auth.phase(req) != "active" or key not in connections:
        raise HTTPException(403)
    name = connections[key]
    pending = req.app.state.oauth_pending
    expected = pending_key(req, key)
    if pending.get(name) != expected:
        raise HTTPException(403)
    try:
        result = await oauth.create_client(key).authorize_access_token(req)
        token = result.get("access_token")
        expiry = float(result.get("expires_at", time.time() + 300))
        if (
            not isinstance(token, str)
            or not token.strip()
            or not math.isfinite(expiry)
            or expiry <= time.time()
        ):
            raise ValueError("Invalid token")
    except Exception:
        auth.audit("connect-provider", "failed")
        raise HTTPException(403, "Authorization failed") from None
    if pending.get(name) != expected or req.app.state.auth.phase(req) != "active":
        raise HTTPException(403)
    pending.pop(name)
    req.session.pop("pending-" + key, None)
    if pr.locks[name].locked() or req.app.state.audio_lock.locked():
        raise HTTPException(409, "Provider in use. Reconnect after this turn.")
    for pair in list(pr.history):
        if pair[1] == name:
            pr.history.pop(pair, None)
    pr.tokens[name] = result
    auth.audit("connect-provider", "ok")
    return RedirectResponse("/")


MODES = ("chain", "native", "live")


@app.post("/studio")
async def studio(req: Request):
    """Remember the studio choices on the server, so every device gets them."""
    if req.app.state.auth.phase(req) != "active":
        raise HTTPException(401)
    try:
        data = await req.json()
    except ValueError:
        raise HTTPException(400)
    if not isinstance(data, dict) or set(data) - set(relay_prefs.STUDIO):
        raise HTTPException(400)
    ins, outs = speech()
    allowed = {
        "agent": agents(),
        "mode": MODES,
        "stt": ins,
        "tts": list(outs),
        "lang": b.languages,
        "ui": ("auto", "nl", "en"),
    }
    for field, value in data.items():
        if not isinstance(value, str) or len(value) > 200:
            raise HTTPException(400)
        # A device voice name differs per device; it is applied only where it exists.
        if field != "voice" and value not in allowed[field]:
            raise HTTPException(400)
    try:
        relay_prefs.prefs.set_studio(data)
    except OSError:
        raise HTTPException(503, "Unable to write private settings")
    return {}


@app.post("/clear")
async def clear(req: Request):
    if req.app.state.auth.phase(req) != "active":
        raise HTTPException(403)
    agent = (await req.json())["agent"]
    if pr.locks[agent].locked():
        raise HTTPException(409, "Agent busy")
    pr.history.pop(("web", agent), None)
    return {}


@app.get("/info")
async def info(req: Request):
    phase = req.app.state.auth.phase(req)
    if phase != "active":
        return {"oidc": oidc, "auth": phase or "primary"}
    return dict(
        ok=True,
        demo=b.demo,
        agents=agents(),
        inputs=speech()[0],
        outputs=speech()[1],
        connections=connections,
        cloud=bool(b.key and not b.demo),
        native=bool(b.vm and not b.demo and importlib.util.find_spec("musegadget")),
        local=bool(importlib.util.find_spec("faster_whisper")),
        voices=b.voices,
        languages=b.languages,
        studio=relay_prefs.prefs.studio(),
    )


@app.post("/ask")
async def ask(req: Request):
    if req.app.state.auth.phase(req) != "active":
        raise HTTPException(401)
    try:
        data = await req.json()
        return {"reply": await b.ask(data.get("text"), data["agent"])}
    except b.Problem as e:
        raise HTTPException(409, str(e))


session_lock = asyncio.Lock()
app.state.audio_lock = session_lock


@app.websocket("/audio")
async def audio(ws: WebSocket):
    if (
        ws.headers.get("origin") != origin
        or ws.headers.get("host") != urlsplit(origin).netloc
        or ws.app.state.auth.phase(ws) != "active"
    ):
        return await ws.close()
    await ws.accept()
    caller = asyncio.current_task()

    async def monitor():
        while True:
            await asyncio.sleep(5)
            if await asyncio.to_thread(ws.app.state.auth.phase, ws) != "active":
                await ws.close(code=1008)
                caller.cancel()
                return

    async def still_owner():
        if await asyncio.to_thread(ws.app.state.auth.phase, ws) != "active":
            raise b.Problem("Signed out. Nothing sent.")

    watcher = asyncio.create_task(monitor())
    try:
        if session_lock.locked():
            raise b.Problem("A call is already open.")
        async with session_lock, asyncio.timeout(1800):
            p = await asyncio.wait_for(ws.receive_json(), 10)
            mode, lang, voice = p["mode"], p["lang"], p["voice"]
            agent = p["agent"]
            if agent not in agents() or lang not in b.languages:
                raise b.Problem("Unknown selection")
            if mode == "chain":
                stt, tts = p["stt"], p["tts"]
                ins, outs = speech()
                if (
                    stt not in ins
                    or tts not in outs
                    or (tts != "Device" and voice not in outs[tts])
                ):
                    raise b.Problem("Invalid speech provider or voice")
                await b.chain(ws, agent, stt, tts, lang, voice, still_owner)
            elif b.demo:
                raise b.Problem("Demo mode is on.")
            elif mode == "live" and b.key and voice in b.voices:
                await b.realtime(ws, agent, lang, voice, still_owner)
            elif mode == "native" and agent == "Muse" and b.vm and not b.lock.locked():
                async with b.lock:
                    await b.native(ws)
            else:
                raise b.Problem("Mode unavailable. Check server settings.")
    except WebSocketDisconnect:
        return
    except Exception as e:
        try:
            await ws.send_json(
                {
                    "error": str(e)
                    if isinstance(e, b.Problem)
                    else "Call ended ("
                    + type(e).__name__
                    + "). Check setup and Muse before retrying."
                }
            )
        except Exception:
            return
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
    await ws.close()


mimetypes.add_type("application/manifest+json", ".webmanifest")


class PublicAssets(StaticFiles):
    """Serve only shipped UI files, even if an operator misplaces private state."""

    files = {
        "index.html",
        "style.css",
        "app.js",
        "auth.js",
        "pcm.js",
        "settings.html",
        "settings.css",
        "settings.js",
        "i18n.js",
        "i18n/nl.json",
        "ds/tokens.css",
        "ds/base.css",
        # Copies of brand/icons/ (see brand/README.md) and the MegaVibe mark.
        "icons/favicon-16.png",
        "icons/favicon-32.png",
        "icons/apple-touch-icon.png",
        "icons/icon-192.png",
        "icons/icon-512.png",
        "icons/icon-maskable-512.png",
        "icons/icon.svg",
        "icons/manifest.webmanifest",
        "icons/megavibe.svg",
    }

    async def get_response(self, path, scope):
        if path in ("", "."):
            path = "index.html"
        if path not in self.files:
            raise HTTPException(404)
        return await super().get_response(path, scope)


app.mount("/mcp", remote)
app.mount("/", PublicAssets(directory=Path(__file__).parent / "web"))
if __name__ == "__main__":
    if "--stdio" in sys.argv:
        mcp.run()
    else:
        import uvicorn

        uvicorn.run(
            app, host="127.0.0.1", port=8787, access_log=False, ws_max_size=2300000
        )
