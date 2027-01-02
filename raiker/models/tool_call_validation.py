from __future__ import annotations

import json
from typing import Any

from raiker.contracts.ids import new_id
from raiker.contracts.models import OWNER_QUESTION_TOOL, ToolAction
from raiker.models.contracts import ToolCallProposal, ToolSpec
from raiker.models.tool_arg_docs import arg_doc
from raiker.models.tool_registry import (
    ARG_SCHEMAS,
    MODEL_EXPOSED_TOOLS,
    OPTIONAL_ARGS,
    REQUIRED_ARGS,
    REQUIRED_LIST_ARGS,
    TOOL_DESCRIPTIONS,
    TOOL_RISK,
    TOOL_RISK_BANDS,
    mcp_tool_risk_band,
)
from raiker.tools.mcp_tools import is_mcp_tool, parse_mcp_tool_name

# The per-tool tables are derived from one declaration per tool, where a
# missing field fails construction. See `raiker.models.tool_registry`.
_TOOL_RISK = TOOL_RISK
_MODEL_EXPOSED_TOOLS = MODEL_EXPOSED_TOOLS
_REQUIRED_ARGS = REQUIRED_ARGS
_REQUIRED_LIST_ARGS = REQUIRED_LIST_ARGS
_ARG_SCHEMAS = ARG_SCHEMAS
_OPTIONAL_ARGS = OPTIONAL_ARGS
_TOOL_DESCRIPTIONS = TOOL_DESCRIPTIONS

# A projected MCP tool (``mcp__<server>__<tool>``) is deliberately *not* in the
# registry: the tools a turn may call depend on which servers the owner
# connected, so the set is dynamic and validation checks the *shape*
# and stays store-free. Whether that server and tool actually exist is answered
# at execution, where the capability gate, the decision mode, containment, and
# the advertised tool list all apply. Reaching a registered server runs code
# Raiker does not own, so a call carries the same risk band as a connector read:
# `ask`/`auto` withhold it by default.
_MCP_TOOL_RISK: tuple[str, bool] = (mcp_tool_risk_band(), False)


def required_arguments(tool_name: str) -> tuple[str, ...]:
    """The arguments a call to ``tool_name`` must carry, as the model is told them."""
    named = (*_REQUIRED_ARGS.get(tool_name, ()), *_REQUIRED_LIST_ARGS.get(tool_name, ()))
    if tool_name == "edit_file" and "old_text" not in named:
        named = (*named, "old_text")
    return tuple(dict.fromkeys(named))


class ToolCallRejected(ValueError):
    """Raised when a model-proposed tool call fails validation (OWASP LLM05)."""

    def __init__(self, reason: str, *, tool_name: str) -> None:
        super().__init__(reason)
        self.reason = reason
        self.tool_name = tool_name


# The shape a question has to have before it reaches the owner.
#
# The bounds match the reference contract (1-4 questions, 2-4 options each, a
# short header) because they are good bounds and because a Raiker skill an owner
# writes should port. They are enforced here rather than trusted: `question`,
# `header`, `label` and `description` are all model-authored text that a person
# is about to read and act on, so the count, the length and the type are checked
# before anything is stored, and the surface renders them as data.
MAX_OWNER_QUESTIONS = 4
MAX_OWNER_QUESTION_OPTIONS = 4
MIN_OWNER_QUESTION_OPTIONS = 2
MAX_OWNER_QUESTION_CHARS = 400
MAX_OWNER_HEADER_CHARS = 12
MAX_OWNER_OPTION_CHARS = 200
#: An option's preview (a snippet, a layout, a draft line) is shown
#: only when the owner looks at that option, so it may be longer than a label.
MAX_OWNER_PREVIEW_CHARS = 1200


def _text(value: object, limit: int, field: str) -> str:
    if not isinstance(value, str):
        raise ToolCallRejected(f"question_{field}_not_text", tool_name=OWNER_QUESTION_TOOL)
    text = value.strip()
    if not text:
        raise ToolCallRejected(f"question_{field}_empty", tool_name=OWNER_QUESTION_TOOL)
    if len(text) > limit:
        raise ToolCallRejected(f"question_{field}_too_long", tool_name=OWNER_QUESTION_TOOL)
    return text


def _shortened(text: str, limit: int) -> str:
    """*text* within *limit*, ending at a whole word where there is one."""
    cut = text[:limit]
    if not text[limit].isspace() and " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip()


def _list_from_text(value: object) -> object:
    """The list in *value* when a small model wrote it as JSON text."""
    if not isinstance(value, str):
        return value
    try:
        decoded = json.loads(value)
    except ValueError:
        return value
    return decoded if isinstance(decoded, list) else value


