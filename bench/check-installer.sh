#!/usr/bin/env bash
set -e
# Only source functions. Every DKMS/module operation is stubbed.
source <(sed '/^main "\$@"/d' scripts/install_dkms.sh)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/dkms_source_tree"
echo 'PACKAGE_NAME="tcp-brutal"' > "$tmp/dkms_source_tree/dkms.conf"
echo 'PACKAGE_VERSION="2.0.12-beta.10"' >> "$tmp/dkms_source_tree/dkms.conf"
tar -C "$tmp" -czf "$tmp/pkg" ./dkms_source_tree
digest=$(sha256sum "$tmp/pkg" | cut -d' ' -f1)
manifest="$digest  tcp-brutal.dkms.tar.gz"
latest=v2.0.12
curl() {
  if [[ $2 == "$RELEASE_API" ]]; then
    echo "{\"tag_name\": \"$latest\"}"
    return
  fi
  case "$2" in
    "$REPO_URL"/releases/download/*/hashes.txt) echo "$manifest" > "$4" ;;
    "$REPO_URL"/releases/download/*/tcp-brutal.dkms.tar.gz) cp "$tmp/pkg" "$4" ;;
    *) return 22 ;;
  esac
}
[[ $REPO_URL == https://github.com/uyo8os/tcp-brutal ]]
[[ $(get_latest_version) == v2.0.12 ]]
latest=v2.0.12-beta.1
if get_latest_version; then exit 1; fi
latest=v2.0.12
[[ $(vercmp v2.0.12-beta.10 v2.0.12-beta.2) -gt 0 ]]
[[ $(vercmp v2.0.12-beta.10 v2.0.12) -lt 0 ]]
[[ $(vercmp v2.0.12-beta.1 v2.0.11) -gt 0 ]]

previous=v2.0.11
dkms_get_installed_versions() { echo "$previous"; }
# Exercise the real removal loop. Stub DKMS and guard its source cleanup.
dkms() {
  [[ $1 == remove && $2 == tcp-brutal/${previous#v} ]] || return 1
  echo remove >> "$tmp/actions"
  previous=""
}
rm() {
  case "${!#}" in
    /usr/src/tcp-brutal-*) return 0 ;;
    /tmp/brutalinst.*) command rm "$@" ;;
    *) return 1 ;;
  esac
}
dkms_install_tarball() { echo "install $2" >> "$tmp/actions"; }
check_llvm_toolchain() { :; }
check_kernel_version() { :; }
preflight_build() { return "${build_rc:-0}"; }
kmod_unload_if_loaded() { echo unload >> "$tmp/actions"; }
kmod_load_if_unloaded() { echo load >> "$tmp/actions"; }
kmod_setup_autoload() { :; }
brutalctl_install() { :; }
check_permission() { :; }
check_environment() { :; }
reject() {
  : > "$tmp/actions"
  # Do not put the tested command in an if-list, which disables Bash errexit.
  set +e
  (set -e; main "$@") > "$tmp/log" 2>&1
  rc=$?
  set -e
  [[ $rc != 0 && ! -s $tmp/actions ]] || { cat "$tmp/log"; exit 1; }
}
accept() {
  : > "$tmp/actions"
  main "$@"
  [[ $(cat "$tmp/actions") == $'unload\nremove\ninstall v2.0.12-beta.10\nload' ]]
}
beta=v2.0.12-beta.10
accept upgrade --version "$beta"
accept install --local "$tmp/pkg" --sha256 "$digest"
reject install --local "$tmp/pkg" --sha256 "${digest}0"
reject upgrade --version v2.0.12
reject rollback --version "$beta"
reject rollback
reject install --version ../bad
reject upgrade --local "$tmp/pkg"
build_rc=1 reject upgrade --version "$beta"
previous=v2.0.12
reject upgrade --version "$beta"
manifest="$digest  build/tcp-brutal.dkms.tar.gz"
accept rollback --version "$beta"
manifest="$manifest"$'\n'"$manifest"
reject rollback --version "$beta"
manifest="$digest  wrong-file"
reject rollback --version "$beta"
manifest="$(printf '%064d' 0)  tcp-brutal.dkms.tar.gz"
reject rollback --version "$beta"
curl() { return 22; }
reject rollback --version "$beta"
echo 'Installer checks passed.'
