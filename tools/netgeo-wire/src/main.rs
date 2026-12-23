//! DRAFT: NAT uplink for one VM NIC, rootless, Linux only.
//!
//! VM (unix datagram, one frame each) <-> netgeo-wire <-> passt (unix stream, u32 BE length + frame)
//!
//! usage: netgeo-wire LOCAL.sock REMOTE.sock
//!   LOCAL  bound here (the VM's peer, `n<i>.r`), REMOTE is the VM's end (`n<i>.v`).
//!   passt is started here, its socket next to LOCAL, so its safety flags cannot be forgotten.
//!   Runs until stdin closes.
//!   The paths must sit in a 0700 directory, as NetGeo's VM runtime directory is.
//!
//! The lab gets 10.0.2.15/24, gateway 10.0.2.2, DNS 10.0.2.3, and reaches public IPv4 only: not the host
//! (any address it holds, public ones included), not the host's LAN.

use std::io::{self, Read, Write};
use std::os::unix::fs::{FileTypeExt, PermissionsExt};
use std::os::unix::net::{UnixDatagram, UnixStream};
use std::path::{Path, PathBuf};
use std::ffi::{c_char, c_int, c_uint, c_void};
use std::time::{Duration, Instant};
use std::net::Ipv4Addr;
use std::process::{Child, Command, Stdio};
use std::{env, fs, process, thread};

const MIN_FRAME: usize = 14; // Ethernet header
const MAX_FRAME: usize = 65535;
const PASST_ARGS: &[&str] = &[
    "-f", "-1", "-q", "-4", "-a", "10.0.2.15", "-n", "24", "-g", "10.0.2.2",
    "-D", "10.0.2.3", "--dns-forward", "10.0.2.3", "--no-map-gw", "-t", "none", "-u", "none",
];

const HOST_REFRESH: Duration = Duration::from_secs(2);

/// Egress policy: ARP, and IPv4 to passt's gateway or DNS, DHCP broadcast, or a public address the host does not
/// hold. All else is dropped (IPv6 and VLAN tags included). The rest of 10.0.2.0/24 is dropped too: on a host whose
/// own LAN is 10.0.2.0/24 (a VirtualBox NAT guest) passt would carry it there.
fn allowed(frame: &[u8], host: &[Ipv4Addr]) -> bool {
    match frame.get(12..14) {
        Some([0x08, 0x06]) => true,
        Some([0x08, 0x00]) => frame.get(30..34).is_some_and(|d| {
            let ip = Ipv4Addr::new(d[0], d[1], d[2], d[3]);
            let [a, b, _, _] = ip.octets();
            ip.is_broadcast()
                || ip == Ipv4Addr::new(10, 0, 2, 2)
                || ip == Ipv4Addr::new(10, 0, 2, 3)
                || !(a == 0 || a >= 224 || ip.is_private() || ip.is_loopback() || ip.is_link_local()
                    || (a == 100 && (64..128).contains(&b)) || host.contains(&ip)
                    // IETF special-use, VPN fake-IP pools and the Azure host agent: never the public internet
                    || ip.octets()[..3] == [192, 0, 0] || (a == 198 && (b == 18 || b == 19)) || ip == Ipv4Addr::new(168, 63, 129, 16))
        }),
        _ => false,
    }
}

#[repr(C)]
struct IfAddrs {
    next: *mut IfAddrs,
    name: *mut c_char,
    flags: c_uint,
    addr: *mut SockAddrIn, // read only when its family is AF_INET
    netmask: *mut c_void,
    broadaddr: *mut c_void,
    data: *mut c_void,
}

#[repr(C)]
struct SockAddrIn {
    family: u16,
    port: u16,
    addr: [u8; 4],
}

extern "C" {
    fn getifaddrs(out: *mut *mut IfAddrs) -> c_int;
    fn freeifaddrs(list: *mut IfAddrs);
}

/// Every IPv4 address on the host's interfaces. passt connects from the host, so a lab packet to one of them
/// reaches a host service even with `--no-map-gw`. Read again while running: DHCP and VPNs change them.
fn host_addrs() -> Vec<Ipv4Addr> {
    const AF_INET: u16 = 2;
    let mut list = std::ptr::null_mut();
    // SAFETY: getifaddrs fills `list` on success; it is walked read-only and freed once.
    unsafe {
        if getifaddrs(&mut list) != 0 {
            return Vec::new();
        }
        let mut out = Vec::new();
        let mut it = list;
        while let Some(entry) = it.as_ref() {
            if let Some(sa) = entry.addr.as_ref() {
                if sa.family == AF_INET {
                    out.push(Ipv4Addr::from(sa.addr));
                }
            }
            it = entry.next;
        }
        freeifaddrs(list);
        out
    }
}

