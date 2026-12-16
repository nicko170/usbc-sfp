use opensfp_ctl::cmds::run_with;
use opensfp_ctl::csr_generated::*;
use opensfp_ctl::mock::*;
use opensfp_ctl::proto::*;
use std::time::{Duration, Instant};

fn run(m: &mut MockMgmt, args: &[&str]) -> Result<String, String> {
    run_with(m, args, false, false).map_err(|e| e.to_string())
}

fn run_json(m: &mut MockMgmt, args: &[&str]) -> String {
    run_with(m, args, true, false).unwrap()
}

#[test]
fn status_reports_ids_and_states() {
    let mut m = MockMgmt::new();
    let out = run(&mut m, &["status"]).unwrap();
    assert!(out.contains("ctrl_id 0x0F5F0002"), "{out}");
    assert!(out.contains("fpga running"), "{out}");
    assert!(out.contains("sfp ready"), "{out}");
    assert!(out.contains(&format!("proto {PROTO_VERSION}")), "{out}");
}

#[test]
fn status_fpga_unconfigured_is_fast() {
    let mut m = MockMgmt::new();
    m.fpga_state = 4; // unconfigured; register reads would stall 2 s
    let t = Instant::now();
    let out = run(&mut m, &["status"]).unwrap();
    assert!(t.elapsed() < Duration::from_secs(1), "status took {:?}", t.elapsed());
    assert!(out.contains("fpga unconfigured"), "{out}");
    assert!(!out.contains("ctrl_id 0x"), "{out}");
}

#[test]
fn register_stall_is_bounded_by_timeout() {
    // Even a direct register read against a stalled bus returns within the 250 ms per-call budget.
    let mut m = MockMgmt::new();
    m.fpga_state = 4;
    let t = Instant::now();
    assert!(run(&mut m, &["reg", "read", "ctrl_id"]).is_err());
    assert!(t.elapsed() < Duration::from_secs(1));
}

#[test]
fn info_proto_mismatch_refuses() {
    let mut m = MockMgmt::new();
    m.proto_version = PROTO_VERSION + 1;
    for cmd in [vec!["status"], vec!["sfp", "info"], vec!["reg", "read", "ctrl_id"], vec!["fpga", "power", "off"]] {
        let e = run(&mut m, &cmd).unwrap_err();
        assert_eq!(
            e,
            format!(
                "firmware speaks protocol {}, this opensfp-ctl speaks {}; update opensfp-ctl or firmware",
                PROTO_VERSION + 1, PROTO_VERSION
            )
        );
    }
    assert_eq!(m.requests_seen, 4, "exactly one INFO per attempt, nothing else sent");
}

#[test]
fn sfp_power_denied_is_explained() {
    let mut m = MockMgmt::new();
    m.sfp.flags |= SFP_F_POWER_DENIED | SFP_F_TX_DISABLED;
    m.sfp.power_level = 3; // 2000 mW
    for cmd in [vec!["sfp", "info"], vec!["status"]] {
        let out = run(&mut m, &cmd).unwrap();
        assert!(out.contains("refused: module needs 2.0 W, board budget 1.5 W"), "{out}");
    }
}

#[test]
fn power_level_4_is_3_5_w_like_the_firmware() {
    let mut m = MockMgmt::new();
    m.sfp.flags |= SFP_F_POWER_DENIED | SFP_F_TX_DISABLED;
    m.sfp.power_level = 4;
    let out = run(&mut m, &["sfp", "info"]).unwrap();
    assert!(out.contains("power 3.5 W"), "{out}");
    assert!(out.contains("module needs 3.5 W"), "{out}");
}

#[test]
fn power_command_shows_advert_budget_deny_and_state() {
    let mut m = MockMgmt::new();
    m.power = PowerStatus {
        cc1_mv: 400, cc2_mv: 0, advert: 1, orient: 1, sfp_deny: 2, usb_u0: 0,
        host_budget_mw: 2500, sfp_budget_mw: 0, module_max_mw: 1500,
    };
    m.sfp.state = 6; // denied
    m.sfp.flags |= SFP_F_POWER_DENIED | SFP_F_TX_DISABLED;
    m.sfp.power_level = 2;
    let out = run(&mut m, &["power"]).unwrap();
    assert!(out.contains("usb-c advert default"), "{out}");
    assert!(out.contains("host budget 2500 mW, sfp budget 0 mW"), "{out}");
    assert!(out.contains("sfp state denied"), "{out}");
    assert!(out.contains("sfp deny reason host-power"), "{out}");
    assert!(out.contains("superspeed link (U0) down"), "{out}");
    assert!(out.contains("board budget 0.0 W"), "{out}");
    let j = run_json(&mut m, &["power"]);
    assert!(j.contains("\"sfp_deny\":\"host-power\"") && j.contains("\"sfp_state\":\"denied\""), "{j}");
    assert!(j.contains("\"sfp_budget_mw\":0"), "{j}");
}

