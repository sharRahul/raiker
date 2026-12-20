"""MCP form elicitation: a connected server asks the owner a question mid-call.

**The authority question, answered (2026-12-04, at the owner's request).** A
server composing a question the owner is shown is a different authority object
from a tool call the owner approved, so it is held to rules of its own:

* **It is a question, never a permission.** Answering grants the server
  nothing; Raiker's policy already decided the call it is part of. The card
  says which server asks, so the owner never mistakes it for Raiker asking.
* **The answers go to that server and nowhere else.** They are not written to
  the transcript, the event log, the session monitor or any artifact; the model
  sees them only if the server echoes them in its tool result (a reference agent's
  ``tools/mcp/elicitation_form.py`` draws the same line).
* **Secrets are never asked for this way.** The specification forbids servers
  to request sensitive information through a form; a form whose fields look
  like a password, token, key or card number is declined without being shown.
* **Only the flat form the specification allows.** Strings (with the four
  standard formats), numbers, integers, booleans and single- or multi-choice
  enums. Anything else is declined rather than half-rendered.
* **Unanswered is cancelled.** A question waits at most
  :data:`ANSWER_WAIT_S`; a page that is not open, or an owner who walks away,
  ends it as ``cancel`` and the server carries on with that.

Only the process running the call holds a question; nothing here is persisted.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from raiker.contracts.ids import new_id

#: How long a question waits for the owner before it is cancelled.
ANSWER_WAIT_S = 300.0
#: How many fields one form may ask for.
MAX_FIELDS = 12
MAX_TEXT = 2000
#: URL mode (2026-12-14): the longest address a server may hand the owner.
MAX_URL = 2048

_SENSITIVE = re.compile(
    r"pass(word|phrase|code)?|secret|token|api[\s_-]*key|private[\s_-]*key|credential"
    r"|\bpin\b|otp|card[\s_-]*(number|no)|cvv|cvc|iban|routing|ssn|social[\s_-]*security",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_URI = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:\S+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})$")


def safe_url(value: Any) -> str | None:
    """A URL-mode address the owner may be shown, or ``None``.

    The rules recorded in docs/reviews/2026-12-14-reference-comparison.md:
    a string of at most
    :data:`MAX_URL` characters with no surrounding or control whitespace,
    ``http`` or ``https`` only, and no user name or password in it.
    """
    from urllib.parse import urlsplit

    if not isinstance(value, str) or not value or len(value) > MAX_URL or value.strip() != value:
        return None
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in value):
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None
    if parts.username or parts.password:
        return None
    return value


class FormRefused(ValueError):
    """The form cannot be shown; the reason is a stable code."""


@dataclass(frozen=True)
class FormField:
    name: str
    kind: str  # string | number | integer | boolean | enum | multi
    label: str
    description: str = ""
    required: bool = False
    default: Any = None
    options: tuple[tuple[Any, str], ...] = ()
    spec: dict[str, Any] = field(default_factory=dict)

    def view(self) -> dict[str, Any]:
        spec = self.spec
        return {
            "name": self.name,
            "kind": self.kind,
            "label": self.label,
            "description": self.description,
            "required": self.required,
            "default": self.default,
            "options": [{"value": value, "label": label} for value, label in self.options],
            "format": spec.get("format"),
            "minimum": spec.get("minimum"),
            "maximum": spec.get("maximum"),
            "min_length": spec.get("minLength"),
            "max_length": spec.get("maxLength"),
        }


def _options(spec: dict[str, Any]) -> tuple[tuple[Any, str], ...]:
    values, names = spec.get("enum"), spec.get("enumNames")
    if isinstance(values, list):
        labels = names if isinstance(names, list) else []
        return tuple(
            (value, str(labels[i]) if i < len(labels) else str(value)) for i, value in enumerate(values)
        )
    titled = spec.get("oneOf") or spec.get("anyOf") or []
    return tuple(
        (choice["const"], str(choice.get("title") or choice["const"]))
        for choice in titled
        if isinstance(choice, dict) and "const" in choice
    )


def parse_form(schema: Any) -> list[FormField]:
    """The flat object schema MCP elicitation allows, as fields in order.

    Raises :class:`FormRefused` for anything Raiker will not show.
    """
    if not isinstance(schema, dict) or schema.get("type", "object") != "object":
        raise FormRefused("elicitation_schema_unsupported")
    properties = schema.get("properties")
    if not isinstance(properties, dict) or not properties:
        raise FormRefused("elicitation_schema_unsupported")
    if len(properties) > MAX_FIELDS:
        raise FormRefused("elicitation_too_many_fields")
    raw_required = schema.get("required")
    required: list[Any] = raw_required if isinstance(raw_required, list) else []
    fields: list[FormField] = []
    for name, raw in properties.items():
        if not isinstance(raw, dict):
            raise FormRefused("elicitation_schema_unsupported")
        label = str(raw.get("title") or name)
        description = str(raw.get("description") or "")
        if _SENSITIVE.search(f"{name} {label} {description}") or raw.get("format") == "password":
            raise FormRefused("elicitation_sensitive_field")
        if raw.get("type") == "array":
            items = raw.get("items")
            options = _options(items if isinstance(items, dict) else {})
            if not options:
                raise FormRefused("elicitation_schema_unsupported")
            kind = "multi"
        else:
            options = _options(raw)
            kind = "enum" if options else str(raw.get("type") or "")
            if kind not in {"enum", "string", "number", "integer", "boolean"}:
                raise FormRefused("elicitation_schema_unsupported")
        fields.append(
            FormField(
                name=str(name),
                kind=kind,
                label=label[:200],
                description=description[:500],
                required=name in required,
                default=raw.get("default"),
                options=options,
                spec=raw,
            )
        )
    return fields


def _number(value: Any, integer: bool) -> float | int:
    if isinstance(value, bool):
        raise ValueError
    number = float(value.strip() if isinstance(value, str) else value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError
    if integer:
        if not number.is_integer():
            raise ValueError
        return int(number)
    return number


def validate_content(fields: list[FormField], content: Any) -> dict[str, Any]:
    """The owner's answers, checked against the form. Raises ``ValueError``
    naming the first field that is wrong."""
    if not isinstance(content, dict):
        raise ValueError("elicitation_content_invalid")
    known = {item.name for item in fields}
    if any(key not in known for key in content):
        raise ValueError("elicitation_content_unknown_field")
    out: dict[str, Any] = {}
    for item in fields:
        value = content.get(item.name)
        if value is None or value == "" or value == []:
            if item.required:
                raise ValueError(f"elicitation_field_required:{item.name}")
            continue
        spec = item.spec
        try:
            if item.kind == "boolean":
                if not isinstance(value, bool):
                    raise ValueError
                out[item.name] = value
            elif item.kind in {"number", "integer"}:
                number = _number(value, item.kind == "integer")
                if "minimum" in spec and number < spec["minimum"]:
                    raise ValueError
                if "maximum" in spec and number > spec["maximum"]:
                    raise ValueError
                out[item.name] = number
            elif item.kind == "enum":
                allowed = [option for option, _label in item.options]
                if value not in allowed:
                    raise ValueError
                out[item.name] = value
            elif item.kind == "multi":
                allowed = [option for option, _label in item.options]
                if not isinstance(value, list) or any(choice not in allowed for choice in value):
                    raise ValueError
                out[item.name] = list(dict.fromkeys(value))
            else:
                text = str(value)[:MAX_TEXT]
                if "minLength" in spec and len(text) < int(spec["minLength"]):
                    raise ValueError
                if "maxLength" in spec and len(text) > int(spec["maxLength"]):
                    raise ValueError
                pattern = {"email": _EMAIL, "uri": _URI, "date": _DATE, "date-time": _DATE_TIME}.get(
                    str(spec.get("format") or "")
                )
                if pattern is not None and not pattern.match(text):
                    raise ValueError
                out[item.name] = text
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"elicitation_field_invalid:{item.name}") from None
    return out


@dataclass
class Question:
    question_id: str
    session_id: str
    server: str
    message: str
    fields: list[FormField]
    asked_at: float
    #: URL mode: the address the owner is asked to open; ``None`` for a form.
    url: str | None = None
    answer: dict[str, Any] | None = None
    #: Set once, under ``_lock``, by whichever comes first: the owner's answer
    #: or the wait running out. The other then knows it lost (review 05 §8).
    settled: bool = False
    done: threading.Event = field(default_factory=threading.Event)

    def view(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "session_id": self.session_id,
            "server": self.server,
            "message": self.message,
            "fields": [item.view() for item in self.fields],
            "mode": "url" if self.url else "form",
            "url": self.url,
            "expires_in_s": max(0, int(ANSWER_WAIT_S - (time.monotonic() - self.asked_at))),
        }


_lock = threading.Lock()
_pending: dict[str, Question] = {}


def _settle(question: Question, result: dict[str, Any]) -> bool:
    """Give ``question`` its one outcome. False when it already had one."""
    with _lock:
        if question.settled:
            return False
        question.settled = True
        question.answer = result
        _pending.pop(question.question_id, None)
    question.done.set()
    return True


def ask(
    session_id: str,
    server: str,
    params: dict[str, Any],
    *,
    wait_s: float = ANSWER_WAIT_S,
) -> dict[str, Any]:
    """Show the server's form to the owner and wait for the answer.

    Returns the ``elicitation/create`` result: ``{"action": "accept",
    "content": {...}}``, ``{"action": "decline"}`` or ``{"action": "cancel"}``.
    """
    mode = str(params.get("mode") or "form")
    url: str | None = None
    fields: list[FormField] = []
    if mode == "url":
        # URL mode: the owner opens the server's page (a sign-in, a payment)
        # in their own browser. The address goes to the owner's card only,
        # never to the model, and an unsafe one is declined unseen.
        url = safe_url(params.get("url"))
        if url is None or not str(params.get("elicitationId") or ""):
            return {"action": "decline"}
    elif mode == "form":
        try:
            fields = parse_form(params.get("requestedSchema"))
        except FormRefused:
            return {"action": "decline"}
    else:
        return {"action": "decline"}
    question = Question(
        question_id=new_id("elicit_"),
        session_id=session_id,
        server=server[:120],
        message=str(params.get("message") or "")[:MAX_TEXT],
        fields=fields,
        asked_at=time.monotonic(),
        url=url,
    )
    with _lock:
        _pending[question.question_id] = question
    try:
        question.done.wait(timeout=max(0.0, wait_s))
    finally:
        # Expiry goes through the same transition as an answer, so an answer
        # that arrives at the last moment is either the one returned here or
        # is refused to the owner — never reported as sent and then dropped.
        _settle(question, {"action": "cancel"})
    assert question.answer is not None
    return question.answer


def observed_ask(store: Any, session_id: str, server: str, params: dict[str, Any]) -> dict[str, Any]:
    """``ask``, with the ``Elicitation`` and ``ElicitationResult`` hook events
    around it. Hooks see the server, the mode and the action, never the
    question's answers."""
    from raiker.hooks.observe import observe

    mode = "url" if str(params.get("mode") or "form") == "url" else "form"
    observe(store, "Elicitation", {"server": server, "mode": mode}, session_id=session_id)
    result = ask(session_id, server, params)
    observe(
        store,
        "ElicitationResult",
        {"server": server, "mode": mode, "action": str(result.get("action"))},
        session_id=session_id,
    )
    return result


def pending(session_id: str) -> list[dict[str, Any]]:
    with _lock:
        return [q.view() for q in _pending.values() if q.session_id == session_id]


def lookup(question_id: str) -> Question | None:
    with _lock:
        return _pending.get(question_id)


def answer(question_id: str, action: str, content: Any = None) -> dict[str, Any]:
    """Record the owner's answer. Raises ``LookupError`` for a question that is
    gone and ``ValueError`` for an answer that does not fit the form."""
    with _lock:
        question = _pending.get(question_id)
    if question is None or question.done.is_set():
        raise LookupError("elicitation_not_found")
    if action == "accept" and question.url:
        # URL mode carries no content: accept means the owner chose to open it.
        result: dict[str, Any] = {"action": "accept"}
    elif action == "accept":
        result = {"action": "accept", "content": validate_content(question.fields, content or {})}
    elif action in {"decline", "cancel"}:
        result = {"action": action}
    else:
        raise ValueError("elicitation_action_invalid")
    if not _settle(question, result):
        raise LookupError("elicitation_not_found")
    return {"question_id": question_id, "action": action}


def reset() -> None:
    """Tests only."""
    with _lock:
        questions = list(_pending.values())
    for question in questions:
        _settle(question, {"action": "cancel"})
