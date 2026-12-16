//! CLI command implementations. `run_with` takes any `Link`, so tests drive `MockMgmt` directly.

use crate::client::{Client, CtlError};
use crate::csr_generated::{CSR_CTRL_ID, CSR_TABLE};
use crate::device::{select_device, Link};
use crate::mock::MockMgmt;
use crate::proto::*;
use crate::sfp::{parse_sfp_pages, SfpTelemetry};
use crate::update;


// ---- tiny JSON writer (no serde dependency) ----
pub enum J {
    N(i64),
    F(f64),
    S(String),
    B(bool),
    O(Vec<(String, J)>),
}
impl J {
    pub fn render(&self) -> String {
        match self {
            J::N(n) => n.to_string(),
            J::F(f) => if f.is_finite() { format!("{f}") } else { "null".into() },
            J::B(b) => b.to_string(),
            J::S(s) => {
                let mut o = String::from("\"");
                for c in s.chars() {
                    match c {
                        '"' => o.push_str("\\\""),
                        '\\' => o.push_str("\\\\"),
                        c if (c as u32) < 0x20 => o.push_str(&format!("\\u{:04x}", c as u32)),
                        c => o.push(c),
                    }
                }
                o.push('"');
                o
            }
            J::O(v) => format!(
                "{{{}}}",
                v.iter().map(|(k, v)| format!("{}:{}", J::S(k.clone()).render(), v.render())).collect::<Vec<_>>().join(",")
            ),
        }
    }
}
fn s(x: &str) -> J { J::S(x.to_string()) }

pub fn power_level_mw(level: u8) -> u32 {
    // matches firmware sfp_ddm.c level_mw[]: level 4 (SFF-8472 high-power declaration) is budgeted at 3.5 W
    match level { 0 | 1 => 1000, 2 => 1500, 3 => 2000, _ => 3500 }
}

/// Static budget used only when the firmware cannot report its live one (no POWER_STATUS).
const FALLBACK_SFP_BUDGET_MW: u32 = 1500;

fn denial_text(st: &SfpStatus, pw: Option<&PowerStatus>) -> Option<String> {
    if st.flags & SFP_F_POWER_DENIED == 0 {
        return None;
    }
    let need = if st.flags & SFP_F_INFO != 0 { power_level_mw(st.power_level) } else { 1000 };
    let budget = pw.map_or(FALLBACK_SFP_BUDGET_MW, |p| p.sfp_budget_mw as u32);
    Some(format!(
        "refused: module needs {:.1} W, board budget {:.1} W",
        need as f64 / 1000.0,
        budget as f64 / 1000.0
    ))
}

/// `power`: USB-C advert, budgets, SFP deny reason and SFP state (POWER_STATUS + SFP_STATUS).
fn power_cmd(c: &mut Client, json: bool) -> Result<String, CtlError> {
    let p = c.power_status()?;
    let sf = c.sfp_status()?;
    if json {
        return Ok(J::O(vec![
            ("advert".to_string(), s(p.advert_name())),
            ("orient".into(), s(p.orient_name())),
            ("cc1_mv".into(), J::N(p.cc1_mv as i64)),
            ("cc2_mv".into(), J::N(p.cc2_mv as i64)),
            ("usb_u0".into(), J::B(p.usb_u0 != 0)),
            ("host_budget_mw".into(), J::N(p.host_budget_mw as i64)),
            ("sfp_budget_mw".into(), J::N(p.sfp_budget_mw as i64)),
            ("module_max_mw".into(), J::N(p.module_max_mw as i64)),
            ("sfp_deny".into(), s(p.deny_name())),
            ("sfp_state".into(), s(sf.state_name())),
        ]).render());
    }
    let mut out = format!(
        "usb-c advert {} (CC1 {} mV, CC2 {} mV, {})\nsuperspeed link (U0) {}\nhost budget {} mW, sfp budget {} mW\nsfp state {}\nsfp deny reason {}",
        p.advert_name(), p.cc1_mv, p.cc2_mv, p.orient_name(),
        if p.usb_u0 != 0 { "up" } else { "down" },
        p.host_budget_mw, p.sfp_budget_mw, sf.state_name(), p.deny_name()
    );
    if p.module_max_mw != 0 {
        out += &format!("\nmodule declares {} mW", p.module_max_mw);
    }
    if let Some(d) = denial_text(&sf, Some(&p)) {
        out += &format!("\n{d}");
    }
    Ok(out)
}

