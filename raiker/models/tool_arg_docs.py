"""Parameter docs for model-facing tool schemas, in the shape Claude's tools use.

A Claude tool is ``name``, ``description`` and an ``input_schema`` in which
every property carries a ``type`` and a ``description``, with ``enum`` where
the values are fixed. A registered tool whose argument has no schema of its own
used to reach the model as a bare ``{"type": "string"}``: the model had to
guess what ``resource`` or ``scope`` took from the tool's prose. This table
fills those in. A tool's own ``arg_schemas`` entry always wins; a per-tool entry
here beats the shared one for that argument name.
"""

from __future__ import annotations

from typing import Any

# Copied, not imported: importing the runtime from here would be circular. A
# test checks them against raiker.runtime.connector_writes.
GMAIL_OPERATIONS = ("create_draft", "send_message", "reply", "forward")
GCAL_OPERATIONS = ("create_event", "update_event", "delete_event", "respond_to_event")
SLACK_OPERATIONS = ("post_message",)


def _s(description: str, **extra: Any) -> dict[str, Any]:
    return {"type": "string", "description": description, **extra}


#: Shared meaning of an argument name, whichever tool takes it.
SHARED_ARG_DOCS: dict[str, dict[str, Any]] = {
    "path": _s("Path relative to the workspace root."),
    "query": _s("What to search for."),
    "command": _s("The shell command to run, exactly as it would be typed."),
    "text": _s("The full text content."),
    "name": _s("The name to look up."),
    "url": _s("The absolute http(s) URL."),
    "repo": _s("The GitHub repository as 'owner/name'."),
    "memory_id": _s("The memory's id, as memory_search or memory_get returned it."),
    "entity_id": _s("A knowledge-graph entity id, as knowledge_graph action=entities returned it."),
    "session_id": _s("A conversation id, to stay inside that one conversation."),
    "project_id": _s("The project's id."),
    "message_id": _s("The message's id, as the connector returned it."),
    "connector_id": _s("The enabled connector's id."),
    "operation_id": _s("The connector manifest's operation id."),
    "run_id": _s(
        "The background run's id, as run_command or background_run action=list returned it."
    ),
    "remote": _s("The Git remote's name, such as 'origin'."),
    "branch": _s("The branch name."),
    "base": _s("The base branch."),
    "head": _s("The branch that holds the changes."),
    "title": _s("A short title."),
    "body": _s("The body text."),
    "message": _s("The commit message."),
    "pattern": _s("A glob pattern such as 'src/**/*.py'."),
    "scope": _s("Which memory to use.", enum=["project", "global"]),
    "after": _s("Only matches on or after this ISO-8601 date."),
    "before": _s("Only matches on or before this ISO-8601 date."),
    "channel": _s("The Slack channel id, such as C0123456789."),
    "calendar_id": _s("The calendar's id; 'primary' for the owner's main calendar."),
    "number": {"type": "integer", "description": "The issue, pull request or workflow run number."},
}