def _owner_question_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """The questions in their one shape, however a small model wrapped them.

    It often sends a single question with no list around it, and the choices as
    JSON text. What is read here is checked like any other question.
    """
    questions = arguments.get("questions")
    if questions is None and "question" in arguments:
        questions = [dict(arguments)]
    questions = _list_from_text(questions)
    if isinstance(questions, list):
        questions = [
            {**entry, "options": _list_from_text(entry.get("options"))} if isinstance(entry, dict) else entry
            for entry in questions
        ]
    return {"questions": questions}


def _validate_owner_questions(value: object) -> None:
    """Refuse a malformed question before the owner is ever shown one."""
    if isinstance(value, str) and value.strip():
        raise ToolCallRejected("questions_not_a_list", tool_name=OWNER_QUESTION_TOOL)
    if not isinstance(value, list) or not value:
        raise ToolCallRejected("questions_missing", tool_name=OWNER_QUESTION_TOOL)
    if len(value) > MAX_OWNER_QUESTIONS:
        raise ToolCallRejected("too_many_questions", tool_name=OWNER_QUESTION_TOOL)
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, dict):
            raise ToolCallRejected("question_not_object", tool_name=OWNER_QUESTION_TOOL)
        question = _text(entry.get("question"), MAX_OWNER_QUESTION_CHARS, "text")
        # The answer comes back keyed by the question text, exactly as the
        # reference contract does it, so two identical questions would make one
        # answer ambiguous. Refused rather than silently merged.
        if question in seen:
            raise ToolCallRejected("duplicate_question", tool_name=OWNER_QUESTION_TOOL)
        seen.add(question)
        # A label one word too long is shortened, not refused: sent back to a small
        # model, it cost the whole question.
        header = entry.get("header")
        if isinstance(header, str) and len(header.strip()) > MAX_OWNER_HEADER_CHARS:
            entry["header"] = _shortened(header.strip(), MAX_OWNER_HEADER_CHARS)
        _text(entry.get("header"), MAX_OWNER_HEADER_CHARS, "header")
        options = entry.get("options")
        if not isinstance(options, list):
            raise ToolCallRejected("question_options_missing", tool_name=OWNER_QUESTION_TOOL)
        if not MIN_OWNER_QUESTION_OPTIONS <= len(options) <= MAX_OWNER_QUESTION_OPTIONS:
            raise ToolCallRejected("question_option_count", tool_name=OWNER_QUESTION_TOOL)
        labels: set[str] = set()
        recommended = 0
        for option in options:
            if not isinstance(option, dict):
                raise ToolCallRejected("question_option_not_object", tool_name=OWNER_QUESTION_TOOL)
            label = _text(option.get("label"), MAX_OWNER_OPTION_CHARS, "option_label")
            # The answer is returned as the chosen label, so labels have to be
            # distinguishable for the same reason questions do.
            if label in labels:
                raise ToolCallRejected("duplicate_option", tool_name=OWNER_QUESTION_TOOL)
            labels.add(label)
            _text(option.get("description"), MAX_OWNER_OPTION_CHARS, "option_description")
            # A recommendation is the model's suggestion, drawn as a
            # tag by the app; it never pre-selects, so it is a marker and only
            # one option per question may carry it.
            if "recommended" in option:
                if not isinstance(option["recommended"], bool):
                    raise ToolCallRejected("question_recommended_not_bool", tool_name=OWNER_QUESTION_TOOL)
                if option["recommended"]:
                    recommended += 1
            if "preview" in option:
                _text(option.get("preview"), MAX_OWNER_PREVIEW_CHARS, "option_preview")
        if recommended > 1:
            raise ToolCallRejected("question_recommended_more_than_one", tool_name=OWNER_QUESTION_TOOL)
        if "multiSelect" in entry and not isinstance(entry["multiSelect"], bool):
            raise ToolCallRejected("question_multiselect_not_bool", tool_name=OWNER_QUESTION_TOOL)


def risk_for_tool(tool_name: str) -> str:
    """The band any proposal of *tool_name* carries, model-proposed or not.

    Three places built a `ToolAction` without going through the validator and
    each stamped a band of its own: the subagent runner wrote `low` for every
    step whatever the tool was, and the plugin runtime wrote `medium`. Both were
    right by coincidence at the time and neither would have noticed becoming
    wrong — a tool marked delegable, or a plugin reaching one that leaves the
    machine, would have been laundered into a milder band than it carries, and in
    `auto` decision mode `low` is the band that runs unprompted.

    A projected MCP tool has no registry entry by design, so it takes the band
    declared for the whole class. An unregistered name is an error rather than a
    default: guessing a band for a tool nobody declared is how the coincidences
    above happened.
    """
    if is_mcp_tool(tool_name):
        return _MCP_TOOL_RISK[0]
    try:
        # Every registered tool, not only the model-exposed ones: a subagent may
        # be delegated `vector_get`, which is deliberately absent from the
        # model's catalogue and still needs a band.
        return TOOL_RISK_BANDS[tool_name]
    except KeyError:
        raise ToolCallRejected(f"unknown_tool:{tool_name}", tool_name=tool_name) from None


