"""Buddy owns the tool contract and execution loop for every chat provider.

Providers can request one of the calls offered for this turn. UI actions,
project writes and approval handlers are never registered here.
"""
import hashlib
import json
from copy import deepcopy
from itertools import count


class LLMError(RuntimeError):
    """A safe message to display when a request stops."""

    code = 0  # HTTP status where applicable


class InvalidArguments(LLMError):
    """Only Buddy's own tool names and schema details may enter a repair prompt."""

    def __init__(self, name, reason):
        super().__init__(f"Buddy blocked invalid arguments for {name}. {reason}")


class ToolPause(LLMError):
    """A local run limit stopped the turn. Validated drafts remain reviewable."""


class LLMCancelled(LLMError):
    """The caller requested Stop."""


AGENT_TOOLS = frozenset({
    "search_manual", "read_manual_page", "search_buddy_docs", "project_state",
    "describe_tool", "offer_tool", "propose_action", "use_buddy_tool",
    "inspect_fusion", "edit_guide", "draft_edit", "fusion_skill", "fusion_reference", "search_models", "report_progress",
})
# Standalone calls for Settings and Buddy Edit have even smaller tool sets.
CLIENT_TOOLS = AGENT_TOOLS | {"ping"}

# Public, display-only updates for Ask Buddy and the standalone edit planner.
UPDATE = {
    "name": "report_progress",
    "description": "Show a short public status update about the current task.",
    "parameters": {
        "type": "object",
        "properties": {"update": {"type": "string", "maxLength": 160}},
        "required": ["update"], "additionalProperties": False,
    },
}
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


def _problem(args, schema):
    # Never display a provider's values or unknown field names.
    fields = schema.get("properties", {})
    for key in schema.get("required", ()):
        if key not in args:
            return f"Missing required field '{key}'."
    for key, spec in fields.items():
        if key in args and not _matches(args[key], spec):
            if "enum" in spec:
                return f"Choose a listed value for '{key}'."
            if "maxLength" in spec:
                return f"'{key}' must be text up to {spec['maxLength']} characters."
            return f"Check '{key}' against the required type ({spec['type']})."
    if fields:
        return "Only these fields are allowed: " + ", ".join(fields) + "."
    return "This tool accepts no fields."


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
        if not isinstance(call.id, str) or not isinstance(call.signature, str):
            raise LLMError(INVALID)
        if not isinstance(call.arguments, dict):
            raise InvalidArguments(call.name, "Expected one complete JSON object with unique keys "
                                   "and finite numbers.")
        schema = self._schemas[call.name]
        args = arguments(call.arguments)
        if not _matches(args, schema):
            raise InvalidArguments(call.name, _problem(args, schema))
        if call.name in ENCODED_OBJECTS:
            field, limit = ENCODED_OBJECTS[call.name]
            raw = args.get(field)
            if not isinstance(raw, str) or len(raw) > limit:
                raise InvalidArguments(call.name, f"'{field}' must be text up to {limit} characters.")
            try:
                arguments(raw)
            except LLMError:
                raise InvalidArguments(call.name, f"'{field}' must encode one complete JSON object "
                                       "with unique keys and finite numbers.") from None

    def check_batch(self, calls):
        # A correctable mistake must never mask a forbidden call later in the batch.
        problem = None
        for call in calls:
            try:
                self.check(call)
            except InvalidArguments as exc:
                problem = problem or exc
        if problem:
            raise problem


class ToolGuard:
    """Bound tool data and repeated results across one request."""

    def __init__(self):
        self.repeats = {}
        self.volume = 0

    def run(self, call, execute):
        text = execute(call)
        data = json.dumps([call.name, call.arguments, text], sort_keys=True, default=str).encode()
        key = hashlib.sha256(data).digest()
        self.repeats[key] = self.repeats.get(key, 0) + 1
        self.volume += len(data)
        if self.repeats[key] >= 4:
            raise ToolPause("Paused because the same tool returned the same result four times.")
        if self.volume > 500000:
            raise ToolPause("Paused because the tool results filled the working context.")
        return text


def run_turn(client, system, messages, specs, execute, *, on_text, cancelled, progress, on_summary=None):
    """Handle callback transports and complete batches through the same gate."""
    from .llm import LLMClient

    tools = ToolSet(specs)
    guard = ToolGuard()
    repairs = 0
    correction = ""

    def check_active():
        if cancelled():
            raise LLMCancelled("Stopped.")

    def execute_checked(call):
        check_active()
        return guard.run(call, execute)

    def dispatch(call):
        tools.check(call)
        return execute_checked(call)

    def repair(exc):
        nonlocal repairs
        check_active()
        # Preserve progress on multi-step requests. Never run a rejected call,
        # replay its arguments, or start a retry loop for a bad first request.
        if not guard.repeats:
            raise exc
        if repairs >= 2:
            raise ToolPause(f"{exc} Paused after two correction attempts.") from None
        repairs += 1
        progress("Correcting tool arguments…")
        return (f"{exc} Nothing from that batch ran. Correct the call using the offered schema "
                "or explain the limitation. Do not repeat completed steps.")

    for step in count():
        check_active()
        progress("Thinking…" if not step else f"Thinking (step {step + 1})…")
        options = {}
        if on_text is not None:
            options.update(on_text=on_text, cancelled=cancelled)
        if isinstance(client, LLMClient):
            options.update(dispatch=dispatch, cancelled=cancelled, on_invalid=repair)
            if on_summary:
                options["on_summary"] = on_summary
        try:
            reply = client.chat(system + correction, messages, specs, **options)
            check_active()
            if not reply.wants_tools:
                return reply.content.strip()
            tools.check_batch(reply.tool_calls)
        except InvalidArguments as exc:
            # HTTP providers receive only a locally generated diagnostic for
            # the next request. The last validated message history stays intact.
            correction = "\n\n" + repair(exc)
            if on_text is not None:
                on_text(None)
            continue
        correction = ""
        if on_text is not None:
            on_text(None)
        messages.append(dict(role="assistant", content=reply.content, tool_calls=[
            dict(id=c.id, name=c.name, arguments=c.arguments, signature=c.signature)
            for c in reply.tool_calls]))
        for call in reply.tool_calls:
            messages.append(dict(role="tool", tool_call_id=call.id, name=call.name, content=execute_checked(call)))
