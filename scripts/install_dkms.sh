#!/usr/bin/env bash
#
# install_dkms.sh - tcp-brutal dkms module install script
# Try `install_dkms.sh --help` for usage.
#
# SPDX-License-Identifier: MIT
# Copyright (c) 2023 The Hysteria Project
#

set -e


###
# SCRIPT CONFIGURATION
###

# Command line arguments of this script
SCRIPT_ARGS=("$@")

# Initial URL & command of one-click script (for usage & logging)
# TODO: change the link to real
SCRIPT_INITIATOR_URL="https://raw.githubusercontent.com/uyo8os/tcp-brutal/master/scripts/install_dkms.sh"
SCRIPT_INITIATOR_COMMAND="bash <(curl -fsSL $SCRIPT_INITIATOR_URL)"

# URL of GitHub
REPO_URL="https://github.com/uyo8os/tcp-brutal"

RELEASE_API="https://api.github.com/repos/uyo8os/tcp-brutal/releases/latest"

# curl command line flags.
# To using a proxy, please specify ALL_PROXY in the environ variable, such like:
# export ALL_PROXY=socks5h://192.0.2.1:1080
CURL_FLAGS=(-L -f -q --retry 5 --retry-delay 10 --retry-max-time 60)

DKMS_MODULE_NAME="tcp-brutal"
KERNEL_MODULE_NAME="brutal"

# The rule management tool, built from the DKMS source tree at install time
BRUTALCTL_PATH="/usr/local/bin/brutalctl"

# tcp-brutal v2.0.0 and later require this kernel version or later
V2_MIN_KERNEL_VERSION="5.10"


###
# AUTO DETECTED GLOBAL VARIABLE
###

# Package manager
PACKAGE_MANAGEMENT_INSTALL="${PACKAGE_MANAGEMENT_INSTALL:-}"


###
# COMMAND REPLACEMENT & UTILITIES
###

has_command() {
  local _command=$1

  type -P "$_command" > /dev/null 2>&1
}

curl() {
  command curl "${CURL_FLAGS[@]}" "$@"
}

mktemp() {
  command mktemp "$@" "/tmp/brutalinst.XXXXXXXXXX"
}

# Colors are optional: without a terminal (no $TERM, or TERM=dumb) tput fails,
# which would kill the script under set -e.
tput() {
  if has_command tput && [[ -n "$TERM" ]]; then
    command tput "$@" 2>/dev/null || true
  fi
}

tred="$(tput setaf 1)"
tgreen="$(tput setaf 2)"
tyellow="$(tput setaf 3)"
tblue="$(tput setaf 4)"
taoi="$(tput setaf 6)"
tbold="$(tput bold)"
treset="$(tput sgr0)"

is_run_from_fd() {
  has_prefix "$0" "/dev/" || has_prefix "$0" "/proc/"
}

script_name() {
  local _keep_dirname="$1"

  if is_run_from_fd; then
    echo "$SCRIPT_INITIATOR_COMMAND"
    return
  fi

  if ! has_prefix "$0" "." && [[ -z "$_keep_dirname" ]]; then
    basename "$0"
    return
  fi
  echo "$0"
}

note() {
  local _msg="$1"

  echo -e "$(script_name): ${tbold}note: $_msg${treset}"
}

warning() {
  local _msg="$1"

  echo -e "$(script_name): ${tyellow}warning: $_msg${treset}"
}

error() {
  local _msg="$1"

  echo -e "$(script_name): ${tred}error: $_msg${treset}"
}

has_prefix() {
    local _s="$1"
    local _prefix="$2"

    if [[ -z "$_prefix" ]]; then
        return 0
    fi

    if [[ -z "$_s" ]]; then
        return 1
    fi

    [[ "x$_s" != "x${_s#"$_prefix"}" ]]
}

show_argument_error_and_exit() {
  local _error_msg="$1"

  error "$_error_msg"
  echo "Try \"$(script_name) --help\" for usage." >&2
  exit 22
}

exec_sudo() {
  # exec sudo with configurable environ preserved.
  local _saved_ifs="$IFS"
  IFS=$'\n'
  local _preserved_env=(
    $(env | grep "^PACKAGE_MANAGEMENT_INSTALL=" || true)
    $(env | grep "^FORCE_\w*=" || true)
  )
  IFS="$_saved_ifs"

  exec sudo env \
    "${_preserved_env[@]}" \
    "$@"
}

