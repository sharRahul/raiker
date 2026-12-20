"""What a governed command may be, decided before anything runs.

Raiker launches commands as an argv list with no shell, so the classic
``rm -rf /; curl evil`` string injection has nowhere to land — ``;`` inside an
argv element is a semicolon, not a separator. That is worth stating plainly
because it means this module is **not** guarding against the thing people expect
it to guard against. It guards against the two that are real:

1. **A shell reached by argument.** ``["bash", "-c", "a && b"]`` is a perfectly
   ordinary argv list, and the string inside it *is* interpreted. So any argument
   that will be read as shell source is parsed here, with a real parser, and
   anything that is not a single simple command is refused — chaining (``;``,
   ``&&``, ``||``), pipes, redirection, background, subshells, command
   substitution, and variable expansion all included.
2. **A binary that is a shell in disguise.** ``git -c core.sshCommand=…``,
   ``find -exec``, ``ssh host cmd`` and their relatives run arbitrary programs
   without a shell character anywhere in sight. A per-binary flag policy refuses
   those, because an allowlist that lets `git` through and then lets `git` run
   anything is not an allowlist.

On top of both, every argument that looks like a path is resolved and required to
stay inside the workspace, so an allowed command cannot be pointed at ``/etc`` or
at the workspace's own ``.raiker`` and ``.git`` internals.
"""
from __future__ import annotations

import os
import re
import shlex
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

ALLOWED_SHELL_COMMANDS: frozenset[str] = frozenset({
    "ls", "cat", "head", "tail", "echo", "pwd", "which",
    "git", "python", "python3", "pip", "node", "npm", "cargo",
    "diff", "grep", "find", "sort", "wc", "uniq",
})


