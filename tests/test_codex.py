"""Codex transport with synthetic app-server messages. No account is needed."""
import json
import os
import queue
import time
import unittest
from unittest.mock import Mock, patch

import _paths  # noqa: F401
from core.safe_http import RequestStop
from pages.manual_chat import codex
from pages.manual_chat.agent import ManualAgent
from pages.manual_chat.config import llm_client_from_settings
from pages.manual_chat.llm import LLMCancelled, LLMError

QUESTION = [{"role": "user", "content": "What is a cut?"}]


def event(method, **kwargs):
    return dict(method=method, params=dict(threadId="thread", turnId="turn", **kwargs))


def tool(name="search_manual"):
    return dict(event("item/tool/call", callId="call", tool=name, arguments={} if name == "ping" else {"query": "cut"}), id=90)


def answer(text):
    return [event("item/agentMessage/delta", itemId="message", delta=text),
            event("item/completed", item=dict(type="agentMessage", id="message", text=text)),
            event("turn/completed", turn=dict(id="turn", status="completed"))]


class CodexTests(unittest.TestCase):
    def setUp(self):
        self.client = llm_client_from_settings({"provider": "codex"})
        server = patch.object(codex, "_server")
        self.addCleanup(server.stop)
        self.server = server.start().return_value.__enter__.return_value
        self.server.timeout = 10
        self.server.cancelled = None
        self.start = dict(thread=dict(id="thread"), modelProvider="openai", isolatedDynamicTools=True)
        self.server.call.side_effect = [self.start, dict(turn=dict(id="turn"))]

    def test_cloud_without_keys_or_model(self):
        with patch.dict(os.environ, OPENAI_API_KEY="unused", BUDDY_LLM_API_KEY="unused"):
            client = llm_client_from_settings(dict(provider="codex", model_openai_api="other"))
        self.assertFalse(client.local or client.key_required or client.api_key or client.model)
        self.assertEqual(client.destination, "codex")
        self.assertEqual(client.validate(), "")
        self.assertEqual(client.list_problem(), "")
        self.server.call.side_effect = [dict(data=[dict(model="first")], nextCursor="next"),
                                       dict(data=[dict(model="second")])]
        self.assertEqual(client.list_models(), ["first", "second"])

    def test_sign_in_opens_browser_only_if_needed(self):
        self.server.signed_in.side_effect = [True, False, True]
        self.server.call.side_effect = [dict(loginId="test", authUrl="https://auth.openai.com/")]
        self.server.receive.side_effect = [event("account/login/completed", success=True, loginId="test")]
        with patch.object(codex.webbrowser, "open", return_value=True) as browser:
            self.assertTrue(codex.sign_in()[0])
            browser.assert_not_called()
            self.assertTrue(codex.sign_in()[0])
            browser.assert_called_once_with("https://auth.openai.com/")

    def test_no_prompt_without_isolation_or_openai(self):
        for bad in (dict(isolatedDynamicTools=False), dict(modelProvider="other")):
            self.server.call.reset_mock()
            self.server.call.side_effect = [{**self.start, **bad}]
            with self.assertRaises(LLMError):
                self.client.chat("instructions", QUESTION)
            self.assertEqual(self.server.call.call_count, 1)

    def test_unexpected_provider_capabilities_end_the_turn(self):
        for kind in ("commandExecution", "webSearch", "fileChange", "mcpToolCall"):
            self.server.receive.side_effect = [event("item/started", item=dict(type=kind)), *answer("ignored")]
            dispatch = Mock()
            with self.assertRaises(LLMError):
                codex._answer(self.server, "thread", "turn", set(), None, dispatch, 60, None)
            dispatch.assert_not_called()

    def test_history_image_and_stream(self):
        chunks = []
        self.server.receive.side_effect = answer("answer")
        result = self.client.chat("instructions", QUESTION + [
            dict(role="assistant", content="previous"),
            dict(role="user", content="draw", images=[dict(mime="image/png", data="example")])
        ], on_text=chunks.append)
        self.assertEqual(result.content, "answer")
        self.assertEqual(chunks, ["answer"])
        start, turn = self.server.call.call_args_list
        self.assertTrue(start.kwargs["isolatedDynamicTools"] and start.kwargs["ephemeral"])
        self.assertEqual(start.kwargs["dynamicTools"], [])
        self.assertEqual(start.kwargs["config"]["web_search"], "disabled")
        self.assertEqual(start.kwargs["environments"], [])
        self.assertEqual(start.kwargs["sandbox"], "read-only")
        self.assertNotIn("summary", turn.kwargs)
        self.assertIn("previous", turn.kwargs["input"][0]["text"])
        self.assertEqual(turn.kwargs["input"][-1]["url"], "data:image/png;base64,example")

    def test_public_summaries_only_for_the_active_turn(self):
        def piece(text, index=0):
            return event("item/reasoning/summaryTextDelta", itemId="one", summaryIndex=index, delta=text)

        other = piece("unrelated")
        other["params"]["turnId"] = "other"
        elsewhere = piece("unrelated")
        elsewhere["params"]["threadId"] = "other"
        self.server.receive.side_effect = [
            other, elsewhere, event("item/reasoning/textDelta", delta="ignored"),
            piece("Checking "), piece("timing"), piece("Preparing layers", 1),
            event("item/completed", item=dict(type="reasoning", id="one", content=["ignored"],
                                              summary=["Checking timing", "Preparing layers"])),
            event("item/completed", item=dict(type="reasoning", id="two", content=["ignored"],
                                              summary=["Checking layers"])),
            *answer("Ready")]
        updates, output = [], []
        result = self.client.chat("Guide", QUESTION, on_text=output.append, on_summary=updates.append)
        self.assertEqual(self.server.call.call_args.kwargs["summary"], "auto")
        self.assertEqual("".join(updates).strip(), "Checking timing\n\nPreparing layers\n\nChecking layers")
        self.assertEqual(output, ["Ready"])
        self.assertEqual(result.content, "Ready")

    def test_long_edit_waits_without_deadlines_and_tracks_only_its_turn(self):
        from pages.buddy_edit.activity import ModelRequest
        clock = [0]
        other = event("item/started")
        other["params"]["turnId"] = "another"
        packets = iter([(310, event("item/started")), (550, other),
                        (600, event("error", willRetry=True)), (850, event("item/reasoning/textDelta")),
                        (1200, answer("ready")[0]), (1600, answer("ready")[1]), (1610, answer("ready")[2])])
        stages = []

        def receive(deadline):
            self.assertIsNone(deadline)
            now, item = next(packets)
            clock[0] = now
            stages.append(request.snapshot()["stage"])
            return item

        self.server.receive.side_effect = receive
        with patch.object(codex.time, "monotonic", side_effect=lambda: clock[0]):
            request = ModelRequest(self.client)
            reply = request.chat("instructions", QUESTION)
        self.assertEqual(len(stages), 7)
        self.assertEqual(stages[:4], ["accepted", "working", "working", "retrying"])
        self.assertEqual(reply.content, "ready")
        self.assertIsNone(self.client.on_activity)

    def test_buddy_edit_offers_only_a_public_progress_tool(self):
        from pages.buddy_edit.activity import ModelRequest
        update = tool("report_progress")
        update["params"]["arguments"] = dict(update="Drafting the hill.")
        self.server.receive.side_effect = [event("item/reasoning/textDelta", delta="private"),
                                           update, *answer('{"layers":[{"name":"Hill"}]}')]
        request = ModelRequest(self.client)
        chunks = []
        reply = request.chat("instructions", QUESTION, on_text=chunks.append)
        offered = self.server.call.call_args_list[0].kwargs["dynamicTools"]
        self.assertEqual([s["name"] for s in offered], ["report_progress"])
        self.assertEqual(request.snapshot()["update"], "Drafting the hill.")
        self.assertNotIn("private", str(request.snapshot()))
        self.assertEqual(chunks, [reply.content])
        self.assertNotIn("Drafting", reply.content)
        self.assertNotIn("Hill", str(self.server.send.call_args))

    def test_quiet_chat_has_no_deadline(self):
        self.server.receive.side_effect = answer("Ready")
        self.assertEqual(self.client.chat("instructions", QUESTION).content, "Ready")
        for call in self.server.receive.call_args_list:
            self.assertEqual(call.args, (None,))

    def test_reports_terminal_error(self):
        self.server.receive.side_effect = [event("error", willRetry=False)]
        with self.assertRaisesRegex(LLMError, "could not answer"):
            self.client.chat("instructions", QUESTION)

    def test_native_tool_reply_in_one_turn(self):
        retriever = Mock()
        retriever.search.return_value = []
        self.server.receive.side_effect = [tool(), *answer("No matches.")]
        result = ManualAgent(retriever, self.client, allow_reads=False).ask("Find cut.")
        self.assertEqual(result.answer, "No matches.")
        self.assertFalse(result.error)
        retriever.search.assert_called_once()
        self.assertEqual(self.server.send.call_args.kwargs["id"], 90)
        self.assertEqual(self.server.call.call_count, 2)
        offered = self.server.call.call_args_list[0].kwargs["dynamicTools"]
        self.assertNotIn("propose_action", [t["name"] for t in offered])

    def test_correction_stays_in_the_same_turn_and_skips_invalid_call(self):
        retriever = Mock()
        retriever.search.return_value = []
        bad = tool("fusion_reference")
        bad["params"]["arguments"] = {"private": "value"}
        self.server.receive.side_effect = [tool(), bad, tool(), *answer("Done.")]
        result = ManualAgent(retriever, self.client, registry=[]).ask("Look up a node.")
        self.assertEqual(result.answer, "Done.")
        self.assertEqual(result.tool_log, ["search_manual"] * 2)
        self.assertEqual(self.server.call.call_count, 2)
        feedback = self.server.send.call_args_list[1].kwargs["result"]["contentItems"][0]["text"]
        self.assertIn("fusion_reference", feedback)
        self.assertIn("query", feedback)
        self.assertNotIn("private", feedback)

    def test_rejects_unoffered_tools(self):
        self.server.receive.side_effect = [tool("propose_action")]
        dispatch = Mock()
        with self.assertRaises(LLMError):
            self.client.chat("", QUESTION, [dict(name="search_manual", description="", parameters={})],
                             dispatch=dispatch)
        dispatch.assert_not_called()

    def test_callback_loop_pause_has_redacted_trace(self):
        retriever = Mock()
        retriever.search.return_value = []
        self.server.receive.side_effect = [tool() for _ in range(4)]
        result = ManualAgent(retriever, self.client).ask("Check the manual.")
        self.assertTrue(result.paused)
        self.assertIn("same result", result.error)
        self.assertEqual(result.tool_log, ["search_manual"] * 4)

    def test_chat_allows_progress_beyond_former_limit_by_default(self):
        retriever = Mock()
        retriever.search.return_value = []
        events = []
        for i in range(50):
            msg = tool()
            msg["params"]["arguments"] = dict(query=f"topic {i}")
            events.append(msg)
        self.server.receive.side_effect = [*events, *answer("Done.")]
        result = ManualAgent(retriever, self.client).ask("Check the manual.")
        self.assertEqual(result.answer, "Done.")
        self.assertEqual(retriever.search.call_count, 50)

    def test_connection_ping(self):
        self.server.receive.side_effect = [tool("ping")]
        self.assertTrue(self.client.test()[0])
        self.assertIsNotNone(self.server.receive.call_args.args[0])


