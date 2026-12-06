"""Simulated Linux / Windows host shells (founder request 27 Nov): output shape per OS, filesystem, completion, model field."""
from __future__ import annotations

from ipaddress import IPv4Address

import pytest

from app.models import Node
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.device import Host
from engine.netstack.routing import Router


def lab() -> Network:
    net = Network(seed=1)
    h1 = net.add_device(Host("h1"))
    r1 = net.add_device(Router("r1"))
    h2 = net.add_device(Host("h2"))
    net.connect("lan1", net.add_iface(h1, "eth0", ["192.168.1.10/24"]), net.add_iface(r1, "eth0", ["192.168.1.1/24"]))
    net.connect("lan2", net.add_iface(r1, "eth1", ["192.168.2.1/24"]), net.add_iface(h2, "eth0", ["192.168.2.10/24"]))
    h1.default_gateway = IPv4Address("192.168.1.1")
    h2.default_gateway = IPv4Address("192.168.2.1")
    h1.os, h2.os = "linux", "windows"
    net.start()
    return net


@pytest.fixture()
def lin():
    net = lab()
    return CliSession(net, net.devices["h1"])


@pytest.fixture()
def win():
    net = lab()
    return CliSession(net, net.devices["h2"])


def test_old_node_without_os_loads_as_linux():
    n = Node.model_validate({"id": "n1", "project_id": "p", "name": "pc", "kind": "host"})
    assert n.os == "linux"
    assert Node.model_validate({**n.model_dump(), "os": "windows"}).os == "windows"


def test_engine_host_without_os_keeps_generic_console():
    net = lab()
    net.devices["h1"].os = None
    s = CliSession(net, net.devices["h1"])
    assert s.prompt == "h1>" and "Success rate" in s.execute("ping 192.168.2.10 2")


# ----------------------------------- Linux ----------------------------------------
def test_linux_prompt_ip_addr_and_ifconfig_from_node_state(lin):
    assert lin.prompt == "user@h1:~$"
    out = lin.execute("ip a")
    assert "2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500" in out
    assert "inet 192.168.1.10/24 brd 192.168.1.255 scope global eth0" in out
    assert f"link/ether {lin.device.interfaces['eth0'].mac} brd ff:ff:ff:ff:ff:ff" in out
    assert "inet 192.168.1.10  netmask 255.255.255.0  broadcast 192.168.1.255" in lin.execute("ifconfig")
    assert lin.execute("ip -br a").splitlines()[1].startswith("eth0             UP")


def test_linux_ping_reachable_and_unreachable(lin):
    out = lin.execute("ping -c 3 192.168.2.10")
    assert out.startswith("PING 192.168.2.10 (192.168.2.10) 56(84) bytes of data.\n")
    assert "64 bytes from 192.168.2.10: icmp_seq=1 ttl=63 time=" in out
    assert "3 packets transmitted, 3 received, 0% packet loss, time 2" in out and "rtt min/avg/max/mdev = " in out
    lin.device.default_gateway = None
    assert lin.execute("ping -c 1 192.168.2.10") == "ping: connect: Network is unreachable\n"
    lin.execute("sudo ip route add default via 192.168.1.1")
    lost = lin.execute("ping -c 2 192.168.1.77")
    assert "2 packets transmitted, 0 received," in lost and "100% packet loss" in lost and "rtt" not in lost
    assert "Temporary failure in name resolution" in lin.execute("ping nowhere.lab")


def test_linux_still_takes_the_generic_console_spellings(lin):
    assert "2 packets transmitted, 2 received" in lin.execute("ping 192.168.2.10 2")
    lin.device.default_gateway = None
    assert lin.execute("ip default-gateway 192.168.1.1") == "" and lin.device.default_gateway == IPv4Address("192.168.1.1")
    assert "eth0" in lin.execute("show ip interface brief")
    lin.execute("enable")
    lin.execute("configure terminal")
    assert lin.prompt == "h1(config)#"
    lin.execute("tcp listen 8080")
    lin.execute("end")
    assert 8080 in lin.device.tcp_listen_ports and lin.prompt == "user@h1:~$"


def test_linux_traceroute_and_unknown_command(lin):
    out = lin.execute("traceroute 192.168.2.10")
    assert out.splitlines()[0] == "traceroute to 192.168.2.10 (192.168.2.10), 30 hops max, 60 byte packets"
    assert " 1  192.168.1.1 (192.168.1.1)" in out and " 2  192.168.2.10 (192.168.2.10)" in out
    assert lin.execute("frobnicate -x") == "bash: frobnicate: command not found\n"