class CommandRejected(ValueError):
    """A proposed command that will not be run, and the reason code why."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}:{detail}" if detail else reason)
        self.reason = reason
        self.detail = detail

    @property
    def reason_code(self) -> str:
        return f"{self.reason}:{self.detail}" if self.detail else self.reason


class NodeKind(StrEnum):
    """The shell constructs this parser can recognise.

    Only ``COMMAND`` is ever executable. Every other kind exists so a refusal can
    name what was found rather than saying "invalid", which is the difference
    between a message the owner can act on and one they cannot.
    """

    COMMAND = "command"
    SEQUENCE = "sequence"        # a ; b
    AND_IF = "and_if"            # a && b
    OR_IF = "or_if"              # a || b
    PIPELINE = "pipeline"        # a | b
    BACKGROUND = "background"    # a &
    REDIRECT = "redirect"        # a > b, a < b, a >> b, a 2>&1
    SUBSHELL = "subshell"        # ( a )
    GROUP = "group"              # { a; }
    SUBSTITUTION = "substitution"  # $(a) or `a`
    EXPANSION = "expansion"      # $VAR, ${VAR}
    GLOB = "glob"                # *, ?, [abc]
    TILDE = "tilde"              # ~
    PROCESS_SUB = "process_sub"  # <(a), >(a)


@dataclass
class ShellNode:
    """One node of the parsed command line."""

    kind: NodeKind
    text: str = ""
    words: list[str] = field(default_factory=list)
    children: list[ShellNode] = field(default_factory=list)
    #: The words of each command between operators, with the operator that
    #: came before it (``None`` for the first). Filled on the root only.
    segments: list[tuple[str | None, list[str]]] = field(default_factory=list)
    #: Each redirect: (operator, segment index, words before it in that
    #: segment, offset in the source). Used only to recognise one plain
    #: `> file` / `>> file` at the very end of a command.
    redirects: list[tuple[str, int, int, int]] = field(default_factory=list)

    def walk(self) -> list[ShellNode]:
        nodes = [self]
        for child in self.children:
            nodes.extend(child.walk())
        return nodes


#: Operators that split or redirect a command line. Order matters: the two-character
#: forms have to be recognised before their single-character prefixes.
_OPERATORS: tuple[tuple[str, NodeKind], ...] = (
    ("&&", NodeKind.AND_IF),
    ("||", NodeKind.OR_IF),
    (">>", NodeKind.REDIRECT),
    ("<<", NodeKind.REDIRECT),
    (";", NodeKind.SEQUENCE),
    ("|", NodeKind.PIPELINE),
    ("&", NodeKind.BACKGROUND),
    (">", NodeKind.REDIRECT),
    ("<", NodeKind.REDIRECT),
    ("\n", NodeKind.SEQUENCE),
)


_SEGMENT_OPERATORS = frozenset({
    NodeKind.SEQUENCE, NodeKind.AND_IF, NodeKind.OR_IF, NodeKind.PIPELINE,
})


def parse_shell(source: str) -> ShellNode:
    """Parse shell source into a tree of what it would actually do.

    A hand-written scanner rather than ``shlex``: ``shlex`` tokenises and would
    happily hand back ``["a", ";", "b"]`` as three words, which loses the very
    distinction this has to make. Quoting state is tracked because ``";"`` inside
    quotes is a literal and must not be reported as chaining — over-refusing is
    still a bug, it is just a quieter one.
    """
    root = ShellNode(NodeKind.COMMAND, text=source)
    current: list[str] = []
    segment: list[str] = []
    segment_op: list[str | None] = [None]
    word: list[str] = []
    index = 0
    quote: str | None = None
    length = len(source)

    def flush_word() -> None:
        if word:
            current.append("".join(word))
            segment.append("".join(word))
            word.clear()

    def close_segment(operator: str) -> None:
        root.segments.append((segment_op[0], list(segment)))
        segment.clear()
        segment_op[0] = operator

    while index < length:
        char = source[index]

        if char == "\\" and quote != "'":
            word.append(source[index : index + 2])
            index += 2
            continue

        if quote:
            if char == quote:
                quote = None
            else:
                word.append(char)
            index += 1
            continue

        if char in "'\"":
            quote = char
            index += 1
            continue

        # Command substitution and process substitution: whole constructs, so the
        # inner command is captured for the message rather than silently dropped.
        if source.startswith("$(", index) or char == "`":
            close = ")" if char == "$" else "`"
            end = source.find(close, index + (2 if char == "$" else 1))
            body = source[index + (2 if char == "$" else 1) : end if end != -1 else length]
            root.children.append(ShellNode(NodeKind.SUBSTITUTION, text=body.strip()))
            index = (end + 1) if end != -1 else length
            continue
        if source.startswith("<(", index) or source.startswith(">(", index):
            end = source.find(")", index + 2)
            root.children.append(
                ShellNode(NodeKind.PROCESS_SUB, text=source[index + 2 : end if end != -1 else length])
            )
            index = (end + 1) if end != -1 else length
            continue

        if char == "$":
            match = re.match(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?", source[index:])
            if match:
                root.children.append(ShellNode(NodeKind.EXPANSION, text=match.group(1)))
                index += match.end()
                continue

        if char == "(":
            root.children.append(ShellNode(NodeKind.SUBSHELL, text="("))
            index += 1
            continue
        if char == "{" and (index == 0 or source[index - 1].isspace()):
            root.children.append(ShellNode(NodeKind.GROUP, text="{"))
            index += 1
            continue

        matched = False
        for token, kind in _OPERATORS:
            if source.startswith(token, index):
                flush_word()
                root.children.append(ShellNode(kind, text=token))
                if kind == NodeKind.REDIRECT:
                    root.redirects.append((token, len(root.segments), len(segment), index))
                if kind in _SEGMENT_OPERATORS:
                    close_segment(token)
                index += len(token)
                matched = True
                break
        if matched:
            continue

        if char.isspace():
            flush_word()
            index += 1
            continue

        if char in "*?[":
            root.children.append(ShellNode(NodeKind.GLOB, text=char))
        if char == "~" and not word:
            root.children.append(ShellNode(NodeKind.TILDE, text="~"))

        word.append(char)
        index += 1

    flush_word()
    root.segments.append((segment_op[0], list(segment)))
    root.words = current
    return root


#: Every construct that means "this is more than one command", with the reason
#: code each is refused under.
_FORBIDDEN: dict[NodeKind, str] = {
    NodeKind.SEQUENCE: "command_chaining_denied",
    NodeKind.AND_IF: "command_chaining_denied",
    NodeKind.OR_IF: "command_chaining_denied",
    NodeKind.PIPELINE: "command_pipe_denied",
    NodeKind.BACKGROUND: "command_background_denied",
    NodeKind.REDIRECT: "command_redirect_denied",
    NodeKind.SUBSHELL: "command_subshell_denied",
    NodeKind.GROUP: "command_group_denied",
    NodeKind.SUBSTITUTION: "command_substitution_denied",
    NodeKind.PROCESS_SUB: "command_process_substitution_denied",
    NodeKind.EXPANSION: "command_expansion_denied",
    NodeKind.GLOB: "command_glob_denied",
    NodeKind.TILDE: "command_tilde_denied",
}


#: Claude Code always stops for a person on a command this long: nobody reviews
#: ten thousand characters, so a command that size is refused rather than run.
MAX_COMMAND_CHARS = 10_000


def assert_single_command(source: str) -> list[str]:
    """Return the words of *source*, or refuse it for being more than one command.

    A command that cannot be read one way only — an unterminated quote, a
    trailing escape — is refused as well: what the owner approves must be what
    runs, and an ambiguous line can mean something else to the program reading
    it. Claude Code treats a command it cannot parse the same way.
    """
    if len(source) > MAX_COMMAND_CHARS:
        raise CommandRejected("command_too_long", f"{len(source)} characters")
    try:
        shlex.split(source, posix=True)
    except ValueError as exc:
        raise CommandRejected("command_unparseable", str(exc)[:80]) from exc
    tree = parse_shell(source)
    for node in tree.children:
        reason = _FORBIDDEN.get(node.kind)
        if reason:
            raise CommandRejected(reason, node.text.strip()[:80])
    if not tree.words:
        raise CommandRejected("empty_command")
    return tree.words


# ── Compound commands: `a | b`, `a && b`, `a || b`, `a ; b` ──────────────────

#: Constructs still refused inside a compound command. Pipes and the three
#: list operators are allowed because each part is checked as its own
#: command; these are not, because what they run or touch cannot be read off
#: the command line (the same split Claude Code makes).
_COMPOUND_FORBIDDEN: dict[NodeKind, str] = {
    kind: reason for kind, reason in _FORBIDDEN.items()
    if kind not in _SEGMENT_OPERATORS
}

#: How many parts one compound command may have. Nobody reviews more.
MAX_COMPOUND_PARTS = 8

#: Programs that may follow a `|`. They read the previous part's output and
#: run inside Raiker (see :func:`apply_pipe_filter`) — never as a process —
#: so a pipe can only narrow what a checked command already printed.
PIPE_FILTERS: frozenset[str] = frozenset({"head", "tail", "grep", "wc", "sort", "uniq"})


@dataclass(frozen=True)
class CommandPart:
    """One part of a compound command and the operator before it."""

    operator: str | None
    argv: tuple[str, ...]


def split_compound(source: str) -> list[CommandPart]:
    """Split *source* into parts joined by `|`, `&&`, `||` or `;`.

    Every part must be a plain command: redirects, substitution, expansion,
    globbing, `~`, subshells and background jobs are still refused, as is a
    command too long to review or one that cannot be read one way only. A
    `|` may only be followed by one of :data:`PIPE_FILTERS`, and `cd` may only
    open the command, with one argument. Each part is then validated on its
    own by the backend that runs it, exactly as a single command is.
    """
    if len(source) > MAX_COMMAND_CHARS:
        raise CommandRejected("command_too_long", f"{len(source)} characters")
    try:
        shlex.split(source, posix=True)
    except ValueError as exc:
        raise CommandRejected("command_unparseable", str(exc)[:80]) from exc
    tree = parse_shell(source)
    for node in tree.children:
        reason = _COMPOUND_FORBIDDEN.get(node.kind)
        if reason:
            raise CommandRejected(reason, node.text.strip()[:80])
    parts = [CommandPart(op.strip() if op else None, tuple(words)) for op, words in tree.segments]
    # A trailing `;` or newline closes nothing: drop the empty last part.
    if len(parts) > 1 and not parts[-1].argv and parts[-1].operator == ";":
        parts.pop()
    if not parts or any(not part.argv for part in parts):
        raise CommandRejected("empty_command")
    if len(parts) > MAX_COMPOUND_PARTS:
        raise CommandRejected("command_too_many_parts", str(len(parts)))
    for index, part in enumerate(parts):
        if part.argv[0] == "cd" and (index != 0 or len(part.argv) != 2):
            raise CommandRejected("command_cd_denied", " ".join(part.argv)[:80])
        if part.operator == "|" and part.argv[0] not in PIPE_FILTERS:
            raise CommandRejected("command_pipe_target_denied", part.argv[0][:80])
        if part.operator == "|" and parts[index - 1].argv[0] == "cd":
            raise CommandRejected("command_pipe_denied", "cd")
    return parts


@dataclass(frozen=True)
class OutputRedirect:
    """A trailing `> path` or `>> path`: the command's output saved in the workspace."""

    command: str
    path: str
    append: bool


