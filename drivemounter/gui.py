# Made with Open Code (AI) for the world
"""GTK 3 desktop interface for DriveMounter."""

import os
import pwd

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from . import config, mounts, notify  # noqa: E402


def _apply_system_theme():
    """Adapts the window colours to the system colour scheme.

    GTK alone does not follow the desktop's dark mode on every
    distribution (e.g. KDE without a configured GTK style shows a
    light window even in a dark session). The preference is therefore
    read explicitly:

      1. an already dark GTK theme name wins (nothing to do),
      2. the freedesktop portal colour scheme (KDE, GNOME, ...),
      3. KDE's kdeglobals colour scheme as a fallback,
      4. no information at all -> dark (the project's fallback design).

    An explicit GTK_THEME environment variable is always respected.
    """
    if os.environ.get("GTK_THEME"):
        return
    settings = Gtk.Settings.get_default()
    if settings is None:
        # No display connection (headless start / GTK could not
        # initialize): nothing to adapt - creating the window reports
        # display problems with a clear message of its own.
        return
    theme = (settings.get_property("gtk-theme-name") or "").lower()
    if "dark" in theme or "black" in theme:
        return
    dark = None  # None = unknown, True/False = clear answer
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = bus.call_sync(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.Settings",
            "Read",
            GLib.Variant("(ss)", ("org.freedesktop.appearance", "color-scheme")),
            GLib.VariantType("(v)"),
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        )
        value = reply.unpack()[0].unpack()
        if value == 1:
            dark = True
        elif value == 2:
            dark = False
    except Exception:  # noqa: BLE001 - detection is best effort
        dark = None
    if dark is None:
        # KDE fallback: the colour scheme name in the invoking user's
        # kdeglobals (the GUI often runs as root via pkexec).
        try:
            uid = int(os.environ.get("PKEXEC_UID") or os.environ.get("SUDO_UID") or os.getuid())
            home = pwd.getpwuid(uid).pw_dir
        except (KeyError, ValueError):
            home = os.path.expanduser("~")
        try:
            with open(os.path.join(home, ".config", "kdeglobals"), "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            text = ""
        scheme = ""
        in_general = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                in_general = stripped == "[General]"
                continue
            if in_general and stripped.lower().startswith("colorscheme="):
                scheme = stripped.split("=", 1)[1].strip().lower()
                break
        if scheme:
            dark = "dark" in scheme or "black" in scheme
    if dark is None or dark:
        settings.set_property("gtk-application-prefer-dark-theme", True)


class DriveDialog(Gtk.Dialog):
    def __init__(self, parent, drive=None, prefill=False):
        """drive=None: an empty new drive. prefill=True: the drive data
        comes from the LAN scan - the dialog behaves like "Add" (the
        result is NOT yet part of the configuration) but shows the
        suggested values from the scan."""
        self.editing = drive is not None and not prefill
        self.prefill = prefill
        self.drive = drive or config.Drive()
        title = "Edit drive" if self.editing else "Add drive"
        Gtk.Dialog.__init__(self, title=title, transient_for=parent, modal=True)
        self.set_default_size(520, 560)
        self.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.OK)
        self.result = None

        grid = Gtk.Grid(column_spacing=10, row_spacing=8, margin=14)
        self.get_content_area().add(grid)
        row = 0

        grid.attach(Gtk.Label(label="Name", xalign=0), 0, row, 1, 1)
        self.name_entry = Gtk.Entry()
        self.name_entry.set_text(self.drive.name)
        grid.attach(self.name_entry, 1, row, 1, 1)
        row += 1

        grid.attach(Gtk.Label(label="Type", xalign=0), 0, row, 1, 1)
        self.type_combo = Gtk.ComboBoxText()
        for drive_type in config.DRIVE_TYPES:
            self.type_combo.append(drive_type, config.TYPE_LABELS[drive_type])
        # A fresh Drive() defaults to "smb", a scan prefill brings its own
        # type (NFS exports must NOT fall back to SMB here).
        self.type_combo.set_active_id(self.drive.type)
        self.type_combo.connect("changed", self.on_type_changed)
        grid.attach(self.type_combo, 1, row, 1, 1)
        row += 1

        grid.attach(Gtk.Label(label="Host / IP", xalign=0), 0, row, 1, 1)
        self.host_entry = Gtk.Entry()
        self.host_entry.set_text(self.drive.host)
        grid.attach(self.host_entry, 1, row, 1, 1)
        row += 1

        self.path_label = Gtk.Label(label="Share / path", xalign=0)
        grid.attach(self.path_label, 0, row, 1, 1)
        self.path_entry = Gtk.Entry()
        self.path_entry.set_text(self.drive.remote_path)
        grid.attach(self.path_entry, 1, row, 1, 1)
        row += 1

        self.user_label = Gtk.Label(label="User name", xalign=0)
        grid.attach(self.user_label, 0, row, 1, 1)
        self.user_entry = Gtk.Entry()
        self.user_entry.set_text(self.drive.username)
        grid.attach(self.user_entry, 1, row, 1, 1)
        row += 1

        self.pass_label = Gtk.Label(label="Password", xalign=0)
        grid.attach(self.pass_label, 0, row, 1, 1)
        self.pass_entry = Gtk.Entry()
        self.pass_entry.set_visibility(False)
        self.pass_entry.set_placeholder_text("Leave empty to keep the stored password")
        grid.attach(self.pass_entry, 1, row, 1, 1)
        row += 1

        self.domain_label = Gtk.Label(label="Domain", xalign=0)
        grid.attach(self.domain_label, 0, row, 1, 1)
        self.domain_entry = Gtk.Entry()
        self.domain_entry.set_text(self.drive.domain)
        grid.attach(self.domain_entry, 1, row, 1, 1)
        row += 1

        # Anonymous/guest access (SMB and NFS): no user name, no password -
        # SMB then mounts with the "guest" option, NFS needs no credentials
        # anyway (the server decides what the client may read/write).
        self.anonymous_check = Gtk.CheckButton(label="Anonymous access (guest, no login)")
        self.anonymous_check.set_active(self.drive.anonymous)
        self.anonymous_check.connect("toggled", self.on_anonymous_toggled)
        grid.attach(self.anonymous_check, 0, row, 2, 1)
        row += 1

        grid.attach(Gtk.Label(label="Mount point", xalign=0), 0, row, 1, 1)
        self.mount_entry = Gtk.Entry()
        self.mount_entry.set_text(self.drive.mountpoint)
        self.mount_entry.set_placeholder_text("Empty = /mnt/drivemounter/<name>")
        grid.attach(self.mount_entry, 1, row, 1, 1)
        row += 1

        grid.attach(Gtk.Label(label="Extra options", xalign=0), 0, row, 1, 1)
        self.options_entry = Gtk.Entry()
        self.options_entry.set_text(self.drive.options)
        grid.attach(self.options_entry, 1, row, 1, 1)
        row += 1

        self.auto_check = Gtk.CheckButton(label="Mount automatically at boot")
        self.auto_check.set_active(self.drive.auto_mount if self.editing else True)
        grid.attach(self.auto_check, 0, row, 2, 1)
        row += 1

        # "Activate this Mount": a plain "Enable" could mean anything.
        # The checkbox sits at the height of the FIRST label line; the
        # explanation follows as a second line next to it.
        self.enabled_check = Gtk.CheckButton()
        self.enabled_check.set_active(self.drive.enabled if self.editing else True)
        self.enabled_check.set_valign(Gtk.Align.START)  # indicator at the first line
        enabled_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        enabled_row.pack_start(self.enabled_check, False, False, 0)
        enabled_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        enabled_text.pack_start(Gtk.Label(label="Activate this Mount", xalign=0), False, False, 0)
        enabled_text.pack_start(
            Gtk.Label(label="(if deactivated it will be ignored completely)", xalign=0),
            False, False, 0,
        )
        enabled_row.pack_start(enabled_text, False, False, 0)
        grid.attach(enabled_row, 0, row, 2, 1)

        self.on_type_changed(self.type_combo)
        self.connect("response", self.on_response)
        self.show_all()

    def on_type_changed(self, combo):
        drive_type = combo.get_active_id() or "smb"
        labels = {
            "smb": "Share (e.g. media)",
            "nfs": "Export path (e.g. /volume1/media)",
            "sftp": "Remote path (e.g. /home/user/files)",
            "webdav": "URL path (e.g. /remote.php/dav/files/user)",
        }
        self.path_label.set_text(labels.get(drive_type, "Remote path"))
        anonymous_allowed = drive_type in ("smb", "nfs")
        self.anonymous_check.set_sensitive(anonymous_allowed)
        if not anonymous_allowed:
            self.anonymous_check.set_active(False)
        self.on_anonymous_toggled(self.anonymous_check)

    def on_anonymous_toggled(self, button):
        anonymous = button.get_active() and button.get_sensitive()
        needs_user = self.type_combo.get_active_id() in ("smb", "sftp", "webdav") and not anonymous
        self.user_label.set_sensitive(needs_user)
        self.user_entry.set_sensitive(needs_user)
        self.pass_label.set_sensitive(needs_user)
        self.pass_entry.set_sensitive(needs_user)
        is_smb = self.type_combo.get_active_id() == "smb" and not anonymous
        self.domain_label.set_sensitive(is_smb)
        self.domain_entry.set_sensitive(is_smb)

    def build_drive(self):
        drive = self.drive
        drive.name = self.name_entry.get_text().strip()
        drive.type = self.type_combo.get_active_id() or "smb"
        drive.host = self.host_entry.get_text().strip()
        drive.remote_path = self.path_entry.get_text().strip()
        drive.username = self.user_entry.get_text().strip()
        password = self.pass_entry.get_text()
        if password:
            drive.password = password
        drive.domain = self.domain_entry.get_text().strip()
        drive.anonymous = self.anonymous_check.get_active() and drive.type in ("smb", "nfs")
        drive.mountpoint = self.mount_entry.get_text().strip()
        drive.options = self.options_entry.get_text().strip()
        drive.auto_mount = self.auto_check.get_active()
        drive.enabled = self.enabled_check.get_active()
        return drive

    def on_response(self, dialog, response_id):
        if response_id != Gtk.ResponseType.OK:
            return
        drive = self.build_drive()
        errors = drive.validate()
        if errors:
            message = Gtk.MessageDialog(
                transient_for=self,
                flags=0,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.OK,
                text="Please check the input.",
            )
            message.format_secondary_text(" ".join(errors))
            message.run()
            message.destroy()
            self.stop_emission_by_name("response")
            return
        self.result = drive


