import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

import bridge as b
import providers as p
import server as s


class Web(unittest.TestCase):
    def setUp(self):
        for k, v in [(s, "password"), (s, "token"), (b, "demo")]:
            x = patch.object(k, v, True if v == "demo" else "x" * 36)
            x.start()
            self.addCleanup(x.stop)
        self.client = TestClient(s.app, base_url=s.origin, headers={"origin": s.origin})

    def login(self):
        self.assertEqual(
            self.client.post("/unlock", json={"password": s.password}).status_code, 200
        )

    def test_auth(self):
        self.assertEqual(self.client.post("/ask", json={}).status_code, 401)
        self.assertEqual(
            self.client.post(
                "/unlock",
                headers={"origin": "https://other.invalid"},
                json={"password": s.password},
            ).status_code,
            403,
        )
        self.login()
        self.assertTrue(self.client.get("/info").json()["demo"])
        self.assertEqual(
            self.client.post("/ask", json={"agent": "Demo", "text": "hello"}).json()[
                "reply"
            ],
            "Demo · hello",
        )
        self.client.post("/logout")
        self.assertNotIn("ok", self.client.get("/info").json())

    def test_voice(self):
        self.login()
        with (
            patch.object(b, "local_text", return_value="Hallo"),
            self.client.websocket_connect(
                s.origin.replace("http", "ws") + "/audio", headers={"origin": s.origin}
            ) as ws,
        ):
            ws.send_json(
                dict(
                    mode="chain",
                    agent="Demo",
                    stt="Whisper",
                    tts="Device",
                    lang="nl",
                    voice="",
                )
            )
            self.assertTrue(ws.receive_json()["ready"])
            ws.send_bytes(bytes(48000))
            turns = [ws.receive_json() for _ in range(5)]
            self.assertEqual(turns[-2]["speak"], "Demo · Hallo")
            self.assertTrue(turns[-1]["done"])

    def test_mcp(self):
        with self.client as c:
            self.assertEqual(c.post("/mcp/").status_code, 401)
            headers = {
                "Accept": "application/json, text/event-stream",
                "Authorization": "Bearer " + s.token,
            }
            r = c.post(
                "/mcp/",
                headers=headers,
                json=dict(
                    jsonrpc="2.0",
                    method="tools/call",
                    id=1,
                    params=dict(name="ask_muse", arguments={"text": "Hi"}),
                ),
            )
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["result"]["content"][0]["text"], "Demo · Hi")


class Routes(unittest.IsolatedAsyncioTestCase):
    async def test_agents(self):
        p.history.clear()
        with (
            patch.dict(
                p.routes,
                {
                    "A": dict(kind="anthropic", model="abc"),
                    "B": dict(kind="chat", model="hermes-agent"),
                },
            ),
            patch.object(p, "request", new_callable=AsyncMock) as send,
        ):
            send.return_value = httpx.Response(
                200, json={"content": [dict(type="text", text="yes")]}
            )
            self.assertEqual(await p.chat("A", "hey"), "yes")
            self.assertEqual(send.call_args.kwargs["json"]["max_tokens"], 2048)
            send.return_value = httpx.Response(
                200, json={"choices": [{"message": {"content": "ok"}}]}
            )
            await p.chat("B", "hi")
            self.assertEqual(len(send.call_args.kwargs["json"]["messages"]), 1)
            await p.chat("B", "next")
            self.assertEqual(len(send.call_args.kwargs["json"]["messages"]), 3)
            await p.chat("B", "other", "mcp")
            self.assertEqual(len(send.call_args.kwargs["json"]["messages"]), 1)

    async def test_oauth(self):
        with patch.dict(p.routes, {"external": {"kind": "chat", "oauth": {}}}):
            with self.assertRaises(p.Problem):
                p.headers("external")
            with patch.dict(p.tokens, {"external": {"access_token": "temporary"}}):
                self.assertEqual(
                    p.headers("external")["Authorization"], "Bearer temporary"
                )
            with self.assertRaises(ValueError):
                p.check_url("http://external.example.com")

    async def test_realtime(self):
        class Connection:
            sent = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def send(self, data):
                self.sent.append(json.loads(data))

            async def __aiter__(self):
                yield json.dumps(dict(type="session.updated"))
                yield json.dumps(
                    dict(
                        type="response.done",
                        response=dict(
                            status="completed",
                            output=[
                                dict(
                                    type="function_call",
                                    name="ask_agent",
                                    arguments='{"text":"question"}',
                                    call_id="abc",
                                )
                            ],
                        ),
                    )
                )

        class Socket:
            async def receive_bytes(self):
                await asyncio.sleep(30)

            async def send_json(self, data):
                pass

        rt = Connection()
        with (
            patch.object(b, "connect", return_value=rt),
            patch.object(b, "key", "fake"),
            patch.object(b, "ask", return_value="answer") as ask,
        ):
            await b.realtime(Socket(), "Claude", "en", "marin")
            ask.assert_awaited_once_with("question", "Claude")
            self.assertEqual(rt.sent[-2]["item"]["output"], "answer")
            self.assertEqual(rt.sent[-1]["response"]["tool_choice"], "none")


if __name__ == "__main__":
    unittest.main()
