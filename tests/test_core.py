# Made with Open Code (AI) for the world
import os
import tempfile
import unittest
from unittest import mock

ROOT = tempfile.mkdtemp(prefix="drivemounter-test-")
os.environ["DRIVEMOUNTER_ETC"] = os.path.join(ROOT, "etc")
os.environ["DRIVEMOUNTER_VAR"] = os.path.join(ROOT, "var")
os.environ["DRIVEMOUNTER_RUN"] = os.path.join(ROOT, "run")
os.environ["DRIVEMOUNTER_SYSTEMD"] = os.path.join(ROOT, "systemd")
os.environ["DRIVEMOUNTER_DAVFS_SECRETS"] = os.path.join(ROOT, "davfs2", "secrets")
os.environ["DRIVEMOUNTER_FUSE_CONF"] = os.path.join(ROOT, "fuse.conf")
os.environ["DRIVEMOUNTER_MOUNT_ROOT"] = os.path.join(ROOT, "mnt")
os.environ["DRIVEMOUNTER_DRY_RUN"] = "1"
os.environ["DRIVEMOUNTER_ALLOW_NONROOT"] = "1"

import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from drivemounter import config, mounts  # noqa: E402


def smb_drive(**overrides):
    data = {
        "name": "NAS Media",
        "type": "smb",
        "host": "192.168.0.5",
        "remote_path": "media",
        "username": "user",
        "password": "secret",
        "domain": "WORKGROUP",
    }
    data.update(overrides)
    return config.Drive(data)


class DriveTests(unittest.TestCase):
    def test_sources(self):
        self.assertEqual(smb_drive().source(), "//192.168.0.5/media")
        self.assertEqual(smb_drive(type="nfs", remote_path="/volume1/media").source(), "192.168.0.5:/volume1/media")
        self.assertEqual(smb_drive(type="sftp", remote_path="/home/user").source(), "user@192.168.0.5:/home/user")
        self.assertEqual(smb_drive(type="webdav", remote_path="/dav").source(), "https://192.168.0.5/dav")

    def test_fstype_and_options(self):
        drive = smb_drive()
        self.assertEqual(drive.fstype(), "cifs")
        self.assertIn("credentials=", drive.mount_options())
        self.assertIn("vers=3.0", drive.mount_options())
        self.assertEqual(smb_drive(type="nfs").fstype(), "nfs")
        self.assertIn("allow_other", smb_drive(type="sftp").mount_options())

    def test_default_mountpoint(self):
        self.assertEqual(smb_drive().effective_mountpoint("/mnt/x"), "/mnt/x/nas-media")
        self.assertEqual(smb_drive(mountpoint="/data/nas").effective_mountpoint("/mnt/x"), "/data/nas")

    def test_validation(self):
        self.assertEqual(smb_drive().validate(), [])
        self.assertTrue(smb_drive(name="").validate())
        self.assertTrue(smb_drive(host="").validate())
        self.assertTrue(smb_drive(remote_path="").validate())
        self.assertTrue(smb_drive(username="").validate())
        self.assertTrue(smb_drive(mountpoint="relative").validate())

    def test_unit_name(self):
        drive = smb_drive(id="nas-media")
        self.assertEqual(drive.unit_name(), "drivemounter-mount-nas-media.service")
        self.assertIn("ExecStart=", mounts.unit_content(drive))
        self.assertIn("mount nas-media", mounts.unit_content(drive))

    def test_smb_permissions_open_to_all_users(self):
        # SMB drives mounted as root must stay usable for EVERY local
        # user: 0664/0775 locked non-root users out of the share.
        options = smb_drive().mount_options()
        self.assertIn("file_mode=0666", options)
        self.assertIn("dir_mode=0777", options)

    def test_anonymous_smb_uses_guest_without_credentials(self):
        drive = smb_drive(username="", password="", anonymous=True)
        self.assertEqual(drive.validate(), [])
        options = drive.mount_options()
        self.assertIn("guest", options)
        self.assertNotIn("credentials=", options)

    def test_anonymous_nfs_needs_no_user(self):
        drive = smb_drive(type="nfs", username="", remote_path="/volume1/media", anonymous=True)
        self.assertEqual(drive.validate(), [])
        self.assertIn("vers=4", drive.mount_options())

    def test_extra_options_override_defaults(self):
        # A user option with the same key must replace the default -
        # the mount command rejects duplicated options.
        drive = smb_drive(options="uid=1000,file_mode=0600")
        options = drive.mount_options().split(",")
        self.assertEqual(options.count("uid=1000"), 1)
        self.assertNotIn("uid=0", options)
        self.assertNotIn("file_mode=0666", options)
        self.assertIn("file_mode=0600", options)
        self.assertIn("credentials=", drive.mount_options())

    def test_anonymous_roundtrip(self):
        drive = smb_drive(anonymous=True)
        data = drive.to_dict()
        self.assertTrue(data["anonymous"])
        reloaded = config.Drive(data)
        self.assertTrue(reloaded.anonymous)