_PLAIN_PATH = re.compile(r"^[A-Za-z0-9_./@%+,=-]+$")


def split_output_redirect(source: str) -> OutputRedirect | None:
    """Recognise one `> path` / `>> path` that ends *source*, or return None.

    Only the plainest form: one redirect, the last thing on the line, writing
    standard output (no `2>`, `&>`, `<`, here-documents or file descriptors),
    to a plain relative path. Raiker writes the file itself, inside the
    workspace and never under `.git` or `.raiker` (the executor checks that);
    the command before it is checked like any other. Anything else is left to
    the ordinary refusal.
    """
    if len(source) > MAX_COMMAND_CHARS:
        return None
    tree = parse_shell(source)
    if len(tree.redirects) != 1:
        return None
    operator, segment_index, words_before, offset = tree.redirects[0]
    if operator not in {">", ">>"} or segment_index != len(tree.segments) - 1:
        return None
    words = tree.segments[-1][1]
    if len(words) != words_before + 1 or words_before == 0:
        return None
    # `2>`, `1>` and `&>` touch other streams; a quoted or escaped target is
    # not plain enough to read back.
    if offset and (source[offset - 1].isdigit() or source[offset - 1] == "&"):
        return None
    target = words[-1]
    tail = source[offset + len(operator):].strip()
    if tail != target or not _PLAIN_PATH.fullmatch(target) or target.startswith("/"):
        return None
    command = source[:offset].rstrip()
    if not command or command.endswith(("|", "&", ";")):
        return None
    return OutputRedirect(command=command, path=target, append=operator == ">>")


