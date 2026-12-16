//! Typed client over a `Link`: sequencing, status mapping, INFO handshake with protocol check.

use crate::device::{Link, LinkError};
use crate::proto::*;
use std::time::Duration;

#[derive(Debug)]
pub enum CtlError {
    Link(LinkError),
    Proto(ProtoError),
    Status { cmd: u8, status: u8 },
    Mismatch { fw: u16, host: u16 },
    Other(String),
}
impl std::fmt::Display for CtlError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            CtlError::Link(e) => write!(f, "{e}"),
            CtlError::Proto(e) => write!(f, "{e}"),
            CtlError::Status { cmd, status } => write!(
                f,
                "device returned status {} ({}) for command {cmd:#04x}",
                status,
                Status::from_u8(*status).map(|s| format!("{s:?}")).unwrap_or_else(|| "?".into())
            ),
            CtlError::Mismatch { fw, host } => write!(
                f,
                "firmware speaks protocol {fw}, this opensfp-ctl speaks {host}; update opensfp-ctl or firmware"
            ),
            CtlError::Other(s) => write!(f, "{s}"),
        }
    }
}
impl std::error::Error for CtlError {}
impl From<LinkError> for CtlError {
    fn from(e: LinkError) -> Self { CtlError::Link(e) }
}
impl From<ProtoError> for CtlError {
    fn from(e: ProtoError) -> Self { CtlError::Proto(e) }
}

impl CtlError {
    pub fn status(&self) -> Option<Status> {
        match self {
            CtlError::Status { status, .. } => Status::from_u8(*status),
            _ => None,
        }
    }
}

pub struct Client<'a> {
    link: &'a mut dyn Link,
    seq: u8,
    pub info: MgmtInfo,
    pub timeout: Duration,
}

impl<'a> Client<'a> {
    /// Sends INFO and refuses (sending nothing else) on a protocol version mismatch.
    pub fn connect(link: &'a mut dyn Link) -> Result<Client<'a>, CtlError> {
        let mut c = Client {
            link,
            seq: 0,
            info: MgmtInfo { fw_version: 0, proto_version: 0, max_payload: 1024, djtag_version: 0, reserved: 0, build: String::new() },
            timeout: Duration::from_millis(1000),
        };
        let b = c.call(Cmd::Info, &[])?;
        c.info = MgmtInfo::parse(&b)?;
        if c.info.proto_version != PROTO_VERSION {
            return Err(CtlError::Mismatch { fw: c.info.proto_version, host: PROTO_VERSION });
        }
        Ok(c)
    }

    pub fn call(&mut self, cmd: Cmd, payload: &[u8]) -> Result<Vec<u8>, CtlError> {
        self.call_t(cmd, payload, self.timeout)
    }

    pub fn call_t(&mut self, cmd: Cmd, payload: &[u8], timeout: Duration) -> Result<Vec<u8>, CtlError> {
        self.seq = self.seq.wrapping_add(1);
        let seq = self.seq;
        let req = encode(cmd as u8, seq, 0, payload)?;
        let raw = self.link.xfer(&req, timeout)?;
        let mut df = Deframer::new();
        for f in df.feed(&raw) {
            if f.cmd == (cmd as u8 | 0x80) && f.seq == seq {
                return if f.status == 0 {
                    Ok(f.payload)
                } else {
                    Err(CtlError::Status { cmd: cmd as u8, status: f.status })
                };
            }
        }
        Err(CtlError::Other(format!("no valid response to command {:#04x}", cmd as u8)))
    }

    pub fn fpga_status(&mut self) -> Result<FpgaStatus, CtlError> {
        Ok(FpgaStatus::parse(&self.call(Cmd::FpgaStatus, &[])?)?)
    }
    pub fn sfp_status(&mut self) -> Result<SfpStatus, CtlError> {
        Ok(SfpStatus::parse(&self.call(Cmd::SfpStatus, &[])?)?)
    }
    pub fn power_status(&mut self) -> Result<PowerStatus, CtlError> {
        Ok(PowerStatus::parse(&self.call(Cmd::PowerStatus, &[])?)?)
    }
    pub fn sfp_read(&mut self, addr7: u8, off: u8, len: u8) -> Result<Vec<u8>, CtlError> {
        self.call(Cmd::SfpRead, &[addr7, off, len])
    }
    pub fn reg_read(&mut self, addr: u32, n: u8) -> Result<Vec<u32>, CtlError> {
        let mut p = addr.to_le_bytes().to_vec();
        p.push(n);
        let b = self.call_t(Cmd::FpgaRegRead, &p, Duration::from_millis(250))?;
        if b.len() != 4 * n as usize {
            return Err(CtlError::Other("short register read".into()));
        }
        Ok(b.chunks(4).map(|c| u32::from_le_bytes(c.try_into().unwrap())).collect())
    }
    pub fn reg_write(&mut self, addr: u32, words: &[u32]) -> Result<(), CtlError> {
        let mut p = addr.to_le_bytes().to_vec();
        for w in words {
            p.extend_from_slice(&w.to_le_bytes());
        }
        self.call_t(Cmd::FpgaRegWrite, &p, Duration::from_millis(250))?;
        Ok(())
    }
    pub fn image_info(&mut self) -> Result<ImageInfo, CtlError> {
        Ok(ImageInfo::parse(&self.call(Cmd::ImageInfo, &[])?)?)
    }
}
