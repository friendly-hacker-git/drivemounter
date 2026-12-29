# Made with Open Code (AI) for the world
"""Configuration, drive model and filesystem paths for DriveMounter."""

import json
import os
import re
import secrets
import tempfile

APP_NAME = "DriveMounter"
APP_COMMAND = "drivemounter"
APP_VERSION = "1.5.1"
APP_TAGLINE = "Network drive mounter for Linux"
LICENSE_NAME = "CC0 1.0 Universal"
BRANDING = "Made with Open Code (AI) for the world"
AUTHOR = "Open Code (AI) with @FriendlyHacker"

DRIVE_TYPES = ("smb", "nfs", "sftp", "webdav")
TYPE_LABELS = {
    "smb": "SMB / CIFS",
    "nfs": "NFS",
    "sftp": "SFTP (SSH)",
    "webdav": "WebDAV",
}
DEFAULT_PORTS = {"smb": 445, "nfs": 2049, "sftp": 22, "webdav": 443}


def _env(name, default):
    value = os.environ.get(name)
    return default if value is None or value == "" else value


def _env_int(name, default):
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


ETC = _env("DRIVEMOUNTER_ETC", "/etc/drivemounter")
VAR = _env("DRIVEMOUNTER_VAR", "/var/lib/drivemounter")
RUN = _env("DRIVEMOUNTER_RUN", "/run/drivemounter")
SYSTEMD_DIR = _env("DRIVEMOUNTER_SYSTEMD", "/etc/systemd/system")
CONFIG_FILE = os.path.join(ETC, "drives.json")
CREDENTIALS_DIR = os.path.join(ETC, "credentials")
DAVFS_SECRETS = _env("DRIVEMOUNTER_DAVFS_SECRETS", "/etc/davfs2/secrets")
FUSE_CONF = _env("DRIVEMOUNTER_FUSE_CONF", "/etc/fuse.conf")
DEFAULT_MOUNT_ROOT = _env("DRIVEMOUNTER_MOUNT_ROOT", "/mnt/drivemounter")
DRY_RUN = _env("DRIVEMOUNTER_DRY_RUN", "0") == "1"
ALLOW_NONROOT = _env("DRIVEMOUNTER_ALLOW_NONROOT", "0") == "1"
DEFAULT_RETRY_INTERVAL = _env_int("DRIVEMOUNTER_RETRY_INTERVAL", 60)
MAX_BACKOFF = _env_int("DRIVEMOUNTER_MAX_BACKOFF", 900)


def is_root():
    return os.geteuid() == 0


def require_root(allow_dry_run=False):
    if is_root() or ALLOW_NONROOT:
        return True
    if allow_dry_run and DRY_RUN:
        return True
    return False


def slugify(value, fallback="drive"):
    value = (value or "").strip().lower()
    value = value.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or fallback


def _clean(value):
    return "" if value is None else str(value).strip()


def _bool(value, default=True):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on", "ja")