detect_package_manager() {
  if [[ -n "$PACKAGE_MANAGEMENT_INSTALL" ]]; then
    return 0
  fi

  if has_command apt; then
    apt update
    PACKAGE_MANAGEMENT_INSTALL='apt -y --no-install-recommends install'
    return 0
  fi

  if has_command dnf; then
    PACKAGE_MANAGEMENT_INSTALL='dnf -y install'
    return 0
  fi

  if has_command yum; then
    PACKAGE_MANAGEMENT_INSTALL='yum -y install'
    return 0
  fi

  if has_command zypper; then
    PACKAGE_MANAGEMENT_INSTALL='zypper install -y'
    return 0
  fi

  if has_command pacman; then
    PACKAGE_MANAGEMENT_INSTALL='pacman -Syu --noconfirm'
    return 0
  fi

  return 1
}

install_software() {
  local _package_name="$1"

  if ! detect_package_manager; then
    error "Supported package manager is not detected, please install the following package manually:"
    echo
    echo -e "\t* $_package_name"
    echo
    exit 65
  fi

  echo "Installing missing dependence '$_package_name' with '$PACKAGE_MANAGEMENT_INSTALL' ... "
  if $PACKAGE_MANAGEMENT_INSTALL "$_package_name"; then
    echo "ok"
  else
    error "Cannot install '$_package_name' with detected package manager, please install it manually."
    exit 65
  fi
}

# Debian's cloud and generic kernels use different image/header pairs.
# Only offer a replacement when both metapackages select the same newer ABI.
debian_kernel_upgrade() {
  local running=$1 arch flavour deps target reply
  local -a packages
  arch=$(dpkg --print-architecture) || exit 65
  warning "No APT candidate for linux-headers-$running."
  if [[ $running =~ ^[0-9]+\.[0-9]+\.[0-9]+(\+deb[0-9]+(\.[0-9]+)?|-[0-9]+)-(cloud-)?(amd64|arm64)$ &&
        $running == *-"$arch" ]]; then
    flavour="${BASH_REMATCH[3]}$arch"
  else
    error "Unknown kernel flavour. Install matching headers from your kernel provider."
    exit 65
  fi
  packages=("linux-image-$flavour" "linux-headers-$flavour")
  deps=$(LC_ALL=C apt-cache depends "${packages[@]}") || exit 65
  target=$(awk '$1 == "Depends:" && $2 ~ /^linux-image-[0-9]/ {sub(/^linux-image-/,"",$2); print $2}' <<< "$deps")
  if [[ ! $target =~ ^[0-9][a-zA-Z0-9.+-]*$ || $target != *-"$flavour" ]] ||
     ! grep -Fxq "  Depends: linux-headers-$target" <<< "$deps" ||
     ! dpkg --compare-versions "$target" gt "$running"; then
    error "No matching newer Debian kernel and headers found. Check APT sources or install headers manually."
    exit 65
  fi

  if [[ ! -s /boot/vmlinuz-$target || ! -f /lib/modules/$target/build/Makefile ]]; then
    note "Running kernel $running. Proposed kernel $target."
    note "Install ${packages[*]} with build-essential and dkms. This updates boot files. No automatic reboot."
    if [[ ! -t 0 ]] || ! read -r -p "Upgrade kernel and install headers? [y/N] " reply ||
       [[ ! $reply =~ ^([yY]|[yY][eE][sS])$ ]]; then
      warning "Kernel upgrade not approved. Run interactively to confirm or install matching headers manually."
      exit 65
    fi
    NEEDRESTART_MODE=l apt-get -y --no-install-recommends --no-remove install "${packages[@]}" build-essential dkms ||
      { error "Kernel installation failed. Check APT output before retrying."; exit 65; }
    if [[ ! -s /boot/vmlinuz-$target || ! -f /lib/modules/$target/build/Makefile ]]; then
      error "Cannot verify kernel $target and its headers. Check the packages before rebooting."
      exit 65
    fi
  fi
  note "Kernel $target and matching headers are installed. TCP Brutal installation is paused."
  note "Manually reboot into $target when ready, verify with uname -r, then repeat the original command."
  exit 75
}

