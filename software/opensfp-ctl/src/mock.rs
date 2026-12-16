//! In-memory emulation of the RP2040 management firmware (`MockMgmt`), used for `--mock`, tests
//! and simulation. Follows the committed protocol plus Plan 03 Task 5 semantics (golden protection,
//! header only via IMAGE_COMMIT, FLASH_ACQUIRE flags).

use crate::device::{Link, LinkError};
use crate::proto::*;
use std::collections::HashMap;
use std::time::Duration;

pub const NOR_SIZE: usize = 16 << 20;
pub const SECTOR: u32 = 4096;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Layout {
    pub golden_addr: u32,
    pub update_addr: u32,
    pub golden_size: u32,
    pub update_size: u32,
    pub header_addr: u32,
    pub protect_golden: bool,
}
impl Layout {
    /// C5: update image @0x000000, golden @0x800000 (GW5A loads 0 first, falls back to 0x800000).
    pub fn multiboot(&self) -> bool { self.golden_addr != self.update_addr }
    pub const MULTIBOOT: Layout =
        Layout { golden_addr: 0x80_0000, update_addr: 0, golden_size: 0x7F_F000, update_size: 0x80_0000, header_addr: 0xFF_F000, protect_golden: true };
    /// Single image: the only image is the golden image, so it is protected too (needs GOLDEN).
    pub const SINGLE: Layout =
        Layout { golden_addr: 0, update_addr: 0, golden_size: 0xFF_F000, update_size: 0xFF_F000, header_addr: 0xFF_F000, protect_golden: true };
    /// Layout of a default-constructed *mock* (cargo feature `multiboot`). The CLI itself never uses
    /// this: it reads the layout from INFO.reserved bit 1.
    pub fn build_default() -> Layout {
        if cfg!(feature = "multiboot") { Self::MULTIBOOT } else { Self::SINGLE }
    }
}

/// SFF-8472 A0h/A2h pages for a 10GBASE-SR module. Scaling per SFF-8472: temperature 1/256 degC,
/// Vcc 100 uV, TX bias 2 uA, power 0.1 uW. Raw values below are chosen, not quoted from the spec.
pub fn sample_pages(temp_c: f64, vcc_v: f64, tx_dbm: f64, rx_dbm: f64) -> ([u8; 128], [u8; 128]) {
    let mut a0 = [0u8; 128];
    let mut a2 = [0u8; 128];
    a0[0] = 0x03;
    a0[2] = 0x07;
    a0[3] = 0x10;
    a0[20..36].copy_from_slice(b"FINISAR CORP.   ");
    a0[40..56].copy_from_slice(b"FTLX8574D3BCL   ");
    a0[56..60].copy_from_slice(b"A   ");
    a0[60..62].copy_from_slice(&850u16.to_be_bytes());
    a0[63] = a0[0..63].iter().fold(0u8, |a, &b| a.wrapping_add(b));
    a0[68..84].copy_from_slice(b"OSFP20261216001 ");
    a0[92] = 0x68;
    a0[95] = a0[64..95].iter().fold(0u8, |a, &b| a.wrapping_add(b));
    let mw = |dbm: f64| 10f64.powf(dbm / 10.0);
    a2[96..98].copy_from_slice(&((temp_c * 256.0).round() as i16).to_be_bytes());
    a2[98..100].copy_from_slice(&((vcc_v * 10000.0).round() as u16).to_be_bytes());
    a2[100..102].copy_from_slice(&3100u16.to_be_bytes());
    a2[102..104].copy_from_slice(&((mw(tx_dbm) * 10000.0).round() as u16).to_be_bytes());
    a2[104..106].copy_from_slice(&((mw(rx_dbm) * 10000.0).round() as u16).to_be_bytes());
    (a0, a2)
}

pub struct MockMgmt {
    pub proto_version: u16,
    pub fpga_state: u8,
    pub flash_owned: bool,
    pub layout: Layout,
    pub nor: Vec<u8>,
    pub sfp: SfpStatus,
    pub power: PowerStatus,
    pub a0: [u8; 128],
    pub a2: [u8; 128],
    pub csr: HashMap<u32, u32>,
    pub fail_after_writes: Option<usize>,
    /// Flip one bit of the data of the n-th FLASH_WRITE (0-based) after it is stored.
    pub corrupt_write: Option<usize>,
    /// Register accesses while the FPGA is not running stall this long (bounded by the caller timeout).
    pub reg_stall: Duration,
    pub image_info_supported: bool,
    pub golden_flag: bool,
    /// header sector already dropped during this ACQUIRE session (firmware: first slot touch erases it)
    header_dropped: bool,
    pub requests_seen: usize,
    pub writes_done: usize,
    pub log: Vec<(u8, u32)>, // (cmd, addr) of flash erase/write
}