pub fn parse_num(t: &str) -> Result<u32, String> {
    let r = if let Some(h) = t.strip_prefix("0x").or_else(|| t.strip_prefix("0X")) {
        u32::from_str_radix(h, 16)
    } else {
        t.parse()
    };
    r.map_err(|e| format!("bad number '{t}': {e}"))
}

fn resolve_reg(t: &str) -> Result<u32, String> {
    if let Some((_, a, _)) = CSR_TABLE.iter().find(|(n, _, _)| n.eq_ignore_ascii_case(t)) {
        return Ok(*a);
    }
    parse_num(t).map_err(|e| format!("{e} (not a known CSR name either)"))
}

fn update_image_line(c: &mut Client) -> (String, J) {
    match c.image_info() {
        Ok(i) if i.magic != IMAGE_MAGIC => ("none".into(), s("none")),
        Ok(i) if i.valid => (format!("valid (version {}, {} bytes)", i.image_version, i.image_len), s("valid")),
        Ok(_) => ("invalid (interrupted)".into(), s("invalid")),
        Err(_) => ("unknown (firmware lacks IMAGE_INFO)".into(), s("unknown")),
    }
}

fn status(c: &mut Client, json: bool) -> Result<String, CtlError> {
    let f = c.fpga_status()?;
    let sf = c.sfp_status()?;
    let pw = c.power_status().ok();
    let (img_txt, img_j) = update_image_line(c);
    let mut regs: Vec<(String, J)> = vec![];
    let mut ctrl_id = None;
    if f.state == 3 {
        // only a running FPGA has a live register bus; never touch it otherwise
        if let Ok(v) = c.reg_read(CSR_CTRL_ID, 1) {
            ctrl_id = Some(v[0]);
        }
        for n in ["usb_status", "eth_status"] {
            if let Some((_, a, _)) = CSR_TABLE.iter().find(|(x, _, _)| *x == n) {
                if let Ok(v) = c.reg_read(*a, 1) {
                    regs.push((n.to_string(), J::N(v[0] as i64)));
                }
            }
        }
    }
    if json {
        let mut o = vec![
            ("proto".to_string(), J::N(c.info.proto_version as i64)),
            ("fw_version".into(), J::S(format!("{}.{}", c.info.fw_version >> 8, c.info.fw_version & 0xFF))),
            ("fpga".into(), s(f.state_name())),
            ("sfp".into(), s(sf.state_name())),
            ("update_image".into(), img_j),
        ];
        if let Some(d) = denial_text(&sf, pw.as_ref()) {
            o.push(("sfp_denied".into(), J::S(d)));
        }
        if let Some(id) = ctrl_id {
            o.push(("ctrl_id".into(), J::S(format!("0x{id:08X}"))));
        }
        o.extend(regs);
        return Ok(J::O(o).render());
    }
    let mut out = format!(
        "proto {}\nfirmware {}.{} ({})\nfpga {}\nsfp {}\n",
        c.info.proto_version, c.info.fw_version >> 8, c.info.fw_version & 0xFF, c.info.build,
        f.state_name(), sf.state_name()
    );
    if let Some(d) = denial_text(&sf, pw.as_ref()) {
        out += &format!("sfp {d}\n");
    }
    match ctrl_id {
        Some(id) => out += &format!("ctrl_id 0x{id:08X}\n"),
        None if f.state != 3 => out += "ctrl_id unavailable (fpga not running)\n",
        None => out += "ctrl_id unreadable\n",
    }
    for (n, v) in &regs {
        if let J::N(x) = v {
            out += &format!("{n} 0x{x:08X}\n");
        }
    }
    out += &format!("update image: {img_txt}");
    Ok(out)
}

fn read_pages(c: &mut Client) -> Result<([u8; 128], [u8; 128]), CtlError> {
    let a0 = c.sfp_read(0x50, 0, 128)?;
    let a2 = c.sfp_read(0x51, 0, 128)?;
    let to = |v: Vec<u8>| -> Result<[u8; 128], CtlError> {
        v.try_into().map_err(|_| CtlError::Other("short SFP page".into()))
    };
    Ok((to(a0)?, to(a2)?))
}

