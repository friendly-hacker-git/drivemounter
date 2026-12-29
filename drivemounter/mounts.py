# Made with Open Code (AI) for the world
"""Mounting, unmounting, connection tests and systemd unit handling."""

import contextlib
import fcntl
import os
import re
import shutil
import socket
import subprocess
import time

from . import config, notify
from .config import DRY_RUN

SMB_CREDENTIALS_TEMPLATE = "username=%(username)s\npassword=%(password)s\ndomain=%(domain)s\n"
DAVFS_BEGIN = "# BEGIN drivemounter %s"
DAVFS_END = "# END drivemounter %s"


def _log(message):
    if not DRY_RUN:
        return
    print("[dry-run] " + message)


def _ensure_run_dir():
    try:
        os.makedirs(config.RUN, mode=0o700, exist_ok=True)
    except OSError:
        pass


@contextlib.contextmanager
def drive_lock(drive_id):
    _ensure_run_dir()
    path = os.path.join(config.RUN, drive_id + ".lock")
    handle = open(path, "a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def is_mounted(mountpoint):
    mountpoint = os.path.realpath(mountpoint)
    if os.path.ismount(mountpoint):
        return True
    try:
        with open("/proc/mounts", "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) >= 2 and os.path.realpath(parts[1]) == mountpoint:
                    return True
    except OSError:
        pass
    return False


def _manual_marker(drive_id):
    return os.path.join(config.RUN, "manual-unmount-" + drive_id)


def set_manual_unmount(drive_id, state=True):
    _ensure_run_dir()
    marker = _manual_marker(drive_id)
    try:
        if state:
            with open(marker, "w", encoding="utf-8") as handle:
                handle.write(str(int(time.time())) + "\n")
        elif os.path.exists(marker):
            os.unlink(marker)
    except OSError:
        pass


def is_manual_unmounted(drive_id):
    return os.path.exists(_manual_marker(drive_id))


def _write_credentials(drive):
    if drive.type == "smb":
        # Anonymous/guest shares are mounted without a credentials file.
        if drive.anonymous:
            return
        config.write_text(
            drive.credentials_file(),
            SMB_CREDENTIALS_TEMPLATE % {
                "username": drive.username,
                "password": drive.password,
                "domain": drive.domain,
            },
            0o600,
        )
        return
    if drive.type == "webdav":
        _update_davfs_secrets(drive)
        return
    if drive.type == "sftp":
        _ensure_fuse_allow_other()


def _remove_credentials(drive):
    if drive.type == "smb":
        try:
            os.unlink(drive.credentials_file())
        except OSError:
            pass
    elif drive.type == "webdav":
        _update_davfs_secrets(drive, remove=True)

def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def _update_davfs_secrets(drive, remove=False):
    path = config.DAVFS_SECRETS
    text = _read_text(path)
    begin = DAVFS_BEGIN % drive.id
    end = DAVFS_END % drive.id
    lines = []
    skipping = False
    for line in text.splitlines():
        if line.strip() == begin:
            skipping = True
            continue
        if line.strip() == end:
            skipping = False
            continue
        if not skipping:
            lines.append(line)
    if not remove:
        lines.append(begin)
        url = drive.source()
        lines.append("%s %s %s" % (url, drive.username, drive.password))
        lines.append(end)
    config.write_text(path, "\n".join(lines).rstrip() + "\n", 0o600)


def _ensure_fuse_allow_other():
    path = config.FUSE_CONF
    text = _read_text(path)
    if re.search(r"^\s*user_allow_other\s*$", text, re.MULTILINE):
        return
    text = text.rstrip() + "\nuser_allow_other\n"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        config.write_text(path, text, 0o644)
    except OSError:
        pass


def _run(command, input_text=None, timeout=120):
    if DRY_RUN:
        _log(" ".join(command))
        return 0, "dry-run"
    try:
        result = subprocess.run(
            command,
            input=input_text,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
        return result.returncode, (result.stdout or "").strip()
    except subprocess.TimeoutExpired:
        return 124, "Timed out after %s seconds." % timeout
    except OSError as exc:
        return 127, str(exc)


def _mount_command(drive, mountpoint):
    options = drive.mount_options()
    if drive.type == "sftp":
        if drive.password:
            options = (options + ",password_stdin").strip(",")
        command = ["sshfs", drive.source(), mountpoint, "-o", options]
    else:
        command = ["mount", "-t", drive.fstype(), drive.source(), mountpoint, "-o", options]
    return command


def mount_drive(drive, cfg, quiet=False):
    errors = drive.validate()
    if errors:
        return False, " ".join(errors)
    if not config.require_root():
        return False, "Root permissions are required. Please run with sudo or pkexec."
    mountpoint = drive.effective_mountpoint(cfg.mount_root)
    if not os.path.isabs(mountpoint):
        return False, "The mount point must be an absolute path."
    if not DRY_RUN:
        try:
            os.makedirs(mountpoint, mode=0o755, exist_ok=True)
        except OSError as exc:
            return False, "Cannot create mount point: %s" % exc
    with drive_lock(drive.id):
        if is_mounted(mountpoint):
            set_manual_unmount(drive.id, False)
            return True, "Already mounted at %s." % mountpoint
        try:
            _write_credentials(drive)
        except OSError as exc:
            return False, "Cannot write credentials: %s" % exc
        command = _mount_command(drive, mountpoint)
        code, output = _run(command, input_text=(drive.password + "\n") if drive.type == "sftp" and drive.password else None)
        if code == 0 and (DRY_RUN or is_mounted(mountpoint)):
            set_manual_unmount(drive.id, False)
            notify.notify(drive.name, "mounted")
            return True, "Mounted at %s." % mountpoint
        if code == 0:
            return False, "The mount command finished, but %s is not mounted. %s" % (mountpoint, output)
        return False, "Mount failed (exit %s). %s" % (code, output)


def unmount_drive(drive, cfg, quiet=False, manual=False):
    if not config.require_root():
        return False, "Root permissions are required. Please run with sudo or pkexec."
    mountpoint = drive.effective_mountpoint(cfg.mount_root)
    if not is_mounted(mountpoint):
        if manual:
            set_manual_unmount(drive.id, True)
        return True, "Not mounted."
    with drive_lock(drive.id):
        code, output = _run(["umount", mountpoint])
        if code == 0 or DRY_RUN:
            if manual:
                set_manual_unmount(drive.id, True)
            notify.notify(drive.name, "unmounted")
            return True, "Unmounted %s." % mountpoint
        return False, "Unmount failed (exit %s). %s" % (code, output)


def unmount_auto(drive, cfg):
    """Automatic unmount by the daemon (a target has disappeared).

    A dead server can leave a mounted share in a state where umount
    waits forever; after a short normal attempt the daemon therefore
    falls back to a LAZY unmount so the 5 second watchdog never
    blocks. Manual unmounts keep their marker - this one sets none.
    """
    mountpoint = drive.effective_mountpoint(cfg.mount_root)
    if not is_mounted(mountpoint):
        return True, "Not mounted."
    with drive_lock(drive.id):
        code, output = _run(["umount", mountpoint], timeout=10)
        if code != 0 and not DRY_RUN:
            code, output = _run(["umount", "-l", mountpoint], timeout=10)
        if code == 0 or DRY_RUN:
            notify.notify(drive.name, "unmounted")
            return True, "Automatically unmounted %s (target no longer reachable)." % mountpoint
        return False, "Automatic unmount failed (exit %s). %s" % (code, output)


def test_connection(drive, timeout=5):
    if not drive.host:
        return False, "No host configured."
    ports = [config.DEFAULT_PORTS.get(drive.type, 443)]
    if drive.type == "webdav":
        ports.append(80)
    last_error = ""
    for port in ports:
        try:
            with socket.create_connection((drive.host, port), timeout=timeout):
                return True, "Reachable: %s:%s" % (drive.host, port)
        except OSError as exc:
            last_error = str(exc)
    return False, "Not reachable: %s (%s)" % (drive.host, last_error)


def unit_content(drive):
    binary = os.environ.get("DRIVEMOUNTER_BIN", "/usr/bin/drivemounter")
    return """[Unit]
Description=DriveMounter: %(name)s
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=%(bin)s mount %(id)s --quiet
ExecStop=%(bin)s unmount %(id)s --quiet --no-manual
TimeoutStartSec=120

[Install]
WantedBy=multi-user.target
""" % {"name": drive.name, "id": drive.id, "bin": binary}


def _systemctl(*args):
    if DRY_RUN:
        _log("systemctl " + " ".join(args))
        return 0, "dry-run"
    if not shutil.which("systemctl"):
        return 0, "systemctl not available"
    return _run(["systemctl"] + list(args), timeout=60)


def regenerate_units(cfg):
    if not config.require_root():
        return False, "Root permissions are required to update systemd units."
    try:
        os.makedirs(config.SYSTEMD_DIR, mode=0o755, exist_ok=True)
    except OSError as exc:
        return False, "Cannot create systemd directory: %s" % exc
    desired = set()
    for drive in cfg.drives:
        unit = drive.unit_name()
        path = os.path.join(config.SYSTEMD_DIR, unit)
        if drive.enabled and drive.auto_mount:
            desired.add(unit)
            try:
                config.write_text(path, unit_content(drive), 0o644)
            except OSError as exc:
                return False, "Cannot write unit %s: %s" % (unit, exc)
        else:
            try:
                if os.path.exists(path):
                    os.unlink(path)
            except OSError:
                pass
    try:
        names = os.listdir(config.SYSTEMD_DIR)
    except OSError:
        names = []
    for name in names:
        if name.startswith("drivemounter-mount-") and name.endswith(".service") and name not in desired:
            try:
                os.unlink(os.path.join(config.SYSTEMD_DIR, name))
            except OSError:
                pass
    _systemctl("daemon-reload")
    for drive in cfg.drives:
        if drive.enabled and drive.auto_mount:
            _systemctl("enable", drive.unit_name())
        else:
            _systemctl("disable", drive.unit_name())
    return True, "Systemd units updated."


def apply_credentials(cfg):
    if not config.require_root():
        return False, "Root permissions are required."
    for drive in cfg.drives:
        if drive.enabled:
            try:
                _write_credentials(drive)
            except OSError:
                pass
    return True, "Credentials updated."


def cleanup_drive(drive):
    _remove_credentials(drive)
    try:
        if os.path.exists(_manual_marker(drive.id)):
            os.unlink(_manual_marker(drive.id))
    except OSError:
        pass
