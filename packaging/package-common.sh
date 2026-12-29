#!/bin/sh
# Made with Open Code (AI) for the world
# Shared maintainer-script helpers for all DriveMounter packages.

DM_ETC="/etc/drivemounter"
DM_DEFAULTS="/usr/share/drivemounter/defaults/drives.json"

dm_seed_config() {
    mkdir -p "$DM_ETC/credentials"
    chmod 755 "$DM_ETC"
    chmod 700 "$DM_ETC/credentials"
    if [ ! -f "$DM_ETC/drives.json" ] && [ -f "$DM_DEFAULTS" ]; then
        install -m 600 "$DM_DEFAULTS" "$DM_ETC/drives.json"
    fi
}

dm_start_daemon() {
    dm_seed_config
    if command -v systemctl >/dev/null 2>&1; then
        systemctl daemon-reload >/dev/null 2>&1 || true
        systemctl enable --now drivemounterd.service >/dev/null 2>&1 || true
        /usr/bin/drivemounter apply >/dev/null 2>&1 || true
    fi
}

dm_stop_daemon() {
    if command -v systemctl >/dev/null 2>&1; then
        systemctl disable --now drivemounterd.service >/dev/null 2>&1 || true
    fi
}

dm_remove_units() {
    rm -f /etc/systemd/system/drivemounter-mount-*.service
    if command -v systemctl >/dev/null 2>&1; then
        systemctl daemon-reload >/dev/null 2>&1 || true
    fi
}
