"""Raiker's connector directory: official remote MCP servers, as Claude lists them.

An entry is a description, never a connection. Adding one runs the ordinary
governed create path (``create_remote_mcp_server``) and its tools still wait
for the owner's review; signing in is the browser sign-in in
``mcp_remote_auth``. The list ships in ``raiker/config/mcp-directory.json``.
"""

from __future__ import annotations

import json
import urllib.parse
from functools import lru_cache
from importlib.resources import files
from typing import Any

SIGN_IN_KINDS = frozenset({"oauth", "token"})


class DirectoryError(ValueError):
    """The shipped directory is malformed."""


def _checked(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise DirectoryError("entry_not_object")
    for key in ("id", "name", "category", "description", "url", "sign_in"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            raise DirectoryError(f"missing_{key}")
    parts = urllib.parse.urlsplit(entry["url"])
    if parts.scheme != "https" or not parts.hostname:
        raise DirectoryError(f"not_https:{entry['id']}")
    if entry["sign_in"] not in SIGN_IN_KINDS:
        raise DirectoryError(f"sign_in:{entry['id']}")
    if entry["sign_in"] == "token" and not (entry.get("header") and entry.get("header_value")):
        raise DirectoryError(f"token_header:{entry['id']}")
    if entry.get("client") is not None and entry["client"] not in {"google", "microsoft"}:
        raise DirectoryError(f"client:{entry['id']}")
    if not isinstance(entry.get("scopes", []), list) or not isinstance(
        entry.get("authorize_params", {}), dict
    ):
        raise DirectoryError(f"scopes:{entry['id']}")
    return dict(entry)


@lru_cache(maxsize=1)
def directory() -> tuple[dict[str, Any], ...]:
    raw = json.loads(files("raiker.config").joinpath("mcp-directory.json").read_text("utf-8"))
    entries = tuple(_checked(item) for item in raw.get("connectors", []))
    if len({e["id"] for e in entries}) != len(entries):
        raise DirectoryError("duplicate_id")
    return entries


def entry(connector_id: str) -> dict[str, Any] | None:
    return next((dict(e) for e in directory() if e["id"] == connector_id), None)
