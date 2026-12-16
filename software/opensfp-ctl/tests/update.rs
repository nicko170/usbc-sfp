use opensfp_ctl::gowin_fs::fs_to_bin;
use opensfp_ctl::mock::*;
use opensfp_ctl::proto::*;
use opensfp_ctl::update::*;
use opensfp_ctl::cmds::run_with;

fn image(n: usize) -> Vec<u8> {
    (0..n).map(|i| (i * 7 + 3) as u8).collect()
}
fn noprog() -> impl FnMut(u32, u32) { |_, _| {} }
fn nonote() -> impl FnMut(&str) { |_| {} }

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
    update(&mut m, &img, false, 5, &mut noprog(), &mut nonote()).unwrap();
    let last_write = m.log.iter().rev().find(|(c, _)| *c == 0x13).unwrap();
    assert!(last_write.1 < 0x80_0000, "update image lives below the golden image");
    // header exists only after the image (committed by firmware) and validates
    let hdr = &m.nor[0xFF_F000..0xFF_F000 + 4];
    assert_eq!(hdr, b"OSFP");
    assert_eq!(&m.nor[..img.len()], &img[..]);
    assert!(!m.golden_flag, "a normal update never asks for the golden region");
    assert!(!m.flash_owned);
    assert_eq!(m.fpga_state, 3, "fpga reconfigured");
    let out = run_with(&mut m, &["status"], false, false).unwrap();
    assert!(out.contains("update image: valid"), "{out}");
}

#[test]
fn flash_update_interrupted_leaves_header_invalid() {
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    // golden image in place, then a good update, then an interrupted one
    update(&mut m, &image(8192), true, 1, &mut noprog(), &mut nonote()).unwrap();
    let golden = m.nor[0x80_0000..0x80_0000 + 8192].to_vec();
    assert_eq!(golden, image(8192));
    let after_golden = m.log.len();
    update(&mut m, &image(9000), false, 2, &mut noprog(), &mut nonote()).unwrap();
    m.fail_after_writes = Some(m.writes_done + 3);
    let r = update(&mut m, &image(20_000), false, 3, &mut noprog(), &mut nonote());
    assert!(r.is_err());
    m.fail_after_writes = None;
    let out = run_with(&mut m, &["status"], false, false).unwrap();
    // the firmware drops the header on the first erase/write of the slot: nothing vouches for the
    // half-written image (old behaviour: a stale valid-looking header was left behind)
    assert!(!out.contains("update image: valid"), "{out}");
    assert_eq!(&m.nor[0xFF_F000..0xFF_F004], &[0xFF; 4], "header sector erased by the first erase");
    assert_eq!(&m.nor[0x80_0000..0x80_0000 + 8192], &golden[..], "golden image untouched, still bootable");
    assert!(m.log[after_golden..].iter().all(|(_, a)| *a < 0x80_0000), "updates never touched golden: {:?}", &m.log[after_golden..]);
}

#[test]
fn golden_region_protected_without_flag() {
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    update(&mut m, &image(5000), false, 1, &mut noprog(), &mut nonote()).unwrap();
    assert!(m.log.iter().filter(|(c, _)| *c == 0x12 || *c == 0x13).all(|(_, a)| *a < 0x80_0000),
        "no erase/write at or above the golden base: {:?}", m.log);
    // and the firmware model refuses if a (buggy) host tries
    let mut c = opensfp_ctl::client::Client::connect(&mut m).unwrap();
    c.call(Cmd::FlashAcquire, &[]).unwrap();
    let e = c.call(Cmd::FlashErase, &[0, 0, 0x80, 0, 0, 0x10, 0, 0]).unwrap_err();   // 0x800000, 4 KiB
    assert_eq!(e.status(), Some(Status::Protected));
    let e = c.call(Cmd::FlashErase, &[0, 0xF0, 0x7F, 0, 0, 0x20, 0, 0]).unwrap_err();   // straddles 0x800000
    assert_eq!(e.status(), Some(Status::Protected));
    assert_eq!(m.nor[0x80_0000], 0xFF);
}