/// Frames from the VM to passt. `buf[..4]` is reserved for the length, so each frame is one write, no copy.
fn uplink(vm: &UnixDatagram, mut passt: impl Write) -> io::Result<()> {
    let mut buf = vec![0u8; 4 + MAX_FRAME];
    let (mut host, mut read_at) = (host_addrs(), Instant::now());
    loop {
        let n = vm.recv(&mut buf[4..])?;
        if read_at.elapsed() > HOST_REFRESH {
            (host, read_at) = (host_addrs(), Instant::now());
        }
        if n < MIN_FRAME || !allowed(&buf[4..4 + n], &host) {
            continue;
        }
        buf[..4].copy_from_slice(&(n as u32).to_be_bytes());
        passt.write_all(&buf[..4 + n])?;
    }
}

/// Frames from passt to the VM. A VM that is not up, or not reading, loses frames: Ethernet drops.
fn downlink(mut passt: impl Read, vm: &UnixDatagram, remote: &Path) -> io::Result<()> {
    let mut buf = vec![0u8; MAX_FRAME];
    let mut connected = false;
    loop {
        let mut len = [0u8; 4];
        passt.read_exact(&mut len)?;
        let n = u32::from_be_bytes(len) as usize;
        if !(MIN_FRAME..=MAX_FRAME).contains(&n) {
            // the stream cannot be resynchronised after a bad length
            return Err(io::Error::new(io::ErrorKind::InvalidData, format!("bad frame length {n}")));
        }
        passt.read_exact(&mut buf[..n])?;
        // pinned to a real socket: a symlink planted in its place is not followed
        if !connected {
            connected = fs::symlink_metadata(remote).is_ok_and(|m| m.file_type().is_socket()) && vm.connect(remote).is_ok();
        }
        if connected {
            if let Err(e) = vm.send(&buf[..n]) {
                // a restarted VM has a new socket: connect again on the next frame
                connected = e.kind() == io::ErrorKind::WouldBlock;
            }
        }
    }
}

fn bind(local: &Path) -> io::Result<UnixDatagram> {
    // remove only a stale socket of ours, never some other file
    if fs::symlink_metadata(local).is_ok_and(|m| m.file_type().is_socket()) {
        fs::remove_file(local)?;
    }
    let sock = UnixDatagram::bind(local)?;
    fs::set_permissions(local, fs::Permissions::from_mode(0o600))?;
    sock.set_write_timeout(Some(Duration::from_millis(1)))?;
    Ok(sock)
}

/// First IPv4 resolver of the host. `-D` stops passt reading it itself, so it is handed over with `--dns-host`.
fn host_resolver(resolv_conf: &str) -> Option<Ipv4Addr> {
    resolv_conf.lines().find_map(|l| {
        let mut words = l.split_whitespace();
        (words.next() == Some("nameserver")).then(|| words.next()?.parse().ok())?
    })
}

/// The socket file appears before passt listens on it, so connecting is retried.
fn start_passt(path: &Path) -> io::Result<(Child, UnixStream)> {
    let mut command = Command::new("passt");
    command.args(PASST_ARGS);
    match fs::read_to_string("/etc/resolv.conf").ok().as_deref().and_then(host_resolver) {
        Some(dns) => _ = command.arg("--dns-host").arg(dns.to_string()),
        None => eprintln!("netgeo-wire: no IPv4 resolver on the host, the lab gets no DNS"),
    }
    let mut child = command.arg("-s").arg(path).stdin(Stdio::null()).spawn()?;
    for _ in 0..100 {
        if let Ok(stream) = UnixStream::connect(path) {
            return Ok((child, stream));
        }
        thread::sleep(Duration::from_millis(20));
    }
    let _ = child.kill();
    let _ = child.wait();
    Err(io::Error::new(io::ErrorKind::TimedOut, "passt did not start"))
}

