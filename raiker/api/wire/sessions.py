# SPDX-License-Identifier: Apache-2.0
"""Conversations: their organisation, transcript, sources, plan, grants and branches."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, NotRequired

from typing_extensions import TypedDict

from raiker.contracts.views import View
from raiker.control.views.sessions import SessionView, TurnView


class TurnReceiptLine(TypedDict):
    """QUI-F16 — one thing a turn changed or sent, with when it was approved."""

    label: str
    #: When the owner approved it, or ``None`` when it needed no approval.
    approved_at: str | None


class TurnReceiptFallback(TypedDict):
    """MD-5 — the candidate a fallback replaced, and the reason code it gave."""

    after_provider: str
    reason: str


class TurnReceiptStage(TypedDict):
    """How long one part of a turn took."""

    stage: Literal["model_load", "prompt", "waiting", "file_read", "tools", "writing"]
    ms: int
    #: True when the model's own server timed it; false when Raiker measured it.
    reported: bool


class TurnReceiptFailedRead(TypedDict):
    """A file read that did not happen, and how often the turn tried it."""

    path: str
    reason: str
    times: int
    #: Files of the same name in the turn's repository, once a read has failed twice.
    suggestions: list[str]


class TurnReceiptToolset(TypedDict):
    """The named toolset a turn was limited to."""

    name: str
    #: ``missing`` or ``damaged`` when it could not be read and the turn had no optional tools.
    problem: str | None


class TurnReceipt(TypedDict):
    """QUI-F16 — what one turn used, read, changed and sent, from its own records."""

    turn_id: str
    #: The model that answered last, as the provider names it.
    model: str | None
    provider: str | None
    #: True when that provider runs on this computer.
    local: bool
    #: Set when a fallback answered: whom it replaced and why.
    fallback: TurnReceiptFallback | None
    #: Approximate cost in US dollars; ``None`` when no price is known or it is free.
    cost_usd: float | None
    #: ``priced``, ``free`` (a local model), or ``unknown`` (billable, no rate).
    cost_basis: Literal["priced", "free", "unknown"]
    #: Successful reads, by what was read: ``{"file": 2, "web page": 1}``.
    reads: dict[str, int]
    changes: list[TurnReceiptLine]
    #: Where anything beyond the model request went: service names, deduplicated.
    left_computer: list[str]
    #: Tokens the model wrote across the turn, as its provider counted them.
    output_tokens: int
    #: Streamed output tokens per second, first token to finish; ``None`` when
    #: no request was streamed and timed (or too briefly to say).
    tokens_per_second: float | None
    #: Milliseconds of model requests and tools, without time spent waiting for a
    #: decision; ``None`` when no request was timed.
    duration_ms: int | None
    #: Elapsed time by stage, in order; a stage nothing timed is left out.
    stages: list[TurnReceiptStage]
    #: The files actually opened, by the path Raiker resolved.
    files: list[str]
    failed_reads: list[TurnReceiptFailedRead]
    #: Null when the turn had no toolset.
    toolset: TurnReceiptToolset | None


class TaskReceipt(TypedDict):
    """QUI-F16 for a task — its own conversation's turn receipts, summed."""

    task_id: str
    #: How many finished turns the receipt adds up.
    turns: int
    #: Every model that answered, in the order they first did.
    models: list[str]
    #: True when every turn ran on this computer.
    local: bool
    #: Summed cost of the priced turns; ``None`` when none was priced.
    cost_usd: float | None
    #: ``unknown`` as soon as one billable turn had no known rate.
    cost_basis: Literal["priced", "free", "unknown"]
    reads: dict[str, int]
    changes: list[TurnReceiptLine]
    left_computer: list[str]
    #: Working time summed across the timed turns; ``None`` when none was timed.
    duration_ms: int | None
    #: Output tokens per second across every timed request in those turns.
    tokens_per_second: float | None


class BuildCheckRow(TypedDict):
    """BR-D01 — one declared check, and what the turn's command record says of it."""

    command: str
    result: Literal[
        "passed", "failed", "not_run", "ran_before_change", "waiting", "unknown", "wrong_directory"
    ]
    exit_code: int | None
    run_id: str | None
    #: The workspace-relative folder the counted run executed in, if any.
    cwd: str | None


class BuildReadBackRow(TypedDict):
    """BR-D01 — one file the turn wrote, read back from disk after the turn."""

    path: str
    state: Literal["matches", "present", "changed_since", "missing", "unreadable"]


