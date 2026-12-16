//! SFF-8472 SFP+ MSA EEPROM (0xA0) & Real-Time Optical DDM/DOM (0xA2) Decoder.

#[derive(Debug, Clone, PartialEq)]
pub struct SfpTelemetry {
    pub vendor_name: String,
    pub vendor_pn: String,
    pub vendor_sn: String,
    pub vendor_rev: String,
    pub wavelength_nm: u16,
    pub compliance_10g: &'static str,
    pub connector: &'static str,
    pub ddm_implemented: bool,
    pub cc_base_ok: bool,
    pub cc_ext_ok: bool,
    pub temp_c: f64,
    pub vcc_v: f64,
    pub tx_bias_ma: f64,
    pub tx_power_mw: f64,
    pub tx_power_dbm: f64,
    pub rx_power_mw: f64,
    pub rx_power_dbm: f64,
    pub alarm_flags: u16,
    pub warn_flags: u16,
}

pub fn verify_checksum(data: &[u8], expected: u8) -> bool {
    let sum = data.iter().fold(0u8, |acc, &b| acc.wrapping_add(b));
    sum == expected
}

pub fn mw_to_dbm(mw: f64) -> f64 {
    if mw <= 1e-4 {
        -40.0
    } else {
        10.0 * mw.log10()
    }
}

pub fn decode_compliance_10g(code: u8) -> &'static str {
    if code & 0x80 != 0 { "10GBASE-ER (40km SMF)" }
    else if code & 0x40 != 0 { "10GBASE-LRM (MMF)" }
    else if code & 0x20 != 0 { "10GBASE-LR (10km SMF)" }
    else if code & 0x10 != 0 { "10GBASE-SR (300m MMF)" }
    else if code & 0x08 != 0 { "10G Passive/Active DAC" }
    else { "1000BASE-X / Generic SFP" }
}

pub fn decode_connector(code: u8) -> &'static str {
    match code {
        0x01 => "SC",
        0x07 => "LC",
        0x0B => "Optical Pigtail",
        0x21 => "Copper Pigtail (DAC)",
        _ => "Other",
    }
}

fn trimmed_ascii(slice: &[u8]) -> String {
    String::from_utf8_lossy(slice)
        .trim_end_matches(|c: char| c == ' ' || c == '\0')
        .to_string()
}

pub fn parse_sfp_pages(a0: &[u8; 128], a2: &[u8; 128]) -> SfpTelemetry {
    let raw_temp = i16::from_be_bytes([a2[96], a2[97]]);
    let raw_vcc  = u16::from_be_bytes([a2[98], a2[99]]);
    let raw_bias = u16::from_be_bytes([a2[100], a2[101]]);
    let raw_txp  = u16::from_be_bytes([a2[102], a2[103]]);
    let raw_rxp  = u16::from_be_bytes([a2[104], a2[105]]);

    let tx_mw = f64::from(raw_txp) * 0.0001; // 0.1 uW LSB
    let rx_mw = f64::from(raw_rxp) * 0.0001;

    SfpTelemetry {
        vendor_name: trimmed_ascii(&a0[20..36]),
        vendor_pn: trimmed_ascii(&a0[40..56]),
        vendor_sn: trimmed_ascii(&a0[68..84]),
        vendor_rev: trimmed_ascii(&a0[56..60]),
        wavelength_nm: u16::from_be_bytes([a0[60], a0[61]]),
        compliance_10g: decode_compliance_10g(a0[3]),
        connector: decode_connector(a0[2]),
        ddm_implemented: (a0[92] & 0x40) != 0,
        cc_base_ok: verify_checksum(&a0[0..63], a0[63]),
        cc_ext_ok: verify_checksum(&a0[64..95], a0[95]),
        temp_c: f64::from(raw_temp) / 256.0,
        vcc_v: f64::from(raw_vcc) * 0.0001,
        tx_bias_ma: f64::from(raw_bias) * 0.002,
        tx_power_mw: tx_mw,
        tx_power_dbm: mw_to_dbm(tx_mw),
        rx_power_mw: rx_mw,
        rx_power_dbm: mw_to_dbm(rx_mw),
        alarm_flags: u16::from_be_bytes([a2[112], a2[113]]),
        warn_flags: u16::from_be_bytes([a2[116], a2[117]]),
    }
}

/// Generates a realistic Finisar 10GBASE-SR 850nm EEPROM & DDM fixture for `--mock` and tests.
pub fn sample_10g_sr_pages() -> ([u8; 128], [u8; 128]) {
    let mut a0 = [0u8; 128];
    let mut a2 = [0u8; 128];

    a0[0] = 0x03; // SFP/SFP+
    a0[2] = 0x07; // LC
    a0[3] = 0x10; // 10GBASE-SR
    a0[20..36].copy_from_slice(b"FINISAR CORP.   ");
    a0[40..56].copy_from_slice(b"FTLX8574D3BCL   ");
    a0[56..60].copy_from_slice(b"A   ");
    a0[60..62].copy_from_slice(&850u16.to_be_bytes());
    a0[63] = a0[0..63].iter().fold(0u8, |acc, &b| acc.wrapping_add(b));

    a0[68..84].copy_from_slice(b"OSFP20261216001 ");
    a0[92] = 0x68; // DDM implemented, internal cal
    a0[95] = a0[64..95].iter().fold(0u8, |acc, &b| acc.wrapping_add(b));

    // Temp = 41.25 C (0x2940), Vcc = 3.310 V (33100), Bias = 6.20 mA (3100),
    // TX = 0.562 mW (-2.50 dBm -> 5623), RX = 0.316 mW (-5.00 dBm -> 3162)
    a2[96..98].copy_from_slice(&(0x2940i16).to_be_bytes());
    a2[98..100].copy_from_slice(&33100u16.to_be_bytes());
    a2[100..102].copy_from_slice(&3100u16.to_be_bytes());
    a2[102..104].copy_from_slice(&5623u16.to_be_bytes());
    a2[104..106].copy_from_slice(&3162u16.to_be_bytes());
    (a0, a2)
}