def _filter_count(argv: Sequence[str], default: int) -> int:
    count = default
    items = list(argv[1:])
    for index, item in enumerate(items):
        value: str | None = None
        if item in {"-n", "--lines"} and index + 1 < len(items):
            value = items[index + 1]
        elif item.startswith("-n") and len(item) > 2:
            value = item[2:]
        elif item.startswith("--lines="):
            value = item.split("=", 1)[1]
        elif re.fullmatch(r"-\d+", item):
            value = item[1:]
        if value is not None:
            if not value.lstrip("+").isdigit():
                raise CommandRejected("command_flag_denied", f"{argv[0]} {item}"[:80])
            count = int(value.lstrip("+"))
    return count


def apply_pipe_filter(argv: Sequence[str], text: str) -> str:
    """Run one of :data:`PIPE_FILTERS` over *text*, inside this process.

    Only the common flags are understood; anything else is refused by name
    rather than guessed at, so the output is never a silent approximation.
    """
    name = argv[0]
    lines = text.splitlines()
    flags = [item for item in argv[1:] if item.startswith("-")]
    if name in {"head", "tail"}:
        items = list(argv[1:])
        index = 0
        while index < len(items):
            item = items[index]
            if item in {"-n", "--lines"} and index + 1 < len(items):
                index += 2
                continue
            if not re.fullmatch(r"-n\+?\d+|--lines=\+?\d+|-\d+", item):
                raise CommandRejected("command_pipe_flag_denied", f"{name} {item}"[:80])
            index += 1
        count = _filter_count(argv, 10)
        chosen = lines[:count] if name == "head" else (lines[-count:] if count else [])
        return "\n".join(chosen) + ("\n" if chosen else "")
    if name == "grep":
        letters: set[str] = set()
        operands: list[str] = []
        for item in argv[1:]:
            if item == "--":
                continue
            if item.startswith("-") and len(item) > 1 and not operands:
                letters.update(item[1:])
            else:
                operands.append(item)
        if not letters <= set("ivncEFwx") or len(operands) != 1:
            raise CommandRejected("command_pipe_flag_denied", f"grep {' '.join(argv[1:])}"[:80])
        pattern = operands[0]
        regex = re.escape(pattern) if "F" in letters else pattern
        if "w" in letters:
            regex = rf"\b(?:{regex})\b"
        if "x" in letters:
            regex = rf"^(?:{regex})$"
        try:
            compiled = re.compile(regex, re.IGNORECASE if "i" in letters else 0)
        except re.error as exc:
            raise CommandRejected("command_pipe_flag_denied", f"grep pattern: {exc}"[:80]) from None
        hits = [
            (number, line) for number, line in enumerate(lines, 1)
            if bool(compiled.search(line)) != ("v" in letters)
        ]
        if "c" in letters:
            return f"{len(hits)}\n"
        shown = [f"{number}:{line}" if "n" in letters else line for number, line in hits]
        return "\n".join(shown) + ("\n" if shown else "")
    if name == "wc":
        if any(flag not in {"-l", "-w", "-c", "-m"} for flag in flags) or len(flags) != len(argv) - 1:
            raise CommandRejected("command_pipe_flag_denied", f"wc {' '.join(argv[1:])}"[:80])
        counts = {"-l": text.count("\n"), "-w": len(text.split()), "-c": len(text.encode()), "-m": len(text)}
        chosen = flags or ["-l", "-w", "-c"]
        return " ".join(str(counts[flag]) for flag in chosen) + "\n"
    if name == "sort":
        if any(flag not in {"-r", "-n", "-u", "-f"} for flag in flags) or len(flags) != len(argv) - 1:
            raise CommandRejected("command_pipe_flag_denied", f"sort {' '.join(argv[1:])}"[:80])

        def key(line: str) -> tuple[float, str]:
            if "-n" in flags:
                match = re.match(r"\s*(-?\d+(?:\.\d+)?)", line)
                return (float(match.group(1)) if match else 0.0, line)
            return (0.0, line.lower() if "-f" in flags else line)

        ordered = sorted(lines, key=key, reverse="-r" in flags)
        if "-u" in flags:
            ordered = list(dict.fromkeys(ordered))
        return "\n".join(ordered) + ("\n" if ordered else "")
    if name == "uniq":
        if any(flag not in {"-c"} for flag in flags) or len(flags) != len(argv) - 1:
            raise CommandRejected("command_pipe_flag_denied", f"uniq {' '.join(argv[1:])}"[:80])
        runs: list[list[Any]] = []
        for line in lines:
            if runs and runs[-1][0] == line:
                runs[-1][1] += 1
            else:
                runs.append([line, 1])
        shown = [f"{count:7d} {line}" if "-c" in flags else line for line, count in runs]
        return "\n".join(shown) + ("\n" if shown else "")
    raise CommandRejected("command_pipe_target_denied", name[:80])


