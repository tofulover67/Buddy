"""ChatGPT subscription via a short-lived Codex app server on private stdio.

Codex owns sign-in. Each request needs a confirmed isolated thread before
any conversation or image is sent. Only Buddy handles tools and consent.
"""
import json
from functools import lru_cache
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from contextlib import contextmanager

from core import safe_http
from .harness import decode_json
from .llm import LLMCancelled, LLMError, Reply, ToolCall

INSTALL = "Install or update Codex, then restart Buddy."
LOGIN = "Sign in with ChatGPT to use Codex."
ISOLATION = "Codex could not start an isolated session. Update Codex and try again."
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@lru_cache(maxsize=1)
def executable():
    # Resolve may have a different PATH from a terminal. Never search a
    # project directory implicitly, and don't launch through a shell.
    win = sys.platform == "win32"
    name = "codex.exe" if win else "codex"
    paths = [Path(p) / name for p in os.get_exec_path() if os.path.isabs(p)]
    if sys.platform == "darwin":
        paths.extend(Path(p) for p in ("/Applications/Codex.app/Contents/Resources/codex",
                                       "/opt/homebrew/bin/codex", "/usr/local/bin/codex"))
    for path in paths:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    if win:
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        try:
            root = subprocess.check_output(
                [str(shell), "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-AppxPackage -Name OpenAI.Codex).InstallLocation"],
                stderr=subprocess.DEVNULL, timeout=8, creationflags=FLAGS, text=True).strip()
            path = Path(root) / "app/resources/codex.exe"
            if path.is_absolute() and path.is_file():
                return str(path)
        except (OSError, subprocess.SubprocessError):
            pass
    raise LLMError(INSTALL)


class _TimedOut(LLMError):
    pass


class _Server:
    def __init__(self, process, timeout, cancelled):
        self.process = process
        self.timeout = timeout
        self.cancelled = cancelled
        self.events = queue.Queue()
        self.serial = 0
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for line in self.process.stdout:
                self.events.put(decode_json(line))
        except (ValueError, OSError, RecursionError):
            pass
        finally:
            self.events.put(None)

    def send(self, **packet):
        self.process.stdin.write((json.dumps(packet, ensure_ascii=False) + "\n").encode("utf-8"))
        self.process.stdin.flush()

    def receive(self, deadline):
        while True:
            if (self.cancelled and self.cancelled()) or safe_http.request_stopped():
                raise LLMCancelled("Stopped.")
            if time.monotonic() >= deadline:
                raise _TimedOut("Codex timed out. Try again.")
            try:
                packet = self.events.get(timeout=.1)
            except queue.Empty:
                continue
            if not isinstance(packet, dict):
                raise LLMError("Codex disconnected. " + INSTALL)
            return packet

    def call(self, method, **params):
        self.serial += 1
        self.send(id=self.serial, method=method, params=params)
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                packet = self.receive(deadline)
            except _TimedOut as exc:
                raise LLMError(f"Codex timed out during {method}. Check the connection and try again.") from exc
            if "method" in packet:
                if "id" in packet:
                    raise LLMError(ISOLATION)
                continue
            if packet.get("id") == self.serial:
                if "error" in packet:
                    # Server errors can include the request, paths or login URLs.
                    if method == "thread/start":
                        raise LLMError(ISOLATION)
                    raise LLMError(f"Codex rejected {method}. Check your account and model.")
                return packet["result"]

    def signed_in(self):
        account = self.call("account/read", refreshToken=False).get("account")
        return (account or {}).get("type") == "chatgpt"


