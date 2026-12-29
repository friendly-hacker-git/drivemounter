# Made with Open Code (AI) for the world
"""Desktop notifications for mount and unmount events.

Same pattern as Key Remapper Ultra: notifications are a comfort, never
a must. `notify-send` is used when it exists; on headless systems
(without a notification daemon) the call is skipped silently - nothing
ever crashes or blocks because of a notification.

DriveMounter usually runs as root (daemon, systemd units, pkexec GUI).
A root process cannot reach the user's session bus by default, so the
bus of the active desktop user is located explicitly and handed to
notify-send. If no session bus exists (headless, shutdown), the
notification is dropped silently.
"""

import json
import os
import shutil
import subprocess
import time

from .config import DRY_RUN, RUN, write_text

TIMEOUT_MS = 3000
CATEGORY = "storage"
QUEUE_FILE = os.path.join(RUN, "notify-queue.json")
QUEUE_MAX = 40  # never pile up more than this (oldest entries drop first)
QUEUE_MAX_AGE = 6 * 3600  # entries older than this are not delivered anymore


def _candidate_bus_paths():
    """Session bus sockets that may accept our notification.

    Returns (bus_path, runtime_dir) candidates. The own environment
    wins (normal user start); as root the bus of the user who started
    the program (PKEXEC_UID/SUDO_UID) or any live desktop session is
    used.
    """
    candidates = []
    for key in ("PKEXEC_UID", "SUDO_UID"):
        value = os.environ.get(key, "")
        if value.isdigit() and int(value) > 0:
            runtime = "/run/user/%d" % int(value)
            if runtime not in candidates:
                candidates.append(runtime)
    if os.getuid() > 0:
        runtime = os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
        if runtime not in candidates:
            candidates.insert(0, runtime)
    else:
        # Root without a known invoking user: any live desktop session.
        try:
            entries = sorted(os.listdir("/run/user"))
        except OSError:
            entries = []
        for entry in entries:
            if entry.isdigit() and int(entry) > 0:
                runtime = "/run/user/%s" % entry
                if runtime not in candidates:
                    candidates.append(runtime)
    return candidates


def _session_env():
    """Environment for notify-send, or None when no bus is reachable."""
    if os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return dict(os.environ)  # already inside a session (GUI/TUI)
    for runtime in _candidate_bus_paths():
        bus = os.path.join(runtime, "bus")
        if os.path.exists(bus):
            env = dict(os.environ)
            env["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=%s" % bus
            env["XDG_RUNTIME_DIR"] = runtime
            return env
    return None


def _deliver(title, message, env):
    """Spawns notify-send with the given session environment."""
    try:
        subprocess.Popen(
            ["notify-send", "-t", str(TIMEOUT_MS), "-c", CATEGORY, title, message],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass  # a notification is never worth an error


def _load_queue():
    try:
        with open(QUEUE_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _enqueue(title, message):
    """Queues a notification for later delivery (no session bus yet).

    Typical case: the daemon mounts the network drives during BOOT,
    before anyone has logged in - there is no session bus at that
    moment. The entry waits in /run (cleared at every boot) and is
    delivered by flush() as soon as a desktop session exists.
    """
    entries = _load_queue()
    entries.append({"title": str(title), "message": str(message), "at": int(time.time())})
    entries = entries[-QUEUE_MAX:]
    try:
        write_text(QUEUE_FILE, json.dumps(entries, ensure_ascii=False) + "\n")
    except OSError:
        pass  # queueing is best effort too


def flush():
    """Delivers queued notifications when a session bus is available.

    Called by the daemon every tick - so boot-time mount notifications
    reach the user shortly after login. Returns the number of delivered
    entries.
    """
    if DRY_RUN:
        return 0
    entries = _load_queue()
    if not entries:
        return 0
    if shutil.which("notify-send") is None:
        return 0
    env = _session_env()
    if env is None:
        return 0  # still no session (headless, not logged in yet)
    now = time.time()
    delivered = 0
    for entry in entries:
        if now - float(entry.get("at") or 0) > QUEUE_MAX_AGE:
            continue  # too old - the user would not understand it anymore
        _deliver(entry.get("title", ""), entry.get("message", ""), env)
        delivered += 1
    try:
        write_text(QUEUE_FILE, "[]\n")
    except OSError:
        pass
    return delivered


def notify(title, message):
    """Shows a desktop notification (best effort, never raises).

    title: the defined name of the target (drive, disk, pool).
    message: "mounted" or "unmounted".

    If no session bus is reachable right now (typical at boot time),
    the notification is queued and delivered after the next login.
    """
    if DRY_RUN:
        return
    if shutil.which("notify-send") is None:
        return  # headless/minimal system - no notification daemon
    env = _session_env()
    if env is None:
        _enqueue(title, message)  # no session yet - deliver after login
        return
    _deliver(title, message, env)
