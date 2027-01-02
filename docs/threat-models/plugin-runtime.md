# Threat Model - Plugin Code Runtime (Phase 4, slice 14)

`plugin_runtime_cap` is the first capability that runs **arbitrary plugin
code**. It executes an installed plugin's declared entrypoint as a bounded
run in the native sandbox. Because plugin code is untrusted, the trust boundary is not the
manifest — it is the **owner**, who must both flip the gate and name the plugin
in an allowlist before any code runs.

The entrypoint runs in the same native sandbox as a governed command: a throwaway
copy of its own folder, no network, a timeout and output caps. Where this machine
does not enforce the sandbox, plugin code does not run. The separate container
runtime (`plugin_sandboxed_runtime_cap`) was removed with Docker.

## Boundaries enforced (fail-closed)

- Gate defaults disabled. Enabling requires a HUMAN `runtime_gate_manager`,
  `local_single_user_runtime`, a `threat_model_acks` row for this document, and
  a confirmation token.
- The plugin must already have an `installed` (non-revoked) record from the
  governed `plugin_install` path. A revoked plugin fails closed with
  `plugin_revoked`; an unknown one with `plugin_not_installed`.
- The plugin id must be present in the owner allowlist
  `RAIKER_PLUGIN_RUNTIME_ALLOWLIST` (comma-separated). The allowlist defaults to
  **empty**, so no installed plugin can run code until the owner explicitly
  names it (`plugin_runtime_not_allowlisted`). The install slice only ever
  records safe read-only permissions, so runtime authorization comes from this
  owner grant, never from the manifest.
- Only interpreters in `{python3, python, node}` may be launched
  (`interpreter_not_allowed:<name>`). The shared sandbox re-checks the
  interpreter against the same allowlist before spawning.
- The entrypoint must resolve to a real file **inside the workspace root**
  (`outside_workspace:entrypoint`, `entrypoint_not_found`). Absolute or `..`
  paths that escape the workspace fail closed.
- Extra arguments must be a list of strings, capped at 32 (`invalid_argument:args`,
  `too_many_args`). Commands are executed as an argv list — never through a
  shell — so shell metacharacters are inert.
- Execution is bounded: default 30s timeout (owner may lower via `timeout`,
  hard-capped at 120s) and 200 KB output caps. Timeouts and spawn failures
  surface as `plugin_runtime_sandbox:<reason>`.
- Runtime artifacts are **metadata only**: execution id, plugin id, interpreter,
  return code, stdout/stderr byte counts, truncation flag, and
  `output_redacted=true`. Plugin stdout/stderr content is never captured into
  events or artifacts.
- Every attempt records a `plugin_execution_records` row with status
  `succeeded`, `failed`, or `denied`.

## Per-plugin scope (slice 15)

The owner may narrow a plugin's filesystem reach below the whole workspace with
`RAIKER_PLUGIN_RUNTIME_SCOPES` (comma-separated `<plugin_id>:<subpath>` entries,
e.g. `local.runner:plugins/runner`). This makes the owner grant *not*
all-or-nothing:

- When a plugin has a scope entry, its entrypoint must resolve inside
  `<workspace>/<subpath>` or the run fails closed with
  `entrypoint_outside_plugin_scope`.
- A configured subpath that escapes the workspace (e.g. `../outside`) fails
  closed with `plugin_scope_invalid` — a misconfiguration never widens reach.
- A plugin with no entry keeps the slice-14 behavior (entrypoint anywhere inside
  the workspace root). Malformed or empty entries are ignored.

The scope constrains which entrypoint path may run. The native sandbox is what
confines the running code to its own folder with no network.

## The bytes, and the network (BUG-308, 2026-09-28)

CR-05 of the 2026-09-05 security review found this runtime running
owner-allowlisted code with the host's network, and trusting the entrypoint file
from whenever the owner last looked at it. Two things changed.

- **The owner pins the bytes, not only the id.** `RAIKER_PLUGIN_RUNTIME_DIGESTS`
  holds comma-separated `<plugin_id>:<sha256>` entries, the same shape as the
  scopes above. Immediately before the entrypoint runs it is read and hashed
  again; a plugin with no pin fails closed with
  `plugin_entrypoint_digest_not_pinned`, and a file that no longer matches with
  `plugin_entrypoint_digest_mismatch`. The install record's checksum covers the
  manifest, not the code, which is why the pin is the owner's and not the
  install's.
- **Plugin code runs only in the native sandbox.** The Docker runtime was
  removed. Where the sandbox is not enforced the run is refused, never moved to
  the host.

## Explicit non-goals

- No in-process import or dynamic module loading of plugin code.
- No network access for plugin code, even when the owner allows downloads for
  commands.
- No plugin package download, archive extraction, or dependency install.
- No filesystem-write, memory, MCP, LSP, hook, monitor, agent, channel, or panel
  activation.
- No elevation of the install policy: manifests still cannot request runtime or
  write permissions; the owner allowlist is separate.

## Acceptance evidence

- `tests/test_phase_4_plugin_runtime.py` proves disabled-gate blocking,
  threat-model-ack activation, installed-plugin requirement, owner-allowlist
  requirement (empty = fail closed), interpreter allowlist, workspace-escape
  denial, successful bounded execution, non-zero exit reporting, no
  stdout/stderr leakage in artifacts, revocation fail-closed, and that every
  attempt writes a `plugin_execution_records` row.
- `tests/test_executor_default_registry.py` proves `plugin_runtime_cap` is
  present in `REAL_EXECUTOR_CAPABILITIES`.
- `scripts/validate_runtime_enablement_readiness.py` and
  `scripts/validate_local_single_user_runtime.py` require `plugin_runtime_cap` to
  be a registered high-risk capability that defaults to disabled.