class Drive(object):
    """One configured network drive."""

    def __init__(self, data=None):
        data = data or {}
        self.id = _clean(data.get("id")) or slugify(data.get("name")) + "-" + secrets.token_hex(3)
        self.name = _clean(data.get("name"))
        self.type = _clean(data.get("type")).lower() or "smb"
        if self.type not in DRIVE_TYPES:
            self.type = "smb"
        self.host = _clean(data.get("host"))
        self.remote_path = _clean(data.get("remote_path"))
        self.username = _clean(data.get("username"))
        self.password = data.get("password") or ""
        self.domain = _clean(data.get("domain"))
        self.anonymous = _bool(data.get("anonymous"), False)
        self.mountpoint = _clean(data.get("mountpoint"))
        self.options = _clean(data.get("options"))
        self.auto_mount = _bool(data.get("auto_mount"), True)
        self.enabled = _bool(data.get("enabled"), True)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "host": self.host,
            "remote_path": self.remote_path,
            "username": self.username,
            "password": self.password,
            "domain": self.domain,
            "anonymous": self.anonymous,
            "mountpoint": self.mountpoint,
            "options": self.options,
            "auto_mount": self.auto_mount,
            "enabled": self.enabled,
        }

    def effective_mountpoint(self, mount_root=None):
        if self.mountpoint:
            return self.mountpoint
        return os.path.join(mount_root or DEFAULT_MOUNT_ROOT, slugify(self.name, self.id))

    def source(self):
        if self.type == "smb":
            share = self.remote_path.lstrip("/")
            return "//%s/%s" % (self.host, share)
        if self.type == "nfs":
            path = self.remote_path or "/"
            if not path.startswith("/"):
                path = "/" + path
            return "%s:%s" % (self.host, path)
        if self.type == "sftp":
            path = self.remote_path or "/"
            user = (self.username + "@") if self.username else ""
            return "%s%s:%s" % (user, self.host, path)
        if self.type == "webdav":
            path = self.remote_path or "/"
            if not path.startswith("/"):
                path = "/" + path
            return "https://%s%s" % (self.host, path)
        return self.host

    def fstype(self):
        return {"smb": "cifs", "nfs": "nfs", "sftp": "fuse.sshfs", "webdav": "davfs"}.get(self.type, "auto")

    def credentials_file(self):
        return os.path.join(CREDENTIALS_DIR, self.id + ".cred")

    def unit_name(self):
        return "drivemounter-mount-%s.service" % self.id

    def mount_options(self):
        """The default mount option string for this drive.

        SMB drives mounted as root keep readable/writable permissions for
        EVERY local user (the share itself still enforces what the SMB
        account may do on the server): files appear with mode 0666 and
        directories with 0777 instead of the old 0664/0775, which locked
        all non-root users out of the mounted share.

        Options set by the user in the "Extra options" field always win:
        a default with the same key is dropped so the mount command never
        sees a duplicated option.
        """
        user_keys = set()
        if self.options:
            for item in self.options.split(","):
                user_keys.add(item.split("=", 1)[0].strip().lower())
        options = []

        def add(key, value=None):
            if key.lower() in user_keys:
                return
            options.append(key if value is None else "%s=%s" % (key, value))

        if self.type == "smb":
            if self.anonymous:
                add("guest")
            else:
                add("credentials", self.credentials_file())
            add("iocharset", "utf8")
            add("vers", "3.0")
            add("uid", "0")
            add("gid", "0")
            add("file_mode", "0666")
            add("dir_mode", "0777")
            add("nofail")
        elif self.type == "nfs":
            add("vers", "4")
            add("nofail")
        elif self.type == "sftp":
            add("reconnect")
            add("ServerAliveInterval", "15")
            add("ServerAliveCountMax", "3")
            add("StrictHostKeyChecking", "accept-new")
            add("allow_other")
            add("default_permissions")
        elif self.type == "webdav":
            add("conf", "/etc/davfs2/davfs2.conf")
            add("uid", "0")
            add("gid", "0")
            add("file_mode", "0666")
            add("dir_mode", "0777")
        if self.options:
            options.append(self.options)
        return ",".join([item for item in options if item])

    def validate(self):
        errors = []
        if not self.name:
            errors.append("A name is required.")
        if not self.host:
            errors.append("A host name or IP address is required.")
        if self.type in ("smb", "nfs") and not self.remote_path:
            errors.append("A share or export path is required.")
        needs_user = self.type in ("smb", "sftp", "webdav") and not self.anonymous
        if needs_user and not self.username:
            errors.append("A user name is required for %s (or enable the anonymous/guest access)." % TYPE_LABELS[self.type])
        if self.mountpoint and not self.mountpoint.startswith("/"):
            errors.append("The mount point must be an absolute path.")
        return errors


class Config(object):
    """The persistent DriveMounter configuration."""

    def __init__(self, path=None, mount_root=None, retry_interval=None):
        self.path = path or CONFIG_FILE
        self.mount_root = mount_root or DEFAULT_MOUNT_ROOT
        self.retry_interval = retry_interval or DEFAULT_RETRY_INTERVAL
        self.drives = []

    @classmethod
    def load(cls, path=None):
        cfg = cls(path=path)
        try:
            with open(cfg.path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            cfg.mount_root = _clean(data.get("mount_root")) or cfg.mount_root
            try:
                cfg.retry_interval = int(data.get("retry_interval") or cfg.retry_interval)
            except (TypeError, ValueError):
                pass
            for item in data.get("drives") or []:
                if isinstance(item, dict):
                    cfg.drives.append(Drive(item))
        return cfg

    def to_dict(self):
        return {
            "version": 1,
            "mount_root": self.mount_root,
            "retry_interval": self.retry_interval,
            "drives": [drive.to_dict() for drive in self.drives],
        }

    def save(self):
        os.makedirs(os.path.dirname(self.path), mode=0o755, exist_ok=True)
        data = json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n"
        directory = os.path.dirname(self.path)
        fd, temp = tempfile.mkstemp(prefix=".drives-", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(data)
            os.chmod(temp, 0o600)
            os.replace(temp, self.path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def find(self, key):
        key = _clean(key)
        for drive in self.drives:
            if drive.id == key or drive.name.lower() == key.lower():
                return drive
        return None

    def add(self, drive):
        if self.find(drive.id):
            drive.id = drive.id + "-" + secrets.token_hex(2)
        self.drives.append(drive)
        return drive

    def remove(self, key):
        """Removes a drive by id/name string OR by the Drive object itself.

        The GUI and the TUI pass the selected Drive OBJECT (bugfix
        2026-12-29: before, the object was stringified by find() and never
        matched, so nothing was deleted while save() wrote the unchanged
        list back).
        """
        if isinstance(key, Drive):
            for index, drive in enumerate(self.drives):
                if drive is key or drive.id == key.id:
                    return self.drives.pop(index)
            return None
        drive = self.find(key)
        if drive:
            self.drives.remove(drive)
        return drive

    def ensure_dirs(self):
        for path in (ETC, CREDENTIALS_DIR, RUN, VAR):
            try:
                os.makedirs(path, mode=0o700 if path in (CREDENTIALS_DIR, RUN) else 0o755, exist_ok=True)
            except OSError:
                pass
        for path in (ETC, CREDENTIALS_DIR, RUN):
            try:
                os.chmod(path, 0o700 if path in (CREDENTIALS_DIR, RUN) else 0o755)
            except OSError:
                pass


def write_text(path, text, mode=0o600):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".dm-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(temp, mode)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
