"""Synthetic tests for owner-managed keys; no provider or network traffic."""

import json
import os
import secrets
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import bridge
import providers
import relay_keys

ORIGIN = "https://relay.example.org"
HEADERS = {"Origin": ORIGIN, "X-Relay": "1"}
FAKE = "sk-test-" + "x" * 24


class KeyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        state = Path(temp.name) / "state"
        state.mkdir(mode=0o700)
        self.key = AESGCM(secrets.token_bytes(32))
        self.store = relay_keys.KeyStore(state / "keys.json", lambda: self.key)
        self.codes = []
        self.signed_in = True
        for p in (
            patch.dict(os.environ, {"ANTHROPIC_API_KEY": "server-value-1234"}, clear=True),
            patch.object(bridge, "demo", False),
            patch.object(bridge, "key", None),
            patch.object(providers, "history", {("s", "API"): ["old"]}),
            patch.object(providers, "routes", deepcopy({"API": {"kind": "chat", "key": "CUSTOM_KEY"}})),
        ):
            p.start()
            self.addCleanup(p.stop)

        def confirm(req, code):
            self.codes.append(code)
            if code != "123456":
                raise HTTPException(403)

        app = FastAPI()
        app.include_router(
            relay_keys.keys_router(
                origin=ORIGIN,
                owner=lambda req: self.signed_in,
                confirm=confirm,
                store=self.store,
                server_values={"ANTHROPIC_API_KEY": "server-value-1234"},
            )
        )
        self.client = TestClient(app, base_url=ORIGIN, headers=HEADERS)

    def post(self, body):
        return self.client.post("/api/keys", json=body)

    def test_listing_never_returns_values(self):
        self.post({"name": "OPENAI_API_KEY", "value": FAKE, "code": "123456"})
        r = self.client.get("/api/keys")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(FAKE, r.text)
        self.assertNotIn("server-value", r.text)
        keys = {k["name"]: k["source"] for k in r.json()["keys"]}
        self.assertEqual(keys["OPENAI_API_KEY"], "app")
        self.assertEqual(keys["ANTHROPIC_API_KEY"], "server")
        self.assertIsNone(keys["ELEVENLABS_KEY"])
        self.assertIn("CUSTOM_KEY", keys)

    def test_set_encrypts_applies_and_clears_history(self):
        self.assertEqual(self.post({"name": "OPENAI_API_KEY", "value": FAKE, "code": "123456"}).json(), {"ok": True})
        self.assertEqual(os.environ["OPENAI_API_KEY"], FAKE)
        self.assertEqual(bridge.key, FAKE)
        self.assertEqual(providers.history, {})
        raw = self.store.path.read_text()
        self.assertNotIn(FAKE, raw)
        self.assertEqual(self.store.path.stat().st_mode & 0o077, 0)
        os.environ.pop("OPENAI_API_KEY")
        self.store.apply()
        self.assertEqual(os.environ["OPENAI_API_KEY"], FAKE)

    def test_value_bound_to_name(self):
        self.post({"name": "OPENAI_API_KEY", "value": FAKE, "code": "123456"})
        data = json.loads(self.store.path.read_text())
        data["HERMES_KEY"] = data.pop("OPENAI_API_KEY")
        self.store.path.write_text(json.dumps(data))
        os.environ.pop("OPENAI_API_KEY")
        self.store.apply()
        self.assertNotIn("HERMES_KEY", os.environ)

    def test_needs_code_owner_and_headers(self):
        self.assertEqual(self.post({"name": "OPENAI_API_KEY", "value": FAKE, "code": "000000"}).status_code, 403)
        self.assertNotIn("OPENAI_API_KEY", os.environ)
        r = self.client.post("/api/keys", json={"name": "OPENAI_API_KEY", "value": FAKE, "code": "123456"}, headers={"X-Relay": "0"})
        self.assertEqual(r.status_code, 403)
        self.signed_in = False
        self.assertEqual(self.post({"name": "OPENAI_API_KEY", "value": FAKE, "code": "123456"}).status_code, 401)
        self.assertEqual(self.client.get("/api/keys").status_code, 401)

    def test_rejects_unknown_names_bad_values_and_extra_fields(self):
        for body in (
            {"name": "PATH", "value": FAKE, "code": "123456"},
            {"name": "OPENAI_API_KEY", "value": "has space " + FAKE, "code": "123456"},
            {"name": "OPENAI_API_KEY", "value": "short", "code": "123456"},
            {"name": "OPENAI_API_KEY", "value": FAKE, "code": "123456", "extra": 1},
        ):
            self.assertEqual(self.post(body).status_code, 400, body)
        self.assertEqual(self.codes, [])

    def test_remove_falls_back_to_server_value(self):
        self.post({"name": "ANTHROPIC_API_KEY", "value": FAKE, "code": "123456"})
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], FAKE)
        self.post({"name": "ANTHROPIC_API_KEY", "value": None, "code": "123456"})
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "server-value-1234")
        self.post({"name": "OPENAI_API_KEY", "value": FAKE, "code": "123456"})
        self.post({"name": "OPENAI_API_KEY", "value": None, "code": "123456"})
        self.assertNotIn("OPENAI_API_KEY", os.environ)

    def test_demo_is_read_only(self):
        with patch.object(bridge, "demo", True):
            self.assertEqual(self.post({"name": "OPENAI_API_KEY", "value": FAKE, "code": "123456"}).status_code, 409)


if __name__ == "__main__":
    unittest.main()
