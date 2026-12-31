from __future__ import annotations

import shlex
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from raiker.execution.code_placement import HOST_NETWORK_CODE_CAPABILITY
from raiker.execution.commands.missing_module import missing_module_note
from raiker.execution.commands.service import CommandService, CommandServiceError
from raiker.runtime.executors.base import ExecutionResult

if TYPE_CHECKING:
    from raiker.runtime.authority.models import Principal
    from raiker.runtime.authority.router import GovernedAction


def _with_module_note(summary: str, result: Mapping[str, Any]) -> str:
    """A failed run's summary, plus why when it could not import a module the owner has (BD-5)."""
    if result.get("returncode") == 0:
        return summary
    output = f"{result.get('stderr') or ''}\n{result.get('stdout') or ''}"
    note = missing_module_note(output)
    return f"{summary} {note}" if note else summary


UNREACHABLE = "native_sandbox_executable_unreachable"


def _command_owner(service: CommandService, action: GovernedAction, principal: Principal) -> str:
    """Keep the actor distinct from the owner of the session and its task copy."""
    identity = service.sqlite.get_turn_machine_identity(principal.principal_id)
    if (
        identity is not None and identity["is_active"]
        and identity["session_id"] == action.session_id
        and identity["turn_id"] == action.turn_id
    ):
        return str(identity["owner_principal_id"])
    return principal.principal_id

#: Programs a model commonly names, and the one a typical install has instead.
_USUAL_ALTERNATIVES: dict[str, tuple[str, ...]] = {
    "python": ("python3",),
    "pip": ("pip3", "python3 -m pip"),
    "py": ("python3", "python"),
    "pytest": ("python3 -m pytest", "python3 -m unittest"),
    "node": ("nodejs",),
}


def missing_program_hint(program: str) -> str:
    """Say which program is not installed, and which installed one to use instead.

    Found in regular use (2026-11-16): a model ran `python …` on Ubuntu, which
    ships only `python3`, received only `native_sandbox_executable_unreachable`,
    and told the owner the sandbox could not run tests. The sandbox was fine.
    """
    import shutil

    name = Path(program).name
    found = [
        alternative for alternative in _USUAL_ALTERNATIVES.get(name, ())
        if shutil.which(alternative.split()[0]) is not None
    ]
    if found:
        return (
            f"The program `{name}` is not installed on this computer, so the command did not run. "
            f"`{found[0]}` is installed: run the command again with it."
        )
    return f"The program `{name}` is not installed on this computer, so the command did not run."


def git_in_a_command_hint(stderr: str) -> str | None:
    """Why Git found no repository, and what to use instead.

    A command runs on the session's copy of the files, which leaves out the Git
    history. Told only "not a git repository", a model asked to merge tried the
    same thing for four minutes (2026-12-31).
    """
    if "not a git repository" not in stderr:
        return None
    return (
        "Commands run where there is no Git history, so `git` cannot work in a command. Use the Git "
        "tools: git_status, git_diff, git_log, git_branch, git_commit and git_push. None of them merges: "
        "if the owner asked for a merge, stop and tell them it is theirs to do."
    )


