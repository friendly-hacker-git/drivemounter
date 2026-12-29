# Made with Open Code (AI) for the world
Name:           drivemounter
Version:        1.3.0
Release:        1
Summary:        Mount network drives automatically (SMB, NFS, SFTP, WebDAV)
License:        CC0-1.0
URL:            https://opencode.ai
BuildArch:      noarch
Source0:        drivemounter-root.tar.gz

Requires:       python3 >= 3.6
Requires:       cifs-utils
Requires:       nfs-utils
Requires:       fuse-sshfs
Requires:       davfs2
Requires:       python3-gobject
Requires:       gtk3
Requires:       polkit
Recommends:     systemd
Recommends:     zfs

%description
DriveMounter mounts SMB/CIFS, NFS, SFTP and WebDAV shares on Linux. It offers
a GTK desktop window and a text interface, stores credentials in protected
files, mounts selected drives at boot and keeps retrying when a server is
temporarily unreachable. Mounting requires root permissions.

%prep
rm -rf %{_builddir}/payload
mkdir -p %{_builddir}/payload
tar -xzf %{SOURCE0} -C %{_builddir}/payload

%install
rm -rf %{buildroot}
mkdir -p %{buildroot}
cp -a %{_builddir}/payload/root/. %{buildroot}/

%post
. /usr/share/drivemounter/package-common.sh
dm_start_daemon

%preun
. /usr/share/drivemounter/package-common.sh
if [ $1 -eq 0 ]; then
    dm_stop_daemon
fi

%postun
. /usr/share/drivemounter/package-common.sh
if [ $1 -eq 0 ]; then
    dm_remove_units
fi

%files
%defattr(-,root,root,-)
/usr/bin/drivemounter
/usr/lib/drivemounter/
/usr/lib/systemd/system/drivemounterd.service
/usr/share/applications/drivemounter.desktop
/usr/share/drivemounter/
%doc /usr/share/doc/drivemounter/README.md
%doc /usr/share/doc/drivemounter/packages-README.md
%doc /usr/share/doc/drivemounter/copyright
%license /usr/share/doc/drivemounter/LICENSE
