# Contributing to Raiker

Keep changes focused, update the affected canonical documentation, and run the
validation commands in [docs/architecture/LOCAL_VALIDATION_GATE.md](docs/architecture/LOCAL_VALIDATION_GATE.md).

Run `./setup-raiker.sh --dev` (`.\setup-raiker.ps1 --dev` on Windows), then
`source .tools/activate`. Keep generated caches, build outputs, virtual
environments, and credentials out of commits. Add or update tests for
behaviour changes.

To change a dependency, edit `pyproject.toml` and run `uv lock` with the uv in
`.tools/`, then the two `uv export` commands at the top of the files in
`requirements/`. A release must be three days old before it can be locked, for
Python and npm alike; a compromised one is usually withdrawn sooner. To move uv,
Node.js or Rust, change the version, addresses and checksums in
`scripts/toolchain-lock.json`, using the checksums the project publishes, and keep
the uv version in `.github/workflows/ci.yml` the same.

Comments in executable files state the invariant, the non-obvious reason for it
and what fails without it — plus any external protocol fact needed to stay
compatible. Write them so a reader with only that file can follow: no tracking
IDs, document names or product names, unless it is a value the code itself uses.
How the code arrived there belongs in the commit and its
`docs/plans/FIXED_ITEMS.md` entry. Never shorten a comment at a
security boundary to save lines.

Contributions are licensed under the repository's Apache-2.0 license. Report
security vulnerabilities privately as described in [SECURITY.md](SECURITY.md).