class ShellExecutor:
    capability = "shell_execution"

    def __init__(
        self,
        workspace_root: str | Path,
        *,
        command_service: CommandService | None = None,
        host_network_code: bool = False,
    ) -> None:
        self._workspace_root = Path(workspace_root).resolve()
        self._commands = command_service or CommandService.for_workspace(self._workspace_root)
        # BUG-308 — true only for the instance `HostNetworkCodeExecutor` holds,
        # which the router reaches after `host_network_code_execution`'s own
        # switch and decision mode. Anything else that runs code is placed in
        # the sandbox or refused by the command service.
        self._host_network_code = host_network_code
        if host_network_code:
            self.capability = HOST_NETWORK_CODE_CAPABILITY

    def execute(self, action: GovernedAction, principal: Principal) -> ExecutionResult:
        source = action.arguments.get("command")
        if not isinstance(source, str) or not source.strip():
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="missing_argument:command",
                summary="Shell execution denied: no command provided.",
            )
        from raiker.runtime.command_policy import (
            CommandRejected,
            _assert_contained,
            apply_pipe_filter,
            split_compound,
            split_output_redirect,
        )

        redirect = split_output_redirect(source)
        if redirect is not None:
            try:
                _assert_contained(redirect.path, self._workspace_root, "command_redirect_path_denied")
            except CommandRejected as exc:
                return ExecutionResult(
                    ok=False, capability=self.capability, action_id=action.action_id,
                    reason_code=exc.reason_code,
                    summary="Shell execution denied: output can only be saved to a file inside the "
                    "workspace, and never under .git or .raiker.",
                )
            source = redirect.command
        try:
            parts = split_compound(source)
        except CommandRejected as exc:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code=exc.reason_code,
                summary=f"Shell execution denied: {exc.reason_code.replace('_', ' ')}.",
            )
        timeout = float(action.arguments.get("timeout", 30))
        max_output = int(action.arguments.get("max_output_bytes", 100_000))
        if not action.authority_kind or not action.authority_id:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="command_authority_missing",
                summary="Shell execution denied: no approval or grant authority was bound.",
            )
        cwd = "."
        if parts[0].argv[0] == "cd":
            target = (self._workspace_root / parts[0].argv[1]).resolve()
            if not target.is_relative_to(self._workspace_root) or not target.is_dir():
                return ExecutionResult(
                    ok=False, capability=self.capability, action_id=action.action_id,
                    reason_code="command_cd_denied",
                    summary="Shell execution denied: `cd` must name a folder inside the workspace.",
                )
            cwd = str(target.relative_to(self._workspace_root)) or "."
            parts = parts[1:]
            if not parts:
                return ExecutionResult(
                    ok=True, capability=self.capability, action_id=action.action_id,
                    reason_code=None, summary="Shell command exit 0 (0b out, 0b err).",
                    artifacts={"returncode": 0, "stdout": "", "stderr": "", "stdout_bytes": 0,
                               "stderr_bytes": 0, "run_id": None, "receipt_digest": None,
                               "truncated": False},
                )
        # Group the parts into runs: a run is one real command followed by any
        # number of `| filter` parts, joined to the next run by `&&`, `||` or `;`.
        runs: list[tuple[str | None, list[str], list[tuple[str, ...]]]] = []
        for part in parts:
            if part.operator == "|" and runs:
                runs[-1][2].append(part.argv)
            else:
                runs.append((part.operator, list(part.argv), []))
        stdout_all: list[str] = []
        stderr_all: list[str] = []
        run_ids: list[str] = []
        digests: list[str] = []
        truncated = False
        returncode = 0
        last: dict[str, Any] | None = None
        for index, (operator, command, filters) in enumerate(runs):
            if index and operator == "&&" and returncode != 0:
                continue
            if index and operator == "||" and returncode == 0:
                continue
            try:
                result = self._commands.run_foreground(
                    owner_principal_id=_command_owner(self._commands, action, principal),
                    acting_principal_id=principal.principal_id,
                    session_id=action.origin_session_id or action.session_id,
                    turn_id=action.turn_id or "turn_unavailable",
                    action_id=action.action_id,
                    authority_kind=action.authority_kind,
                    authority_id=action.authority_id,
                    command=shlex.join(command),
                    argv=command,
                    cwd=cwd,
                    timeout_seconds=timeout,
                    max_output_bytes=max_output,
                    host_network_code=self._host_network_code,
                )
            except CommandServiceError as exc:
                hint = missing_program_hint(command[0]) if exc.reason_code == UNREACHABLE else None
                return ExecutionResult(
                    ok=False, capability=self.capability, action_id=action.action_id,
                    reason_code=exc.reason_code,
                    summary=hint or (
                        "Shell execution blocked by governed command lifecycle."
                        if len(runs) == 1
                        else f"Shell execution blocked at `{shlex.join(command)[:80]}` by governed command lifecycle."
                    ),
                    artifacts={"hint": hint, "stdout": "".join(stdout_all)} if hint else {"stdout": "".join(stdout_all)},
                )
            last = result
            returncode = int(result["returncode"] or 0) if result["returncode"] is not None else 1
            out = str(result["stdout"])
            try:
                for argv in filters:
                    out = apply_pipe_filter(argv, out)
            except CommandRejected as exc:
                return ExecutionResult(
                    ok=False, capability=self.capability, action_id=action.action_id,
                    reason_code=exc.reason_code,
                    summary=f"Shell execution denied: {exc.reason_code.replace('_', ' ')}.",
                )
            # As with `set -o pipefail`: a failing command is not hidden by the
            # filter after it, so `npm test | tail` still reports the failure.
            if filters and returncode == 0 and filters[-1][0] == "grep" and not out:
                returncode = 1
            stdout_all.append(out)
            stderr_all.append(str(result["stderr"]))
            run_ids.append(str(result["run_id"]))
            if result.get("receipt_digest"):
                digests.append(str(result["receipt_digest"]))
            truncated = truncated or bool(result["truncated"])
        assert last is not None
        stdout = "".join(stdout_all)
        stderr = "".join(stderr_all)
        git_hint = git_in_a_command_hint(stderr) if returncode else None
        saved_to: str | None = None
        if redirect is not None:
            denied = self._save_output(redirect.path, stdout, append=redirect.append, cwd=cwd)
            if denied is not None:
                return ExecutionResult(
                    ok=False, capability=self.capability, action_id=action.action_id,
                    reason_code=denied,
                    summary="Shell command ran, but its output was not saved: the file must be "
                    "inside the workspace, not a folder, and not under .git or .raiker.",
                    artifacts={"stdout": stdout, "stderr": stderr, "returncode": returncode},
                )
            saved_to = redirect.path
            stdout = ""
        return ExecutionResult(
            ok=returncode == 0,
            capability=self.capability,
            action_id=action.action_id,
            reason_code=None if returncode == 0 else f"exit_code:{returncode}",
            summary=_with_module_note(
                f"Shell command exit {returncode} ({len(stdout.encode())}b out, {len(stderr.encode())}b err).",
                last,
            ),
            artifacts={
                "returncode": returncode,
                "stdout_bytes": len(stdout.encode()),
                "stderr_bytes": len(stderr.encode()),
                "stdout": stdout,
                "stderr": stderr,
                "run_id": run_ids[-1] if len(run_ids) == 1 else ",".join(run_ids),
                "receipt_digest": digests[-1] if len(digests) == 1 else (",".join(digests) or None),
                "truncated": truncated,
                **({"hint": git_hint} if git_hint else {}),
                **({"saved_to": saved_to} if saved_to else {}),
            },
        )

    def _save_output(self, path: str, text: str, *, append: bool, cwd: str) -> str | None:
        """Write a command's output to *path*, as `>` / `>>` would. A reason on refusal."""
        from raiker.runtime.command_policy import CommandRejected, _assert_contained

        relative = str(Path(cwd) / path) if cwd != "." else path
        try:
            _assert_contained(relative, self._workspace_root, "command_redirect_path_denied")
        except CommandRejected as exc:
            return exc.reason_code
        target = self._workspace_root / relative
        if target.is_symlink() or target.is_dir() or not target.parent.is_dir():
            return "command_redirect_path_denied"
        with target.open("a" if append else "w", encoding="utf-8") as handle:
            handle.write(text)
        return None