impl MockMgmt {
    pub fn new() -> Self {
        Self::with_layout(Layout::build_default())
    }
    pub fn with_layout(layout: Layout) -> Self {
        let (a0, a2) = sample_pages(42.5, 3.31, -3.0, -6.0);
        let mut csr = HashMap::new();
        csr.insert(crate::csr_generated::CSR_CTRL_ID, 0x0F5F_0002);
        MockMgmt {
            proto_version: PROTO_VERSION,
            fpga_state: 3,
            flash_owned: false,
            layout,
            nor: vec![0xFF; NOR_SIZE],
            sfp: SfpStatus {
                state: 4, flags: SFP_F_INFO | SFP_F_DDM | SFP_F_10G, power_level: 1, connector: 7,
                temp_mc: 42500, vcc_mv: 3310, tx_bias_ua: 6200, tx_power_nw: 501_000, rx_power_nw: 251_000,
                alarm_flags: 0, warn_flags: 0, wavelength_nm: 850, br_nominal_mbd: 10300,
                vendor: "FINISAR CORP.".into(), part: "FTLX8574D3BCL".into(), serial: "OSFP20261216001".into(),
                rev: "A".into(), insertions: 1, i2c_errors: 0,
            },
            power: PowerStatus {
                cc1_mv: 900, cc2_mv: 0, advert: 2, orient: 1, sfp_deny: 0, usb_u0: 1,
                host_budget_mw: 7500, sfp_budget_mw: 1500, module_max_mw: 1000,
            },
            a0, a2, csr,
            fail_after_writes: None, corrupt_write: None,
            reg_stall: Duration::from_secs(2),
            image_info_supported: true, golden_flag: false, header_dropped: false,
            requests_seen: 0, writes_done: 0, log: vec![],
        }
    }

    fn resp(cmd: u8, seq: u8, status: Status, payload: &[u8]) -> Vec<u8> {
        encode(cmd | 0x80, seq, status as u8, payload).unwrap()
    }

    fn in_protected(&self, addr: u32, len: u32, golden: bool) -> bool {
        let l = &self.layout;
        let hdr = addr < l.header_addr + SECTOR && addr + len > l.header_addr;
        let gold = l.protect_golden && !golden && addr < l.golden_addr + l.golden_size && addr + len > l.golden_addr;
        hdr || gold
    }

    /// Firmware behaviour: the first erase/write touching the update image erases a valid header sector, so an
    /// interrupted update can never leave a header vouching for a half-written image. Golden writes of a
    /// multiboot layout leave the update image's header alone.
    fn drop_header(&mut self, addr: u32, len: u32) {
        let l = self.layout;
        let slot = addr < l.update_addr + l.update_size && addr + len > l.update_addr;
        if self.header_dropped || !slot {
            return;
        }
        let ha = l.header_addr as usize;
        self.nor[ha..ha + SECTOR as usize].fill(0xFF);
        self.header_dropped = true;
    }

    fn image_info(&self) -> Vec<u8> {
        let h = self.layout.header_addr as usize;
        let b = &self.nor[h..h + 28];
        let magic = u32::from_le_bytes(b[0..4].try_into().unwrap());
        let mut valid = false;
        if magic == IMAGE_MAGIC {
            let hcrc = u32::from_le_bytes(b[24..28].try_into().unwrap());
            let addr = u32::from_le_bytes(b[8..12].try_into().unwrap()) as usize;
            let len = u32::from_le_bytes(b[12..16].try_into().unwrap()) as usize;
            let icrc = u32::from_le_bytes(b[16..20].try_into().unwrap());
            valid = crc32(&b[..24]) == hcrc
                && addr.checked_add(len).map_or(false, |e| e <= NOR_SIZE)
                && crc32(&self.nor[addr..addr + len]) == icrc;
        }
        let mut v = b.to_vec();
        v.push(valid as u8);
        v
    }

