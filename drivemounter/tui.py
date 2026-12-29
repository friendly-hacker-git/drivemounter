# Made with Open Code (AI) for the world
"""Text user interface for terminals (no desktop required)."""

import getpass
import os
import sys
import termios
import tty

from . import config, mounts


def _clear():
    sys.stdout.write("\033[2J\033[H")
    sys.stdout.flush()


def _read_key():
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        return sys.stdin.read(1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _prompt(label, default="", secret=False):
    suffix = " [%s]" % default if default else ""
    text = label + suffix + ": "
    if secret:
        value = getpass.getpass(text)
    else:
        value = input(text)
    value = value.strip()
    return value if value else default


def _yes(label, default=True):
    marker = "Y/n" if default else "y/N"
    value = input("%s [%s]: " % (label, marker)).strip().lower()
    if not value:
        return default
    return value in ("y", "yes", "j", "ja")


def _status(drive, cfg):
    mountpoint = drive.effective_mountpoint(cfg.mount_root)
    if mounts.is_mounted(mountpoint):
        return "mounted"
    if mounts.is_manual_unmounted(drive.id):
        return "unmounted (manual)"
    return "not mounted"


def _render(cfg, message=""):
    _clear()
    print("=" * 78)
    print(" DriveMounter %s - %s" % (config.APP_VERSION, config.APP_TAGLINE))
    print("=" * 78)
    if message:
        print(" " + message)
        print("-" * 78)
    if not cfg.drives:
        print(" No drives configured yet. Press [a] to add one.")
    else:
        print(" %-3s %-22s %-11s %-16s %-6s %s" % ("#", "Name", "Type", "Status", "Auto", "Mount point"))
        print("-" * 78)
        for index, drive in enumerate(cfg.drives, 1):
            print(" %-3d %-22s %-11s %-16s %-6s %s" % (
                index,
                drive.name[:22],
                config.TYPE_LABELS.get(drive.type, drive.type),
                _status(drive, cfg)[:16],
                "yes" if drive.auto_mount else "no",
                drive.effective_mountpoint(cfg.mount_root),
            ))
    print("-" * 78)
    print(" [a]dd  [e]dit  [d]elete  [m]ount  [u]nmount  [t]est  [l]ocal disks")
    print(" [s]can LAN  [r]aid manager  [x]port/[i]mport  Re[f]resh  [q]uit")
    print(" Config: %s" % cfg.path)
    print("=" * 78)


def _select(cfg):
    if not cfg.drives:
        print(" No drives configured.")
        return None
    raw = input(" Number or name: ").strip()
    if not raw:
        return None
    if raw.isdigit():
        index = int(raw) - 1
        if 0 <= index < len(cfg.drives):
            return cfg.drives[index]
        return None
    return cfg.find(raw)


def _edit(cfg, drive=None, prefill=False):
    """The add/edit form. prefill=True: the drive data comes from the LAN
    scan - the form behaves like 'Add' (a new entry is created), but
    every known value is already filled in."""
    editing = drive is not None and not prefill
    drive = drive or config.Drive()
    print("\n %s drive%s" % ("Edit" if editing else "Add", " (values suggested by the LAN scan)" if prefill else ""))
    print(" Types: 1=SMB/CIFS  2=NFS  3=SFTP  4=WebDAV")
    if editing:
        current = list(config.DRIVE_TYPES).index(drive.type) + 1
        raw = _prompt(" Type", str(current))
        try:
            drive.type = config.DRIVE_TYPES[int(raw) - 1]
        except (ValueError, IndexError):
            pass
    else:
        raw = _prompt(" Type", str(list(config.DRIVE_TYPES).index(drive.type) + 1))
        try:
            drive.type = config.DRIVE_TYPES[int(raw) - 1]
        except (ValueError, IndexError):
            drive.type = "smb"
    drive.name = _prompt(" Name", drive.name)
    drive.host = _prompt(" Host / IP", drive.host)
    path_label = {
        "smb": " Share (e.g. media or media/movies)",
        "nfs": " Export path (e.g. /volume1/media)",
        "sftp": " Remote path (e.g. /home/user/files)",
        "webdav": " URL path (e.g. /remote.php/dav/files/user)",
    }[drive.type]
    drive.remote_path = _prompt(path_label, drive.remote_path)
    if drive.type in ("smb", "nfs"):
        anonymous = _yes(" Anonymous access (guest, no login)", drive.anonymous)
        drive.anonymous = anonymous
    else:
        drive.anonymous = False
    if drive.type in ("smb", "sftp", "webdav") and not drive.anonymous:
        drive.username = _prompt(" User name", drive.username)
        password = _prompt(" Password (leave empty to keep)", "", secret=True)
        if password:
            drive.password = password
    if drive.type == "smb" and not drive.anonymous:
        drive.domain = _prompt(" Domain (optional)", drive.domain)
    drive.mountpoint = _prompt(" Mount point (empty = automatic)", drive.mountpoint)
    drive.options = _prompt(" Extra mount options (optional)", drive.options)
    drive.auto_mount = _yes(" Mount automatically at boot", drive.auto_mount)
    drive.enabled = _yes(" Activate this mount (deactivated = ignored completely)", drive.enabled)
    errors = drive.validate()
    if errors:
        print(" Cannot save: " + " ".join(errors))
        input(" Press Enter to continue...")
        return
    if not editing:
        cfg.add(drive)
    cfg.save()
    ok, message = mounts.regenerate_units(cfg)
    if not ok:
        print(" Warning: " + message)
    mounts.apply_credentials(cfg)
    print(" Saved. " + message)


def add_drive(cfg):
    """Public entry for the CLI 'add' command: the guided form."""
    _edit(cfg)


def _delete(cfg):
    drive = _select(cfg)
    if not drive:
        return
    if not _yes(" Delete '%s'?" % drive.name, False):
        return
    cfg.remove(drive)
    cfg.save()
    mounts.regenerate_units(cfg)
    mounts.cleanup_drive(drive)
    print(" Deleted.")


def _mount(cfg):
    drive = _select(cfg)
    if not drive:
        return
    mounts.set_manual_unmount(drive.id, False)
    ok, message = mounts.mount_drive(drive, cfg)
    print(" " + message)
    input(" Press Enter to continue...")


def _unmount(cfg):
    drive = _select(cfg)
    if not drive:
        return
    ok, message = mounts.unmount_drive(drive, cfg, manual=True)
    print(" " + message)
    input(" Press Enter to continue...")


def _test(cfg):
    drive = _select(cfg)
    if not drive:
        return
    ok, message = mounts.test_connection(drive)
    print(" " + message)
    input(" Press Enter to continue...")


def _local_disks(cfg):
    """GParted-style local disk view in text form (task 8).

    Only internal disks by default; 'x' unlocks the extended mode (USB)
    after an explicit warning. Numbered multi-select: '1,3,4' or
    'all-3' for a whole disk; 'm' mounts the selection after a
    confirmation, 'q' goes back."""
    from . import disks as disks_mod
    from . import localmounts
    include_usb = [False]

    def render(message=""):
        _clear()
        print("=" * 78)
        print(" DriveMounter - local disks %s" % ("(extended mode: USB)" if include_usb[0] else "(internal only)"))
        print("=" * 78)
        if message:
            print(" " + message)
            print("-" * 78)
        found = disks_mod.list_disks(include_usb=include_usb[0])
        if not found:
            print(" No disks found.")
        lines = []
        for disk in found:
            icon = "HDD" if not disk["usb"] else "USB"
            lines.append({
                "kind": "disk",
                "path": disk["path"],
                "label": "  HDD  %s  %s  %s  (%s)" % (disk["path"], disk["size"], disk["model"], disk["transport"]),
            })
            for part in disk["partitions"]:
                lines.append({
                    "kind": "part",
                    "path": part["path"],
                    "label": "       %s  %s  %s%s" % (
                        part["path"], part["size"], part["fstype"] or "none",
                        ("  -> mounted at " + part["mountpoint"]) if part["mountpoint"] else "",
                    ),
                })
        for index, line in enumerate(lines, 1):
            print(" %s %s" % (("(%d)" % index).rjust(5), line["label"]))
        print("-" * 78)
        print(" numbers (e.g. 1,3,4) select  |  disk number selects all its partitions")
        print(" [x] extended mode  [m]ount selection  Re[f]resh  [q]uit")
        return lines, found

    lines, _found = render()
    while True:
        raw = input(" Selection or command: ").strip().lower()
        if raw in ("q", ""):
            return
        if raw == "x":
            if not include_usb[0]:
                print("\n WARNING: the extended mode includes USB disks. Wrong use")
                print(" can cause problems (USB disks can disconnect at any time,")
                print(" mounting the wrong partition can lead to data loss).")
                if not _yes(" Do you understand this and want to continue?", default=False):
                    continue
            include_usb[0] = not include_usb[0]
            lines, _found = render()
            continue
        if raw == "f":
            lines, _found = render()
            continue
        if raw == "m":
            print(" (nothing selected yet - tick numbers first.)")
            continue
        # Zahlenauswahl
        try:
            numbers = [int(part) for part in raw.replace(" ", "").split(",") if part]
        except ValueError:
            print(" Please enter numbers separated by commas, or a command.")
            continue
        chosen = []
        for number in numbers:
            if 1 <= number <= len(lines):
                chosen.append(lines[number - 1])
            else:
                print(" (number %d does not exist)" % number)
        if not chosen:
            continue
        # Eine Disk-Nr? -> alle ihre Partitionen.
        from . import disks as disks_mod
        all_found = disks_mod.list_disks(include_usb=include_usb[0])
        devices = []
        for item in chosen:
            if item["kind"] == "disk":
                for disk in all_found:
                    if disk["path"] == item["path"]:
                        if disk["partitions"]:
                            devices.extend(part["path"] for part in disk["partitions"])
                        else:
                            devices.append(disk["path"])
            else:
                devices.append(item["path"])
        print("\n Selected for mounting (persistent, under /media/drivemounter):")
        for device in devices:
            print("   " + device)
        if not _yes(" Are you sure?", default=False):
            continue
        ok_count = 0
        for device in devices:
            ok, message = localmounts.mount_local(device)
            print("   %s" % message)
            if ok:
                ok_count += 1
        print(" %d of %d mounted." % (ok_count, len(devices)))
        input(" Press Enter...")
        return


def _scan_lan(cfg):
    """Scans the local network for SMB/NFS storage (task 8) and lets the
    user take a found share straight into the prefilled add form."""
    from . import lan_scan
    print("\n Scanning the local network (SMB 445, NFS 2049) ...")
    hosts = lan_scan.scan()
    if not hosts:
        print(" No network storage found.")
        input(" Press Enter...")
        return
    targets = []
    for host in hosts:
        services = "+".join(host["services"])
        shares = [item.strip() for item in (host.get("shares") or "").split(",") if item.strip()]
        exports = [item.strip() for item in (host.get("exports") or "").split(",") if item.strip()]
        for share in shares:
            targets.append({"type": "smb", "host": host["ip"], "path": share, "services": services})
        for export in exports:
            targets.append({"type": "nfs", "host": host["ip"], "path": export, "services": services})
        if not shares and "smb" in host["services"]:
            targets.append({"type": "smb", "host": host["ip"], "path": "", "services": services})
        if not exports and "nfs" in host["services"]:
            targets.append({"type": "nfs", "host": host["ip"], "path": "", "services": services})
    print("\n Mountable targets:")
    for index, target in enumerate(targets, 1):
        path = target["path"] or "(path unknown - type it in the form)"
        kind = "SMB share" if target["type"] == "smb" else "NFS export"
        print("  (%d) %-10s  %-15s  %s  [%s]" % (index, kind, target["host"], path, target["services"]))
    raw = input(" Number to add now (empty = back): ").strip()
    if not raw or not raw.isdigit():
        return
    index = int(raw) - 1
    if not 0 <= index < len(targets):
        print(" (number %d does not exist)" % (index + 1))
        input(" Press Enter...")
        return
    target = targets[index]
    name = target["path"].strip("/").split("/")[-1] if target["path"] else ""
    if not name:
        name = "%s-%s" % (target["type"], target["host"].replace(".", "-"))
    drive = config.Drive({
        "name": name,
        "type": target["type"],
        "host": target["host"],
        "remote_path": target["path"],
        "auto_mount": True,
        "enabled": True,
    })
    _edit(cfg, drive, prefill=True)


def _raid_manager(cfg):
    """Text RAID manager (task 8): list, create, destroy, check.

    [v] shows the possible pool storage at any time - with the same
    extended mode (USB) and unlimited mode (mounted network storage)
    warnings and the same device list as the GUI."""
    from . import disks as disks_mod
    from . import raid as raid_mod

    include_usb = [False]
    unlimited = [False]

    def ask_modes():
        """Asks for the extended/unlimited mode with the same warnings
        as the GUI. Returns True when the user confirmed everything."""
        if _yes(" Extended mode (include USB disks)? WARNING: risky.", default=False):
            print("\n WARNING: USB disks can disconnect at any time. A pool on")
            print(" removable media can break and lead to DATA LOSS.")
            if not _yes(" Do you understand this and want to continue?", default=False):
                return False
            include_usb[0] = True
            if _yes(" Unlimited mode (mounted network storage)? STRICTLY warned against!", default=False):
                print("\n WARNING: unlimited mode! This mode includes MOUNTED NETWORK")
                print(" STORAGE in the RAID. Network storage in a pool can cause")
                print(" SEVERE problems: interruptions, corrupted pools and data")
                print(" loss. This mode is strictly warned against.")
                if not _yes(" Do you understand this and want to continue anyway?", default=False):
                    return False
                unlimited[0] = True
        else:
            include_usb[0] = False
            unlimited[0] = False
        return True

    def possible_storage():
        """The device list exactly like the GUI: partitions and disks,
        mounted partitions marked as unusable, network vdev files in
        the unlimited mode."""
        lines = []
        for disk in disks_mod.list_disks(include_usb=include_usb[0]):
            if disk["partitions"]:
                for part in disk["partitions"]:
                    label = "    %s  (%s, %s)" % (part["path"], part["fstype"] or "none", part["size"])
                    if part["mountpoint"]:
                        label += "  - MOUNTED, not usable"
                    lines.append(label)
            else:
                lines.append("    %s  (%s, %s)" % (disk["path"], disk["transport"], disk["size"]))
        if unlimited[0]:
            for drive in cfg.drives:
                mountpoint = drive.effective_mountpoint(cfg.mount_root)
                lines.append("    network %s -> vdev file on %s" % (drive.name, mountpoint))
        return lines

    def render(message=""):
        _clear()
        print("=" * 78)
        print(" DriveMounter - RAID manager (software RAID via ZFS)")
        print("=" * 78)
        if message:
            print(" " + message)
            print("-" * 78)
        pools = raid_mod.pools()
        if pools:
            for pool in pools:
                print(" pool %s: %s" % (pool["name"], pool["state"]))
                for device in pool["devices"]:
                    print("     %s" % device)
        else:
            print(" No pools yet (or ZFS is not installed).")
        print("-" * 78)
        mode = ""
        if include_usb[0]:
            mode = "extended mode ON"
        if unlimited[0]:
            mode += (", " if mode else "") + "unlimited mode ON"
        if mode:
            print(" Mode: %s" % mode)
        print(" [v]iew possible storage  [c]reate pool  [d]estroy pool")
        print(" [k]eep-alive check  [q]uit")

    render()
    while True:
        key = _read_key().lower()
        if key == "q":
            return
        if key == "v":
            print("\n Which storage should be listed?")
            if not ask_modes():
                render("Mode change cancelled.")
                continue
            lines = possible_storage()
            print("\n Possible pool storage%s:" % (
                " (extended: USB included)" if include_usb[0] else "",
            ))
            if not lines:
                print(" (no storage found for this mode)")
            for line in lines:
                print(line)
            input("\n Press Enter...")
            render()
        elif key == "c":
            if not raid_mod.zfs_available():
                render("ZFS is not installed (zpool not found).")
                continue
            print("\n WARNING: this is NOT a hardware RAID! The pool is a")
            print(" SOFTWARE RAID created by ZFS. It only exists while the")
            print(" system AND this program are running - it is an emulated")
            print(" RAID, not a real stable fault-tolerant array.")
            if not _yes(" Do you understand this and want to continue?", default=False):
                render()
                continue
            name = _prompt(" Pool name", "")
            print(" Levels: 1=RAID0  2=RAID1  3=RAID5  4=RAID6  5=RAID10")
            level_map = {"1": "RAID0", "2": "RAID1", "3": "RAID5", "4": "RAID6", "5": "RAID10"}
            level = level_map.get(_prompt(" Level", "1"), "RAID0")

            print(" Devices: internal only by default.")
            if not ask_modes():
                render("Mode change cancelled.")
                continue

            all_found = disks_mod.list_disks(include_usb=include_usb[0])
            lines = []
            for disk in all_found:
                if disk["partitions"]:
                    for part in disk["partitions"]:
                        if part["mountpoint"]:
                            continue
                        lines.append(part["path"])
                else:
                    lines.append(disk["path"])
            if unlimited[0]:
                for drive in cfg.drives:
                    lines.append(drive.effective_mountpoint(cfg.mount_root).rstrip("/") + "/raid-vdev.img")
            if not lines:
                render("No usable devices found.")
                continue
            for index, device in enumerate(lines, 1):
                print("  (%d) %s" % (index, device))
            raw = _prompt(" Devices (numbers, comma separated)", "")
            try:
                numbers = [int(part) for part in raw.replace(" ", "").split(",") if part]
            except ValueError:
                numbers = []
            devices = [lines[n - 1] for n in numbers if 1 <= n <= len(lines)]
            ok, message = raid_mod.create_pool(name, level, devices)
            render(message)
        elif key == "d":
            name = _prompt(" Pool name to destroy", "")
            print(" ALL DATA ON ITS DEVICES WILL BE DESTROYED.")
            if _yes(" Are you sure?", default=False):
                ok, message = raid_mod.destroy_pool(name)
                render(message)
            else:
                render()
        elif key == "k":
            ok, messages = raid_mod.ensure_pools()
            render("\n".join(messages))


def _transfer(cfg):
    """Encrypted export/import: [1] mount data, [2] RAID data.

    Both directions need a password; exports are AES-256-GCM encrypted
    and contain the stored passwords (mounts) or the pool definitions
    (RAID)."""
    from . import transfer as transfer_mod
    print("\n What should be transferred?")
    print(" [1] Mount data (network drives INCLUDING their passwords)")
    print(" [2] RAID data (pool definitions: name, level, devices)")
    print(" [q] Back")
    key = _read_key()
    if key not in ("1", "2"):
        return
    kind = "mounts" if key == "1" else "raid"
    mode = input(" [e]xport or [i]mport? ").strip().lower()
    if mode not in ("e", "i"):
        return
    path = input(" File path: ").strip()
    if not path:
        return
    import getpass
    password = getpass.getpass(" Password for the file: ")
    if not password:
        print(" An empty password is not allowed.")
        return
    try:
        if mode == "e":
            if getpass.getpass(" Repeat the password: ") != password:
                print(" The passwords do not match.")
                return
            if kind == "mounts":
                message = transfer_mod.export_mounts(path, password, cfg)
            else:
                message = transfer_mod.export_raid(path, password)
        else:
            if kind == "mounts":
                replace = _yes(" Replace the whole drive list (instead of merging)?", False)
                message = transfer_mod.import_mounts(path, password, replace=replace, cfg=cfg)
            else:
                apply_pools = _yes(" Recreate pools that do not exist here right now?", False)
                message = transfer_mod.import_raid(path, password, apply=apply_pools)
        print(" " + message)
    except transfer_mod.TransferError as exc:
        print(" Failed: %s" % exc)
    input(" Press Enter to continue...")


def main(cfg_path=None):
    if not config.require_root():
        print("DriveMounter needs root permissions. Please run with sudo.")
        return 1
    if not sys.stdin.isatty():
        print("The text interface needs an interactive terminal.")
        return 1
    cfg = config.Config.load(cfg_path)
    message = ""
    while True:
        _render(cfg, message)
        message = ""
        key = _read_key().lower()
        if key == "q":
            return 0
        if key == "a":
            _edit(cfg)
        elif key == "e":
            drive = _select(cfg)
            if drive:
                _edit(cfg, drive)
        elif key == "d":
            _delete(cfg)
        elif key == "m":
            _mount(cfg)
        elif key == "u":
            _unmount(cfg)
        elif key == "t":
            _test(cfg)
        elif key == "l":
            _local_disks(cfg)
        elif key == "s":
            _scan_lan(cfg)
        elif key == "r":
            _raid_manager(cfg)
        elif key == "f":
            # Refresh (used to be [R] which collided with [r]aid manager -
            # hotkeys are case-insensitive, so R and r are the same key).
            message = " Refreshed."
        elif key == "x" or key == "i":
            _transfer(cfg)
        cfg = config.Config.load(cfg_path)
