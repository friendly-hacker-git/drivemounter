# Made with Open Code (AI) for the world
"""RAID manager: software RAIDs on top of ZFS (preferred) - kept alive.

The pools are created with `zpool`, checked at every program start and
kept running (a pool that is ONLINE but not mounted gets `zfs mount -a`).
This is an EMULATED software RAID by design:

  * it only exists while the system AND this program's service are
    running - it is NOT a hardware RAID,
  * it is not a real stable fault-tolerant array on its own.

The GUI/CLI show exactly this warning before a pool can be created.

RAID levels and their ZFS equivalents:
    RAID0  -> plain stripe (devices listed side by side)
    RAID1  -> mirror
    RAID5  -> raidz1
    RAID6  -> raidz2
    RAID10 -> striped mirrors (device pairs)

The device selection follows the same rule as the local disk view:
internal disks only, USB only in the extended mode, mounted network
storage only in the "unlimited mode" (which carries its own strict
warning - network storage in a RAID can cause SEVERE problems).

Pool definitions (name, level, devices) are ALSO kept in a small
JSON store (raid.json) - that is what the encrypted export/import
transfers, so a second machine can recreate the same pools.
"""

import json
import os
import re
import subprocess

from . import config

LEVELS = {
    "RAID0": {"zfs": "", "min": 2, "pairs": False},
    "RAID1": {"zfs": "mirror", "min": 2, "pairs": False},
    "RAID5": {"zfs": "raidz1", "min": 3, "pairs": False},
    "RAID6": {"zfs": "raidz2", "min": 4, "pairs": False},
    "RAID10": {"zfs": "mirror", "min": 4, "pairs": True},
}

_VDEV_NAME = re.compile(r"^(mirror|raidz1|raidz2|raidz3|replacing|spare)-\d+$")
_STATUS_ROW = re.compile(r"^(\s*)(\S+)\s+(ONLINE|DEGRADED|OFFLINE|UNAVAIL|REMOVED)\s")


def zfs_available():
    try:
        return subprocess.run(["zpool", "version"], capture_output=True).returncode == 0
    except OSError:
        return False


def parse_status(text):
    """Parses `zpool status` output into pool dicts with vdev groups.

    Result per pool: {"name", "state", "devices" (flat list),
    "vdevs": [{"type", "devices"}]}. The vdev type later maps back to
    the RAID level (mirror/raidz1/raidz2/plain stripe).
    """
    pools = []
    current = None
    vdev_type = ""  # "" = plain devices on the top level (stripe)
    for line in text.splitlines():
        pool = re.match(r"\s*pool:\s*(\S+)", line)
        if pool:
            current = {"name": pool.group(1), "state": "", "devices": [], "vdevs": []}
            pools.append(current)
            vdev_type = ""
            continue
        if current is None:
            continue
        state = re.match(r"\s*state:\s*(\S+)", line)
        if state and not current["state"]:
            current["state"] = state.group(1)
            continue
        row = _STATUS_ROW.match(line)
        if not row:
            vdev_type = ""
            continue
        _indent, name, _state = row.groups()
        if name in ("logs", "cache", "spares", "dedup") or name == current["name"]:
            # "logs"/"cache"/"spares" are special sections, the pool's own
            # row appears once more below the header - neither is a device.
            if name in ("logs", "cache", "spares", "dedup"):
                vdev_type = "@section"
            continue
        if name == "@section" or vdev_type == "@section":
            continue
        if _VDEV_NAME.match(name):
            vdev_type = name.rsplit("-", 1)[0]
            current["vdevs"].append({"type": vdev_type, "devices": []})
            continue
        device = name
        current["devices"].append(device)
        if current["vdevs"]:
            current["vdevs"][-1]["devices"].append(device)
        else:
            current["vdevs"].append({"type": "", "devices": [device]})
    return pools


