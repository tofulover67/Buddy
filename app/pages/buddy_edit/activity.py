"""Public work updates and draft milestones for one cancellable edit."""
import json
import re
import time

from core.safe_http import RequestStop
from pages.manual_chat.llm import PROVIDER_CODEX


# This display-only tool has no project, file or shell access.
UPDATE = {
    "name": "report_progress",
    "description": "Show a short public update about the edit being prepared.",
    "parameters": {
        "type": "object",
        "properties": {"update": {"type": "string", "maxLength": 160}},
        "required": ["update"], "additionalProperties": False,
    },
}
PROGRESS = """
Before drafting, call report_progress once with a brief, user-facing sentence
in the user's language naming the concrete edit you are preparing. For example,
'Preparing the sailboat layers and the flag animation.' For a complex edit,
you may send one further update when the task changes. Never include private
reasoning, raw data or code. Do not claim anything was applied in Resolve.
Only the final answer follows the JSON format below. Do not put updates in it.

"""

# Read only recognizable fields in the answer, never reasoning events. These
# hints can describe an unfinished nested layer and cannot trigger a write.
_TOKEN = re.compile(r'[{}]|"(?:[^"\\]|\\.)*"(?:\s*:\s*)?')
_STEP = {"move": "Pan", "transform": "Transform", "panel": "Panel", "title": "Text+"}
_LOOKS = ("Tone curve", "Bleach bypass", "Hue selection", "Split tone")


def draft_summary(text):
    text = text.lstrip().removeprefix("```json").removeprefix("```").lstrip()
    if not text.startswith("{"):
        return ""
    summary = layer = step = ""
    start = None
    decoder = json.JSONDecoder()
    parents = []
    for match in _TOKEN.finditer(text):
        token = match[0]
        if token == "{":
            parents.append((layer, step, start))
            layer = step = ""
            start = None
            continue
        if token == "}":
            if not parents:
                break
            layer, step, start = parents.pop()
            continue
        if not token.rstrip().endswith(":"):
            continue
        key, pos = token[1:token.rfind('"')], match.end()
        if key == "keys" and layer and text.startswith("[", pos):
            summary = f"Drafting keyframes for “{layer}”"
            continue
        if key in _LOOKS and text.startswith("{", pos):
            summary = f"Preparing the {key} look"
            continue
        if key == "keys" or key in _LOOKS or text.startswith(("{", "["), pos):
            continue
        try:
            value, end = decoder.raw_decode(text, pos)
        except (ValueError, RecursionError):
            continue
        if key == "name" and isinstance(value, str) and 0 < len(value) <= 64 and value.isprintable():
            layer = value
            summary = f"Drafting layer “{layer}”"
        elif key == "kind" and isinstance(value, str) and value in _STEP:
            step, start = _STEP[value], None
            summary = f"Drafting a {step} node"
        elif type(value) in (int, float) and text[end:end+1] in (",", "}", " ", "\n", "\r", "\t"):
            if key == "start" and type(value) is int:
                start = value
            elif key == "end" and step and start is not None and type(value) is int and 0 <= start < value <= 100000:
                summary = f"{step} · Frames {start}–{value}"
            elif key in ("exposure", "warmth", "tint", "contrast", "saturation") and -2 <= value <= 2:
                summary = f"Drafting {key} · {value}"
    return summary


class ModelRequest(RequestStop):
    """Pass the planner's stream through and sample it at the UI's pace."""

    def __init__(self, client):
        super().__init__()
        self.client = client
        self.started = time.monotonic()
        self._progress = (1, 0)
        self._calls = 0
        self._update = self._text = ""
        self._codex = client.provider == PROVIDER_CODEX
        if self._codex:
            client.timeout = max(client.timeout, 600)
        self._record("connecting" if self._codex else "waiting")

    def _record(self, stage):
        self._status = (stage, time.monotonic())

    def _report(self, call):
        update = call.arguments.get("update")
        if call.name == UPDATE["name"] and isinstance(update, str):
            update = update.strip()
            if 0 < len(update) <= 160 and update.isprintable():
                self._update = update
                self._record("working")
        return "Continue with the requested edit."

    def chat(self, system, messages, on_text=None):
        # A design can ask for a correction. Restart the count for that
        # response but keep timing the whole edit.
        self._calls += 1
        self._text = self._update = ""
        count = 0
        self._progress = (self._calls, count)

        def receive(piece):
            nonlocal count
            count = count + len(piece) if piece else 0
            if piece is None:
                self._text = ""
            elif piece and count <= 64000:
                self._text += piece
            self._progress = (self._calls, count)
            self._record("streaming" if count else "waiting")
            if on_text:
                on_text(piece)  # Live vectors still gets the original stream.

        if not self._codex:
            self._record("waiting")
            return self.client.chat(system, messages, on_text=receive)
        self._record("connecting")
        self.client.on_activity = self._record
        try:
            return self.client.chat(PROGRESS + system, messages, tools=[UPDATE], on_text=receive,
                                    dispatch=self._report, budget=3)
        finally:
            self.client.on_activity = None

    def snapshot(self):
        # Read both counters together, even if the worker starts a new call.
        request, count = self._progress
        stage, changed = self._status
        now = time.monotonic()
        data = dict(seconds=int(now - self.started), request=request, stage=stage,
                    quiet=int(now - changed), count=count, model=self.client.model or self.client.label)
        if self._update:
            data["update"] = self._update
        detail = draft_summary(self._text)
        if detail:
            data["detail"] = detail
        return data
