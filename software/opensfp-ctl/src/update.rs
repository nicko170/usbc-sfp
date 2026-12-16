//! Flash update (C5). Order is fixed: ACQUIRE, erase image region, write + CRC-verify the image,
//! IMAGE_COMMIT (the header is written last, by the firmware, only after it re-checks the image CRC),
//! RELEASE(reconfigure).
//!
//! An interrupted update never validates because the *firmware* erases the header sector on the first
//! erase/write that touches the update image, so no valid header vouches for a half-written image.
//! Layout (C5, GW5A multi boot): update image at 0x000000, golden at 0x800000. An update only touches
//! [0, 0x800000) and never sends the GOLDEN flag, so an interrupted one leaves the golden image intact
//! and the FPGA falls back to it. `--golden` targets 0x800000 with the flag. With the single-image layout
//! the image being overwritten is the only (golden) one, so a failure leaves the FPGA without a
//! bitstream and needs JTAG/BOOTSEL recovery (MGMT_PROTOCOL.md section 5/7). The layout is read from
//! INFO.reserved bit 1, never from a build-time setting.

use crate::client::{Client, CtlError};
use crate::mock::{Layout, SECTOR};
use crate::proto::*;
use crate::device::Link;
use std::time::Duration;

pub const CHUNK: usize = 512;
pub const FLASH_F_GOLDEN: u8 = 0x01;

#[derive(Debug)]
pub enum UpdateError {
    Ctl(CtlError),
    TooLarge { len: usize, max: u32 },
    Empty,
    Verify { addr: u32 },
}
impl std::fmt::Display for UpdateError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            UpdateError::Ctl(e) => write!(f, "{e}"),
            UpdateError::TooLarge { len, max } => write!(f, "image of {len} bytes exceeds the {max}-byte slot"),
            UpdateError::Empty => write!(f, "image is empty"),
            UpdateError::Verify { addr } => write!(f, "flash verify failed at {addr:#08x}"),
        }
    }
}
impl std::error::Error for UpdateError {}
impl From<CtlError> for UpdateError {
    fn from(e: CtlError) -> Self { UpdateError::Ctl(e) }
}

pub const SINGLE_IMAGE_WARNING: &str = "warning: single-image flash layout: this overwrites the only (golden) bitstream. \
If the update fails or USB is unplugged the FPGA will not boot; recover over JTAG \
(openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0xf1a5 <file.fs>) or BOOTSEL, see MGMT_PROTOCOL.md section 7";

/// Flash layout advertised by the firmware (INFO.reserved bit 1).
pub fn layout_from_info(info: &MgmtInfo) -> Layout {
    if info.multiboot() { Layout::MULTIBOOT } else { Layout::SINGLE }
}

/// `notice` receives warnings that must reach the user before flash is touched (and the recovery
/// hint when a single-image update fails).
pub fn update(
    link: &mut dyn Link,
    image: &[u8],
    golden: bool,
    version: u32,
    progress: &mut dyn FnMut(u32, u32),
    notice: &mut dyn FnMut(&str),
) -> Result<(), UpdateError> {
    if image.is_empty() {
        return Err(UpdateError::Empty);
    }
    let mut c = Client::connect(link)?;
    let layout = layout_from_info(&c.info);
    let (base, max) = if golden { (layout.golden_addr, layout.golden_size) } else { (layout.update_addr, layout.update_size) };
    if image.len() as u64 > max as u64 {
        return Err(UpdateError::TooLarge { len: image.len(), max });
    }
    // In the single-image layout the update slot IS the golden image: GOLDEN must be explicit.
    let single = layout.update_addr == layout.golden_addr;
    let send_golden = golden || (single && layout.protect_golden);
    if single {
        notice(SINGLE_IMAGE_WARNING);
    }
    // Flags are only sent when non-zero (the committed firmware takes an empty payload).
    let acq: &[u8] = if send_golden { &[FLASH_F_GOLDEN] } else { &[] };
    c.call(Cmd::FlashAcquire, acq)?;
    let r = (|| -> Result<(), UpdateError> {
        let len = image.len() as u32;
        let erase_len = len.div_ceil(SECTOR) * SECTOR;
        let mut p = base.to_le_bytes().to_vec();
        p.extend_from_slice(&erase_len.to_le_bytes());
        c.call_t(Cmd::FlashErase, &p, Duration::from_secs(60))?;
        for (i, chunk) in image.chunks(CHUNK).enumerate() {
            let addr = base + (i * CHUNK) as u32;
            let mut p = addr.to_le_bytes().to_vec();
            p.extend_from_slice(chunk);
            c.call(Cmd::FlashWrite, &p)?;
            progress(addr - base + chunk.len() as u32, len);
        }
        let want = crc32(image);
        let mut p = base.to_le_bytes().to_vec();
        p.extend_from_slice(&len.to_le_bytes());
        let got = c.call_t(Cmd::FlashCrc32, &p, Duration::from_secs(30))?;
        if got.len() != 4 || u32::from_le_bytes(got[..4].try_into().unwrap()) != want {
            return Err(UpdateError::Verify { addr: base });
        }
        let mut p = base.to_le_bytes().to_vec();
        for x in [len, want, version] {
            p.extend_from_slice(&x.to_le_bytes());
        }
        c.call(Cmd::ImageCommit, &p)?;
        Ok(())
    })();
    match r {
        Ok(()) => {
            c.call(Cmd::FlashRelease, &[1])?;
            Ok(())
        }
        Err(e) => {
            let _ = c.call(Cmd::FlashRelease, &[0]); // best effort; firmware also auto-releases on idle
            if single {
                notice("update failed with the only bitstream partly overwritten: the FPGA may not boot; \
recover over JTAG/BOOTSEL (MGMT_PROTOCOL.md section 7)");
            }
            Err(e)
        }
    }
}

/// Re-reads the committed image and checks it against the header (`flash verify`).
pub fn verify(link: &mut dyn Link) -> Result<ImageInfo, CtlError> {
    let mut c = Client::connect(link)?;
    c.image_info()
}
