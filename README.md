# DriveMounter

Made with Open Code (AI) for the world

> **Status: Beta** - the core functions (network mounts, local disks,
> LAN scan, RAID manager) work in the developer's tests, but not every
> combination was tested on real hardware yet. Reports of bugs are
> welcome.




*This Program has* **NO COPYRIGHT** *protection and is* **FREE TO USE** *for*
*everyone!*
*Feel free to use it however you want!*

*But think of: Supporting* **this original** *and committing code to it for*
*making it better will make* **EVERYBODY** *profit.*
*To copy and improve this program just for yourself is fine too but egoistic.*




Ever had the problem of having a Linux server app or Linux server OS that gave
you the possibility of doing backups but only on a local storage?
Ever wanted to automatically mount a network drive or a usb drive directly at
system startup without having to type in your login credentials every single
time you want to go to this drive?
Ever wanted to sync your files to a network storage via e.g. "Free File Sync"
but were only able to reach a local drive?
Ever needed to combine widows systems and Linux systems in a network via a
SMB NAS and let them work together perfectly?

You want to mount your NAS via SMB or NFS or a server via WebDAV or SFTP as a
local storage onto your Linux system and that without having to login back to
your network drive every single time and without having to fear the safety of
your locally stored login credentials?

Lucky you!
This tool does everything you need!


And the best of it all:
You can use it to build your own software raid via ZFS on your own PC too!
Thanks to this tool you could also setup an experimental test NAS easily with
the help of two USB Drives and a Raspberry Pi (this setup is not recommended
for final usage, please use a real NAS system for your final setup instead).



This little tool is small but VERY powerful.
If you ask me then this tool should be pre build in into EVERY Linux system!




DriveMounter is a small Linux tool that mounts network drives automatically and
keeps them available. It supports **SMB/CIFS**, **NFS**, **SFTP (SSH)** and
**WebDAV**, offers a GTK desktop window and a text interface for terminals, and
ships as a package for Debian, Ubuntu, Fedora and Arch Linux.

The program needs root permissions because mounting is a system task. It does
not replace or reconfigure your existing mounts; it only manages the drives you
add to its own configuration.

## Features

- SMB/CIFS, NFS, SFTP and WebDAV in one tool
- **Local disks (new, 1.2.0):** a GParted-style view mounts internal
  disks (SATA, M.2 and legacy formats) persistently - like KDE Plasma's
  fixed mounting, rebuilt inside the project. Only internal disks are
  shown by default; the "extended mode" unlocks USB disks after an
  explicit warning. Click a disk checkbox to select all its partitions;
  a multi-selection mounts after an "Are you sure?" dialog.
- **LAN scan (new, 1.2.0, improved in 1.3.0):** finds available network
  storage in the local network (SMB port 445, NFS port 2049 - plain TCP
  probes, plus share/export listings when smbclient/showmount are
  installed). Every found SMB share and NFS export is a selectable row:
  tick one or more targets and "Add selected" opens the "Add drive"
  dialog with all known values (type, host/IP, share/export path, name)
  already filled in. The text interface offers the same as
  "number to add now" after a scan.
- **Anonymous/guest access (new, 1.3.0):** public SMB and NFS shares can
  be mounted without a login. SMB uses the "guest" option (no
  credentials file is written), NFS needs no credentials anyway.
- **Permissions for every user (fixed in 1.3.0):** drives mounted as
  root used to appear as root-only (0664/0775), so normal users could
  not use them. SMB and WebDAV mounts now report 0666/0777, so every
  local user can read and write; the server still enforces what the
  drive account may do. Your own "extra options" always win - a
  default option with the same key is dropped instead of duplicated.
- **RAID manager (new, 1.2.0):** creates software RAIDs on top of ZFS
  (RAID0 stripe, RAID1 mirror, RAID5 raidz1, RAID6 raidz2, RAID10
  striped mirrors). Pools are checked at every program start and kept
  running. IMPORTANT: this is an EMULATED software RAID - not a hardware
  RAID, it only exists while the system and this program run, and it is
  not a real stable fault-tolerant array on its own. The GUI and the
  CLI show exactly this warning before a pool can be created. USB disks
  need the extended mode; mounted network storage needs the "unlimited
  mode" which is only selectable with the extended mode active and is
  STRICTLY warned against. Since 1.3.0 the text interface offers
  "[v]iew possible storage" with the same mode warnings at any time,
  and ZFS is installed together with the program by default (best
  effort - distributions without ZFS in their repositories keep
  working, the RAID manager then reports that ZFS is missing).
