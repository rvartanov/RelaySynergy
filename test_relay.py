import asyncio
import gzip
import os
import secrets
import socket
import tempfile
from pathlib import Path

import pyotp
import auth
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import uvicorn
from fastapi.testclient import TestClient
from mcp.server.mcpserver import MCPServer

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

    def test_mcp_credential_expires(self):
        day = s.end_of_day("2027-06-30")
        self.assertEqual(day, 1814400000)
        for unset in (None, ""):
            self.assertEqual(s.end_of_day(unset), float("inf"))
        with self.assertLogs("uvicorn.error", "ERROR"):
            for wrong in ("30-06-2027", " ", "9999-12-31"):
                self.assertEqual(s.end_of_day(wrong), 0)

    def test_settings_show_an_expired_mcp_credential(self):
        self.login()
        for end, status in ((float("inf"), "configured"), (0, "missing")):
            with patch.object(s, "token_end", end):
                services = self.client.get("/api/settings").json()["services"]
                inbound = next(i for i in services if i["setup"] == "inbound")
                self.assertEqual(inbound["status"], status)

    def test_mcp(self):
        with self.client as c:
            self.assertEqual(c.post("/mcp/").status_code, 401)
            headers = {
                "Accept": "application/json, text/event-stream",
                "Authorization": "Bearer " + self.token,
            }
            call = dict(jsonrpc="2.0", method="tools/list", id=1)
            day = s.end_of_day("2027-06-30")
            for now, status in ((day - 1, 200), (day, 401)):
                with patch.object(s, "token_end", day), patch.object(s.time, "time", return_value=now):
                    self.assertEqual(c.post("/mcp/", headers=headers, json=call).status_code, status)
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
            # The client must read why nothing came back, or it will simply try again.
            for problem, told in ((b.Problem("Delivery uncertain."), True), (ValueError("internal"), False)):
                with patch.object(b, "ask", AsyncMock(side_effect=problem)):
                    r = c.post("/mcp/", headers=headers, json=dict(
                        jsonrpc="2.0", method="tools/call", id=2,
                        params=dict(name="ask_agent", arguments={"agent": "Demo", "text": "Hi"})))
                self.assertTrue(r.json()["result"]["isError"])
                self.assertEqual(str(problem) in r.text, told)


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


class RemoteTool(unittest.IsolatedAsyncioTestCase):
    async def test_reply_and_failure_over_http(self):
        remote = MCPServer("Remote")

        @remote.tool()
        async def shout(text: str) -> str:
            if text == "fail":
                raise ValueError("internal")
            return text.upper()

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
            running = uvicorn.Server(uvicorn.Config(remote.streamable_http_app(), log_level="critical"))
            task = asyncio.create_task(running.serve(sockets=[sock]))
            try:
                while not running.started:
                    await asyncio.sleep(0.01)
                with patch.dict(p.routes, {"Remote": dict(kind="mcp", url=url, tool="shout")}):
                    self.assertEqual(await p.chat("Remote", "hello"), "HELLO")
                    with self.assertRaisesRegex(p.Problem, "Remote tool failed"):
                        await p.chat("Remote", "fail")
            finally:
                running.should_exit = True
                await task


class Chain(unittest.IsolatedAsyncioTestCase):
    async def test_nothing_leaves_after_sign_out(self):
        ws = AsyncMock()
        ws.receive_bytes.return_value = bytes(48000)
        signed_out = b.Problem("Signed out.")
        # Signed out before the audio goes to a transcriber, and during the transcription.
        for checks, heard in (([signed_out], 0), ([None, signed_out], 1)):
            with (patch.object(b, "local_text", return_value="hello") as text,
                  patch.object(b, "ask", AsyncMock()) as ask, self.assertRaises(b.Problem)):
                await b.chain(ws, "Demo", "Whisper", "Device", "en", "", AsyncMock(side_effect=checks))
            self.assertEqual(text.call_count, heard)
            ask.assert_not_awaited()


