import json
import os
import tempfile
import unittest
from unittest.mock import patch

import httpx

import muse_mcp
from providers import Problem

SECRET = "s" * 40
URL = "http://127.0.0.1:9/mcp"


def handler_factory(result, seen):
    def handler(request):
        body = json.loads(request.content)
        seen.append((request.headers.get("x-origin-secret"), request.headers.get("mcp-session-id"), body))
        if body.get("method") == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {}}, headers={"mcp-session-id": "sess-1"})
        if body.get("method") == "notifications/initialized":
            return httpx.Response(202)
        msg = {"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": json.dumps(result)}]}}
        return httpx.Response(200, text="event: message\ndata: " + json.dumps(msg) + "\n\n", headers={"content-type": "text/event-stream"})
    return handler


class MuseMcpTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.secret_file = os.path.join(tmp.name, "secret")
        with open(self.secret_file, "w") as f:
            f.write(SECRET + "\n")
        self.enterContext(patch.dict(os.environ, {"MUSE_MCP_URL": URL, "MUSE_MCP_SECRET_FILE": self.secret_file, "MUSE_CHAT": "Example"}))

    def client(self, result, seen):
        real = httpx.AsyncClient
        transport = httpx.MockTransport(handler_factory(result, seen))
        return patch.object(muse_mcp.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw))

    async def test_reply_and_headers(self):
        seen = []
        with self.client({"ok": True, "reply_text": " Hallo ", "timed_out": False}, seen):
            self.assertEqual(await muse_mcp.ask("vraag"), "Hallo")
        self.assertTrue(all(s[0] == SECRET for s in seen))
        self.assertEqual(seen[2][1], "sess-1")
        args = seen[2][2]["params"]["arguments"]
        self.assertEqual((args["chat"], args["text"], args["from"]), ("Example", "vraag", "relaysynergy"))

    async def test_refusal_and_timeout_raise(self):
        for result in ({"ok": False, "error": "x"}, {"ok": True, "reply_text": "", "timed_out": True}):
            with self.client(result, []), self.assertRaises(Problem):
                await muse_mcp.ask("vraag")

    async def test_short_secret_refused(self):
        with open(self.secret_file, "w") as f:
            f.write("short")
        with self.assertRaises(Problem):
            await muse_mcp.ask("vraag")

    async def test_unauthorized(self):
        real = httpx.AsyncClient
        transport = httpx.MockTransport(lambda r: httpx.Response(401))
        with patch.object(muse_mcp.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw)), self.assertRaises(Problem):
            await muse_mcp.ask("vraag")


if __name__ == "__main__":
    unittest.main()