@contextmanager
def _server(timeout, cancelled=None, login=False):
    env = os.environ.copy()
    for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "BUDDY_LLM_API_KEY", "OPENAI_BASE_URL"):
        env.pop(key, None)
    try:
        with tempfile.TemporaryDirectory() as cwd:
            # Apply restrictions at startup too, before loading a conversation.
            argv = [executable(), "app-server", "--disable", "shell_tool", "--disable", "hooks",
                    "--disable", "apps", "-c", 'web_search="disabled"']
            process = subprocess.Popen(argv, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       creationflags=FLAGS, cwd=cwd, env=env)
            server = _Server(process, timeout, cancelled)
            try:
                server.call("initialize", clientInfo=dict(name="buddy", title="Buddy", version="1"),
                            capabilities={"experimentalApi": True})
                server.send(method="initialized")
                if not login and not server.signed_in():
                    raise LLMError(LOGIN)
                yield server
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                server.reader.join(timeout=1)
                process.stdout.close()
                process.stdin.close()
    except OSError as exc:
        executable.cache_clear()
        raise LLMError("Could not run Codex. " + INSTALL) from exc


def sign_in():
    with _server(180, login=True) as server:
        if not server.signed_in():
            flow = server.call("account/login/start", type="chatgpt")
            url = flow.get("authUrl", "")
            parsed = urllib.parse.urlsplit(url)
            if (parsed.scheme != "https" or parsed.hostname != "auth.openai.com"
                    or not flow.get("loginId") or not webbrowser.open(url)):
                raise LLMError(LOGIN)
            deadline = time.monotonic() + server.timeout
            while True:
                packet = server.receive(deadline)
                params = packet.get("params", {})
                if (packet.get("method") == "account/login/completed"
                        and params.get("loginId") == flow["loginId"]):
                    if not params.get("success") or not server.signed_in():
                        raise LLMError(LOGIN)
                    break
    return True, "Signed in with ChatGPT."


def list_models(timeout):
    with _server(max(15, timeout)) as server:
        models, cursor = [], None
        while True:
            page = server.call("model/list", modelProvider="openai", cursor=cursor)
            models.extend(m["model"] for m in page["data"] if not m.get("hidden"))
            cursor = page.get("nextCursor")
            if not cursor:
                return models


def _inputs(messages):
    # The current question stays separate from the prior conversation.
    inputs = []
    if len(messages) > 1:
        history = [{k: m[k] for k in ("role", "content") if k in m} for m in messages[:-1]]
        inputs.append(dict(type="text", text="Previous conversation (context only):\n"
                           + json.dumps(history, ensure_ascii=False)))
    last = messages[-1]
    inputs.append(dict(type="text", text=last.get("content", "")))
    for image in last.get("images") or []:
        inputs.append(dict(type="image", url=f"data:{image['mime']};base64,{image['data']}"))
    return inputs


def chat(client, system, messages, tools, on_text, cancelled, dispatch=None, on_summary=None):
    specs = [dict(type="function", name=t["name"], description=t["description"],
                  inputSchema=t["parameters"]) for t in tools or []]
    # The response's idle allowance does not extend startup or sign-in.
    with _server(min(client.timeout, 300), cancelled) as server:
        session = server.call(
            "thread/start", ephemeral=True, isolatedDynamicTools=True, dynamicTools=specs,
            environments=[], selectedCapabilityRoots=[], sandbox="read-only", approvalPolicy="never",
            config={"web_search": "disabled"},
            modelProvider="openai", model=client.model or None,
            baseInstructions="You are Buddy. Follow the developer instructions. "
                             "Keep progress updates out of the final answer.",
            developerInstructions=system or "Answer the user's question.")
        if session.get("isolatedDynamicTools") is not True or session.get("modelProvider") != "openai":
            raise LLMError(ISOLATION)
        thread = session["thread"]["id"]
        options = {"summary": "auto"} if on_summary else {}
        turn = server.call("turn/start", threadId=thread, input=_inputs(messages), **options)["turn"]["id"]
        if client.on_activity:
            client.on_activity("accepted")
        return _answer(server, thread, turn, {s["name"] for s in specs}, on_text, dispatch,
                       client.timeout, client.on_activity, on_summary)


