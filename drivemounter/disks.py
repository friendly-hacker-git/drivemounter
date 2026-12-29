# Made with Open Code (AI) for the world
"""Local disk and partition discovery (the "internal drives" feature).

The kernel view comes from lsblk (JSON). Transport classes decide whether
a disk counts as INTERNAL:

  * sata, nvme (M.2), and every legacy disk without a transport tag
    (old IDE/PATA/SATA controllers) are INTERNAL.
  * usb disks are only included in the "extended mode" (the GUI shows a
    warning before it unlocks them).

The same list feeds the GParted-style view of the GUI and the
`drivemounter disks` command of the CLI.
"""

import json
import subprocess

TRANSPORT_INTERNAL = ("sata", "nvme", "sat", "ata", "scsi")
TRANSPORT_USB = ("usb",)


def _lsblk():
    try:
        out = subprocess.run(
            ["lsblk", "-J", "-o", "NAME,PATH,SIZE,TYPE,FSTYPE,LABEL,MOUNTPOINT,TRAN,RM,MODEL,UUID,PARTUUID"],
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        return json.loads(out.stdout)
    except ValueError:
        return None


def _walk_devices(data):
    for block in data.get("blockdevices", []) if data else []:
        yield block
        # Disks carry their partitions as "children".
        stack = list(block.get("children") or [])
        while stack:
            item = stack.pop(0)
            yield item
            stack.extend(item.get("children") or [])


def classify_disk(block):
    """Returns (is_internal, is_usb, label_text) for one lsblk disk."""
    tran = (block.get("tran") or "").lower()
    removable = bool(block.get("rm"))
    if tran in TRANSPORT_USB:
        return False, True, "USB"
    if tran in TRANSPORT_INTERNAL:
        return True, False, tran.upper()
    if removable:
        # A removable disk without a known transport: treat as USB-like
        # so the extended mode stays the safe default.
        return False, True, "removable"
    # No transport tag and not removable: legacy internal disk.
    return True, False, "internal"


def _partition_dict(part):
    return {
        "name": part.get("name") or "",
        "path": part.get("path") or ("/dev/" + part.get("name", "")),
        "size": part.get("size") or "",
        "fstype": part.get("fstype") or "",
        "label": part.get("label") or "",
        "mountpoint": part.get("mountpoint") or "",
        "uuid": part.get("uuid") or "",
        "partuuid": part.get("partuuid") or "",
    }


def list_disks(include_usb=False):
    """All disks with their partitions, sorted by device name.

    Returns a list of dictionaries:
        {"name", "path", "size", "model", "transport", "internal",
         "usb", "partitions": [ ... ]}
    With include_usb=False (default) ONLY internal disks are returned –
    exactly what the task asks for: SATA, M.2 and every legacy format
    count as internal, USB needs the extended mode.
    """
    data = _lsblk()
    disks = []
    for block in _walk_devices(data):
        if (block.get("type") or "") != "disk":
            continue
        if block.get("children") is None and not (block.get("size")):
            continue
        internal, usb, tran_label = classify_disk(block)
        if usb and not include_usb:
            continue
        partitions = [
            _partition_dict(child)
            for child in (block.get("children") or [])
            if (child.get("type") or "") == "part"
        ]
        disks.append({
            "name": block.get("name") or "",
            "path": block.get("path") or ("/dev/" + block.get("name", "")),
            "size": block.get("size") or "",
            "model": block.get("model") or "",
            "transport": tran_label,
            "internal": internal,
            "usb": usb,
            "partitions": partitions,
        })
    disks.sort(key=lambda d: d["name"])
    return disks


def all_mount_targets(disks):
    """Flattens a disk list into mountable targets (whole disks and
    partitions), used by the CLI multi-select."""
    targets = []
    for disk in disks:
        targets.append({
            "kind": "disk",
            "label": "%s  (%s, %s)" % (disk["path"], disk["transport"], disk["size"]),
            "path": disk["path"],
            "disk": disk["name"],
        })
        for part in disk["partitions"]:
            targets.append({
                "kind": "part",
                "label": "    %s  (%s, %s%s)" % (
                    part["path"], part["fstype"] or "no filesystem",
                    part["size"],
                    ", mounted at " + part["mountpoint"] if part["mountpoint"] else "",
                ),
                "path": part["path"],
                "disk": disk["name"],
            })
    return targets
