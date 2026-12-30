# Verification plan

What CI runs, and what to run before pushing. Where this document and
`.github/workflows/` disagree, the workflows win and this document must be
updated.

## What CI runs

Nine workflows. **`ci.yml`** runs every job on each pull request and push to
`main` on Linux and Windows runners. **`macos.yml`** runs the macOS legs (see
below), and **`ci-capacity-retry.yml`** reruns jobs GitHub never gave a runner. **`desktop-package.yml`** builds, installs and tests the desktop
installers on each platform's runner when the desktop or packaging code
changes, and is called by the release. **`data-safety.yml`**, **`llama-cpp.yml`**
and **`personal-windows-voice.yml`** run their own drills when the code they
cover changes. **`release.yml`** and **`user-release-qualification.yml`** are
`workflow_dispatch` only. The Python set-up every job repeated — the pinned
interpreter and, where a job needs it, the package installed with its dev
extras — is one local composite action, `.github/actions/setup-python`, pinned
the same way as every third-party action it uses.

### `ci.yml` — the main gate

| Job | What it does |
|---|---|
| **Python 3.11** | Installs the package with `[dev]`; asserts a real `httpx` import; **asserts the SQLCipher build is at least SQLCipher 4.19.0 / SQLite 3.53.4 and provides FTS5 with `bm25()`**, because FTS5 is required and a wheel that lost it would refuse every store; **asserts the SQLCipher memory-security probe** on the Linux host; checks that every test file is in exactly one shard (`scripts/test_shard.py --check 3`); re-runs `tests/test_sqlcipher_memory_security.py` and `tests/test_memory_sqlcipher.py` **without** that job-wide override, in the same process a contributor uses, because `cipher_memory_security` is a process-global one-way latch and the override made the gate blind to an ordering defect (BUG-205); then Ruff, mypy over `raiker apps tests`, and `compileall`. |
| **Python tests (shard N of 3)** | Runs the pytest suite in three parallel jobs under the product's own memory-security default (fresh workspaces come from a schema template, FIXED-1247), each shard serial, dealt by measured per-file time (`scripts/test_shard.py`, `tests/test_durations.json`), so no job approaches the 45-minute limit the single job reached (FIXED-1188). |
| **Source measurement** | `scripts/measure_loc.py --json loc-report.json`, kept as the `loc-report` artifact for 90 days. Handwritten production and test lines per language, comment and docstring lines apart, the largest files, Python functions over 150 lines and the bundle size — the baseline a simplification reports against. It measures and never fails a change. |
| **Dependency vulnerabilities** | `pip-audit` over the runtime dependencies and the locked release set, `cargo audit` over `native/Cargo.lock`, and `uv lock --check` with the release exports compared against the lock. |
| **Native runner (`ubuntu-24.04`, `windows-2025`)** | `cargo fmt --check`, `cargo clippy --all-targets -D warnings`, `cargo test --all`, then `scripts/build_native_runner.py`. The sandbox runner is the only non-Python part of Raiker and the part that builds the operating-system boundary; a boundary that compiles on one machine is not a boundary. |
| **Sandbox proof (`bubblewrap` x64 and arm64, `appcontainer`; `macos_account` in `macos.yml`)** | One required boundary per leg: Bubblewrap on Linux, the AppContainer on Windows, the sandbox account on macOS. Each leg provisions its boundary and fails at preflight if it cannot be built. `native/raiker-command-runner/tests/sandbox_proof.rs` runs the runner the package installs (`scripts/build_native_runner.py`) through the production entry point (`--policy … --`). The runner's `--attest` file names the boundary that actually ran, and each case checks its effect from the host, beside a positive control: a workspace write lands; a host-owned file outside stays byte-for-byte the same after the child records its attempt; on Linux a write to the sandbox's `/tmp` never reaches the host's; two concurrent sessions each write their own copy and cannot change the other; cancelling a run stops the program and its descendant; a denied network reaches no host listener; a filtered network reaches its proxy and nothing else (refused, as designed, on the AppContainer). On Windows the restricted account must refuse, both at the runner and through the approval route (`tests/test_sandbox_proof_approval.py`); on Linux and macOS an approved command's receipt must name the leg's boundary. `scripts/check_sandbox_proof.py` then fails on a missing report, a case on another boundary, or any skipped or failed case; the report is uploaded either way. |
| **Web UI (Node 24)** | `npm ci`, `npm audit`, lint, `check`, unit tests, build, then the **mocked** end-to-end suite against that build. Every API call is answered from a fixture, so it needs no credential and no network. It runs on every change, not only `web/**`, because the backend produces the contracts the client reads (GCR-15). The `live` project — which drives a real host holding real provider keys — is deliberately not run in CI, because a suite that cannot really pass must not report that it did. |
| **Electron shell** | The desktop window's audit, lint, type-check, unit tests and Electron end-to-end suite against a fixture page (DESK-13). No host, no credential. |
| **Licensing and SBOM** | Validates licences and generates an SPDX SBOM (`scripts/licensing_check.py --sbom`), then builds the distributions and validates them (`--dist-dir dist`). |
| **Build faults (host killed mid-check)** | `scripts/build_restart_fault.py`: a real `raiker-web` with only the model scripted is SIGKILLed while a Build turn's declared check runs, then restarted; the outcome is never verified on a check that did not finish (BR-D06). |
| **All required checks pass (v2)** | Runs last, whatever happened before it, and fails unless every other job in `ci.yml` finished with success: a failed, cancelled or skipped job fails it. It is the only check the `main` ruleset requires, so adding or renaming a matrix leg does not change branch protection. `tests/test_ci_workflow.py` fails if a job is missing from its `needs`. The ruleset applies to administrators and has no bypass list. v2 moved the macOS legs out, so a v1 green no longer counts. |