class Routes(unittest.IsolatedAsyncioTestCase):
    async def test_agents(self):
        p.history.clear()
        with (
            patch.dict(
                p.routes,
                {
                    "A": dict(kind="anthropic", model="abc", max_tokens=16000),
                    "B": dict(kind="chat", model="hermes-agent"),
                },
            ),
            patch.object(p, "request", new_callable=AsyncMock) as send,
        ):
            send.return_value = httpx.Response(
                200, json={"content": [dict(type="text", text="yes")]}
            )
            self.assertEqual(await p.chat("A", "hey"), "yes")
            self.assertEqual(send.call_args.kwargs["json"]["max_tokens"], 16000)
            send.return_value = httpx.Response(
                200, json={"choices": [{"message": {"content": "ok"}}]}
            )
            await p.chat("B", "hi")
            self.assertEqual(len(send.call_args.kwargs["json"]["messages"]), 1)
            await p.chat("B", "next")
            self.assertEqual(len(send.call_args.kwargs["json"]["messages"]), 3)
            await p.chat("B", "other", "mcp")
            self.assertEqual(len(send.call_args.kwargs["json"]["messages"]), 1)

    async def test_thinking_level(self):
        self.addCleanup(p.refused_levels.clear)
        p.history.clear()
        refused = p.Problem("no")
        refused.status = 400
        answer = httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
        shapes = {
            "GPT": ("chat", {"reasoning_effort": "low"}),
            "OpenRouter": ("chat", {"reasoning": {"effort": "low"}}),
            "Claude": ("anthropic", {"output_config": {"effort": "low"}}),
        }
        for name, (kind, fields) in shapes.items():
            with (
                patch.dict(p.routes, {name: dict(kind=kind, model="m", effort="low")}),
                patch.object(p, "request", new_callable=AsyncMock) as send,
            ):
                send.return_value = answer if kind == "chat" else httpx.Response(
                    200, json={"content": [dict(type="text", text="ok")]})
                self.assertEqual(await p.chat(name, "hi"), "ok")
                body = send.call_args.kwargs["json"]
                self.assertEqual({k: body[k] for k in fields}, fields)
                self.assertNotIn("kind", body)
        with (
            patch.dict(p.routes, {"GPT": dict(kind="chat", model="m", effort="low")}),
            patch.object(p, "request", new_callable=AsyncMock) as send,
        ):
            send.side_effect = [refused, answer]
            self.assertEqual(await p.chat("GPT", "again"), "ok")
            self.assertEqual(send.await_count, 2)
            self.assertNotIn("reasoning_effort", send.call_args.kwargs["json"])
            # The refusal is remembered: the next question goes out once, without the level.
            send.reset_mock()
            send.side_effect = [answer]
            self.assertEqual(await p.chat("GPT", "next"), "ok")
            self.assertNotIn("reasoning_effort", send.call_args.kwargs["json"])
            p.refused_levels.clear()
            # Any other failure may have been handled already, so it is never repeated.
            for status in (429, 500, None):
                failed = p.Problem("no")
                failed.status = status
                send.reset_mock()
                send.side_effect = failed
                with self.assertRaises(p.Problem):
                    await p.chat("GPT", "once")
                self.assertEqual(send.await_count, 1)

    async def test_refusal_is_said_and_not_remembered(self):
        p.history.clear()
        with (
            patch.dict(p.routes, {"Claude": dict(kind="anthropic", model="m")}),
            patch.object(p, "request", new_callable=AsyncMock) as send,
            self.assertRaisesRegex(p.Problem, "declined"),
        ):
            send.return_value = httpx.Response(200, json={"content": [], "stop_reason": "refusal"})
            await p.chat("Claude", "hi")
        self.assertFalse(p.history.get(("web", "Claude")))

    async def test_provider_answer_is_limited_by_received_bytes(self):
        seen = []
        real = httpx.AsyncClient

        async def ask(content, headers=None):
            def handler(request):
                seen.append(request.headers["accept-encoding"])
                return httpx.Response(200, headers=headers, stream=httpx.ByteStream(content))

            fake = httpx.MockTransport(handler)
            with (patch.dict(p.routes, {"X": dict(kind="chat", url="https://x.invalid")}),
                  patch.object(p.httpx, "AsyncClient", lambda **kw: real(transport=fake, **kw))):
                return await p.request("X", json={})

        self.assertEqual((await ask(b'{"ok": 1}')).json(), {"ok": 1})
        with self.assertRaises(p.Problem):
            await ask(gzip.compress(b"{}"), headers={"content-encoding": "gzip"})
        with self.assertRaises(p.Problem):
            await ask(bytes(12 * 1024 * 1024 + 1))
        self.assertEqual(set(seen), {"identity"})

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


if __name__ == "__main__":
    unittest.main()
