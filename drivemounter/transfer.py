# Made with Open Code (AI) for the world
"""Encrypted export/import of the DriveMounter configuration.

Two SEPARATE data sets exist on purpose (the user decides which one
travels to another machine):

  * "mounts" - everything about the network drives: hosts, paths,
    options, AND the stored passwords. That is why every export file
    is password protected and encrypted (AES-256-GCM).
  * "raid"   - the pool definitions of the RAID manager (name, level,
    devices). The pools themselves live in ZFS; the export carries
    their recipe, the import can recreate them.

The files are self-describing: the format magic, the kind of data and
a creation timestamp travel INSIDE the encrypted container, so a
mounts file can never be mistaken for a raid file.
"""

import os
import time

from . import config, crypto, mounts, raid


class TransferError(Exception):
    """Readable error for everything the caller should show the user."""


def _stamp(kind):
    return {
        "app": "DriveMounter",
        "kind": kind,
        "format": 1,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "version": config.APP_VERSION,
    }


def _read_container(path, password, kind):
    if not os.path.isfile(path):
        raise TransferError("File not found: %s" % path)
    try:
        payload = crypto.unseal_json(path, password)
    except ValueError as exc:
        raise TransferError(str(exc))
    if not isinstance(payload, dict) or payload.get("kind") != kind:
        found = payload.get("kind") if isinstance(payload, dict) else "?"
        raise TransferError(
            "This is a '%s' export, not a '%s' export." % (found or "?", kind)
        )
    return payload


# ------------------------------------------------------------------
# Mount data (network drives)
# ------------------------------------------------------------------

def export_mounts(path, password, cfg=None):
    """Writes all drives (including their passwords) into one encrypted file."""
    cfg = cfg or config.Config.load()
    if not cfg.drives:
        raise TransferError("There are no drives to export.")
    payload = _stamp("mounts")
    payload["data"] = {
        "mount_root": cfg.mount_root,
        "retry_interval": cfg.retry_interval,
        "drives": [drive.to_dict() for drive in cfg.drives],
    }
    crypto.seal_json(payload, password, path)
    return "Exported %d drive(s) to %s." % (len(cfg.drives), path)


def import_mounts(path, password, replace=False, cfg=None):
    """Reads an encrypted mounts export back into the configuration.

    replace=False: merges - imported drives overwrite entries with the
    same id or the same name, everything else is added.
    replace=True: the existing drive list is cleared first (a full
    restore / duplication of a machine).
    Credentials and systemd units are refreshed afterwards.
    """
    payload = _read_container(path, password, "mounts")
    data = payload.get("data") or {}
    incoming = []
    for item in data.get("drives") or []:
        if isinstance(item, dict):
            incoming.append(config.Drive(item))
    if not incoming:
        raise TransferError("The export contains no drives.")
    for drive in incoming:
        errors = drive.validate()
        if errors:
            raise TransferError("Invalid drive '%s': %s" % (drive.name or "?", " ".join(errors)))

    cfg = cfg or config.Config.load()
    cfg.ensure_dirs()
    previous = len(cfg.drives)
    if replace:
        cfg.drives = []
    replaced = 0
    for drive in incoming:
        target = None
        for existing in cfg.drives:
            if existing.id == drive.id or existing.name.lower() == drive.name.lower():
                target = existing
                break
        if target is not None:
            cfg.drives[cfg.drives.index(target)] = drive
            replaced += 1
        else:
            cfg.drives.append(drive)
    if data.get("mount_root"):
        cfg.mount_root = data["mount_root"]
    try:
        cfg.retry_interval = int(data.get("retry_interval") or cfg.retry_interval)
    except (TypeError, ValueError):
        pass
    cfg.save()
    mounts.apply_credentials(cfg)
    ok, message = mounts.regenerate_units(cfg)
    if replace:
        summary = "%d drive(s) imported (the previous list of %d was replaced)." % (
            len(incoming), previous)
    else:
        summary = "%d drive(s) imported (%d replaced, %d added)." % (
            len(incoming), replaced, len(incoming) - replaced)
    if not ok:
        summary += " Warning: " + message
    return summary


# ------------------------------------------------------------------
# RAID data (pool definitions)
# ------------------------------------------------------------------

def export_raid(path, password):
    """Writes the pool definitions (recipe) into one encrypted file.

    Pools that exist on the system but are not in the store yet are
    adopted automatically, so nothing that is live gets lost."""
    defs = raid.adopt_pools()
    if not defs:
        raise TransferError("There are no pool definitions to export.")
    payload = _stamp("raid")
    payload["data"] = {"pools": defs}
    crypto.seal_json(payload, password, path)
    return "Exported %d pool definition(s) to %s." % (len(defs), path)


def import_raid(path, password, apply=False, confirm=None):
    """Reads an encrypted raid export back into the pool definitions.

    apply=True additionally recreates pools that do not exist on this
    machine yet (the caller passes a confirm callback that is asked
    before every single create)."""
    payload = _read_container(path, password, "raid")
    data = payload.get("data") or {}
    ok, message = raid.import_pool_defs(data.get("pools"), apply=apply, confirm=confirm)
    if not ok:
        raise TransferError(message)
    return message
