#!/usr/bin/env python3
# Made with Open Code (AI) for the world
"""GUI verification script for the DriveMounter session changes.

Drives the real GTK window under the running desktop session:
1. main window opens (3 tabs),
2. LAN scan with a mocked result -> selectable target list,
3. 'Add selected' -> prefilled 'Add drive' dialog (all known values
   already filled in, anonymous checkbox present),
4. anonymous checkbox behaviour for SMB/NFS/SFTP.
Prints PASS/FAIL lines and writes screenshots next to the script.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DRIVEMOUNTER_ALLOW_NONROOT"] = "1"
os.environ["DRIVEMOUNTER_ETC"] = "/tmp/opencode/dm-gui-test/etc"
os.environ["DRIVEMOUNTER_VAR"] = "/tmp/opencode/dm-gui-test/var"
os.environ["DRIVEMOUNTER_RUN"] = "/tmp/opencode/dm-gui-test/run"
os.environ["DRIVEMOUNTER_SYSTEMD"] = "/tmp/opencode/dm-gui-test/systemd"

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from drivemounter import config, lan_scan  # noqa: E402

RESULTS = []
SHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))
    print(("PASS " if condition else "FAIL ") + name + ((" - " + detail) if detail else ""))


def shot(window, filename):
    try:
        import subprocess
        subprocess.run(["spectacle", "-b", "-n", "-w", "-o", os.path.join(SHOTS, filename)], timeout=30)
    except Exception as exc:  # noqa: BLE001
        print("note: no screenshot (%s)" % exc)


def fake_scan(max_workers=64):
    return [
        {"ip": "192.168.0.7", "services": ["smb"], "shares": "media,backup", "exports": ""},
        {"ip": "192.168.0.9", "services": ["smb", "nfs"], "shares": "public", "exports": "/volume1/media,/export/photos"},
    ]


lan_scan.scan = fake_scan

from drivemounter import gui  # noqa: E402  (import AFTER the fake scan is harmless)

window = gui.DriveMounterWindow(None)
window.show_all()
window.present()

# ---------------------------------------------------------------- step 1
def step_window(_):
    check("window-title", window.get_title() == "DriveMounter", window.get_title())
    check("tabs-count", window.tabs.get_n_pages() == 3, "n=%d" % window.tabs.get_n_pages())
    names = [window.tabs.get_tab_label_text(window.tabs.get_nth_page(i)) for i in range(3)]
    check("tab-names", names == ["Network drives", "Local disks", "RAID manager"], str(names))
    shot(window, "dm-main.png")

    # Pure helpers of the scan flow:
    rows = window._lan_scan_targets(fake_scan())
    kinds = [(r["type"], r["path"]) for r in rows]
    check(
        "scan-targets",
        ("smb", "media") in kinds
        and ("smb", "backup") in kinds
        and ("nfs", "/volume1/media") in kinds
        and ("nfs", "/export/photos") in kinds,
        str(kinds),
    )
    check(
        "prefill-name",
        window._prefill_name({"type": "smb", "host": "192.168.0.7", "path": "media", "services": "smb"}) == "media",
        window._prefill_name({"type": "smb", "host": "192.168.0.7", "path": "media", "services": "smb"}),
    )
    check(
        "prefill-name-fallback",
        window._prefill_name({"type": "nfs", "host": "192.168.0.9", "path": "", "services": "nfs"}) == "nfs-192-168-0-9",
    )

    # DriveDialog prefill (visible, but without run()):
    drive = config.Drive({
        "name": "media", "type": "smb", "host": "192.168.0.7",
        "remote_path": "media", "auto_mount": True, "enabled": True,
    })
    dialog = gui.DriveDialog(window, drive, prefill=True)
    dialog.show_all()
    check("dialog-title-add", dialog.get_title() == "Add drive", dialog.get_title())
    check("dialog-name", dialog.name_entry.get_text() == "media")
    check("dialog-host", dialog.host_entry.get_text() == "192.168.0.7")
    check("dialog-path", dialog.path_entry.get_text() == "media")
    check("dialog-type", dialog.type_combo.get_active_id() == "smb")
    check("dialog-anonymous-exists", dialog.anonymous_check is not None)
    check("dialog-anonymous-sensitive", dialog.anonymous_check.get_sensitive())
    shot(dialog, "dm-add-prefilled.png")
    dialog.destroy()
    GLib.timeout_add(400, step_scan, None)
    return False


def _find_dialog(prefix):
    for toplevel in Gtk.Window.list_toplevels():
        if (toplevel.get_title() or "").startswith(prefix):
            return toplevel
    return None


# ---------------------------------------------------------------- step 2
def step_scan(_):
    # on_scan_lan runs the picker with .run() - the timeout callbacks
    # keep working because run() recurses into Gtk.main.
    GLib.timeout_add(600, step_picker, None)
    window.on_scan_lan(None)
    return False


def step_picker(_):
    picker = _find_dialog("LAN scan")
    if picker is None:
        check("picker-open", False, "no dialog with LAN scan title")
        Gtk.main_quit()
        return False
    check("picker-open", True)
    # Find the tree view and tick two rows.
    tree = None
    for child in picker.get_content_area().get_children():
        if isinstance(child, Gtk.ScrolledWindow):
            tree = child.get_child()
    check("picker-tree", tree is not None)
    store = tree.get_model()
    # host1: shares media+backup (2 rows), host2: share public (1 row) +
    # exports /volume1/media + /export/photos (2 rows) = 5 targets.
    check("picker-rows", len(store) == 5, "rows=%d" % len(store))
    check("picker-first-kind", store[0][1] == "SMB share", store[0][1])
    check("picker-last-kind", store[4][1] == "NFS export", store[4][1])
    # tick row 0 (SMB share 'media') and row 4 (NFS export /export/photos)
    store[0][0] = True
    store[4][0] = True
    shot(picker, "dm-scan-picker.png")
    GLib.timeout_add(600, step_add_dialog, None)
    picker.response(Gtk.ResponseType.OK)
    return False


def step_add_dialog(_):
    # on_scan_lan now opens ONE prefilled dialog per selection - the
    # first one (SMB share 'media').
    dialog = _find_dialog("Add drive")
    if dialog is None:
        check("prefilled-dialog-open", False, "no 'Add drive' dialog after 'Add selected'")
        Gtk.main_quit()
        return False
    check("prefilled-dialog-open", True)
    check("prefilled-name", dialog.name_entry.get_text() == "media", dialog.name_entry.get_text())
    check("prefilled-host", dialog.host_entry.get_text() == "192.168.0.7", dialog.host_entry.get_text())
    check("prefilled-path", dialog.path_entry.get_text() == "media", dialog.path_entry.get_text())
    check("prefilled-type", dialog.type_combo.get_active_id() == "smb", dialog.type_combo.get_active_id())
    check("prefilled-user-required", dialog.user_entry.get_sensitive())
    shot(dialog, "dm-add-selected-smb.png")
    GLib.timeout_add(400, step_anonymous_toggle, None)
    return False


def step_anonymous_toggle(_):
    dialog = _find_dialog("Add drive")
    if dialog is None:
        Gtk.main_quit()
        return False
    # Tick anonymous: user/password/domain must grey out.
    dialog.anonymous_check.set_active(True)
    check("anon-user-greys-out", not dialog.user_entry.get_sensitive())
    check("anon-pass-greys-out", not dialog.pass_entry.get_sensitive())
    check("anon-domain-greys-out", not dialog.domain_entry.get_sensitive())
    dialog.anonymous_check.set_active(False)
    check("anon-user-returns", dialog.user_entry.get_sensitive())
    shot(dialog, "dm-add-anonymous.png")
    GLib.timeout_add(400, step_close_add, None)
    return False


def step_close_add(_):
    dialog = _find_dialog("Add drive")
    if dialog is None:
        Gtk.main_quit()
        return False
    GLib.timeout_add(600, step_add_second, None)
    dialog.response(Gtk.ResponseType.CANCEL)
    return False


def step_add_second(_):
    # The second selection (NFS export /volume1/media) follows.
    dialog = _find_dialog("Add drive")
    if dialog is None:
        # both cancelled - fine.
        GLib.timeout_add(200, step_nfs_types, None)
        return False
    check("second-prefilled-type", dialog.type_combo.get_active_id() == "nfs", dialog.type_combo.get_active_id())
    check("second-prefilled-path", dialog.path_entry.get_text() == "/export/photos", dialog.path_entry.get_text())
    dialog.anonymous_check.set_active(True)
    check("nfs-anonymous-allowed", dialog.anonymous_check.get_sensitive())
    GLib.timeout_add(300, step_close_second, None)
    return False


def step_close_second(_):
    dialog = _find_dialog("Add drive")
    if dialog is not None:
        dialog.response(Gtk.ResponseType.CANCEL)
    GLib.timeout_add(300, step_sftp_anon, None)
    return False


def step_sftp_anon(_):
    # SFTP has no anonymous access - the checkbox must be insensitive.
    drive = config.Drive({"name": "sftp-test", "type": "sftp", "host": "192.168.0.9", "remote_path": "/home/user"})
    dialog = gui.DriveDialog(window, drive, prefill=True)
    dialog.show_all()
    dialog.type_combo.set_active_id("sftp")
    check("sftp-anonymous-insensitive", not dialog.anonymous_check.get_sensitive())
    dialog.destroy()
    Gtk.main_quit()
    return False


GLib.timeout_add(600, step_window, None)
Gtk.main()

failed = [name for name, ok, _ in RESULTS if not ok]
print("\n%d checks, %d failed" % (len(RESULTS), len(failed)))
sys.exit(1 if failed else 0)