class ServerTests(unittest.TestCase):
    def test_no_api_key_fallback(self):
        for account in (None, {"type": "apiKey"}):
            with patch.object(codex, "executable", return_value="codex"), \
                    patch.object(codex.subprocess, "Popen") as launch, \
                    patch.dict(os.environ, OPENAI_API_KEY="unused"):
                process = launch.return_value
                process.poll.return_value = None
                process.stdout.__iter__.return_value = iter([
                    json.dumps(dict(id=1, result={})), json.dumps(dict(id=2, result=dict(account=account)))])
                with self.assertRaisesRegex(LLMError, "Sign in"):
                    codex.list_models(1)
                self.assertNotIn("OPENAI_API_KEY", launch.call_args.kwargs["env"])
                process.terminate.assert_called_once()

    def test_stop_and_timeout_while_silent(self):
        server = codex._Server.__new__(codex._Server)
        server.cancelled = None
        server.events = queue.Queue()
        with self.assertRaisesRegex(LLMError, "timed out"):
            server.receive(time.monotonic() - 1)
        stop = RequestStop()
        with stop.watching(), self.assertRaises(LLMCancelled):
            stop.cancel()
            server.receive(None)
        server.events.put(None)
        with self.assertRaisesRegex(LLMError, "disconnected"):
            server.receive(None)
