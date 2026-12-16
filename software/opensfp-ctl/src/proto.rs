//! Management protocol codec. Mirrors `firmware/rp2040/src/{frame.h,mgmt_proto.h}`.
//! Struct layouts are verified against the C compiler's output in `tests/proto_vectors.rs`.

include!(concat!(env!("OUT_DIR"), "/proto_version.rs"));

pub const MAGIC: [u8; 2] = *b"SF";
pub const HDR_LEN: usize = 8;
pub const CRC_LEN: usize = 4;
pub const DEFAULT_MAX_PAYLOAD: usize = 1024;
pub const INFO_MAGIC: u32 = 0x4D46_534F;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ProtoError {
    PayloadTooLarge(usize),
    Short { need: usize, got: usize },
    BadMagic(u32),
}
impl std::fmt::Display for ProtoError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            ProtoError::PayloadTooLarge(n) => write!(f, "payload of {n} bytes exceeds the frame limit"),
            ProtoError::Short { need, got } => write!(f, "short struct: need {need} bytes, got {got}"),
            ProtoError::BadMagic(m) => write!(f, "bad INFO magic {m:#010x}"),
        }
    }
}
impl std::error::Error for ProtoError {}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Cmd {
    Info = 0x01,
    Reboot = 0x02,
    FlashAcquire = 0x10,
    FlashRelease = 0x11,
    FlashErase = 0x12,
    FlashWrite = 0x13,
    FlashRead = 0x14,
    FlashCrc32 = 0x15,
    /// Plan 03 Task 5 (not yet in the committed header): commit image header, `u32 addr,len,crc,version`.
    ImageCommit = 0x16,
    /// Plan 03 Task 5: -> 28-byte image header + `u8 valid`.
    ImageInfo = 0x17,
    FpgaStatus = 0x20,
    FpgaReconfig = 0x21,
    FpgaPower = 0x22,
    SfpStatus = 0x30,
    SfpRead = 0x31,
    SfpCtrl = 0x32,
    PowerStatus = 0x33,
    FpgaRegRead = 0x40,
    FpgaRegWrite = 0x41,
}

