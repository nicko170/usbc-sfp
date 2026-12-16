//! Transport abstraction and USB device discovery (nusb, no libusb).

use std::time::{Duration, Instant};

pub const VID: u16 = 0x1209;
pub const MGMT_PID: u16 = 0xF1A5; // pid.codes 1209:F1A5 ("flash"), C6
pub const IF_CLASS: u8 = 0xFF;
pub const IF_SUBCLASS: u8 = 0x53;
pub const IF_PROTOCOL: u8 = 0x01;
pub const UDEV_RULE_PATH: &str = "/etc/udev/rules.d/99-opensfp.rules";

#[derive(Debug)]
pub enum LinkError {
    NoDevice,
    Ambiguous(Vec<String>),
    NotFound(String),
    Permission,
    Timeout,
    Io(String),
}

impl LinkError {
    pub fn from_io(kind: std::io::ErrorKind) -> LinkError {
        match kind {
            std::io::ErrorKind::PermissionDenied => LinkError::Permission,
            std::io::ErrorKind::TimedOut => LinkError::Timeout,
            k => LinkError::Io(format!("{k:?}")),
        }
    }
}

impl std::fmt::Display for LinkError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            LinkError::NoDevice => write!(
                f,
                "no OpenSFP-USB management device ({VID:04x}:{MGMT_PID:04x}) found; use --mock for offline operation"
            ),
            LinkError::Ambiguous(s) => write!(
                f,
                "more than one OpenSFP-USB attached; pass --serial <S>. Serials: {}",
                s.join(", ")
            ),
            LinkError::NotFound(s) => write!(f, "no OpenSFP-USB with serial {s}"),
            LinkError::Permission => write!(
                f,
                "permission denied opening the USB device. Install the udev rule: sudo cp software/opensfp-ctl/udev/99-opensfp.rules {UDEV_RULE_PATH} && sudo udevadm control --reload && sudo udevadm trigger, then replug"
            ),
            LinkError::Timeout => write!(f, "timed out waiting for the device"),
            LinkError::Io(s) => write!(f, "USB I/O error: {s}"),
        }
    }
}
impl std::error::Error for LinkError {}

/// One request frame out, one response frame (raw bytes, possibly with leading noise) back.
pub trait Link {
    fn xfer(&mut self, req: &[u8], timeout: Duration) -> Result<Vec<u8>, LinkError>;
}

#[derive(Debug, Clone)]
pub struct DevInfo {
    pub serial: String,
}

/// Pure selection logic, used by `select_device` and unit-tested without hardware.
pub fn select_from(list: &[DevInfo], serial: Option<&str>) -> Result<usize, LinkError> {
    match (serial, list.len()) {
        (_, 0) => Err(LinkError::NoDevice),
        (Some(s), _) => list
            .iter()
            .position(|d| d.serial == s)
            .ok_or_else(|| LinkError::NotFound(s.to_string())),
        (None, 1) => Ok(0),
        (None, _) => Err(LinkError::Ambiguous(list.iter().map(|d| d.serial.clone()).collect())),
    }
}

pub struct UsbLink {
    iface: nusb::Interface,
    ep_out: u8,
    ep_in: u8,
    mps: usize,
}

fn map_nusb(e: std::io::Error) -> LinkError {
    LinkError::from_io(e.kind())
}

/// Enumerate matching management devices.
pub fn list_mgmt() -> Result<Vec<(nusb::DeviceInfo, u8)>, LinkError> {
    let mut v = Vec::new();
    for d in nusb::list_devices().map_err(map_nusb)? {
        if d.vendor_id() != VID || d.product_id() != MGMT_PID {
            continue;
        }
        let ifnum = d
            .interfaces()
            .find(|i| i.class() == IF_CLASS && i.subclass() == IF_SUBCLASS && i.protocol() == IF_PROTOCOL)
            .map(|i| i.interface_number());
        if let Some(n) = ifnum {
            v.push((d, n));
        }
    }
    Ok(v)
}

pub fn select_device(serial: Option<&str>) -> Result<UsbLink, LinkError> {
    let list = list_mgmt()?;
    let infos: Vec<DevInfo> = list
        .iter()
        .map(|(d, _)| DevInfo { serial: d.serial_number().unwrap_or("").to_string() })
        .collect();
    let idx = select_from(&infos, serial)?;
    let (info, ifnum) = &list[idx];
    let dev = info.open().map_err(map_nusb)?;
    let iface = dev.claim_interface(*ifnum).map_err(map_nusb)?;
    let (mut ep_out, mut ep_in, mut mps) = (0u8, 0u8, 64usize);
    for alt in iface.descriptors() {
        if alt.alternate_setting() != 0 {
            continue;
        }
        for ep in alt.endpoints() {
            if ep.transfer_type() != nusb::transfer::EndpointType::Bulk {
                continue;
            }
            if ep.address() & 0x80 != 0 {
                ep_in = ep.address();
                mps = ep.max_packet_size();
            } else {
                ep_out = ep.address();
            }
        }
    }
    if ep_in == 0 || ep_out == 0 {
        return Err(LinkError::Io("management interface lacks a bulk IN/OUT pair".into()));
    }
    Ok(UsbLink { iface, ep_out, ep_in, mps })
}