fn ddm_json(t: &SfpTelemetry) -> J {
    J::O(vec![
        ("vendor".into(), J::S(t.vendor_name.clone())),
        ("part".into(), J::S(t.vendor_pn.clone())),
        ("serial".into(), J::S(t.vendor_sn.clone())),
        ("temp_c".into(), J::F(t.temp_c)),
        ("vcc_v".into(), J::F(t.vcc_v)),
        ("tx_bias_ma".into(), J::F(t.tx_bias_ma)),
        ("tx_power_dbm".into(), J::F(t.tx_power_dbm)),
        ("rx_power_dbm".into(), J::F(t.rx_power_dbm)),
        ("checksums_ok".into(), J::B(t.cc_base_ok && t.cc_ext_ok)),
    ])
}

fn sfp_cmd(c: &mut Client, a: &[&str], json: bool) -> Result<String, CtlError> {
    let sub = a.first().copied().unwrap_or("info");
    match sub {
        "info" => {
            let st = c.sfp_status()?;
            let pw = c.power_status().ok();
            let den = denial_text(&st, pw.as_ref());
            if json {
                let mut o = vec![
                    ("state".to_string(), s(st.state_name())),
                    ("vendor".into(), J::S(st.vendor.clone())),
                    ("part".into(), J::S(st.part.clone())),
                    ("serial".into(), J::S(st.serial.clone())),
                    ("rev".into(), J::S(st.rev.clone())),
                    ("wavelength_nm".into(), J::N(st.wavelength_nm as i64)),
                    ("power_level_mw".into(), J::N(power_level_mw(st.power_level) as i64)),
                    ("tx_disabled".into(), J::B(st.flags & SFP_F_TX_DISABLED != 0)),
                    ("rx_los".into(), J::B(st.flags & SFP_F_RX_LOS != 0)),
                    ("tx_fault".into(), J::B(st.flags & SFP_F_TX_FAULT != 0)),
                ];
                if let Some(d) = den { o.push(("denied".into(), J::S(d))); }
                return Ok(J::O(o).render());
            }
            let mut out = format!(
                "state {}\nmodule {} {} rev {} sn {}\nwavelength {} nm, nominal {} MBd\npower {:.1} W\ntx {}, rx_los {}, tx_fault {}",
                st.state_name(), st.vendor, st.part, st.rev, st.serial, st.wavelength_nm, st.br_nominal_mbd,
                power_level_mw(st.power_level) as f64 / 1000.0,
                if st.flags & SFP_F_TX_DISABLED != 0 { "disabled" } else { "enabled" },
                st.flags & SFP_F_RX_LOS != 0, st.flags & SFP_F_TX_FAULT != 0
            );
            if let Some(d) = den { out += &format!("\n{d}"); }
            Ok(out)
        }
        "ddm" => {
            let (a0, a2) = read_pages(c)?;
            let t = parse_sfp_pages(&a0, &a2);
            if json { return Ok(ddm_json(&t).render()); }
            Ok(format!(
                "temperature {:.2} C\nvcc {:.3} V\ntx bias {:.2} mA\ntx power {:.2} dBm\nrx power {:.2} dBm\neeprom checksums {}",
                t.temp_c, t.vcc_v, t.tx_bias_ma, t.tx_power_dbm, t.rx_power_dbm,
                if t.cc_base_ok && t.cc_ext_ok { "ok" } else { "BAD" }
            ))
        }
        "tx" => {
            let on = match a.get(1).copied() {
                Some("on") => true,
                Some("off") => false,
                _ => return Err(CtlError::Other("usage: sfp tx <on|off>".into())),
            };
            // u8 tx_disable, u8 rate_policy (0xFF keep), u16 budget_mw (0 keep)
            c.call(Cmd::SfpCtrl, &[(!on) as u8, 0xFF, 0, 0])?;
            Ok(format!("sfp tx {}", if on { "on" } else { "off" }))
        }
        o => Err(CtlError::Other(format!("unknown sfp subcommand '{o}'"))),
    }
}

