//! OpenSFP-USB Host Control Utility (`opensfp-ctl`)
//!
//! Usage:
//!   opensfp-ctl status [--mock] [--json]
//!   opensfp-ctl ddm    [--mock] [--json]
//!   opensfp-ctl mdio read  <mmd_hex> <reg_hex> [--mock]
//!   opensfp-ctl mdio write <mmd_hex> <reg_hex> <val_hex> [--mock]
//!   opensfp-ctl mode <10g|1g|loopback> [--mock]
//!   opensfp-ctl laser <on|off> [--mock]

mod sfp;
mod transport;

use sfp::parse_sfp_pages;
use transport::{find_linux_usb_device, BridgeTransport, MockBridge, OPENSFP_PID, OPENSFP_VID};

fn parse_hex_u16(s: &str) -> Result<u16, String> {
    let clean = s.trim_start_matches("0x").trim_start_matches("0X");
    u16::from_str_radix(clean, 16).map_err(|e| format!("Invalid hex '{s}': {e}"))
}

fn print_usage() {
    println!("opensfp-ctl v1.0.0 — OpenSFP-USB 20Gbps USB-C to 10GbE SFP+ Control Utility");
    println!("Usage:");
    println!("  opensfp-ctl status [--mock] [--json]");
    println!("  opensfp-ctl ddm    [--mock] [--json]");
    println!("  opensfp-ctl mdio read  <mmd_hex> <reg_hex> [--mock]");
    println!("  opensfp-ctl mdio write <mmd_hex> <reg_hex> <val_hex> [--mock]");
    println!("  opensfp-ctl mode <10g|1g|loopback> [--mock]");
    println!("  opensfp-ctl laser <on|off> [--mock]");
}

