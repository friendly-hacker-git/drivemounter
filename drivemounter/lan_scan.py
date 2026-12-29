# Made with Open Code (AI) for the world
"""LAN scan: finds available network storage in the local network.

Two layers, both best-effort and without hard dependencies:

  1. Every host of the local subnet is probed with plain TCP connects
     from the standard library: port 445 = SMB/CIFS, port 2049 = NFS.
     This always works, needs no extra tool and is fast enough for a
     home network.
  2. For hosts that answered, the optional CLI tools (if installed)
     collect details: smbclient lists the shares of an SMB host,
     showmount lists the NFS exports. Missing tools are reported, not
     fatal.

The results feed the "Add network drive" dialog of the GUI/CLI so the
found storage can be mounted permanently through the existing flow.
"""

import concurrent.futures
import ipaddress
import re
import shlex
import socket
import subprocess

SMB_PORTS = (445, 139)
NFS_PORTS = (2049, 20048)


def local_subnets():
    """Best-effort local subnet in CIDR form, e.g. '192.168.1.0/24'."""
    try:
        out = subprocess.run(
            ["ip", "-4", "-o", "route"], capture_output=True, text=True, timeout=10
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    subnets = []
    for line in out.splitlines():
        fields = line.split()
        # "default via ..." is skipped; we want the local "src" routes.
        if len(fields) >= 4 and fields[1] == "dev" and "/" in fields[0]:
            subnets.append(fields[0])
    return subnets


def _ip_range(cidr):
    """All usable host addresses of a CIDR (max /24 supported cleanly;
    larger subnets are cut to the first 256 addresses to stay fast)."""
    try:
        net = ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return []
    hosts = [str(ip) for ip in net.hosts()]
    if len(hosts) > 256:
        hosts = hosts[:256]
    return [str(ip) for ip in hosts]


def _probe(address, port, timeout=0.6):
    try:
        with socket.create_connection((address, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe_host(address):
    """Returns the service list of one host, e.g. ['smb'] or ['nfs']."""
    found = []
    if any(_probe(address, port) for port in SMB_PORTS):
        found.append("smb")
    if any(_probe(address, port) for port in NFS_PORTS):
        found.append("nfs")
    return found


def scan(max_workers=64):
    """Scans the local subnet(s) for SMB/NFS hosts.

    Returns a list of dictionaries: {"ip", "services", "shares"|"exports"}
    The share/export lists are collected with smbclient/showmount when
    those tools exist.
    """
    hosts = []
    seen = set()
    for subnet in local_subnets():
        for ip in _ip_range(subnet):
            if ip not in seen:
                seen.add(ip)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(probe_host, ip): ip for ip in seen}
        for future in concurrent.futures.as_completed(futures):
            ip = futures[future]
            services = future.result()
            if services:
                hosts.append({"ip": ip, "services": services})

    hosts.sort(key=lambda item: socket.inet_aton(item["ip"]))
    for host in hosts:
        if "smb" in host["services"]:
            host["shares"] = smb_shares(host["ip"])
        if "nfs" in host["services"]:
            host["exports"] = nfs_exports(host["ip"])
    return hosts


def _tool_available(name):
    return subprocess.run(
        ["sh", "-c", "command -v %s" % shlex.quote(name)],
        capture_output=True, text=True,
    ).returncode == 0


def smb_shares(address):
    """Lists the SMB shares of a host. Returns '' when smbclient is not
    installed (the host stays in the results, the detail is optional)."""
    if not _tool_available("smbclient"):
        return ""
    try:
        out = subprocess.run(
            ["smbclient", "-L", address, "-N", "--timeout=5"],
            capture_output=True, text=True, timeout=25,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    shares = []
    for line in out.stdout.splitlines():
        # Typical line: "Disk   media   Some comment"
        match = re.match(r"\s*(Disk|IPC|Printer)\s+([^\s]+)", line)
        if match:
            shares.append(match.group(2))
    return ", ".join(shares)


def nfs_exports(address):
    """Lists the NFS exports of a host (showmount -e). Best effort."""
    if not _tool_available("showmount"):
        return ""
    try:
        out = subprocess.run(
            ["showmount", "-e", address, "--timeout=5"],
            capture_output=True, text=True, timeout=25,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return ", ".join(
        line.split()[0] for line in out.stdout.splitlines()[1:] if line.split()
    )
