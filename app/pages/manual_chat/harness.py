"""Buddy owns the tool contract and execution loop for every chat provider.

Providers can request one of the calls offered for this turn. UI actions,
project writes and approval handlers are never registered here.
"""
import hashlib
import json
import time
from copy import deepcopy
from itertools import count


class LLMError(RuntimeError):
    """A safe message to display when a request stops."""

    code = 0  # HTTP status where applicable


class LLMCancelled(LLMError):
    """The caller requested Stop."""


AGENT_TOOLS = frozenset({
    "search_manual", "read_manual_page", "search_buddy_docs", "project_state",
    "describe_tool", "offer_tool", "propose_action", "use_buddy_tool",
    "inspect_fusion", "edit_guide", "draft_edit", "fusion_skill",
})
# Standalone calls for Settings and Buddy Edit have even smaller tool sets.
CLIENT_TOOLS = AGENT_TOOLS | {"ping", "report_progress"}
UNAVAILABLE = "Buddy blocked a tool that was not offered for this request."
INVALID = "Buddy blocked invalid tool arguments. Try asking again."
NATIVE = "Buddy stopped this reply because the provider reported an external tool."


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate field")
        result[key] = value
    return result


def decode_json(raw):
    """Reject ambiguous keys before a transport can discard them."""
    return json.loads(raw, object_pairs_hook=_object)


def arguments(raw):
    """Malformed arguments must never become a valid no-argument call."""
    try:
        obj = decode_json(raw) if isinstance(raw, str) else raw
        if not isinstance(obj, dict):
            raise ValueError
        json.dumps(obj, allow_nan=False)
        return obj
    except (ValueError, TypeError, RecursionError):
        raise LLMError(INVALID) from None


def _matches(value, schema):
    kind = schema.get("type")
    if "enum" in schema and value not in schema["enum"]:
        return False
    if kind == "string":
        return isinstance(value, str) and ("maxLength" not in schema or len(value) <= schema["maxLength"])
    if kind == "integer":
        return type(value) is int
    if kind == "boolean":
        return type(value) is bool
    if kind == "array":
        return isinstance(value, list) and all(_matches(v, schema["items"]) for v in value)
    if kind == "object" and isinstance(value, dict):
        if "properties" not in schema:
            # Operation-specific arguments and handoffs have dedicated validators.
            return True
        fields = schema["properties"]
        return (set(schema.get("required", ())) <= value.keys() <= fields.keys()
                and all(_matches(v, fields[k]) for k, v in value.items()))
    return False


# These fields encode objects as strings for providers with limited schemas.
# Check the JSON here, then let the corresponding feature validate its contents.
ENCODED_OBJECTS = {"use_buddy_tool": ("options", 24000), "draft_edit": ("plan", 100000)}


class ToolSet:
    def __init__(self, specs, allowed=AGENT_TOOLS):
        self._schemas = {}
        for spec in specs or ():
            name = spec.get("name")
            if (not isinstance(name, str) or name not in allowed or name in self._schemas
                    or set(spec) - {"name", "description", "parameters"}):
                raise LLMError(UNAVAILABLE)
            self._schemas[name] = deepcopy(spec.get("parameters") or {"type": "object", "properties": {}})

    def check(self, call):
        if not isinstance(call.name, str) or call.name not in self._schemas:
            raise LLMError(UNAVAILABLE)
        if (not isinstance(call.arguments, dict) or not isinstance(call.id, str)
                or not isinstance(call.signature, str)
                or not _matches(arguments(call.arguments), self._schemas[call.name])):
            raise LLMError(INVALID)
        if call.name in ENCODED_OBJECTS:
            field, limit = ENCODED_OBJECTS[call.name]
            raw = call.arguments.get(field)
            if not isinstance(raw, str) or len(raw) > limit:
                raise LLMError(INVALID)
            arguments(raw)


def run_turn(client, system, messages, specs, execute, *, on_text, cancelled, progress,
             max_steps, long_tasks):
    """Handle callback transports and complete batches through the same gate."""
    from .llm import LLMClient

    tools = ToolSet(specs)
    started = time.monotonic()
    repeats = {}
    volume = used = 0

    def check_budget(n):
        if cancelled():
            raise LLMCancelled("Stopped.")
        if not long_tasks and used + n > max_steps:
            raise LLMError(f"Reached {max_steps} tool steps. Try a narrower question or enable Long tasks.")
        if long_tasks and time.monotonic() - started > 900:
            raise LLMError("Paused after 15 minutes. Review progress before continuing.")

    def execute_checked(call):
        nonlocal volume, used
        check_budget(1)
        used += 1
        text = execute(call)
        if long_tasks:
            data = json.dumps([call.name, call.arguments, text], sort_keys=True, default=str).encode()
            key = hashlib.sha256(data).digest()
            repeats[key] = repeats.get(key, 0) + 1
            volume += len(data)
            if repeats[key] >= 4:
                raise LLMError("Paused because the same tool returned the same result four times.")
            if volume > 500000:
                raise LLMError("Paused because the tool results filled the working context.")
        return text

    def dispatch(call):
        tools.check(call)
        return execute_checked(call)

    for step in count():
        check_budget(0)
        progress("Thinking…" if not step else f"Thinking (step {step + 1})…")
        options = {}
        if on_text is not None:
            options.update(on_text=on_text, cancelled=cancelled)
        if isinstance(client, LLMClient):
            # The transport can ask for a result while a request is in flight.
            options.update(dispatch=dispatch, cancelled=cancelled, budget=None if long_tasks else max_steps - used)
        reply = client.chat(system, messages, specs, **options)
        if cancelled():
            raise LLMCancelled("Stopped.")
        if not reply.wants_tools:
            return reply.content.strip()

        # Validate the whole batch before any project read or draft.
        check_budget(len(reply.tool_calls))
        for call in reply.tool_calls:
            tools.check(call)
        if on_text is not None:
            on_text(None)
        messages.append(dict(role="assistant", content=reply.content, tool_calls=[
            dict(id=c.id, name=c.name, arguments=c.arguments, signature=c.signature)
            for c in reply.tool_calls]))
        for call in reply.tool_calls:
            messages.append(dict(role="tool", tool_call_id=call.id, name=call.name, content=execute_checked(call)))