def test_linux_ip_changes_need_root_and_write_back_to_the_node(lin):
    assert lin.execute("ip addr add 10.1.1.1/24 dev eth0") == "RTNETLINK answers: Operation not permitted\n"
    assert lin.execute("sudo ip addr add 10.1.1.1/24 dev eth0") == ""
    assert IPv4Interface_in(lin, "10.1.1.1/24")
    lin.execute("sudo ip link set dev eth0 down")
    assert "state DOWN" in lin.execute("ip link show eth0")
    lin.execute("sudo ip route del default")
    assert lin.device.default_gateway is None and "default" not in lin.execute("ip route")
    lin.execute("ip default-gateway 192.168.1.1")     # spelling older projects use
    assert lin.device.default_gateway == IPv4Address("192.168.1.1")


def IPv4Interface_in(sess, text):
    return any(str(x) == text for x in sess.device.interfaces["eth0"].ips)


def test_linux_filesystem_everyday_commands(lin):
    assert lin.execute("pwd") == "/home/user\n"
    assert lin.execute("cd /etc") == "" and lin.prompt == "user@h1:/etc$"
    assert "hosts" in lin.execute("ls") and "127.0.0.1 localhost" in lin.execute("cat /etc/hosts")
    assert "nameserver 192.168.1.1" in (lin.device.__setattr__("dns_server", IPv4Address("192.168.1.1")) or lin.execute("cat /etc/resolv.conf"))
    assert lin.execute("cd nosuch") == "bash: cd: nosuch: No such file or directory\n"
    lin.execute("cd")
    lin.execute("mkdir lab")
    lin.execute("echo hello world > lab/a.txt")
    lin.execute("echo second >> lab/a.txt")
    assert lin.execute("cat lab/a.txt") == "hello world\nsecond\n"
    assert lin.execute("cat lab/a.txt | grep sec") == "second\n"
    assert lin.execute("cp lab/a.txt lab/b.txt") == "" and lin.execute("ls lab") == "a.txt  b.txt\n"
    lin.execute("mv lab/b.txt lab/c.txt")
    assert "total" in lin.execute("ls -l lab") and "c.txt" in lin.execute("ls -l lab")
    rows = lin.execute("ls -la lab").splitlines()   # R19-19: . and .. listed
    assert rows[1].endswith(" .") and rows[2].endswith(" ..")
    assert lin.execute("rm lab") == "rm: cannot remove 'lab': Is a directory\n"
    assert lin.execute("rm -r lab") == "" and "lab" not in lin.execute("ls")
    assert lin.execute("whoami") == "user\n" and lin.execute("uname -a").startswith("Linux h1 5.15.0")
    assert lin.execute("head -n1 /etc/hosts") == "127.0.0.1 localhost\n"


def test_linux_sudo_root_prompt_systemctl_and_apt(lin):
    assert "Interactive authentication required" in lin.execute("systemctl start cron")
    assert lin.execute("sudo -i") == "" and lin.prompt == "root@h1:~#"
    assert lin.execute("apt install nginx").count("Setting up nginx") == 1
    assert "80" in lin.execute("ss -tuln") and 80 in lin.device.tcp_listen_ports
    assert "active (running)" in lin.execute("systemctl status nginx")
    lin.execute("systemctl stop nginx")
    assert 80 not in lin.device.tcp_listen_ports and "inactive (dead)" in lin.execute("systemctl status nginx")
    assert lin.execute("apt install nosuchpkg").endswith("E: Unable to locate package nosuchpkg\n")
    lin.execute("exit")
    assert lin.prompt == "user@h1:~$"


def test_linux_tab_completion_and_help(lin):
    assert lin.complete("tracer", 6)["insert_text"] == "traceroute"  # traceroute6 too, as on Ubuntu: no space yet
    assert lin.complete("tracerou", 8)["items"] == ["traceroute", "traceroute6"]
    assert lin.complete("ip ad", 5)["insert_text"] == "addr "
    assert "eth0" in lin.complete("ip link set dev ", 16)["items"]
    assert lin.complete("cat /etc/res", 12)["insert_text"] == "/etc/resolv.conf "
    assert lin.complete("cd /e", 5)["insert_text"] == "/etc/"
    assert "sudo" in lin.complete("su", 2)["items"]
    assert lin.complete("ping --help", 11)["items"] == []
    assert "Usage: ping [options] <destination>" in lin.execute("ping --help")


