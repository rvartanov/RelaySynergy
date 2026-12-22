"""The stored security log, with synthetic accounts only."""

import json
import os
from unittest.mock import patch

import bridge as b
import relay_audit
import server
import test_relay


class Audit(test_relay.WebFixture):
    def rows(self):
        return [json.loads(line) for file in sorted((self.owner.db.parent / "audit").glob("*.jsonl"))
                for line in file.read_text().splitlines()]

    def test_events_are_stored_without_secrets(self):
        secret = "sk-test-" + "z" * 24
        self.client.post("/auth/password", json={"username": "owner", "password": "wrong-password"})
        with patch.object(b, "demo", False), patch.dict("os.environ"):
            self.login()
            self.client.post("/api/keys", json={
                "action": "add", "name": "OPENAI_API_KEY", "value": secret, "label": "Private label"})
            self.client.get("/api/keys")
            ident = self.client.get("/api/keys").json()
            ident = next(e for e in ident["names"] if e["name"] == "OPENAI_API_KEY")["items"][-1]["id"]
            self.client.post("/api/keys", json={"action": "remove", "name": "OPENAI_API_KEY", "id": ident})
        self.client.post("/logout")
        events = [(r["action"], r["outcome"]) for r in self.rows()]
        for event in (("primary", "failed"), ("sign-in", "ok"), ("key-add", "ok"), ("keys-read", "ok"),
                      ("key-remove", "ok"), ("sign-out", "ok")):
            self.assertIn(event, events)
        failed = next(r for r in self.rows() if r["outcome"] == "failed")
        self.assertEqual((failed["actor"], failed["client"]), ("unknown", "invalid"))
        file = next((self.owner.db.parent / "audit").glob("*.jsonl"))
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        for text in (secret, "wrong-password", "Private label", self.password):
            self.assertNotIn(text, file.read_text())

    def test_refused_attempts_do_not_fill_the_disk(self):
        for _ in range(12):
            self.client.post("/auth/password", json={"username": "owner", "password": "wrong"})
        self.client.cookies.set(self.owner.cookie, "no-session")
        self.client.post("/logout")  # nothing ended, so no sign-out row either
        with patch.object(server, "oidc", True):
            self.assertEqual(self.client.get("/callback").status_code, 403)
        self.assertEqual([r["outcome"] for r in self.rows()], ["failed"] * 8)

    def test_old_months_are_removed(self):
        folder = self.owner.db.parent / "audit"
        folder.mkdir()
        for name in ("2025-11.jsonl", "2025-10.jsonl", "notes.txt"):
            (folder / name).touch()
        with patch.object(relay_audit.time, "time", return_value=1798000000):  # December 2026
            relay_audit.record("sign-in", "ok")
        self.assertEqual(sorted(f.name for f in folder.iterdir()),
                         ["2025-11.jsonl", "2026-12.jsonl", "notes.txt"])

    def test_sign_in_works_when_the_log_cannot_be_written(self):
        with (patch.object(os, "write", side_effect=OSError("disk full")),
              self.assertLogs("uvicorn.error", "ERROR") as logs):
            self.login()
        self.assertIn("Audit row not stored", logs.output[0])