- GTK 3 desktop interface with add, edit, delete, mount, unmount and test.
- Text interface with hotkeys for servers without a desktop.
- **Desktop notifications (new, 1.5.0):** every successful mount and
  unmount shows a desktop notification (title: the target's name,
  content: "mounted"/"unmounted") - the same comfort pattern as Key
  Remapper Ultra. On headless systems (no notification daemon, no
  session bus) the notification is skipped silently; nothing ever
  fails because of it. Root processes (daemon, systemd units, pkexec
  GUI) deliver the notification to the active desktop user's session.
  **Queued until login (new, 1.5.1):** notifications raised during
  boot - the daemon typically mounts the network drives before anyone
  has logged in, when no desktop session exists yet - wait in a queue
  and are delivered shortly after the first login.
- **Delete works again (fixed in 1.5.1):** deleting a drive from the
  desktop window or the text interface could silently do nothing (the
  selected entry was handed over as an object where an ID was
  expected), so the entry stayed in the list. Both interfaces now
  delete reliably. The TUI refresh hotkey also moved from `[R]` to
  `[f]` (Re[f]resh) so it no longer collides with the [r]aid manager.
- **Theme follows the system (fixed in 1.5.0):** the GTK window adapts
  to the system colour scheme. GTK alone does not follow KDE's dark
  mode on every distribution (e.g. Kubuntu showed a light window in a
  dark session); the preference is therefore read explicitly from the
  freedesktop portal (with KDE's kdeglobals as a fallback). An explicit
  `GTK_THEME` environment variable always wins.
- **Clearer "Activate this Mount" (1.5.0):** the last option in the
  network drive dialog is no longer just "Enable" - it now reads
  "Activate this Mount (if deactivated it will be ignored completely)",
  so it is obvious what the switch does.
- **5 second watchdog (new, 1.4.0):** the daemon checks every 5 seconds
  whether the targets in the list are still reachable. A server that
  comes back is mounted immediately; a server that disappears (confirmed
  by two checks in a row, so a single lost packet never unmounts
  anything) is unmounted automatically - with a lazy-unmount fallback
  so a dead server cannot stall the watchdog. The manual unmount marker
  keeps its meaning: drives you unmounted by hand are never remounted
  automatically.
- **Encrypted export/import (new, 1.4.0):** all important data can be
  exported into a password protected, encrypted file and imported again
  later - to restore a machine or to duplicate a setup onto a second
  computer. MOUNT data and RAID data are exported/imported SEPARATELY:
  the mount export contains the whole drive list including the stored
  passwords (AES-256-GCM, key derived with PBKDF2), the RAID export
  contains the pool definitions (name, level, devices). An import can
  merge into the existing list or replace it completely; a RAID import
  can optionally recreate missing pools right away. Available as GUI
  buttons (network drives tab: "Export"/"Import", RAID tab:
  "Export data"/"Import data"), as TUI keys `[x]`/`[i]` and as CLI
  commands.
- Credentials are stored in protected files (`/etc/drivemounter` and
  `/etc/davfs2/secrets`), never in the world-readable configuration.
- Automatic mount at boot through one small systemd service per drive.
- A retry daemon keeps trying when a server is temporarily unreachable.
- Retries use a growing delay (60 s up to 15 min) so the network is not flooded.
- A manual unmount is respected until the next boot or until you mount again.
- Existing system mounts are never touched.
- No database, no cloud service, no telemetry.

## Installation

### Packages

The ready-made packages are in `packages/`:

| System | File |
| --- | --- |
| Debian | `DriveMounter_Debian.deb` |
| Ubuntu | `DriveMounter_Ubuntu.deb` |
| Fedora | `DriveMounter_Fedora.rpm` |
| Arch Linux | `DriveMounter_Arch.pkg.tar.zst` |

Install with your normal package manager, for example:

```sh
sudo apt install "./DriveMounter_Debian.deb"
sudo dnf install "./DriveMounter_Fedora.rpm"
sudo pacman -U "./DriveMounter_Arch.pkg.tar.zst"
```

### From source

```sh
sudo ./install.sh

Since version 1.1.0 the source install checks the mount helpers for SMB
(cifs-utils), NFS (nfs-common / nfs-utils), WebDAV (davfs2) and SFTP
(sshfs) and installs missing ones with the detected package manager
(apt / dnf / yum / pacman / zypper). Since 1.3.0 it also installs ZFS
(zfsutils-linux / zfs / zfs-utils) for the RAID manager when the
distribution provides it. A failed install only warns - the other drive
types and the rest of the program keep working. The packages pull the
helpers in via their dependency lists and carry ZFS as a recommendation.

```

The installer copies the program to `/usr/lib/drivemounter`, creates
`/usr/bin/drivemounter`, installs the systemd units and enables the retry
daemon. Your configuration is kept in `/etc/drivemounter/drives.json`.

## Usage

```sh
drivemounter --gui         # GTK window (asks for the admin password itself)
sudo drivemounter --tui     # text interface
drivemounter list           # list drives (no root needed)
sudo drivemounter add       # guided add form in the terminal
sudo drivemounter mount nas-media
sudo drivemounter unmount nas-media
drivemounter test nas-media
sudo drivemounter apply     # rewrite credentials and systemd units

# Local disks (new, 1.2.0)
drivemounter disks               # list internal disks + partitions
drivemounter disks --usb         # extended mode: include USB disks
sudo drivemounter mount-disk /dev/sda2 /dev/sdb1   # persistent local mounts

# LAN scan (new, 1.2.0)
drivemounter lan-scan            # find SMB/NFS storage in the local network

# RAID manager (new, 1.2.0, needs ZFS)
drivemounter raid list                     # list the pools
sudo drivemounter raid-create tank RAID1 /dev/sdb /dev/sdc
drivemounter raid check                    # keep-alive check of all pools
sudo drivemounter raid-destroy tank        # ATTENTION: deletes the data!

# Encrypted export/import (new, 1.4.0)
sudo drivemounter export-mounts /path/drivemounter-mounts.dmx
sudo drivemounter import-mounts /path/drivemounter-mounts.dmx            # merge
sudo drivemounter import-mounts /path/drivemounter-mounts.dmx --replace  # full restore
sudo drivemounter export-raid /path/drivemounter-raid.dmx
sudo drivemounter import-raid /path/drivemounter-raid.dmx           # definitions only
sudo drivemounter import-raid /path/drivemounter-raid.dmx --apply   # + recreate missing pools
```

On the desktop the menu entry runs `drivemounter --gui` directly. Without
root permissions the program elevates itself through `pkexec` and hands the
display environment over to the root process - the GUI opens reliably,
with the normal password dialog of your desktop.

### Text interface keys

| Key | Action |
| --- | --- |
| `a` | Add a drive |
| `e` | Edit the selected drive |
| `d` | Delete the selected drive |
| `m` | Mount |
| `u` | Unmount (manual, no automatic remount until reboot) |
| `t` | Test whether the server is reachable |
| `l` | Local disks: GParted-style view, numbered multi-select, persistent mount after confirmation |
| `s` | Scan the local network for SMB/NFS storage (then: number to add now, prefilled form) |
| `r` | RAID manager: list, [v]iew possible storage (mode warnings), create (with the emulation warning), destroy, keep-alive check |
| `x` / `i` | Encrypted export / import: choose `[1]` mount data or `[2]` RAID data, then file path and password |
| `f` | Refresh (the list reloads automatically after every action anyway) |
| `q` | Quit |

## Drive settings

| Field | Meaning |
| --- | --- |
| Name | Display name and default folder name. |
| Type | SMB/CIFS, NFS, SFTP or WebDAV. |
| Host / IP | Server name or address. |
| Share / path | SMB share (`media`), NFS export (`/volume1/media`), SFTP path or WebDAV URL path. |
| User name | Needed for SMB, SFTP and WebDAV. |
| Password | Stored in a protected file. Leave empty while editing to keep it. |
| Domain | Optional SMB domain. |
| Mount point | Empty means `/mnt/drivemounter/<name>`. |
| Extra options | Appended to the mount options, e.g. `vers=3.1.1`. |
| Mount automatically at boot | Creates and enables a systemd service for this drive. |
| Enabled | Disabled drives are ignored completely. |

## How the automatic mount works

For every drive with **Mount automatically at boot** enabled, DriveMounter writes
`/etc/systemd/system/drivemounter-mount-<id>.service`. The service runs
`drivemounter mount <id>` after the network is online. It is a normal systemd
service, so it appears in `systemctl status` and in the journal:

```sh
systemctl status 'drivemounter-mount-*'
journalctl -u drivemounterd.service -b
```

The watchdog daemon `drivemounterd.service` checks every **5 seconds**
whether a target in the list is reachable and reacts to changes only:

- a server that comes back is mounted immediately (when the drive is
  marked "mount automatically" and was not unmounted by hand),
- a server that disappears is unmounted automatically after TWO failed
  checks in a row, so a single lost packet never unmounts a drive in
  use; if a plain unmount does not finish (dead servers can hang the
  kernel call), the daemon falls back to a lazy unmount,
- drives you unmounted manually stay unmounted until reboot or until
  you mount them again,
- a drive whose server answers but whose mount keeps failing (broken
  share) keeps its exponential backoff, so it is not retried every 5
  seconds,
- drives without "mount automatically" are skipped completely - they
  are managed by hand on purpose.

```sh
journalctl -u drivemounterd.service -b    # watch the watchdog work
```

## Security notes

- The configuration file is readable by root only (`0600`).
- SMB credentials are written to `/etc/drivemounter/credentials/<id>.cred`
  (`0600`).
- WebDAV credentials are kept in `/etc/davfs2/secrets` inside a clearly marked
  block per drive.
- SFTP passwords are passed to `sshfs` through standard input, never on the
  command line.
- For SFTP the installer ensures `user_allow_other` exists in `/etc/fuse.conf`
  so that normal users can access the mount.
- Host keys are accepted on first use (`StrictHostKeyChecking=accept-new`). If
  you need strict verification, add the host key to `/root/.ssh/known_hosts`
  first.
- **Export files (new, 1.4.0)** are encrypted with AES-256-GCM (key derived
  from your password with PBKDF2-HMAC-SHA256, 200 000 iterations); the
  encryption is authenticated, so a wrong password or a modified file is
  detected and refused instead of producing garbage. The mount export
  contains the stored passwords - keep the file and the password safe and
  delete exports you no longer need. Export/import never leaves the machine
  on its own; the file only goes where YOU copy it.

## Dependencies

The packages pull in the tools for all four protocols:

- Debian/Ubuntu: `cifs-utils`, `nfs-common`, `sshfs`, `davfs2`,
  `python3-gi`, `gir1.2-gtk-3.0`, `policykit-1`
- Fedora: `cifs-utils`, `nfs-utils`, `fuse-sshfs`, `davfs2`, `python3-gobject`,
  `gtk3`, `polkit`
- Arch: `cifs-utils`, `nfs-utils`, `sshfs`, `davfs2`, `python-gobject`, `gtk3`,
  `polkit`

The text interface only needs Python 3 and the standard library.

## Building the packages

```sh
./packaging/build.sh
```

The script builds all four packages into `packages/`. It needs `dpkg-deb`,
`bsdtar` and `rpmbuild`. On systems without `rpmbuild` or `bsdtar` you can pass
their paths:

```sh
RPMBUILD=/path/to/rpmbuild BSDTAR=/path/to/bsdtar ./packaging/build.sh
```

## Folder structure

```
DriveMounter/
├── launcher                  # Installed launcher
├── install.sh                # Source installer
├── drivemounter/             # Python package (config, mounts, daemon, GUI, TUI)
├── systemd/                  # Retry daemon unit
├── defaults/                # Default configuration
├── packaging/                # Build script, RPM spec and maintainer scripts
├── packages/                 # Finished packages
├── project_infos/            # README, LICENSE, preview
├── tests/                    # Unit tests
└── NOTES.md                  # Project notes
```

## Troubleshooting

**The drive is not mounted after boot.**
Check `systemctl status 'drivemounter-mount-*'` and
`journalctl -u drivemounterd.service -b`. Make sure the server is reachable
after the network is online.

**SMB mount fails with "permission denied".**
Check the user name, password and domain. Some servers require
`vers=3.0` or `vers=2.1`; add it to **Extra options**.

**SFTP mount fails.**
The SSH server must allow SFTP. Test with `sftp user@host` first. If you use key
authentication, leave the password empty.

**WebDAV mount asks for a password.**
Check the block in `/etc/davfs2/secrets` and the URL. Some servers need the full
path to the WebDAV endpoint.

**Unmount fails with "target is busy".**
A program still uses the mount. Close it and try again. DriveMounter does not
force a lazy unmount to avoid data loss.

## The "Made with Open Code (AI)" standard

Projects by author Open Code (AI) with co-author @FriendlyHacker follow this
self-imposed standardized norm and are therefore easily combinable:

- everything is written in English,
- every file starts with the line `Made with Open Code (AI) for the world`,
- the project ships under CC0 1.0 unless stated otherwise,
- web UIs share one CSS layout system and the automatic translation standard,
- non-web tools share the same packaging, documentation and preview structure,
- a `project_infos/` folder contains README, license and a static preview,
- the work is released without copyright reservations.

## License

DriveMounter is released into the public domain under **CC0 1.0 Universal**.
See `LICENSE` for the full text.