fn run_cli(args: &[String]) -> Result<String, String> {
    let use_mock = args.iter().any(|a| a == "--mock");
    let use_json = args.iter().any(|a| a == "--json");
    let pos: Vec<&str> = args
        .iter()
        .skip(1)
        .filter(|a| !a.starts_with("--"))
        .map(String::as_str)
        .collect();

    if pos.is_empty() || pos[0] == "help" {
        print_usage();
        return Ok(String::new());
    }

    let mut bridge: Box<dyn BridgeTransport> = if use_mock {
        Box::new(MockBridge::new())
    } else if let Some(dev_path) = find_linux_usb_device() {
        return Err(format!(
            "Found hardware at {}, run with root/udev permissions for USBFS control I/O",
            dev_path.display()
        ));
    } else {
        return Err(format!(
            "No OpenSFP-USB hardware detected (VID {:04x} PID {:04x}). Pass --mock for offline simulation.",
            OPENSFP_VID, OPENSFP_PID
        ));
    };

    match pos[0] {
        "status" => {
            let st = bridge.get_status()?;
            if use_json {
                Ok(format!(
                    "{{\"usb_speed\":\"{}\",\"fpga_magic\":\"0x{:08X}\",\"fw_version\":\"{}\",\"xaui_aligned\":{},\"sfp_present\":{},\"sfp_rx_los\":{},\"link_mode\":\"{}\",\"tx_frames\":{},\"rx_frames\":{},\"rx_crc_errors\":{}}}",
                    st.usb_speed, st.fpga_magic, st.fw_version, st.xaui_aligned,
                    st.sfp_present, st.sfp_rx_los, st.link_mode,
                    st.tx_frames, st.rx_frames, st.rx_crc_errors
                ))
            } else {
                Ok(format!(
                    "OpenSFP-USB Bridge Status\n\
                     -------------------------\n\
                     USB Link        : {}\n\
                     FPGA Magic / FW : 0x{:08X} (\"SFP1\") / v{}\n\
                     Optical Mode    : {}\n\
                     XAUI 4-Lane Lock: {}\n\
                     SFP+ Module     : {} (RX_LOS={}, TX_FAULT={}, TX_DIS={})\n\
                     TX Counters     : {} frames ({} bytes)\n\
                     RX Counters     : {} frames ({} bytes, {} CRC errors)",
                    st.usb_speed, st.fpga_magic, st.fw_version, st.link_mode,
                    if st.xaui_aligned { "ALIGNED" } else { "UNLOCKED" },
                    if st.sfp_present { "PRESENT" } else { "ABSENT" },
                    st.sfp_rx_los, st.sfp_tx_fault, st.sfp_tx_disable,
                    st.tx_frames, st.tx_bytes, st.rx_frames, st.rx_bytes, st.rx_crc_errors
                ))
            }
        }
        "ddm" => {
            let (a0, a2) = bridge.read_sfp_pages()?;
            let d = parse_sfp_pages(&a0, &a2);
            if use_json {
                Ok(format!(
                    "{{\"vendor\":\"{}\",\"part_number\":\"{}\",\"serial\":\"{}\",\"wavelength_nm\":{},\"compliance\":\"{}\",\"temp_c\":{:.2},\"vcc_v\":{:.3},\"tx_bias_ma\":{:.2},\"tx_power_dbm\":{:.2},\"rx_power_dbm\":{:.2},\"checksum_ok\":{}}}",
                    d.vendor_name, d.vendor_pn, d.vendor_sn, d.wavelength_nm,
                    d.compliance_10g, d.temp_c, d.vcc_v, d.tx_bias_ma,
                    d.tx_power_dbm, d.rx_power_dbm, d.cc_base_ok && d.cc_ext_ok
                ))
            } else {
                Ok(format!(
                    "SFP+ Transceiver & SFF-8472 DDM Telemetry\n\
                     -----------------------------------------\n\
                     Vendor / Part   : {} / {} (Rev {})\n\
                     Serial Number   : {}\n\
                     Standard / Conn : {} | {} | {} nm\n\
                     EEPROM Checksum : CC_BASE={} CC_EXT={} DDM={}\n\
                     Temperature     : {:.2} C\n\
                     Supply Voltage  : {:.3} V\n\
                     TX Laser Bias   : {:.2} mA\n\
                     TX Optical Pwr  : {:.2} dBm ({:.3} mW)\n\
                     RX Optical Pwr  : {:.2} dBm ({:.3} mW)\n\
                     Alarms / Warns  : 0x{:04X} / 0x{:04X}",
                    d.vendor_name, d.vendor_pn, d.vendor_rev, d.vendor_sn,
                    d.compliance_10g, d.connector, d.wavelength_nm,
                    d.cc_base_ok, d.cc_ext_ok, d.ddm_implemented,
                    d.temp_c, d.vcc_v, d.tx_bias_ma,
                    d.tx_power_dbm, d.tx_power_mw, d.rx_power_dbm, d.rx_power_mw,
                    d.alarm_flags, d.warn_flags
                ))
            }
        }
        "mdio" => {
            if pos.len() < 4 {
                return Err("Usage: opensfp-ctl mdio <read|write> <mmd_hex> <reg_hex> [val_hex]".into());
            }
            let mmd = parse_hex_u16(pos[2])? as u8;
            let reg = parse_hex_u16(pos[3])?;
            match pos[1] {
                "read" => {
                    let val = bridge.mdio_read(mmd, reg)?;
                    Ok(format!("TLK10232 MDIO C45 READ  MMD 0x{:02X} REG 0x{:04X} => 0x{:04X}", mmd, reg, val))
                }
                "write" => {
                    if pos.len() < 5 {
                        return Err("Missing value for mdio write".into());
                    }
                    let val = parse_hex_u16(pos[4])?;
                    bridge.mdio_write(mmd, reg, val)?;
                    Ok(format!("TLK10232 MDIO C45 WRITE MMD 0x{:02X} REG 0x{:04X} <= 0x{:04X} OK", mmd, reg, val))
                }
                _ => Err("Unknown mdio action (expected read or write)".into()),
            }
        }
        "mode" => {
            if pos.len() < 2 {
                return Err("Usage: opensfp-ctl mode <10g|1g|loopback>".into());
            }
            bridge.set_mode(pos[1])?;
            Ok(format!("Optical PHY link mode set to '{}'", pos[1]))
        }
        "laser" => {
            if pos.len() < 2 {
                return Err("Usage: opensfp-ctl laser <on|off>".into());
            }
            let on = match pos[1] {
                "on" => true,
                "off" => false,
                _ => return Err("Expected 'on' or 'off'".into()),
            };
            bridge.set_laser(on)?;
            Ok(format!("SFP+ TX laser {}", if on { "ENABLED" } else { "DISABLED" }))
        }
        other => Err(format!("Unknown command '{other}'")),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    match run_cli(&args) {
        Ok(out) => {
            if !out.is_empty() {
                println!("{out}");
            }
        }
        Err(e) => {
            eprintln!("error: {e}");
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_sfp_ddm_parse_and_checksums() {
        let (a0, a2) = sfp::sample_10g_sr_pages();
        let d = parse_sfp_pages(&a0, &a2);
        assert_eq!(d.vendor_name, "FINISAR CORP.");
        assert_eq!(d.vendor_pn, "FTLX8574D3BCL");
        assert_eq!(d.wavelength_nm, 850);
        assert!(d.cc_base_ok && d.cc_ext_ok && d.ddm_implemented);
        assert!((d.temp_c - 41.25).abs() < 0.01);
        assert!((d.vcc_v - 3.310).abs() < 0.001);
        assert!((d.tx_power_dbm - (-2.50)).abs() < 0.02);
        assert!((d.rx_power_dbm - (-5.00)).abs() < 0.02);
    }

    #[test]
    fn test_cli_status_and_ddm_json() {
        let out = run_cli(&["opensfp-ctl".into(), "status".into(), "--mock".into(), "--json".into()]).unwrap();
        assert!(out.contains("\"fpga_magic\":\"0x53465031\""));
        assert!(out.contains("\"xaui_aligned\":true"));

        let ddm = run_cli(&["opensfp-ctl".into(), "ddm".into(), "--mock".into(), "--json".into()]).unwrap();
        assert!(ddm.contains("\"vendor\":\"FINISAR CORP.\""));
        assert!(ddm.contains("\"checksum_ok\":true"));
    }

    #[test]
    fn test_mdio_mode_and_laser() {
        let mut m = MockBridge::new();
        assert_eq!(m.mdio_read(0x1E, 0x0001).unwrap(), 0x0B00);
        m.set_mode("1g").unwrap();
        assert_eq!(m.mdio_read(0x1E, 0x0001).unwrap(), 0x0300);
        m.set_mode("loopback").unwrap();
        assert_eq!(m.mdio_read(0x1E, 0x0001).unwrap(), 0x0B01);
        m.set_laser(false).unwrap();
        assert!(m.get_status().unwrap().sfp_tx_disable);
    }
}
