from contextlib import closing
from pathlib import Path
import secrets
import tempfile

import auth
import pyotp

"""Optional synthetic audio check. Supply PIPER_TEST_MODEL and WHISPER_MODEL."""

import asyncio
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import bridge as b
import providers as p
import server as s


@unittest.skipUnless(os.getenv("PIPER_TEST_MODEL"), "Optional local voice test")
class Audio(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = root / "auth.key"
            key.touch(mode=0o600)
            key.write_bytes(secrets.token_bytes(32))
            owner = auth.OwnerAuth(s.origin, root / "state", key)
            password = secrets.token_urlsafe(24)
            otp = pyotp.TOTP(pyotp.random_base32())
            owner.provision("owner", password, otp.secret, otp.at(int(auth.time.time()) - 30))
            with patch.object(s.app.state, "auth", owner):
                self.roundtrip(password, otp)

    def roundtrip(self, password, otp):
        with (
            patch.object(b, "demo", True),
            patch.dict(p.piper, {"English": os.environ["PIPER_TEST_MODEL"]}),
        ):
            audio = asyncio.run(
                p.speak(
                    "Piper",
                    "English",
                    "Good morning. Welcome to the voice relay. How are you today?",
                )
            )
            with closing(
                TestClient(s.app, base_url=s.origin, headers={"origin": s.origin, "X-Relay": "1"})
            ) as c:
                self.assertEqual(c.post("/auth/password", json={"username": "owner", "password": password}).status_code, 200)
                self.assertEqual(c.post("/auth/totp", json={"code": otp.now()}).status_code, 200)
                with c.websocket_connect(
                    s.origin.replace("http", "ws") + "/audio",
                    headers={"origin": s.origin},
                ) as ws:
                    ws.send_json(
                        dict(
                            mode="chain",
                            agent="Demo",
                            stt="Whisper",
                            tts="Piper",
                            lang="en",
                            voice="English",
                        )
                    )
                    self.assertTrue(ws.receive_json()["ready"])
                    ws.send_bytes(audio)
                    ws.receive_json()
                    transcript = ws.receive_json()
                    self.assertIn("you", transcript, transcript)
                    self.assertIn("morning", transcript["you"].lower())
                    self.assertIn("Demo", ws.receive_json()["muse"])
                    self.assertGreater(len(ws.receive_bytes()), 4800)
                    self.assertTrue(ws.receive_json()["done"])
