//! Layout tests against the C compiler: build.rs compiles tests/vectors/gen_vectors.c against the
//! firmware headers; the Rust parsers must recover every sentinel and agree on sizeof.
use opensfp_ctl::proto::*;

fn vectors() -> Option<Vec<(String, usize, Vec<u8>)>> {
    let path = concat!(env!("OUT_DIR"), "/vectors.txt");
    let Ok(t) = std::fs::read_to_string(path) else {
        eprintln!("SKIP: no C compiler at build time, C layout vectors unavailable");
        return None;
    };
    Some(
        t.lines()
            .map(|l| {
                let mut p = l.split(' ');
                let name = p.next().unwrap().to_string();
                let size: usize = p.next().unwrap().parse().unwrap();
                let hex = p.next().unwrap();
                let bytes = (0..hex.len() / 2).map(|i| u8::from_str_radix(&hex[2 * i..2 * i + 2], 16).unwrap()).collect();
                (name, size, bytes)
            })
            .collect(),
    )
}
fn get(name: &str) -> Option<(usize, Vec<u8>)> {
    vectors()?.into_iter().find(|v| v.0 == name).map(|v| (v.1, v.2))
}

#[test]
fn info_layout_matches_c() {
    let Some((sz, b)) = get("info") else { return };
    assert_eq!(sz, MgmtInfo::SIZE);
    let i = MgmtInfo::parse(&b).unwrap();
    assert_eq!((i.fw_version, i.proto_version, i.max_payload, i.djtag_version, i.reserved), (0x0102, 0x0304, 0x0506, 7, 8));
    assert_eq!(i.build, "sentinel-build-01");
    assert_eq!(i.encode(), b);
}

#[test]
fn flash_layout_matches_c() {
    let Some((sz, b)) = get("flash") else { return };
    assert_eq!(sz, FlashInfo::SIZE);
    let f = FlashInfo::parse(&b).unwrap();
    assert_eq!((f.jedec, f.sr1, f.size), ([0xEF, 0x40, 0x18], 0x1C, 0x0100_0000));
}

#[test]
fn fpga_status_layout_matches_c() {
    let Some((sz, b)) = get("fpga") else { return };
    assert_eq!(sz, FpgaStatus::SIZE);
    let s = FpgaStatus::parse(&b).unwrap();
    assert_eq!((s.state, s.done, s.ready, s.flash_owned), (3, 1, 1, 0));
    assert_eq!((s.configs_ok, s.config_failures, s.power_faults, s.last_config_ms), (0x11223344, 0x55667788, 0x99AABBCC, 0xDDEEFF01));
    assert_eq!(s.encode(), b);
}

#[test]
fn sfp_status_layout_matches_c() {
    let Some((sz, b)) = get("sfp") else { return };
    assert_eq!(sz, SfpStatus::SIZE);
    let s = SfpStatus::parse(&b).unwrap();
    assert_eq!((s.state, s.power_level, s.connector), (4, 2, 7));
    assert_eq!(s.flags, SFP_F_INFO | SFP_F_DDM | SFP_F_10G);
    assert_eq!((s.temp_mc, s.vcc_mv, s.tx_bias_ua, s.tx_power_nw, s.rx_power_nw), (-12345, 3310, 6200, 562000, 316000));
    assert_eq!((s.alarm_flags, s.warn_flags, s.wavelength_nm, s.br_nominal_mbd), (0x1234, 0x5678, 850, 10300));
    assert_eq!((s.vendor.as_str(), s.part.as_str(), s.serial.as_str(), s.rev.as_str()), ("VENDOR-SENTINEL", "PART-SENTINEL-01", "SERIAL-SENTINEL", "A1"));
    assert_eq!((s.insertions, s.i2c_errors), (0xA1A2A3A4, 0xB1B2B3B4));
    assert_eq!(s.encode().len(), b.len());
}

#[test]
fn frame_encoder_matches_c() {
    let Some((_, b)) = get("frame") else { return };
    assert_eq!(encode(0x13, 7, 0, &[0, 1, 2, 3, 4, 5, 6, 7, 8, 9]).unwrap(), b);
}
