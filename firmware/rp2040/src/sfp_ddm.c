/* OpenSFP-USB rev2 — SFF-8472 decoding. Ported from firmware/src/sfp_ddm.c (rev1, MIT).
 * Integer fixed point everywhere except the external-calibration Rx power polynomial, whose
 * coefficients SFF-8472 defines as IEEE-754 singles (soft-float on the Cortex-M0+, rarely used).
 * MIT License
 */
#include "sfp_ddm.h"
#include <string.h>

static void copy_trimmed(char *dst, const uint8_t *src, size_t len) {
    for (size_t i = 0; i < len; i++) {
        uint8_t c = src[i];
        dst[i] = (c == 0 || (c >= 0x20 && c < 0x7F)) ? (char)c : '?';   /* console-safe */
    }
    dst[len] = '\0';
    while (len > 0 && (dst[len - 1] == ' ' || dst[len - 1] == '\0')) dst[--len] = '\0';
}

static uint16_t be16(const uint8_t *p) { return (uint16_t)(((uint16_t)p[0] << 8) | p[1]); }

static float befloat(const uint8_t *p) {
    uint32_t u = ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
    float f;
    memcpy(&f, &u, sizeof(f));
    return (f == f) ? f : 0.0f;   /* NaN -> 0 */
}

bool sfp_verify_checksum(const uint8_t *page, size_t start, size_t len, uint8_t expected) {
    uint8_t sum = 0;
    for (size_t i = 0; i < len; i++) sum = (uint8_t)(sum + page[start + i]);
    return sum == expected;
}

void sfp_decode_a0(const uint8_t a0[128], sfp_info_t *out) {
    if (!a0 || !out) return;
    memset(out, 0, sizeof(*out));
    out->identifier     = a0[0];
    out->ext_identifier = a0[1];
    out->connector_type = a0[2];
    memcpy(out->transceiver, &a0[3], 8);
    out->encoding       = a0[11];
    out->br_nominal_mbd = (a0[12] == 0xFFu) ? (uint16_t)(a0[66] * 250u) : (uint16_t)(a0[12] * 100u);
    out->rate_identifier = a0[13];
    out->length_smf_m   = a0[14] ? (uint16_t)(a0[14] * 1000u) : (uint16_t)(a0[15] * 100u);
    out->length_om3_m   = (uint16_t)(a0[19] * 10u);
    copy_trimmed(out->vendor_name, &a0[20], 16);
    memcpy(out->vendor_oui, &a0[37], 3);
    copy_trimmed(out->vendor_pn, &a0[40], 16);
    copy_trimmed(out->vendor_rev, &a0[56], 4);
    /* [8] bit 2/3 = passive/active copper cable: [60..61] then carry cable compliance, not nm */
    out->wavelength_nm  = (a0[8] & 0x0Cu) ? 0u : be16(&a0[60]);
    out->options[0]     = a0[64];
    out->options[1]     = a0[65];
    copy_trimmed(out->vendor_sn, &a0[68], 16);
    copy_trimmed(out->date_code, &a0[84], 8);
    out->diag_type          = a0[92];
    out->enhanced_options   = a0[93];
    out->sff8472_compliance = a0[94];

    /* Power level: [64] bit 1 = Level 2 (1.5 W), bit 5 = Level 3 (2.0 W); bits 7..6 != 0 =
     * high-power declaration (> 2 W) added in later SFF-8472 revisions — budgeted at 3.5 W. */
    uint8_t opt = a0[64];
    out->power_level = 1;
    if (opt & 0x02u) out->power_level = 2;
    if (opt & 0x20u) out->power_level = 3;
    if (opt & 0xC0u) out->power_level = 4;
    static const uint16_t level_mw[5] = { 0, 1000, 1500, 2000, 3500 };
    out->max_power_mw = level_mw[out->power_level];

    out->checksum_base_ok = sfp_verify_checksum(a0, 0, 63, a0[63]);
    out->checksum_ext_ok  = sfp_verify_checksum(a0, 64, 31, a0[95]);
    out->ddm_supported    = (a0[92] & SFP_DIAG_DDM_IMPLEMENTED) != 0u;
    out->ddm_ext_cal      = out->ddm_supported && (a0[92] & SFP_DIAG_EXT_CAL) != 0u;
    out->ddm_addr_change  = (a0[92] & SFP_DIAG_ADDR_CHANGE_REQ) != 0u;
    out->is_10g           = (a0[3] & 0xF0u) != 0u || out->br_nominal_mbd >= 9900u;
}