def _answer(server, thread, turn, allowed, on_text, dispatch, idle_timeout, on_activity, on_summary=None):
    # Large drawings can take many minutes. Measure silence on this turn,
    # ignoring housekeeping traffic, retry notices and unrelated turns.
    deadline = time.monotonic() + idle_timeout
    text, current = "", None
    summary_part = None
    while True:
        try:
            event = server.receive(deadline)
        except _TimedOut as exc:
            raise LLMError(f"Codex timed out after {idle_timeout} seconds without progress. Try again.") from exc
        method, p = event.get("method"), event.get("params", {})
        if "id" in event:
            if (method != "item/tool/call" or p.get("threadId") != thread or p.get("turnId") != turn
                    or p.get("namespace") or not isinstance(p.get("tool"), str) or p["tool"] not in allowed
                    or not isinstance(p.get("callId"), str)
                    or not isinstance(p.get("arguments"), dict)):
                raise LLMError(ISOLATION)
            call = ToolCall(p["callId"], p["tool"], p["arguments"])
            if dispatch is None:  # Settings' connection test
                return Reply(tool_calls=[call])
            if on_text and text:
                on_text(None)
            text, current = "", None
            result = dispatch(call)
            if (server.cancelled and server.cancelled()) or safe_http.request_stopped():
                raise LLMCancelled("Stopped.")
            server.send(id=event["id"], result=dict(success=True, contentItems=[
                dict(type="inputText", text=result)]))
            deadline = time.monotonic() + idle_timeout
            continue
        if p.get("threadId") != thread:
            continue
        if method == "turn/completed" and p["turn"]["id"] == turn:
            if p["turn"]["status"] != "completed" or not text.strip():
                raise LLMError("Codex could not answer. Check your model, connection and usage limits.")
            return Reply(content=text)
        if p.get("turnId") != turn:
            continue
        if method in ("item/started", "item/completed") and (p.get("item") or {}).get("type") in (
                "commandExecution", "fileChange", "mcpToolCall", "webSearch", "collabAgentToolCall",
                "imageGeneration", "viewImage"):
            raise LLMError(ISOLATION)
        if method == "error":
            if not p.get("willRetry"):
                raise LLMError("Codex could not answer. Check your model, connection and usage limits.")
            if on_activity:
                on_activity("retrying")
            continue
        if method in ("item/started", "item/completed", "item/reasoning/summaryTextDelta",
                      "item/reasoning/summaryPartAdded", "item/reasoning/textDelta"):
            deadline = time.monotonic() + idle_timeout
            if on_activity:
                on_activity("working")
        # Only the public summary channel. Raw textDelta and reasoning
        # content may signal activity but must never become display text.
        if on_summary and method == "item/reasoning/summaryTextDelta":
            part = (p.get("itemId"), p.get("summaryIndex"))
            piece = p.get("delta")
            if isinstance(part[0], str) and type(part[1]) is int and isinstance(piece, str) and piece:
                on_summary(("\n\n" if part != summary_part else "") + piece)
                summary_part = part
        elif on_summary and method == "item/completed" and p["item"].get("type") == "reasoning":
            item = p["item"]
            parts = item.get("summary")
            if isinstance(parts, list):
                for i, piece in enumerate(parts):
                    if summary_part and summary_part[0] == item.get("id") and i <= summary_part[1]:
                        continue
                    if isinstance(piece, str) and piece:
                        on_summary("\n\n" + piece)
            summary_part = None
        if method == "item/agentMessage/delta" and p.get("delta"):
            deadline = time.monotonic() + idle_timeout
            if current != p["itemId"]:
                if text and on_text:
                    on_text(None)
                text, current = "", p["itemId"]
            text += p["delta"]
            if on_text:
                on_text(p["delta"])
        elif method == "item/completed" and p["item"]["type"] == "agentMessage":
            complete = p["item"]["text"]
            if on_text and complete != text:
                if text:
                    on_text(None)
                on_text(complete)
            text, current = complete, p["item"]["id"]
