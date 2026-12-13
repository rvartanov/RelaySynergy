import os
import asyncio
import json
import secrets
import tempfile
from pathlib import Path

import pyotp
import auth
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

import bridge as b
import providers as p
import relay_prefs
import server as s


class WebFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        key = root / "auth.key"
        key.touch(mode=0o600)
        key.write_bytes(secrets.token_bytes(32))
        self.owner = auth.OwnerAuth(s.origin, root / "state", key)
        self.password = secrets.token_urlsafe(24)
        self.token = secrets.token_urlsafe(32)
        self.otp = pyotp.TOTP(pyotp.random_base32())
        self.owner.provision(
            "owner", self.password, self.otp.secret, self.otp.at(self.otp_now() - 30)
        )
        self.enterContext(patch.object(s.app.state, "auth", self.owner))
        self.enterContext(patch.object(s, "token_hash", auth.digest(self.token).hex()))
        self.enterContext(patch.object(b, "demo", True))
        prefs = relay_prefs.Prefs()
        prefs.path = root / "state" / "preferences.json"
        self.enterContext(patch.object(relay_prefs, "prefs", prefs))
        self.client = TestClient(
            s.app, base_url=s.origin, headers={"origin": s.origin, "X-Relay": "1"}
        )

    @staticmethod
    def otp_now():
        return int(auth.time.time())

    def primary(self):
        r = self.client.post(
            "/auth/password", json={"username": "owner", "password": self.password}
        )
        self.assertEqual(r.status_code, 200, r.text)

    def login(self):
        self.primary()
        self.assertEqual(
            self.client.post("/auth/totp", json={"code": self.otp.now()}).status_code,
            200,
        )


class Web(WebFixture):
    def test_auth(self):
        self.assertEqual(self.client.post("/ask", json={}).status_code, 401)
        self.assertEqual(
            self.client.post(
                "/auth/password",
                headers={"origin": "https://other.invalid"},
                json={"password": self.password},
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
                "Authorization": "Bearer " + self.token,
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


class Studio(WebFixture):
    def test_studio_choices_follow_the_owner(self):
        r = self.client.post("/studio", json={"mode": "live"})
        self.assertEqual(r.status_code, 401)
        self.login()
        for bad in ({"mode": "shell"}, {"agent": "Nobody"}, {"other": "x"}, {"voice": 3}):
            self.assertEqual(self.client.post("/studio", json=bad).status_code, 400, bad)
        self.assertEqual(self.client.post("/studio", json={"mode": "live", "voice": "any-device-voice"}).status_code, 200)
        self.assertEqual(self.client.get("/info").json()["studio"]["mode"], "live")

    def test_auto_language(self):
        self.login()
        self.assertEqual(self.client.post("/studio", json={"ui": "auto", "lang": "auto"}).status_code, 200)
        studio = self.client.get("/info").json()["studio"]
        self.assertEqual((studio["ui"], studio["lang"]), ("auto", "auto"))
        self.assertEqual(self.client.post("/studio", json={"ui": "fr"}).status_code, 400)


class AutoLanguage(unittest.TestCase):
    def test_speech_services_detect_the_language(self):
        self.assertEqual(b.languages[0], "auto")
        self.assertIsNone(b.spoken("auto"))
        self.assertEqual(b.spoken("nl"), "nl")
        self.assertEqual(b.language_field("auto"), {})
        self.assertEqual(b.language_field("en"), {"language": "en"})
        self.assertIn("the language the speaker uses", b.realtime_session("auto", "marin")["instructions"])


class Keys(WebFixture):
    def test_owner_adds_and_reads_key_without_code(self):
        fake = "sk-test-" + "y" * 24
        body = {"action": "add", "name": "OPENAI_API_KEY", "value": fake, "label": "Test"}
        with patch.object(b, "demo", False), patch.dict("os.environ", {}, clear=False):
            r = self.client.post("/api/keys", json=body)
            self.assertEqual(r.status_code, 401, r.text)
            self.login()
            r = self.client.post("/api/keys", json=body)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(os.environ["OPENAI_API_KEY"], fake)
            listing = self.client.get("/api/keys")
            entry = next(e for e in listing.json()["names"] if e["name"] == "OPENAI_API_KEY")
            self.assertEqual(entry["items"][-1]["value"], fake)
            r = self.client.post("/api/keys", json={"action": "remove", "name": "OPENAI_API_KEY", "id": entry["items"][-1]["id"]})
            self.assertEqual(r.status_code, 200, r.text)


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