### The documentation validators

`scripts/validate_phase_status.py` used to have a workflow of its own; it and the
other four validators below now run inside the ordinary pytest suite, from
`tests/test_documentation_validators.py`. Two of the five had run nowhere at
all. **A documentation change that removes one of the phrases they guard fails
CI**, which is deliberate: the phrases are the claims.

### `macos.yml` — macOS, outside the merge gate

Remote access, the native runner and the `macos_account` sandbox proof leg, on
macOS 27 (`xcode-27`, Apple silicon). Intel Macs are not supported, so they are
not tested. The Apple silicon checks share one job, so a
run needs one such runner. Hosted macOS capacity runs short, and a job
that never gets a runner would have blocked every merge. So these run on every
push to `main`, on pull requests that touch the code they cover, nightly and on
demand, and end in their own gate, **macOS checks pass (v1)**. Branch
protection does not require it. The release does: `release.yml` refuses a
commit without a green macOS gate. The newest result decides, except that a run
that failed only because GitHub had no runner is set aside: it neither passes a
commit nor undoes an earlier pass (`scripts/release_gate.py`). **`ci-capacity-retry.yml`** reruns a CI,
macOS, llama.cpp or Desktop package run, at most twice, only when a job was
never acquired by a runner and no job that ran failed.

### `release.yml` — `workflow_dispatch` only

Builds a reproducible payload per platform on that platform's own runner, proves
it rebuilds to the same bytes, runs an encrypted-database packaging test there,
and builds the installer. **Platform certificates are optional**: the default,
`signing: skip`, publishes a stable or beta draft whose builds the product
itself calls unsigned, signed with the repository's GitHub identity. A run that
signs also signs the channel index the updater verifies, and refuses a missing
identity. A draft carries one installer per platform (see
[Releasing](../guide/releasing.md)).

### `user-release-qualification.yml` — `workflow_dispatch` only