install_debian_headers() {
  local running=$1 policy
  if ! apt-get update --error-on=any; then
    error "Cannot refresh APT indexes. Check network and repositories, then retry."
    exit 65
  fi
  policy=$(LC_ALL=C apt-cache policy "linux-headers-$running") || exit 65
  if ! grep -Eq '^[[:space:]]*Candidate: [0-9]' <<< "$policy"; then
    debian_kernel_upgrade "$running"
  fi
  apt-get -y --no-install-recommends --no-remove install "linux-headers-$running" build-essential dkms ||
    { error "Cannot install build dependencies for $running. Check APT output."; exit 65; }
}

install_linux_headers() {
  local _kernel_ver="$(uname -r)"

  echo "Try to install linux-headers for $_kernel_ver ... "

  if has_command pacman; then
    local _kernel_img="/lib/modules/$_kernel_ver/vmlinuz"
    if [[ ! -f "$_kernel_img" ]]; then
      error "Kernel image does not exist."
      note "If you are using a kernel installed by pacman, this usually caused by system upgrading without reboot."
      note "Please reboot your server and try again."
      return 2
    fi
    local _kernel_pkg=$(pacman -Qoq "$_kernel_img")
    if [[ -z "$_kernel_pkg" ]]; then
      error "Failed to detect kernel package."
      warning "It seems like you are NOT using a kernel that installed by pacman."
      return 2
    fi
    install_software "$_kernel_pkg-headers"
  elif has_command apt; then
    if [[ -z $PACKAGE_MANAGEMENT_INSTALL ]] && grep -Eq '^ID="?debian"?$' /etc/os-release; then
      install_debian_headers "$_kernel_ver"
    else
      install_software "linux-headers-$_kernel_ver"
    fi
  elif has_command dnf || has_command yum; then
    install_software "kernel-devel-$_kernel_ver"
  else
    # unsupported
    error "Automatically linux headers installing is currently not supported on this distribution."
    return 1
  fi
}

rerun_with_sudo() {
  if ! has_command sudo; then
    return 13
  fi

  local _target_script

  if is_run_from_fd; then
    local _tmp_script="$(mktemp)"
    chmod +x "$_tmp_script"

    if has_command curl; then
      curl -fsSL -o "$_tmp_script" "$SCRIPT_INITIATOR_URL"
    elif has_command wget; then
      wget -O "$_tmp_script" "$SCRIPT_INITIATOR_URL"
    else
      return 127
    fi

    _target_script="$_tmp_script"
  else
    _target_script="$0"
  fi

  note "Re-running this script with sudo."
  exec_sudo "$_target_script" "${SCRIPT_ARGS[@]}"
}

check_permission() {
  if [[ "$UID" -eq '0' ]]; then
    return
  fi

  note "The user running this script is not root."

  if ! rerun_with_sudo; then
    error "Please manually switch to root and run this script again."
    echo
    echo -e "\t${tred}sudo -H bash${treset}"
    echo -e "\t${tred}$(script_name "1")${treset}"
    echo
    exit 13
  fi
}

check_environment_operating_system() {
  if [[ "x$(uname)" == "xLinux" ]]; then
    return
  fi

  error "This script only supports Linux."
  exit 95
}

check_environment_curl() {
  if has_command curl; then
    return
  fi

  install_software curl
}

check_environment_grep() {
  if has_command grep; then
    return
  fi

  install_software grep
}

check_environment_dkms() {
  if has_command dkms; then
    return
  fi

  install_software dkms
}

is_linux_headers_installed() {
  test -f "/lib/modules/$(uname -r)/build/Makefile"
}

is_archlinux() {
  test -f "/etc/arch-release"
}


check_linux_headers() {
  echo -n "Checking linux-headers ... "
  if is_linux_headers_installed; then
    echo "ok"
  else
    echo "not installed"
    if ! install_linux_headers || ! is_linux_headers_installed; then
      error "Missing usable headers for $(uname -r). Cannot build TCP Brutal."
      exit 65
    fi
  fi
}

# A clang-built kernel (CONFIG_CC_IS_CLANG) needs clang, lld and llvm to build modules
is_clang_kernel() {
  local _build="/lib/modules/$(uname -r)/build"
  local _config

  for _config in "$_build/include/config/auto.conf" "$_build/.config" "/boot/config-$(uname -r)"; do
    if [[ -f "$_config" ]]; then
      if grep -q '^CONFIG_CC_IS_CLANG=y' "$_config"; then
        return 0
      fi
      return 1
    fi
  done
  return 1
}