#[test]
fn golden_update_targets_0x800000_with_flag_and_keeps_the_update_header() {
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    update(&mut m, &image(7000), false, 3, &mut noprog(), &mut nonote()).unwrap();
    let hdr_before = m.nor[0xFF_F000..0xFF_F000 + 28].to_vec();
    update(&mut m, &image(9000), true, 8, &mut noprog(), &mut nonote()).unwrap();
    assert!(m.golden_flag);
    assert_eq!(&m.nor[0x80_0000..0x80_0000 + 9000], &image(9000)[..]);
    assert_eq!(&m.nor[..7000], &image(7000)[..], "update image untouched by a golden write");
    assert_eq!(&m.nor[0xFF_F000..0xFF_F000 + 28], &hdr_before[..], "header still describes the update image");
    let out = run_with(&mut m, &["status"], false, false).unwrap();
    assert!(out.contains("update image: valid (version 3"), "{out}");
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
    let r = update(&mut m, &image(5000), false, 1, &mut noprog(), &mut nonote());
    assert!(matches!(r, Err(UpdateError::Verify { .. })), "{r:?}");
    assert_ne!(&m.nor[0xFF_F000..0xFF_F004], b"OSFP", "no header after failed verify");
}

#[test]
fn oversize_image_refused_before_touching_flash() {
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    let r = update(&mut m, &vec![0u8; 0x80_0001], false, 1, &mut noprog(), &mut nonote());
    assert!(matches!(r, Err(UpdateError::TooLarge { max: 0x80_0000, .. })));
    assert_eq!(m.requests_seen, 1, "only the INFO handshake was sent");
    // the golden slot ends at the header sector
    let mut m = MockMgmt::with_layout(Layout::MULTIBOOT);
    let r = update(&mut m, &vec![0u8; 0x7F_F001], true, 1, &mut noprog(), &mut nonote());
    assert!(matches!(r, Err(UpdateError::TooLarge { max: 0x7F_F000, .. })));
    assert_eq!(m.requests_seen, 1);
}

#[test]
fn single_layout_update_sends_golden_flag_and_warns() {
    let mut m = MockMgmt::with_layout(Layout::SINGLE);
    let mut notes: Vec<String> = vec![];
    // NOT a --golden update: in the single layout GOLDEN must be sent anyway (explicit, protected image)
    update(&mut m, &image(6000), false, 4, &mut noprog(), &mut |n| notes.push(n.to_string())).unwrap();
    assert!(m.golden_flag, "GOLDEN flag sent in the single-image layout");
    assert_eq!(&m.nor[..6000], &image(6000)[..]);
    assert_eq!(&m.nor[0xFF_F000..0xFF_F004], b"OSFP");
    assert!(notes.iter().any(|n| n.contains("JTAG") && n.contains("only")), "{notes:?}");
}

#[test]
fn single_layout_failed_update_prints_recovery_hint() {
    let mut m = MockMgmt::with_layout(Layout::SINGLE);
    m.fail_after_writes = Some(2);
    let mut notes: Vec<String> = vec![];
    let r = update(&mut m, &image(20_000), false, 1, &mut noprog(), &mut |n| notes.push(n.to_string()));
    assert!(r.is_err());
    assert!(notes.iter().any(|n| n.contains("recover over JTAG")), "{notes:?}");
    assert_ne!(&m.nor[0xFF_F000..0xFF_F004], b"OSFP", "no valid header after the failure");
}

#[test]
fn single_layout_protected_without_golden_flag() {
    let mut m = MockMgmt::with_layout(Layout::SINGLE);
    let mut c = opensfp_ctl::client::Client::connect(&mut m).unwrap();
    c.call(Cmd::FlashAcquire, &[]).unwrap();
    let e = c.call(Cmd::FlashErase, &[0, 0, 0, 0, 0, 0x10, 0, 0]).unwrap_err();
    assert_eq!(e.status(), Some(Status::Protected));
}

#[test]
fn layout_is_read_from_info_not_from_the_build() {
    // Both layouts, whatever the cargo features are: the CLI follows INFO.reserved bit 1.
    for (layout, base) in [(Layout::MULTIBOOT, 0usize), (Layout::SINGLE, 0usize)] {
        let mut m = MockMgmt::with_layout(layout);
        let dir = std::env::temp_dir().join(format!("osfp-layout-{}-{}", std::process::id(), layout.multiboot()));
        std::fs::write(&dir, image(5000)).unwrap();
        let out = run_with(&mut m, &["flash", "write", dir.to_str().unwrap()], false, false).unwrap();
        assert!(out.contains("flash write ok"), "{out}");
        assert_eq!(&m.nor[base..base + 5000], &image(5000)[..], "image lands at {base:#x}");
        assert_eq!(m.golden_flag, layout == Layout::SINGLE, "GOLDEN only where the single image is golden");
        std::fs::remove_file(&dir).ok();
    }
}