class PasswordDialog(Gtk.Dialog):
    """Hidden password entry for the encrypted export/import files.

    confirm=True asks twice (export), otherwise a single field is
    enough (import - the password is verified by the encryption).
    """

    def __init__(self, parent, confirm=False, info=""):
        Gtk.Dialog.__init__(
            self,
            title="Password for the export file",
            transient_for=parent,
            modal=True,
        )
        self.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "OK", Gtk.ResponseType.OK)
        self.result = None
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=14)
        self.get_content_area().add(box)
        if info:
            label = Gtk.Label(xalign=0)
            label.set_markup("<small>%s</small>" % info)
            label.set_line_wrap(True)
            box.pack_start(label, False, False, 0)

        def add_field(title):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.pack_start(Gtk.Label(label=title, xalign=0), False, False, 0)
            entry = Gtk.Entry()
            entry.set_visibility(False)
            entry.set_property("width-chars", 24)
            row.pack_start(entry, True, True, 0)
            box.pack_start(row, False, False, 0)
            return entry

        self.entry = add_field("Password:")
        self.confirm_entry = add_field("Repeat:") if confirm else None
        check = Gtk.CheckButton(label="Show the password")
        check.connect("toggled", self.on_toggle_visibility)
        box.pack_start(check, False, False, 0)
        self.connect("response", self.on_response)
        self.show_all()

    def on_toggle_visibility(self, button):
        visible = button.get_active()
        self.entry.set_visibility(visible)
        if self.confirm_entry is not None:
            self.confirm_entry.set_visibility(visible)

    def on_response(self, dialog, response_id):
        if response_id != Gtk.ResponseType.OK:
            return
        password = self.entry.get_text()
        if not password:
            self._reject("The password must not be empty.")
            return
        if self.confirm_entry is not None and password != self.confirm_entry.get_text():
            self._reject("The passwords do not match.")
            return
        self.result = password

    def _reject(self, message):
        info = Gtk.MessageDialog(
            transient_for=self, flags=0, message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK, text=message,
        )
        info.run()
        info.destroy()
        self.stop_emission_by_name("response")