check_llvm_toolchain() {
  if ! is_clang_kernel; then
    return
  fi
  echo -n "Checking LLVM toolchain (kernel built with clang) ... "
  if has_command clang && has_command ld.lld && has_command llvm-objcopy; then
    echo "ok"
    return
  fi
  echo "not installed"
  install_software clang
  install_software lld
  install_software llvm
}

check_environment() {
  check_environment_operating_system
  check_environment_grep
  case "$1" in
    uninstall|remove|check|status|load|reload|unload) ;;
    *) check_linux_headers ;;
  esac
  check_environment_curl
  check_environment_dkms
}

vercmp_segment() {
  local _lhs="$1"
  local _rhs="$2"

  if [[ "x$_lhs" == "x$_rhs" ]]; then
    echo 0
    return
  fi
  if [[ -z "$_lhs" ]]; then
    echo -1
    return
  fi
  if [[ -z "$_rhs" ]]; then
    echo 1
    return
  fi

  local _lhs_num="${_lhs//[A-Za-z]*/}"
  local _rhs_num="${_rhs//[A-Za-z]*/}"

  if [[ "x$_lhs_num" == "x$_rhs_num" ]]; then
    echo 0
    return
  fi
  if [[ -z "$_lhs_num" ]]; then
    echo -1
    return
  fi
  if [[ -z "$_rhs_num" ]]; then
    echo 1
    return
  fi
  local _numcmp=$(($_lhs_num - $_rhs_num))
  if [[ "$_numcmp" -ne 0 ]]; then
    echo "$_numcmp"
    return
  fi

  local _lhs_suffix="${_lhs#"$_lhs_num"}"
  local _rhs_suffix="${_rhs#"$_rhs_num"}"

  if [[ "x$_lhs_suffix" == "x$_rhs_suffix" ]]; then
    echo 0
    return
  fi
  if [[ -z "$_lhs_suffix" ]]; then
    echo 1
    return
  fi
  if [[ -z "$_rhs_suffix" ]]; then
    echo -1
    return
  fi
  if [[ "$_lhs_suffix" < "$_rhs_suffix" ]]; then
    echo -1
    return
  fi
  echo 1
}