class ProcessExecutor:
    capability = "process_execution"

    def __init__(
        self,
        workspace_root: str | Path,
        *,
        command_service: CommandService | None = None,
        host_network_code: bool = False,
    ) -> None:
        self._workspace_root = Path(workspace_root).resolve()
        self._commands = command_service or CommandService.for_workspace(self._workspace_root)
        self._host_network_code = host_network_code
        if host_network_code:
            self.capability = HOST_NETWORK_CODE_CAPABILITY

    def execute(self, action: GovernedAction, principal: Principal) -> ExecutionResult:
        executable = str(action.arguments.get("executable", "")).strip()
        args: list[str] = list(action.arguments.get("args", []))
        if not executable:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="missing_argument:executable",
                summary="Process execution denied: no executable provided.",
            )
        timeout = float(action.arguments.get("timeout", 60))
        max_output = int(action.arguments.get("max_output_bytes", 200_000))
        command = [executable, *args]
        if not action.authority_kind or not action.authority_id:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="command_authority_missing",
                summary="Process execution denied: no approval or grant authority was bound.",
            )
        try:
            result = self._commands.run_foreground(
                owner_principal_id=_command_owner(self._commands, action, principal),
                acting_principal_id=principal.principal_id,
                session_id=action.origin_session_id or action.session_id,
                turn_id=action.turn_id or "turn_unavailable",
                action_id=action.action_id,
                authority_kind=action.authority_kind,
                authority_id=action.authority_id,
                command=" ".join(command),
                argv=command,
                timeout_seconds=timeout,
                max_output_bytes=max_output,
                host_network_code=self._host_network_code,
            )
        except CommandServiceError as exc:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code=exc.reason_code,
                summary="Process execution blocked by governed command lifecycle.",
            )
        return ExecutionResult(
            ok=result["returncode"] == 0,
            capability=self.capability,
            action_id=action.action_id,
            reason_code=None if result["returncode"] == 0 else f"exit_code:{result['returncode']}",
            summary=_with_module_note(
                f"Process exit {result['returncode']} ({result['stdout_bytes']}b out, {result['stderr_bytes']}b err).",
                result,
            ),
            artifacts={
                "returncode": result["returncode"],
                "stdout_bytes": result["stdout_bytes"],
                "stderr_bytes": result["stderr_bytes"],
                "stdout": result["stdout"],
                "stderr": result["stderr"],
                "run_id": result["run_id"],
                "receipt_digest": result["receipt_digest"],
                "truncated": result["truncated"],
            },
        )


class HostNetworkCodeExecutor:
    """Code that runs with this machine's network, once the owner has said so (BUG-308).

    The router reclassifies a ``shell`` or ``process`` action whose program runs
    code — ``python``, ``node``, ``npm``, ``npx`` — to
    ``host_network_code_execution`` when it would run on the host: there is no
    sandbox here, the owner chose the host, or the run is one the sandbox cannot
    host. That capability's switch and decision mode have been applied by the
    time this runs; it hands the action to the ordinary shell or process
    executor, marked as authorised to run with the host's network.
    """

    capability = HOST_NETWORK_CODE_CAPABILITY

    def __init__(
        self,
        workspace_root: str | Path,
        *,
        command_service: CommandService | None = None,
    ) -> None:
        self._shell = ShellExecutor(
            workspace_root, command_service=command_service, host_network_code=True
        )
        self._process = ProcessExecutor(
            workspace_root, command_service=command_service, host_network_code=True
        )

    def execute(self, action: GovernedAction, principal: Principal) -> ExecutionResult:
        if action.tool_or_service_name in {"process", "process_execution"}:
            return self._process.execute(action, principal)
        return self._shell.execute(action, principal)
