"""Owner-defined routes only. No URLs, API credentials or tool names from callers."""

import asyncio
import json
import os
import re
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

load_dotenv()
env = os.getenv


class Problem(Exception):
    pass


path = Path(__file__).with_name("providers.json")
routes = json.loads(path.read_text()) if path.exists() else {}
tokens = {}
history = defaultdict(list)
locks = defaultdict(asyncio.Lock)
if env("OPENAI_API_KEY"):
    routes.setdefault(
        "GPT",
        dict(
            kind="chat",
            url="https://api.openai.com/v1/chat/completions",
            model=env("OPENAI_CHAT_MODEL", "gpt-4.1-mini"),
            key="OPENAI_API_KEY",
        ),
    )
if env("ANTHROPIC_API_KEY"):
    routes.setdefault(
        "Claude",
        dict(
            kind="anthropic",
            url="https://api.anthropic.com/v1/messages",
            model=env("CLAUDE_MODEL", "claude-sonnet-4-6"),
            key="ANTHROPIC_API_KEY",
        ),
    )
if env("HERMES_URL"):
    routes.setdefault(
        "Hermes",
        dict(
            kind="chat",
            url=env("HERMES_URL"),
            model=env("HERMES_MODEL", "hermes-agent"),
            key="HERMES_KEY" if env("HERMES_KEY") else None,
        ),
    )


def check_url(url):
    u = urlsplit(url)
    if (
        not u.hostname
        or u.username
        or u.password
        or not (
            u.scheme == "https"
            or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1"))
        )
    ):
        raise ValueError("Use HTTPS or loopback HTTP for providers")


for name, r in routes.items():
    if name in ("Muse", "Demo", "OpenAI", "Device", "Whisper", "Piper") or r[
        "kind"
    ] not in ("chat", "anthropic", "mcp", "stt", "tts", "eleven"):
        raise ValueError("Invalid provider " + name)
    check_url(r["url"])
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
    async with httpx.AsyncClient(timeout=120) as client:
        res = await client.post(
            routes[name]["url"] + suffix, headers=headers(name), **kw
        )
    if not res.is_success:
        raise Problem(
            f"{name} returned HTTP {res.status_code}. Check configuration before retrying."
        )
    return res


async def tool(name, text):
    r = routes[name]
    async with httpx.AsyncClient(headers=headers(name), timeout=120) as client:
        async with streamable_http_client(r["url"], http_client=client) as (
            read,
            write,
            _,
        ):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(
                    r["tool"], {**r.get("arguments", {}), r.get("field", "text"): text}
                )
                if result.isError:
                    raise Problem("Remote tool failed.")
                return "\n".join(c.text for c in result.content if c.type == "text")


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
                    body = dict(model=r["model"], messages=messages)
                    if r["kind"] == "anthropic":
                        body["max_tokens"] = 2048
                    data = (await request(name, json=body)).json()
                    if r["kind"] == "anthropic":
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


async def run_audio(args, data):
    p = await asyncio.create_subprocess_exec(*args, stdin=-1, stdout=-1, stderr=-3)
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
            ["piper", "--model", piper[voice], "--output_file", "-"], text.encode()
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
