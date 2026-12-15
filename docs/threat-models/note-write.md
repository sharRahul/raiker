# Threat model — agent note writes (`note_write_execution`)

`note_write_execution` is the capability behind the `note_write` tool. It is in
[`EXECUTABLE_ON_APPROVAL`](../../raiker/approvals/execution.py), so **approving
really writes in the owner's notebook**. The owner chose on 2026-12-14 that agent
note edits get their own Permissions row (*Write in your notes*), separate from
the owner's own low-approval editing in Notes and from linked memory
([FIXED-1665](../plans/FIXED_ITEMS.md#fixed-1665--the-agent-could-not-write-in-notes)).

## What the capability does

`raiker/runtime/executors/tier1_notes.py` → `NoteWriteExecutor` calls
`NotesVault.agent_write` in the approving owner's Notes folder, in one of three
modes:

- **create** — a new note; an existing note is never overwritten.
- **append** — text added after what the note already holds.
- **replace** — the whole text, only when the action names the SHA-256 of the
  text the agent read (`note_read` returns it). The previous text is written to
  the notebook's `.trash` before the note changes.

## Assets

| Asset | Why it matters |
|---|---|
| The owner's notes | Their own writing, which they trust as theirs and which Raiker reads back later |
| Raiker's linked memory folder | Notes there become memory, which has its own approvals |
| Other files on the machine | A path must not reach outside the notebook |

## Threats and what stops them

| Threat | Mitigation | Where |
|---|---|---|
| A prompt-injected turn rewrites a note the owner relies on | Each write is an approval the owner reads; `replace` needs the version the agent read; the old text is kept in `.trash` | `tier1_notes.py`, `vault.py` |
| A write lands on text changed since it was read | `replace` compares SHA-256 under the vault lock and fails `note_changed_elsewhere` | `vault.py` |
| A write escapes the notebook | `NotesVault.resolve_path` refuses `..`, absolute paths and dot-folders | `vault.py` |
| A note write is used to plant a memory | `Raiker Memory/` is refused (`note_in_memory_folder`); memory writes keep `memory_write_execution` | `vault.py` |
| A huge write fills the disk | The note size limit (`MAX_NOTE_BYTES`) applies to the result | `vault.py` |
| The text drifts after approval | Arguments-hash check in the relay | `tier1_approval.py` |
| The audit leaks the note | Artifacts carry path, mode, new version and where the old text went, never the content | `tier1_notes.py` |

## Residual risk, stated plainly

- **Append is not versioned.** It only adds text, so nothing is lost, but an
  appended line is removed by editing the note, not by a restore.
- **Untrusted text can be written in.** What the agent writes may carry text it
  read elsewhere; notes stay untrusted data whenever Raiker reads them back.

## Evidence

- `raiker/runtime/executors/tier1_notes.py`, `raiker/notes/vault.py`
- `tests/test_note_write_executor.py`
- [`approval-execution-relay.md`](approval-execution-relay.md)