class BuildTurnTargetSummary(TypedDict):
    """BR-D02 — where a turn ran: the target it started on."""

    repo_kind: str
    label: str
    folder: str
    branch: str
    head: str
    fingerprint: str


class BuildTurnReviewSummary(TypedDict):
    """BR-D04 — the stored review of the patch in the turn's repository now."""

    fingerprint: str
    high: int
    findings: int


class BuildTurnOutcome(TypedDict):
    """BR-D01 — the strongest claim a turn's own records support about its change."""

    turn_id: str
    project_id: str | None
    outcome: Literal[
        "no_change",
        "completed_verified",
        "completed_unverified",
        "partially_completed",
        "failed",
        "blocked",
        "stopped",
        "outcome_unknown",
    ]
    writes: int
    #: Proposed writes in this turn that failed or were refused.
    unapplied_writes: int
    #: Proposed writes still waiting for the owner's approval.
    pending_writes: int
    checks: list[BuildCheckRow]
    reason: str
    readback: list[BuildReadBackRow]
    #: Target fields that changed since the turn started; empty when none did.
    target_drift: list[str]
    target: BuildTurnTargetSummary | None
    review: BuildTurnReviewSummary | None


class ParkedApproval(TypedDict):
    """An unresolved approval a parked turn is waiting on (BUG-34) — metadata only."""

    approval_id: str
    turn_id: str
    tool_name: str
    created_at: str


@dataclass(frozen=True)
class SessionDetail(View):
    """One conversation's transcript, with the approvals its parked turns wait on."""

    session: SessionView
    turns: tuple[TurnView, ...]
    parked_approvals: list[ParkedApproval] = field(default_factory=list)
    #: Older turns exist before ``turns[0]``; ask again with ``before`` set to its id.
    earlier_turns: bool = False
    #: Every turn in the conversation, not just this page.
    turn_count: int = 0


class ElicitationOption(TypedDict):
    value: Any
    label: str


class ElicitationField(TypedDict):
    name: str
    kind: str
    label: str
    description: str
    required: bool
    default: Any
    options: list[ElicitationOption]
    format: str | None
    minimum: float | None
    maximum: float | None
    min_length: int | None
    max_length: int | None


class ElicitationQuestion(TypedDict):
    question_id: str
    session_id: str
    server: str
    message: str
    fields: list[ElicitationField]
    #: ``form`` asks for fields; ``url`` asks the owner to open ``url``.
    mode: str
    url: str | None
    expires_in_s: int


class ElicitationList(TypedDict):
    """Questions a connected server waits on the owner to answer (MCP elicitation)."""

    questions: list[ElicitationQuestion]


class QueuedSteer(TypedDict):
    steer_id: str
    text: str


class QueuedSteers(TypedDict):
    """Follow-ups the owner queued for the running turn that it has not read yet, oldest first."""

    queued: list[str]
    revision_id: NotRequired[str]
    items: NotRequired[list[QueuedSteer]]


class ElicitationAnswered(TypedDict):
    question_id: str
    action: str


class SessionPinned(TypedDict):
    ok: bool
    session_id: str
    pinned: bool


class SessionIncognitoSet(TypedDict):
    ok: bool
    session_id: str
    incognito: bool


class SessionProfileSet(TypedDict):
    ok: bool
    session_id: str
    profile: str


class SessionRenamed(TypedDict):
    ok: bool
    session_id: str
    title: str


class SessionArchived(TypedDict):
    ok: bool
    session_id: str
    archived: bool


class SessionDeleted(TypedDict):
    ok: bool
    session_id: str


class SessionsDeleted(TypedDict):
    ok: bool
    session_ids: list[str]


class SessionProjectSet(TypedDict):
    ok: bool
    session_id: str
    project_id: str | None


class SessionTagsSet(TypedDict):
    ok: bool
    session_id: str
    tags: list[str]


class CommandGrant(TypedDict):
    """Owner-defined, expiry-bound command prefixes for one conversation."""

    session_id: str
    commands: list[list[str]]
    expires_at: str
    revocable: bool


class CommandGrantRevoked(TypedDict):
    session_id: str
    revoked: bool


class WorkInFlight(TypedDict):
    """What the stop switch would reach. ``commands`` is null when it could not be read."""

    tasks: int
    turns: int
    commands: int | None
    turn_sessions: list[str]


