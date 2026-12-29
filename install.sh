#!/usr/bin/env bash
# Made with Open Code (AI) for the world
set -euo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${PREFIX:-/usr}"
DESTDIR="${DESTDIR:-}"

LIBDIR="$DESTDIR$PREFIX/lib/drivemounter"
BINDIR="$DESTDIR$PREFIX/bin"
UNITDIR="$DESTDIR$PREFIX/lib/systemd/system"
APPDIR="$DESTDIR$PREFIX/share/applications"
DATADIR="$DESTDIR$PREFIX/share/drivemounter"
DOCDIR="$DESTDIR$PREFIX/share/doc/drivemounter"

if [ -z "$DESTDIR" ] && [ "$(id -u)" -ne 0 ]; then
    printf 'install: root permissions are required (run with sudo).\n' >&2
    exit 1
fi

# ---------------------------------------------------------------------------
#  Dependency check: the mount helpers for SMB, NFS, WebDAV and SFTP.
#  The packages (deb/rpm/arch) pull them in via their dependency lists;
#  a source install checks them here and installs what is missing with
#  the detected package manager. A failed install only warns – the other
#  drive types keep working.
# ---------------------------------------------------------------------------
ensure_mount_tools() {
    local mgr
    mgr=""
    if command -v apt-get >/dev/null 2>&1; then mgr=apt
    elif command -v dnf >/dev/null 2>&1; then mgr=dnf
    elif command -v yum >/dev/null 2>&1; then mgr=yum
    elif command -v pacman >/dev/null 2>&1; then mgr=pacman
    elif command -v zypper >/dev/null 2>&1; then mgr=zypper
    fi

    if [ -z "$mgr" ]; then
        printf 'warning: no supported package manager found (apt/dnf/yum/pacman/zypper).\n' >&2
        printf '         Please install cifs-utils, nfs-common (or nfs-utils), davfs2 and sshfs yourself.\n' >&2
        return 0
    fi

    local missing=()
    local have_cifs=0 have_nfs=0 have_davfs=0 have_sshfs=0
    command -v mount.cifs >/dev/null 2>&1 && have_cifs=1
    { command -v mount.nfs >/dev/null 2>&1 || command -v mount.nfs4 >/dev/null 2>&1; } && have_nfs=1
    command -v mount.davfs >/dev/null 2>&1 && have_davfs=1
    command -v sshfs >/dev/null 2>&1 && have_sshfs=1

    [ "$have_cifs" -eq 1 ]  || missing+=("cifs")
    [ "$have_nfs" -eq 1 ]   || missing+=("nfs")
    [ "$have_davfs" -eq 1 ] || missing+=("davfs")
    [ "$have_sshfs" -eq 1 ] || missing+=("sshfs")

    if [ "${#missing[@]}" -eq 0 ]; then
        printf 'Mount helpers (SMB, NFS, WebDAV, SFTP): all present.\n'
        return 0
    fi

    printf 'Missing mount helpers: %s\n' "${missing[*]}"
    printf 'Installing them with %s ...\n' "$mgr"

    local pkgs=() p
    for p in "${missing[@]}"; do
        case "$mgr:$p" in
            apt:cifs)   pkgs+=(cifs-utils) ;;
            apt:nfs)    pkgs+=(nfs-common) ;;
            apt:davfs)  pkgs+=(davfs2) ;;
            apt:sshfs)  pkgs+=(sshfs) ;;
            dnf:cifs|yum:cifs)   pkgs+=(cifs-utils) ;;
            dnf:nfs|yum:nfs)     pkgs+=(nfs-utils) ;;
            dnf:davfs|yum:davfs) pkgs+=(davfs2) ;;
            dnf:sshfs|yum:sshfs) pkgs+=(fuse-sshfs) ;;
            pacman:cifs)  pkgs+=(cifs-utils) ;;
            pacman:nfs)   pkgs+=(nfs-utils) ;;
            pacman:davfs) pkgs+=(davfs2) ;;
            pacman:sshfs) pkgs+=(sshfs) ;;
            zypper:cifs)  pkgs+=(cifs-utils) ;;
            zypper:nfs)   pkgs+=(nfs-client) ;;
            zypper:davfs) pkgs+=(davfs2) ;;
            zypper:sshfs) pkgs+=(sshfs) ;;
        esac
    done

    case "$mgr" in
        apt)
            if ! DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${pkgs[@]}" >/dev/null 2>&1; then
                apt-get update >/dev/null 2>&1 || true
                DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${pkgs[@]}" || true
            fi ;;
        dnf)  dnf install -y "${pkgs[@]}" || true ;;
        yum)  yum install -y "${pkgs[@]}" || true ;;
        pacman)
            if ! pacman -Sy --noconfirm --needed "${pkgs[@]}"; then
                printf 'warning: pacman could not install: %s\n' "${pkgs[*]}" >&2
            fi ;;
        zypper) zypper --non-interactive install "${pkgs[@]}" || true ;;
    esac

    # Re-check and report what is still missing (only a warning).
    local still=0
    command -v mount.cifs >/dev/null 2>&1 || { printf 'warning: mount.cifs is still missing (SMB drives will not mount).\n' >&2; still=1; }
    { command -v mount.nfs >/dev/null 2>&1 || command -v mount.nfs4 >/dev/null 2>&1; } || { printf 'warning: mount.nfs is still missing (NFS drives will not mount).\n' >&2; still=1; }
    command -v mount.davfs >/dev/null 2>&1 || { printf 'warning: mount.davfs is still missing (WebDAV drives will not mount).\n' >&2; still=1; }
    command -v sshfs >/dev/null 2>&1 || { printf 'warning: sshfs is still missing (SFTP drives will not mount).\n' >&2; still=1; }
    [ "$still" -eq 0 ] && printf 'Mount helpers installed successfully.\n'
    return 0
}