class ConfigTests(unittest.TestCase):
    def test_roundtrip(self):
        path = os.path.join(ROOT, "roundtrip.json")
        cfg = config.Config(path=path, mount_root="/mnt/test", retry_interval=30)
        cfg.add(smb_drive())
        cfg.save()
        loaded = config.Config.load(path)
        self.assertEqual(loaded.mount_root, "/mnt/test")
        self.assertEqual(loaded.retry_interval, 30)
        self.assertEqual(len(loaded.drives), 1)
        self.assertEqual(loaded.drives[0].name, "NAS Media")
        self.assertEqual(loaded.drives[0].password, "secret")

    def test_find_and_remove(self):
        cfg = config.Config(path=os.path.join(ROOT, "find.json"))
        drive = cfg.add(smb_drive(id="one", name="One"))
        self.assertIs(cfg.find("one"), drive)
        self.assertIs(cfg.find("One"), drive)
        cfg.remove("one")
        self.assertEqual(cfg.drives, [])
        # Regression (2026-12-29): the GUI and the TUI pass the selected
        # Drive OBJECT. Before the fix, find() stringified the object and
        # nothing was ever deleted.
        drive = cfg.add(smb_drive(id="two", name="Two"))
        self.assertIs(cfg.remove(drive), drive)
        self.assertEqual(cfg.drives, [])
        self.assertIsNone(cfg.remove(drive))
        # Same id, different object (stale reference) must work too.
        drive = cfg.add(smb_drive(id="three", name="Three"))
        stale = smb_drive(id="three", name="Three")
        self.assertIs(cfg.remove(stale), drive)
        self.assertEqual(cfg.drives, [])
        # A name string keeps working as before.
        drive = cfg.add(smb_drive(id="four", name="Four"))
        self.assertIs(cfg.remove("Four"), drive)
        self.assertEqual(cfg.drives, [])


class NotifyQueueTests(unittest.TestCase):
    """Boot-time notifications wait for the login session (2026-12-29).

    The test env runs with DRY_RUN=1 - notify() must be un-dried for
    these tests, otherwise everything returns before doing anything.
    Each test starts with an empty queue file.
    """

    def setUp(self):
        from drivemounter import notify
        try:
            os.remove(notify.QUEUE_FILE)
        except OSError:
            pass

    def test_queue_and_flush(self):
        from drivemounter import notify

        # 1) No session bus -> the notification is queued, nothing spawns.
        with mock.patch.object(notify, "DRY_RUN", False), \
                mock.patch.object(notify, "_session_env", return_value=None), \
                mock.patch.object(notify, "shutil") as shutil_mock, \
                mock.patch.object(notify, "subprocess") as subprocess_mock:
            shutil_mock.which.return_value = "/usr/bin/notify-send"
            notify.notify("Queue One", "mounted")
            notify.notify("Queue Two", "unmounted")
            self.assertEqual(subprocess_mock.Popen.call_count, 0)
            entries = notify._load_queue()
            self.assertEqual([e["title"] for e in entries], ["Queue One", "Queue Two"])

        # 2) Session bus appears -> flush delivers both and clears the queue.
        with mock.patch.object(notify, "DRY_RUN", False), \
                mock.patch.object(notify, "_session_env", return_value={"DBUS_SESSION_BUS_ADDRESS": "x"}), \
                mock.patch.object(notify, "shutil") as shutil_mock, \
                mock.patch.object(notify, "subprocess") as subprocess_mock:
            shutil_mock.which.return_value = "/usr/bin/notify-send"
            delivered = notify.flush()
            self.assertEqual(delivered, 2)
            self.assertEqual(subprocess_mock.Popen.call_count, 2)
            self.assertEqual(notify._load_queue(), [])

        # 3) Nothing left to flush.
        with mock.patch.object(notify, "DRY_RUN", False), \
                mock.patch.object(notify, "_session_env", return_value={"DBUS_SESSION_BUS_ADDRESS": "x"}), \
                mock.patch.object(notify, "shutil") as shutil_mock, \
                mock.patch.object(notify, "subprocess") as subprocess_mock:
            shutil_mock.which.return_value = "/usr/bin/notify-send"
            self.assertEqual(notify.flush(), 0)
            self.assertEqual(subprocess_mock.Popen.call_count, 0)

    def test_flush_without_session_keeps_queue(self):
        from drivemounter import notify

        with mock.patch.object(notify, "DRY_RUN", False), \
                mock.patch.object(notify, "_session_env", return_value=None), \
                mock.patch.object(notify, "shutil") as shutil_mock:
            shutil_mock.which.return_value = "/usr/bin/notify-send"
            notify.notify("Keep Me", "mounted")
            with mock.patch.object(notify, "subprocess") as subprocess_mock:
                self.assertEqual(notify.flush(), 0)
                self.assertEqual(subprocess_mock.Popen.call_count, 0)
            self.assertEqual([e["title"] for e in notify._load_queue()], ["Keep Me"])