#: An argument whose meaning depends on the tool.
TOOL_ARG_DOCS: dict[tuple[str, str], dict[str, Any]] = {
    ("apply_patch", "patch"): _s(
        "A unified diff; it may touch several files and applies all or nothing."
    ),
    ("create_document", "path"): _s("Where to write the document, relative to the workspace root."),
    ("create_document", "text"): _s("The document's full content."),
    ("write_file", "text"): _s("The file's full new content."),
    ("edit_file", "new_text"): _s("The text that replaces the matched text."),
    ("background_run", "input"): _s(
        "One line to type into a run that has a terminal (action=input)."
    ),
    ("code_map_references", "name"): _s("The symbol whose references to list."),
    ("find_definition", "name"): _s("The symbol whose definition to find."),
    ("consult_advisor", "question"): _s("The question for the advisor, with the context it needs."),
    ("create_task", "title"): _s("What the task is, in a short line."),
    ("diff_files", "before_path"): _s("The older file, relative to the workspace root."),
    ("diff_files", "after_path"): _s("The newer file, relative to the workspace root."),
    ("git_branch", "name"): _s("The new branch's name."),
    ("git_branch", "base"): _s("What to branch from; the current branch when left out."),
    ("git_clone", "repository"): _s("The repository URL to clone."),
    ("git_clone", "path"): _s("Where to clone it, relative to the workspace root."),
    ("git_push", "branch"): _s("The branch to push."),
    ("grep", "query"): _s("The text or regular expression to search file contents for."),
    ("glob", "pattern"): _s("A glob pattern such as 'src/**/*.py'."),
    ("knowledge_graph", "query"): _s("An entity name to find or resolve."),
    ("memory_write", "text"): _s("One short, self-contained fact or preference to remember."),
    ("memory_write", "memory_type"): _s("The kind of memory, such as 'preference' or 'fact'."),
    ("memory_write", "tags"): _s("Comma-separated tags."),
    ("memory_reflect", "scope"): _s("Which memory to gather from.", enum=["project", "global"]),
    ("skill_load", "name"): _s("The installed skill's name."),
    ("skill_load", "file"): _s("One of the files the skill lists, to read it."),
    ("spawn_subagent", "objective"): _s(
        "What the subagent should find out or do, stated completely."
    ),
    ("tool_search", "query"): _s("Words describing the tool you need, or its exact name."),
    ("web_search", "query"): _s("The web search query."),
    ("read_file", "path"): _s(
        "The file to read, relative to the workspace root. Images come back attached."
    ),
    ("stat_path", "path"): _s("The file or folder to describe, relative to the workspace root."),
    ("document_symbols", "path"): _s("The source file to outline, relative to the workspace root."),
    ("github_write", "operation"): _s(
        "The write to make.",
        enum=[
            "create_pull_request",
            "update_pull_request",
            "create_comment",
            "reply_review_comment",
            "resolve_review_thread",
            "update_pull_request_branch",
            "rerun_failed_jobs",
        ],
    ),
    ("github_write", "body"): _s("The pull request description, comment or reply text."),
    ("github_write", "title"): _s("The pull request title."),
    ("gmail_read", "resource"): _s("What to read.", enum=["message", "thread"]),
    ("gcal_read", "resource"): _s("What to read.", enum=["event", "calendar"]),
    ("slack_read", "resource"): _s("What to read.", enum=["channel_history", "channel_info"]),
    ("outlook_read", "resource"): _s(
        "What to read.", enum=["messages", "message", "events", "event"]
    ),
    ("gmail_write", "operation"): _s("The Gmail write to make.", enum=list(GMAIL_OPERATIONS)),
    ("gmail_write", "cc"): {
        "type": "array",
        "items": {"type": "string"},
        "description": "Cc addresses.",
    },
    ("gmail_write", "bcc"): {
        "type": "array",
        "items": {"type": "string"},
        "description": "Bcc addresses.",
    },
    ("gcal_write", "operation"): _s("The calendar change to make.", enum=list(GCAL_OPERATIONS)),
    ("gcal_write", "summary"): _s("The event's title."),
    ("gcal_write", "description"): _s("The event's notes."),
    ("gcal_write", "location"): _s("Where the event is."),
    ("gcal_write", "response"): _s(
        "The owner's answer to the invitation.", enum=["accepted", "declined", "tentative"]
    ),
    ("slack_write", "operation"): _s("The Slack write to make.", enum=list(SLACK_OPERATIONS)),
    ("browser", "action"): _s("What to do.", enum=["open", "read", "links", "follow", "back", "scroll", "screenshot", "close"]),
    ("browser", "url"): _s("The https URL to open (action=open)."),
    ("browser", "ref"): _s("A link's ref from action=links (action=follow)."),
    ("browser", "direction"): _s("Which way to scroll.", enum=["down", "up"]),
    ("browser_act", "action"): _s("What to do on the page.", enum=["click", "type", "select", "press"]),
    ("browser_act", "ref"): _s("The control's ref from browser action=links."),
    ("browser_act", "text"): _s("The text to type (action=type)."),
    ("browser_act", "submit"): {"type": "boolean", "description": "Press Enter after typing."},
    ("browser_act", "value"): _s("The option to choose (action=select)."),
    ("browser_act", "key"): _s("The key to press, such as Enter or Tab (action=press)."),
    ("cloud_execute", "command"): _s("The command to run in the cloud sandbox."),
    ("remote_execute", "command"): _s("The command to run on the remote machine."),
}


def arg_doc(tool: str, arg: str) -> dict[str, Any] | None:
    """The documented schema for *arg* of *tool*, or None when there is none."""
    doc = TOOL_ARG_DOCS.get((tool, arg)) or SHARED_ARG_DOCS.get(arg)
    return dict(doc) if doc is not None else None
