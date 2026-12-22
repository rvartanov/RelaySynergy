"""Owner speech and connection choices: closed lists, private storage, no network."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import bridge
import providers
import relay_prefs as rp
import relay_settings as settings

ORIGIN = "https://relay.example.org"
HEADERS = {"Origin": ORIGIN, "X-Relay": "1"}


class PrefsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name) / "state"
        self.dir.mkdir(mode=0o700)
        self.hf = Path(temp.name) / "hf"
        fresh = rp.Prefs()
        for p in (
            patch.dict(
                os.environ,
                {
                    "STATE_DIR": str(self.dir),
                    "MUSE_MCP_URL": "http://127.0.0.1:9/mcp",
                    "MUSE_CHATS": "Main chat,Side",
                    "HF_HUB_CACHE": str(self.hf),
                },
                clear=True,
            ),
            patch.object(bridge, "demo", False),
            patch.object(providers, "routes", {}),
            patch.object(providers, "history", {("web", "Muse"): ["old"]}),
            patch.object(rp, "prefs", fresh),
            patch.object(settings.rp, "prefs", fresh),
        ):
            p.start()
            self.addCleanup(p.stop)
        rp.prefs.load(self.dir / "preferences.json")
        app = FastAPI()
        app.include_router(
            settings.settings_router(
                origin=ORIGIN, owner=lambda req: True, connections={}, oidc=False, incoming=lambda: False
            )
        )
        self.client = TestClient(app, base_url=ORIGIN, headers=HEADERS)

    def item(self, label):
        return next(i for i in self.client.get("/api/settings").json()["services"] if i["label"] == label)

    def post(self, **body):
        return self.client.post("/api/settings", json=body)

    def test_defaults_and_choices(self):
        self.assertEqual(rp.prefs.get("muse", "via"), "mcp")
        self.assertEqual(rp.prefs.get("muse", "chat"), "Main chat")
        muse = self.item("Muse")
        self.assertEqual(muse["id"], "pref:muse")
        self.assertEqual([c["value"] for c in muse["options"][0]["choices"]], ["Main chat", "Side"])
        reasons = {c["value"]: c["reason"] for c in muse["via"]["choices"]}
        self.assertEqual(reasons["api"], "provider-no-api")
        gpt = self.item("GPT")
        self.assertEqual(gpt["via"]["value"], "api")
        self.assertFalse(next(c for c in gpt["via"]["choices"] if c["value"] == "oauth")["available"])

    def test_ai_providers_in_order_with_state(self):
        def chats():
            return [i for i in self.client.get("/api/settings").json()["services"] if "title" in i]

        with patch.object(providers, "BUILTIN", {}):
            self.assertEqual([i["title"] or i["label"] for i in chats()], [
                "Anthropic (Claude)", "OpenAI (GPT)", "Google (Gemini)", "xAI (Grok)", "OpenRouter", "Hermes", "Local"])
            self.assertEqual({i["status"] for i in chats()}, {"missing"})
            os.environ |= {"XAI_API_KEY": "x" * 20, "LOCAL_AI_URL": "http://127.0.0.1:9/v1/chat/completions", "LOCAL_AI_MODEL": "m"}
            providers.refresh_builtin()
            state = {i["label"]: i["status"] for i in chats()}
            self.assertEqual((state["Grok"], state["Local"], state["GPT"]), ("configured", "configured", "missing"))
            self.assertEqual(len(chats()), 7)
            # The operator's own provider of the same name replaces the built-in one.
            providers.routes["OpenRouter"] = dict(kind="chat", url="https://agent.example.org/v1", model="m")
            self.assertNotIn("OpenRouter", [i["label"] for i in chats()])

    def test_choice_is_saved_privately_and_reloaded(self):
        self.assertEqual(self.post(id="pref:piper", field="speed", value="fast").status_code, 200)
        self.assertEqual(self.post(id="pref:muse", field="chat", value="Side").status_code, 200)
        self.assertEqual(providers.history, {})  # Muse context is not carried to another chat
        path = self.dir / "preferences.json"
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        again = rp.Prefs()
        again.load(path)
        self.assertEqual(again.get("piper", "speed"), "fast")
        self.assertEqual(again.get("muse", "chat"), "Side")

    def test_only_offered_values(self):
        for body in (
            dict(id="pref:piper", field="speed", value="https://evil.example"),
            dict(id="pref:piper", field="url", value="x"),
            dict(id="pref:nothing", field="model", value="x"),
            dict(id="pref:whisper", field="model", value="small", extra=1),
            dict(id="pref:whisper", field="model", value=["small"]),
            dict(id="pref:whisper", action="download", value="../x"),
            dict(id="pref:whisper", action="download", value=["small"]),
            dict(id="pref:piper", action="download", value="small"),
        ):
            self.assertEqual(self.post(**body).status_code, 400, body)
        self.assertFalse((self.dir / "preferences.json").exists())

    def test_stale_value_falls_back_to_default(self):
        (self.dir / "preferences.json").write_text('{"muse": {"chat": "Gone"}, "piper": {"speed": "fast"}}')
        (self.dir / "preferences.json").chmod(0o600)
        fresh = rp.Prefs()
        fresh.load(self.dir / "preferences.json")
        self.assertEqual(fresh.get("muse", "chat"), "Main chat")
        self.assertEqual(fresh.get("piper", "speed"), "fast")

    def test_whisper_sizes_follow_local_cache(self):
        snap = self.hf / "models--Systran--faster-whisper-small" / "snapshots" / "abc"
        snap.mkdir(parents=True)
        (snap / "model.bin").write_bytes(b"x")
        sizes = {c["value"]: c for c in self.item("Whisper")["options"][0]["choices"]}
        self.assertTrue(sizes["small"]["available"])
        self.assertEqual(sizes["medium"]["reason"], "not-downloaded")

    def test_download_runs_once(self):
        with patch.object(rp.threading, "Thread") as thread:
            self.assertEqual(self.post(id="pref:whisper", action="download", value="medium").status_code, 200)
            self.assertEqual(self.post(id="pref:whisper", action="download", value="tiny").status_code, 409)
        thread.assert_called_once()
        reason = {c["value"]: c["reason"] for c in self.item("Whisper")["options"][0]["choices"]}
        self.assertEqual(reason["medium"], "downloading")

    def test_missing_whisper_model_gives_plain_error(self):
        rp.prefs.set("whisper", "model", "medium")
        with self.assertRaises(providers.Problem) as ctx:
            bridge.local_text(b"", "nl")
        self.assertIn("Settings", str(ctx.exception))

    def test_piper_speed(self):
        rp.prefs.set("piper", "speed", "fast")
        self.assertEqual(providers.piper_speed(), "0.85")


    def test_greyed_choices_are_refused(self):
        with patch.dict(os.environ, {"MUSE_MCP_URL": ""}), patch.object(settings.shutil, "which", return_value=None):
            self.assertEqual(self.post(id="pref:muse", field="via", value="mcp").status_code, 409)
            self.assertEqual(self.post(id="pref:muse", field="via", value="sdk").status_code, 409)
        self.assertEqual(self.post(id="pref:whisper", field="model", value="large-v3").status_code, 409)

    def test_custom_whisper_model_still_offered(self):
        with patch.dict(os.environ, {"WHISPER_MODEL": "/opt/models/custom"}):
            values = [c["value"] for c in self.item("Whisper")["options"][0]["choices"]]
            self.assertIn("/opt/models/custom", values)
            self.assertEqual(rp.prefs.get("whisper", "model"), "/opt/models/custom")

    def test_studio_choices_saved_for_every_device(self):
        rp.prefs.set_studio({"mode": "direct", "ui": "nl"})
        again = rp.Prefs()
        again.load(self.dir / "preferences.json")
        self.assertEqual(again.studio(), {"mode": "direct", "ui": "nl"})


if __name__ == "__main__":
    unittest.main()