class DriveMounterWindow(Gtk.Window):
    def __init__(self, cfg_path=None):
        Gtk.Window.__init__(self, title="DriveMounter")
        self.cfg_path = cfg_path
        self.cfg = config.Config.load(cfg_path)
        self.set_default_size(980, 560)
        self.set_border_width(0)
        self.connect("destroy", Gtk.main_quit)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(outer)

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        header.set_border_width(14)
        title = Gtk.Label(xalign=0)
        title.set_markup("<span size='x-large' weight='bold'>DriveMounter</span>")
        subtitle = Gtk.Label(xalign=0, label=config.APP_TAGLINE)
        header.pack_start(title, False, False, 0)
        header.pack_start(subtitle, False, False, 0)
        outer.pack_start(header, False, False, 0)

        # The status bar exists FIRST - the tabs below already report
        # into it while they build their content.
        self.status_label = Gtk.Label(xalign=0)
        self.status_label.set_margin_start(8)
        self.status_label.set_margin_end(8)
        self.status_label.set_margin_top(4)
        self.status_label.set_margin_bottom(4)

        # Three tabs: the known network drives, the NEW local disk view
        # (GParted style, internal drives by default) and the NEW RAID
        # manager (software RAIDs on top of ZFS).
        self.tabs = Gtk.Notebook()
        self.tabs.set_border_width(10)
        outer.pack_start(self.tabs, True, True, 0)

        # ---- TAB 1: network drives (the previous window content) ----
        net_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, callback in (
            ("Add", self.on_add),
            ("Edit", self.on_edit),
            ("Delete", self.on_delete),
            ("Mount", self.on_mount),
            ("Unmount", self.on_unmount),
            ("Test", self.on_test),
            ("Refresh", self.refresh),
            ("Scan LAN", self.on_scan_lan),
            ("Export", self.on_export_mounts),
            ("Import", self.on_import_mounts),
        ):
            button = Gtk.Button(label=label)
            button.connect("clicked", callback)
            toolbar.pack_start(button, False, False, 0)
        net_box.pack_start(toolbar, False, False, 0)

        self.store = Gtk.ListStore(str, str, str, str, str, str)
        self.tree = Gtk.TreeView(model=self.store)
        for index, title_text in enumerate(("Name", "Type", "Status", "Auto", "Mount point")):
            renderer = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(title_text, renderer, text=index)
            column.set_resizable(True)
            self.tree.append_column(column)
        self.tree.connect("row-activated", lambda *_: self.on_edit(None))
        scroller = Gtk.ScrolledWindow()
        scroller.set_hexpand(True)
        scroller.set_vexpand(True)
        scroller.add(self.tree)
        net_box.pack_start(scroller, True, True, 0)
        self.tabs.append_page(net_box, Gtk.Label(label="Network drives"))

        # ---- TAB 2: local disks (GParted-style view) ----
        self.build_disks_tab()

        # ---- TAB 3: RAID manager ----
        self.build_raid_tab()

        outer.pack_start(self.status_label, False, False, 0)

        footer = Gtk.Label(xalign=0.5, label=config.BRANDING)
        footer.set_margin_start(6)
        footer.set_margin_end(6)
        footer.set_margin_top(3)
        footer.set_margin_bottom(6)
        outer.pack_start(footer, False, False, 0)

        self.refresh()
        self.refresh_disks()
        self.refresh_raid_devices()
        # RAID pools are checked at every program start and kept running.
        self.raid_startup_check()

    # ================================================================
    #  TAB 2: LOCAL DISKS
    # ================================================================
    def build_disks_tab(self):
        from . import disks as disks_mod

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.usb_check = Gtk.CheckButton(label="Extended mode (include USB disks)")
        self.usb_check.connect("toggled", self.on_usb_toggled)
        head.pack_start(self.usb_check, False, False, 0)
        self.disks_refresh_button = Gtk.Button(label="Refresh")
        self.disks_refresh_button.connect("clicked", lambda *_: self.refresh_disks())
        head.pack_end(self.disks_refresh_button, False, False, 0)
        box.pack_start(head, False, False, 0)

        # GParted-style tree: one row per disk (with an HDD symbol),
        # its partitions indented below. Every row has a checkbox;
        # clicking the DISK checkbox selects ALL its partitions.
        self.disk_store = Gtk.TreeStore(bool, str, str, str, str)
        self.disk_tree = Gtk.TreeView(model=self.disk_store)

        toggle = Gtk.CellRendererToggle()
        toggle.connect("toggled", self.on_disk_toggled)
        column_sel = Gtk.TreeViewColumn("", toggle, active=0)
        self.disk_tree.append_column(column_sel)

        renderer = Gtk.CellRendererText()
        column_dev = Gtk.TreeViewColumn("Device", renderer, text=1)
        column_dev.set_min_width(160)
        self.disk_tree.append_column(column_dev)

        column_size = Gtk.TreeViewColumn("Size", renderer, text=2)
        self.disk_tree.append_column(column_size)

        column_fs = Gtk.TreeViewColumn("Filesystem", renderer, text=3)
        self.disk_tree.append_column(column_fs)

        column_state = Gtk.TreeViewColumn("Mounted at", renderer, text=4)
        self.disk_tree.append_column(column_state)

        scroller = Gtk.ScrolledWindow()
        scroller.set_hexpand(True)
        scroller.set_vexpand(True)
        scroller.add(self.disk_tree)
        box.pack_start(scroller, True, True, 0)

        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        hint = Gtk.Label(xalign=0)
        hint.set_markup(
            "<small>Only internal disks (SATA, M.2, legacy) are shown by default. "
            "Click a disk checkbox to select all its partitions.</small>"
        )
        bottom.pack_start(hint, False, False, 0)
        mount_button = Gtk.Button(label="Mount selected")
        mount_button.connect("clicked", self.on_mount_selected)
        bottom.pack_end(mount_button, False, False, 0)
        box.pack_start(bottom, False, False, 0)

        self.tabs.append_page(box, Gtk.Label(label="Local disks"))

    def on_usb_toggled(self, button):
        if not button.get_active():
            self.refresh_disks()
            return
        # Unlocking USB disks needs the explicit warning first.
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True,
            message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.NONE,
            text="Extended mode: USB disks are included",
        )
        dialog.format_secondary_text(
            "Wrong use of the extended mode can cause problems: USB disks "
            "can disconnect at any time, and mounting whole USB disks or "
            "the wrong partition may lead to data loss.\n\n"
            "Do you understand this and want to continue?"
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Understood and continue", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            button.set_active(False)
            return
        self.refresh_disks()

    def refresh_disks(self):
        from . import disks as disks_mod
        self.disk_store.clear()
        include_usb = self.usb_check.get_active()
        try:
            found = disks_mod.list_disks(include_usb=include_usb)
        except Exception as exc:  # noqa: BLE001 - reported in the status bar
            self.set_status("Could not list disks: %s" % exc)
            return
        for disk in found:
            icon = "\u25AE HDD" if not disk["usb"] else "\u25AE USB"
            row = self.disk_store.append(None, [
                False,
                "%s  %s  (%s)" % (icon, disk["path"], disk["transport"]),
                disk["size"],
                disk["model"] or "-",
                "",
            ])
            for part in disk["partitions"]:
                self.disk_store.append(row, [
                    False,
                    "    %s" % part["path"],
                    part["size"],
                    "%s%s" % (part["fstype"] or "none", (" - " + part["label"]) if part["label"] else ""),
                    part["mountpoint"] or "not mounted",
                ])
        self.set_status(
            "%d disk(s) listed.%s"
            % (len(found), " (extended mode: USB included)" if include_usb else "")
        )

    def on_disk_toggled(self, _renderer, path):
        model = self.disk_store
        iterator = model.get_iter(path)
        if iterator is None:
            return
        new_state = not model[iterator][0]
        model[iterator][0] = new_state
        # Whole disk row? -> select/deselect ALL its partitions.
        if model.iter_depth(iterator) == 0:
            child = model.iter_children(iterator)
            while child is not None:
                model[child][0] = new_state
                child = model.iter_next(child)

    def on_mount_selected(self, _button):
        from . import localmounts
        model = self.disk_store
        selected = []
        def walk(iterator):
            while iterator is not None:
                if model.iter_depth(iterator) == 1 and model[iterator][0]:
                    selected.append(str(model[iterator][1]).strip())
                walk(model.iter_children(iterator))
                iterator = model.iter_next(iterator)
        walk(model.get_iter_first())
        if not selected:
            self.show_message("Nothing selected", "Tick at least one partition to mount.")
            return
        listing = "\n".join(selected)
        sure = Gtk.MessageDialog(
            transient_for=self, modal=True,
            message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.NONE,
            text="Are you sure?",
        )
        sure.format_secondary_text(
            "These partitions will be mounted under /media/drivemounter "
            "(persistent across reboots):\n\n%s" % listing
        )
        sure.add_button("No", Gtk.ResponseType.CANCEL)
        sure.add_button("Yes, mount", Gtk.ResponseType.OK)
        sure.set_default_response(Gtk.ResponseType.CANCEL)
        response = sure.run()
        sure.destroy()
        if response != Gtk.ResponseType.OK:
            return
        ok_count = 0
        for device in selected:
            ok, message = localmounts.mount_local(device)
            self.set_status(message)
            if ok:
                ok_count += 1
        self.show_message(
            "Local disks mounted",
            "%d of %d partition(s) mounted.\n%s"
            % (ok_count, len(selected), "See the status bar for details."),
            Gtk.MessageType.INFO if ok_count == len(selected) else Gtk.MessageType.WARNING,
        )
        self.refresh_disks()

    # ================================================================
    #  LAN SCAN (network drives tab)
    # ================================================================
    def _lan_scan_targets(self, hosts):
        """Flattens the scan result into one row per mountable target.

        Every SMB share and every NFS export becomes its own row; hosts
        without detail information (no smbclient/showmount installed)
        keep one row per detected service so they stay selectable too.
        """
        rows = []
        for host in hosts:
            services = "+".join(host["services"])
            shares = [item.strip() for item in (host.get("shares") or "").split(",") if item.strip()]
            exports = [item.strip() for item in (host.get("exports") or "").split(",") if item.strip()]
            for share in shares:
                rows.append({"type": "smb", "host": host["ip"], "path": share, "services": services})
            for export in exports:
                rows.append({"type": "nfs", "host": host["ip"], "path": export, "services": services})
            if not shares and "smb" in host["services"]:
                rows.append({"type": "smb", "host": host["ip"], "path": "", "services": services})
            if not exports and "nfs" in host["services"]:
                rows.append({"type": "nfs", "host": host["ip"], "path": "", "services": services})
        return rows

    def _prefill_name(self, row):
        """A useful default name for a scanned target."""
        path = row["path"].strip("/").split("/")[-1] if row["path"] else ""
        if path:
            return path
        return "%s-%s" % (row["type"], row["host"].replace(".", "-"))

    def on_scan_lan(self, _button):
        from . import lan_scan
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True,
            message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.NONE,
            text="Scanning the local network ...",
        )
        dialog.format_secondary_text("SMB (445) and NFS (2049) are probed. This takes a moment.")
        dialog.show_all()
        hosts = lan_scan.scan()
        dialog.destroy()
        rows = self._lan_scan_targets(hosts) if hosts else []
        if not rows:
            self.show_message("LAN scan", "No network storage found in the local network.")
            return

        # Selectable result list: tick one or more targets and take them
        # straight into the "Add drive" dialog with every known value
        # already filled in (type, host/IP, share/export, name).
        picker = Gtk.Dialog(
            title="LAN scan: %d mountable target(s)" % len(rows),
            transient_for=self, modal=True,
        )
        picker.set_default_size(640, 380)
        picker.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Add selected", Gtk.ResponseType.OK)
        store = Gtk.ListStore(bool, str, str, str, str)
        for row in rows:
            store.append([
                len(rows) == 1,
                "SMB share" if row["type"] == "smb" else "NFS export",
                row["host"],
                row["path"] or "(path unknown - enter it after adding)",
                self._prefill_name(row),
            ])
        tree = Gtk.TreeView(model=store)

        def on_target_toggled(_renderer, path):
            iterator = store.get_iter(path)
            if iterator is not None:
                store[iterator][0] = not store[iterator][0]

        toggle = Gtk.CellRendererToggle()
        toggle.connect("toggled", on_target_toggled)
        tree.append_column(Gtk.TreeViewColumn("", toggle, active=0))
        for index, title_text in enumerate(("Kind", "Host / IP", "Share / export", "Suggested name"), 1):
            renderer = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(title_text, renderer, text=index)
            column.set_resizable(True)
            if index == 1:
                column.set_min_width(110)
            tree.append_column(column)
        scroller = Gtk.ScrolledWindow()
        scroller.set_hexpand(True)
        scroller.set_vexpand(True)
        scroller.add(tree)
        picker.get_content_area().pack_start(scroller, True, True, 0)
        hint = Gtk.Label(xalign=0)
        hint.set_markup(
            "<small>Tick one or more targets and press 'Add selected'. "
            "The 'Add drive' dialog opens with all known values filled in.</small>"
        )
        hint.set_margin_start(8)
        hint.set_margin_end(8)
        hint.set_margin_top(6)
        hint.set_margin_bottom(6)
        picker.get_content_area().pack_start(hint, False, False, 0)
        picker.show_all()
        response = picker.run()
        selected_rows = []
        for item in store:
            if item[0]:
                selected_rows.append({
                    "type": "smb" if item[1] == "SMB share" else "nfs",
                    "host": item[2],
                    "path": "" if item[3].startswith("(") else item[3],
                })
        picker.destroy()
        if response != Gtk.ResponseType.OK:
            return
        if not selected_rows:
            self.show_message("LAN scan", "Nothing was selected - tick at least one target.")
            return
        for entry in selected_rows:
            drive = config.Drive({
                "name": self._prefill_name(entry),
                "type": entry["type"],
                "host": entry["host"],
                "remote_path": entry["path"],
                "auto_mount": True,
                "enabled": True,
            })
            add_dialog = DriveDialog(self, drive, prefill=True)
            add_response = add_dialog.run()
            if add_response == Gtk.ResponseType.OK and add_dialog.result:
                self.cfg.add(add_dialog.result)
                self.save_and_apply()
            add_dialog.destroy()

    # ================================================================
    #  TAB 3: RAID MANAGER
    # ================================================================
    def build_raid_tab(self):
        from . import raid as raid_mod

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        self.raid_view = Gtk.TextView()
        self.raid_view.set_wrap_mode(Gtk.WrapMode.WORD)
        self.raid_view.get_buffer().set_text("Pools: press 'Check now'.")
        self.raid_view.set_editable(False)
        self.raid_view.set_cursor_visible(False)
        scroller = Gtk.ScrolledWindow()
        scroller.set_hexpand(True)
        scroller.set_vexpand(True)
        scroller.add(self.raid_view)
        box.pack_start(scroller, True, True, 0)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        check_button = Gtk.Button(label="Check now")
        check_button.connect("clicked", self.on_raid_check)
        buttons.pack_start(check_button, False, False, 0)
        destroy_button = Gtk.Button(label="Destroy pool")
        destroy_button.connect("clicked", self.on_raid_destroy)
        buttons.pack_start(destroy_button, False, False, 0)
        raid_export_button = Gtk.Button(label="Export data")
        raid_export_button.connect("clicked", self.on_export_raid)
        buttons.pack_start(raid_export_button, False, False, 0)
        raid_import_button = Gtk.Button(label="Import data")
        raid_import_button.connect("clicked", self.on_import_raid)
        buttons.pack_start(raid_import_button, False, False, 0)
        box.pack_start(buttons, False, False, 0)

        form = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.raid_name = Gtk.Entry()
        self.raid_name.set_placeholder_text("Pool name")
        form.pack_start(self.raid_name, False, False, 0)
        self.raid_level = Gtk.ComboBoxText()
        for level in ("RAID0", "RAID1", "RAID5", "RAID6", "RAID10"):
            self.raid_level.append_text(level)
        self.raid_level.set_active(0)
        form.pack_start(self.raid_level, False, False, 0)

        self.raid_usb_check = Gtk.CheckButton(label="Extended mode (USB)")
        self.raid_usb_check.connect("toggled", self.on_raid_usb_toggled)
        form.pack_start(self.raid_usb_check, False, False, 0)

        self.raid_unlimited_check = Gtk.CheckButton(label="Unlimited mode (network storage)")
        self.raid_unlimited_check.set_sensitive(False)
        self.raid_unlimited_check.connect("toggled", self.on_raid_unlimited_toggled)
        form.pack_start(self.raid_unlimited_check, False, False, 0)

        self.raid_create_button = Gtk.Button(label="Create pool")
        self.raid_create_button.connect("clicked", self.on_raid_create)
        form.pack_end(self.raid_create_button, False, False, 0)
        box.pack_start(form, False, False, 0)

        # Device selection (checkbox list): internal by default, USB in
        # the extended mode, mounted network storage in the unlimited
        # mode (which is only selectable with the extended mode active).
        self.raid_store = Gtk.ListStore(bool, str)
        self.raid_tree = Gtk.TreeView(model=self.raid_store)
        toggle = Gtk.CellRendererToggle()
        toggle.connect("toggled", self.on_raid_device_toggled)
        self.raid_tree.append_column(Gtk.TreeViewColumn("", toggle, active=0))
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn("Device", renderer, text=1)
        column.set_min_width(320)
        self.raid_tree.append_column(column)
        raid_scroller = Gtk.ScrolledWindow()
        raid_scroller.set_hexpand(True)
        raid_scroller.set_vexpand(False)
        raid_scroller.set_min_content_height(140)
        raid_scroller.add(self.raid_tree)
        box.pack_start(raid_scroller, True, True, 0)

        self.tabs.append_page(box, Gtk.Label(label="RAID manager"))

    def on_raid_usb_toggled(self, button):
        self.raid_unlimited_check.set_sensitive(button.get_active())
        self.raid_unlimited_check.set_active(False)
        if button.get_active():
            dialog = Gtk.MessageDialog(
                transient_for=self, modal=True,
                message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.NONE,
                text="Extended mode: USB disks in the RAID manager",
            )
            dialog.format_secondary_text(
                "USB disks can disconnect at any time. A pool on removable "
                "media can break and lead to DATA LOSS.\n\n"
                "Do you understand this and want to continue?"
            )
            dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
            dialog.add_button("Understood and continue", Gtk.ResponseType.OK)
            dialog.set_default_response(Gtk.ResponseType.CANCEL)
            response = dialog.run()
            dialog.destroy()
            if response != Gtk.ResponseType.OK:
                button.set_active(False)
        self.refresh_raid_devices()

    def on_raid_unlimited_toggled(self, button):
        if not button.get_active():
            self.refresh_raid_devices()
            return
        # The strict warning with the big warning symbol is exactly what
        # GTK's WARNING dialog icon provides (yellow triangle with a
        # black exclamation mark).
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True,
            message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.NONE,
            text="WARNING: unlimited mode!",
        )
        dialog.format_secondary_text(
            "This mode includes MOUNTED NETWORK STORAGE in the RAID. "
            "Network storage in a pool can cause SEVERE problems: "
            "interruptions, corrupted pools and data loss. This mode is "
            "strictly warned against and should only be used if you "
            "really know what you are doing.\n\n"
            "Do you understand this and want to continue anyway?"
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Understood and continue", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            button.set_active(False)
        self.refresh_raid_devices()

    def on_raid_device_toggled(self, _renderer, path):
        iterator = self.raid_store.get_iter(path)
        if iterator is not None:
            self.raid_store[iterator][0] = not self.raid_store[iterator][0]

    def refresh_raid_devices(self):
        from . import disks as disks_mod
        from . import raid as raid_mod
        self.raid_store.clear()
        include_usb = self.raid_usb_check.get_active()
        for disk in disks_mod.list_disks(include_usb=include_usb):
            if disk["partitions"]:
                for part in disk["partitions"]:
                    label = "partition %s  (%s, %s)" % (part["path"], part["fstype"] or "none", part["size"])
                    if part["mountpoint"]:
                        label += " - MOUNTED, not usable"
                        self.raid_store.append([False, label])
                        continue
                    self.raid_store.append([False, label])
            else:
                self.raid_store.append([False, "disk %s  (%s, %s)" % (disk["path"], disk["transport"], disk["size"])])
        # Unlimited mode: mounted network storage becomes usable as
        # pool devices (a vdev file on every network mount).
        if self.raid_unlimited_check.get_active():
            for drive in self.cfg.drives:
                mountpoint = drive.effective_mountpoint(self.cfg.mount_root)
                self.raid_store.append([
                    False,
                    "network %s -> vdev file on %s" % (drive.name, mountpoint),
                ])

    def _raid_selected_devices(self):
        selected = []
        for row in self.raid_store:
            if row[0]:
                selected.append(str(row[1]))
        return selected

    def on_raid_create(self, _button):
        from . import raid as raid_mod
        from . import disks as disks_mod
        name = self.raid_name.get_text().strip()
        level = self.raid_level.get_active_text() or "RAID0"
        labels = self._raid_selected_devices()
        if not name:
            self.show_message("RAID manager", "Please enter a pool name.")
            return
        if not labels:
            self.show_message("RAID manager", "Please select at least the minimum number of devices.")
            return

        # Resolve the labels back to real device paths / vdev files.
        devices = []
        unlimited = self.raid_unlimited_check.get_active()
        network_targets = []
        if unlimited:
            for drive in self.cfg.drives:
                network_targets.append(drive.effective_mountpoint(self.cfg.mount_root))
        for label in labels:
            if label.startswith("partition "):
                devices.append(label.split()[1])
            elif label.startswith("disk "):
                devices.append(label.split()[1])
            elif label.startswith("network "):
                # vdev file on the network mount: raid-vdev.img
                mountpoint = label.split(" -> vdev file on ")[-1].strip()
                devices.append(mountpoint.rstrip("/") + "/raid-vdev.img")

        ok, error = raid_mod.validate(level, devices)
        if not ok:
            self.show_message("RAID manager", error, Gtk.MessageType.ERROR)
            return
        if not raid_mod.zfs_available():
            self.show_message(
                "RAID manager",
                "ZFS is not installed on this system (zpool not found). "
                "Install zfsutils-linux (Debian/Ubuntu), zfs (Fedora) or "
                "zfs-utils (Arch) first.",
                Gtk.MessageType.ERROR,
            )
            return

        # The emulation warning comes BEFORE anything is created.
        warn = Gtk.MessageDialog(
            transient_for=self, modal=True,
            message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.NONE,
            text="This is NOT a hardware RAID!",
        )
        warn.format_secondary_text(
            "The pool is a SOFTWARE RAID created by ZFS. It only exists "
            "while the system AND this program are running - it is an "
            "emulated RAID, not a real stable fault-tolerant array.\n\n"
            "%s with:\n%s\n\nDo you understand this and want to continue?"
            % (level, "\n".join(devices))
        )
        warn.add_button("Cancel", Gtk.ResponseType.CANCEL)
        warn.add_button("Understood and continue", Gtk.ResponseType.OK)
        warn.set_default_response(Gtk.ResponseType.CANCEL)
        response = warn.run()
        warn.destroy()
        if response != Gtk.ResponseType.OK:
            return

        ok, message = raid_mod.create_pool(name, level, devices)
        if ok:
            # Remember the recipe - that is what the RAID export carries.
            raid_mod.record_pool(name, level, devices)
        self.set_status(message)
        self.show_message(
            "RAID manager",
            message,
            Gtk.MessageType.INFO if ok else Gtk.MessageType.ERROR,
        )
        self.on_raid_check(None)

    def on_raid_check(self, _button):
        from . import raid as raid_mod
        ok, messages = raid_mod.ensure_pools()
        text = "\n".join(messages)
        self.raid_view.get_buffer().set_text(text)
        self.set_status("RAID check: " + ("OK" if ok else "ATTENTION - see the pool list"))

    def on_raid_destroy(self, _button):
        from . import raid as raid_mod
        name = self.raid_name.get_text().strip()
        if not name:
            self.show_message("RAID manager", "Enter the name of the pool to destroy.")
            return
        first = Gtk.MessageDialog(
            transient_for=self, modal=True,
            message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.NONE,
            text="Destroy the pool '%s'?" % name,
        )
        first.format_secondary_text("ALL DATA ON ITS DEVICES WILL BE DESTROYED.")
        first.add_button("No", Gtk.ResponseType.CANCEL)
        first.add_button("Yes", Gtk.ResponseType.OK)
        first.set_default_response(Gtk.ResponseType.CANCEL)
        if first.run() != Gtk.ResponseType.OK:
            first.destroy()
            return
        first.destroy()
        second = Gtk.MessageDialog(
            transient_for=self, modal=True,
            message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.NONE,
            text="Really? This cannot be undone.",
        )
        second.format_secondary_text("Pool '%s' and all its data will be gone." % name)
        second.add_button("No", Gtk.ResponseType.CANCEL)
        second.add_button("Yes, destroy", Gtk.ResponseType.OK)
        second.set_default_response(Gtk.ResponseType.CANCEL)
        response = second.run()
        second.destroy()
        if response != Gtk.ResponseType.OK:
            return
        ok, message = raid_mod.destroy_pool(name)
        if ok:
            raid_mod.remove_pool_record(name)
        self.set_status(message)
        self.on_raid_check(None)

    def raid_startup_check(self):
        from . import raid as raid_mod
        try:
            ok, messages = raid_mod.ensure_pools()
            self.raid_view.get_buffer().set_text("\n".join(messages))
        except Exception:  # noqa: BLE001 - the RAID check never breaks the start
            pass

    def selected_drive(self):
        model, tree_iter = self.tree.get_selection().get_selected()
        if tree_iter is None:
            return None
        return self.cfg.find(model[tree_iter][5])

    def set_status(self, text):
        self.status_label.set_text(text)

    def show_message(self, text, secondary="", kind=Gtk.MessageType.INFO):
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=kind,
            buttons=Gtk.ButtonsType.OK,
            text=text,
        )
        if secondary:
            dialog.format_secondary_text(secondary)
        dialog.run()
        dialog.destroy()

    def save_and_apply(self):
        self.cfg.save()
        ok, message = mounts.regenerate_units(self.cfg)
        mounts.apply_credentials(self.cfg)
        self.refresh()
        self.set_status(message if ok else "Warning: " + message)

    def refresh(self, *_args):
        self.cfg = config.Config.load(self.cfg_path)
        self.store.clear()
        for drive in self.cfg.drives:
            mountpoint = drive.effective_mountpoint(self.cfg.mount_root)
            if mounts.is_mounted(mountpoint):
                status = "mounted"
            elif mounts.is_manual_unmounted(drive.id):
                status = "unmounted (manual)"
            else:
                status = "not mounted"
            self.store.append([
                drive.name,
                config.TYPE_LABELS.get(drive.type, drive.type),
                status,
                "yes" if drive.auto_mount else "no",
                mountpoint,
                drive.id,
            ])
        self.set_status("%d drive(s) configured." % len(self.cfg.drives))

    def on_add(self, *_args):
        dialog = DriveDialog(self)
        response = dialog.run()
        if response == Gtk.ResponseType.OK and dialog.result:
            self.cfg.add(dialog.result)
            self.save_and_apply()
        dialog.destroy()

    def on_edit(self, *_args):
        drive = self.selected_drive()
        if not drive:
            self.show_message("Please select a drive first.")
            return
        dialog = DriveDialog(self, drive)
        response = dialog.run()
        if response == Gtk.ResponseType.OK and dialog.result:
            self.save_and_apply()
        dialog.destroy()

    def on_delete(self, *_args):
        drive = self.selected_drive()
        if not drive:
            self.show_message("Please select a drive first.")
            return
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text="Delete '%s'?" % drive.name,
        )
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.YES:
            self.cfg.remove(drive)
            self.cfg.save()
            mounts.regenerate_units(self.cfg)
            mounts.cleanup_drive(drive)
            self.refresh()

    def on_mount(self, *_args):
        drive = self.selected_drive()
        if not drive:
            self.show_message("Please select a drive first.")
            return
        mounts.set_manual_unmount(drive.id, False)
        ok, message = mounts.mount_drive(drive, self.cfg)
        self.refresh()
        self.show_message("Mounted" if ok else "Mount failed", message, Gtk.MessageType.INFO if ok else Gtk.MessageType.ERROR)

    def on_unmount(self, *_args):
        drive = self.selected_drive()
        if not drive:
            self.show_message("Please select a drive first.")
            return
        ok, message = mounts.unmount_drive(drive, self.cfg, manual=True)
        self.refresh()
        self.show_message("Unmounted" if ok else "Unmount failed", message, Gtk.MessageType.INFO if ok else Gtk.MessageType.ERROR)

    def on_test(self, *_args):
        drive = self.selected_drive()
        if not drive:
            self.show_message("Please select a drive first.")
            return
        ok, message = mounts.test_connection(drive)
        self.show_message("Connection OK" if ok else "Connection failed", message, Gtk.MessageType.INFO if ok else Gtk.MessageType.ERROR)

    # ================================================================
    #  Encrypted export / import (mounts and RAID, kept separate)
    # ================================================================
    def _choose_file(self, save, title, suggested=""):
        """File chooser for export (save) and import (open)."""
        if save:
            action = Gtk.FileChooserAction.SAVE
            dialog = Gtk.FileChooserDialog(
                title=title, transient_for=self, action=action,
            )
            dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.OK)
            if suggested:
                dialog.set_current_name(suggested)
        else:
            dialog = Gtk.FileChooserDialog(
                title=title, transient_for=self, action=Gtk.FileChooserAction.OPEN,
            )
            dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.OK)
        dialog.set_select_multiple(False)
        response = dialog.run()
        path = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        return path

    def _ask_password(self, confirm=False, info=""):
        dialog = PasswordDialog(self, confirm=confirm, info=info)
        response = dialog.run()
        password = dialog.result if response == Gtk.ResponseType.OK else None
        dialog.destroy()
        return password

    def on_export_mounts(self, *_args):
        from . import transfer
        path = self._choose_file(
            True, "Export the network drives (encrypted)", "drivemounter-mounts.dmx")
        if not path:
            return
        password = self._ask_password(
            confirm=True,
            info="The export contains all drives INCLUDING their stored "
                 "passwords. It is encrypted (AES-256-GCM) - keep the file "
                 "and the password safe.",
        )
        if not password:
            return
        try:
            message = transfer.export_mounts(path, password, self.cfg)
            self.show_message("Export finished", message)
            self.set_status(message)
        except transfer.TransferError as exc:
            self.show_message("Export failed", str(exc), Gtk.MessageType.ERROR)

    def on_import_mounts(self, *_args):
        from . import transfer
        path = self._choose_file(False, "Import network drives (encrypted)")
        if not path:
            return
        password = self._ask_password(
            info="Enter the password of the export file to decrypt it.")
        if not password:
            return
        question = Gtk.MessageDialog(
            transient_for=self, flags=0, message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text="How should the drives be imported?",
        )
        question.format_secondary_text(
            "Merge: imported drives replace entries with the same id or "
            "name, new ones are added.\nReplace all: the current drive "
            "list is cleared first (full restore / duplicate a machine).")
        question.add_button("Cancel", Gtk.ResponseType.CANCEL)
        question.add_button("Replace all", 2)
        question.add_button("Merge", 1)
        question.set_default_response(1)
        response = question.run()
        question.destroy()
        if response == Gtk.ResponseType.CANCEL or response < 0:
            return
        try:
            message = transfer.import_mounts(path, password, replace=(response == 2))
            self.cfg = config.Config.load(self.cfg_path)
            self.refresh()
            self.show_message("Import finished", message)
            self.set_status(message)
        except transfer.TransferError as exc:
            self.show_message("Import failed", str(exc), Gtk.MessageType.ERROR)

    def on_export_raid(self, *_args):
        from . import transfer
        path = self._choose_file(
            True, "Export the RAID pool definitions (encrypted)", "drivemounter-raid.dmx")
        if not path:
            return
        password = self._ask_password(
            confirm=True,
            info="The export contains the pool definitions (name, RAID "
                 "level, devices) - encrypted with AES-256-GCM.",
        )
        if not password:
            return
        try:
            message = transfer.export_raid(path, password)
            self.show_message("Export finished", message)
            self.set_status(message)
        except transfer.TransferError as exc:
            self.show_message("Export failed", str(exc), Gtk.MessageType.ERROR)

    def on_import_raid(self, *_args):
        from . import transfer
        path = self._choose_file(False, "Import RAID pool definitions (encrypted)")
        if not path:
            return
        password = self._ask_password(
            info="Enter the password of the export file to decrypt it.")
        if not password:
            return
        question = Gtk.MessageDialog(
            transient_for=self, flags=0, message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text="Recreate missing pools right now?",
        )
        question.format_secondary_text(
            "Yes: pools from the file that do not exist on this machine "
            "are created with zpool create - ALL DATA ON THOSE DEVICES "
            "IS DESTROYED (software RAID, not hardware).\n"
            "No: only the definitions are stored; you can create the "
            "pools later by hand.")
        response = question.run()
        question.destroy()
        try:
            message = transfer.import_raid(path, password, apply=(response == Gtk.ResponseType.YES))
            self.on_raid_check(None)
            self.show_message("Import finished", message)
            self.set_status(message)
        except transfer.TransferError as exc:
            self.show_message("Import failed", str(exc), Gtk.MessageType.ERROR)


def main(cfg_path=None):
    if not config.require_root():
        print("DriveMounter needs root permissions. Please run with sudo or pkexec.")
        return 1
    _apply_system_theme()
    try:
        try:
            # Deliver boot-time notifications that had to wait for a login
            # session (the daemon queues them while no session bus exists).
            notify.flush()
        except Exception:
            pass  # notifications are comfort, never critical
        window = DriveMounterWindow(cfg_path)
        window.show_all()
        Gtk.main()
    except Exception as exc:  # noqa: BLE001 - Gtk aborts on display errors
        # Typical case: started as root WITHOUT a display (pkexec/sudo
        # reset the environment). The message names the way out instead
        # of dying with a bare traceback no one ever sees.
        print("The GTK window could not be opened: %s" % exc)
        print("Start DriveMounter from the application launcher, or hand the")
        print("display over, e.g.:  pkexec env DISPLAY=$DISPLAY drivemounter --gui")
        return 1
    return 0