fn fpga_cmd(c: &mut Client, a: &[&str], json: bool) -> Result<String, CtlError> {
    match a.first().copied().unwrap_or("status") {
        "status" => {
            let f = c.fpga_status()?;
            if json {
                return Ok(J::O(vec![
                    ("state".into(), s(f.state_name())),
                    ("done".into(), J::B(f.done != 0)),
                    ("ready".into(), J::B(f.ready != 0)),
                    ("flash_owned".into(), J::B(f.flash_owned != 0)),
                    ("configs_ok".into(), J::N(f.configs_ok as i64)),
                    ("config_failures".into(), J::N(f.config_failures as i64)),
                    ("power_faults".into(), J::N(f.power_faults as i64)),
                ]).render());
            }
            Ok(format!(
                "fpga {}\ndone {} ready {} flash_owned {}\nconfigs ok {} failed {}, power faults {}",
                f.state_name(), f.done, f.ready, f.flash_owned, f.configs_ok, f.config_failures, f.power_faults
            ))
        }
        "reconfig" => { c.call(Cmd::FpgaReconfig, &[])?; Ok("fpga reconfiguration started".into()) }
        "power" => {
            let on = match a.get(1).copied() {
                Some("on") => 1u8,
                Some("off") => 0,
                _ => return Err(CtlError::Other("usage: fpga power <on|off>".into())),
            };
            c.call(Cmd::FpgaPower, &[on])?;
            Ok(format!("fpga power {}", if on == 1 { "on" } else { "off" }))
        }
        o => Err(CtlError::Other(format!("unknown fpga subcommand '{o}'"))),
    }
}

fn stats(c: &mut Client, json: bool) -> Result<String, CtlError> {
    let f = c.fpga_status()?;
    if f.state != 3 {
        return Err(CtlError::Other(format!("fpga {}: counters unavailable", f.state_name())));
    }
    let mut vals: Vec<(String, u32)> = vec![];
    for (n, a, w) in CSR_TABLE {
        let counter = (n.starts_with("usb_") || n.starts_with("eth_"))
            && !n.starts_with("usb_serial") && *n != "usb_ctrl";
        if counter && *w >= 1 {
            vals.push((n.to_string(), c.reg_read(*a, 1)?[0]));
        }
    }
    if json {
        return Ok(J::O(vals.into_iter().map(|(n, v)| (n, J::N(v as i64))).collect()).render());
    }
    Ok(vals.iter().map(|(n, v)| format!("{n} 0x{v:08X} ({v})")).collect::<Vec<_>>().join("\n"))
}

fn reg_cmd(c: &mut Client, a: &[&str]) -> Result<String, CtlError> {
    let o = CtlError::Other;
    match a.first().copied() {
        Some("read") => {
            let addr = resolve_reg(a.get(1).ok_or_else(|| o("usage: reg read <name|addr> [n]".into()))?).map_err(o)?;
            let n = a.get(2).map(|t| parse_num(t)).transpose().map_err(CtlError::Other)?.unwrap_or(1);
            if !(1..=32).contains(&n) { return Err(CtlError::Other("n must be 1..32".into())); }
            let v = c.reg_read(addr, n as u8)?;
            Ok(v.iter().enumerate().map(|(i, w)| format!("0x{:08X}: 0x{w:08X}", addr + 4 * i as u32)).collect::<Vec<_>>().join("\n"))
        }
        Some("write") => {
            if a.len() != 3 { return Err(CtlError::Other("usage: reg write <name|addr> <val>".into())); }
            let addr = resolve_reg(a[1]).map_err(CtlError::Other)?;
            let val = parse_num(a[2]).map_err(CtlError::Other)?;
            c.reg_write(addr, &[val])?;
            Ok(format!("0x{addr:08X} <- 0x{val:08X}"))
        }
        _ => Err(CtlError::Other("usage: reg read|write ...".into())),
    }
}