def tool_spec(name: str) -> ToolSpec:
    """One registered tool's schema, exactly as the model is offered it.

    Split out of :func:`default_tool_specs` so `tool_search` can hand back the
    schema of a deferred tool without rebuilding all forty-nine (backlog #16) —
    and so both paths are provably the same schema rather than two renderings
    that could drift.
    """
    required = [*_REQUIRED_ARGS.get(name, ()), *_REQUIRED_LIST_ARGS.get(name, ())]
    schemas = _ARG_SCHEMAS.get(name, {})
    # Every property has a type and a description. A
    # tool's own schema wins; otherwise the shared parameter docs fill it in.
    properties: dict[str, Any] = {
        arg: {**(arg_doc(name, arg) or {"type": "string"}), **schemas.get(arg, {})}
        for arg in (*required, *_OPTIONAL_ARGS.get(name, ()))
    }
    return ToolSpec(
        name=name,
        description=_TOOL_DESCRIPTIONS.get(name, name),
        parameters={"type": "object", "properties": properties, "required": required},
    )


def default_tool_specs() -> list[ToolSpec]:
    """Tool schemas advertised to the model. Only registered, brokered tools are offered."""

    return [tool_spec(name) for name in sorted(_MODEL_EXPOSED_TOOLS)]


def validate_tool_call(proposal: ToolCallProposal) -> ToolAction:
    """Validate an untrusted model tool call and convert it into a ToolAction.

    Raises ToolCallRejected for unknown tools, non-object arguments, or missing required
    fields. Only validated calls become ToolActions; they still flow through the policy
    engine and approval path unchanged.
    """

    tool_name = proposal.tool_name
    mcp_tool = parse_mcp_tool_name(tool_name)
    if mcp_tool is None and tool_name not in _MODEL_EXPOSED_TOOLS:
        raise ToolCallRejected(f"unknown_tool:{tool_name}", tool_name=tool_name)
    arguments: dict[str, Any] = proposal.arguments
    if not isinstance(arguments, dict):
        raise ToolCallRejected("arguments_not_object", tool_name=tool_name)
    if mcp_tool is not None:
        # The server's own arguments, at the top level as it declared them; the
        # server validates them against its schema.
        risk_level, requires_approval = _MCP_TOOL_RISK
        return ToolAction(
            action_id=new_id("act_"),
            tool_name=tool_name,
            arguments=arguments,
            risk_level=risk_level,
            requires_approval=requires_approval,
            proposed_by="model",
        )
    if tool_name == OWNER_QUESTION_TOOL:
        arguments = _owner_question_arguments(arguments)
        _validate_owner_questions(arguments.get("questions"))
    # Small models send a yes or no as text, and "false" would read as true.
    for field, schema in _ARG_SCHEMAS.get(tool_name, {}).items():
        said = arguments.get(field)
        if schema.get("type") == "boolean" and isinstance(said, str) and said.strip().lower() in {"true", "false"}:
            arguments = {**arguments, field: said.strip().lower() == "true"}
    for required in _REQUIRED_ARGS.get(tool_name, ()):
        value = arguments.get(required)
        if not isinstance(value, str) or value == "":
            raise ToolCallRejected(f"missing_argument:{required}", tool_name=tool_name)
    for required in _REQUIRED_LIST_ARGS.get(tool_name, ()):
        listed = arguments.get(required)
        if not isinstance(listed, list) or not listed:
            raise ToolCallRejected(f"missing_argument:{required}", tool_name=tool_name)
    # `old_text` became optional so `insert_line` could exist, not so
    # an edit could name neither: a call with no insert line still has to say
    # what it replaces, refused here exactly as when it was a required string.
    if tool_name == "edit_file" and arguments.get("insert_line") in (None, ""):
        old_text = arguments.get("old_text")
        if not isinstance(old_text, str) or old_text == "":
            raise ToolCallRejected("missing_argument:old_text", tool_name=tool_name)
    if tool_name == "create_document" and not str(arguments["path"]).lower().endswith(
        (".md", ".markdown", ".docx", ".xlsx", ".pdf")
    ):
        raise ToolCallRejected("document_path_must_be_markdown", tool_name=tool_name)
    risk_level, requires_approval = _TOOL_RISK[tool_name]
    return ToolAction(
        action_id=new_id("act_"),
        tool_name=tool_name,
        arguments=arguments,
        risk_level=risk_level,
        requires_approval=requires_approval,
        proposed_by="model",
    )
