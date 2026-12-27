#!/usr/bin/env bash
set -euo pipefail
base=$(PACKAGE_VERSION= ./scripts/mkdkmsconf.sh | sed -nE 's/^PACKAGE_VERSION="([0-9]+\.[0-9]+\.[0-9]+).*"/\1/p')
export GITHUB_OUTPUT
GITHUB_OUTPUT=$(mktemp)
trap 'rm -f "$GITHUB_OUTPUT"' EXIT
for bad in "v$base-beta.0" "v$base-beta.01" "v$base-beta.1.2" "v$base-rc.1" "v$base.0" "v1$base"; do
  if bash scripts/release-package.sh "$bad"; then exit 1; fi
done
for tag in "v$base-beta.2" "v$base"; do
  : > "$GITHUB_OUTPUT"
  bash scripts/release-package.sh "$tag"
  grep -Fx "tag=$tag" "$GITHUB_OUTPUT"
  if [[ $tag == "v$base" ]]; then
    grep -Fx beta=false "$GITHUB_OUTPUT"
  else
    grep -Fx beta=true "$GITHUB_OUTPUT"
  fi
  (cd build && sha256sum -c hashes.txt)
done