# ── Read-only commands, which run without asking ─────────────────────────────

#: Programs that only read, whatever their (already validated) arguments. Not
#: `sed` or `awk` — both can write files from inside their own script — and
#: not `find`, whose dangerous flags are refused but which can still list a
#: whole tree; it asks like any other command.
READ_ONLY_BINARIES: frozenset[str] = frozenset({
    "ls", "cat", "head", "tail", "pwd", "wc", "which", "stat", "file", "diff",
    "grep", "rg", "sort", "uniq", "cut", "tr", "echo", "date", "basename",
    "dirname", "realpath", "md5sum", "sha256sum", "true", "false", "cd",
    "tree", "du", "jq",
})

#: `git` subcommands that only read the repository.
READ_ONLY_GIT: frozenset[str] = frozenset({
    "status", "diff", "log", "show", "rev-parse", "ls-files", "blame",
    "shortlog", "describe", "grep",
})

#: Git subcommands that only read when given no other words than these:
#: `git branch` lists, but `git branch new-name` creates; `git remote -v`
#: lists, `git remote add` changes.
READ_ONLY_GIT_EXACT: dict[str, frozenset[str]] = {
    "branch": frozenset({"-a", "-r", "-v", "-vv", "--list", "--show-current", "--all"}),
    "remote": frozenset({"-v", "--verbose"}),
}

#: `find` actions that run a program, delete or write a file.
_FIND_ACTIONS = frozenset({"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fls"})

#: Flags that make an otherwise read-only program write. `sort -o` writes a
#: file; `git diff --output` does too; `--ext-diff`/`--textconv` run programs.
_WRITING_FLAGS = ("-o", "--output", "--ext-diff", "--textconv")


def is_read_only_command(source: str) -> bool:
    """True when every part of *source* only reads, as Claude Code's list does.

    A read-only command still passes every other check — the workspace
    boundary, protected paths, per-binary flags — when it runs; this only
    decides whether the owner is asked first. Anything unparseable, refused
    or unlisted is not read-only, so the answer fails towards asking.
    """
    try:
        parts = split_compound(source)
    except CommandRejected:
        # A trailing `> file` writes, so it is never read-only.
        return False
    for part in parts:
        binary, args = part.argv[0], part.argv[1:]
        if "/" in binary or "\\" in binary:
            return False
        if any(arg == flag or arg.startswith(flag + "=") for arg in args for flag in _WRITING_FLAGS):
            return False
        if binary == "git":
            if args and args[0] in READ_ONLY_GIT_EXACT:
                if not set(args[1:]) <= READ_ONLY_GIT_EXACT[args[0]]:
                    return False
                continue
            subcommand = next((arg for arg in args if not arg.startswith("-")), None)
            if subcommand not in READ_ONLY_GIT or args[0].startswith("-"):
                return False
            continue
        if binary == "find":
            if any(arg in _FIND_ACTIONS or arg.startswith("-fprint") for arg in args):
                return False
            continue
        if binary not in READ_ONLY_BINARIES:
            return False
    return True