fn flash_cmd(link: &mut dyn Link, a: &[&str], golden: bool) -> Result<String, CtlError> {
    match a.first().copied() {
        Some("write") => {
            let path = a.get(1).ok_or_else(|| CtlError::Other("usage: flash write <file.fs|file.bin> [--golden]".into()))?;
            let raw = std::fs::read(path).map_err(|e| CtlError::Other(format!("{path}: {e}")))?;
            let image = if path.ends_with(".fs") {
                crate::gowin_fs::fs_to_bin(&String::from_utf8_lossy(&raw)).map_err(|e| CtlError::Other(e.to_string()))?
            } else {
                raw
            };
            let ver = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as u32).unwrap_or(1);
            let mut last = 0u32;
            update::update(link, &image, golden, ver, &mut |done, total| {
                let pct = done * 100 / total;
                if pct != last && pct % 10 == 0 { eprintln!("flash {pct}%"); last = pct; }
            }, &mut |msg| eprintln!("{msg}"))
            .map_err(|e| match e { update::UpdateError::Ctl(c) => c, o => CtlError::Other(o.to_string()) })?;
            Ok(format!("flash write ok ({} bytes), fpga reconfiguring", image.len()))
        }
        Some("verify") => {
            let i = update::verify(link)?;
            if i.magic != IMAGE_MAGIC { return Err(CtlError::Other("update image: none".into())); }
            if !i.valid { return Err(CtlError::Other("update image: invalid (interrupted)".into())); }
            Ok(format!("update image: valid (version {}, {} bytes, crc {:08x})", i.image_version, i.image_len, i.image_crc32))
        }
        _ => Err(CtlError::Other("usage: flash write <file> [--golden] | flash verify".into())),
    }
}

pub const USAGE: &str = "opensfp-ctl 2.0 - OpenSFP-USB rev2 host CLI
usage: opensfp-ctl [--serial S] [--mock] [--link tcp:host:port] [--json] <command>
  status
  sfp [info|ddm|tx on|tx off]
  power                      USB-C advert, budgets, SFP deny reason and state
  fpga [status|reconfig|power on|power off]
  stats
  reg read <name|addr> [n]
  reg write <name|addr> <val>
  flash write <file.fs|file.bin> [--golden]
  flash verify";

pub fn run_with(link: &mut dyn Link, pos: &[&str], json: bool, golden: bool) -> Result<String, CtlError> {
    let rest: Vec<&str> = pos.iter().skip(1).copied().collect();
    if pos.first().copied() == Some("flash") {
        return flash_cmd(link, &rest, golden);
    }
    let mut c = Client::connect(link)?;
    match pos.first().copied() {
        Some("status") => status(&mut c, json),
        Some("sfp") => sfp_cmd(&mut c, &rest, json),
        Some("power") => power_cmd(&mut c, json),
        Some("fpga") => fpga_cmd(&mut c, &rest, json),
        Some("stats") => stats(&mut c, json),
        Some("reg") => reg_cmd(&mut c, &rest),
        Some(o) => Err(CtlError::Other(format!("unknown command '{o}'\n{USAGE}"))),
        None => Ok(USAGE.into()),
    }
}

pub fn run(args: &[String]) -> Result<String, CtlError> {
    let mut json = false;
    let mut mock = false;
    let mut golden = false;
    let mut serial: Option<String> = None;
    let mut tcp: Option<String> = None;
    let mut pos: Vec<&str> = vec![];
    let mut it = args.iter();
    while let Some(a) = it.next() {
        match a.as_str() {
            "--json" => json = true,
            "--mock" => mock = true,
            "--golden" => golden = true,
            "--serial" => serial = Some(it.next().ok_or_else(|| CtlError::Other("--serial needs a value".into()))?.clone()),
            "--link" => {
                let v = it.next().ok_or_else(|| CtlError::Other("--link needs tcp:host:port".into()))?;
                tcp = Some(v.strip_prefix("tcp:").ok_or_else(|| CtlError::Other("only tcp:host:port links are supported".into()))?.to_string());
            }
            "-h" | "--help" | "help" => return Ok(USAGE.into()),
            x => pos.push(x),
        }
    }
    if pos.is_empty() {
        return Ok(USAGE.into());
    }
    if mock {
        let mut m = MockMgmt::new();
        return run_with(&mut m, &pos, json, golden);
    }
    if let Some(a) = tcp {
        let mut l = crate::device::TcpLink::connect(&a)?;
        return run_with(&mut l, &pos, json, golden);
    }
    let mut l = select_device(serial.as_deref())?;
    run_with(&mut l, &pos, json, golden)
}