#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Status {
    Ok = 0,
    BadCmd,
    BadLen,
    BadArg,
    NotOwner,
    Io,
    Timeout,
    Busy,
    Unsupported,
    NoDevice,
    Protected,
}
impl Status {
    pub fn from_u8(v: u8) -> Option<Status> {
        use Status::*;
        Some(match v {
            0 => Ok, 1 => BadCmd, 2 => BadLen, 3 => BadArg, 4 => NotOwner, 5 => Io, 6 => Timeout,
            7 => Busy, 8 => Unsupported, 9 => NoDevice, 10 => Protected,
            _ => return None,
        })
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Frame {
    pub cmd: u8,
    pub seq: u8,
    pub status: u8,
    pub payload: Vec<u8>,
}

/// CRC-32/ISO-HDLC (zlib).
pub fn crc32(data: &[u8]) -> u32 {
    crc32_update(0, data)
}
pub fn crc32_update(prev: u32, data: &[u8]) -> u32 {
    let mut c = !prev;
    for &b in data {
        c ^= b as u32;
        for _ in 0..8 {
            c = if c & 1 != 0 { (c >> 1) ^ 0xEDB8_8320 } else { c >> 1 };
        }
    }
    !c
}

pub fn encode(cmd: u8, seq: u8, status: u8, payload: &[u8]) -> Result<Vec<u8>, ProtoError> {
    if payload.len() > DEFAULT_MAX_PAYLOAD {
        return Err(ProtoError::PayloadTooLarge(payload.len()));
    }
    let mut v = Vec::with_capacity(HDR_LEN + payload.len() + CRC_LEN);
    v.extend_from_slice(&MAGIC);
    v.extend_from_slice(&[cmd, seq, status, 0]);
    v.extend_from_slice(&(payload.len() as u16).to_le_bytes());
    v.extend_from_slice(payload);
    let c = crc32(&v);
    v.extend_from_slice(&c.to_le_bytes());
    Ok(v)
}

/// Byte-stream deframer: resyncs on the magic, drops frames with a bad CRC.
#[derive(Default)]
pub struct Deframer {
    buf: Vec<u8>,
}
impl Deframer {
    pub fn new() -> Self {
        Self::default()
    }
    pub fn feed(&mut self, data: &[u8]) -> Vec<Frame> {
        self.buf.extend_from_slice(data);
        let mut out = Vec::new();
        loop {
            // find magic
            match self.buf.windows(2).position(|w| w == MAGIC) {
                Some(0) => {}
                Some(p) => {
                    self.buf.drain(..p);
                }
                None => {
                    // keep a trailing 'S' that might start a magic
                    let keep = usize::from(self.buf.last() == Some(&MAGIC[0]));
                    let n = self.buf.len() - keep;
                    self.buf.drain(..n);
                    break;
                }
            }
            if self.buf.len() < HDR_LEN {
                break;
            }
            let len = u16::from_le_bytes([self.buf[6], self.buf[7]]) as usize;
            if len > DEFAULT_MAX_PAYLOAD {
                self.buf.drain(..1);
                continue;
            }
            let total = HDR_LEN + len + CRC_LEN;
            if self.buf.len() < total {
                break;
            }
            let want = u32::from_le_bytes(self.buf[total - 4..total].try_into().unwrap());
            if crc32(&self.buf[..total - 4]) == want {
                out.push(Frame {
                    cmd: self.buf[2],
                    seq: self.buf[3],
                    status: self.buf[4],
                    payload: self.buf[HDR_LEN..HDR_LEN + len].to_vec(),
                });
                self.buf.drain(..total);
            } else {
                self.buf.drain(..1); // bad CRC: resync after this magic
            }
        }
        out
    }
}

fn need(b: &[u8], n: usize) -> Result<(), ProtoError> {
    if b.len() < n { Err(ProtoError::Short { need: n, got: b.len() }) } else { Ok(()) }
}
fn le16(b: &[u8], o: usize) -> u16 { u16::from_le_bytes(b[o..o + 2].try_into().unwrap()) }
fn le32(b: &[u8], o: usize) -> u32 { u32::from_le_bytes(b[o..o + 4].try_into().unwrap()) }
fn cstr(b: &[u8]) -> String {
    let end = b.iter().position(|&c| c == 0).unwrap_or(b.len());
    String::from_utf8_lossy(&b[..end]).trim_end().to_string()
}

/// `MgmtInfo::reserved` bit 0: safe mode; bit 1: multiboot flash layout (golden @0, update @0x800000).
pub const INFO_F_SAFE_MODE: u8 = 0x01;
pub const INFO_F_MULTIBOOT: u8 = 0x02;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MgmtInfo {
    pub fw_version: u16,
    pub proto_version: u16,
    pub max_payload: u16,
    pub djtag_version: u8,
    pub reserved: u8,
    pub build: String,
}
impl MgmtInfo {
    pub const SIZE: usize = 36;
    pub fn multiboot(&self) -> bool { self.reserved & INFO_F_MULTIBOOT != 0 }
    pub fn parse(b: &[u8]) -> Result<Self, ProtoError> {
        need(b, Self::SIZE)?;
        let m = le32(b, 0);
        if m != INFO_MAGIC {
            return Err(ProtoError::BadMagic(m));
        }
        Ok(Self {
            fw_version: le16(b, 4),
            proto_version: le16(b, 6),
            max_payload: le16(b, 8),
            djtag_version: b[10],
            reserved: b[11],
            build: cstr(&b[12..36]),
        })
    }
    pub fn encode(&self) -> Vec<u8> {
        let mut v = Vec::with_capacity(Self::SIZE);
        v.extend_from_slice(&INFO_MAGIC.to_le_bytes());
        v.extend_from_slice(&self.fw_version.to_le_bytes());
        v.extend_from_slice(&self.proto_version.to_le_bytes());
        v.extend_from_slice(&self.max_payload.to_le_bytes());
        v.push(self.djtag_version);
        v.push(self.reserved);
        let mut s = [0u8; 24];
        let n = self.build.len().min(23);
        s[..n].copy_from_slice(&self.build.as_bytes()[..n]);
        v.extend_from_slice(&s);
        v
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FlashInfo {
    pub jedec: [u8; 3],
    pub sr1: u8,
    pub size: u32,
}
impl FlashInfo {
    pub const SIZE: usize = 8;
    pub fn parse(b: &[u8]) -> Result<Self, ProtoError> {
        need(b, Self::SIZE)?;
        Ok(Self { jedec: [b[0], b[1], b[2]], sr1: b[3], size: le32(b, 4) })
    }
    pub fn encode(&self) -> Vec<u8> {
        let mut v = self.jedec.to_vec();
        v.push(self.sr1);
        v.extend_from_slice(&self.size.to_le_bytes());
        v
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FpgaStatus {
    pub state: u8,
    pub done: u8,
    pub ready: u8,
    pub flash_owned: u8,
    pub configs_ok: u32,
    pub config_failures: u32,
    pub power_faults: u32,
    pub last_config_ms: u32,
}
pub const FPGA_STATES: [&str; 8] =
    ["off", "powering", "configuring", "running", "unconfigured", "config-failed", "hold", "fault"];
impl FpgaStatus {
    pub const SIZE: usize = 20;
    pub fn parse(b: &[u8]) -> Result<Self, ProtoError> {
        need(b, Self::SIZE)?;
        Ok(Self {
            state: b[0], done: b[1], ready: b[2], flash_owned: b[3],
            configs_ok: le32(b, 4), config_failures: le32(b, 8), power_faults: le32(b, 12),
            last_config_ms: le32(b, 16),
        })
    }
    pub fn encode(&self) -> Vec<u8> {
        let mut v = vec![self.state, self.done, self.ready, self.flash_owned];
        for x in [self.configs_ok, self.config_failures, self.power_faults, self.last_config_ms] {
            v.extend_from_slice(&x.to_le_bytes());
        }
        v
    }
    pub fn state_name(&self) -> &'static str {
        FPGA_STATES.get(self.state as usize).copied().unwrap_or("unknown")
    }
}

pub const SFP_F_INFO: u8 = 1 << 0;
pub const SFP_F_DDM: u8 = 1 << 1;
pub const SFP_F_TX_DISABLED: u8 = 1 << 2;
pub const SFP_F_POWER_DENIED: u8 = 1 << 3;
pub const SFP_F_RX_LOS: u8 = 1 << 4;
pub const SFP_F_TX_FAULT: u8 = 1 << 5;
pub const SFP_F_RATE_HIGH: u8 = 1 << 6;
pub const SFP_F_10G: u8 = 1 << 7;
pub const SFP_STATES: [&str; 7] = ["absent", "debounce", "powering", "identify", "ready", "error", "denied"];
pub const SFP_DENY: [&str; 5] = ["none", "module-power", "host-power", "module-unreadable", "rails-down"];
pub const USBC_ADVERT: [&str; 4] = ["none (treated as default)", "default", "1.5 A", "3.0 A"];
pub const USBC_ORIENT: [&str; 4] = ["unknown", "CC1", "CC2", "debug accessory"];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SfpStatus {
    pub state: u8,
    pub flags: u8,
    pub power_level: u8,
    pub connector: u8,
    pub temp_mc: i32,
    pub vcc_mv: u32,
    pub tx_bias_ua: u32,
    pub tx_power_nw: u32,
    pub rx_power_nw: u32,
    pub alarm_flags: u16,
    pub warn_flags: u16,
    pub wavelength_nm: u16,
    pub br_nominal_mbd: u16,
    pub vendor: String,
    pub part: String,
    pub serial: String,
    pub rev: String,
    pub insertions: u32,
    pub i2c_errors: u32,
}
impl SfpStatus {
    pub const SIZE: usize = 92;
    pub fn parse(b: &[u8]) -> Result<Self, ProtoError> {
        need(b, Self::SIZE)?;
        Ok(Self {
            state: b[0], flags: b[1], power_level: b[2], connector: b[3],
            temp_mc: le32(b, 4) as i32, vcc_mv: le32(b, 8), tx_bias_ua: le32(b, 12),
            tx_power_nw: le32(b, 16), rx_power_nw: le32(b, 20),
            alarm_flags: le16(b, 24), warn_flags: le16(b, 26),
            wavelength_nm: le16(b, 28), br_nominal_mbd: le16(b, 30),
            vendor: cstr(&b[32..48]), part: cstr(&b[48..64]), serial: cstr(&b[64..80]),
            rev: cstr(&b[80..84]), insertions: le32(b, 84), i2c_errors: le32(b, 88),
        })
    }
    pub fn encode(&self) -> Vec<u8> {
        let mut v = vec![self.state, self.flags, self.power_level, self.connector];
        v.extend_from_slice(&self.temp_mc.to_le_bytes());
        for x in [self.vcc_mv, self.tx_bias_ua, self.tx_power_nw, self.rx_power_nw] {
            v.extend_from_slice(&x.to_le_bytes());
        }
        for x in [self.alarm_flags, self.warn_flags, self.wavelength_nm, self.br_nominal_mbd] {
            v.extend_from_slice(&x.to_le_bytes());
        }
        for (s, n) in [(&self.vendor, 16), (&self.part, 16), (&self.serial, 16), (&self.rev, 4)] {
            let mut f = vec![0u8; n];
            let k = s.len().min(n);
            f[..k].copy_from_slice(&s.as_bytes()[..k]);
            v.extend_from_slice(&f);
        }
        v.extend_from_slice(&self.insertions.to_le_bytes());
        v.extend_from_slice(&self.i2c_errors.to_le_bytes());
        v
    }
    pub fn state_name(&self) -> &'static str {
        SFP_STATES.get(self.state as usize).copied().unwrap_or("unknown")
    }
}

/// POWER_STATUS (0x33), 16 bytes: USB-C advert, budgets and why the SFP is (not) allowed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PowerStatus {
    pub cc1_mv: u16,
    pub cc2_mv: u16,
    pub advert: u8,
    pub orient: u8,
    pub sfp_deny: u8,
    pub usb_u0: u8,
    pub host_budget_mw: u16,
    pub sfp_budget_mw: u16,
    pub module_max_mw: u16,
}
impl PowerStatus {
    pub const SIZE: usize = 16;
    pub fn parse(b: &[u8]) -> Result<Self, ProtoError> {
        need(b, Self::SIZE)?;
        Ok(Self {
            cc1_mv: le16(b, 0), cc2_mv: le16(b, 2), advert: b[4], orient: b[5], sfp_deny: b[6], usb_u0: b[7],
            host_budget_mw: le16(b, 8), sfp_budget_mw: le16(b, 10), module_max_mw: le16(b, 12),
        })
    }
    pub fn encode(&self) -> Vec<u8> {
        let mut v = Vec::with_capacity(Self::SIZE);
        v.extend_from_slice(&self.cc1_mv.to_le_bytes());
        v.extend_from_slice(&self.cc2_mv.to_le_bytes());
        v.extend_from_slice(&[self.advert, self.orient, self.sfp_deny, self.usb_u0]);
        for x in [self.host_budget_mw, self.sfp_budget_mw, self.module_max_mw, 0] {
            v.extend_from_slice(&x.to_le_bytes());
        }
        v
    }
    pub fn advert_name(&self) -> &'static str { USBC_ADVERT.get(self.advert as usize).copied().unwrap_or("unknown") }
    pub fn orient_name(&self) -> &'static str { USBC_ORIENT.get(self.orient as usize).copied().unwrap_or("unknown") }
    pub fn deny_name(&self) -> &'static str { SFP_DENY.get(self.sfp_deny as usize).copied().unwrap_or("unknown") }
}

/// Image header (Plan 03 Task 5, 28 bytes) + validity byte from IMAGE_INFO.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ImageInfo {
    pub magic: u32,
    pub hdr_version: u16,
    pub slot: u16,
    pub image_addr: u32,
    pub image_len: u32,
    pub image_crc32: u32,
    pub image_version: u32,
    pub hdr_crc32: u32,
    pub valid: bool,
}
pub const IMAGE_MAGIC: u32 = 0x5046_534F; // "OSFP"
impl ImageInfo {
    pub const SIZE: usize = 29;
    pub fn parse(b: &[u8]) -> Result<Self, ProtoError> {
        need(b, Self::SIZE)?;
        Ok(Self {
            magic: le32(b, 0), hdr_version: le16(b, 4), slot: le16(b, 6), image_addr: le32(b, 8),
            image_len: le32(b, 12), image_crc32: le32(b, 16), image_version: le32(b, 20),
            hdr_crc32: le32(b, 24), valid: b[28] != 0,
        })
    }
    pub fn encode(&self) -> Vec<u8> {
        let mut v = Vec::new();
        v.extend_from_slice(&self.magic.to_le_bytes());
        v.extend_from_slice(&self.hdr_version.to_le_bytes());
        v.extend_from_slice(&self.slot.to_le_bytes());
        for x in [self.image_addr, self.image_len, self.image_crc32, self.image_version, self.hdr_crc32] {
            v.extend_from_slice(&x.to_le_bytes());
        }
        v.push(self.valid as u8);
        v
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn golden_flash_write_frame() {
        // Same vector as firmware/rp2040/tests/test_flash_update.c and host/opensfp_mgmt.py:GOLDEN.
        let f = encode(0x13, 0x07, 0, &[0, 1, 2, 3, 4, 5, 6, 7, 8, 9]).unwrap();
        let hex: String = f.iter().map(|b| format!("{b:02x}")).collect();
        assert_eq!(hex, "5346130700000a00000102030405060708098c3efefb");
    }

    #[test]
    fn deframer_resyncs_after_garbage_and_bad_crc() {
        let good = encode(0x01, 1, 0, &[]).unwrap();
        let mut bad = encode(0x20, 2, 0, &[1, 2, 3]).unwrap();
        let n = bad.len();
        bad[n - 1] ^= 0xFF;
        let mut input = b"xx".to_vec();
        input.extend_from_slice(&bad);
        input.extend_from_slice(&good);
        let mut d = Deframer::new();
        let frames = d.feed(&input);
        assert_eq!(frames.len(), 1);
        assert_eq!(frames[0].cmd, 0x01);
    }

    #[test]
    fn deframer_handles_split_delivery() {
        let f = encode(0x14, 9, 0, &[7; 40]).unwrap();
        let mut d = Deframer::new();
        let mut got = vec![];
        for chunk in f.chunks(5) {
            got.extend(d.feed(chunk));
        }
        assert_eq!(got.len(), 1);
        assert_eq!(got[0].payload, vec![7; 40]);
    }

    #[test]
    fn power_status_layout_matches_firmware() {
        // offsets as in firmware/rp2040/tests/test_power_policy.c:test_power_status_layout
        let p = PowerStatus { cc1_mv: 900, cc2_mv: 99, advert: 2, orient: 1, sfp_deny: 1, usb_u0: 1,
                              host_budget_mw: 7500, sfp_budget_mw: 1500, module_max_mw: 2000 };
        let b = p.encode();
        assert_eq!(b.len(), 16);
        assert_eq!((b[4], b[5], b[6], b[7]), (2, 1, 1, 1));
        assert_eq!(u16::from_le_bytes([b[8], b[9]]), 7500);
        assert_eq!(u16::from_le_bytes([b[12], b[13]]), 2000);
        assert_eq!(PowerStatus::parse(&b).unwrap(), p);
        assert_eq!(p.deny_name(), "module-power");
    }

    #[test]
    fn oversize_payload_rejected() {
        assert!(encode(1, 0, 0, &vec![0; 1025]).is_err());
    }
}
