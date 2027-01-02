# Threat model — code with this machine's network (`host_network_code_execution`)

`host_network_code_execution` is not a new way to run anything. It is the name a
[`shell_execution`](shell-execution.md) or [`process_execution`](process-execution.md)
command is given when the program it starts runs code the command line does not
show — `python`, `node`, `npm`, `npx`, `pip` — and nothing has yet shown that the
sandbox will hold it. **It never permits running on the host.** Since the native
sandbox migration every governed command runs in the native sandbox or is refused
(`CommandService._place_code`); this capability is the extra question asked first.

It exists because of [BUG-308](../plans/TO_BE_FIXED.md), the remainder of CR-05
and CR-09 of the 2026-09-05 security review: every argv check Raiker applies to
those commands passed, and none of them is a network boundary. A script in the
workspace can open a socket the egress policy never sees.

## What decides which permission applies

One rule, `raiker/execution/code_placement.py` → `place_code`, asked by the
router before a gate is read and by the command service before a run starts:

| Situation | What happens | What governs it |
|---|---|---|
| The program runs no code (`ls`, `git`, `grep`) | Unchanged | `shell_execution` / `process_execution` |
| The owner chose a remote environment | Not run on this machine; a remote command has its own capability | `shell_execution` / `process_execution` |
| No environment chosen, and this machine has the native sandbox | Inside the native sandbox — no network | `shell_execution` / `process_execution` |
| No environment chosen, and no native sandbox here | Refused | **`host_network_code_execution`** |
| An earlier host choice is stored (`local_native`) | Inside the native sandbox, or refused | **`host_network_code_execution`** |
| A background run or a terminal | Inside the native sandbox where that is supported, or refused | **`host_network_code_execution`** |

The capability came from the owner's decision of 2026-09-28, when the last three
rows still ran on the host. The native sandbox migration removed host execution;
the switch and its *Ask me* default stayed as a second question.

## Threats and what stops them

| Threat | Mitigation | Where |
|---|---|---|
| A script opening a connection no egress check sees | The code runs inside the sandbox with no network; where there is no sandbox, it is refused | `code_placement.py`, `execution/commands/service.py` |
| Turning shell off, and the agent running `python` instead | The router checks the gate and a *Never* of the command capability the action arrived through before reclassifying it; both must allow it | `RuntimeAuthority._place_code` |
| A command that reaches the command service asking for the host | The service has no host placement: it uses the native backend or raises `native_sandbox_required` | `CommandService._place_code` |
| A session command grant (`run_command`) bypassing the router's reclassification | The broker asks the same placement and applies this capability's switch and *Never*; the grant itself stands in for *Ask me*, as a standing grant does | `ToolBroker._host_network_code_refusal` |
| A sandbox probe that is stale by the time the command runs | Classification may reuse a probe for 30 seconds; the run always probes again, and a sandbox that fails at launch refuses rather than falling back to the host | `sandbox_available`, the native backend |
| Code approved under this capability | It still runs only inside the sandbox | `CommandService._place_code` |

## The switch carried over from *Shell commands*

On an account a capability with no stored row reads as off, which would have
refused a script for an owner who had turned *Shell commands* on. Two stored
rows prevent that, never an inference at read time: migration
`RAIKER-2072-host-network-code-carry-over` turns this capability on once for
every account and workspace table that already had shell or process on, and the
first time an owner turns either on it is turned on beside it
(`RuntimeAuthority._carry_command_enable_to_host_network_code`). Neither replaces
a row the owner wrote, and neither copies a decision mode.

## What the owner sees

- **Permissions** lists *Code with host-network risk* under Execution, and
  the rows for it, `shell_execution` and `process_execution` carry *On this
  machine* — measured by the same probe the command service uses — saying
  whether this machine's sandbox is available.
- **The event log** records `code_placement_classified` for each reclassified
  action: the program, the reason, and both capability names.

## Residual risk, stated plainly

- **The program list is a list.** A code runner Raiker does not name — an
  interpreter added to the allowlist later — is not placed by this rule until it
  is added to `CODE_RUNNERS`.
- **An owner-chosen remote machine is the owner's boundary.** What it can reach is
  not second-guessed here.
- **A sandbox is only as strong as the host's.** The native runner measures its
  own boundary and refuses when egress is not enforced; see
  [`shell-execution.md`](shell-execution.md).