class ConversationBranchOrigin(TypedDict):
    """Where a branched conversation came from; the source is null for a root one."""

    session_id: str
    source_session_id: str | None
    source_title: str | None
    forked_from_checkpoint_id: str | None
    summary: str
    created_at: str


class ConversationCompaction(TypedDict):
    """A compaction, or why there was nothing to compact (``compacted: false``)."""

    session_id: str
    compacted: bool
    reason_code: NotRequired[str]
    through_turn_id: NotRequired[str | None]
    source_turn_count: NotRequired[int]
    estimated_summary_tokens: NotRequired[int]
    provider: NotRequired[str]
    model: NotRequired[str]
    created_at: NotRequired[str]


class RestoreRequested(TypedDict):
    """The approval a checkpoint restore raised (BUG-230); nothing has been restored."""

    status: Literal["approval_required"]
    approval_id: str
    action_id: str
    checkpoint_id: str
    critical: bool
    executes_action: bool
    restore_content_count: int
    delete_count: int
    skip_count: int



class SessionAttachment(TypedDict):
    """One file a conversation carries — metadata only, so a reload can redraw its chip."""

    attachment_id: str
    turn_id: str
    kind: str
    filename: str
    media_type: str
    byte_size: int
    previewable: bool
    source: Literal["uploaded", "generated"]
    created_at: str


class SessionAttachments(TypedDict):
    session_id: str
    files: list[SessionAttachment]


class SourceAnchorView(TypedDict):
    """One exchange a cited search returned."""

    session_id: str
    turn_id: str
    title: str
    created_at: str
    origin: str


class SourceExcerptView(TypedDict):
    """One resolved source passage, or the stated reason there is not one."""

    status: Literal[
        "resolved",
        "no_provenance",
        "source_deleted",
        "source_changed",
        "unsupported_source",
        "not_authorized",
    ]
    kind: str
    title: str
    excerpt: str
    highlight_start: int
    highlight_length: int
    session_id: str
    turn_id: str
    attachment_id: str
    truncated: bool
    resolution_method: Literal[
        "stored_coordinates",
        "matching_text",
        "answer_quote",
        "recorded_passage",
        "whole_source",
        "",
    ]
    anchors: NotRequired[list[SourceAnchorView]]


class AttachmentProvenance(SourceExcerptView):
    """Which exchange produced a generated file, and the passage that asked for it (BUG-27)."""

    ok: bool
    filename: str


class TurnSourceView(TypedDict):
    """What one turn read: a label and a locator, never the passage itself (C6)."""

    source_id: str
    ordinal: int
    kind: str
    title: str
    locator: str
    tool_name: str
    detail: str
    attachment_id: str
    turn_id: str
    openable: bool


class TurnSources(TypedDict):
    session_id: str
    sources: list[TurnSourceView]


class TurnSourceExcerpt(TypedDict):
    """One cited source, opened at the passage the turn used (C4)."""

    source_id: str
    ordinal: int
    kind: str
    title: str
    locator: str
    tool_name: str
    detail: str
    attachment_id: str
    turn_id: str
    openable: bool
    ok: bool
    status: Literal[
        "resolved",
        "no_provenance",
        "source_deleted",
        "source_changed",
        "unsupported_source",
        "not_authorized",
    ]
    excerpt: str
    highlight_start: int
    highlight_length: int
    session_id: str
    truncated: bool
    resolution_method: Literal[
        "stored_coordinates",
        "matching_text",
        "answer_quote",
        "recorded_passage",
        "whole_source",
        "",
    ]
    anchors: NotRequired[list[SourceAnchorView]]


class RecalledMemory(TypedDict):
    """An approved memory a turn of this conversation was given, as Raiker knows it now."""

    memory_id: str
    turn_id: str
    text: str
    scope: str
    pinned: bool
    #: Why it reached the turn: "brief", "search", "inherited", or "" for a
    #: turn recorded before reasons were kept.
    reason: str
    #: How the memory came to be (owner words, a lesson, an import, ...).
    source: str
    revision: str
    #: Corrected since this turn was given it.
    changed_since_turn: bool
    expires_at: str | None


