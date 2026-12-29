from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from raiker.runtime.authority.routed import current_routed_authority
from raiker.runtime.executors.base import ExecutionResult

if TYPE_CHECKING:
    from raiker.runtime.authority.models import Principal
    from raiker.runtime.authority.router import GovernedAction
    from raiker.storage.sqlite import SQLiteStore


class GithubConnectorExecutor:
    """Real executor for ``connector_github_runtime`` — one governed GitHub read.

    Reached only through ``route_action``, which already applied the capability
    gate, the per-capability decision mode (default ``ask``), and the approval
    flow — so this executor skips the mode layer and enforces everything else
    fail-closed via :class:`raiker.runtime.connectors.GithubConnectorService`:
    the owner credential (``RAIKER_GITHUB_TOKEN``, env only), the owner egress
    allowlist (``api.github.com``), and validated request components.

    Artifacts are **metadata only** — resource, repo, number, title, state, and
    content length. The fetched issue/PR body never enters runtime events; the
    chat path (the brokered ``github_read`` tool) is where the content flows
    back to the calling model as untrusted data.
    """

    capability = "connector_github_runtime"

    def __init__(
        self,
        workspace_root: str | Path,
        store: SQLiteStore,
        fetch_fn: Any | None = None,
    ) -> None:
        self._workspace_root = Path(workspace_root).resolve()
        self._store = store
        self._fetch_fn = fetch_fn

    def repository_target(self, action: GovernedAction, principal: Principal) -> dict[str, Any] | None:
        """A write's repository and operation, for the delegation check (GH-50); None for a read."""
        operation = str(action.arguments.get("operation", "read")).strip()
        repo = str(action.arguments.get("repo", "")).strip()
        if operation == "create_pull_request":
            head = str(action.arguments.get("head", "")).strip()
            return {"repository": f"github.com/{repo}", "operation": "pull_request", "branch": head or None}
        if operation in ("update_pull_request", "reply_review_comment", "resolve_review_thread"):
            # TOOL-26 / TOOL-27 — words on an existing pull request name no
            # branch, so a branch-scoped delegation cannot cover them: they ask.
            return {"repository": f"github.com/{repo}", "operation": "pull_request", "branch": None}
        if operation == "update_pull_request_branch":
            # A merge commit GitHub makes on the pull request's branch: a push,
            # and with no branch named here no delegation covers it.
            return {"repository": f"github.com/{repo}", "operation": "push", "branch": None}
        if operation == "read":
            return None
        # A comment, or anything else that writes: never covered by a delegation.
        return {"repository": f"github.com/{repo}", "operation": operation or "unknown", "branch": None}

    def execute(self, action: GovernedAction, principal: Principal) -> ExecutionResult:
        from raiker.runtime.connectors import GithubConnectorService

        operation = str(action.arguments.get("operation", "read")).strip()
        service = GithubConnectorService(
            self._workspace_root, self._store, fetch_fn=self._fetch_fn,
            principal_id=principal.principal_id if principal is not None else action.principal_id,
        )
        if operation == "create_comment":
            outcome = service.create_comment(
                str(action.arguments.get("repo", "")),
                action.arguments.get("number"),
                str(action.arguments.get("body", "")),
                authority=current_routed_authority(action.action_id),
            )
            if outcome.get("status") != "success":
                error = outcome.get("error", {})
                return self._fail(action.action_id, str(error.get("type", "connector_failed")))
            return ExecutionResult(
                ok=True,
                capability=self.capability,
                action_id=action.action_id,
                summary="GitHub comment created; content withheld from artifacts (metadata only).",
                artifacts={
                    "repo": outcome.get("repo"),
                    "number": outcome.get("issue_number"),
                    "comment_id": outcome.get("comment_id"),
                    "html_url": outcome.get("html_url"),
                    "content_redacted": True,
                },
            )
        if operation == "create_pull_request":
            outcome = service.create_pull_request(
                str(action.arguments.get("repo", "")),
                str(action.arguments.get("title", "")),
                str(action.arguments.get("head", "")),
                str(action.arguments.get("base", "")),
                str(action.arguments.get("body", "")),
                draft=action.arguments.get("draft", True) not in (False, "false", "False", 0),
                authority=current_routed_authority(action.action_id),
                receipt_context={
                    "session_id": action.origin_session_id or action.session_id or None,
                    "turn_id": action.turn_id or None,
                    "action_id": action.action_id,
                },
            )
            if outcome.get("status") != "success":
                error = outcome.get("error", {})
                return self._fail(action.action_id, str(error.get("type", "connector_failed")))
            receipt = outcome.get("receipt") or {}
            confirmed = receipt.get("confirmation") == "confirmed"
            return ExecutionResult(
                ok=True,
                capability=self.capability,
                action_id=action.action_id,
                summary=(
                    f"GitHub pull request #{outcome.get('number')} opened"
                    + (" and confirmed by GitHub" if confirmed else " — GitHub did not confirm it on read-back")
                    + "; content withheld from artifacts (metadata only)."
                ),
                artifacts={
                    "repo": outcome.get("repo"),
                    "number": outcome.get("number"),
                    "head": outcome.get("head"),
                    "base": outcome.get("base"),
                    "html_url": outcome.get("html_url"),
                    "content_redacted": True,
                    # BR-12 — what GitHub itself confirmed on read-back.
                    "receipt": {
                        key: receipt.get(key)
                        for key in ("confirmation", "head_sha", "state", "receipt_id")
                    } if receipt else None,
                },
            )
        if operation == "update_pull_request":
            raw_body = action.arguments.get("body")
            outcome = service.update_pull_request(
                str(action.arguments.get("repo", "")),
                action.arguments.get("number"),
                str(action.arguments.get("title", "") or ""),
                str(raw_body) if isinstance(raw_body, str) else None,
                authority=current_routed_authority(action.action_id),
            )
            if outcome.get("status") != "success":
                error = outcome.get("error", {})
                return self._fail(action.action_id, str(error.get("type", "connector_failed")))
            return ExecutionResult(
                ok=True,
                capability=self.capability,
                action_id=action.action_id,
                summary=(
                    f"GitHub pull request #{outcome.get('number')} updated "
                    f"({', '.join(outcome.get('updated') or [])}); content withheld from artifacts."
                ),
                artifacts={
                    "repo": outcome.get("repo"),
                    "number": outcome.get("number"),
                    "html_url": outcome.get("html_url"),
                    "updated": outcome.get("updated"),
                    "content_redacted": True,
                },
            )
        if operation in (
            "reply_review_comment", "resolve_review_thread", "update_pull_request_branch", "rerun_failed_jobs",
        ):
            authority = current_routed_authority(action.action_id)
            repo = str(action.arguments.get("repo", ""))
            number = action.arguments.get("number")
            if operation == "reply_review_comment":
                outcome = service.reply_review_comment(
                    repo, number, action.arguments.get("comment_id"),
                    str(action.arguments.get("body", "")), authority=authority,
                )
            elif operation == "resolve_review_thread":
                outcome = service.resolve_review_thread(
                    repo, number, action.arguments.get("comment_id"), authority=authority,
                )
            elif operation == "update_pull_request_branch":
                outcome = service.update_pull_request_branch(repo, number, authority=authority)
            else:
                outcome = service.rerun_failed_jobs(repo, number, authority=authority)
            if outcome.get("status") != "success":
                error = outcome.get("error", {})
                return self._fail(action.action_id, str(error.get("type", "connector_failed")))
            return ExecutionResult(
                ok=True,
                capability=self.capability,
                action_id=action.action_id,
                summary=f"GitHub {operation.replace('_', ' ')} done; content withheld from artifacts.",
                artifacts={
                    "repo": outcome.get("repo"),
                    "number": outcome.get("number"),
                    "html_url": outcome.get("html_url"),
                    "content_redacted": True,
                },
            )
        if operation != "read":
            return self._fail(action.action_id, f"unknown_operation:{operation or 'missing'}")
        outcome = service.read(
            str(action.arguments.get("resource", "")),
            str(action.arguments.get("repo", "")),
            action.arguments.get("number"),
            authority=current_routed_authority(action.action_id),
            ref=str(action.arguments.get("ref") or "") or None,
            path=str(action.arguments.get("path") or "") or None,
            query=str(action.arguments.get("query") or "") or None,
        )
        if outcome.get("status") != "success":
            error = outcome.get("error", {})
            return self._fail(action.action_id, str(error.get("type", "connector_failed")))
        return ExecutionResult(
            ok=True,
            capability=self.capability,
            action_id=action.action_id,
            summary="GitHub read completed; content withheld from artifacts (metadata only).",
            artifacts={
                "resource": outcome.get("resource"),
                "repo": outcome.get("repo"),
                "number": outcome.get("number"),
                "title": outcome.get("title"),
                "state": outcome.get("state"),
                "content_length": outcome.get("content_length"),
                "content_redacted": True,
            },
            # Never audited or stored: only a caller holding this result, such as
            # the parked turn whose read the owner approved, sees what it says.
            transient={
                "content": outcome.get("content", ""),
                "truncated": bool(outcome.get("content_truncated")),
            },
        )

    def _fail(self, action_id: str, reason_code: str) -> ExecutionResult:
        return ExecutionResult(
            ok=False,
            capability=self.capability,
            action_id=action_id,
            reason_code=reason_code,
            summary="GitHub connector runtime failed closed.",
            artifacts={},
        )


