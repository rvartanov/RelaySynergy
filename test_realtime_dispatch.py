"""Realtime transport tests with a synthetic upstream and no paid calls."""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import bridge


def call(arguments='{"text":"hello"}', call_id="call-1"):
    return {"type": "function_call", "name": "ask_agent", "arguments": arguments, "call_id": call_id}


def done(request, *output, status="completed"):
    """The provider's end of a response; it repeats the metadata of the request."""
    return {
        "type": "response.done",
        "response": {
            "status": status,
            "output": list(output),
            "metadata": request["response"]["metadata"] if request else None,
        },
    }


def spoken(item):
    return {"type": "input_audio_buffer.committed", "item_id": item}


class Upstream:
    """Plays the given events; reply() answers each response.create with more events."""

    def __init__(self, events, reply=lambda request: []):
        self.events = list(events)
        self.reply = reply
        self.sent = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def send(self, body):
        message = json.loads(body)
        self.sent.append(message)
        if message["type"] == "response.create":
            self.events.extend(self.reply(message))

    async def __aiter__(self):
        while self.events:
            yield json.dumps(self.events.pop(0))

    def kind(self, name):
        return [m for m in self.sent if m["type"] == name]

    def relayed(self):
        """The spoken items each relay request was tied to."""
        return [[i["id"] for i in m["response"]["input"]]
                for m in self.kind("response.create") if "input" in m["response"]]


class Browser:
    def __init__(self):
        self.messages = []

    async def receive_bytes(self):
        await asyncio.Future()

    async def send_json(self, message):
        self.messages.append(message)


class LiveDispatch(unittest.IsolatedAsyncioTestCase):
    async def run_call(self, rt, reply="reply", still_owner=None):
        self.browser = Browser()
        with (
            patch.object(bridge, "connect", return_value=rt),
            patch.object(bridge, "key", "synthetic"),
            patch.object(bridge, "ask", AsyncMock(return_value=reply)) as ask,
        ):
            self.ask = ask
            await asyncio.wait_for(bridge.realtime(
                self.browser, "Muse", "en", "marin", still_owner or AsyncMock()), 5)
        return [c.args[0] for c in ask.await_args_list]

    async def test_one_dispatch_per_spoken_turn(self):
        def reply(request):
            if "input" not in request["response"]:
                return [done(request)]
            item = request["response"]["input"][0]["id"]
            return [done(request, call(json.dumps({"text": item}), "call-" + item))]

        rt = Upstream([spoken("a"), spoken("b")], reply)
        self.assertEqual(await self.run_call(rt), ["a", "b"])
        self.assertEqual(rt.relayed(), [["a"], ["b"]])
        outputs = [m["item"]["call_id"] for m in rt.kind("conversation.item.create")]
        self.assertEqual(outputs, ["call-a", "call-b"])
        self.assertEqual(rt.kind("conversation.item.create")[0]["item"]["output"], "reply")
        self.assertEqual(rt.sent[-1]["response"]["tool_choice"], "none")
        audio = rt.sent[0]["session"]["audio"]
        self.assertEqual(audio["input"]["format"]["rate"], 24000)
        self.assertEqual(audio["output"]["format"]["type"], "audio/pcm")
        # The provider may not start a response, and so an action, by itself.
        self.assertIs(audio["input"]["turn_detection"]["create_response"], False)

    async def test_repeated_completion_with_new_call_id_is_not_sent_again(self):
        def reply(request):
            if "input" not in request["response"]:
                return []
            return [done(request, call()), done(request, call()), done(request, call(call_id="call-2"))]

        self.assertEqual(await self.run_call(Upstream([spoken("a")], reply)), ["hello"])

    async def test_call_without_a_spoken_turn_is_not_sent(self):
        self.assertEqual(await self.run_call(Upstream([done(None, call())])), [])

    async def test_tool_call_in_readback_is_not_sent(self):
        def reply(request):
            # A few readbacks at most, so a regression fails instead of looping.
            return [done(request, call(call_id="any"))] if len(rt.kind("response.create")) < 4 else []

        rt = Upstream([spoken("a")], reply)
        self.assertEqual(await self.run_call(rt), ["hello"])

    async def test_repeated_commit_is_one_turn(self):
        rt = Upstream([spoken("a"), spoken("a")], lambda request: [done(request, call())])
        self.assertEqual(await self.run_call(rt), ["hello"])

    async def test_next_turn_waits_for_the_active_response(self):
        rt = Upstream([spoken("a"), spoken("b")])
        await self.run_call(rt)
        self.assertEqual(rt.relayed(), [["a"]])

    async def test_interrupted_turn_joins_the_next_one(self):
        def reply(request):
            if "input" not in request["response"]:
                return [done(request)]
            if len(request["response"]["input"]) == 1:
                return [done(request, status="cancelled"), spoken("b")]
            return [done(request, call())]

        rt = Upstream([spoken("a")], reply)
        self.assertEqual(await self.run_call(rt), ["hello"])
        self.assertEqual(rt.relayed(), [["a"], ["a", "b"]])

    async def test_interrupted_turn_joins_a_turn_that_already_waits(self):
        def reply(request):
            if "input" not in request["response"]:
                return [done(request, status="cancelled")]
            if len(request["response"]["input"]) == 1:
                return [spoken("b"), done(request, status="cancelled")]
            return [done(request, call())]

        rt = Upstream([spoken("a")], reply)
        self.assertEqual(await self.run_call(rt), ["hello"])
        self.assertEqual(rt.relayed(), [["a"], ["a", "b"]])

    async def test_interrupted_readback_releases_the_next_turn(self):
        def reply(request):
            if "input" not in request["response"]:
                return [done(request, status="cancelled")]
            return [done(request, call())]

        rt = Upstream([spoken("a"), spoken("b")], reply)
        self.assertEqual(await self.run_call(rt), ["hello", "hello"])

    async def test_nothing_is_sent_after_sign_out(self):
        rt = Upstream([spoken("a")], lambda request: [done(request, call())])
        with self.assertRaises(bridge.Problem):
            await self.run_call(rt, still_owner=AsyncMock(side_effect=bridge.Problem("Signed out.")))
        self.ask.assert_not_awaited()

    async def test_unusable_turn_says_nothing_was_sent(self):
        for kwargs in ({}, {"status": "incomplete"}):
            rt = Upstream([spoken("a")], lambda request: [done(request, **kwargs)])
            self.assertEqual(await self.run_call(rt), [])
            self.assertIn({"state": "Not understood. Nothing sent."}, self.browser.messages)

    async def test_bad_or_double_calls_are_never_dispatched(self):
        for output in ([call('{"text":123}')], [call("[]")], [call(), call(call_id="call-2")], [call(call_id="")],
                       [call() | {"name": "other"}]):
            rt = Upstream([spoken("a")], lambda request: [done(request, *output)])
            with self.assertRaises(bridge.Problem):
                await self.run_call(rt)
            self.ask.assert_not_awaited()
