# Made with Open Code (AI) for the world
"""Tests for the 1.4.0 additions: encryption, export/import, RAID
definitions and the 5 second availability watchdog of the daemon."""

import json
import os
import tempfile
import unittest
from unittest import mock

# Same sandbox pattern as test_core.py - reuse it when it ran first.
if "DRIVEMOUNTER_ETC" not in os.environ:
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

import sys  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from drivemounter import config, crypto, daemon, raid, transfer  # noqa: E402

FAST = 10000  # PBKDF2 iterations for the tests (well above the import minimum)


class CryptoTests(unittest.TestCase):
    def test_nist_vectors(self):
        # FIPS-197 appendix C.1 (AES-256 block)
        key = bytes.fromhex("603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4")
        block = bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")
        expect = bytes.fromhex("f3eed1bdb5d2a03c064b5a7e3db181f8")
        self.assertEqual(crypto.AES256(key).encrypt_block(block), expect)
        # GCM spec test cases 13/14 (AES-256, zero key + zero IV)
        cipher = crypto.AES256(b"\x00" * 32)
        h = int.from_bytes(cipher.encrypt_block(b"\x00" * 16), "big")
        j0 = b"\x00" * 12 + b"\x00\x00\x00\x01"
        self.assertEqual(
            crypto._gcm_tag(cipher, h, j0, b"", b"").hex(),
            "530f8afbc74536b9a963b4f1c4cb738b")
        ct = crypto._ctr_xor(cipher, j0, b"\x00" * 16)
        self.assertEqual(ct.hex(), "cea7403d4d606b6e074ec5d3baf39d18")
        self.assertEqual(
            crypto._gcm_tag(cipher, h, j0, b"", ct).hex(),
            "d0d1c8a799996bf0265b98b5d48ab919")

    def test_roundtrip_and_guards(self):
        path = os.path.join(tempfile.mkdtemp(prefix="dmx-"), "export.dmx")
        crypto.seal_json({"a": 1, "b": ["x", "y"]}, "pw-test", path, iterations=FAST)
        self.assertEqual(crypto.unseal_json(path, "pw-test"), {"a": 1, "b": ["x", "y"]})
        with self.assertRaises(ValueError):
            crypto.unseal_json(path, "wrong")
        blob = bytearray(open(path, "rb").read())
        blob[-3] ^= 0x40  # tamper inside the ciphertext
        with self.assertRaises(ValueError):
            crypto.unseal(bytes(blob), "pw-test")
        blob = bytearray(open(path, "rb").read())
        blob[4] = 0x07  # unsupported format version
        with self.assertRaises(ValueError):
            crypto.unseal(bytes(blob), "pw-test")


