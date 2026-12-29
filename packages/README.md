# DriveMounter packages

Made with Open Code (AI) for the world

| System | Package |
| --- | --- |
| Debian | `DriveMounter_Debian.deb` |
| Ubuntu | `DriveMounter_Ubuntu.deb` |
| Fedora | `DriveMounter_Fedora.rpm` |
| Arch Linux | `DriveMounter_Arch.pkg.tar.zst` |

## Install

```sh
# Debian / Ubuntu
sudo apt install "./DriveMounter_Debian.deb"

# Fedora
sudo dnf install "./DriveMounter_Fedora.rpm"

# Arch Linux
sudo pacman -U "./DriveMounter_Arch.pkg.tar.zst"
```

All packages install the same files:

- `/usr/bin/drivemounter`
- `/usr/lib/drivemounter/` (program)
- `/usr/lib/systemd/system/drivemounterd.service`
- `/usr/share/applications/drivemounter.desktop`
- `/usr/share/drivemounter/` (defaults and package helpers)
- `/usr/share/doc/drivemounter/` (documentation)

The first installation creates `/etc/drivemounter/drives.json` from the default
configuration and enables `drivemounterd.service`. Existing configuration files
are never overwritten during an upgrade.

## Dependencies

The packages pull in the protocol tools and the GTK 3 bindings:

- Debian/Ubuntu: `cifs-utils`, `nfs-common`, `sshfs`, `davfs2`, `python3-gi`,
  `gir1.2-gtk-3.0`, `pkexec`
- Fedora: `cifs-utils`, `nfs-utils`, `fuse-sshfs`, `davfs2`, `python3-gobject`,
  `gtk3`, `polkit`
- Arch: `cifs-utils`, `nfs-utils`, `sshfs`, `davfs2`, `python-gobject`, `gtk3`,
  `polkit`

The text interface needs only Python 3 and the standard library.

## Start

```sh
pkexec drivemounter --gui
sudo drivemounter --tui
drivemounter list
```

## Verify the packages

```sh
sha256sum -c SHA256SUMS
```

## Notes

- Mounting requires root permissions. The desktop entry uses `pkexec`.
- Configuration and credentials are stored under `/etc/drivemounter`.
- The retry daemon is enabled automatically. Check it with
  `systemctl status drivemounterd.service`.
- Removing a package stops the daemon and removes the generated per-drive
  services. Your configuration is kept, so a later reinstall keeps your drives.

## License

CC0 1.0 Universal. See `LICENSE`.
