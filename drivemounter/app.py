# Made with Open Code (AI) for the world
"""Command line entry point for DriveMounter."""

import argparse
import os
import shutil
import subprocess
import sys

from . import config, daemon, mounts


def _relaunch_gui_as_root():
    """GUI start without root: re-run the program via pkexec.

    pkexec resets the process environment, so the display variables of
    the calling desktop session are handed over explicitly - without
    them the root GUI could never open a window (the desktop entry
    looked 'dead'). Returns None when the relaunch is not possible.
    """
    if shutil.which("pkexec") is None or not sys.argv or not sys.argv[0]:
        return None
    program = os.path.abspath(sys.argv[0])
    if not os.path.isfile(program) or not os.access(program, os.X_OK):
        return None
    # Only useful when there IS a desktop session to hand over.
    if not any(os.environ.get(var) for var in ("DISPLAY", "WAYLAND_DISPLAY")):
        return None
    command = ["pkexec", "env"]
    for var in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "XAUTHORITY", "XDG_SESSION_TYPE"):
        value = os.environ.get(var, "")
        if value:
            command.append("%s=%s" % (var, value))
    command.extend([program, "--gui"])
    try:
        return subprocess.call(command)
    except OSError:
        return None


def _run_gui(cfg_path=None):
    if not config.require_root():
        code = _relaunch_gui_as_root()
        if code is not None:
            return code
        print("DriveMounter needs root permissions. Start it from the")
        print("application launcher (it asks for the admin password itself),")
        print("or run:  sudo drivemounter --gui")
        return 1
    # The session environment MUST be restored BEFORE the gui module is
    # imported: GTK opens its display connection at import time, and a
    # scrubbed environment (pkexec/sudo without handed-over variables)
    # would kill it for good - the window could then never open
    # (hardening applied 2026-12-31, same pattern as Linux Updater).
    from .sessionenv import adopt_desktop_session
    adopt_desktop_session()
    try:
        from . import gui
    except ImportError:
        print("GTK 3 is not available. Install python3-gi and gir1.2-gtk-3.0, or use --tui.")
        return 1
    return gui.main(cfg_path)


def _print_drives(cfg):
    if not cfg.drives:
        print("No drives configured.")
        return
    print("%-24s %-10s %-18s %-6s %s" % ("Name", "Type", "Status", "Auto", "Mount point"))
    print("-" * 92)
    for drive in cfg.drives:
        mountpoint = drive.effective_mountpoint(cfg.mount_root)
        if mounts.is_mounted(mountpoint):
            status = "mounted"
        elif mounts.is_manual_unmounted(drive.id):
            status = "unmounted (manual)"
        else:
            status = "not mounted"
        print("%-24s %-10s %-18s %-6s %s" % (
            drive.name[:24],
            config.TYPE_LABELS.get(drive.type, drive.type),
            status,
            "yes" if drive.auto_mount else "no",
            mountpoint,
        ))


def _get_drive(cfg, key):
    drive = cfg.find(key)
    if not drive:
        print("Drive not found: %s" % key)
        return None
    return drive


