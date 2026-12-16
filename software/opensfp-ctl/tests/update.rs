use opensfp_ctl::gowin_fs::fs_to_bin;
use opensfp_ctl::mock::*;
use opensfp_ctl::proto::*;
use opensfp_ctl::update::*;
use opensfp_ctl::cmds::run_with;

fn image(n: usize) -> Vec<u8> {
    (0..n).map(|i| (i * 7 + 3) as u8).collect()
}
fn noprog() -> impl FnMut(u32, u32) { |_, _| {} }

#[test]
fn fs_to_bin_matches_python_tool() {
    // expected.bin was produced once by firmware/rp2040/host/opensfp_mgmt.py:fs_to_bin on sample.fs
    let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures/");
    let text = std::fs::read_to_string(format!("{dir}sample.fs")).unwrap();
    let want = std::fs::read(format!("{dir}sample.expected.bin")).unwrap();
    assert_eq!(fs_to_bin(&text).unwrap(), want);
    assert!(fs_to_bin("0101\n").is_err());
}

#[test]
fn update_writes_image_then_header() {
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    let img = image(10_000);
    update(&mut m, &img, false, &Layout::MULTIBOOT, 5, &mut noprog()).unwrap();
    let last_write = m.log.iter().rev().find(|(c, _)| *c == 0x13).unwrap();
    assert!(last_write.1 >= 0x80_0000 && last_write.1 < 0xFF_F000);
    // header exists only after the image (committed by firmware) and validates
    let hdr = &m.nor[0xFF_F000..0xFF_F000 + 4];
    assert_eq!(hdr, b"OSFP");
    assert_eq!(&m.nor[0x80_0000..0x80_0000 + img.len()], &img[..]);
    assert!(!m.flash_owned);
    assert_eq!(m.fpga_state, 3, "fpga reconfigured");
    let out = run_with(&mut m, &["status"], false, false).unwrap();
    assert!(out.contains("update image: valid"), "{out}");
}

#[test]
fn flash_update_interrupted_leaves_header_invalid() {
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    // golden image in place, then a good update, then an interrupted one
    update(&mut m, &image(8192), true, &Layout::MULTIBOOT, 1, &mut noprog()).unwrap();
    let golden = m.nor[..8192].to_vec();
    update(&mut m, &image(9000), false, &Layout::MULTIBOOT, 2, &mut noprog()).unwrap();
    m.fail_after_writes = Some(m.writes_done + 3);
    let r = update(&mut m, &image(20_000), false, &Layout::MULTIBOOT, 3, &mut noprog());
    assert!(r.is_err());
    m.fail_after_writes = None;
    let out = run_with(&mut m, &["status"], false, false).unwrap();
    assert!(out.contains("update image: invalid (interrupted)"), "{out}");
    assert_eq!(&m.nor[..8192], &golden[..], "golden region untouched");
}

#[test]
fn golden_region_protected_without_flag() {
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    update(&mut m, &image(5000), false, &Layout::MULTIBOOT, 1, &mut noprog()).unwrap();
    assert!(m.log.iter().all(|(_, a)| *a >= 0x80_0000), "no erase/write below UPDATE_BASE: {:?}", m.log);
    // and the firmware model refuses if a (buggy) host tries
    let mut c = opensfp_ctl::client::Client::connect(&mut m).unwrap();
    c.call(Cmd::FlashAcquire, &[]).unwrap();
    let e = c.call(Cmd::FlashErase, &[0, 0, 0, 0, 0, 0x10, 0, 0]).unwrap_err();
    assert_eq!(e.status(), Some(Status::Protected));
}

#[test]
fn header_sector_not_writable_directly() {
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    let mut c = opensfp_ctl::client::Client::connect(&mut m).unwrap();
    c.call(Cmd::FlashAcquire, &[]).unwrap();
    let mut p = 0xFF_F000u32.to_le_bytes().to_vec();
    p.extend_from_slice(b"OSFP");
    assert_eq!(c.call(Cmd::FlashWrite, &p).unwrap_err().status(), Some(Status::Protected));
}

#[test]
fn crc_mismatch_detected() {
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    m.corrupt_write = Some(2);
    let r = update(&mut m, &image(5000), false, &Layout::MULTIBOOT, 1, &mut noprog());
    assert!(matches!(r, Err(UpdateError::Verify { .. })), "{r:?}");
    assert_ne!(&m.nor[0xFF_F000..0xFF_F004], b"OSFP", "no header after failed verify");
}

#[test]
fn oversize_image_refused_before_touching_flash() {
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    let r = update(&mut m, &vec![0u8; 0x80_0000], false, &Layout::MULTIBOOT, 1, &mut noprog());
    assert!(matches!(r, Err(UpdateError::TooLarge { .. })));
    assert_eq!(m.requests_seen, 0);
}
