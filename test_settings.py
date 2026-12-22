"""Synthetic inventory and owner-selection tests; no provider/network interaction."""

import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import bridge
import providers
import relay_settings as settings

ORIGIN = "https://relay.example.org"
HEADERS = {"Origin": ORIGIN, "X-Relay": "1"}
URL = "/api/settings"
ROUTES = {
    "API": {
        "kind": "chat",
        "model": "initial",
        "settings_models": ["other"],
        "key": "FIRST_SECRET",
        "settings_keys": ["ALT_SECRET", "UNSET_SECRET"],
        "url": "https://example.org/private-path",
    },
    "Calendar": {
        "kind": "mcp",
        "oauth": {"client_id": "MCP_APP"},
        "tool": "ask",
        "arguments": {"source": "do-not-export"},
        "url": "https://example.org/mcp",
    },
}


class SettingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "settings.json"
        for p in (
            patch.dict(
                os.environ,
                {
                    "STATE_DIR": temp.name,
                    "FIRST_SECRET": "hidden-1",
                    "ALT_SECRET": "hidden-2",
                },
                clear=True,
            ),
            patch.object(bridge, "demo", False),
            patch.object(providers, "tokens", {}),
            patch.object(providers, "history", {}),
            patch.object(providers, "routes", deepcopy(ROUTES)),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.owner = True
        self.client = self.make()
        self.id = self.item("API")["id"]

    def make(self):
        app = FastAPI()
        app.include_router(
            settings.settings_router(
                origin=ORIGIN,
                owner=lambda req: self.owner,
                connections={"route1": "Calendar"},
                oidc=False,
                incoming=lambda: False,
            )
        )
        return TestClient(app, base_url=ORIGIN)

    def item(self, label):
        data = self.client.get(URL).json()
        return next(r for r in data["services"] if r["label"] == label)

    def write(self, **payload):
        return self.client.post(URL, json={"id": self.id, **payload}, headers=HEADERS)

    def test_removed_route_is_skipped(self):
        ident = self.id
        providers.routes.pop("API")
        r = self.client.get(URL)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(ident, [i.get("id") for i in r.json()["services"]])
        r = self.client.post(URL, json={"id": ident, "model": "other"}, headers=HEADERS)
        self.assertEqual(r.status_code, 400)

    def test_owner_and_origin(self):
        self.owner = False
        self.assertEqual(self.client.get(URL).status_code, 401)
        self.assertEqual(self.write(model="other").status_code, 401)
        self.owner = True
        for headers in (
            {},
            {"Origin": ORIGIN},
            {**HEADERS, "Origin": "https://other.invalid"},
        ):
            self.assertEqual(
                self.client.post(
                    URL, json={"id": self.id, "model": "other"}, headers=headers
                ).status_code,
                403,
            )
        self.assertEqual(self.write(model="x" * 2048).status_code, 413)
        self.assertFalse(self.file.exists())

    def test_inventory_and_forget(self):
        providers.tokens["Calendar"] = {
            "access_token": "private-token",
            "expires_at": 1,
        }
        item = self.item("Calendar")
        self.assertEqual(item["status"], "renew")
        self.assertEqual(item["oauth"], "route1")
        providers.tokens["Calendar"].pop("expires_at")
        self.assertEqual(self.item("Calendar")["status"], "token")
        response = self.client.get(URL)
        self.assertEqual(response.headers["cache-control"], "no-store")
        for value in (
            "private-token",
            "private-path",
            "example.org",
            "hidden-1",
            "hidden-2",
            "do-not-export",
            "MCP_APP",
        ):
            self.assertNotIn(value, response.text)
        # Key names (never values) are shown to the owner so keys can be added per service.
        self.assertEqual(self.item("API")["env"], ["FIRST_SECRET", "ALT_SECRET", "UNSET_SECRET"])
        self.assertEqual(item["env"], [])  # OAuth routes take no key
        self.assertEqual(self.write(id=item["id"], action="forget").status_code, 200)
        self.assertNotIn("Calendar", providers.tokens)
        self.assertEqual(self.item("Calendar")["status"], "authorize")

    def test_only_approved_choices(self):
        for body in (
            {"key": "ALT_SECRET"},
            {"url": "https://other.invalid"},
            {"key": -1},
            {"key": 2},
            {"key": True},
            {"key": []},
            {"tool": "other"},
            {"id": self.item("Calendar")["id"], "key": 1},
            {"model": "private"},
            {"model": "other", "secret": "xyz"},
        ):
            self.assertEqual(self.write(**body).status_code, 400)
        self.assertFalse(self.file.exists())
        with patch.object(bridge, "demo", True):
            self.assertIsNone(self.item("Calendar")["oauth"])
            self.assertEqual(self.write(model="other").status_code, 409)

    def test_atomic_save_and_restart(self):
        with patch("relay_settings.os.replace", side_effect=OSError):
            self.assertEqual(self.write(model="other").status_code, 503)
        self.assertEqual(providers.routes["API"]["model"], "initial")
        self.assertFalse(self.file.exists())
        self.assertEqual(self.write(model="other").status_code, 200)
        self.assertEqual(self.write(key=1).status_code, 200)
        self.assertEqual(providers.headers("API")["Authorization"], "Bearer hidden-2")
        self.assertNotIn("hidden-2", self.file.read_text())
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        providers.routes = deepcopy(ROUTES)
        self.client = self.make()
        self.assertEqual(self.item("API")["model"], "other")
        self.assertEqual(providers.headers("API")["Authorization"], "Bearer hidden-2")
        providers.routes = deepcopy(ROUTES)
        providers.routes["API"]["url"] = "https://new.example.org"
        self.client = self.make()
        self.assertEqual(self.item("API")["model"], "initial")
        self.assertEqual(providers.headers("API")["Authorization"], "Bearer hidden-1")

    def test_selection_forgets_previous_context_for_that_provider_only(self):
        for agent in ("API", "Calendar"):
            for channel in ("web", "mcp"):
                providers.history[channel, agent] = ["example"]
        self.assertEqual(self.write(model="other").status_code, 200)
        self.assertEqual(
            set(providers.history), {("web", "Calendar"), ("mcp", "Calendar")}
        )
        self.assertEqual(
            self.write(id=self.item("Calendar")["id"], action="forget").status_code, 200
        )
        self.assertFalse(providers.history)

    def test_busy_rejection_and_pending_oauth(self):
        state = self.client.app.state
        state.oauth_pending = {"Calendar": "state"}
        state.audio_lock = Mock()
        state.audio_lock.locked.return_value = True
        self.assertEqual(self.write(model="other").status_code, 409)
        state.audio_lock.locked.return_value = False
        with patch.object(providers.locks["API"], "locked", return_value=True):
            self.assertEqual(self.write(model="other").status_code, 409)
        self.assertEqual(
            self.write(id=self.item("Calendar")["id"], action="forget").status_code, 200
        )
        self.assertFalse(state.oauth_pending)
        self.assertFalse(self.file.exists())

    def test_unsafe_operator_choices_rejected(self):
        for changes in (
            {"settings_keys": ["BAD NAME"]},
            {"settings_models": "not a list"},
            {"oauth": {}},
            {"kind": "mcp"},
        ):
            providers.routes["API"] = {**ROUTES["API"], **changes}
            with self.assertRaises(ValueError):
                self.make()
