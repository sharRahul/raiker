"""A connected MCP server's prompts and resources, for the owner's composer.

As in Claude Code, a server's prompt templates are slash commands
(``/mcp__server__prompt``) and its resources are ``@server:uri`` mentions. Each
is the owner putting text into their own message, so none of these asks for
approval. Owner-scoped and human-only.

* ``GET /api/mcp/prompts``: every prompt the owner's connected servers offer.
* ``POST /api/mcp/prompts/get``: one prompt's text, with its arguments filled in.
* ``GET /api/mcp/resources``: every resource those servers offer.
* ``POST /api/mcp/resources/read``: one resource's text.
"""

from __future__ import annotations

import asyncio
from typing import Any, cast

from fastapi import APIRouter, Request, status
from pydantic import Field
from typing_extensions import TypedDict

from raiker.api.dependencies import authenticate, refusal, require_human
from raiker.api.dependencies import workspace_root as _ws
from raiker.api.schemas import StrictRequest, serialize_dto
from raiker.storage.sqlite import SQLiteStore
from raiker.tools.mcp_owner_reads import McpOwnerReads

router = APIRouter()


class McpPromptArgument(TypedDict):
    name: str
    description: str
    required: bool


class McpPromptView(TypedDict):
    server: str
    name: str
    command: str
    description: str
    arguments: list[McpPromptArgument]


class McpPromptList(TypedDict):
    prompts: list[McpPromptView]


class McpResourceView(TypedDict):
    server: str
    uri: str
    name: str
    description: str
    mime_type: str


class McpResourceList(TypedDict):
    resources: list[McpResourceView]


class McpReadText(TypedDict):
    text: str


class McpPromptGetRequest(StrictRequest):
    server: str = Field(min_length=1, max_length=128)
    prompt: str = Field(min_length=1, max_length=128)
    arguments: dict[str, str] = Field(default_factory=dict)


class McpResourceReadRequest(StrictRequest):
    server: str = Field(min_length=1, max_length=128)
    uri: str = Field(min_length=1, max_length=500)


def _reads(request: Request) -> McpOwnerReads:
    session, principal = authenticate(request)
    require_human(principal)
    return McpOwnerReads(_ws(request), SQLiteStore(_ws(request)), session.principal_id)


@router.get("/api/mcp/prompts")
async def list_mcp_prompts(request: Request) -> dict[str, Any]:
    """The prompt templates the owner's connected MCP servers offer."""
    reads = _reads(request)
    prompts = await asyncio.to_thread(reads.list_prompts)
    return serialize_dto(cast(McpPromptList, {"prompts": prompts}))


@router.post("/api/mcp/prompts/get")
async def get_mcp_prompt(body: McpPromptGetRequest, request: Request) -> dict[str, Any]:
    """One prompt's text, for the owner to read and send."""
    reads = _reads(request)
    text = await asyncio.to_thread(reads.get_prompt, body.server, body.prompt, body.arguments)
    if text is None:
        raise refusal(status.HTTP_404_NOT_FOUND, "mcp_prompt_unavailable")
    return serialize_dto(cast(McpReadText, {"text": text}))


@router.get("/api/mcp/resources")
async def list_mcp_resources(request: Request) -> dict[str, Any]:
    """The resources the owner's connected MCP servers offer."""
    reads = _reads(request)
    resources = await asyncio.to_thread(reads.list_resources)
    return serialize_dto(cast(McpResourceList, {"resources": resources}))


@router.post("/api/mcp/resources/read")
async def read_mcp_resource(body: McpResourceReadRequest, request: Request) -> dict[str, Any]:
    """One resource's text, for the owner to put in their message."""
    reads = _reads(request)
    text = await asyncio.to_thread(reads.read_resource, body.server, body.uri)
    if text is None:
        raise refusal(status.HTTP_404_NOT_FOUND, "mcp_resource_unavailable")
    return serialize_dto(cast(McpReadText, {"text": text}))
