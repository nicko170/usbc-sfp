//! Gowin `.fs` bitstream (ASCII bits, MSB first) to raw bytes; same semantics as
//! `firmware/rp2040/host/opensfp_mgmt.py:fs_to_bin` and openFPGALoader's FsParser for flash.

#[derive(Debug, PartialEq, Eq)]
pub enum FsError {
    TruncatedLine(usize),
    BadChar(usize),
}
impl std::fmt::Display for FsError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            FsError::TruncatedLine(n) => write!(f, ".fs line {n} is not a multiple of 8 bits"),
            FsError::BadChar(n) => write!(f, ".fs line {n} contains a non-binary character"),
        }
    }
}
impl std::error::Error for FsError {}

pub fn fs_to_bin(text: &str) -> Result<Vec<u8>, FsError> {
    let mut out = Vec::new();
    for (i, line) in text.lines().enumerate() {
        let line = line.trim();
        if line.is_empty() {
            break;
        }
        if line.starts_with('/') {
            continue;
        }
        if line.len() % 8 != 0 {
            return Err(FsError::TruncatedLine(i + 1));
        }
        for chunk in line.as_bytes().chunks(8) {
            let mut b = 0u8;
            for &c in chunk {
                b = match c {
                    b'0' => b << 1,
                    b'1' => (b << 1) | 1,
                    _ => return Err(FsError::BadChar(i + 1)),
                };
            }
            out.push(b);
        }
    }
    Ok(out)
}
