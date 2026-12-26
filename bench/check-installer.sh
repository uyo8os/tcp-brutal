#!/bin/bash
set -e
# Load only the function definitions. No network requests or DKMS changes.
source <(sed '/^main "\$@"/d' scripts/install_dkms.sh)
VERSION=
curl() {
  [[ "$*" == *https://api.github.com/repos/uyo8os/tcp-brutal/releases/latest* ]] || return 1
  printf '%s\n' '{"tag_name": "v2.0.3"}'
}
[[ "$(get_latest_version)" == v2.0.3 ]]
curl() { echo '{"tag_name": "invalid"}'; }
if get_latest_version; then exit 1; fi
curl() { return 22; }
if get_latest_version >/dev/null 2>&1; then exit 1; fi
[[ "$REPO_URL" == https://github.com/uyo8os/tcp-brutal ]]

curl() {
  [[ "$*" == *"https://github.com/uyo8os/tcp-brutal/releases/download/v2.0.3/tcp-brutal.dkms.tar.gz"* ]]
}
download_dkms_tarball v2.0.3 /dev/null