impl Link for UsbLink {
    fn xfer(&mut self, req: &[u8], timeout: Duration) -> Result<Vec<u8>, LinkError> {
        use futures_lite::future::{block_on, poll_once};
        let deadline = Instant::now() + timeout;
        let mut out_q = self.iface.bulk_out_queue(self.ep_out);
        out_q.submit(req.to_vec());
        let mut in_q = self.iface.bulk_in_queue(self.ep_in);
        let mut got = Vec::new();
        let mut df = crate::proto::Deframer::new();
        // drain OUT completion
        loop {
            if let Some(c) = block_on(poll_once(out_q.next_complete())) {
                c.status.map_err(|e| LinkError::Io(format!("{e:?}")))?;
                break;
            }
            if Instant::now() > deadline {
                out_q.cancel_all();
                return Err(LinkError::Timeout);
            }
            std::thread::sleep(Duration::from_millis(1));
        }
        loop {
            while in_q.pending() < 1 {
                in_q.submit(nusb::transfer::RequestBuffer::new(self.mps.max(64) * 8));
            }
            if let Some(c) = block_on(poll_once(in_q.next_complete())) {
                c.status.map_err(|e| LinkError::Io(format!("{e:?}")))?;
                got.extend_from_slice(&c.data);
                if !df.feed(&c.data).is_empty() {
                    in_q.cancel_all();
                    return Ok(got);
                }
                continue;
            }
            if Instant::now() > deadline {
                in_q.cancel_all();
                return Err(LinkError::Timeout);
            }
            std::thread::sleep(Duration::from_millis(1));
        }
    }
}

/// Same frames over TCP, for the simulation bridge (`--link tcp:host:port`).
pub struct TcpLink {
    s: std::net::TcpStream,
}
impl TcpLink {
    pub fn connect(addr: &str) -> Result<TcpLink, LinkError> {
        let s = std::net::TcpStream::connect(addr).map_err(|e| LinkError::Io(format!("{addr}: {e}")))?;
        s.set_nodelay(true).ok();
        Ok(TcpLink { s })
    }
}
impl Link for TcpLink {
    fn xfer(&mut self, req: &[u8], timeout: Duration) -> Result<Vec<u8>, LinkError> {
        use std::io::{Read, Write};
        let deadline = Instant::now() + timeout;
        self.s.write_all(req).map_err(|e| LinkError::Io(e.to_string()))?;
        let mut df = crate::proto::Deframer::new();
        let mut got = Vec::new();
        let mut buf = [0u8; 2048];
        loop {
            let left = deadline.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Err(LinkError::Timeout);
            }
            self.s.set_read_timeout(Some(left)).ok();
            match self.s.read(&mut buf) {
                Ok(0) => return Err(LinkError::Io("connection closed".into())),
                Ok(n) => {
                    got.extend_from_slice(&buf[..n]);
                    if !df.feed(&buf[..n]).is_empty() {
                        return Ok(got);
                    }
                }
                Err(e) if matches!(e.kind(), std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut) => {
                    return Err(LinkError::Timeout)
                }
                Err(e) => return Err(LinkError::Io(e.to_string())),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn dev(s: &str) -> DevInfo {
        DevInfo { serial: s.into() }
    }

    #[test]
    fn select_device_ambiguous_lists_serials() {
        let r = select_from(&[dev("AAA"), dev("BBB")], None);
        match r {
            Err(LinkError::Ambiguous(v)) => assert_eq!(v, vec!["AAA", "BBB"]),
            o => panic!("{o:?}"),
        }
        assert_eq!(select_from(&[dev("AAA"), dev("BBB")], Some("BBB")).unwrap(), 1);
        assert!(matches!(select_from(&[dev("AAA")], Some("ZZZ")), Err(LinkError::NotFound(_))));
        assert!(matches!(select_from(&[], None), Err(LinkError::NoDevice)));
        assert_eq!(select_from(&[dev("A")], None).unwrap(), 0);
    }

    #[test]
    fn open_permission_denied_message() {
        let m = LinkError::from_io(std::io::ErrorKind::PermissionDenied).to_string();
        assert!(m.contains("/etc/udev/rules.d/99-opensfp.rules"), "{m}");
        assert!(m.contains("sudo cp software/opensfp-ctl/udev/99-opensfp.rules"), "{m}");
    }
}