# ----------------------------------- Windows --------------------------------------
def test_windows_prompt_ipconfig_and_ipconfig_all(win):
    assert win.prompt == "C:\\Users\\user>"
    out = win.execute("ipconfig")
    assert "Ethernet adapter Ethernet:" in out and "IPv4 Address" in out and "192.168.2.10" in out
    assert "Subnet Mask" in out and "255.255.255.0" in out and "Default Gateway" in out and "192.168.2.1" in out
    full = win.execute("IPCONFIG /all")
    mac = str(win.device.interfaces["eth0"].mac).replace(":", "-").upper()
    assert mac in full and "Host Name . . . . . . . . . . . . : H2" in full and "192.168.2.10(Preferred)" in full


def test_windows_ping_reachable_and_unreachable(win):
    out = win.execute("ping -n 3 192.168.1.10")
    assert out.startswith("\nPinging 192.168.1.10 with 32 bytes of data:\n")
    assert "Reply from 192.168.1.10: bytes=32 time" in out and "TTL=63" in out
    assert "Packets: Sent = 3, Received = 3, Lost = 0 (0% loss)," in out and "Approximate round trip times in milli-seconds:" in out
    lost = win.execute("ping -n 2 192.168.2.99")
    assert "Packets: Sent = 2, Received = 0, Lost = 2 (100% loss)," in lost or "Destination host unreachable" in lost
    win.device.default_gateway = None
    assert "PING: transmit failed. General failure." in win.execute("ping -n 1 10.9.9.9")
    assert "could not find host nowhere.lab" in win.execute("ping nowhere.lab")


def test_windows_tracert_unknown_command_and_case_insensitive(win):
    out = win.execute("TRACERT 192.168.1.10")
    assert "Tracing route to 192.168.1.10" in out and "192.168.2.1" in out and out.rstrip().endswith("Trace complete.")
    assert win.execute("frobnicate") == "'frobnicate' is not recognized as an internal or external command,\noperable program or batch file.\n"
    assert win.execute("HostName") == "h2\n"


def test_windows_netsh_name_equals_quoted_adapter(win):
    """RC22 F-16: `name="Ethernet"` (quotes kept by the tokenizer) names the adapter like the unquoted form."""
    assert win.execute('netsh interface ip set address name="Ethernet" static 192.168.2.78 255.255.255.0 192.168.2.1') == ""
    assert "192.168.2.78" in win.execute('netsh interface ip show config name="Ethernet"')


def test_windows_netsh_set_address_route_arp(win):
    assert win.execute('netsh interface ip set address "Ethernet" static 192.168.2.77 255.255.255.0 192.168.2.1') == ""
    assert str(win.device.interfaces["eth0"].ips[0]) == "192.168.2.77/24"
    cfg = win.execute("netsh interface ip show config")
    assert 'Configuration for interface "Ethernet"' in cfg and "192.168.2.77" in cfg and "Default Gateway:" in cfg
    assert "0.0.0.0          0.0.0.0    192.168.2.1" in win.execute("route print")
    win.execute("ping -n 1 192.168.1.10")
    assert "192.168.2.1" in win.execute("arp -a") and "dynamic" in win.execute("arp -a")


def test_windows_filesystem_everyday_commands(win):
    assert "Directory of C:\\Users\\user" in win.execute("dir") and "<DIR>          Desktop" in win.execute("dir")
    assert win.execute("cd Documents") == "" and win.prompt == "C:\\Users\\user\\Documents>"
    assert win.execute("type readme.txt") == "Welcome to h2.\n"
    assert "localhost" in win.execute("type C:\\Windows\\System32\\drivers\\etc\\hosts")
    win.execute("echo hi there > n.txt")
    assert win.execute("TYPE N.TXT") == "hi there\n"
    assert win.execute("copy n.txt m.txt") == "        1 file(s) copied.\n"
    assert "m.txt" in win.execute("dir /b") and win.execute("del m.txt") == ""
    assert win.execute("type m.txt") == "The system cannot find the file specified.\n"
    assert win.execute("cd nosuch") == "The system cannot find the path specified.\n"
    assert win.execute("mkdir sub") == "" and win.execute("mkdir sub") == "A subdirectory or file sub already exists.\n"
    assert "Windows 11" in win.execute("systeminfo") and "cmd.exe" in win.execute("tasklist")


def test_windows_tab_completion_and_help(win):
    assert win.complete("ipconf", 6)["insert_text"] == "ipconfig "
    assert win.complete("ipconfig /re", 12)["items"] == ["/release", "/renew"]
    assert win.complete("type read", 9)["insert_text"] == "readme.txt " or win.complete("cd Doc", 6)["insert_text"] == "Documents\\"
    assert win.complete("cd Doc", 6)["insert_text"] == "Documents\\"
    assert "Usage: ping" in win.execute("ping /?")