class OutlookConnectorExecutor:
    """Real executor for ``connector_outlook_runtime`` — one governed Outlook read or approved write.

    Reached only through ``route_action``; artifacts are metadata only.
    """

    capability = "connector_outlook_runtime"

    def __init__(
        self,
        workspace_root: str | Path,
        store: SQLiteStore,
        fetch_fn: Any | None = None,
    ) -> None:
        self._workspace_root = Path(workspace_root).resolve()
        self._store = store
        self._fetch_fn = fetch_fn

    def execute(self, action: GovernedAction, principal: Principal) -> ExecutionResult:
        from raiker.runtime.connector_writes import OUTLOOK_OPERATIONS, OutlookWriteService
        from raiker.runtime.connectors import OutlookConnectorService

        operation = str(action.arguments.get("operation", "read")).strip()
        if operation in OUTLOOK_OPERATIONS:
            # An approved write: the router's authority is what lets it run.
            written = OutlookWriteService(
                self._workspace_root,
                self._store,
                principal_id=principal.principal_id if principal is not None else action.principal_id,
            ).write(dict(action.arguments), authority=current_routed_authority(action.action_id))
            if written.get("status") != "success":
                error = written.get("error", {})
                return self._fail(action.action_id, str(error.get("type", "connector_failed")))
            return ExecutionResult(
                ok=True,
                capability=self.capability,
                action_id=action.action_id,
                summary=f"Outlook {operation.replace('_', ' ')} done; content withheld from artifacts.",
                artifacts={**{k: v for k, v in written.items() if k != "status"}, "content_redacted": True},
            )
        if operation != "read":
            return self._fail(action.action_id, f"unknown_operation:{operation or 'missing'}")
        service = OutlookConnectorService(
            self._workspace_root, self._store, fetch_fn=self._fetch_fn,
            principal_id=principal.principal_id if principal is not None else action.principal_id,
        )
        outcome = service.read(
            str(action.arguments.get("resource", "")),
            str(action.arguments.get("item_id", "")),
            action.arguments.get("count"),
            authority=current_routed_authority(action.action_id),
        )
        if outcome.get("status") != "success":
            error = outcome.get("error", {})
            return self._fail(action.action_id, str(error.get("type", "connector_failed")))
        return ExecutionResult(
            ok=True,
            capability=self.capability,
            action_id=action.action_id,
            summary="Outlook read completed; content withheld from artifacts (metadata only).",
            artifacts={
                "resource": outcome.get("resource"),
                "item_id": outcome.get("item_id"),
                "title": outcome.get("title"),
                "content_length": outcome.get("content_length"),
                "content_redacted": True,
            },
        )

    def _fail(self, action_id: str, reason_code: str) -> ExecutionResult:
        return ExecutionResult(
            ok=False,
            capability=self.capability,
            action_id=action_id,
            reason_code=reason_code,
            summary="Outlook connector runtime failed closed.",
            artifacts={},
        )