#[test]
fn ddm_values_match_sff8472_scaling() {
    // Raw pages encode 42.5 C / 3.31 V / -3.00 dBm / -6.00 dBm using the SFF-8472 scale factors
    // (1/256 C, 100 uV, 0.1 uW); the decoder must give them back.
    let mut m = MockMgmt::new();
    let out = run(&mut m, &["sfp", "ddm"]).unwrap();
    let num = |key: &str| -> f64 {
        out.lines().find(|l| l.starts_with(key)).unwrap().split_whitespace().nth(key.split_whitespace().count()).unwrap().parse().unwrap()
    };
    assert!((num("temperature") - 42.5).abs() < 0.01, "{out}");
    assert!((num("vcc") - 3.31).abs() < 0.01, "{out}");
    assert!((num("tx power") + 3.00).abs() < 0.01, "{out}");
    assert!((num("rx power") + 6.00).abs() < 0.01, "{out}");
    assert!(out.contains("checksums ok"));
}

#[test]
fn json_output_is_well_formed() {
    let mut m = MockMgmt::new();
    let out = run_with(&mut m, &["status"], true, false).unwrap();
    assert!(out.starts_with('{') && out.ends_with('}') && out.contains("\"ctrl_id\":\"0x0F5F0002\""), "{out}");
}

#[test]
fn reg_read_write_by_name() {
    let mut m = MockMgmt::new();
    run(&mut m, &["reg", "write", "ctrl_scratch", "0xdeadbeef"]).unwrap();
    let out = run(&mut m, &["reg", "read", "ctrl_scratch"]).unwrap();
    assert!(out.contains("0xDEADBEEF"), "{out}");
}

#[test]
fn csr_generated_in_sync() {
    use sha2_free::sha256_hex;
    let p = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../fpga/rev2/generated/csr.csv");
    let Ok(data) = std::fs::read(&p) else {
        eprintln!("SKIP: {} does not exist yet (Plan 01); run `make check-csr` once it does", p.display());
        return;
    };
    assert_eq!(CSR_MAP_SHA256, sha256_hex(&data), "csr_generated.rs is stale: run `make gen-csr`");
}

/// Minimal SHA-256 so the test needs no dependency.
mod sha2_free {
    pub fn sha256_hex(data: &[u8]) -> String {
        const K: [u32; 64] = [
            0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
            0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
            0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
            0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
        let mut h: [u32; 8] = [0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19];
        let mut m = data.to_vec();
        m.push(0x80);
        while m.len() % 64 != 56 { m.push(0); }
        m.extend_from_slice(&((data.len() as u64) * 8).to_be_bytes());
        for blk in m.chunks(64) {
            let mut w = [0u32; 64];
            for i in 0..16 { w[i] = u32::from_be_bytes(blk[4*i..4*i+4].try_into().unwrap()); }
            for i in 16..64 {
                let s0 = w[i-15].rotate_right(7) ^ w[i-15].rotate_right(18) ^ (w[i-15] >> 3);
                let s1 = w[i-2].rotate_right(17) ^ w[i-2].rotate_right(19) ^ (w[i-2] >> 10);
                w[i] = w[i-16].wrapping_add(s0).wrapping_add(w[i-7]).wrapping_add(s1);
            }
            let mut v = h;
            for i in 0..64 {
                let s1 = v[4].rotate_right(6) ^ v[4].rotate_right(11) ^ v[4].rotate_right(25);
                let ch = (v[4] & v[5]) ^ (!v[4] & v[6]);
                let t1 = v[7].wrapping_add(s1).wrapping_add(ch).wrapping_add(K[i]).wrapping_add(w[i]);
                let s0 = v[0].rotate_right(2) ^ v[0].rotate_right(13) ^ v[0].rotate_right(22);
                let maj = (v[0] & v[1]) ^ (v[0] & v[2]) ^ (v[1] & v[2]);
                let t2 = s0.wrapping_add(maj);
                v = [t1.wrapping_add(t2), v[0], v[1], v[2], v[3].wrapping_add(t1), v[4], v[5], v[6]];
            }
            for i in 0..8 { h[i] = h[i].wrapping_add(v[i]); }
        }
        h.iter().map(|x| format!("{x:08x}")).collect()
    }
    #[test]
    fn sha256_known_answer() {
        assert_eq!(sha256_hex(b"abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    }
}