# ----------------------------------- API / persistence ----------------------------
async def _host_project(client, os_=None):
    pid = (await client.post("/api/projects", json={"name": "oslab"})).json()["id"]
    for name, ip in (("pc1", "10.0.0.2/24"), ("pc2", "10.0.0.3/24")):
        body = {"project_id": pid, "name": name, "kind": "host", "interfaces": [{"id": f"{name}-e0", "node_id": "", "name": "eth0", "ip": [ip]}]}
        if os_ and name == "pc2":
            body["os"] = os_
        assert (await client.post("/api/nodes", json=body)).status_code == 201
    link = await client.post("/api/links", json={"project_id": pid, "a_iface": "pc1-e0", "b_iface": "pc2-e0", "type": "copper"})
    assert link.status_code == 201, link.text
    return pid


async def test_os_defaults_to_linux_switches_and_survives_archive_roundtrip(client):
    pid = await _host_project(client)
    nodes = {n["name"]: n for n in (await client.get(f"/api/projects/{pid}/topology")).json()["nodes"]}
    assert nodes["pc1"]["os"] == "linux" and nodes["pc2"]["os"] == "linux"
    patched = await client.patch(f"/api/nodes/{nodes['pc2']['id']}", json={"os": "windows"})
    assert patched.status_code == 200 and patched.json()["os"] == "windows"
    assert (await client.patch(f"/api/nodes/{nodes['pc2']['id']}", json={"os": "beos"})).status_code == 422
    archive = (await client.get(f"/api/projects/{pid}/archive")).json()
    new_pid = (await client.post("/api/projects/import", json=archive)).json()["id"]
    copy = {n["name"]: n["os"] for n in (await client.get(f"/api/projects/{new_pid}/topology")).json()["nodes"]}
    assert copy == {"pc1": "linux", "pc2": "windows"}


async def test_console_api_serves_the_os_shell(client):
    pid = await _host_project(client, os_="windows")
    lin = (await client.post(f"/api/lab/{pid}/cli", json={"node": "pc1", "command": "ip -br a"})).json()
    assert lin["prompt"] == "user@pc1:~$" and "10.0.0.2/24" in lin["output"]
    win = (await client.post(f"/api/lab/{pid}/cli", json={"node": "pc2", "command": "ping -n 2 10.0.0.2"})).json()
    assert win["prompt"] == "C:\\Users\\user>" and "Reply from 10.0.0.2" in win["output"]
    gw = (await client.post(f"/api/lab/{pid}/cli", json={"node": "pc2", "command": "route add 0.0.0.0 mask 0.0.0.0 10.0.0.2"})).json()
    assert gw["output"] == " OK!\n"
    stored = {n["name"]: n for n in (await client.get(f"/api/projects/{pid}/topology")).json()["nodes"]}["pc2"]
    assert stored["intent"]["gateway"] == "10.0.0.2"           # console edit written back like the other dialects


def test_ws_banner_for_host_names_its_shell_not_the_nos_dialect():
    from types import SimpleNamespace

    from app.api.ws import _banner_dialect

    host = SimpleNamespace(kind="host", os="windows", nos="forgeos", device_type_id=None)
    assert _banner_dialect(host) == "windows host shell"
    router = SimpleNamespace(kind="router", os="linux", nos="forgeos", device_type_id=None)
    assert "host shell" not in _banner_dialect(router)


def test_windows_ping_loopback_replies(win):
    out = win.execute("ping -n 2 127.0.0.1")
    assert "General failure" not in out and "Reply from 127.0.0.1" in out and "0% loss" in out


# ------------------------- gaps found against VPCS 0.8.5 (Dec 2026) -------------------------
def lab6() -> Network:
    """h1 (Linux) and h2 (Windows) on one dual-stack LAN; h3 behind r1 on IPv6."""
    net = Network(seed=1)
    h1, h2, r1, h3 = (net.add_device(Host("h1")), net.add_device(Host("h2")), net.add_device(Router("r1")),
                      net.add_device(Host("h3")))
    lan = [net.add_iface(h1, "eth0", ["192.168.1.10/24", "2001:db8:1::10/64"]),
           net.add_iface(h2, "eth0", ["192.168.1.20/24", "2001:db8:1::20/64"])]
    from engine.netstack.switching import Switch

    sw = net.add_device(Switch("sw"))
    for n, i in enumerate([*lan, net.add_iface(r1, "eth0", ["192.168.1.1/24", "2001:db8:1::1/64"])]):
        net.connect(f"l{n}", i, net.add_iface(sw, f"p{n}"))
    net.connect("lan2", net.add_iface(r1, "eth1", ["2001:db8:2::1/64"]), net.add_iface(h3, "eth0", ["2001:db8:2::30/64"]))
    for h, gw in ((h1, "2001:db8:1::1"), (h2, "2001:db8:1::1"), (h3, "2001:db8:2::1")):
        h.default_gateway6 = __import__("ipaddress").IPv6Address(gw)
    h1.default_gateway = IPv4Address("192.168.1.1")
    h1.os, h2.os, h3.os = "linux", "windows", "linux"
    net.start()
    return net


