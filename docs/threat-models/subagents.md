# Threat Model — Subagents & Multi-Agent Teams (Phase 4, slice 1)

> Status marker: runtime_enablement_candidate — strict non-allow blocking,
> role revoke governed, capability gate per action. The capabilities are now
> integrated and governed/default-ask; they were historically disabled/deferred
> before their executors landed. Approval resolution is metadata-only.

This is the per-capability threat model required by
[`docs/architecture/RUNTIME_EXECUTORS_SPEC.md`](../architecture/RUNTIME_EXECUTORS_SPEC.md) before the
`subagents` and `multi_agent_teams` capabilities may join
`REAL_EXECUTOR_CAPABILITIES`.

## What the executor does

- `subagents` (`raiker/runtime/executors/orchestration.py::SubagentExecutor`)
  runs a **bounded, in-process** subagent: a fixed, caller-supplied list of
  read-only tool steps, each routed through the same
  `ToolBroker → PolicyEngine` path as any other action.
- `multi_agent_teams` (`MultiAgentTeamExecutor`) runs up to
  `MAX_TEAM_MEMBERS` (5) such subagents in sequence and aggregates their
  metadata-only outcomes.

This is **bounded delegated execution, not autonomous model-driven recursion**.
Subagents do not call the model, do not spawn OS processes, do not open the
network, and cannot widen the parent's authority.

## Boundaries enforced (fail-closed)

| Control | Mechanism |
|---|---|
| Delegated identity and subset (C2) | Each run persists a distinct `ai_agent` principal and records its explicit read-only subset in the contract; the subset is intersected with `DELEGABLE_TOOLS`, so it cannot exceed the parent envelope. |
| Mutation proposals (C2) | A write/memory mutation from a subagent is parked in the parent-owned approval queue. The subagent never executes, approves, or relays it. |
| Per-step governance | Every step goes through `ToolBroker`/`PolicyEngine`; a `deny`/`needs_approval` step stops the subagent (`subagent_step_blocked`). |
| Depth bound | `depth < min(max_depth, MAX_SUBAGENT_DEPTH=3)`; else `subagent_depth_exceeded`. |
| Step budget | `len(steps) ≤ min(max_steps, MAX_SUBAGENT_STEPS=25)`; else `subagent_step_budget_exceeded`. |
| Tool-call budget (C1) | Checked before each dispatch against `min(max_tool_calls, MAX_SUBAGENT_TOOL_CALLS=25)`; else `subagent_tool_call_budget_exceeded` (fails closed before the over-budget call runs). |
| Token budget (C1) | Running deterministic ~4-char/token estimate per step against `min(max_tokens, MAX_SUBAGENT_TOKENS=200000)`; else `subagent_token_budget_exceeded`. |
| Time budget | Wall-clock guard per step; else `subagent_time_budget_exceeded`. |
| Budget record (C1) | The four-dimension per-spawn budget (`SubagentBudget`) is clamped down to the hard caps (`effective()` — callers may only shrink) and persisted on the contract (`max_steps`/`max_tool_calls`/`max_tokens`), so a bounded run's enforced envelope is auditable after the fact. |
| Team size | `≤ MAX_TEAM_MEMBERS=5`; else `team_member_budget_exceeded`. |
| AI principals | Capability gate + `route_action` block non-human principals from running or enabling the gate. |
| No fabricated success | Any breach returns `ok=False` with a reason code; never a fake "completed". |

## Activation requirements

Default gate state is **DISABLED**. Enabling requires (per
`raiker/runtime/authority/activation.py`): a HUMAN `runtime_gate_manager`,
the agent runtime switched on, a registered real executor, a
`threat_model_acks` row referencing this document, and a human confirmation
token. AI principals can never flip the gate.

## Residual risks & non-goals

- Step **arguments** are caller-supplied; path-bearing tools remain
  workspace-boundary-checked by the existing policy engine.
- Event payloads carry **metadata only** (counts, tool names, statuses) — never
  file contents, raw tool output, secrets, prompts, or reasoning.
- Out of scope for this slice: autonomous model-driven subagents, mutating
  delegated tools, cross-machine/remote spawning, and external-channel fan-out.
  Those remain gated and fail closed.

## Markdown definitions (2026-12-19)

`.raiker/agents/*.md` files name subagents and may list `tools`. A definition can
only narrow `SPAWNABLE_TOOLS`: one naming anything outside it is dropped whole,
links and files over 16 KB are skipped, and the body is data in the contract, not
authority. A repository that ships a definition therefore cannot widen what
delegation may do.

## Model-driven subagents (2026-12-19)

Without `steps`, a subagent runs `raiker.agents.model_loop`: a model chooses each
step in its own context, and only its final answer returns, framed as untrusted.

- **Same chokepoint.** Every chosen step goes back through `SubagentRunner`:
  allowlist check, tool-call/step/time/token budgets, then the broker, policy
  engine and capability gates under the subagent's own child identity. A tool
  outside the definition's list is refused and reported to the model.
- **Writes ask.** Only `write_file`, `edit_file` and `apply_patch`, and only when
  the definition lists them. They carry `requires_approval` and park in the
  owner's queue; the subagent never resolves them. Commands, connectors, MCP,
  network and `spawn_subagent` remain undelegable.
- **Bounded.** At most 15 model calls, 25 tool calls, 300 seconds and the token
  cap; the first exhausted budget ends the run with its reason code.
- **Injection.** Tool results go to the subagent's model as tool messages; the
  system prompt says they are data. Its answer reaches the parent framed as
  untrusted and attested to the spawn (BUG-78).
- **Memory.** `update_agent_memory` is handled inside the loop, not by the
  broker, and can write exactly one path: `MEMORY.md` under the definition's
  memory folder, 25 KB, no NUL, no link anywhere on the path, written by atomic
  replace. Read back as the subagent's own notes, marked as data.
- **Model and keys.** The turn's model by default (carried by a context variable
  copied into the broker's thread), or the definition's; the call uses the
  owner's saved connection and runtime policy, as the advisor's does.