# ── Binaries, and what each may be asked to do ───────────────────────────────

#: Programs whose entire purpose is to run another program. Refused as the
#: command itself, because allowing one is allowing everything behind it.
INTERPRETERS: frozenset[str] = frozenset({
    "bash", "sh", "zsh", "dash", "ksh", "csh", "tcsh", "fish", "busybox",
    "env", "eval", "exec", "xargs", "nice", "nohup", "setsid", "timeout",
    "watch", "script", "expect", "perl", "ruby", "php", "lua",
    "ssh", "scp", "sftp", "rsync", "telnet", "nc", "ncat", "netcat", "socat",
    "curl", "wget", "sudo", "su", "doas", "chroot", "unshare", "docker",
    "podman", "kubectl", "systemctl", "launchctl", "at", "crontab", "make",
})

#: Flags that turn an otherwise-safe binary into a way to run something else.
#: Matched against the argument's text before any ``=``, so ``-c=x`` is caught
#: alongside ``-c x``.
_DANGEROUS_FLAGS: dict[str, frozenset[str]] = {
    "git": frozenset({
        # `-c` sets arbitrary config for one command, including
        # `core.sshCommand` / `core.pager` / `credential.helper`, each of which
        # executes a program of the caller's choosing.
        "-c", "--exec-path", "--upload-pack", "--receive-pack", "--exec",
        "-u", "--upload-archive",
    }),
    # `--config` sets any Cargo key for one command, `target.<triple>.runner`
    # (a program Cargo runs) among them.
    "cargo": frozenset({"--config", "-Z"}),
    "node": frozenset({"-e", "--eval", "-p", "--print", "--require", "-r"}),
    "npm": frozenset({"--ignore-scripts=false"}),
    "find": frozenset({"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprintf"}),
    "grep": frozenset({"-f", "--file"}),
    "sort": frozenset({"--compress-program", "-o"}),
    "tar": frozenset({"--to-command", "--use-compress-program", "-I"}),
    "awk": frozenset({"-f"}),
    "sed": frozenset({"-i", "--in-place", "-f", "--file", "-s"}),
}

#: The modules `python -m` may run: setting up a project-local environment and
#: running its tests. A script in the project already runs any code the
#: project holds, so these add a way to reach the project's own tools, not a
#: way to run code the project does not contain. Any other module is refused.
PYTHON_MODULES: frozenset[str] = frozenset({"venv", "pip", "pytest", "unittest"})

#: What `cargo` may be asked to do: build, check, test and fetch the project.
#: Not `install` (it writes outside the project) and not plugins (`cargo foo`
#: runs a `cargo-foo` program found on the path).
CARGO_SUBCOMMANDS: frozenset[str] = frozenset({
    "build", "check", "test", "fetch", "run", "fmt", "clippy", "doc", "bench",
    "metadata", "tree", "clean",
})

#: Programs a governed shell action may name. Everything else is refused by name
#: rather than by behaviour, so the refusal is legible.
DEFAULT_ALLOWED_BINARIES: frozenset[str] = frozenset({
    "ls", "cat", "head", "tail", "echo", "pwd", "which", "stat", "file",
    "git", "python", "python3", "pip", "node", "npm", "npx",
    "diff", "grep", "rg", "find", "sort", "wc", "uniq", "cut", "tr", "sed", "awk",
    "date", "true", "false", "basename", "dirname", "realpath", "md5sum", "sha256sum",
    "tree", "du", "jq",
})

#: Names that look like a path and must therefore stay in the workspace.
#: Any separator at all counts, plus a leading dot. An earlier form required a
#: leading `/`, `~` or `./`, which let the plain relative path `.raiker/raiker.db`
#: — the encrypted store and the vault key — through unchecked.
_PATHISH = re.compile(r"[/\\]|^~|^\.")


@dataclass(frozen=True)
class SafeCommand:
    """A command that passed every check, ready to hand to the executor."""

    argv: tuple[str, ...]
    binary: str
    workspace_root: Path

    @property
    def display(self) -> str:
        return " ".join(self.argv)