# ---------------------------------------------------------------------------
#  ZFS for the RAID manager: installed by default together with the
#  program (best effort - some distributions do not carry ZFS in their
#  default repositories; that is only reported, never fatal).
# ---------------------------------------------------------------------------
ensure_zfs() {
    if command -v zpool >/dev/null 2>&1; then
        printf 'ZFS (RAID manager): already present.\n'
        return 0
    fi

    local mgr
    mgr=""
    if command -v apt-get >/dev/null 2>&1; then mgr=apt
    elif command -v dnf >/dev/null 2>&1; then mgr=dnf
    elif command -v yum >/dev/null 2>&1; then mgr=yum
    elif command -v pacman >/dev/null 2>&1; then mgr=pacman
    elif command -v zypper >/dev/null 2>&1; then mgr=zypper
    fi
    if [ -z "$mgr" ]; then
        printf 'warning: no supported package manager found - ZFS not installed (RAID manager inactive).\n' >&2
        return 0
    fi

    local pkg
    case "$mgr" in
        apt)         pkg="zfsutils-linux" ;;
        dnf|yum)     pkg="zfs" ;;
        pacman)      pkg="zfs-utils" ;;
        zypper)      pkg="zfs" ;;
    esac
    printf 'Installing ZFS (%s) with %s ...\n' "$pkg" "$mgr"

    case "$mgr" in
        apt)
            if ! DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$pkg" >/dev/null 2>&1; then
                apt-get update >/dev/null 2>&1 || true
                DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$pkg" || true
            fi ;;
        dnf)  dnf install -y "$pkg" || true ;;
        yum)  yum install -y "$pkg" || true ;;
        pacman)
            if ! pacman -Sy --noconfirm --needed "$pkg"; then
                printf 'warning: pacman could not install %s (the Arch ZFS module often lives in third-party repositories).\n' "$pkg" >&2
            fi ;;
        zypper) zypper --non-interactive install "$pkg" || true ;;
    esac

    if command -v zpool >/dev/null 2>&1; then
        printf 'ZFS installed successfully (RAID manager ready).\n'
    else
        printf 'warning: ZFS is still missing - the RAID manager stays inactive until it is installed.\n' >&2
    fi
    return 0
}

if [ -z "$DESTDIR" ]; then
    ensure_mount_tools
    ensure_zfs
fi

install -d -m 0755 "$LIBDIR/drivemounter" "$BINDIR" "$UNITDIR" "$APPDIR" "$DATADIR/defaults" "$DOCDIR"
install -m 0755 "$PROJECT/launcher" "$LIBDIR/launcher"
install -m 0644 "$PROJECT"/drivemounter/*.py "$LIBDIR/drivemounter/"
install -m 0644 "$PROJECT/systemd/drivemounterd.service" "$UNITDIR/drivemounterd.service"
install -m 0644 "$PROJECT/drivemounter.desktop" "$APPDIR/drivemounter.desktop"
install -m 0644 "$PROJECT/defaults/drives.json" "$DATADIR/defaults/drives.json"
install -m 0644 "$PROJECT/packaging/package-common.sh" "$DATADIR/package-common.sh"
install -m 0644 "$PROJECT/project_infos/README.md" "$DOCDIR/README.md"
install -m 0644 "$PROJECT/project_infos/LICENSE" "$DOCDIR/LICENSE"
ln -sfn "../lib/drivemounter/launcher" "$BINDIR/drivemounter"

if [ -z "$DESTDIR" ]; then
    install -d -m 0755 /etc/drivemounter /etc/drivemounter/credentials /var/lib/drivemounter
    chmod 700 /etc/drivemounter/credentials
    if [ ! -f /etc/drivemounter/drives.json ]; then
        install -m 0600 "$PROJECT/defaults/drives.json" /etc/drivemounter/drives.json
    fi
    if command -v systemctl >/dev/null 2>&1; then
        systemctl daemon-reload || true
        systemctl enable --now drivemounterd.service || true
        /usr/bin/drivemounter apply >/dev/null 2>&1 || true
    fi
fi

printf 'DriveMounter installed to %s\n' "$PREFIX"
printf 'Start the GUI with: drivemounter --gui (asks for the admin password itself)\n'
printf 'Start the text interface with: sudo drivemounter --tui\n'