class TurnMemoryDisclosure(TypedDict):
    """MEM-MODE-02 — which recall mode a turn ran under and what answered.

    ``recall_mode`` is the owner's setting; ``effective_mode`` is what ran,
    which Incognito turns to ``off``. Labels and counts only.
    """

    turn_id: str
    recall_mode: Literal["off", "brief", "search_when_relevant"]
    effective_mode: Literal["off", "brief", "search_when_relevant"]
    incognito: bool
    retrieval_backend: str
    brief_version: str
    brief_count: int
    brief_omitted: int
    recall_count: int


class SessionRecall(TypedDict):
    ok: bool
    session_id: str
    memories: list[RecalledMemory]
    disclosures: list[TurnMemoryDisclosure]


class AgentPlanStep(TypedDict):
    title: str
    status: Literal["pending", "in_progress", "completed", "blocked"]
    note: NotRequired[str]
    #: TOOL-04 — the 1-based numbers of the steps this one waits on.
    blocked_by: NotRequired[list[int]]


class AgentPlan(TypedDict):
    """The agent's standing plan for one conversation (B6); only ``steps`` when there is none."""

    session_id: str
    steps: list[AgentPlanStep]
    turn_id: NotRequired[str]
    created_at: NotRequired[str]
    updated_at: NotRequired[str]
    total: NotRequired[int]
    completed: NotRequired[int]
    in_progress: NotRequired[int]
    pending: NotRequired[int]
    blocked: NotRequired[int]
    current_step: NotRequired[str]


class RestorePlanFile(TypedDict):
    workspace_path: str
    op: str
    pre_image_sha256: str | None
    pre_image_size: int
    current_sha256: str | None
    current_size: int
    changed: bool
    changed_by_other_principal: bool


class RestorePlan(TypedDict):
    """What restoring to a checkpoint would rewrite, delete or skip — computed, not performed."""

    status: Literal["restore_plan"]
    checkpoint_id: str
    session_id: str
    checkpoint_created_at: str
    can_execute: bool
    requires_approval: bool
    files: list[RestorePlanFile]
    restore_content_count: int
    delete_count: int
    skip_count: int
    changed_count: int
    touches_other_principal: bool


class ConversationBranchPlan(TypedDict):
    """What branching from a checkpoint would seed (C14), without doing it."""

    status: Literal["fork_plan"]
    checkpoint_id: str
    source_session_id: str
    summary: str
    memory_candidate_count: int
    can_execute: bool
    requires_approval: bool


class ConversationBranch(TypedDict):
    """A second conversation, seeded from a checkpoint; the first is untouched (C14)."""

    status: Literal["forked"]
    checkpoint_id: str
    source_session_id: str
    session_id: str
    title: str
    summary: str
    memory_candidate_count: int
    seed_manifest_path: str
    #: Exchanges copied from the source up to the checkpoint (0 unless asked).
    copied_turns: NotRequired[int]


class TaskInterrupted(TypedDict):
    task_id: str
    result: str


class TurnControl(TypedDict):
    """What an interrupt did to the turn streaming in the conversation."""

    action: Literal["stop", "steer", "pause", "resume"]
    queued: int
    steer_id: NotRequired[str]
    #: RU-14 — commands of this turn frozen by Pause (0 when none was running).
    frozen_commands: NotRequired[int]
    #: RU-14 — commands a Resume let continue.
    thawed_commands: NotRequired[int]


class InterruptResult(TypedDict):
    """Interrupts land at a safe boundary; ``turn_control`` is null when a task was named."""

    applied: list[TaskInterrupted]
    safe_boundary: bool
    turn_control: TurnControl | None
    #: DEC-22 steps 1–2 — this exact command was already applied under its
    #: sequence number; nothing was applied again.
    duplicate: NotRequired[bool]


class TurnStopped(TypedDict):
    session_id: str
    turn_id: str


class CommandStopRequested(TypedDict):
    run_id: str
    state: str


class StopFailure(TypedDict):
    kind: str
    reason_code: str
    run_id: NotRequired[str]


class StopAllResult(TypedDict):
    """GEP-02 — every task, turn and command the stop switch reached, and what would not stop."""

    tasks: list[TaskInterrupted]
    turns: list[TurnStopped]
    commands: list[CommandStopRequested]
    failed: list[StopFailure]
    safe_boundary: bool


class UploadedAttachment(TypedDict):
    """An image or document taken into the governed store: metadata only, never the bytes."""

    ok: bool
    attachment_id: str
    kind: str
    filename: str
    media_type: str
    byte_size: int
    sha256: str