Qualifies a candidate commit before a user release
([user release criteria](../plans/USER_RELEASE_PLAN.md#user-release-criteria)).
On Linux, macOS and Windows it runs the update, data-safety, reviewed-Apply and
push contracts, plus a real managed llama.cpp install at an exact release tag.
A live inference result that was skipped fails the job. Given a candidate
version, it also builds unsigned packages through `desktop-package.yml`. On each
desktop target it then installs the published baseline, seeds a workspace,
upgrades to the candidate and reopens the workspace twice
(`scripts/rehearse_desktop_upgrade.py`). Both packages must match their checksum
lists, and the candidate's provenance must name the workflow's commit. The
baseline must be a published release with `SHA256SUMS.txt`. The run checks for
it first and stops if it is missing.

## Required local checks

```powershell
python -m pytest
python -m ruff check .
python -m mypy raiker apps tests
python -m compileall -q raiker apps tests
python scripts/validate_phase_status.py
python scripts/validate_repo_truthfulness.py
python scripts/validate_documentation_truthfulness.py
python scripts/validate_runtime_enablement_readiness.py
python scripts/validate_local_single_user_runtime.py
```

For dashboard changes, also run the web lint, check, test, build and mocked
end-to-end commands in [LOCAL_VALIDATION_GATE.md](LOCAL_VALIDATION_GATE.md).

## What the five validators check

They are documentation gates, not code gates. Each exists because a specific
untrue sentence once shipped, and each runs in CI through
`tests/test_documentation_validators.py`.

| Script | What it asserts |
|---|---|
| `validate_phase_status.py` | Five documents exist and contain the exact phrases that carry their status claims |
| `validate_documentation_truthfulness.py` | Eight documents each contain the governance terms they must not quietly drop — owner bootstrap, acting-principal, `runtime_gate_manager`, recovery, the approval execution relay |
| `validate_repo_truthfulness.py` | Command snippets in the docs name only commands the CLI really has, and capability statuses come from the canonical set |
| `validate_local_single_user_runtime.py` | The single-runtime status markers are present across the eleven documents that carry them |
| `validate_runtime_enablement_readiness.py` | The enforcement phrases — strict non-allow blocking, role revoke governed, capability gate per action — are present where they are claimed |

## The documentation tests in `pytest`

`tests/test_docs_consistency.py` runs in the ordinary suite, so these are gates
CI already enforces rather than a separate step. Each exists because the thing it
asserts had actually broken:

| Test | What it asserts |
|---|---|
| `test_required_docs_do_not_contain_stale_model_runtime_claims` | Eleven documents do not carry any of the retired model-runtime claims |
| `test_every_real_executor_capability_has_a_threat_model` | Every name in `REAL_EXECUTOR_CAPABILITIES` appears in `docs/threat-models/README.md`. The step-up asks the owner to acknowledge a threat model; this is what stops a capability gaining an executor without one |
| `test_documentation_links_and_anchors_resolve` | Every relative Markdown link in `README.md`, `docs/**` and `web/README.md` resolves — **including its heading anchor**, using GitHub's slug algorithm |
| `test_relayed_capability_count_is_stated_correctly` | `EXECUTABLE_ON_APPROVAL` still has seventeen members, and `THREAT_MODEL.md` still says so. Changing the set without updating the documents that name the number fails here |

`tests/test_governance_entry_paths.py` asserts the enumeration in
[`plans/GOVERNANCE_ENTRY_PATHS.md`](../plans/PERSONAL_AUTONOMOUS_AGENT_SPEC.md), because a
document describing every way an action reaches an executor fails **silently**:
a new path appears beside the governed ones and nothing breaks.

| Test | What it asserts |
|---|---|
| `test_i1_route_action_callers_are_the_enumerated_ones` | `RuntimeAuthority.route_action` is called from exactly the five modules the document names. A sixth is a new entry into the governed chokepoint |
| `test_i2_agent_gateway_is_constructed_only_by_enumerated_surfaces` | `AgentGateway` is constructed only by the four surfaces named. This is what makes "every interface enters through the Agent Gateway" checkable |
| `test_i3_every_real_executor_capability_is_named_in_the_enumeration` | Every capability with a real executor is named in the enumeration with the path that reaches it. A new registered executor cannot appear without someone writing down how it is reached — the step nobody took for `network_execution` before it was deleted (BUG-232) |
| `test_i3b_the_tool_reachable_set_is_exactly_sixteen` | Sixteen capabilities are reachable by a model tool through `CAPABILITY_GATE_MAP`. A change moves a capability between reachability categories |
| `test_i4_local_gate_checks_are_the_enumerated_ones` | Every module that reads a capability gate directly calls the one shared `capability_admission` helper and is enumerated. A further one cannot appear silently |
| `test_i4b_no_module_carries_its_own_copy_of_the_gate_lookup` | No module outside `admission.py` declares its own enabled-state set. The original I4 watched for a *marker* rather than the behaviour, and missed a module that spelled the constant differently |
| `test_i5_a_hook_can_never_grant` | `combine()` returns only `deny`, `ask` or `no_decision` for every scope, decision and authority combination — an `allow` can never override a `deny` |
| `test_every_real_executor_capability_is_classified` | Every capability with a real executor says whether its own gate decides anything, or what does instead. A registered executor cannot ship without an answer (GEP-04) |
| `test_model_tool_entries_match_the_tool_registry`, `test_approval_relay_entries_match_the_relayable_set` | The entry-path table's claims are checked against `TOOL_DEFINITIONS` and `EXECUTABLE_ON_APPROVAL` rather than trusted |

## What is not automated

- **External URL checking.** Internal links and anchors are now asserted by
  `test_documentation_links_and_anchors_resolve` (see above), which closes the
  item that stood here. **External** URLs are not fetched by CI — that would
  make the build depend on other people's uptime and on hosts that refuse
  automated requests. They are re-read by hand each reconciliation, and the
  result is recorded per domain in
  [`REFERENCE_PLATFORM_COMPATIBILITY.md` §1](REFERENCE_PLATFORM_COMPATIBILITY.md#1-reference-platforms-and-sources)
  rather than assumed.
- **The `live` end-to-end suite.** It needs real provider credentials; see
  [LOCAL_VALIDATION_GATE.md](LOCAL_VALIDATION_GATE.md).
- **The manual browser round.**
  [`plans/RAIKER_LIVE_MANUAL_TEST_PLAN.md`](../plans/TESTING.md).

## Personal-agent verification target

Use PA-S01–PA-S08 in the
[delivery plan](../plans/PERSONAL_AUTONOMOUS_AGENT_SPEC.md) for durable
goals, personal recall, proactive usefulness, real connector effects, isolated
browser, reviewed skills, coding and channel continuity. Faults include restart,
lease races, provider ambiguity, changed approvals, Stop and revoked credentials.
Record fixtures, validators, version/configuration, actual host/model/service,
traces, receipts, interventions, limits and outcomes. Separate component tests,
end-to-end evidence and identical-task competitor tests using existing CR rules.
No new live or competitive run was performed for the documentation direction.

## Release qualification after implementation

Passing repository checks is the component/build gate, not a release verdict.
[RR-01–RR-36](../plans/TESTING.md) require actual
candidate installation/upgrade/restore, useful personal/coding work, identity,
privacy, permissions, scheduling, budgets, Stop, provider ambiguity, concurrency,
72-hour soak, first use, accessible artifacts and truthful release handoff.
Browser/channel/learning cases apply to advertised optional features.

Freeze configurations and limits before testing, retain every attempt and
independent effect/artifact validation, and use the documented repeat/latency/
resource targets. Release requires all applicable mandatory cases plus PA-S
acceptance and CI at the final candidate. Unrun or blocked mandatory cases are
NO-GO; the initial protocol verdict is NOT ASSESSED. Competitive parity remains
a separate CR benchmark and is not necessary to qualify an honest scoped release.

## UI and UX decision verification

[UX-01–UX-12](../plans/PERSONAL_AUTONOMOUS_AGENT_SPEC.md) contain per-task
reason/decision and test obligations. For actual web changes run required lint,
check, unit, build and mocked interaction suites, relevant API/backend contracts,
then real served first-user, keyboard/screen-reader and outcome tests. Inspect
loading/empty/waiting/partial/unknown/offline states, stale updates, cross-surface
links and draft preservation. Map to RR-01/05/06/09/12/16/19/21/26/28/33/34/36;
CR-10/12 additionally qualify competitive usability claims. Screenshot/source
review alone cannot prove completion. This doc update runs no new user study.
