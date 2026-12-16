//! Crash-safe flash update (C5). Order is fixed: ACQUIRE, erase image region, write + CRC-verify
//! the image, IMAGE_COMMIT (the header is written last, by the firmware, only after it re-checks the
//! image CRC), RELEASE(reconfigure). An interrupted update therefore never validates.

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

pub fn update(
    link: &mut dyn Link,
    image: &[u8],
    golden: bool,
    layout: &Layout,
    version: u32,
    progress: &mut dyn FnMut(u32, u32),
) -> Result<(), UpdateError> {
    if image.is_empty() {
        return Err(UpdateError::Empty);
    }
    if image.len() as u64 > layout.slot_size as u64 {
        return Err(UpdateError::TooLarge { len: image.len(), max: layout.slot_size });
    }
    let base = if golden { layout.golden_addr } else { layout.update_addr };
    let mut c = Client::connect(link)?;
    // Flags are only sent when non-zero (the committed firmware takes an empty payload).
    let acq: &[u8] = if golden { &[FLASH_F_GOLDEN] } else { &[] };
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
            Err(e)
        }
    }
}

/// Re-reads the committed image and checks it against the header (`flash verify`).
pub fn verify(link: &mut dyn Link) -> Result<ImageInfo, CtlError> {
    let mut c = Client::connect(link)?;
    c.image_info()
}