void sfp_decode_cal(const sfp_info_t *info, const uint8_t *a2, sfp_cal_t *out) {
    memset(out, 0, sizeof(*out));
    out->rx_pwr[1] = 1.0f;
    out->tx_i_slope = out->tx_pwr_slope = out->t_slope = out->v_slope = 256u;   /* 1.0 */
    if (!info || !info->ddm_ext_cal || !a2) return;
    out->rx_pwr[4] = befloat(&a2[56]);
    out->rx_pwr[3] = befloat(&a2[60]);
    out->rx_pwr[2] = befloat(&a2[64]);
    out->rx_pwr[1] = befloat(&a2[68]);
    out->rx_pwr[0] = befloat(&a2[72]);
    out->tx_i_slope    = be16(&a2[76]);
    out->tx_i_offset   = (int16_t)be16(&a2[78]);
    out->tx_pwr_slope  = be16(&a2[80]);
    out->tx_pwr_offset = (int16_t)be16(&a2[82]);
    out->t_slope       = be16(&a2[84]);
    out->t_offset      = (int16_t)be16(&a2[86]);
    out->v_slope       = be16(&a2[88]);
    out->v_offset      = (int16_t)be16(&a2[90]);
}

static int32_t lin_s(int32_t raw, uint16_t slope, int16_t offset) {
    return (int32_t)(((int64_t)raw * slope) / 256) + offset;
}

static uint32_t lin_u(uint16_t raw, uint16_t slope, int16_t offset) {
    int32_t v = lin_s(raw, slope, offset);
    if (v < 0) v = 0;
    if (v > 0xFFFF) v = 0xFFFF;
    return (uint32_t)v;
}

static uint32_t rx_cal(uint16_t raw, const sfp_cal_t *c) {
    if (c->rx_pwr[0] == 0.0f && c->rx_pwr[1] == 1.0f && c->rx_pwr[2] == 0.0f &&
        c->rx_pwr[3] == 0.0f && c->rx_pwr[4] == 0.0f)
        return raw;   /* identity: stay in exact integer math */
    float x = (float)raw;
    float p = (((c->rx_pwr[4] * x + c->rx_pwr[3]) * x + c->rx_pwr[2]) * x + c->rx_pwr[1]) * x + c->rx_pwr[0];
    if (!(p > 0.0f)) return 0;
    if (p > 65535.0f) return 65535u;
    return (uint32_t)(p + 0.5f);
}

static int32_t  conv_temp(uint16_t raw, const sfp_cal_t *c) { return (lin_s((int16_t)raw, c->t_slope, c->t_offset) * 1000) / 256; }
static uint32_t conv_vcc(uint16_t raw, const sfp_cal_t *c)  { return lin_u(raw, c->v_slope, c->v_offset) / 10u; }
static uint32_t conv_bias(uint16_t raw, const sfp_cal_t *c) { return lin_u(raw, c->tx_i_slope, c->tx_i_offset) * 2u; }
static uint32_t conv_txp(uint16_t raw, const sfp_cal_t *c)  { return lin_u(raw, c->tx_pwr_slope, c->tx_pwr_offset) * 100u; }
static uint32_t conv_rxp(uint16_t raw, const sfp_cal_t *c)  { return rx_cal(raw, c) * 100u; }

void sfp_decode_ddm(const uint8_t *a2_96, const sfp_cal_t *cal, sfp_ddm_t *out) {
    sfp_cal_t ident;
    if (!cal) { sfp_decode_cal(NULL, NULL, &ident); cal = &ident; }
    const uint8_t *p = a2_96;   /* p[k] == A2h[96 + k] */
    out->temp_mC            = conv_temp(be16(&p[0]), cal);
    out->vcc_mV             = conv_vcc(be16(&p[2]), cal);
    out->tx_bias_uA         = conv_bias(be16(&p[4]), cal);
    out->tx_power_nW        = conv_txp(be16(&p[6]), cal);
    out->rx_power_nW        = conv_rxp(be16(&p[8]), cal);
    out->status_control     = p[14];
    out->alarm_flags        = be16(&p[16]);
    out->warn_flags         = be16(&p[20]);
    out->ext_status_control = p[22];
}