def pools():
    """Lists the existing ZFS pools with their state (best effort)."""
    try:
        out = subprocess.run(
            ["zpool", "status"], capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if out.returncode != 0:
        return []
    return parse_status(out.stdout)


def infer_level(vdevs):
    """Maps a vdev layout back to the DriveMounter RAID level."""
    types = [vdev["type"] for vdev in vdevs if vdev.get("devices")]
    if "raidz1" in types:
        return "RAID5"
    if "raidz2" in types:
        return "RAID6"
    if "mirror" in types:
        mirrors = [t for t in types if t == "mirror"]
        return "RAID1" if len(mirrors) == 1 else "RAID10"
    return "RAID0"


# ------------------------------------------------------------------
# Persistent pool definitions (raid.json) - the base for the
# encrypted RAID export/import.
# ------------------------------------------------------------------

def raid_file():
    return os.path.join(config.ETC, "raid.json")


def load_pool_defs():
    try:
        with open(raid_file(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    defs = []
    for item in data.get("pools") or []:
        if isinstance(item, dict) and item.get("name"):
            defs.append({
                "name": str(item["name"]),
                "level": item.get("level") or "RAID0",
                "devices": [str(d) for d in (item.get("devices") or [])],
            })
    return defs


def save_pool_defs(defs):
    payload = {"version": 1, "pools": defs}
    config.write_text(raid_file(), json.dumps(payload, indent=2) + "\n", 0o600)


def record_pool(name, level, devices):
    """Remembers a created pool (level + devices) for exports."""
    defs = load_pool_defs()
    defs = [d for d in defs if d["name"] != name]
    defs.append({"name": name, "level": level, "devices": list(devices)})
    defs.sort(key=lambda d: d["name"])
    save_pool_defs(defs)


def remove_pool_record(name):
    defs = [d for d in load_pool_defs() if d["name"] != name]
    save_pool_defs(defs)


def adopt_pools():
    """Merges pools that exist on the system (but not yet in the store)
    into the definitions - e.g. pools from before this feature or
    created by hand with zpool. Returns the merged definitions."""
    defs = load_pool_defs()
    known = {d["name"] for d in defs}
    for pool in pools():
        if pool["name"] in known or not pool["devices"]:
            continue
        defs.append({
            "name": pool["name"],
            "level": infer_level(pool["vdevs"]),
            "devices": pool["devices"],
        })
    if defs:
        defs.sort(key=lambda d: d["name"])
        save_pool_defs(defs)
    return defs


def import_pool_defs(defs, apply=False, confirm=None):
    """Merges exported definitions into the store. Returns (ok, message).

    apply=True also recreates every pool that does not exist yet on
    this machine (confirm(name, level, devices) -> bool is asked before
    every single create; without a callback it is assumed to be yes).
    """
    if not isinstance(defs, list):
        return False, "The file contains no pool list."
    merged = load_pool_defs()
    known = {d["name"] for d in merged}
    added = 0
    for item in defs:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        entry = {
            "name": str(item["name"]),
            "level": item.get("level") or "RAID0",
            "devices": [str(d) for d in (item.get("devices") or [])],
        }
        if entry["level"] not in LEVELS:
            return False, "Unknown RAID level in the file: %s" % entry["level"]
        if entry["name"] in known:
            merged = [entry if d["name"] == entry["name"] else d for d in merged]
        else:
            merged.append(entry)
            added += 1
    save_pool_defs(merged)
    message = "%d pool definition(s) imported (%d new)." % (len(defs), added)
    if not apply or not added:
        return True, message
    live = {p["name"] for p in pools()}
    created = []
    problems = []
    for entry in merged:
        if entry["name"] in live:
            continue
        if confirm is not None and not confirm(entry["name"], entry["level"], entry["devices"]):
            continue
        ok, result = create_pool(entry["name"], entry["level"], entry["devices"])
        if ok:
            created.append(entry["name"])
        else:
            problems.append("%s: %s" % (entry["name"], result))
    if created:
        message += " Created: %s." % ", ".join(created)
    if problems:
        message += " Failed: %s." % "; ".join(problems)
    return (not problems), message


def validate(level, devices):
    """Checks the device count for a RAID level.
    Returns (ok, error_message)."""
    if level not in LEVELS:
        return False, "unknown RAID level: %s" % level
    rule = LEVELS[level]
    count = len(devices)
    if count < rule["min"]:
        return False, "%s needs at least %d devices (got %d)." % (level, rule["min"], count)
    if rule["pairs"] and count % 2 != 0:
        return False, "RAID10 needs an EVEN number of devices (got %d)." % count
    if len(set(devices)) != count:
        return False, "every device may only be selected once."
    return True, ""


def create_pool(name, level, devices, dry_run=False):
    """Creates a ZFS pool. Returns (ok, message).

    The name must be a plain identifier; the devices are passed as an
    explicit argument list (never a shell string).
    """
    if not re.match(r"^[A-Za-z][A-Za-z0-9_.-]*$", name or ""):
        return False, "invalid pool name: %r" % (name,)
    ok, error = validate(level, devices)
    if not ok:
        return False, error
    if dry_run:
        # A dry run shows the command WITHOUT needing ZFS on this
        # machine (used by the unit tests and by `--dry-run` checks).
        rule = LEVELS[level]
        command = ["zpool", "create", "-f", name]
        if rule["pairs"]:
            for start in range(0, len(devices), 2):
                command.append("mirror")
                command.extend(devices[start:start + 2])
        elif rule["zfs"]:
            command.append(rule["zfs"])
            command.extend(devices)
        else:
            command.extend(devices)
        return True, " ".join(command)
    if not zfs_available():
        return False, "ZFS is not installed (zpool not found)."

    rule = LEVELS[level]
    command = ["zpool", "create", "-f", name]
    if rule["pairs"]:
        for start in range(0, len(devices), 2):
            command.append("mirror")
            command.extend(devices[start:start + 2])
    elif rule["zfs"]:
        command.append(rule["zfs"])
        command.extend(devices)
    else:
        command.extend(devices)

    if dry_run:
        return True, " ".join(command)
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, (result.stderr or result.stdout).strip()
    return True, "pool %s created (%s)" % (name, level)


def destroy_pool(name, dry_run=False):
    """Removes a pool (the DATA ON ITS DEVICES IS DESTROYED - the GUI
    asks twice before this ever runs)."""
    if not re.match(r"^[A-Za-z][A-Za-z0-9_.-]*$", name or ""):
        return False, "invalid pool name"
    command = ["zpool", "destroy", name]
    if dry_run:
        return True, " ".join(command)
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, (result.stderr or result.stdout).strip()
    return True, "pool %s destroyed" % name


def ensure_pools(dry_run=False):
    """Program start hook: checks every pool and keeps them running.

    An ONLINE pool that is not mounted gets `zfs mount -a`; a DEGRADED
    pool stays as it is (its state is reported to the caller).
    Returns (ok, messages).
    """
    messages = []
    ok = True
    if not zfs_available():
        return True, ["ZFS is not installed - nothing to check."]
    current = pools()
    if not current:
        return True, ["No ZFS pools configured."]
    needs_mount = False
    for pool in current:
        if pool["state"] == "ONLINE":
            messages.append("pool %s: ONLINE" % pool["name"])
            needs_mount = True
        else:
            ok = False
            messages.append("pool %s: %s (check `zpool status`)" % (pool["name"], pool["state"]))
    if needs_mount:
        command = ["zfs", "mount", "-a"]
        if dry_run:
            messages.append("[dry-run] " + " ".join(command))
        else:
            try:
                subprocess.run(command, capture_output=True, text=True, timeout=60)
            except (OSError, subprocess.SubprocessError) as exc:
                ok = False
                messages.append("zfs mount -a failed: %s" % exc)
    return ok, messages