vercmp() {
  # A stable release follows every beta of the same base version.
  if [[ $1 == *-beta.* || $2 == *-beta.* ]]; then
    local base_cmp
    base_cmp=$(vercmp "${1%%-beta.*}" "${2%%-beta.*}")
    if [[ $base_cmp != 0 ]]; then echo "$base_cmp"
    elif [[ $1 != *-beta.* ]]; then echo 1
    elif [[ $2 != *-beta.* ]]; then echo -1
    else vercmp_segment "${1##*.}" "${2##*.}"
    fi
    return
  fi
  local _lhs=${1#v}
  local _rhs=${2#v}

  while [[ -n "$_lhs" && -n "$_rhs" ]]; do
    local _clhs="${_lhs/.*/}"
    local _crhs="${_rhs/.*/}"

    local _segcmp="$(vercmp_segment "$_clhs" "$_crhs")"
    if [[ "$_segcmp" -ne 0 ]]; then
      echo "$_segcmp"
      return
    fi

    _lhs="${_lhs#"$_clhs"}"
    _lhs="${_lhs#.}"
    _rhs="${_rhs#"$_crhs"}"
    _rhs="${_rhs#.}"
  done

  if [[ "x$_lhs" == "x$_rhs" ]]; then
    echo 0
    return
  fi

  if [[ -z "$_lhs" ]]; then
    echo -1
    return
  fi

  if [[ -z "$_rhs" ]]; then
    echo 1
    return
  fi

  return
}

kernel_version() {
  # e.g. 5.10.0-8-amd64 -> 5.10.0
  uname -r | grep -oE '^[0-9]+\.[0-9]+(\.[0-9]+)?'
}

check_kernel_version() {
  local _version="$1"

  if [[ "$(vercmp "$_version" "v2.0.0")" -lt "0" ]]; then
    return
  fi
  if [[ "$(vercmp "$(kernel_version)" "$V2_MIN_KERNEL_VERSION")" -ge "0" ]]; then
    return
  fi

  error "tcp-brutal $_version requires Linux $V2_MIN_KERNEL_VERSION or later, but this system is running $(uname -r)."
  exit 95
}


###
# ARGUMENTS PARSER
###

show_usage_and_exit() {
  echo
  echo -e "\t${tbold}$(script_name)${treset} - tcp-brutal dkms install script"
  echo
  echo -e "Usage:"
  echo
  echo -e "${tbold}Install tcp-brutal${treset} (the kernel module, and brutalctl to $BRUTALCTL_PATH)"
  echo -e "\t$(script_name) [install] [ -f | -l <file> | --version <version> ]"
  echo -e "Options:"
  echo -e "\t$(script_name) upgrade [--version vX.Y.Z]"
  echo -e "\t$(script_name) rollback --version vX.Y.Z"
  echo -e "\tUse vX.Y.Z-beta.N to explicitly select a prerelease."
  echo -e "\t--sha256 <digest>\tVerify a local archive against a trusted SHA256."
  echo -e "\t-f, --force\tForce re-install latest or specified version even if it has been installed."
  echo -e "\t-l, --local <file>\tInstall specified DKMS tarball instead of download it."
  echo -e "\t--version <version>\tInstall specified version instead of the latest."
  echo
  echo -e "${tbold}Uninstall tcp-brutal${treset}"
  echo -e "\t$(script_name) uninstall"
  echo
  echo -e "${tbold}Check for the status & update${treset}"
  echo -e "\t$(script_name) check"
  echo
  echo -e "${tbold}Reload / Unload tcp-brutal kernel module${treset}"
  echo -e "\t$(script_name) [re]load"
  echo -e "\t$(script_name) unload"
  echo
  echo -e "${tbold}Show this help${treset}"
  echo -e "\t$(script_name) help"
  exit 0
}

check_show_usage_and_exit() {
  case "$1" in
    "help")
      show_usage_and_exit
      ;;
  esac

  # if '-h' or '--help' appear in arguments in any position,
  # display help and exit
  while [[ "$#" -gt '0' ]]; do
    case "$1" in
      '--help' | '-h')
        show_usage_and_exit
        ;;
    esac
    shift
  done
}


###
# DKMS
###

dkms_get_installed_versions() {
  local _module="$1"

  local _dkms_moddir="/var/lib/dkms/$_module"

  if [[ ! -d "$_dkms_moddir" ]]; then
    return
  fi

  for file in $(command ls "$_dkms_moddir/"); do
    if [[ -L "$_dkms_moddir/$file" ]]; then
      # ignore kernel-* symlinks
      continue
    fi
    echo "v$file"
  done
}

dkms_remove_modules() {
  local _module="$1"
  local version
  local -a _versions_to_remove
  mapfile -t _versions_to_remove < <(dkms_get_installed_versions "$_module")
  for version in "${_versions_to_remove[@]}"; do
    local _dkms_version="${version#v}"

    echo -n "Removing DKMS module $_module/$_dkms_version ... "
    if dkms remove "$_module/$_dkms_version" --all > /dev/null; then
      echo "ok"
    else
      # suppress dkms remove failed, shall not to be a problem
      continue
    fi
    echo -n "Cleaning DKMS module source /usr/src/$_module-$_dkms_version ... "
    if rm -rf "/usr/src/$_module-$_dkms_version"; then
      echo "ok"
    else
      # also suppress this
      continue
    fi
  done
}

dkms_install_tarball() {
  local path="/usr/src/$DKMS_MODULE_NAME-${2#v}"
  mkdir -p "$path"
  tar xzf "$1" --strip-components=2 -C "$path"
  dkms add "$DKMS_MODULE_NAME/${2#v}"
  dkms install "$DKMS_MODULE_NAME/${2#v}" -k "$(uname -r)"
}

# brutalctl is a user-space program and needs the C library headers. Unlike
# the kernel module, which only needs linux-headers, and unlike the compiler
# itself, they are not pulled in by dkms (e.g. apt --no-install-recommends).
install_libc_headers() {
  local _cc="$1"
  local _package

  if echo '#include <errno.h>' | "$_cc" -E -x c - >/dev/null 2>&1; then
    return 0
  fi
  if has_command apt; then
    _package="libc6-dev"
  elif has_command dnf || has_command yum || has_command zypper; then
    _package="glibc-devel"
  else
    return 1
  fi
  echo "Installing missing dependence '$_package' ... "
  detect_package_manager && $PACKAGE_MANAGEMENT_INSTALL "$_package"
}

