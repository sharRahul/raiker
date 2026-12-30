#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# A release's tag must name the commit its downloads were built from.
#
#   scripts/check_release_tag.sh v1.2.3 <full commit SHA> [remote]
#
# Passes when the tag does not exist yet, or already names that commit. Fails
# when it names another one, or when the remote could not be asked.
set -euo pipefail

tag="$1"
commit="$2"
remote="${3:-origin}"

if [[ ! "$commit" =~ ^[0-9a-f]{40}$ ]]; then
  echo "refused: $commit is not a full commit SHA" >&2
  exit 1
fi
# An annotated tag has two lines; the peeled one (^{}) names the commit.
refs="$(git ls-remote "$remote" "refs/tags/$tag" "refs/tags/$tag^{}")"
if [ -z "$refs" ]; then
  echo "$tag does not exist yet; it will be made at $commit"
  exit 0
fi
found="$(printf '%s\n' "$refs" | awk '/\^\{\}$/ { peeled = $1 } { plain = plain ? plain : $1 } END { print peeled ? peeled : plain }')"
if [ "$found" != "$commit" ]; then
  echo "refused: $tag already names $found, but this release was built from $commit" >&2
  exit 1
fi
echo "$tag names $commit"
