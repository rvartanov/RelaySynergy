"""Realtime transport tests with a synthetic upstream and no paid calls."""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import bridge


def event(call_id="call-1", arguments='{"text":"hello"}'):
    return {
        "type": "response.done",
        "response": {
            "status": "completed",
            "output": [{
                "type": "function_call",
                "name": "ask_agent",
                "arguments": arguments,
                "call_id": call_id,
            }],
        },
    }


class Upstream:
    def __init__(self, events):
        self.events = events
        self.sent = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def send(self, body):
        self.sent.append(json.loads(body))

    async def __aiter__(self):
        for item in self.events:
            yield json.dumps(item)


class Browser:
    def __init__(self):
        self.messages = []

    async def receive_bytes(self):
        await asyncio.Future()

    async def send_json(self, message):
        self.messages.append(message)


class LiveDispatch(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_completion_does_not_repeat_agent_action(self):
        rt = Upstream([event(), event(), event("call-2")])
        with (
            patch.object(bridge, "connect", return_value=rt),
            patch.object(bridge, "key", "synthetic"),
            patch.object(bridge, "ask", AsyncMock(return_value="reply")) as ask,
        ):
            await bridge.realtime(Browser(), "Muse", "en", "marin")
        self.assertEqual(ask.await_count, 2)
        session = rt.sent[0]["session"]
        self.assertEqual(session["audio"]["input"]["format"]["rate"], 24000)
        self.assertEqual(session["audio"]["output"]["format"]["type"], "audio/pcm")
        outputs = [m["item"]["call_id"] for m in rt.sent
                   if m["type"] == "conversation.item.create"]
        self.assertEqual(outputs, ["call-1", "call-2"])

    async def test_bad_arguments_are_never_dispatched(self):
        rt = Upstream([event(arguments='{"text":123}')])
        with (
            patch.object(bridge, "connect", return_value=rt),
            patch.object(bridge, "key", "synthetic"),
            patch.object(bridge, "ask", AsyncMock()) as ask,
            self.assertRaises(bridge.Problem),
        ):
            await bridge.realtime(Browser(), "Muse", "en", "marin")
        ask.assert_not_awaited()

    async def test_direct_mode_talks_to_openai_without_relay(self):
        rt = Upstream([
            {"type": "conversation.item.input_audio_transcription.completed", "transcript": "hello"},
            {"type": "response.output_audio_transcript.done", "transcript": "hi there"},
            event(),  # a stray function call must never reach an agent in direct mode
        ])
        browser = Browser()
        with (
            patch.object(bridge, "connect", return_value=rt),
            patch.object(bridge, "key", "synthetic"),
            patch.object(bridge, "ask", AsyncMock()) as ask,
        ):
            await bridge.realtime(browser, "Muse", "nl", "marin", direct=True)
        ask.assert_not_awaited()
        session = rt.sent[0]["session"]
        self.assertNotIn("tools", session)
        self.assertIn("transcription", session["audio"]["input"])
        self.assertIn({"you": "hello", "state": "Live"}, browser.messages)
        self.assertIn({"muse": "hi there", "state": "Live"}, browser.messages)