def build_parser():
    parser = argparse.ArgumentParser(
        prog=config.APP_COMMAND,
        description="%s - %s" % (config.APP_NAME, config.APP_TAGLINE),
    )
    parser.add_argument("--config", help="Alternative configuration file")
    parser.add_argument("--version", action="version", version="%s %s" % (config.APP_NAME, config.APP_VERSION))
    parser.add_argument("--gui", action="store_true", help="Open the GTK desktop interface")
    parser.add_argument("--tui", action="store_true", help="Open the text interface")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("gui", help="Open the GTK desktop interface")
    sub.add_parser("tui", help="Open the text interface")
    sub.add_parser("list", help="List configured drives")
    sub.add_parser("add", help="Add one drive with the guided form (needs a terminal)")
    sub.add_parser("apply", help="Write credentials and systemd units")
    sub.add_parser("daemon", help="Run the retry daemon in the foreground")

    mount = sub.add_parser("mount", help="Mount one drive")
    mount.add_argument("drive")
    mount.add_argument("--quiet", action="store_true")

    unmount = sub.add_parser("unmount", help="Unmount one drive")
    unmount.add_argument("drive")
    unmount.add_argument("--quiet", action="store_true")
    unmount.add_argument("--no-manual", action="store_true", help="Do not mark this as a manual unmount")

    test = sub.add_parser("test", help="Test whether the server is reachable")
    test.add_argument("drive")

    disks_cmd = sub.add_parser("disks", help="List local disks (internal by default)")
    disks_cmd.add_argument("--usb", action="store_true", help="Extended mode: include USB disks")

    mount_disk = sub.add_parser("mount-disk", help="Persistently mount local partitions/disks")
    mount_disk.add_argument("device", nargs="+", help="Device path(s), e.g. /dev/sda1")
    mount_disk.add_argument("--quiet", action="store_true")

    lan = sub.add_parser("lan-scan", help="Scan the local network for SMB/NFS storage")

    raid_cmd = sub.add_parser("raid", help="RAID manager (software RAID via ZFS)")
    raid_cmd.add_argument("action", choices=("list", "check"), nargs="?", default="list")
    raid_create = sub.add_parser("raid-create", help="Create a ZFS pool")
    raid_create.add_argument("name")
    raid_create.add_argument("level", choices=("RAID0", "RAID1", "RAID5", "RAID6", "RAID10"))
    raid_create.add_argument("device", nargs="+")
    raid_destroy = sub.add_parser("raid-destroy", help="Destroy a ZFS pool (DELETES ITS DATA)")
    raid_destroy.add_argument("name")

    export_mounts_cmd = sub.add_parser("export-mounts", help="Export all network drives (incl. passwords) encrypted")
    export_mounts_cmd.add_argument("file", help="Output file, e.g. drivemounter-mounts.dmx")
    export_mounts_cmd.add_argument("--password", help="File password (asked hidden if not given)")
    import_mounts_cmd = sub.add_parser("import-mounts", help="Import network drives from an encrypted export")
    import_mounts_cmd.add_argument("file")
    import_mounts_cmd.add_argument("--password")
    import_mounts_cmd.add_argument("--replace", action="store_true", help="Replace all existing drives instead of merging")
    export_raid_cmd = sub.add_parser("export-raid", help="Export the RAID pool definitions encrypted")
    export_raid_cmd.add_argument("file", help="Output file, e.g. drivemounter-raid.dmx")
    export_raid_cmd.add_argument("--password")
    import_raid_cmd = sub.add_parser("import-raid", help="Import RAID pool definitions from an encrypted export")
    import_raid_cmd.add_argument("file")
    import_raid_cmd.add_argument("--password")
    import_raid_cmd.add_argument("--apply", action="store_true", help="Also recreate pools that do not exist yet (asks first)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.gui:
        args.command = "gui"
    elif args.tui:
        args.command = "tui"

    if args.command in (None, "tui") and args.command is None:
        if not sys.stdin.isatty():
            parser.print_help()
            return 1

    if args.command in ("tui", "apply", "daemon", "add") and not config.require_root():
        print("DriveMounter needs root permissions. Please run with sudo or pkexec.")
        return 1

    if args.command == "gui":
        return _run_gui(args.config)
    if args.command in (None, "tui"):
        from . import tui
        return tui.main(args.config)
    if args.command == "list":
        _print_drives(config.Config.load(args.config))
        return 0
    if args.command == "add":
        if not sys.stdin.isatty():
            print("The guided form needs an interactive terminal.")
            return 1
        cfg = config.Config.load(args.config)
        from . import tui
        tui.add_drive(cfg)
        return 0
    if args.command == "apply":
        cfg = config.Config.load(args.config)
        cfg.ensure_dirs()
        ok, message = mounts.regenerate_units(cfg)
        mounts.apply_credentials(cfg)
        print(message)
        return 0 if ok else 1
    if args.command == "daemon":
        return daemon.main(args.config)
    if args.command == "mount":
        cfg = config.Config.load(args.config)
        drive = _get_drive(cfg, args.drive)
        if not drive:
            return 1
        mounts.set_manual_unmount(drive.id, False)
        ok, message = mounts.mount_drive(drive, cfg)
        if not args.quiet:
            print(message)
        return 0 if ok else 1
    if args.command == "unmount":
        cfg = config.Config.load(args.config)
        drive = _get_drive(cfg, args.drive)
        if not drive:
            return 1
        ok, message = mounts.unmount_drive(drive, cfg, manual=not args.no_manual)
        if not args.quiet:
            print(message)
        return 0 if ok else 1
    if args.command == "test":
        cfg = config.Config.load(args.config)
        drive = _get_drive(cfg, args.drive)
        if not drive:
            return 1
        ok, message = mounts.test_connection(drive)
        print(message)
        return 0 if ok else 1

    # ---- local disks (task 8) ----
    if args.command == "disks":
        from . import disks as disks_mod
        found = disks_mod.list_disks(include_usb=args.usb)
        if not found:
            print("No disks found.")
            return 0
        for disk in found:
            icon = "HDD" if not disk["usb"] else "USB"
            print("%s  %s  %-8s  %-10s  %s" % (icon, disk["path"], disk["size"], disk["transport"], disk["model"]))
            for part in disk["partitions"]:
                state = "mounted at " + part["mountpoint"] if part["mountpoint"] else "not mounted"
                print("    %s  %-8s  %-12s  %s" % (part["path"], part["size"], part["fstype"] or "none", state))
        return 0

    if args.command == "mount-disk":
        if not config.require_root():
            print("DriveMounter needs root permissions. Please run with sudo or pkexec.")
            return 1
        from . import localmounts
        ok_count = 0
        for device in args.device:
            ok, message = localmounts.mount_local(device)
            if not args.quiet:
                print(message)
            if ok:
                ok_count += 1
        return 0 if ok_count == len(args.device) else 1

    if args.command == "lan-scan":
        from . import lan_scan
        print("Scanning the local network (SMB 445, NFS 2049) ...")
        hosts = lan_scan.scan()
        if not hosts:
            print("No network storage found.")
            return 0
        for host in hosts:
            line = "%s  [%s]" % (host["ip"], "+".join(host["services"]))
            if host.get("shares"):
                line += "  shares: %s" % host["shares"]
            if host.get("exports"):
                line += "  exports: %s" % host["exports"]
            print(line)
        print("Add one with: drivemounter add (type smb or nfs, host = IP).")
        return 0

    # ---- RAID manager (task 8) ----
    if args.command == "raid":
        from . import raid as raid_mod
        if args.action == "check":
            ok, messages = raid_mod.ensure_pools()
            for message in messages:
                print(message)
            return 0 if ok else 1
        pools = raid_mod.pools()
        if not pools:
            print("No ZFS pools (or ZFS is not installed).")
            return 0
        for pool in pools:
            print("pool %s: %s" % (pool["name"], pool["state"]))
            for device in pool["devices"]:
                print("    %s" % device)
        return 0

    if args.command == "raid-create":
        if not config.require_root():
            print("DriveMounter needs root permissions. Please run with sudo or pkexec.")
            return 1
        from . import raid as raid_mod
        print("WARNING: this is NOT a hardware RAID. The pool is a SOFTWARE RAID")
        print("created by ZFS - an emulated RAID that only exists while the system")
        print("AND this program are running, not a real stable fault-tolerant array.")
        confirm = input("Do you understand this and want to continue? [y/N]: ").strip().lower()
        if confirm not in ("y", "yes", "j", "ja"):
            print("Cancelled.")
            return 1
        ok, message = raid_mod.create_pool(args.name, args.level, list(args.device))
        print(message)
        if ok:
            raid_mod.record_pool(args.name, args.level, list(args.device))
        return 0 if ok else 1

    if args.command == "raid-destroy":
        if not config.require_root():
            print("DriveMounter needs root permissions. Please run with sudo or pkexec.")
            return 1
        from . import raid as raid_mod
        print("ALL DATA ON THE POOL'S DEVICES WILL BE DESTROYED.")
        confirm = input("Really destroy pool '%s'? [y/N]: " % args.name).strip().lower()
        if confirm not in ("y", "yes", "j", "ja"):
            print("Cancelled.")
            return 1
        ok, message = raid_mod.destroy_pool(args.name)
        print(message)
        if ok:
            raid_mod.remove_pool_record(args.name)
        return 0 if ok else 1

    # ---- encrypted export/import (mounts + raid, kept separate) ----
    if args.command in ("export-mounts", "import-mounts", "export-raid", "import-raid"):
        if not config.require_root():
            print("DriveMounter needs root permissions. Please run with sudo or pkexec.")
            return 1
        from . import transfer
        if args.password:
            password = args.password
        else:
            import getpass
            password = getpass.getpass("Password for the export file: ")
            if not password:
                print("An empty password is not allowed.")
                return 1
            if args.command.startswith("export-"):
                if getpass.getpass("Repeat the password: ") != password:
                    print("The passwords do not match.")
                    return 1
        try:
            if args.command == "export-mounts":
                print(transfer.export_mounts(args.file, password))
            elif args.command == "import-mounts":
                print(transfer.import_mounts(args.file, password, replace=args.replace))
            elif args.command == "export-raid":
                print(transfer.export_raid(args.file, password))
            else:  # import-raid
                if args.apply:
                    print("WARNING: pools that do not exist yet are recreated with zpool")
                    print("create. ALL DATA ON THOSE DEVICES IS DESTROYED, and this is")
                    print("still the emulated software RAID, not a hardware one.")

                    def _confirm(name, level, devices):
                        answer = input(
                            "Recreate pool '%s' (%s, %s)? [y/N]: " % (name, level, ", ".join(devices))
                        ).strip().lower()
                        return answer in ("y", "yes", "j", "ja")

                    print(transfer.import_raid(args.file, password, apply=True, confirm=_confirm))
                else:
                    print(transfer.import_raid(args.file, password))
        except transfer.TransferError as exc:
            print("Import/export failed: %s" % exc)
            return 1
        return 0
    parser.print_help()
    return 1