class RaidStoreTests(unittest.TestCase):
    def test_parse_status_samples(self):
        stripe = ("  pool: data\n state: ONLINE\nconfig:\n\n"
                  "\tNAME        STATE     READ WRITE CKSUM\n"
                  "\tdata        ONLINE       0     0     0\n"
                  "\t  sda       ONLINE       0     0     0\n"
                  "\t  sdb       ONLINE       0     0     0\n")
        pool = raid.parse_status(stripe)[0]
        self.assertEqual(pool["name"], "data")
        self.assertEqual(pool["devices"], ["sda", "sdb"])
        self.assertEqual(raid.infer_level(pool["vdevs"]), "RAID0")
        mirror = ("  pool: tank\n state: ONLINE\nconfig:\n\n"
                  "\tNAME        STATE     READ WRITE CKSUM\n"
                  "\ttank        ONLINE       0     0     0\n"
                  "\t  mirror-0  ONLINE       0     0     0\n"
                  "\t    sdb     ONLINE       0     0     0\n"
                  "\t    sdc     ONLINE       0     0     0\n"
                  "\t  logs          -       -     -     -\n"
                  "\t    sdd     ONLINE       0     0     0\n")
        pool = raid.parse_status(mirror)[0]
        self.assertEqual(pool["devices"], ["sdb", "sdc", "sdd"])
        self.assertEqual(raid.infer_level(pool["vdevs"]), "RAID1")  # sdd is a LOG, not a mirror member
        raidz = ("  pool: big\n state: DEGRADED\nconfig:\n\n"
                 "\tNAME          STATE     READ WRITE CKSUM\n"
                 "\tbig           ONLINE       0     0     0\n"
                 "\t  raidz1-0    DEGRADED     0     0     0\n"
                 "\t    sdb       ONLINE       0     0     0\n"
                 "\t    sdc       ONLINE       0     0     0\n"
                 "\t    sdd       DEGRADED     1     1     0\n")
        pool = raid.parse_status(raidz)[0]
        self.assertEqual(pool["state"], "DEGRADED")
        self.assertEqual(raid.infer_level(pool["vdevs"]), "RAID5")

    def test_record_and_remove(self):
        raid.save_pool_defs([])
        raid.record_pool("tank", "RAID1", ["/dev/sdb", "/dev/sdc"])
        raid.record_pool("tank", "RAID1", ["/dev/sdb", "/dev/sdc", "/dev/sdd"])
        defs = raid.load_pool_defs()
        self.assertEqual(len(defs), 1)  # merged by name
        self.assertEqual(defs[0]["devices"], ["/dev/sdb", "/dev/sdc", "/dev/sdd"])
        raid.remove_pool_record("tank")
        self.assertEqual(raid.load_pool_defs(), [])

    def test_adopt_merges_live_pools(self):
        raid.save_pool_defs([])
        live = [{"name": "oldpool", "state": "ONLINE", "devices": ["sda", "sdb"],
                 "vdevs": [{"type": "", "devices": ["sda", "sdb"]}]}]
        with mock.patch.object(raid, "pools", return_value=live):
            defs = raid.adopt_pools()
        self.assertEqual(defs, [{"name": "oldpool", "level": "RAID0", "devices": ["sda", "sdb"]}])
        # A second adopt run does not duplicate it.
        with mock.patch.object(raid, "pools", return_value=live):
            self.assertEqual(len(raid.adopt_pools()), 1)

    def test_import_defs_apply(self):
        raid.save_pool_defs([])
        created = []
        with mock.patch.object(raid, "create_pool", side_effect=lambda n, l, d: (created.append(n), (True, "created %s" % n))[1]):
            ok, message = raid.import_pool_defs(
                [{"name": "p1", "level": "RAID1", "devices": ["/dev/a", "/dev/b"]}],
                apply=True)
        self.assertTrue(ok)
        self.assertEqual(created, ["p1"])
        self.assertEqual(len(raid.load_pool_defs()), 1)
        # Invalid level is refused as a whole (nothing is saved).
        before = raid.load_pool_defs()
        ok, message = raid.import_pool_defs([{"name": "x", "level": "RAID99"}])
        self.assertFalse(ok)
        self.assertIn("Unknown RAID level", message)
        self.assertEqual(raid.load_pool_defs(), before)


class TransferTests(unittest.TestCase):
    def _config_with(self, name, host):
        path = os.path.join(tempfile.mkdtemp(prefix="dmcfg-"), "drives.json")
        cfg = config.Config(path=path)
        cfg.drives.append(config.Drive({
            "name": name, "type": "smb", "host": host, "remote_path": "share",
            "username": "u", "password": "p", "auto_mount": True, "enabled": True,
        }))
        cfg.save()
        return cfg

    def test_mounts_roundtrip_merge_and_replace(self):
        cfg = self._config_with("One", "192.168.0.1")
        export = os.path.join(tempfile.mkdtemp(prefix="dmx-"), "mounts.dmx")
        message = transfer.export_mounts(export, "secret-pw", cfg)
        self.assertIn("1 drive", message)

        # Import into a config that already has a different drive.
        other = self._config_with("Two", "192.168.0.2")
        message = transfer.import_mounts(export, "secret-pw", cfg=other)
        self.assertIn("1 drive(s) imported (0 replaced, 1 added)", message)
        self.assertEqual([d.name for d in other.drives], ["Two", "One"])
        # The passwords travelled inside the encrypted container.
        self.assertEqual(other.drives[1].password, "p")

        # Merge again: same name now REPLACES instead of duplicating.
        message = transfer.import_mounts(export, "secret-pw", cfg=other)
        self.assertIn("(1 replaced, 0 added)", message)
        self.assertEqual(len(other.drives), 2)

        # Replace mode wipes the list first.
        message = transfer.import_mounts(export, "secret-pw", replace=True, cfg=other)
        self.assertIn("the previous list of 2 was replaced", message)
        self.assertEqual([d.name for d in other.drives], ["One"])

    def test_wrong_password_and_kind_mismatch(self):
        cfg = self._config_with("One", "192.168.0.1")
        export = os.path.join(tempfile.mkdtemp(prefix="dmx-"), "mounts.dmx")
        transfer.export_mounts(export, "secret-pw", cfg)
        with self.assertRaises(transfer.TransferError):
            transfer.import_mounts(export, "nope")
        raid_export = os.path.join(os.path.dirname(export), "raid.dmx")
        raid.save_pool_defs([])
        raid.record_pool("tank", "RAID1", ["/dev/sdb", "/dev/sdc"])
        transfer.export_raid(raid_export, "raid-pw")
        # A mounts file offered as raid import is refused with a clear text.
        with mock.patch.object(raid, "pools", return_value=[]):
            with self.assertRaises(transfer.TransferError) as caught:
                transfer.import_raid(export, "secret-pw")
        self.assertIn("not a 'raid'", str(caught.exception))

    def test_raid_roundtrip(self):
        raid.save_pool_defs([])
        raid.record_pool("tank", "RAID1", ["/dev/sdb", "/dev/sdc"])
        export = os.path.join(tempfile.mkdtemp(prefix="dmx-"), "raid.dmx")
        message = transfer.export_raid(export, "raid-pw")
        self.assertIn("1 pool definition", message)
        raid.remove_pool_record("tank")
        with mock.patch.object(raid, "pools", return_value=[]):
            message = transfer.import_raid(export, "raid-pw", apply=False)
        self.assertIn("imported (1 new)", message)
        defs = raid.load_pool_defs()
        self.assertEqual(defs[0]["name"], "tank")
        self.assertEqual(defs[0]["level"], "RAID1")
        raid.save_pool_defs([])


