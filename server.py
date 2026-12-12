import asyncio
import importlib.util
import logging
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.sessions import SessionMiddleware

import bridge as b
import providers as pr

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("websockets").setLevel(logging.WARNING)
origin = b.env("ORIGIN", "http://127.0.0.1:8787").rstrip("/")
password = b.env("BRIDGE_PASSWORD", "")
token = b.env("MCP_TOKEN", "")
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
mcp = FastMCP(
    "VibeRelay",
    streamable_http_path="/",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[urlsplit(origin).netloc],
        allowed_origins=[origin],
    ),
)


@mcp.tool()
async def ask_muse(text: str) -> str:
    """Send one user-authorized message to the personal Muse main chat. May trigger actions. Never retry automatically."""
    return await b.ask(text, channel="mcp")


@mcp.tool()
async def list_agents() -> list[str]:
    """List configured conversation targets."""
    return agents()


@mcp.tool()
async def ask_agent(agent: str, text: str) -> str:
    """Forward an explicitly requested turn. May trigger agent actions. Do not retry."""
    if agent not in agents():
        raise b.Problem("Unknown agent")
    return await b.ask(text, agent, "mcp")


def agents():
    return ["Demo"] if b.demo else ["Muse"] + pr.names("chat", "anthropic", "mcp")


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


remote = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=secrets.token_hex(32),
    https_only=origin.startswith("https:"),
    max_age=28800,
    same_site="lax",
)


@app.middleware("http")
async def guard(req, call_next):
    if req.headers.get("host") != urlsplit(origin).netloc:
        return JSONResponse({}, 400)
    if req.url.path.startswith("/mcp"):
        if len(token) < 32 or not secrets.compare_digest(
            req.headers.get("authorization", ""), "Bearer " + token
        ):
            return JSONResponse({}, 401)
    elif req.method == "POST" and req.headers.get("origin") != origin:
        return JSONResponse({}, 403)
    r = await call_next(req)
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; connect-src 'self' "
        + origin.replace("http", "ws", 1)
        + "; frame-ancestors 'none'; base-uri 'none'"
    )
    return r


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
        raise HTTPException(403, "Sign-in failed")
    if (
        claims.get("email_verified") is not True
        or claims.get("email", "").casefold() != email.casefold()
    ):
        raise HTTPException(403)
    req.session.clear()
    req.session["ok"] = True
    return RedirectResponse("/")


@app.post("/unlock")
async def unlock(req: Request):
    entered = (await req.json()).get("password", "")
    if (
        len(password) < 24
        or not isinstance(entered, str)
        or not secrets.compare_digest(entered.encode(), password.encode())
    ):
        await asyncio.sleep(0.6)
        raise HTTPException(403, "Invalid or disabled access key")
    req.session["ok"] = True
    return {}


@app.post("/logout")
async def logout(req: Request):
    req.session.clear()
    pr.tokens.clear()
    return {}


@app.get("/connect/{key}")
async def connect(req: Request, key: str):
    if not req.session.get("ok") or key not in connections:
        raise HTTPException(403)
    return await oauth.create_client(key).authorize_redirect(
        req, origin + "/return/" + key
    )


@app.get("/return/{key}")
async def complete(req: Request, key: str):
    if not req.session.get("ok") or key not in connections:
        raise HTTPException(403)
    try:
        result = await oauth.create_client(key).authorize_access_token(req)
    except Exception:
        raise HTTPException(403, "Authorization failed")
    pr.tokens[connections[key]] = result
    return RedirectResponse("/")


@app.post("/clear")
async def clear(req: Request):
    if not req.session.get("ok"):
        raise HTTPException(403)
    agent = (await req.json())["agent"]
    if pr.locks[agent].locked():
        raise HTTPException(409, "Agent busy")
    pr.history.pop(("web", agent), None)
    return {}


@app.get("/info")
async def info(req: Request):
    if not req.session.get("ok"):
        return {"oidc": oidc}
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
    )


@app.post("/ask")
async def ask(req: Request):
    if not req.session.get("ok"):
        raise HTTPException(401)
    try:
        data = await req.json()
        return {"reply": await b.ask(data.get("text"), data["agent"])}
    except b.Problem as e:
        raise HTTPException(409, str(e))


session_lock = asyncio.Lock()


@app.websocket("/audio")
async def audio(ws: WebSocket):
    if (
        ws.headers.get("origin") != origin
        or ws.headers.get("host") != urlsplit(origin).netloc
        or not ws.session.get("ok")
    ):
        return await ws.close()
    await ws.accept()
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
                await b.chain(ws, agent, stt, tts, lang, voice)
            elif b.demo:
                raise b.Problem("Demo mode is on.")
            elif mode == "live" and b.key and voice in b.voices:
                await b.realtime(ws, agent, lang, voice)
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
    await ws.close()


app.mount("/mcp", remote)
app.mount("/", StaticFiles(directory=Path(__file__).parent / "web", html=True))
if __name__ == "__main__":
    if "--stdio" in sys.argv:
        mcp.run()
    else:
        import uvicorn

        uvicorn.run(
            app, host="127.0.0.1", port=8787, access_log=False, ws_max_size=2300000
        )
