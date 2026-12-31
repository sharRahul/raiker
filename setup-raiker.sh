#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Set up Raiker from a source checkout on macOS, Linux or WSL2.
#
#   ./setup-raiker.sh            install, or update after `git pull`
#   ./setup-raiker.sh --help     the options
#
# Needs only bash and curl. This file fetches the uv version named in
# scripts/toolchain-lock.json, checks its SHA-256, and uses it to get Python;
# scripts/setup_raiker.py does everything after that.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
lock="$root/scripts/toolchain-lock.json"
tools="$root/.tools"

fail() { printf 'setup-raiker: %s\n' "$1" >&2; exit 1; }

# pin TARGET FIELD: read one uv pin. The lock keeps each artifact on one line so
# that this works before there is a Python to parse JSON with.
pin() {
  sed -n '/^  "uv": {/,/^  }/p' "$lock" |
    sed -n "s/^ *\"$1\": {.*\"$2\": \"\([^\"]*\)\".*/\1/p"
}
uv_version() { sed -n '/^  "uv": {/,/^  }/s/^ *"version": "\([^"]*\)".*/\1/p' "$lock"; }
python_version() { sed -n 's/^  "python": "\([^"]*\)".*/\1/p' "$lock"; }

platform_target() { # $1 = uname -s, $2 = uname -m
  local os arch
  case "$1" in
    Darwin) os=darwin ;;
    Linux) os=linux ;;
    *) fail "this script supports macOS and Linux. On Windows run .\\setup-raiker.ps1 in PowerShell." ;;
  esac
  case "$2" in
    arm64|aarch64) arch=arm64 ;;
    x86_64|amd64) arch=x64 ;;
    *) fail "no pinned tools for the processor type $2" ;;
  esac
  printf '%s-%s\n' "$os" "$arch"
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1
}

# Sourced by the tests: the functions above, and nothing runs.
if [ "${BASH_SOURCE[0]}" != "$0" ]; then return 0; fi

[ "$(id -u)" -ne 0 ] || [ "${RAIKER_SETUP_ALLOW_ROOT:-}" = 1 ] ||
  fail "do not run this with sudo: the files would belong to root. Run it as the user who will use Raiker."

target="$(platform_target "$(uname -s)" "$(uname -m)")"
version="$(uv_version)"
uv="$tools/uv-$version-$target/uv"

if [ ! -x "$uv" ]; then
  command -v curl >/dev/null 2>&1 || fail "curl is needed to download the pinned tools. Install curl and run this again."
  url="$(pin "$target" url)"
  expected="$(pin "$target" sha256)"
  [ -n "$url" ] && [ -n "$expected" ] || fail "no uv $version is pinned for $target"
  printf '→ Downloading uv %s\n' "$version"
  mkdir -p "$tools"
  staging="$(mktemp -d "$tools/.staging-XXXXXX")"
  trap 'rm -rf "$staging"' EXIT
  # Repeated here and not with --retry: with it, the curl in macOS exits 0 after
  # failing to connect.
  for attempt in 1 2 3; do
    if curl -fsSL --connect-timeout 15 --speed-limit 1024 --speed-time 30 -o "$staging/uv.tar.gz" "$url"; then break; fi
    [ "$attempt" -lt 3 ] || fail "could not download $url. Check the connection and run this again."
    sleep "$attempt"
  done
  actual="$(sha256_of "$staging/uv.tar.gz")"
  [ "$actual" = "$expected" ] || fail "the uv download does not match its pinned checksum (got $actual). Nothing was installed."
  mkdir "$staging/tree"
  tar -xzf "$staging/uv.tar.gz" -C "$staging/tree" --strip-components 1
  # Renamed into place only once complete, so an interrupted run leaves no half tool.
  rm -rf "${uv%/uv}"
  mv "$staging/tree" "${uv%/uv}"
  rm -rf "$staging"
  trap - EXIT
fi

# A uv.toml from another account's home, or a parent folder, must not steer this.
export UV_NO_CONFIG=1
python_wanted="$(python_version)"
if ! "$uv" python find --managed-python --no-project "$python_wanted" >/dev/null 2>&1; then
  printf '→ Downloading Python %s\n' "$python_wanted"
fi
"$uv" python install --no-bin --quiet "$python_wanted" || fail "could not install Python $python_wanted"
python="$("$uv" python find --managed-python --no-project "$python_wanted")"
exec "$python" -I "$root/scripts/setup_raiker.py" --uv "$uv" "$@"
