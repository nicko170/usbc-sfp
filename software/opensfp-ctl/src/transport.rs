//! Transport abstraction for OpenSFP-USB Vendor Control Interface (VID 0x1209, PID 0x5346).
//! Supports:
//!   - Linux sysfs device discovery + USBFS control transfers (zero external crates)
//!   - Full in-memory MockDevice simulator (`--mock`) for hardware-free testing & CI

use crate::sfp::sample_10g_sr_pages;
use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;

pub const OPENSFP_VID: u16 = 0x1209;
pub const OPENSFP_PID: u16 = 0x5346;

#[derive(Debug, Clone)]
pub struct BridgeStatus {
    pub usb_speed: String,
    pub fpga_magic: u32,
    pub fw_version: String,
    pub xaui_aligned: bool,
    pub sfp_present: bool,
    pub sfp_rx_los: bool,
    pub sfp_tx_fault: bool,
    pub sfp_tx_disable: bool,
    pub link_mode: String,
    pub tx_frames: u64,
    pub tx_bytes: u64,
    pub rx_frames: u64,
    pub rx_crc_errors: u64,
    pub rx_bytes: u64,
}

pub trait BridgeTransport {
    fn get_status(&self) -> Result<BridgeStatus, String>;
    fn read_sfp_pages(&self) -> Result<([u8; 128], [u8; 128]), String>;
    fn mdio_read(&self, mmd: u8, reg: u16) -> Result<u16, String>;
    fn mdio_write(&mut self, mmd: u8, reg: u16, val: u16) -> Result<(), String>;
    fn set_laser(&mut self, enabled: bool) -> Result<(), String>;
    fn set_mode(&mut self, mode: &str) -> Result<(), String>;
}

/// Scans Linux `/sys/bus/usb/devices` for an attached OpenSFP-USB bridge (1209:5346).
pub fn find_linux_usb_device() -> Option<PathBuf> {
    let entries = fs::read_dir("/sys/bus/usb/devices").ok()?;
    for entry in entries.flatten() {
        let p = entry.path();
        let vid = fs::read_to_string(p.join("idVendor")).ok();
        let pid = fs::read_to_string(p.join("idProduct")).ok();
        if let (Some(v), Some(d)) = (vid, pid) {
            if v.trim().eq_ignore_ascii_case("1209") && d.trim().eq_ignore_ascii_case("5346") {
                return Some(p);
            }
        }
    }
    None
}

/// Full behavioral mock device for CI, development, and offline diagnostics.
pub struct MockBridge {
    pub status: BridgeStatus,
    pub mdio_regs: HashMap<(u8, u16), u16>,
    pub a0: [u8; 128],
    pub a2: [u8; 128],
}

impl MockBridge {
    pub fn new() -> Self {
        let (a0, a2) = sample_10g_sr_pages();
        let mut mdio_regs = HashMap::new();
        mdio_regs.insert((0x01, 0x0001), 0x0004); // PMA Link Up
        mdio_regs.insert((0x03, 0x0001), 0x0004); // PCS 10GBASE-R Link Up
        mdio_regs.insert((0x1E, 0x0000), 0x0610); // TLK10232 GLOBAL_CTRL_1
        mdio_regs.insert((0x1E, 0x0001), 0x0B00); // TLK10232 10GBASE-R + XAUI
        mdio_regs.insert((0x1E, 0x001D), 0x0000); // 156.25 MHz RefClk
        Self {
            status: BridgeStatus {
                usb_speed: "USB 3.2 Gen 2x2 (20 Gbps)".into(),
                fpga_magic: 0x5346_5031,
                fw_version: "1.0.0".into(),
                xaui_aligned: true,
                sfp_present: true,
                sfp_rx_los: false,
                sfp_tx_fault: false,
                sfp_tx_disable: false,
                link_mode: "10GBASE-R".into(),
                tx_frames: 1_248_910,
                tx_bytes: 1_842_391_200,
                rx_frames: 1_904_221,
                rx_crc_errors: 0,
                rx_bytes: 2_814_749_120,
            },
            mdio_regs,
            a0,
            a2,
        }
    }
}

impl BridgeTransport for MockBridge {
    fn get_status(&self) -> Result<BridgeStatus, String> {
        Ok(self.status.clone())
    }

    fn read_sfp_pages(&self) -> Result<([u8; 128], [u8; 128]), String> {
        Ok((self.a0, self.a2))
    }

    fn mdio_read(&self, mmd: u8, reg: u16) -> Result<u16, String> {
        Ok(*self.mdio_regs.get(&(mmd, reg)).unwrap_or(&0x0000))
    }

    fn mdio_write(&mut self, mmd: u8, reg: u16, val: u16) -> Result<(), String> {
        self.mdio_regs.insert((mmd, reg), val);
        Ok(())
    }

    fn set_laser(&mut self, enabled: bool) -> Result<(), String> {
        self.status.sfp_tx_disable = !enabled;
        Ok(())
    }

    fn set_mode(&mut self, mode: &str) -> Result<(), String> {
        match mode {
            "10g" => {
                self.status.link_mode = "10GBASE-R".into();
                self.mdio_write(0x1E, 0x0001, 0x0B00)?;
            }
            "1g" => {
                self.status.link_mode = "1000BASE-X".into();
                self.mdio_write(0x1E, 0x0001, 0x0300)?;
            }
            "loopback" => {
                self.status.link_mode = "DEEP_LOOPBACK".into();
                self.mdio_write(0x1E, 0x0001, 0x0B01)?;
            }
            _ => return Err(format!("Unsupported link mode '{mode}' (expected: 10g, 1g, loopback)")),
        }
        Ok(())
    }
}
