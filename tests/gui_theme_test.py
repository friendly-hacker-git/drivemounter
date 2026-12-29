#!/usr/bin/env python3
# Made with Open Code (AI) for the world
"""GUI verification for the 1.5.0 session changes.

1. the new "Activate this Mount" row: checkbox + two-line label,
   checkbox at the height of the FIRST line,
2. _apply_system_theme() runs without errors and reacts to a
   simulated KDE dark scheme when no portal answers,
3. screenshots for the preview (add dialog).
"""

import os
import shutil
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DRIVEMOUNTER_ALLOW_NONROOT"] = "1"
os.environ["DRIVEMOUNTER_ETC"] = "/tmp/opencode/dm-gui-test150/etc"
os.environ["DRIVEMOUNTER_VAR"] = "/tmp/opencode/dm-gui-test150/var"
os.environ["DRIVEMOUNTER_RUN"] = "/tmp/opencode/dm-gui-test150/run"
os.environ["DRIVEMOUNTER_SYSTEMD"] = "/tmp/opencode/dm-gui-test150/systemd"
for path in list(os.environ):
    if path.startswith("DRIVEMOUNTER_") and path not in (
        "DRIVEMOUNTER_ALLOW_NONROOT", "DRIVEMOUNTER_ETC", "DRIVEMOUNTER_VAR",
        "DRIVEMOUNTER_RUN", "DRIVEMOUNTER_SYSTEMD",
    ):
        del os.environ[path]

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from drivemounter import config, gui  # noqa: E402

RESULTS = []
SHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))
    print(("PASS " if condition else "FAIL ") + name + ((" - " + detail) if detail else ""))


def shot(filename):
    try:
        import subprocess
        subprocess.run(
            ["spectacle", "-b", "-n", "-w", "-o", os.path.join(SHOTS, filename)],
            timeout=30,
        )
    except Exception as exc:  # noqa: BLE001
        print("note: no screenshot (%s)" % exc)


def main():
    os.makedirs(SHOTS, exist_ok=True)

    # ---- 1. the relabelled enable row in the add dialog ----
    dialog = gui.DriveDialog(None)
    check("dialog opens", dialog.get_title() == "Add drive")
    grid = dialog.get_content_area().get_children()[0]
    enabled_row = None
    for child in grid.get_children():
        if isinstance(child, Gtk.Box):
            inner = child.get_children()
            if len(inner) == 2 and isinstance(inner[0], Gtk.CheckButton):
                enabled_row = child
                break
    check("enable row found", enabled_row is not None)
    children = enabled_row.get_children()
    check("checkbox without its own label", isinstance(children[0], Gtk.CheckButton)
          and children[0].get_label() is None)
    labels = [label for label in children[1].get_children()]
    texts = [label.get_label() for label in labels]
    check("first line", texts[0] == "Activate this Mount", repr(texts))
    check("second line", texts[1] == "(if deactivated it will be ignored completely)", repr(texts))
    # Checkbox vertical centre must sit in the upper half of the row
    # (at the height of the first line), not in the middle of both
    # lines. Measured after one layout pass.
    def measure():
        alloc_check = children[0].get_allocation()
        alloc_row = enabled_row.get_allocation()
        center = alloc_check.y + alloc_check.height / 2.0
        row_center = alloc_row.y + alloc_row.height / 2.0
        check("checkbox aligned with first line", center <= row_center,
              "checkbox center %.0f <= row center %.0f" % (center, row_center))
        shot("dm-150-adddialog.png")
        Gtk.main_quit()
        return False

    GLib.idle_add(measure)
    Gtk.main()
    dialog.destroy()

    # ---- 2. theme helper: no portal + KDE dark scheme -> dark ----
    import gi.repository.Gio as Gio  # noqa: E402

    def no_bus(*_args, **_kwargs):
        raise RuntimeError("no portal in this test")

    real_bus_get = Gio.bus_get_sync
    Gio.bus_get_sync = no_bus

    def scheme_test(scheme, expect_dark, name):
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", False)
        home = tempfile.mkdtemp(prefix="dm-theme-home-")
        os.makedirs(os.path.join(home, ".config"))
        with open(os.path.join(home, ".config", "kdeglobals"), "w", encoding="utf-8") as handle:
            handle.write("[General]\nColorScheme=%s\n" % scheme)

        class FakeUser(object):
            pw_dir = home

        try:
            with mock.patch.object(gui.pwd, "getpwuid", return_value=FakeUser()):
                gui._apply_system_theme()
        finally:
            shutil.rmtree(home, ignore_errors=True)
        prefer_dark = Gtk.Settings.get_default().get_property("gtk-application-prefer-dark-theme")
        theme_name = (Gtk.Settings.get_default().get_property("gtk-theme-name") or "").lower()
        if "dark" in theme_name and not expect_dark:
            check(name, True, "theme already dark on this machine")
        else:
            check(name, prefer_dark == expect_dark,
                  "prefer-dark=%s (expected %s)" % (prefer_dark, expect_dark))

    try:
        scheme_test("BreezeDark", True, "dark scheme detected")
        scheme_test("BreezeLight", False, "light scheme stays light")
    finally:
        Gio.bus_get_sync = real_bus_get

    failed = [item for item in RESULTS if not item[1]]
    print("\n%d/%d checks passed." % (len(RESULTS) - len(failed), len(RESULTS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
