"""Synthetic tests for owner-managed keys; no provider or network traffic."""

import asyncio
import json
import os
import secrets
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI
from fastapi.testclient import TestClient

import ai_list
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
        self.signed_in = True
        for p in (
            patch.dict(os.environ, {"ANTHROPIC_API_KEY": "server-value-1234"}, clear=True),
            patch.object(bridge, "demo", False),
            patch.object(bridge, "key", None),
            patch.object(providers, "history", {("s", "API"): ["old"]}),
            patch.object(providers, "routes", deepcopy({"API": {"kind": "chat", "key": "CUSTOM_KEY"}})),
            patch.object(providers, "BUILTIN", {}),
            patch.object(providers, "BLOCKED_KEYS", set()),
            patch.object(providers, "KEY_MODELS", {}),
        ):
            p.start()
            self.addCleanup(p.stop)

        self.store.server = {"ANTHROPIC_API_KEY": "server-value-1234"}
        app = FastAPI()
        app.include_router(relay_keys.keys_router(origin=ORIGIN, owner=lambda req: self.signed_in, store=self.store))
        self.client = TestClient(app, base_url=ORIGIN, headers=HEADERS)

    def post(self, body):
        return self.client.post("/api/keys", json=body)

    def add(self, name, value=FAKE, label=""):
        r = self.post({"action": "add", "name": name, "value": value, "label": label})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def entry(self, name):
        return next(e for e in self.client.get("/api/keys").json()["names"] if e["name"] == name)

    def test_listing_shows_owner_values_but_not_server_values(self):
        self.add("OPENAI_API_KEY", label="Work")
        r = self.client.get("/api/keys")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertNotIn("server-value", r.text)
        e = self.entry("OPENAI_API_KEY")
        self.assertEqual([(k["label"], k["value"]) for k in e["items"]], [("Work", FAKE)])
        self.assertEqual(e["active"], e["items"][0]["id"])
        a = self.entry("ANTHROPIC_API_KEY")
        self.assertEqual((a["items"], a["server"], a["active"]), ([], True, "server"))
        self.assertIsNone(self.entry("ELEVENLABS_KEY")["active"])
        self.assertIn("CUSTOM_KEY", [e["name"] for e in r.json()["names"]])

    def test_add_encrypts_applies_and_clears_history(self):
        self.add("OPENAI_API_KEY")
        self.assertEqual(os.environ["OPENAI_API_KEY"], FAKE)
        self.assertEqual(bridge.key, FAKE)
        self.assertEqual(providers.history, {})
        raw = self.store.path.read_text()
        self.assertNotIn(FAKE, raw)
        self.assertEqual(self.store.path.stat().st_mode & 0o077, 0)
        os.environ.pop("OPENAI_API_KEY")
        self.store.apply()
        self.assertEqual(os.environ["OPENAI_API_KEY"], FAKE)

    def test_several_keys_and_selection(self):
        first = self.add("OPENAI_API_KEY", "sk-first-" + "a" * 20, "Home")
        second = self.add("OPENAI_API_KEY", "sk-second-" + "b" * 20, "Work")
        self.assertTrue(os.environ["OPENAI_API_KEY"].startswith("sk-second"))
        self.assertEqual(self.post({"action": "select", "name": "OPENAI_API_KEY", "id": first}).status_code, 200)
        self.assertTrue(os.environ["OPENAI_API_KEY"].startswith("sk-first"))
        os.environ.pop("OPENAI_API_KEY")
        self.store.apply()
        self.assertTrue(os.environ["OPENAI_API_KEY"].startswith("sk-first"))
        self.post({"action": "remove", "name": "OPENAI_API_KEY", "id": first})
        self.assertTrue(os.environ["OPENAI_API_KEY"].startswith("sk-second"))
        self.post({"action": "label", "name": "OPENAI_API_KEY", "id": second, "label": "Main"})
        self.assertEqual(self.entry("OPENAI_API_KEY")["items"][0]["label"], "Main")

    def test_value_bound_to_name_and_id(self):
        ident = self.add("OPENAI_API_KEY")
        data = json.loads(self.store.path.read_text())
        data["names"]["HERMES_KEY"] = data["names"].pop("OPENAI_API_KEY")
        self.store.path.write_text(json.dumps(data))
        os.environ.pop("OPENAI_API_KEY")
        self.store.apply()
        self.assertNotIn("HERMES_KEY", os.environ)
        self.assertIn("HERMES_KEY", providers.BLOCKED_KEYS)
        data["names"]["HERMES_KEY"]["items"][0]["id"] = "0" * 16
        data["names"]["HERMES_KEY"]["active"] = "0" * 16
        data["names"]["OPENAI_API_KEY"] = data["names"].pop("HERMES_KEY")
        self.store.path.write_text(json.dumps(data))
        self.store.apply()
        self.assertNotIn("OPENAI_API_KEY", os.environ)
        self.assertNotEqual(ident, "0" * 16)

    def test_reads_version_one_store(self):
        nonce = secrets.token_bytes(12)
        sealed = nonce + self.key.encrypt(nonce, FAKE.encode(), b"relaysynergy-key:OPENAI_API_KEY")
        import base64

        self.store.path.write_text(json.dumps({"OPENAI_API_KEY": {"v": base64.b64encode(sealed).decode(), "at": 1}}))
        self.store.path.chmod(0o600)
        self.store.apply()
        self.assertEqual(os.environ["OPENAI_API_KEY"], FAKE)
        legacy = self.entry("OPENAI_API_KEY")["items"][0]["id"]
        self.assertEqual(self.entry("OPENAI_API_KEY")["items"][0]["id"], legacy)  # stable id
        self.assertEqual(self.post({"action": "label", "name": "OPENAI_API_KEY", "id": legacy, "label": "Old"}).status_code, 200)
        self.add("OPENAI_API_KEY", "sk-new-" + "c" * 20)
        values = [k["value"] for k in self.entry("OPENAI_API_KEY")["items"]]
        self.assertEqual(values, [FAKE, "sk-new-" + "c" * 20])
        self.assertEqual(self.post({"action": "select", "name": "OPENAI_API_KEY", "id": legacy}).status_code, 200)
        self.assertEqual(os.environ["OPENAI_API_KEY"], FAKE)
        self.assertEqual(self.post({"action": "remove", "name": "OPENAI_API_KEY", "id": legacy}).status_code, 200)
        self.assertEqual(os.environ["OPENAI_API_KEY"], "sk-new-" + "c" * 20)

    def test_v1_key_can_be_removed_before_any_other_write(self):
        import base64

        nonce = secrets.token_bytes(12)
        sealed = nonce + self.key.encrypt(nonce, FAKE.encode(), b"relaysynergy-key:OPENAI_API_KEY")
        self.store.path.write_text(json.dumps({"OPENAI_API_KEY": {"v": base64.b64encode(sealed).decode(), "at": 1}}))
        self.store.path.chmod(0o600)
        self.store.apply()
        legacy = self.entry("OPENAI_API_KEY")["items"][0]["id"]
        self.assertEqual(self.post({"action": "remove", "name": "OPENAI_API_KEY", "id": legacy}).status_code, 200)
        self.assertNotIn("OPENAI_API_KEY", os.environ)

    def test_removing_active_key_with_server_value(self):
        a = self.add("ANTHROPIC_API_KEY", "sk-a-" + "a" * 20)
        b = self.add("ANTHROPIC_API_KEY", "sk-b-" + "b" * 20)
        self.post({"action": "select", "name": "ANTHROPIC_API_KEY", "id": a})
        self.post({"action": "remove", "name": "ANTHROPIC_API_KEY", "id": a})
        self.assertEqual(self.entry("ANTHROPIC_API_KEY")["active"], b)
        self.post({"action": "remove", "name": "ANTHROPIC_API_KEY", "id": b})
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "server-value-1234")

    def test_server_choice_without_server_value_switches_off(self):
        self.add("ANTHROPIC_API_KEY")
        self.post({"action": "select", "name": "ANTHROPIC_API_KEY", "id": "server"})
        self.store.server = {}
        self.store.apply()
        self.assertNotIn("ANTHROPIC_API_KEY", os.environ)

    def test_corrupt_entry_is_replaced_on_write(self):
        self.store.path.write_text(json.dumps({"v": 2, "names": {"HERMES_KEY": "x"}}))
        self.store.path.chmod(0o600)
        self.add("HERMES_KEY")
        self.assertEqual(os.environ["HERMES_KEY"], FAKE)

    def test_cipher_failure_writes_nothing(self):
        self.add("OPENAI_API_KEY")
        before = self.store.path.read_text()
        ident = self.entry("OPENAI_API_KEY")["items"][0]["id"]

        def broken():
            raise ValueError("no auth key")

        self.store.cipher = broken
        self.assertEqual(self.post({"action": "remove", "name": "OPENAI_API_KEY", "id": ident}).status_code, 503)
        self.assertEqual(self.store.path.read_text(), before)
        self.assertEqual(os.environ["OPENAI_API_KEY"], FAKE)

    def test_stale_name_never_reaches_environment(self):
        a = self.add("CUSTOM_KEY", "sk-a-" + "a" * 20)
        self.add("CUSTOM_KEY", "sk-b-" + "b" * 20)
        providers.routes.clear()
        os.environ.pop("CUSTOM_KEY", None)
        self.post({"action": "remove", "name": "CUSTOM_KEY", "id": a})
        self.assertNotIn("CUSTOM_KEY", os.environ)

    def test_no_session_gets_no_values(self):
        self.add("OPENAI_API_KEY")
        self.signed_in = False
        r = self.client.get("/api/keys")
        self.assertEqual(r.status_code, 401)
        self.assertNotIn(FAKE, r.text)

    def test_needs_owner_and_headers_but_no_code(self):
        r = self.client.post("/api/keys", json={"action": "add", "name": "OPENAI_API_KEY", "value": FAKE}, headers={"X-Relay": "0"})
        self.assertEqual(r.status_code, 403)
        self.signed_in = False
        self.assertEqual(self.post({"action": "add", "name": "OPENAI_API_KEY", "value": FAKE}).status_code, 401)
        self.assertEqual(self.client.get("/api/keys").status_code, 401)
        self.signed_in = True
        self.assertEqual(self.post({"action": "add", "name": "OPENAI_API_KEY", "value": FAKE}).status_code, 200)

    def test_rejects_unknown_names_bad_values_and_extra_fields(self):
        for body in (
            {"action": "add", "name": "PATH", "value": FAKE},
            {"action": "add", "name": "OPENAI_API_KEY", "value": "has space " + FAKE},
            {"action": "add", "name": "OPENAI_API_KEY", "value": "short"},
            {"action": "add", "name": "OPENAI_API_KEY", "value": FAKE, "extra": 1},
            {"action": "add", "name": "OPENAI_API_KEY", "value": FAKE, "label": "a\nb"},
            {"action": "add", "name": "OPENAI_API_KEY", "value": FAKE, "label": "x" * 61},
            {"action": "select", "name": "OPENAI_API_KEY", "id": "../x"},
            {"action": "drop", "name": "OPENAI_API_KEY"},
            {"name": "OPENAI_API_KEY", "value": FAKE, "code": "123456"},
        ):
            self.assertEqual(self.post(body).status_code, 400, body)
        self.assertNotIn("OPENAI_API_KEY", os.environ)
        self.assertEqual(self.post({"action": "select", "name": "OPENAI_API_KEY", "id": "0" * 16}).status_code, 404)
        self.assertEqual(self.post({"action": "select", "name": "OPENAI_API_KEY", "id": "server"}).status_code, 404)

    def test_server_value_is_a_choice_and_fallback(self):
        ident = self.add("ANTHROPIC_API_KEY")
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], FAKE)
        self.post({"action": "select", "name": "ANTHROPIC_API_KEY", "id": "server"})
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "server-value-1234")
        self.post({"action": "select", "name": "ANTHROPIC_API_KEY", "id": ident})
        self.post({"action": "remove", "name": "ANTHROPIC_API_KEY", "id": ident})
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "server-value-1234")
        ident = self.add("OPENAI_API_KEY")
        self.post({"action": "remove", "name": "OPENAI_API_KEY", "id": ident})
        self.assertNotIn("OPENAI_API_KEY", os.environ)

    def test_unreadable_key_is_switched_off_not_replaced(self):
        self.add("ANTHROPIC_API_KEY")
        self.key = AESGCM(secrets.token_bytes(32))  # auth key replaced
        os.environ["ANTHROPIC_API_KEY"] = "server-value-1234"
        self.store.apply()
        self.assertNotIn("ANTHROPIC_API_KEY", os.environ)
        e = self.entry("ANTHROPIC_API_KEY")
        self.assertTrue(e["blocked"])
        self.assertIsNone(e["items"][0]["value"])
        self.add("ANTHROPIC_API_KEY")
        e = self.entry("ANTHROPIC_API_KEY")
        self.assertFalse(e["blocked"])
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], FAKE)

    def test_storage_limits(self):
        with patch.object(relay_keys, "LIMIT", 200):
            self.assertEqual(self.post({"action": "add", "name": "OPENAI_API_KEY", "value": "k" * 300}).status_code, 413)
        self.assertNotIn("OPENAI_API_KEY", os.environ)
        for _ in range(relay_keys.MAX_PER_NAME):
            self.add("OPENAI_API_KEY")
        self.assertEqual(self.post({"action": "add", "name": "OPENAI_API_KEY", "value": FAKE}).status_code, 413)

    def test_builtin_route_follows_key(self):
        self.assertNotIn("GPT", providers.routes)
        ident = self.add("OPENAI_CHAT_KEY")
        self.assertEqual(providers.routes["GPT"]["key"], "OPENAI_CHAT_KEY")
        self.post({"action": "remove", "name": "OPENAI_CHAT_KEY", "id": ident})
        self.assertNotIn("GPT", providers.routes)

    def test_models_belong_to_each_key(self):
        a = self.add("OPENAI_CHAT_KEY", "sk-a-" + "a" * 20, "A")
        b = self.add("OPENAI_CHAT_KEY", "sk-b-" + "b" * 20, "B")
        # Without a fetched list only the default model is accepted.
        r = self.post({"action": "model", "name": "OPENAI_CHAT_KEY", "id": a, "field": "model", "model": "gpt-x"})
        self.assertEqual(r.status_code, 400)
        fetched = {"model": ["gpt-x", "gpt-y"]}
        with patch.object(relay_keys, "fetch_models", AsyncMock(return_value=fetched)) as fetch:
            self.assertEqual(self.post({"action": "models", "name": "OPENAI_CHAT_KEY", "id": a}).status_code, 200)
        self.assertEqual(fetch.await_args.args, ("OPENAI_CHAT_KEY", "sk-a-" + "a" * 20))
        self.assertEqual(self.post({"action": "model", "name": "OPENAI_CHAT_KEY", "id": a, "field": "model", "model": "gpt-x"}).status_code, 200)
        self.assertNotEqual(providers.routes["GPT"]["model"], "gpt-x")  # key B is active
        self.post({"action": "select", "name": "OPENAI_CHAT_KEY", "id": a})
        self.assertEqual(providers.routes["GPT"]["model"], "gpt-x")
        self.post({"action": "select", "name": "OPENAI_CHAT_KEY", "id": b})
        self.assertNotEqual(providers.routes["GPT"]["model"], "gpt-x")
        entry = self.entry("OPENAI_CHAT_KEY")
        self.assertEqual(entry["items"][0]["catalog"], fetched)
        self.assertEqual(entry["items"][0]["models"], {"model": "gpt-x"})

    def test_voice_models_follow_active_voice_key(self):
        ident = self.add("OPENAI_API_KEY")
        with patch.object(relay_keys, "fetch_models", AsyncMock(return_value={"stt_model": ["whisper-1"], "realtime_model": ["gpt-rt"]})):
            self.post({"action": "models", "name": "OPENAI_API_KEY", "id": ident})
        self.post({"action": "model", "name": "OPENAI_API_KEY", "id": ident, "field": "realtime_model", "model": "gpt-rt"})
        self.assertEqual(providers.key_model("OPENAI_API_KEY", "realtime_model", "x"), "gpt-rt")
        self.assertEqual(self.post({"action": "model", "name": "OPENAI_API_KEY", "id": ident, "field": "model", "model": "gpt-rt"}).status_code, 404)

    def test_model_list_error_never_echoes_provider_text(self):
        ident = self.add("OPENAI_API_KEY")
        with patch.object(relay_keys, "fetch_models", AsyncMock(side_effect=RuntimeError(FAKE))):
            r = self.post({"action": "models", "name": "OPENAI_API_KEY", "id": ident})
        self.assertEqual(r.status_code, 502)
        self.assertNotIn(FAKE, r.text)

    def fetch(self, name, entries):
        """fetch_models against a made-up provider answer; returns the lists and the request."""
        seen = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json={"data": entries})

        real = httpx.AsyncClient
        with patch.object(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler))):
            return asyncio.run(relay_keys.fetch_models(name, FAKE)), seen[0]

    def test_model_kinds(self):
        ids = ["gpt-4.1", "gpt-realtime", "gpt-4o-mini-transcribe", "whisper-1", "gpt-live-transcribe",
               "tts-1", "text-embedding-3", "o3", "gpt-image-2"]
        entries = [{"id": i} for i in ids]
        self.assertEqual(self.fetch("OPENAI_CHAT_KEY", entries)[0], {"model": ["o3", "gpt-4.1"], "levels": {}})
        self.assertEqual(
            self.fetch("OPENAI_API_KEY", entries)[0],
            {"stt_model": ["whisper-1", "gpt-4o-mini-transcribe"], "realtime_model": ["gpt-realtime"]},
        )

    def test_key_goes_only_to_its_own_provider(self):
        for name, host in {
            "ANTHROPIC_API_KEY": "api.anthropic.com", "OPENAI_CHAT_KEY": "api.openai.com",
            "GEMINI_API_KEY": "generativelanguage.googleapis.com", "XAI_API_KEY": "api.grok.com",
            "OPENROUTER_API_KEY": "openrouter.ai",
        }.items():
            request = self.fetch(name, [])[1]
            self.assertEqual((request.url.scheme, request.url.host), ("https", host))
            self.assertNotIn(FAKE, str(request.url))
            provider = ai_list.BY_KEY[name]
            self.assertEqual(httpx.URL(provider.url).host, host)

    def test_key_of_the_operators_own_service_stays_there(self):
        providers.routes["Corp"] = {"kind": "chat", "url": "https://llm.example.org/v1", "model": "m", "key": "XAI_API_KEY"}
        ident = self.add("XAI_API_KEY")
        self.assertNotIn("Grok", providers.routes)
        with patch.object(relay_keys, "fetch_models", AsyncMock()) as fetch:
            r = self.post({"action": "models", "name": "XAI_API_KEY", "id": ident})
        self.assertGreaterEqual(r.status_code, 400)
        fetch.assert_not_awaited()
        self.assertEqual(self.entry("XAI_API_KEY")["items"][0]["models"], {})
        self.assertTrue(self.entry("OPENROUTER_API_KEY")["account"])
        providers.routes["Corp"]["key"] = "OPENROUTER_API_KEY"
        self.assertFalse(self.entry("OPENROUTER_API_KEY")["account"])
        providers.routes["Corp"]["key"] = "XAI_API_KEY"
        # The operator's own route to the same provider changes nothing.
        providers.routes["Corp"]["url"] = "https://api.grok.com/v1/chat/completions"
        providers.refresh_builtin()
        self.assertIn("Grok", providers.routes)

    def test_model_list_is_old_after_twelve_hours(self):
        def old(name):
            return self.entry(name)["items"][0]["old"]

        ident = self.add("XAI_API_KEY")
        self.assertTrue(old("XAI_API_KEY"))
        now = 1_800_000_000
        with patch.object(relay_keys.time, "time", return_value=now):
            self.store.set_catalog("XAI_API_KEY", ident, {"model": ["grok-a"], "levels": {}})
        for hours, expected in ((0, False), (11, False), (12, True), (-1, True)):
            with patch.object(relay_keys.time, "time", return_value=now + hours * 3600):
                self.assertEqual(old("XAI_API_KEY"), expected, hours)
        self.add("ELEVENLABS_KEY")
        self.assertFalse(old("ELEVENLABS_KEY"))  # no model choice, so no list to fetch

    def test_large_model_lists_make_room(self):
        ids = [self.add("OPENROUTER_API_KEY", label=str(n)) for n in range(relay_keys.MAX_PER_NAME)]
        models = [f"maker/a-model-with-a-long-name-{n}" for n in range(relay_keys.MAX_MODELS)]
        for ident in ids:
            self.store.set_catalog("OPENROUTER_API_KEY", ident, {"model": models, "levels": {m: ["low", "high"] for m in models}})
        self.assertLessEqual(self.store.path.stat().st_size, relay_keys.LIMIT)
        self.assertFalse(self.store.has_room("OPENROUTER_API_KEY"))
        self.assertTrue(self.store.has_room("XAI_API_KEY"))
        items = self.entry("OPENROUTER_API_KEY")["items"]
        self.assertTrue(all(i["readable"] for i in items))
        self.assertEqual(items[-1]["catalog"]["model"], models)  # the active key keeps its list

    def test_google_prefix_and_odd_entries(self):
        found = self.fetch("GEMINI_API_KEY", [
            {"id": "models/gemini-3.8-flash"}, {"id": "models/gemini-3.1-flash-image"}, {"id": 3}, "x",
            {"id": "gemini-<b>"},
        ])[0]
        self.assertEqual(found["model"], ["gemini-3.8-flash"])

    def test_levels_come_from_the_provider(self):
        found = self.fetch("ANTHROPIC_API_KEY", [
            {"id": "claude-a", "capabilities": {"effort": {"low": {"supported": True}, "max": {"supported": True},
                                                           "high": {"supported": False}}}},
            {"id": "claude-b"},
        ])[0]
        self.assertEqual(found["levels"], {"claude-a": ["low", "max"]})
        found = self.fetch("OPENROUTER_API_KEY", [
            {"id": "maker/one", "reasoning": {"supported_efforts": ["high", "low", "none", "minimal"]}},
            {"id": "maker/two"},
            {"id": "maker/one:batch"},
        ])[0]
        self.assertEqual(found, {"model": ["maker/one", "maker/two"],
                                 "levels": {"maker/one": ["off", "low", "high"], "maker/two": []}})

    def test_level_belongs_to_key_and_model(self):
        ident = self.add("OPENROUTER_API_KEY")
        catalog = {"model": ["m/deep", "m/plain", "m/few"],
                   "levels": {"m/deep": ["low", "high", "max"], "m/plain": [], "m/few": ["medium", "high"]}}
        self.store.set_catalog("OPENROUTER_API_KEY", ident, catalog)

        def choose(field, value):
            return self.post({"action": "model", "name": "OPENROUTER_API_KEY", "id": ident, "field": field, "model": value}).status_code

        self.assertEqual(choose("model", "m/deep"), 200)
        self.assertEqual(providers.routes["OpenRouter"]["effort"], "low")
        self.assertEqual(choose("effort", "medium"), 400)
        self.assertEqual(choose("effort", "max"), 200)
        self.assertEqual(providers.routes["OpenRouter"]["effort"], "max")
        self.assertEqual(choose("model", "m/few"), 200)
        self.assertEqual(providers.routes["OpenRouter"]["effort"], "high")  # the nearest it takes
        self.assertEqual(choose("model", "m/plain"), 200)
        self.assertIsNone(providers.routes["OpenRouter"]["effort"])
        self.assertEqual(self.entry("OPENROUTER_API_KEY")["items"][0]["levels"], [])
        voice = self.add("OPENAI_API_KEY")
        self.assertEqual(self.post({"action": "model", "name": "OPENAI_API_KEY", "id": voice, "field": "effort", "model": "low"}).status_code, 404)

    def test_model_that_left_the_list_stays_chosen(self):
        ident = self.add("XAI_API_KEY")
        self.store.set_catalog("XAI_API_KEY", ident, {"model": ["grok-a"], "levels": {}})
        self.store.set_model("XAI_API_KEY", ident, "model", "grok-a")
        self.store.set_catalog("XAI_API_KEY", ident, {"model": ["grok-b"], "levels": {}})
        self.assertEqual(providers.routes["Grok"]["model"], "grok-a")

    def test_voice_key_never_makes_gpt_an_agent(self):
        self.add("OPENAI_API_KEY")
        self.assertNotIn("GPT", providers.routes)

    def test_helpers_get_no_keys(self):
        self.add("OPENAI_API_KEY")
        self.assertNotIn(FAKE, providers.child_env().values())
        self.assertNotIn("ANTHROPIC_API_KEY", providers.child_env())

    def test_muse_secret_length(self):
        self.assertEqual(self.post({"action": "add", "name": "MUSE_MCP_SECRET", "value": "m" * 20}).status_code, 400)

    def test_settings_page_has_no_separate_keys_section(self):
        js = (Path(relay_keys.__file__).parent / "web" / "settings.js").read_text()
        self.assertNotIn('keys: t("Keys", "Sleutels")', js)
        self.assertIn('"/api/keys"', js)
        # Keys never ask for a code; only adding a passkey, in the account section, does.
        self.assertNotIn("one-time-code", js.split("function accountSection()")[0])

    def test_unreadable_muse_secret_blocks_file_fallback(self):
        import muse_mcp
        from providers import Problem

        providers.BLOCKED_KEYS.add("MUSE_MCP_SECRET")
        self.addCleanup(providers.BLOCKED_KEYS.discard, "MUSE_MCP_SECRET")
        with patch.dict(os.environ, {"MUSE_MCP_SECRET_FILE": "/nonexistent"}), self.assertRaises(Problem) as ctx:
            muse_mcp._secret()
        self.assertIn("unreadable", str(ctx.exception))

    def test_corrupt_store_switches_keys_off(self):
        self.store.path.write_text("not json")
        self.store.path.chmod(0o600)
        os.environ["OPENAI_API_KEY"] = "server-value-5678"
        with self.assertRaises(ValueError):
            self.store.apply()
        self.assertNotIn("OPENAI_API_KEY", os.environ)
        self.assertIn("OPENAI_API_KEY", providers.BLOCKED_KEYS)
        providers.BLOCKED_KEYS.clear()

    def test_stale_stored_name_can_be_removed(self):
        ident = self.add("CUSTOM_KEY")
        providers.routes.clear()
        self.assertTrue(self.entry("CUSTOM_KEY")["stale"])
        self.assertEqual(self.post({"action": "remove", "name": "CUSTOM_KEY", "id": ident}).status_code, 200)
        self.assertEqual(self.post({"action": "add", "name": "CUSTOM_KEY", "value": FAKE}).status_code, 400)

    def test_demo_is_read_only_and_hides_values(self):
        self.add("OPENAI_API_KEY")
        with patch.object(bridge, "demo", True):
            self.assertEqual(self.post({"action": "add", "name": "OPENAI_API_KEY", "value": FAKE}).status_code, 409)
            r = self.client.get("/api/keys")
            self.assertNotIn(FAKE, r.text)
            self.assertTrue(r.json()["names"][0]["items"][0]["readable"])


if __name__ == "__main__":
    unittest.main()