# Kernel headers may pull in only a versioned compiler (e.g. gcc-14 on Debian
# 13) or clang (clang-built kernels), without the cc and gcc commands.
find_c_compiler() {
  local _cc

  for _cc in cc gcc $(compgen -c gcc- | grep -E '^gcc-[0-9]+$' | sort -Vru) clang; do
    if has_command "$_cc"; then
      echo "$_cc"
      return 0
    fi
  done
  return 1
}

brutalctl_install() {
  local _version="$(dkms_get_installed_versions "$DKMS_MODULE_NAME" | head -1)"
  local _source="/usr/src/$DKMS_MODULE_NAME-${_version#v}/tools/brutalctl.c"
  local _cc

  if [[ ! -f "$_source" ]]; then
    echo "Installing brutalctl to $BRUTALCTL_PATH ... skipped (not part of $_version)"
    return
  fi
  if ! _cc="$(find_c_compiler)"; then
    echo "Installing missing dependence 'gcc' ... "
    detect_package_manager && $PACKAGE_MANAGEMENT_INSTALL gcc
    if ! _cc="$(find_c_compiler)"; then
      warning "No C compiler found, brutalctl is not installed. The kernel module is not affected."
      return
    fi
  fi
  install_libc_headers "$_cc" || true
  echo -n "Installing brutalctl to $BRUTALCTL_PATH ... "
  if "$_cc" -O2 -Wall -o "$BRUTALCTL_PATH" "$_source"; then
    echo "ok"
  else
    warning "Failed to build brutalctl, the kernel module is not affected."
  fi
}

brutalctl_uninstall() {
  if [[ -f "$BRUTALCTL_PATH" ]]; then
    echo -n "Removing $BRUTALCTL_PATH ... "
    rm -f "$BRUTALCTL_PATH" && echo "ok"
  fi
}


###
# Kernel modules
###

kmod_is_loaded() {
  local _module="$1"

  lsmod | grep -qP '\b'"$_module"'\b'
}

kmod_load_if_unloaded() {
  local _module="$1"

  if ! kmod_is_loaded "$_module"; then
    echo -n "Loading kernel module $_module ... "
    if modprobe "$_module"; then
      echo "ok"
    else
      error "Failed to load kernel module, kernel module might not be installed successfully."
      return 1
    fi
  fi
}

kmod_unload_if_loaded() {
  local _module="$1"

  if kmod_is_loaded "$_module"; then
    echo -n "Unloading kernel module $_module ... "
    if rmmod "$_module"; then
      echo "ok"
    else
      error "Failed to unload kernel module, kernel module might be occupied by other process."
      error "Try to stop all related proxy service, or simply reboot your server and try again."
      return 1
    fi
  fi
}

kmod_setup_autoload() {
  local _module="$1"

  echo -n "Enabling auto load kernel module $_module on system boot ... "
  if mkdir -p /etc/modules-load.d && echo "$_module" > "/etc/modules-load.d/$_module.conf"; then
    echo "ok"
  else
    warning "Failed to enable auto load $_module on system boot."
  fi
}

kmod_unsetup_autoload() {
  local _module="$1"

  echo -n "Disabling auto load kernel module $_module on system boot ... "
  if rm -f "/etc/modules-load.d/$_module.conf"; then
    echo "ok"
  else
    warning "Failed to disable auto load $_module on system boot."
  fi
}

###
# API
###

get_latest_version() {
  local _json _tag
  if ! _json=$(curl -fsSL "$RELEASE_API"); then
    error "Cannot query $REPO_URL/releases/latest. Check for a published release or use --local." >&2
    return 11
  fi
  _tag=$(printf '%s\n' "$_json" | sed -nE 's/.*"tag_name"[[:space:]]*:[[:space:]]*"(v[0-9]+\.[0-9]+\.[0-9]+)".*/\1/p' | head -1)
  [[ -n "$_tag" ]] || return 11
  echo "$_tag"
}