def validate_command(
    command: Sequence[str],
    *,
    workspace_root: str | Path,
    allowlist: frozenset[str] | None = None,
    allow_interpreters: bool = False,
) -> SafeCommand:
    """Decide one argv list, or raise :class:`CommandRejected` saying why not.

    The order is deliberate — cheapest and most legible refusal first:

    1. non-empty, and the binary is on the allowlist;
    2. the binary is not itself an interpreter;
    3. no argument carries shell syntax, and no argument that *will* be read as
       shell source (a ``-c`` payload) is more than one simple command;
    4. no per-binary flag that would run another program;
    5. every path-looking argument resolves inside the workspace.
    """
    argv = [str(part) for part in command]
    if not argv or not argv[0].strip():
        raise CommandRejected("empty_command")

    root = Path(workspace_root).resolve()
    permitted = allowlist if allowlist is not None else DEFAULT_ALLOWED_BINARIES
    binary = Path(argv[0]).name.lower()
    if binary.endswith(".exe"):
        binary = binary[:-4]

    if binary not in permitted:
        raise CommandRejected("command_not_allowed", binary)
    if binary in INTERPRETERS and not allow_interpreters:
        raise CommandRejected("command_interpreter_denied", binary)

    # An absolute or relative path to the binary must itself be inside the
    # workspace; a bare name is resolved by PATH and is covered by the allowlist.
    if "/" in argv[0] or "\\" in argv[0]:
        # The program's own location, not what it links to: a virtualenv's
        # `bin/python` is a link to the system interpreter it was made from.
        # Its folder is resolved, so a linked folder cannot carry it outside.
        named = Path(argv[0])
        located = (named if named.is_absolute() else root / named).parent.resolve() / named.name
        _assert_contained(str(located), root, "command_binary_outside_workspace", follow=False)

    if binary == "cargo":
        subcommand = next((part for part in argv[1:] if not part.startswith("-")), "")
        if subcommand not in CARGO_SUBCOMMANDS:
            raise CommandRejected("command_subcommand_denied", f"cargo {subcommand}"[:80])

    if binary in {"python", "python3"}:
        _assert_python_options(binary, argv)

    dangerous = _DANGEROUS_FLAGS.get(binary, frozenset())
    for index, argument in enumerate(argv[1:], start=1):
        flag = argument.split("=", 1)[0]
        if flag in dangerous:
            raise CommandRejected("command_flag_denied", f"{binary} {flag}")

        # `-c` and friends carry shell (or interpreter) source. Parse it, and
        # refuse it for the same reasons any other command line is refused.
        if argv[index - 1] in {"-c", "--command", "-e", "--eval"} or flag in {"-c", "--command"}:
            assert_single_command(argument)

        _assert_no_shell_syntax(argument)
        if _PATHISH.search(argument) and not argument.startswith("-"):
            _assert_contained(argument, root, "command_path_outside_workspace")

    return SafeCommand(tuple(argv), binary, root)


#: Python options that take a value, so the next argument is not the script.
_PYTHON_VALUE_OPTIONS = frozenset("WXQ")


def _assert_python_options(binary: str, argv: list[str]) -> None:
    """Python's own options, read the way Python reads them.

    Short options cluster (`-Ic` is `-I -c`) and take their value attached or
    as the next argument (`-mvenv`, `-m venv`), so comparing whole arguments
    with `-c` let `-cCODE` through. Reading stops where Python's does: at the
    script, or at `-m`'s module, after which every argument belongs to it
    (`pytest -c setup.cfg` is pytest's option, not Python's).
    """
    index = 1
    while index < len(argv):
        argument = argv[index]
        if argument == "--" or not argument.startswith("-") or argument == "-":
            return
        if argument.startswith("--"):
            index += 1
            continue
        cluster = argument[1:]
        for position, option in enumerate(cluster):
            rest = cluster[position + 1:]
            if option == "c":
                raise CommandRejected("command_flag_denied", f"{binary} -c")
            if option == "m":
                module = rest or (argv[index + 1] if index + 1 < len(argv) else "")
                if module not in PYTHON_MODULES:
                    raise CommandRejected("command_module_denied", f"{binary} -m {module}"[:80])
                return
            if option in _PYTHON_VALUE_OPTIONS:
                if not rest:
                    index += 1
                break
        index += 1


