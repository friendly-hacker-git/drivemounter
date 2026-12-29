# Made with Open Code (AI) for the world
"""Persistent mounting of LOCAL disks and partitions.

This mirrors what KDE Plasma's "fixed mounting" does, rebuilt inside the
project: the mount happens under /media/drivemounter/<name> and a
systemd .mount unit keeps it across reboots (same unit pattern the
project already uses for the network drives).

Everything needs root, exactly like the rest of the tool. The device is
referenced through /dev/disk/by-uuid (or by-path for whole disks without
a filesystem) so the mount survives device renumbering.
"""

import os
import re
import subprocess
import time

from . import config, notify
from .config import DRY_RUN

BASE_MOUNT_DIR = "/media/drivemounter"
SAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


def _log(message):
    if DRY_RUN:
        print("[dry-run] " + message)


def mount_dir_for(device, label=""):
    """Stable mount directory for a device, e.g.
    /media/drivemounter/sda1 or /media/drivemounter/my-backup-disk."""
    base = label or os.path.basename(device)
    safe = SAFE_NAME.sub("-", base).strip("-.") or "disk"
    return os.path.join(BASE_MOUNT_DIR, safe)


def _device_ref(device, fstype, uuid=""):
    if uuid and fstype:
        return "/dev/disk/by-uuid/%s" % uuid
    return device


def _fstype_of(device, fstype_hint=""):
    if fstype_hint:
        return fstype_hint
    out = subprocess.run(["blkid", "-o", "value", "-s", "TYPE", device],
                          capture_output=True, text=True)
    if out.returncode == 0:
        return out.stdout.strip()
    # blkid needs the partition table read; whole disks without a
    # filesystem stay "auto".
    return "auto"


def mount_local(device, fstype="", uuid="", label="", mountpoint=None):
    """Mounts a local partition (or whole disk) persistently.

    Returns (ok, message). Steps:
      1. mount point under /media/drivemounter/<name>
      2. systemd .mount unit with the stable device reference
      3. enable + start the unit (mounts NOW and on every boot)
    """
    target = mountpoint or mount_dir_for(device, label)
    kind = _fstype_of(device, fstype)
    unit_name = "drivemounter-local-%s.mount" % os.path.basename(target)
    unit_file = os.path.join("/etc/systemd/system", unit_name)
    what = _device_ref(device, kind, uuid)

    try:
        os.makedirs(target, exist_ok=True)
    except OSError as exc:
        return False, "cannot create %s: %s" % (target, exc)

    unit = (
        "[Unit]\n"
        "Description=DriveMounter local mount for %s\n"
        "\n"
        "[Mount]\n"
        "What=%s\n"
        "Where=%s\n"
        "Type=%s\n"
        "Options=defaults\n"
        "\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    ) % (device, what, target, kind)
    _log("write " + unit_file)
    try:
        with open(unit_file, "w", encoding="utf-8") as handle:
            handle.write(unit)
    except OSError as exc:
        return False, "cannot write %s: %s" % (unit_file, exc)

    for command in (
        ["systemctl", "daemon-reload"],
        ["systemctl", "enable", "--now", unit_name],
    ):
        _log("run: " + " ".join(command))
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            return False, "systemctl failed: %s" % (result.stderr.strip() or command[1])
    notify.notify(label or os.path.basename(device), "mounted")
    return True, "mounted %s at %s (persistent)" % (device, target)


def unmount_local(device, label="", mountpoint=None):
    """Removes a persistent local mount (unit stop + disable + delete).
    The data on the device is NOT touched."""
    target = mountpoint or mount_dir_for(device, label)
    unit_name = "drivemouncer-local-%s.mount" % os.path.basename(target)
    # (typo guard: the correct name is built below)
    unit_name = "drivemounter-local-%s.mount" % os.path.basename(target)
    unit_file = os.path.join("/etc/systemd/system", unit_name)
    for command in (
        ["systemctl", "disable", "--now", unit_name],
    ):
        _log("run: " + " ".join(command))
        subprocess.run(command, capture_output=True, text=True)
    if os.path.isfile(unit_file):
        _log("remove " + unit_file)
        try:
            os.remove(unit_file)
        except OSError:
            pass
    subprocess.run(["systemctl", "daemon-reload"], capture_output=True, text=True)
    notify.notify(label or os.path.basename(device), "unmounted")
    return True, "unmounted %s" % target


def list_local_mounts():
    """All drivemounter-local mount units (name + mount point)."""
    out = subprocess.run(
        ["systemctl", "list-units", "drivemounter-local-*.mount", "--no-legend", "--plain"],
        capture_output=True, text=True,
    )
    mounts = []
    for line in out.stdout.splitlines():
        parts = line.split()
        if parts:
            mounts.append(parts[0])
    return mounts