download_dkms_tarball() {
  local url="$REPO_URL/releases/download/$1" dest="$2" digest
  local name=tcp-brutal.dkms.tar.gz
  curl -fsSL "$url/hashes.txt" -o "$dest.hashes" || return 11
  # Accept the original build/ prefix too. Never follow paths from the manifest.
  digest=$(awk '$2=="tcp-brutal.dkms.tar.gz" || $2=="build/tcp-brutal.dkms.tar.gz" {
    if (NF != 2 || ++n > 1) exit 1
    print $1
  } END { if (n != 1) exit 1 }' "$dest.hashes") || return 11
  [[ $digest =~ ^[[:xdigit:]]{64}$ ]] || return 11
  curl -fsSL "$url/$name" -o "$dest" || return 11
  printf '%s  %s\n' "$digest" "$dest" | sha256sum -c - || return 11
}

archive_version() {
  local conf version
  conf=$(tar -xOf "$1" ./dkms_source_tree/dkms.conf) || return 1
  grep -Fxq 'PACKAGE_NAME="tcp-brutal"' <<< "$conf" || return 1
  version=$(sed -nE 's/^PACKAGE_VERSION="([^"]+)"$/\1/p' <<< "$conf")
  [[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+(-beta\.[1-9][0-9]*|\.r[0-9]+\.[a-f0-9]+)?$ ]] || return 1
  echo "v$version"
}

preflight_build() {
  local dir=$2
  tar xzf "$1" -C "$dir" || return 1
  (cd "$dir/dkms_source_tree" && make && test -s brutal.ko)
}


###
# ENTRY
###

perform_install() (
  set -e
  local mode=$1 version="" file="" digest="" force="" installed cmp dir archive actual
  shift
  while (( $# )); do
    case "$1" in
      -f|--force) force=1 ;;
      -l|--local|--version|--sha256)
        [[ -n $2 && $2 != -* ]] || show_argument_error_and_exit "Missing value for $1"
        case "$1" in
          -l|--local) file=$2 ;;
          --version) version=$2 ;;
          --sha256) digest=$2 ;;
        esac
        shift ;;
      *) show_argument_error_and_exit "Unknown argument $1" ;;
    esac
    shift
  done
  if [[ -n $file && ( -n $version || $mode != install ) || -n $digest && -z $file ]]; then
    show_argument_error_and_exit "Use install --local FILE [--sha256 HASH] separately."
  fi
  if [[ $mode == rollback && -z $version ]]; then
    show_argument_error_and_exit "rollback requires --version vX.Y.Z"
  fi

  installed=$(dkms_get_installed_versions "$DKMS_MODULE_NAME")
  if [[ $installed == *$'\n'* ]]; then
    error "Multiple DKMS versions found. Resolve them before switching."
    return 1
  fi
  if [[ $mode != install && -z $installed ]]; then
    error "No installed version found. Use install first."
    return 1
  fi

  dir=$(mktemp -d)
  trap 'rm -rf -- "$dir"' EXIT
  archive="$dir/package.tar.gz"
  if [[ -n $file ]]; then
    cp -- "$file" "$archive"
    if [[ -n $digest ]]; then
      [[ $digest =~ ^[[:xdigit:]]{64}$ ]] || return 11
      printf '%s  %s\n' "$digest" "$archive" | sha256sum -c -
    else
      warning "Local package without --sha256. Only use trusted files."
    fi
    version=$(archive_version "$archive")
  else
    if [[ -z $version ]]; then
      version=$(get_latest_version)
    fi
    [[ $version =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-beta\.[1-9][0-9]*)?$ ]] ||
      show_argument_error_and_exit "Expected vX.Y.Z or vX.Y.Z-beta.N"
    cmp=$(vercmp "$installed" "$version")
    if [[ $mode == rollback && $cmp -le 0 || $mode == upgrade && $cmp -gt 0 ]]; then
      error "Invalid $mode from $installed to $version"
      return 1
    fi
    if [[ $cmp -gt 0 && $mode != rollback ]]; then
      error "Use rollback --version $version to downgrade $installed."
      return 1
    fi
    if [[ $cmp -eq 0 && -z $force ]]; then
      kmod_load_if_unloaded "$KERNEL_MODULE_NAME"
      echo "$installed is already installed."
      return 0
    fi
    download_dkms_tarball "$version" "$archive" || {
      error "Download or SHA256 validation failed for $version."
      return 11
    }
    actual=$(archive_version "$archive")
    [[ $actual == "$version" ]] || { error "Expected $version, got $actual"; return 11; }
  fi

  check_kernel_version "$version"
  check_llvm_toolchain
  preflight_build "$archive" "$dir"
  # Keep the installed tree until the new package compiles and the module is idle.
  kmod_unload_if_loaded "$KERNEL_MODULE_NAME"
  if [[ -n $installed ]]; then
    dkms_remove_modules "$DKMS_MODULE_NAME"
    [[ -z $(dkms_get_installed_versions "$DKMS_MODULE_NAME") ]] || return 1
  fi
  dkms_install_tarball "$archive" "$version"
  kmod_load_if_unloaded "$KERNEL_MODULE_NAME"
  brutalctl_install
  kmod_setup_autoload "$KERNEL_MODULE_NAME"
  echo "Installed and loaded tcp-brutal $version."
)