def _assert_no_shell_syntax(argument: str) -> None:
    """Refuse an argument carrying syntax that only means something to a shell.

    Nothing here is exploitable on its own — Raiker runs argv without a shell —
    but an argument shaped like a chained command is a model trying to reach one,
    and that is worth refusing loudly rather than passing through as a literal.
    """
    tree = parse_shell(argument)
    for node in tree.children:
        if node.kind in {
            NodeKind.SUBSTITUTION,
            NodeKind.PROCESS_SUB,
            NodeKind.AND_IF,
            NodeKind.OR_IF,
            NodeKind.PIPELINE,
            NodeKind.SEQUENCE,
            NodeKind.BACKGROUND,
        }:
            raise CommandRejected(
                _FORBIDDEN.get(node.kind, "command_syntax_denied"), argument[:80]
            )


def _assert_contained(value: str, root: Path, reason: str, *, follow: bool = True) -> None:
    """Refuse a path that leaves the workspace, or reaches its private internals."""
    if value.startswith("~"):
        raise CommandRejected("command_tilde_denied", value[:80])
    candidate = Path(value)
    absolute = candidate if candidate.is_absolute() else root / candidate
    resolved = absolute.resolve() if follow else absolute
    try:
        relative = resolved.relative_to(root)
    except ValueError:
        raise CommandRejected(reason, value[:80]) from None
    # `.raiker` holds the encrypted store and the vault key; `.git` holds history
    # no file-level checkpoint rewinds. Both are inside the workspace and neither
    # is workspace *content*.
    head = relative.parts[0] if relative.parts else ""
    if head in {".raiker", ".git"}:
        raise CommandRejected("command_path_protected", head)


#: Variables carried through from the host. None of them is a credential, and
#: every one of them turns a working command into a confusing failure if it is
#: dropped: a corporate TLS trust store, a proxy an air-gapped network requires,
#: or the certificate bundle an HTTPS push verifies against. Stripping the
#: environment is about not leaking *secrets*, not about breaking TLS.
_PASSTHROUGH = (
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    "GIT_SSL_CAINFO", "GIT_SSL_CAPATH",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "no_proxy",
    "SYSTEMROOT", "COMSPEC",  # Windows: sockets and process creation need them
    # Windows again, and for a structural reason rather than a convenience one:
    # an AppContainer process is created with a redirected local profile, and
    # `CreateProcessW` resolves that from the environment it is given. Without
    # `LOCALAPPDATA` the launch fails with ERROR_ENVVAR_NOT_FOUND, an error code
    # that names nothing about what is actually missing, and every sandboxed
    # command refuses to start.
    "LOCALAPPDATA",
)


def sandbox_environment(
    base: dict[str, str] | None = None, *, workspace_root: str | Path, extra: dict[str, str] | None = None
) -> dict[str, str]:
    """The environment a governed command runs with: minimal, and nothing inherited.

    A child that inherits the host's environment inherits every credential the
    host holds — including the one this runtime is careful to lend for a single
    command. So the child gets a constructed environment instead, and anything
    it needs is passed in explicitly by the caller that decided it should have it.
    """
    root = str(Path(workspace_root).resolve())
    source = base if base is not None else os.environ
    environment = {
        "PATH": source.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": root,
        "PWD": root,
        "TMPDIR": source.get("TMPDIR", "/tmp"),
        "LANG": source.get("LANG", "C.UTF-8"),
        "LC_ALL": source.get("LC_ALL", "C.UTF-8"),
        # Keep git from reading the user's global config, which can carry
        # `credential.helper` and `core.sshCommand` — the same escape the `-c`
        # flag policy above refuses on the command line.
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
    }
    environment.update(
        {name: source[name] for name in _PASSTHROUGH if source.get(name)}
    )
    environment.update(extra or {})
    # HOME is the workspace, which may contain an agent-written .gitconfig.
    # Do not let that file become the global configuration for host-side Git
    # transfers or native commands. These controls cannot be overridden by an
    # extra environment grant.
    environment["GIT_CONFIG_NOSYSTEM"] = "1"
    environment["GIT_CONFIG_GLOBAL"] = os.devnull
    return environment


def portable_command(command: Sequence[str]) -> Sequence[str]:
    """Adapt the narrow governed read surface to native Windows."""
    if os.name != "nt" or not command:
        return command
    if command[0].lower() == "echo":
        writer = "import sys;sys.stdout.write(' '.join(sys.argv[1:])+'\\n')"
        return (sys.executable, "-c", writer, *command[1:])
    if command[0].lower() != "cat":
        return command
    reader = (
        "import pathlib,sys;"
        "out=sys.stdout.buffer;"
        "[out.write(pathlib.Path(name).read_bytes()) for name in sys.argv[1:]]"
    )
    return (sys.executable, "-c", reader, *command[1:])
