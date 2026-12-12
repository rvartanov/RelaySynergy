from contextlib import closing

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
        with (
            patch.object(b, "demo", True),
            patch.object(s, "password", "x" * 36),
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
                TestClient(s.app, base_url=s.origin, headers={"origin": s.origin})
            ) as c:
                c.post("/unlock", json={"password": s.password})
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
                    self.assertIn("morning", ws.receive_json()["you"].lower())
                    self.assertIn("Demo", ws.receive_json()["muse"])
                    self.assertGreater(len(ws.receive_bytes()), 4800)
                    self.assertTrue(ws.receive_json()["done"])
