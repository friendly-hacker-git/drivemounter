# Made with Open Code (AI) for the world
"""Background watchdog daemon: keeps the configured drives in sync.

Every POLL_INTERVAL seconds (default 5) the daemon checks whether the
targets in the list are still reachable and reacts to CHANGES only:

  * target reachable again + drive not mounted  -> mount it,
  * target gone (confirmed twice) + still mounted -> unmount it,
    with a lazy-unmount fallback so a dead server cannot stall the
    watchdog.

The manual unmount marker keeps its meaning: a drive the user
unmounted by hand is never remounted automatically (until reboot or
until the user mounts it again). Drives without "mount automatically"
are skipped completely - they are managed by hand on purpose.

A mount attempt that fails (server up, share broken) keeps the usual
exponential backoff, so a broken server is not hammered every 5
seconds.
"""

import signal
import time

from . import config, mounts, notify

POLL_INTERVAL = config._env_int("DRIVEMOUNTER_POLL_INTERVAL", 5)
AVAIL_TIMEOUT = 2.5  # seconds per connection test (keeps one loop fast)
UNMOUNT_AFTER_MISSES = 2  # confirm the target is gone before unmounting


class RetryDaemon(object):
    def __init__(self, cfg_path=None):
        self.cfg_path = cfg_path
        self.running = True
        self.state = {}

    def stop(self, *_args):
        self.running = False

    def _state(self, drive_id):
        if drive_id not in self.state:
            self.state[drive_id] = {
                "failures": 0,   # failed mount attempts in a row (backoff)
                "next": 0.0,     # earliest time for the next mount attempt
                "avail": None,   # last availability (True/False/unknown)
                "misses": 0,     # consecutive "not reachable" results
                "mounted": False,
            }
        return self.state[drive_id]

    def _log(self, drive, message):
        print(
            "[%s] %s: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), drive.name, message),
            flush=True,
        )

    def tick(self):
        cfg = config.Config.load(self.cfg_path)
        now = time.time()
        seen = set()
        for drive in cfg.drives:
            seen.add(drive.id)
            if not drive.enabled or not drive.auto_mount:
                continue
            state = self._state(drive.id)
            mountpoint = drive.effective_mountpoint(cfg.mount_root)
            mounted = mounts.is_mounted(mountpoint)
            reachable, _detail = mounts.test_connection(drive, timeout=AVAIL_TIMEOUT)

            if reachable:
                if state["avail"] is False:
                    self._log(drive, "target is reachable again.")
                state["avail"] = True
                state["misses"] = 0
                if not mounted:
                    if mounts.is_manual_unmounted(drive.id):
                        continue  # the user unmounted this by hand
                    if now < state["next"]:
                        continue  # backoff after failed mount attempts
                    ok, message = mounts.mount_drive(drive, cfg)
                    if ok:
                        self._log(drive, message)
                        state["failures"] = 0
                        state["next"] = 0.0
                    else:
                        state["failures"] += 1
                        delay = min(cfg.retry_interval * (2 ** (state["failures"] - 1)), config.MAX_BACKOFF)
                        state["next"] = now + delay
                        self._log(drive, "mount failed, retry in %ss - %s" % (delay, message))
                else:
                    state["failures"] = 0
                    state["next"] = 0.0
            else:
                if state["avail"] is not False:
                    self._log(drive, "target is not reachable.")
                state["avail"] = False
                state["misses"] += 1
                if mounted and state["misses"] >= UNMOUNT_AFTER_MISSES:
                    ok, message = mounts.unmount_auto(drive, cfg)
                    self._log(drive, message if ok else "auto unmount failed - %s" % message)
                    if ok:
                        state["misses"] = 0
            state["mounted"] = mounted
        for key in list(self.state):
            if key not in seen:
                del self.state[key]

    def run(self):
        if not config.require_root():
            print("DriveMounter daemon needs root permissions.")
            return 1
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        print(
            "DriveMounter daemon started (config: %s, watching every %ss)."
            % (self.cfg_path or config.CONFIG_FILE, POLL_INTERVAL),
            flush=True,
        )
        while self.running:
            try:
                self.tick()
            except Exception as exc:
                print("DriveMounter daemon error: %s" % exc, flush=True)
            try:
                # Deliver boot-time notifications that had to wait for the
                # user's login (no session bus while booting).
                notify.flush()
            except Exception:
                pass  # notifications are comfort, never critical
            for _ in range(max(1, POLL_INTERVAL)):
                if not self.running:
                    break
                time.sleep(1)
        print("DriveMounter daemon stopped.", flush=True)
        return 0


def main(cfg_path=None):
    return RetryDaemon(cfg_path).run()
