#!/usr/bin/env bash
set -euo pipefail

base=$(sed -nE 's/^#define BRUTAL_VERSION_(MAJOR|MINOR|PATCH)[[:space:]]+([0-9]+).*/\2/p' brutal.h | paste -sd.)
[[ $base =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
tag=${1:?Expected vX.Y.Z or vX.Y.Z-beta.N}
if [[ $tag == "v$base" ]]; then
  beta=false
elif [[ $tag == "v$base-beta."* && ${tag##*.} =~ ^[1-9][0-9]*$ && $tag == "v$base-beta.${tag##*.}" ]]; then
  beta=true
else
  echo "Expected v$base or v$base-beta.N (N starts at 1)" >&2
  exit 1
fi

mkdir -p build
name=tcp-brutal.dkms.tar.gz
PACKAGE_VERSION="${tag#v}" make -B dkms-tarball DKMS_TARBALL="build/$name"
tar -xOf "build/$name" ./dkms_source_tree/dkms.conf | grep -Fx "PACKAGE_VERSION=\"${tag#v}\""
(cd build && sha256sum "$name" > hashes.txt)
printf 'tag=%s\nbeta=%s\ncommit=%s\n' "$tag" "$beta" "$(git rev-parse HEAD)" >> "${GITHUB_OUTPUT:-/dev/stdout}"