    fn handle(&mut self, f: &Frame, timeout: Duration) -> Result<Vec<u8>, LinkError> {
        let (c, s) = (f.cmd, f.seq);
        let p = &f.payload;
        let ok = |pl: &[u8]| Ok(Self::resp(c, s, Status::Ok, pl));
        let err = |st: Status| Ok(Self::resp(c, s, st, &[]));
        let u32at = |o: usize| u32::from_le_bytes(p[o..o + 4].try_into().unwrap());
        match c {
            0x01 => ok(&MgmtInfo {
                fw_version: 0x0200, proto_version: self.proto_version, max_payload: 1024,
                djtag_version: 1,
                reserved: if self.layout.multiboot() { INFO_F_MULTIBOOT } else { 0 }, build: "mock".into(),
            }.encode()),
            0x02 => ok(&[]),
            0x10 => {
                let golden = p.first().map_or(false, |b| b & 1 != 0);
                let _ = golden;
                self.header_dropped = false;
                self.flash_owned = true;
                self.fpga_state = 6;
                ok(&FlashInfo { jedec: [0xEF, 0x40, 0x18], sr1: 0, size: NOR_SIZE as u32 }.encode())
            }
            0x11 => {
                self.flash_owned = false;
                if p.first().copied().unwrap_or(0) != 0 { self.fpga_state = 3 } else { self.fpga_state = 4 }
                ok(&[])
            }
            0x12 | 0x13 | 0x14 | 0x15 | 0x16 if !self.flash_owned => err(Status::NotOwner),
            0x12 => {
                if p.len() != 8 { return err(Status::BadLen); }
                let (a, l) = (u32at(0), u32at(4));
                if a % SECTOR != 0 || l % SECTOR != 0 || (a as usize + l as usize) > NOR_SIZE { return err(Status::BadArg); }
                if self.in_protected(a, l, self.golden_flag) { return err(Status::Protected); }
                self.drop_header(a, l);
                self.log.push((c, a));
                self.nor[a as usize..(a + l) as usize].fill(0xFF);
                ok(&[])
            }
            0x13 => {
                if p.len() < 5 { return err(Status::BadLen); }
                let a = u32at(0);
                let data = &p[4..];
                if a as usize + data.len() > NOR_SIZE { return err(Status::BadArg); }
                if self.in_protected(a, data.len() as u32, self.golden_flag) { return err(Status::Protected); }
                if let Some(n) = self.fail_after_writes {
                    if self.writes_done >= n { return err(Status::Io); }
                }
                self.drop_header(a, data.len() as u32);
                self.log.push((c, a));
                for (i, b) in data.iter().enumerate() {
                    self.nor[a as usize + i] &= b; // NOR: program can only clear bits
                }
                if self.corrupt_write == Some(self.writes_done) {
                    self.nor[a as usize] ^= 0x01;
                }
                self.writes_done += 1;
                ok(&[])
            }
            0x14 => {
                if p.len() != 6 { return err(Status::BadLen); }
                let (a, l) = (u32at(0) as usize, u16::from_le_bytes([p[4], p[5]]) as usize);
                if a + l > NOR_SIZE { return err(Status::BadArg); }
                ok(&self.nor[a..a + l].to_vec())
            }
            0x15 => {
                if p.len() != 8 { return err(Status::BadLen); }
                let (a, l) = (u32at(0) as usize, u32at(4) as usize);
                if a + l > NOR_SIZE { return err(Status::BadArg); }
                ok(&crc32(&self.nor[a..a + l]).to_le_bytes())
            }
            0x16 => {
                if p.len() != 16 { return err(Status::BadLen); }
                let (a, l, crc, ver) = (u32at(0), u32at(4), u32at(8), u32at(12));
                if a as usize + l as usize > NOR_SIZE || crc32(&self.nor[a as usize..(a + l) as usize]) != crc {
                    return err(Status::BadArg);
                }
                if a != self.layout.golden_addr && a != self.layout.update_addr { return err(Status::BadArg); }
                if a == self.layout.golden_addr && self.layout.protect_golden && !self.golden_flag {
                    return err(Status::Protected);
                }
                let multi = self.layout.multiboot();
                let max = if a == self.layout.update_addr { self.layout.update_size } else { self.layout.golden_size };
                if l == 0 || l > max { return err(Status::BadArg); }
                // Multiboot: the header vouches for the update image only; a golden commit just verifies.
                if multi && a == self.layout.golden_addr { return ok(&[]); }
                let slot: u16 = if multi { 1 } else { 0 };
                let mut h = Vec::new();
                h.extend_from_slice(&IMAGE_MAGIC.to_le_bytes());
                h.extend_from_slice(&1u16.to_le_bytes());
                h.extend_from_slice(&slot.to_le_bytes());
                for x in [a, l, crc, ver] { h.extend_from_slice(&x.to_le_bytes()); }
                let hc = crc32(&h);
                h.extend_from_slice(&hc.to_le_bytes());
                let ha = self.layout.header_addr as usize;
                self.nor[ha..ha + SECTOR as usize].fill(0xFF);
                self.nor[ha..ha + 28].copy_from_slice(&h);
                self.header_dropped = false;
                ok(&[])
            }
            0x17 if !self.image_info_supported => err(Status::BadCmd),
            0x17 => ok(&self.image_info()),
            0x20 => ok(&FpgaStatus {
                state: self.fpga_state, done: (self.fpga_state == 3) as u8, ready: (self.fpga_state == 3) as u8,
                flash_owned: self.flash_owned as u8, configs_ok: 1, config_failures: 0, power_faults: 0,
                last_config_ms: 1200,
            }.encode()),
            0x21 => {
                // firmware: BUSY while the flash is held, and while the FPGA is off / powering / faulted
                if self.flash_owned || matches!(self.fpga_state, 0 | 1 | 7) { return err(Status::Busy); }
                self.fpga_state = 3;
                ok(&[])
            }
            0x22 => { self.fpga_state = if p.first().copied().unwrap_or(0) != 0 { 3 } else { 0 }; ok(&[]) }
            0x30 => ok(&self.sfp.encode()),
            0x33 => ok(&self.power.encode()),
            0x31 => {
                if p.len() != 3 { return err(Status::BadLen); }
                let page = match p[0] { 0x50 => &self.a0, 0x51 => &self.a2, _ => return err(Status::BadArg) };
                let (o, l) = (p[1] as usize, p[2] as usize);
                if o + l > 128 { return err(Status::BadArg); }
                ok(&page[o..o + l].to_vec())
            }
            0x32 => {
                if p.len() != 4 { return err(Status::BadLen); }
                if p[0] != 0 { self.sfp.flags |= SFP_F_TX_DISABLED } else { self.sfp.flags &= !SFP_F_TX_DISABLED }
                ok(&[])
            }
            0x40 | 0x41 => {
                if self.fpga_state != 3 {
                    let d = self.reg_stall.min(timeout);
                    std::thread::sleep(d);
                    if self.reg_stall > timeout { return Err(LinkError::Timeout); }
                    return err(Status::NoDevice);
                }
                if c == 0x40 {
                    if p.len() != 5 || p[4] == 0 || p[4] > 32 { return err(Status::BadArg); }
                    let a = u32at(0);
                    let mut v = Vec::new();
                    for i in 0..p[4] as u32 {
                        v.extend_from_slice(&self.csr.get(&(a + 4 * i)).copied().unwrap_or(0).to_le_bytes());
                    }
                    ok(&v)
                } else {
                    if p.len() < 8 || p.len() % 4 != 0 { return err(Status::BadLen); }
                    let a = u32at(0);
                    for (i, w) in p[4..].chunks(4).enumerate() {
                        self.csr.insert(a + 4 * i as u32, u32::from_le_bytes(w.try_into().unwrap()));
                    }
                    ok(&[])
                }
            }
            _ => err(Status::BadCmd),
        }
    }
}

impl Default for MockMgmt {
    fn default() -> Self { Self::new() }
}

impl Link for MockMgmt {
    fn xfer(&mut self, req: &[u8], timeout: Duration) -> Result<Vec<u8>, LinkError> {
        self.requests_seen += 1;
        let mut d = Deframer::new();
        let frames = d.feed(req);
        let f = frames.first().ok_or_else(|| LinkError::Io("mock: bad request frame".into()))?;
        // golden flag is latched by ACQUIRE
        if f.cmd == 0x10 {
            self.golden_flag = f.payload.first().map_or(false, |b| b & 1 != 0);
        }
        self.handle(f, timeout)
    }
}