void sfp_decode_thresholds(const uint8_t a2[40], const sfp_cal_t *cal, sfp_thresholds_t *out) {
    sfp_cal_t ident;
    if (!cal) { sfp_decode_cal(NULL, NULL, &ident); cal = &ident; }
    for (int i = 0; i < 4; i++) {
        out->temp_mC[i]     = conv_temp(be16(&a2[0 + 2 * i]), cal);
        out->vcc_mV[i]      = conv_vcc(be16(&a2[8 + 2 * i]), cal);
        out->tx_bias_uA[i]  = conv_bias(be16(&a2[16 + 2 * i]), cal);
        out->tx_power_nW[i] = conv_txp(be16(&a2[24 + 2 * i]), cal);
        out->rx_power_nW[i] = conv_rxp(be16(&a2[32 + 2 * i]), cal);
    }
}

bool sfp_a2_checksum_ok(const uint8_t a2[96]) { return sfp_verify_checksum(a2, 0, 95, a2[95]); }

/* ---- rev1-compatible API ---- */
void sfp_parse_a0(const uint8_t a0[128], sfp_telemetry_t *out) {
    if (!a0 || !out) return;
    sfp_info_t info;
    sfp_decode_a0(a0, &info);
    memcpy(out->vendor_name, info.vendor_name, sizeof(out->vendor_name));
    memcpy(out->vendor_pn, info.vendor_pn, sizeof(out->vendor_pn));
    memcpy(out->vendor_sn, info.vendor_sn, sizeof(out->vendor_sn));
    memcpy(out->vendor_rev, info.vendor_rev, sizeof(out->vendor_rev));
    out->connector_type   = info.connector_type;
    out->transceiver_10g  = a0[3];
    out->wavelength_nm    = (uint16_t)(((uint16_t)a0[60] << 8) | a0[61]);   /* rev1: raw */
    out->ddm_supported    = info.ddm_supported;
    out->checksum_base_ok = info.checksum_base_ok;
    out->checksum_ext_ok  = info.checksum_ext_ok;
}

void sfp_parse_a2(const uint8_t a2[128], sfp_telemetry_t *out) {
    if (!a2 || !out) return;
    sfp_ddm_t d;
    sfp_decode_ddm(&a2[96], NULL, &d);
    out->temp_mC     = d.temp_mC;
    out->vcc_mV      = d.vcc_mV;
    out->tx_bias_uA  = d.tx_bias_uA;
    out->tx_power_nW = d.tx_power_nW;
    out->rx_power_nW = d.rx_power_nW;
    out->alarm_flags = d.alarm_flags;
    out->warn_flags  = d.warn_flags;
}

/* 10^7 * log10(1 + i/16), i = 0..16, i.e. micro-dB (0.001 mdB) per entry. */
static const int32_t log_tab[17] = {
    0, 263289, 511525, 746336, 969100, 1180993, 1383027, 1576079, 1760913,
    1938200, 2108534, 2272438, 2430380, 2582780, 2730013, 2872417, 3010300,
};

int32_t sfp_nw_to_mdbm(uint32_t power_nw) {
    if (power_nw == 0u) return -40000;   /* -40.0 dBm floor (LOS) */
    /* Normalise into [1e6, 2e6) nW = [1, 2) mW; each octave is 10*log10(2) = 3.0103 dB. */
    int64_t acc = 0;                     /* micro-dB */
    uint64_t x = power_nw;
    while (x < 1000000u)  { x <<= 1; acc -= 3010300; }
    while (x >= 2000000u) { x >>= 1; acc += 3010300; }
    uint64_t f16 = (x - 1000000u) * 16u;           /* 0 .. 16e6-1 */
    uint32_t idx = (uint32_t)(f16 / 1000000u);     /* 0..15 */
    int64_t rem = (int64_t)(f16 % 1000000u);
    acc += log_tab[idx] + ((int64_t)(log_tab[idx + 1] - log_tab[idx]) * rem) / 1000000;
    return (int32_t)((acc >= 0 ? acc + 500 : acc - 500) / 1000);
}