class MountTests(unittest.TestCase):
    def test_dry_run_mount_and_unmount(self):
        cfg = config.Config(path=os.path.join(ROOT, "mount.json"))
        drive = smb_drive(id="dry", name="Dry")
        cfg.add(drive)
        ok, message = mounts.mount_drive(drive, cfg)
        self.assertTrue(ok, message)
        self.assertTrue(os.path.exists(drive.credentials_file()))
        ok, message = mounts.unmount_drive(drive, cfg, manual=True)
        self.assertTrue(ok, message)
        self.assertTrue(mounts.is_manual_unmounted(drive.id))

    def test_regenerate_units(self):
        cfg = config.Config(path=os.path.join(ROOT, "units.json"))
        keep = cfg.add(smb_drive(id="keep", name="Keep"))
        off = cfg.add(smb_drive(id="off", name="Off", auto_mount=False))
        cfg.save()
        ok, message = mounts.regenerate_units(cfg)
        self.assertTrue(ok, message)
        self.assertTrue(os.path.exists(os.path.join(config.SYSTEMD_DIR, keep.unit_name())))
        self.assertFalse(os.path.exists(os.path.join(config.SYSTEMD_DIR, off.unit_name())))
        stale = os.path.join(config.SYSTEMD_DIR, "drivemounter-mount-stale.service")
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write("stale")
        mounts.regenerate_units(cfg)
        self.assertFalse(os.path.exists(stale))

    def test_davfs_secrets_block(self):
        cfg = config.Config(path=os.path.join(ROOT, "dav.json"))
        drive = cfg.add(smb_drive(id="dav", name="Dav", type="webdav", remote_path="/dav"))
        mounts._write_credentials(drive)
        with open(config.DAVFS_SECRETS, "r", encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("# BEGIN drivemounter dav", text)
        self.assertIn("https://192.168.0.5/dav user secret", text)
        mounts.cleanup_drive(drive)
        with open(config.DAVFS_SECRETS, "r", encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("# BEGIN drivemounter dav", text)

    def test_fuse_allow_other(self):
        drive = smb_drive(id="fuse", name="Fuse", type="sftp", remote_path="/home/user")
        mounts._write_credentials(drive)
        with open(config.FUSE_CONF, "r", encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("user_allow_other", text)

    def test_test_connection_rejects_empty_host(self):
        ok, message = mounts.test_connection(smb_drive(host=""))
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()


# ============================================================================
# Task 8 (2026-11-28): local disks, LAN scan, RAID manager, local mounts
# ============================================================================

LSBLK_SAMPLE = {
    "blockdevices": [
        {
            "name": "sda", "path": "/dev/sda", "size": "500G", "type": "disk",
            "tran": "sata", "rm": False, "model": "Samsung SSD",
            "children": [
                {"name": "sda1", "path": "/dev/sda1", "size": "500G", "type": "part",
                 "fstype": "ext4", "label": "root", "mountpoint": "/", "uuid": "aa-11"},
                {"name": "sda2", "path": "/dev/sda2", "size": "1G", "type": "part",
                 "fstype": "swap", "label": "", "mountpoint": None, "uuid": "bb-22"},
            ],
        },
        {
            "name": "sdb", "path": "/dev/sdb", "size": "2T", "type": "disk",
            "tran": "nvme", "rm": False, "model": "M.2 stick", "children": [],
        },
        {
            "name": "sdc", "path": "/dev/sdc", "size": "32G", "type": "disk",
            "tran": "usb", "rm": True, "model": "USB stick", "children": [
                {"name": "sdc1", "path": "/dev/sdc1", "size": "32G", "type": "part",
                 "fstype": "vfat", "label": "STICK", "mountpoint": "", "uuid": "cc-33"},
            ],
        },
        {
            "name": "sdd", "path": "/dev/sdd", "size": "80G", "type": "disk",
            "tran": None, "rm": False, "model": "old IDE disk",
            "children": [
                {"name": "sdd1", "path": "/dev/sdd1", "size": "80G", "type": "part",
                 "fstype": "ext4", "label": "", "mountpoint": "", "uuid": "dd-44"},
            ],
        },
    ]
}


class DiskTests(unittest.TestCase):
    """Internal disk detection: SATA/M.2/legacy are internal, USB needs
    the extended mode."""

    def test_classification(self):
        from drivemounter import disks
        sata = {"tran": "sata", "rm": False}
        nvme = {"tran": "nvme", "rm": False}
        usb = {"tran": "usb", "rm": True}
        legacy = {"tran": None, "rm": False}
        removable = {"tran": None, "rm": True}
        self.assertEqual(disks.classify_disk(sata), (True, False, "SATA"))
        self.assertEqual(disks.classify_disk(nvme), (True, False, "NVME"))
        self.assertEqual(disks.classify_disk(usb), (False, True, "USB"))
        self.assertEqual(disks.classify_disk(legacy), (True, False, "internal"))
        self.assertEqual(disks.classify_disk(removable)[1], True)

    def test_list_disks_filters_usb(self):
        from drivemounter import disks
        original = disks._lsblk
        disks._lsblk = lambda: LSBLK_SAMPLE
        try:
            internal = disks.list_disks(include_usb=False)
            names = [d["name"] for d in internal]
            self.assertEqual(names, ["sda", "sdb", "sdd"])
            self.assertEqual(len(internal[0]["partitions"]), 2)
            extended = disks.list_disks(include_usb=True)
            self.assertEqual([d["name"] for d in extended], ["sda", "sdb", "sdc", "sdd"])
        finally:
            disks._lsblk = original

    def test_mount_targets_flatten(self):
        from drivemounter import disks
        original = disks._lsblk
        disks._lsblk = lambda: LSBLK_SAMPLE
        try:
            targets = disks.all_mount_targets(disks.list_disks(False))
            kinds = [t["kind"] for t in targets]
            self.assertIn("disk", kinds)
            self.assertIn("part", kinds)
            paths = [t["path"] for t in targets]
            self.assertIn("/dev/sda1", paths)
            self.assertNotIn("/dev/sdc1", paths)
        finally:
            disks._lsblk = original


class LanScanTests(unittest.TestCase):
    def test_ip_range(self):
        from drivemounter import lan_scan
        hosts = lan_scan._ip_range("192.168.0.0/24")
        self.assertIn("192.168.0.1", hosts)
        self.assertIn("192.168.0.254", hosts)
        self.assertNotIn("192.168.0.0", hosts)
        self.assertLessEqual(len(hosts), 256)

    def test_probe_host_closed(self):
        from drivemounter import lan_scan
        # nothing listens on this closed port range inside the sandbox
        services = lan_scan.probe_host("127.0.0.1", )
        self.assertIsInstance(services, list)


class RaidTests(unittest.TestCase):
    def test_validate_minimums(self):
        from drivemounter import raid
        ok, _ = raid.validate("RAID0", ["/dev/sda", "/dev/sdb"])
        self.assertTrue(ok)
        ok, error = raid.validate("RAID0", ["/dev/sda"])
        self.assertFalse(ok)
        self.assertIn("at least 2", error)
        ok, error = raid.validate("RAID5", ["/dev/sda", "/dev/sdb"])
        self.assertFalse(ok)
        ok, _ = raid.validate("RAID5", ["/dev/sda", "/dev/sdb", "/dev/sdc"])
        self.assertTrue(ok)
        ok, error = raid.validate("RAID6", ["/dev/sda", "/dev/sdb", "/dev/sdc"])
        self.assertFalse(ok)
        ok, _ = raid.validate("RAID6", ["/dev/sda", "/dev/sdb", "/dev/sdc", "/dev/sdd"])
        self.assertTrue(ok)
        ok, error = raid.validate("RAID10", ["/dev/sda", "/dev/sdb", "/dev/sdc"])
        self.assertFalse(ok)
        ok, error = raid.validate(
            "RAID10", ["/dev/sda", "/dev/sdb", "/dev/sdc", "/dev/sdd", "/dev/sde"])
        self.assertFalse(ok)
        self.assertIn("EVEN", error)
        ok, error = raid.validate("RAID1", ["/dev/sda", "/dev/sda"])
        self.assertFalse(ok)
        self.assertIn("once", error)
        ok, error = raid.validate("RAID99", [])
        self.assertFalse(ok)

    def test_create_pool_rejects_bad_name(self):
        from drivemounter import raid
        ok, error = raid.create_pool("bad name; rm", "RAID1", ["/dev/sda", "/dev/sdb"], dry_run=True)
        self.assertFalse(ok)
        ok, command = raid.create_pool("tank", "RAID1", ["/dev/sda", "/dev/sdb"], dry_run=True)
        self.assertTrue(ok)
        self.assertEqual(command, "zpool create -f tank mirror /dev/sda /dev/sdb")
        ok, command = raid.create_pool("tank", "RAID0", ["/dev/sda", "/dev/sdb"], dry_run=True)
        self.assertTrue(ok)
        self.assertEqual(command, "zpool create -f tank /dev/sda /dev/sdb")
        ok, command = raid.create_pool(
            "tank", "RAID10", ["/dev/sda", "/dev/sdb", "/dev/sdc", "/dev/sdd"], dry_run=True)
        self.assertTrue(ok)
        self.assertIn("mirror /dev/sda /dev/sdb", command)
        self.assertIn("mirror /dev/sdc /dev/sdd", command)


class LocalMountTests(unittest.TestCase):
    def test_mount_dir_naming(self):
        from drivemounter import localmounts
        self.assertEqual(
            localmounts.mount_dir_for("/dev/sda1"),
            "/media/drivemounter/sda1")
        self.assertEqual(
            localmounts.mount_dir_for("/dev/sdz9", label="My Backup Disk!"),
            "/media/drivemounter/My-Backup-Disk")
        self.assertEqual(
            localmounts.mount_dir_for("/dev/sda1", label="///"),
            "/media/drivemounter/disk")

    def test_device_ref_prefers_uuid(self):
        from drivemounter import localmounts
        self.assertEqual(
            localmounts._device_ref("/dev/sda1", "ext4", "aa-11"),
            "/dev/disk/by-uuid/aa-11")
        self.assertEqual(
            localmounts._device_ref("/dev/sda", "auto", ""),
            "/dev/sda")


class NotifyTests(unittest.TestCase):
    """Notifications are a comfort: they must never raise and stay
    silent without a notification daemon or session bus (headless)."""

    def test_dry_run_silent(self):
        # The test environment runs with DRIVEMOUNTER_DRY_RUN=1 (header).
        from drivemounter import notify
        with mock.patch.object(notify.subprocess, "Popen") as popen:
            notify.notify("NAS Media", "mounted")
        popen.assert_not_called()

    def test_missing_daemon_is_silent(self):
        from drivemounter import notify
        with mock.patch.object(notify, "DRY_RUN", False), \
                mock.patch.object(notify.shutil, "which", return_value=None), \
                mock.patch.object(notify.subprocess, "Popen") as popen:
            notify.notify("NAS Media", "mounted")
        popen.assert_not_called()

    def test_missing_session_bus_is_silent(self):
        from drivemounter import notify
        with mock.patch.object(notify, "DRY_RUN", False), \
                mock.patch.object(notify.shutil, "which", return_value="/usr/bin/notify-send"), \
                mock.patch.object(notify, "_session_env", return_value=None), \
                mock.patch.object(notify.subprocess, "Popen") as popen:
            notify.notify("NAS Media", "unmounted")
        popen.assert_not_called()

    def test_notify_sends_when_bus_exists(self):
        from drivemounter import notify
        with mock.patch.object(notify, "DRY_RUN", False), \
                mock.patch.object(notify.shutil, "which", return_value="/usr/bin/notify-send"), \
                mock.patch.object(notify, "_session_env", return_value={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/x"}), \
                mock.patch.object(notify.subprocess, "Popen") as popen:
            notify.notify("NAS Media", "unmounted")
        popen.assert_called_once()
        command = popen.call_args[0][0]
        self.assertIn("NAS Media", command)
        self.assertIn("unmounted", command)
        self.assertIn("-t", command)

    def test_session_env_passthrough(self):
        from drivemounter import notify
        with mock.patch.dict(os.environ, {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/x"}):
            env = notify._session_env()
        self.assertEqual(env.get("DBUS_SESSION_BUS_ADDRESS"), "unix:path=/tmp/x")

    def test_root_candidate_from_pkexec_uid(self):
        from drivemounter import notify
        with mock.patch.dict(os.environ, {"PKEXEC_UID": "1000"}):
            paths = notify._candidate_bus_paths()
        self.assertIn("/run/user/1000", paths)
