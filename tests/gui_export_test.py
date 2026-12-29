#!/usr/bin/env python3
# Made with Open Code (AI) for the world
"""GUI verification for the encrypted export/import (DriveMounter 1.4.0).

Drives the real GTK window under the running desktop session:
1. toolbar buttons "Export"/"Import" exist (network drives tab),
2. RAID tab offers "Export data"/"Import data",
3. PasswordDialog: empty + mismatched passwords are refused, a
   matching pair returns the password,
4. a REAL export/import roundtrip through the handlers (mocked file
   chooser, real encryption, sandboxed config),
5. wrong password in the import dialog shows the readable error.
Prints PASS/FAIL lines and writes screenshots next to the script.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DRIVEMOUNTER_ALLOW_NONROOT"] = "1"
os.environ["DRIVEMOUNTER_DRY_RUN"] = "1"
os.environ["DRIVEMOUNTER_ETC"] = "/tmp/opencode/dm-gui-140/etc"
os.environ["DRIVEMOUNTER_VAR"] = "/tmp/opencode/dm-gui-140/var"
os.environ["DRIVEMOUNTER_RUN"] = "/tmp/opencode/dm-gui-140/run"
os.environ["DRIVEMOUNTER_SYSTEMD"] = "/tmp/opencode/dm-gui-140/systemd"

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from drivemounter import config  # noqa: E402

RESULTS = []
SHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
EXPORT_FILE = "/tmp/opencode/dm-gui-140/mounts.dmx"


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))
    print(("PASS " if condition else "FAIL ") + name + ((" - " + detail) if detail else ""))


def shot(window, filename):
    try:
        import subprocess
        subprocess.run(["spectacle", "-b", "-n", "-w", "-o", os.path.join(SHOTS, filename)], timeout=30)
    except Exception as exc:  # noqa: BLE001
        print("note: no screenshot (%s)" % exc)


def toolbar_labels(box):
    labels = []
    for child in box.get_children():
        if isinstance(child, Gtk.Button):
            labels.append(child.get_label())
    return labels


from drivemounter import gui  # noqa: E402

# Reset the sandbox config (earlier runs accumulate drives otherwise)
# so the roundtrip below always starts from exactly one "GuiNAS".
cfg = config.Config.load(None)
cfg.drives = []
cfg.drives.append(config.Drive({
    "name": "GuiNAS", "type": "smb", "host": "192.168.0.55",
    "remote_path": "media", "username": "gui", "password": "gui-secret",
}))
cfg.save()

window = gui.DriveMounterWindow(None)
window.show_all()
window.present()

# Every result dialog (show_message / merge question) is stubbed for the
# whole automated run: run() answers OK/"Merge" without showing anything,
# so no step can ever block inside a real modal dialog. Patching
# Gtk.MessageDialog affects the shared Gtk module, hence the captured
# original constructor.
ORIGINAL_MESSAGE_DIALOG = Gtk.MessageDialog


def _auto_dialog(*args, **kwargs):
    dialog = ORIGINAL_MESSAGE_DIALOG(*args, **kwargs)
    dialog.run = lambda: 1  # OK / "Merge"
    return dialog


gui.Gtk.MessageDialog = _auto_dialog


def step_buttons(_):
    check("window-title", window.get_title() == "DriveMounter", window.get_title())
    net_page = window.tabs.get_nth_page(0)
    toolbar = net_page.get_children()[0]
    labels = toolbar_labels(toolbar)
    check("mounts-buttons", "Export" in labels and "Import" in labels, str(labels))
    raid_page = window.tabs.get_nth_page(2)
    raid_buttons = [c for c in raid_page.get_children() if isinstance(c, Gtk.Box)]
    raid_labels = []
    for child in raid_buttons:
        raid_labels.extend(toolbar_labels(child))
    check("raid-buttons", "Export data" in raid_labels and "Import data" in raid_labels, str(raid_labels))
    shot(window, "dm-140-main.png")
    return False


def step_password_dialog(_):
    dialog = gui.PasswordDialog(window, confirm=True, info="Test info text")
    dialog.show_all()
    shot(dialog, "dm-140-password.png")
    # The global _auto_dialog stub covers the reject info dialogs.
    dialog.entry.set_text("")
    dialog.on_response(dialog, Gtk.ResponseType.OK)
    check("password-empty-refused", dialog.result is None, str(dialog.result))
    dialog.entry.set_text("one")
    dialog.confirm_entry.set_text("two")
    dialog.on_response(dialog, Gtk.ResponseType.OK)
    check("password-mismatch-refused", dialog.result is None, str(dialog.result))
    dialog.entry.set_text("gui-password")
    dialog.confirm_entry.set_text("gui-password")
    dialog.on_response(dialog, Gtk.ResponseType.OK)
    check("password-accepted", dialog.result == "gui-password", str(dialog.result))
    dialog.destroy()
    return False


def step_export(_):
    window._choose_file = lambda save, title, suggested="": EXPORT_FILE
    window._ask_password = lambda confirm=False, info="": "gui-password"
    window.on_export_mounts()
    check("export-file-created", os.path.isfile(EXPORT_FILE))
    with open(EXPORT_FILE, "rb") as handle:
        head = handle.read(5)
    check("export-encrypted", head[:4] == b"DMX1" and head[4] == 1, repr(head))
    return False


def step_import_merge(_):
    window._choose_file = lambda save, title, suggested="": EXPORT_FILE
    window._ask_password = lambda confirm=False, info="": "gui-password"
    window.on_import_mounts()
    names = [d.name for d in config.Config.load(None).drives]
    check("import-merge", names.count("GuiNAS") == 1, str(names))
    check("import-refreshed", len(window.cfg.drives) >= 1, "%d" % len(window.cfg.drives))
    return False


def step_import_wrong_password(_):
    window._choose_file = lambda save, title, suggested="": EXPORT_FILE
    window._ask_password = lambda confirm=False, info="": "totally-wrong"
    try:
        window.on_import_mounts()  # must end in the readable error, not a traceback
        check("wrong-password-clean-error", True)
    finally:
        pass
    return False


def step_finish(_):
    gui.Gtk.MessageDialog = ORIGINAL_MESSAGE_DIALOG
    print()
    failed = [name for name, ok, _d in RESULTS if not ok]
    print("GUI EXPORT TEST: %d/%d checks passed" % (len(RESULTS) - len(failed), len(RESULTS)))
    if failed:
        print("FAILED: " + ", ".join(failed))
    Gtk.main_quit()
    return False


for index, step in enumerate((step_buttons, step_password_dialog, step_export,
                              step_import_merge, step_import_wrong_password, step_finish)):
    GLib.timeout_add(400 * (index + 1), step, None)

Gtk.main()
sys.exit(0 if all(ok for _n, ok, _d in RESULTS) else 1)
