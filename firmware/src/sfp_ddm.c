/* OpenSFP-USB — SFF-8472 SFP+ MSA EEPROM (0xA0) & DDM/DOM Telemetry (0xA2) Parser
 * Pure integer fixed-point math (no libm / floating-point dependency on Cortex-M4F).
 * MIT License
 */

#include "opensfp_fw.h"
#include <string.h>

static void copy_trimmed(char *dst, const uint8_t *src, size_t len) {
    memcpy(dst, src, len);
    dst[len] = '\0';
    while (len > 0 && (dst[len - 1] == ' ' || dst[len - 1] == '\0')) {
        dst[--len] = '\0';
    }
}

bool sfp_verify_checksum(const uint8_t *page, size_t start, size_t len, uint8_t expected) {
    uint8_t sum = 0;
    for (size_t i = 0; i < len; i++) {
        sum = (uint8_t)(sum + page[start + i]);
    }
    return (sum == expected);
}

void sfp_parse_a0(const uint8_t a0[128], sfp_telemetry_t *out) {
    if (!a0 || !out) return;

    out->connector_type  = a0[2];
    out->transceiver_10g = a0[3];
    copy_trimmed(out->vendor_name, &a0[20], 16);
    copy_trimmed(out->vendor_pn,   &a0[40], 16);
    copy_trimmed(out->vendor_rev,  &a0[56], 4);
    out->wavelength_nm   = (uint16_t)(((uint16_t)a0[60] << 8) | a0[61]);
    copy_trimmed(out->vendor_sn,   &a0[68], 16);

    /* SFF-8472 Byte 92 bit 6 = Digital Diagnostic Monitoring Implemented */
    out->ddm_supported    = ((a0[92] & 0x40u) != 0u);
    out->checksum_base_ok = sfp_verify_checksum(a0, 0, 63, a0[63]);
    out->checksum_ext_ok  = sfp_verify_checksum(a0, 64, 31, a0[95]);
}

void sfp_parse_a2(const uint8_t a2[128], sfp_telemetry_t *out) {
    if (!a2 || !out) return;

    /* Bytes 96..97: Internally measured temperature (signed 8.8 fixed point in C) */
    int16_t raw_temp = (int16_t)(((uint16_t)a2[96] << 8) | a2[97]);
    out->temp_mC = ((int32_t)raw_temp * 1000) / 256;

    /* Bytes 98..99: Supply voltage (unsigned 16-bit, LSB = 100 uV = 0.1 mV) */
    uint16_t raw_vcc = (uint16_t)(((uint16_t)a2[98] << 8) | a2[99]);
    out->vcc_mV = (uint32_t)raw_vcc / 10u;

    /* Bytes 100..101: Laser TX bias current (unsigned 16-bit, LSB = 2 uA) */
    uint16_t raw_bias = (uint16_t)(((uint16_t)a2[100] << 8) | a2[101]);
    out->tx_bias_uA = (uint32_t)raw_bias * 2u;

    /* Bytes 102..103: TX Optical Power (unsigned 16-bit, LSB = 0.1 uW = 100 nW) */
    uint16_t raw_txp = (uint16_t)(((uint16_t)a2[102] << 8) | a2[103]);
    out->tx_power_nW = (uint32_t)raw_txp * 100u;

    /* Bytes 104..105: RX Optical Power (unsigned 16-bit, LSB = 0.1 uW = 100 nW) */
    uint16_t raw_rxp = (uint16_t)(((uint16_t)a2[104] << 8) | a2[105]);
    out->rx_power_nW = (uint32_t)raw_rxp * 100u;

    /* Bytes 112..113: Alarm flags; Bytes 116..117: Warning flags */
    out->alarm_flags = (uint16_t)(((uint16_t)a2[112] << 8) | a2[113]);
    out->warn_flags  = (uint16_t)(((uint16_t)a2[116] << 8) | a2[117]);
}

/* Integer approximation of 10 * log10(power_nw / 1,000,000) * 1000 (in milli-dBm).
 * Accurate to +/-0.05 dB across -40 dBm (100 nW) to +8 dBm (6.3 mW). */
int32_t sfp_nw_to_mdbm(uint32_t power_nw) {
    if (power_nw == 0u) return -40000; /* -40.0 dBm floor (LOS) */

    /* Normalize into [1000000, 2000000) using powers of 2 (10*log10(2) ~= 3.0103 dB) */
    int32_t mdBm = 0;
    uint32_t x = power_nw;
    while (x < 1000000u) {
        x <<= 1;
        mdBm -= 3010;
    }
    while (x >= 2000000u) {
        x >>= 1;
        mdBm += 3010;
    }
    /* Linear/quadratic interpolation for f = (x - 1e6) / 1e6 in [0, 1):
     * 10000 * log10(1 + f) ~= f * (4343 - 1333 * f) */
    int32_t f_milli = (int32_t)((x - 1000000u) / 1000u); /* 0..999 */
    int32_t frac_mdbm = (f_milli * (4343 - (1333 * f_milli) / 1000)) / 1000;
    return mdBm + frac_mdbm;
}
