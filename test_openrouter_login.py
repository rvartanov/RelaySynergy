"""Signing in with an OpenRouter account, against a made-up OpenRouter; no network."""

import base64
import hashlib
import json
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

import httpx

import openrouter_login as login
import providers as pr
import server as s
import test_relay

KEY = "sk-or-test-" + "x" * 24


class LoginTests(test_relay.WebFixture):
    def setUp(self):
        super().setUp()
        self.add = Mock(return_value="0" * 16)
        for p in (
            patch.object(s.key_store, "add", self.add),
            patch.object(s.b, "demo", False),
            patch.dict(pr.history),
            patch.dict(pr.routes),
        ):
            p.start()
            self.addCleanup(p.stop)

    def start(self):
        r = self.client.post("/connect/openrouter")
        self.assertEqual(r.status_code, 200)
        url = urlsplit(r.json()["url"])
        self.assertEqual((url.scheme, url.netloc, url.path), ("https", "openrouter.ai", "/auth"))
        return {k: v[0] for k, v in parse_qs(url.query).items()}

    def back(self, **params):
        r = self.client.get("/return/openrouter", params=params, follow_redirects=False)
        return r.status_code, r.headers.get("location")

    def test_needs_the_signed_in_owner_and_this_site(self):
        self.assertEqual(self.client.post("/connect/openrouter").status_code, 403)
        self.assertEqual(self.back(code="c", state="s")[0], 403)
        self.login()
        self.assertEqual(
            self.client.post("/connect/openrouter", headers={"origin": "https://other.invalid"}).status_code, 403)
        with patch.object(s.b, "demo", True):
            self.assertEqual(self.client.post("/connect/openrouter").status_code, 403)
        pr.routes["Corp"] = {"kind": "chat", "url": "https://llm.example.org/v1", "model": "m", "key": login.NAME}
        self.assertEqual(self.client.post("/connect/openrouter").status_code, 403)

    def test_key_is_stored_once(self):
        self.login()
        asked = self.start()
        self.assertEqual(asked["callback_url"], s.origin + "/return/openrouter")
        self.assertEqual(asked["code_challenge_method"], "S256")
        pr.history["web", "GPT"] = ["old"]
        with patch.object(login, "exchange", AsyncMock(return_value=KEY)) as exchange:
            self.assertEqual(self.back(code="c", state=asked["state"]), (303, "/settings.html#openrouter-ok"))
            code, verifier = exchange.await_args.args
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            self.assertEqual((code, challenge), ("c", asked["code_challenge"]))
            self.assertNotIn(verifier, json.dumps(asked))
            self.add.assert_called_once_with(login.NAME, KEY, "OpenRouter")
            self.assertFalse(pr.history)
            self.assertEqual(self.back(code="c", state=asked["state"])[1], "/settings.html#openrouter-failed")
            self.assertEqual(exchange.await_count, 1)

    def test_other_state_denial_and_late_answer_store_nothing(self):
        self.login()
        with patch.object(login, "exchange", AsyncMock(return_value=KEY)) as exchange:
            for change in ({"state": "other"}, {"code": ""}, {"state": ""}):
                asked = self.start()
                answer = {"code": "c", "state": asked["state"]} | change
                self.assertEqual(self.back(**answer)[1], "/settings.html#openrouter-failed")
            with patch.object(login, "SECONDS", -1):
                asked = self.start()
            self.assertEqual(self.back(code="c", state=asked["state"])[1], "/settings.html#openrouter-failed")
            # A newer sign-in replaces the earlier one.
            first = self.start()
            self.start()
            self.assertEqual(self.back(code="c", state=first["state"])[1], "/settings.html#openrouter-failed")
            exchange.assert_not_awaited()
        self.add.assert_not_called()

    def test_another_session_cannot_finish_it(self):
        self.login()
        asked = self.start()
        with (
            patch.object(login, "exchange", AsyncMock(return_value=KEY)) as exchange,
            patch.object(type(self.owner), "phase", lambda *a: "active"),
        ):
            self.client.cookies.clear()
            self.assertEqual(self.back(code="c", state=asked["state"])[1], "/settings.html#openrouter-failed")
            exchange.assert_not_awaited()

    def test_signed_out_during_the_exchange(self):
        self.login()
        asked = self.start()

        async def slow(*_):
            with self.owner.open() as db:
                db.execute("DELETE FROM sessions")
            return KEY

        with patch.object(login, "exchange", slow):
            self.assertEqual(self.back(code="c", state=asked["state"])[0], 403)
        self.add.assert_not_called()

    def test_bad_answers_fail_without_echo(self):
        self.login()
        real = httpx.AsyncClient
        for status, answer in ((403, {"key": KEY}), (302, {}), (200, {}), (200, {"key": 5}), (200, {"key": "a b" * 9}),
                               (200, ["x"]), (200, None), (200, {"key": KEY, "more": "x" * 70000})):
            asked = self.start()
            seen = []

            def handler(request, status=status, answer=answer, seen=seen):
                seen.append(request)
                return httpx.Response(status, json=answer, headers={"location": "https://other.invalid/"})

            with patch.object(httpx, "AsyncClient", lambda handler=handler, **kw: real(
                    transport=httpx.MockTransport(handler), **kw)):
                self.assertEqual(self.back(code="c", state=asked["state"]), (303, "/settings.html#openrouter-failed"))
            self.assertEqual([str(r.url) for r in seen], [login.EXCHANGE])
        self.add.assert_not_called()

    def test_full_store_is_said_before_a_key_is_made(self):
        self.login()
        with patch.object(s.key_store, "has_room", return_value=False):
            self.assertEqual(self.client.post("/connect/openrouter").status_code, 409)
