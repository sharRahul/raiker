"""Every model-facing tool follows Claude's tool template.

A Claude tool is a name, a description and an input_schema whose every
property has a type and a description. A new tool, or a new argument, that
reaches the model as a bare ``{"type": "string"}`` fails here.
"""

from __future__ import annotations

from raiker.models import tool_arg_docs
from raiker.models.contracts import ToolSpec
from raiker.models.tool_call_validation import default_tool_specs
from raiker.runtime import connector_writes


def test_every_property_has_a_type_and_a_description() -> None:
    missing = [
        f"{spec.name}.{arg}"
        for spec in default_tool_specs()
        for arg, schema in spec.parameters["properties"].items()
        if not schema.get("description")
        or not ("type" in schema or "anyOf" in schema or "oneOf" in schema)
    ]
    assert missing == [], f"add these to raiker/models/tool_arg_docs.py: {missing}"


def test_required_arguments_are_declared_properties() -> None:
    for spec in default_tool_specs():
        assert set(spec.parameters["required"]) <= set(spec.parameters["properties"]), spec.name
        assert spec.description and spec.description != spec.name, spec.name


def test_claude_shape() -> None:
    spec = ToolSpec(name="t", description="d", parameters={"type": "object", "properties": {}})
    assert spec.to_claude_tool() == {
        "name": "t",
        "description": "d",
        "input_schema": {"type": "object", "properties": {}},
    }


def test_copied_operation_lists_match_the_runtime() -> None:
    assert tool_arg_docs.GMAIL_OPERATIONS == connector_writes.GMAIL_OPERATIONS
    assert tool_arg_docs.GCAL_OPERATIONS == connector_writes.GCAL_OPERATIONS
    assert tool_arg_docs.SLACK_OPERATIONS == connector_writes.SLACK_OPERATIONS