fn run(local: PathBuf, remote: PathBuf) -> io::Result<()> {
    // passt exits by itself (-1) when this process and its socket go away
    let (_passt, stream) = start_passt(&local.with_extension("passt"))?;
    let vm = bind(&local)?;
    let (vm_up, stream_up) = (vm.try_clone()?, stream.try_clone()?);
    // two blocking threads: a frame wakes its own direction, nothing polls
    thread::spawn(move || {
        let result = uplink(&vm_up, stream_up);
        eprintln!("netgeo-wire: uplink stopped: {result:?}");
        process::exit(1);
    });
    // whoever started us holds stdin open: its end (NetGeo stopped or crashed) ends the uplink
    thread::spawn(|| {
        let _ = io::copy(&mut io::stdin(), &mut io::sink());
        process::exit(0);
    });
    downlink(stream, &vm, &remote)
}

fn main() {
    let args: Vec<PathBuf> = env::args_os().skip(1).map(PathBuf::from).collect();
    let [local, remote] = args.as_slice() else {
        eprintln!("usage: netgeo-wire LOCAL.sock REMOTE.sock");
        process::exit(2);
    };
    if let Err(e) = run(local.clone(), remote.clone()) {
        eprintln!("netgeo-wire: {e}");
        process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frames_cross_both_ways_and_runts_are_dropped() {
        let dir = env::temp_dir().join(format!("netgeo-wire-{}", process::id()));
        fs::create_dir_all(&dir).unwrap();
        let (local, remote) = (dir.join("n0.r"), dir.join("n0.v"));
        let vm = bind(&local).unwrap();
        let guest = bind(&remote).unwrap();
        guest.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        let (ours, mut passt) = UnixStream::pair().unwrap();
        passt.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        let (vm_up, up) = (vm.try_clone().unwrap(), ours.try_clone().unwrap());
        let path = remote.clone();
        thread::spawn(move || uplink(&vm_up, up));
        thread::spawn(move || downlink(ours, &vm, &path));

        guest.send_to(&[1u8; 5], &local).unwrap(); // runt: must not reach passt
        let mut arp = [7u8; 60];
        arp[12..14].copy_from_slice(&[0x08, 0x06]);
        guest.send_to(&[7u8; 60], &local).unwrap(); // unknown ethertype: dropped
        guest.send_to(&arp, &local).unwrap();
        let mut got = [0u8; 64];
        passt.read_exact(&mut got).unwrap();
        assert_eq!(got[..4], 60u32.to_be_bytes());
        assert_eq!(got[4..], arp);

        passt.write_all(&60u32.to_be_bytes()).unwrap();
        passt.write_all(&[9u8; 60]).unwrap();
        let mut frame = [0u8; 128];
        let n = guest.recv(&mut frame).unwrap();
        assert_eq!(frame[..n], [9u8; 60]);
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn the_lab_reaches_public_addresses_only() {
        let to = |ip: [u8; 4]| {
            let mut f = [0u8; 34];
            f[12] = 0x08;
            f[30..].copy_from_slice(&ip);
            allowed(&f, &[Ipv4Addr::new(203, 0, 113, 7)])
        };
        for ip in [[1, 1, 1, 1], [10, 0, 2, 2], [10, 0, 2, 3], [255, 255, 255, 255]] {
            assert!(to(ip), "{ip:?}");
        }
        for ip in [[127, 0, 0, 1], [10, 1, 0, 1], [10, 0, 2, 1], [10, 0, 2, 99], [172, 16, 0, 1], [192, 168, 1, 1],
                   [100, 72, 0, 1], [169, 254, 1, 1], [224, 0, 0, 1], [203, 0, 113, 7],
                   [192, 0, 0, 192], [198, 18, 0, 1], [168, 63, 129, 16]] {
            assert!(!to(ip), "{ip:?}");
        }
    }

    #[test]
    fn the_host_addresses_are_read() {
        assert!(host_addrs().contains(&Ipv4Addr::LOCALHOST));
    }

    #[test]
    fn the_first_ipv4_resolver_is_used() {
        let conf = "# x\nsearch lan\nnameserver fe80::1\nnameserver 10.255.255.254\nnameserver 1.1.1.1\n";
        assert_eq!(host_resolver(conf), Some(Ipv4Addr::new(10, 255, 255, 254)));
        assert_eq!(host_resolver("search lan\n"), None);
    }

    #[test]
    fn a_bad_length_ends_the_link() {
        let vm = UnixDatagram::unbound().unwrap();
        let err = downlink(&u32::MAX.to_be_bytes()[..], &vm, Path::new("/nonexistent")).unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::InvalidData);
    }
}