def test_linux_ping_and_traceroute_over_ipv6():
    net = lab6()
    s = CliSession(net, net.devices["h1"])
    out = s.execute("ping -c 2 2001:db8:1::20")
    assert out.startswith("PING 2001:db8:1::20(2001:db8:1::20) 56 data bytes\n")
    assert "64 bytes from 2001:db8:1::20: icmp_seq=1 ttl=64" in out and "2 received, 0% packet loss" in out
    assert "2 received" in s.execute("ping6 -c 2 2001:db8:2::30")
    assert "Address family for hostname not supported" in s.execute("ping -4 -c 1 2001:db8:1::20")
    tr = s.execute("traceroute 2001:db8:2::30")
    assert tr.startswith("traceroute to 2001:db8:2::30 (2001:db8:2::30), 30 hops max, 80 byte packets")
    assert " 1  2001:db8:1::1 (2001:db8:1::1)" in tr and " 2  2001:db8:2::30 (2001:db8:2::30)" in tr
    assert "connect: Network is unreachable" in s.execute("ping6 -c 1 2001:db8:99::1") or \
        "100% packet loss" in s.execute("ping6 -c 1 2001:db8:99::1")


def test_linux_ping_ttl_reaches_only_so_far(lin):
    out = lin.execute("ping -c 1 -t 1 192.168.2.10")
    assert "From 192.168.1.1 icmp_seq=1 Time to live exceeded" in out
    assert "1 received" in lin.execute("ping -c 1 -t 2 192.168.2.10")
    assert "out of range" in lin.execute("ping -t 0 192.168.2.10")


def test_linux_neighbour_tables_show_both_families_and_flush(lin):
    lin.execute("ping -c 1 192.168.2.10")
    assert "192.168.1.1 dev eth0 lladdr" in lin.execute("ip neigh")
    assert "? (192.168.1.1) at " in lin.execute("arp -a")
    assert "Operation not permitted" in lin.execute("ip neigh flush all")
    assert "Operation not permitted" in lin.execute("arp -d 192.168.1.1")
    lin.execute("sudo -i")
    assert lin.execute("arp -d 192.168.1.1") == "" and "192.168.1.1" not in lin.execute("ip neigh")
    lin.execute("ping -c 1 192.168.2.10")
    assert lin.execute("ip neigh flush dev eth0") == "" and lin.execute("ip -4 neigh") == ""
    assert "Flush requires arguments" in lin.execute("ip neigh flush")


def test_windows_ping_ipv6_ttl_and_arp_delete():
    net = lab6()
    s = CliSession(net, net.devices["h2"])
    out = s.execute("ping -n 2 2001:db8:1::10")
    assert "Pinging 2001:db8:1::10 with 32 bytes of data:" in out
    assert "Reply from 2001:db8:1::10: time<1ms\n" in out and "TTL=" not in out
    assert "Received = 2, Lost = 0" in s.execute("ping -6 -n 2 2001:db8:2::30")
    assert "could not find host" in s.execute("ping -4 2001:db8:1::10")
    assert "  1    <1 ms    <1 ms    <1 ms  2001:db8:1::1\n  2 " in s.execute("tracert 2001:db8:2::30")
    net4 = lab()
    w = CliSession(net4, net4.devices["h2"])
    assert "Reply from 192.168.2.1: TTL expired in transit." in w.execute("ping -n 1 -i 1 192.168.1.10")
    assert "TTL=" in w.execute("ping -n 1 -i 2 192.168.1.10")
    assert "valid range is from 1 to 255" in w.execute("ping -i 300 192.168.1.10")
    assert "  192.168.2.1 " in w.execute("arp -a")
    assert w.execute("arp -d 192.168.2.1") == "" and "  192.168.2.1 " not in w.execute("arp -a")
    assert "Element not found" in w.execute("arp -d 192.168.2.1")
    w.execute("ping -n 1 192.168.1.10")
    assert w.execute("arp -d *") == "" and "dynamic" not in w.execute("arp -a")