perform_uninstall() {
  while [[ "$#" -gt '0' ]]; do
    case "$1" in
      *)
        show_argument_error_and_exit "Unrecognized option '$1' for subcommand 'uninstall'."
        ;;
    esac
    shift
  done

  kmod_unsetup_autoload "$KERNEL_MODULE_NAME"

  dkms_remove_modules "$DKMS_MODULE_NAME"

  brutalctl_uninstall

  if ! kmod_unload_if_loaded "$KERNEL_MODULE_NAME"; then
    warning "tcp-brutal is successfully uninstall from your server, but failed to unload from the kernel."
    warning "Please reboot your system to unload it from the kernel."
    exit 0
  fi

  echo
  echo -e "${tbold}Congratulation! tcp-brutal has been successfully uninstalled and unloaded."
}

perform_check() {
  while [[ "$#" -gt '0' ]]; do
    case "$1" in
      *)
        show_argument_error_and_exit "Unrecognized option '$1' for subcommand 'check'."
        ;;
    esac
    shift
  done

  echo -n "Checking kernel module ... "
  if kmod_is_loaded "$KERNEL_MODULE_NAME"; then
    echo "loaded, version $(cat "/sys/module/$KERNEL_MODULE_NAME/version" 2> /dev/null || echo unknown)"
  else
    echo "not loaded"
  fi

  echo -n "Checking installed version ... "
  local _installed_versions=($(dkms_get_installed_versions "$DKMS_MODULE_NAME"))
  if [[ "${#_installed_versions[@]}" -eq "0" ]]; then
    echo "not installed"
  elif [[ "${#_installed_versions[@]}" -eq "1" ]]; then
    echo "${_installed_versions[0]}"
  else
    echo "multiple version installed"
    for version in "${_installed_versions[@]}"; do
      echo -e "\tFound $version"
    done
  fi

  echo -n "Checking latest version ... "
  local _latest_version
  _latest_version=$(get_latest_version) || return 11
  if [[ -n "$_latest_version" ]]; then
    echo "$_latest_version"
  fi
}

perform_reload() {
  while [[ "$#" -gt '0' ]]; do
    case "$1" in
      *)
        show_argument_error_and_exit "Unrecognized option '$1' for subcommand 'reload'."
        ;;
    esac
    shift
  done

  kmod_unload_if_loaded "$KERNEL_MODULE_NAME"
  kmod_load_if_unloaded "$KERNEL_MODULE_NAME"
}

perform_unload() {
  while [[ "$#" -gt '0' ]]; do
    case "$1" in
      *)
        show_argument_error_and_exit "Unrecognized option '$1' for subcommand 'unload'."
        ;;
    esac
    shift
  done

  kmod_unload_if_loaded "$KERNEL_MODULE_NAME"
}

main() {
  check_show_usage_and_exit "$@"

  check_permission
  check_environment "$@"

  case "$1" in
    install|upgrade|rollback)
      perform_install "$@"
      ;;
    "uninstall" | "remove")
      shift
      perform_uninstall "$@"
      ;;
    "check" | "status")
      shift
      perform_check "$@"
      ;;
    "load" | "reload")
      shift
      perform_reload "$@"
      ;;
    "unload")
      shift
      perform_unload "$@"
      ;;
    *)
      # default action
      perform_install install "$@"
      ;;
  esac
}

main "$@"

# vim:set ft=bash ts=2 sw=2 sts=2 et:
