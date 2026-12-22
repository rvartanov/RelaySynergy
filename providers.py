"""Owner-defined routes only. No URLs, API credentials or tool names from callers."""

import asyncio
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import httpx2
from dotenv import load_dotenv
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

import ai_list

load_dotenv(Path(__file__).with_name(".env"))
env = os.getenv


class Problem(Exception):
    status = None  # the provider's HTTP status, when it answered


root = Path(__file__).resolve().parent
path = Path(env("RELAY_PROVIDER_CONFIG") or "providers.json")
path = (root / path).resolve()
if path.is_relative_to(root / "web"):
    raise ValueError("Provider configuration cannot live in the public asset directory")
routes = json.loads(path.read_text()) if path.exists() else {}
if not isinstance(routes, dict) or len(routes) > 64:
    raise ValueError("providers file must contain at most 64 named providers")
tokens: dict = {}
history: defaultdict = defaultdict(list)
locks: defaultdict = defaultdict(asyncio.Lock)
BUILTIN: dict = {}
BLOCKED_KEYS: set[str] = set()  # filled by relay_keys: stored keys that cannot be read
KEY_MODELS: dict = {}  # filled by relay_keys: key name -> models chosen for the active key


def key_model(name, field, default):
    """The model the owner chose for the active key of 'name', else the default."""
    return KEY_MODELS.get(name, {}).get(field) or default


def key_is_elsewhere(provider):
    """Whether the operator's own route sends this key name to another host.

    Then the key was issued for that host, so the built-in provider never gets to see it.
    """
    host = urlsplit(provider.url).hostname
    return any(
        provider.key in (r.get("key"), *(r.get("settings_keys") or []))
        and urlsplit(str(r.get("url", ""))).hostname != host
        for name, r in routes.items()
        if r is not BUILTIN.get(name)
    )


def refresh_builtin():
    """(Re)create the built-in routes from the current environment.

    Keys entered in Settings change the environment at run time, so the
    built-in routes (ai_list.py, Hermes and a local server) follow it. Routes from the
    operator's provider file always win and are never touched here.
    """
    wanted = {}
    for p in ai_list.PROVIDERS:
        if env(p.key) and not key_is_elsewhere(p):
            wanted[p.name] = dict(
                kind=p.kind,
                url=p.url,
                model=key_model(p.key, "model", ai_list.start_model(p)),
                key=p.key,
                effort=key_model(p.key, "effort", None),
                # Thinking counts too: a low limit could end the answer before its first word.
                max_tokens=16000,
            )
    if env("HERMES_URL"):
        wanted["Hermes"] = dict(
            kind="chat",
            url=env("HERMES_URL"),
            model=env("HERMES_MODEL", "hermes-agent"),
            key="HERMES_KEY" if env("HERMES_KEY") or "HERMES_KEY" in BLOCKED_KEYS else None,
        )
    if env("LOCAL_AI_URL") and env("LOCAL_AI_MODEL"):
        wanted["Local"] = dict(
            kind="chat",
            url=env("LOCAL_AI_URL"),
            model=env("LOCAL_AI_MODEL"),
            key="LOCAL_AI_KEY" if env("LOCAL_AI_KEY") or "LOCAL_AI_KEY" in BLOCKED_KEYS else None,
        )
    for name in list(BUILTIN):
        if name not in wanted and routes.get(name) is BUILTIN[name]:
            routes.pop(name)
            BUILTIN.pop(name)
    for name, route in wanted.items():
        current = routes.get(name)
        if current is None or current is BUILTIN.get(name):
            # The model follows the active key (a choice per key), so it is not carried over.
            routes[name] = route
            BUILTIN[name] = route


refresh_builtin()

CHILD_ENV = (
    "PATH", "HOME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "LD_LIBRARY_PATH",
    "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
)


def child_env():
    """Environment for helper programs: never the service's keys."""
    return {k: os.environ[k] for k in CHILD_ENV if k in os.environ}


def check_url(url):
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 33 for c in url):
        raise ValueError("Invalid provider URL")
    u = urlsplit(url)
    if (
        not u.hostname
        or u.username
        or u.password
        or u.fragment
        or u.query
        or not (
            u.scheme == "https"
            or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1"))
        )
    ):
        raise ValueError("Use HTTPS or loopback HTTP, without credentials, query or fragment")
    # Accessing port validates the numeric range rather than accepting a URL
    # that cannot be used by the configured client.
    _ = u.port


for name, r in routes.items():
    if (
        not name.strip()
        or len(name) > 80
        or not name.isprintable()
        or name in ("Muse", "Demo", "OpenAI", "Device", "Whisper", "Piper")
        or not isinstance(r, dict)
        or r.get("kind") not in ("chat", "anthropic", "mcp", "stt", "tts", "eleven")
    ):
        raise ValueError("Invalid provider declaration")
    check_url(r["url"])
    if r.get("key") and not re.fullmatch(r"[A-Z_][A-Z0-9_]*", r["key"]):
        raise ValueError("Provider key must be an environment variable name")
    if "oauth" in r and (r.get("key") or r.get("settings_keys")):
        raise ValueError("Choose either an API key or OAuth for each provider")
    if r["kind"] == "mcp":
        if not isinstance(r.get("tool"), str) or not r["tool"].strip():
            raise ValueError("MCP provider must name one allowed tool")
        if not isinstance(r.get("arguments", {}), dict):
            raise ValueError("MCP fixed arguments must be an object")
    elif not isinstance(r.get("model"), str) or not r["model"].strip():
        raise ValueError("Provider must name a model")
    if r["kind"] in ("tts", "eleven") and (
        not isinstance(r.get("voices"), list)
        or not r["voices"]
        or any(not isinstance(voice, str) or not voice.strip() for voice in r["voices"])
    ):
        raise ValueError("Speech output provider must list voices")
    if "oauth" in r:
        for field in ("authorize_url", "access_token_url"):
            check_url(r["oauth"][field])


def names(*kinds):
    return [k for k, v in routes.items() if v["kind"] in kinds]


def headers(name):
    r = routes[name]
    h = {}
    if r.get("key"):
        secret = env(r["key"])
        if not secret:
            raise Problem("Set " + r["key"] + " on the server.")
        if r["kind"] == "anthropic":
            h["x-api-key"] = secret
        elif r["kind"] == "eleven":
            h["xi-api-key"] = secret
        else:
            h["Authorization"] = "Bearer " + secret
    if "oauth" in r:
        token = tokens.get(name, {})
        if (
            not token.get("access_token")
            or float(token.get("expires_at", time.time() + 300)) <= time.time()
        ):
            raise Problem("Connect " + name + " via OAuth first.")
        h["Authorization"] = "Bearer " + token["access_token"]
    if r["kind"] == "anthropic":
        h["anthropic-version"] = "2023-06-01"
    return h


async def request(name, suffix="", **kw):
    async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10)) as client:
        async with client.stream(
            "POST",
            routes[name]["url"] + suffix,
            headers=headers(name) | {"Accept-Encoding": "identity"},
            **kw,
        ) as res:
            if not res.is_success:
                problem = Problem(
                    f"{name} returned HTTP {res.status_code}. Check configuration before retrying."
                )
                problem.status = res.status_code
                raise problem
            # Count the bytes as received: a small compressed answer could unpack to a huge one.
            if res.headers.get("content-encoding", "identity").strip().lower() != "identity":
                raise Problem(f"{name} sent a compressed answer. Nothing was read.")
            data = bytearray()
            async for chunk in res.aiter_raw(chunk_size=65536):
                if len(data) + len(chunk) > 12 * 1024 * 1024:
                    raise Problem("Provider response exceeded the size limit.")
                data.extend(chunk)
            return httpx.Response(res.status_code, content=bytes(data))


async def tool(name, text):
    r = routes[name]
    async with httpx2.AsyncClient(headers=headers(name), timeout=120) as client:
        async with streamable_http_client(r["url"], http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(
                    r["tool"], {**r.get("arguments", {}), r.get("field", "text"): text}
                )
    # Outside the clients: their task groups would wrap the message in an exception group.
    if result.is_error:
        raise Problem("Remote tool failed.")
    return "\n".join(c.text for c in result.content if c.type == "text")


refused_levels: set = set()  # (route, model, level) a provider turned down since the start


async def answer(name, body, level):
    """One answer. A model that refuses the thinking level gets the question once more without it."""
    refused = (name, body["model"], level)
    fields = ai_list.level_fields(name, body.pop("kind"), None if refused in refused_levels else level)
    try:
        return (await request(name, json=body | fields)).json()
    except Problem as exc:
        # 400 is a refusal before any work, so nothing was answered twice.
        if not fields or exc.status != 400:
            raise
    data = (await request(name, json=body)).json()
    refused_levels.add(refused)
    return data


async def chat(name, text, channel="web"):
    if name not in names("chat", "anthropic", "mcp"):
        raise Problem("Unknown agent")
    r = routes[name]
    if locks[name].locked():
        raise Problem("Agent busy")
    async with locks[name]:
        memo = history[channel, name]
        messages = memo[-20:] + [dict(role="user", content=text)]
        try:
            async with asyncio.timeout(130):
                if r["kind"] == "mcp":
                    reply = await tool(name, text)
                else:
                    body = dict(kind=r["kind"], model=r["model"], messages=messages)
                    if r["kind"] == "anthropic":
                        body["max_tokens"] = r.get("max_tokens", 2048)
                    data = await answer(name, body, r.get("effort"))
                    if r["kind"] == "anthropic":
                        if data.get("stop_reason") == "refusal":
                            raise Problem(name + " declined to answer this.")
                        reply = "\n".join(
                            c["text"] for c in data["content"] if c["type"] == "text"
                        )
                    else:
                        reply = data["choices"][0]["message"]["content"]
            if not isinstance(reply, str) or not reply.strip():
                raise Problem("Agent returned no text.")
        except Problem:
            raise
        except Exception as exc:
            raise Problem(
                name + " request failed. Check delivery before retrying."
            ) from exc
        if r["kind"] != "mcp":
            memo[:] = messages[-19:] + [dict(role="assistant", content=reply)]
        return reply


piper = json.loads(env("PIPER_VOICES") or "{}")


def piper_speed():
    from relay_prefs import PIPER_SPEED, prefs

    return PIPER_SPEED[prefs.get("piper", "speed")]


async def run_audio(args, data):
    p = await asyncio.create_subprocess_exec(
        *args, stdin=-1, stdout=-1, stderr=-3, env=child_env()
    )
    try:
        output, _ = await asyncio.wait_for(p.communicate(data), 90)
    finally:
        if p.returncode is None:
            p.kill()
            await p.wait()
    if p.returncode or not output:
        raise Problem("Local audio conversion failed.")
    return output


async def speak(name, voice, text):
    if name == "Piper":
        wav = await run_audio(
            [
                sys.executable, "-m", "piper", "--model", piper[voice],
                "--length_scale", piper_speed(), "--output_file", "-",
            ],
            text.encode(),
        )
        return await run_audio(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-i",
                "pipe:0",
                "-ar",
                "24000",
                "-ac",
                "1",
                "-f",
                "s16le",
                "pipe:1",
            ],
            wav,
        )
    r = routes[name]
    if voice not in r["voices"]:
        raise Problem("Unknown voice")
    if r["kind"] == "eleven":
        if not re.fullmatch("[a-zA-Z0-9_-]+", voice):
            raise Problem("Invalid voice ID")
        res = await request(
            name,
            "/" + voice,
            params={"output_format": "pcm_24000"},
            json={"text": text, "model_id": r["model"]},
        )
    else:
        res = await request(
            name,
            json=dict(input=text, model=r["model"], voice=voice, response_format="pcm"),
        )
    if len(res.content) % 2 or res.content.startswith((b"RIFF", b"ID3")):
        raise Problem("Expected raw PCM audio")
    return res.content
