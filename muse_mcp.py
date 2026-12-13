"""Talk to Muse through a muse-mcp service (streamable HTTP MCP).

The service holds the paired Muse Link device; RelaySynergy only needs its
loopback address and the shared origin secret. The secret is read from a file
(never from the UI) and never logged.
"""

import json
import os
from pathlib import Path

import httpx

from providers import Problem

PROTOCOL = "2025-06-18"
CALLER = "relaysynergy"


def configured():
    return bool(os.getenv("MUSE_MCP_URL"))


def _secret():
    import providers

    if "MUSE_MCP_SECRET" in providers.BLOCKED_KEYS:
        raise Problem("The stored muse-mcp secret is unreadable. Enter it again in Settings.")
    value = os.getenv("MUSE_MCP_SECRET", "").strip()
    if value:
        return valid_secret(value)
    path = os.getenv("MUSE_MCP_SECRET_FILE")
    if not path:
        raise Problem("Add the muse-mcp secret in Settings.")
    try:
        value = Path(path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise Problem("muse-mcp secret file is not readable.") from exc
    return valid_secret(value)


def valid_secret(value):
    if not 32 <= len(value) <= 4096 or any(c.isspace() for c in value):
        raise Problem("muse-mcp secret must be 32 or more characters without spaces.")
    return value


def _payload(r):
    """Return the JSON-RPC message from a JSON or event-stream response."""
    if r.headers.get("content-type", "").startswith("text/event-stream"):
        data = [line[5:].strip() for line in r.text.splitlines() if line.startswith("data:")]
        if not data:
            raise Problem("muse-mcp sent no data.")
        return json.loads(data[-1])
    return r.json()


async def ask(text, chat=None, timeout_s=150):
    """Send one message to an allowlisted Muse chat and return the reply text."""
    url = os.environ["MUSE_MCP_URL"]
    chat = chat or os.getenv("MUSE_CHAT", "Main chat")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "x-origin-secret": _secret(),
    }
    async with httpx.AsyncClient(timeout=timeout_s + 30, follow_redirects=False) as client:

        async def rpc(body, session=None):
            h = dict(headers)
            if session:
                h["mcp-session-id"] = session
            r = await client.post(url, headers=h, json=body)
            if r.status_code == 401:
                raise Problem("muse-mcp refused the secret.")
            if r.is_error:
                raise Problem(f"muse-mcp returned {r.status_code}.")
            return r

        r = await rpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL,
                    "capabilities": {},
                    "clientInfo": {"name": CALLER, "version": "1"},
                },
            }
        )
        session = r.headers.get("mcp-session-id")
        await rpc({"jsonrpc": "2.0", "method": "notifications/initialized"}, session)
        r = await rpc(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "muse_chat_ask",
                    "arguments": {
                        "chat": chat,
                        "text": text,
                        "from": CALLER,
                        "timeout_s": timeout_s,
                    },
                },
            },
            session,
        )
    message = _payload(r)
    try:
        result = json.loads(message["result"]["content"][0]["text"])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise Problem("Unexpected answer from muse-mcp.") from exc
    if not result.get("ok"):
        raise Problem("Muse did not accept the message. Check the chat before repeating.")
    reply = (result.get("reply_text") or "").strip()
    if result.get("timed_out") or not reply:
        raise Problem("No complete answer. Check the Muse chat before repeating.")
    return reply