class WatchdogTests(unittest.TestCase):
    """The 5 second watchdog: mounts/unmounts only on CHANGES."""

    def _daemon_with(self, drive):
        path = os.path.join(tempfile.mkdtemp(prefix="dmwd-"), "drives.json")
        cfg = config.Config(path=path)
        cfg.drives.append(drive)
        cfg.save()
        return daemon.RetryDaemon(path)

    def setUp(self):
        self.drive = config.Drive({
            "name": "NAS", "type": "smb", "host": "192.168.0.5",
            "remote_path": "media", "username": "u", "password": "p",
            "auto_mount": True, "enabled": True,
        })

    def test_mounts_when_reachable(self):
        wd = self._daemon_with(self.drive)
        with mock.patch.object(daemon.mounts, "test_connection", return_value=(True, "ok")), \
             mock.patch.object(daemon.mounts, "is_mounted", return_value=False), \
             mock.patch.object(daemon.mounts, "is_manual_unmounted", return_value=False), \
             mock.patch.object(daemon.mounts, "mount_drive", return_value=(True, "Mounted.")) as mount, \
             mock.patch.object(daemon.mounts, "unmount_auto") as unmount:
            wd.tick()
            mount.assert_called_once()
            unmount.assert_not_called()
            # Second tick while mounted: nothing happens.
            with mock.patch.object(daemon.mounts, "is_mounted", return_value=True):
                wd.tick()
                mount.assert_called_once()

    def test_unmounts_after_two_misses_only(self):
        wd = self._daemon_with(self.drive)
        with mock.patch.object(daemon.mounts, "test_connection", return_value=(False, "down")), \
             mock.patch.object(daemon.mounts, "is_mounted", return_value=True), \
             mock.patch.object(daemon.mounts, "unmount_auto", return_value=(True, "gone")) as unmount:
            wd.tick()  # miss #1: stays mounted
            unmount.assert_not_called()
            wd.tick()  # miss #2: auto unmount
            unmount.assert_called_once()

    def test_manual_marker_blocks_remount(self):
        wd = self._daemon_with(self.drive)
        with mock.patch.object(daemon.mounts, "test_connection", return_value=(True, "ok")), \
             mock.patch.object(daemon.mounts, "is_mounted", return_value=False), \
             mock.patch.object(daemon.mounts, "is_manual_unmounted", return_value=True), \
             mock.patch.object(daemon.mounts, "mount_drive") as mount:
            wd.tick()
            mount.assert_not_called()

    def test_backoff_after_failed_mount(self):
        wd = self._daemon_with(self.drive)
        with mock.patch.object(daemon.mounts, "test_connection", return_value=(True, "ok")), \
             mock.patch.object(daemon.mounts, "is_mounted", return_value=False), \
             mock.patch.object(daemon.mounts, "is_manual_unmounted", return_value=False), \
             mock.patch.object(daemon.mounts, "mount_drive", return_value=(False, "broken")) as mount:
            wd.tick()
            self.assertEqual(mount.call_count, 1)
            wd.tick()
            wd.tick()
            self.assertEqual(mount.call_count, 1)  # blocked by the backoff window

    def test_disabled_and_manual_drives_are_ignored(self):
        drive = config.Drive({
            "name": "Off", "type": "smb", "host": "192.168.0.9",
            "remote_path": "x", "username": "u", "password": "p",
            "auto_mount": False, "enabled": False,
        })
        wd = self._daemon_with(drive)
        with mock.patch.object(daemon.mounts, "test_connection") as test:
            wd.tick()
            test.assert_not_called()

    def test_poll_interval_default(self):
        self.assertEqual(daemon.POLL_INTERVAL, 5)


if __name__ == "__main__":
    unittest.main()
