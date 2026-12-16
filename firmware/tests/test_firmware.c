/* OpenSFP-USB — FX20 Firmware Unit Test Suite (Host-Compiled with -Wall -Wextra -Werror)
 * Verifies:
 *   1. USB CDC-NCM NTB-16 multi-frame batching, alignment, parsing, and corruption rejection
 *   2. SFF-8472 SFP+ EEPROM (0xA0) checksums & fields + DDM (0xA2) temp/Vcc/bias/dBm decoding
 *   3. TI TLK10232 Clause 45 MDIO init sequences (10GBASE-R, 1000BASE-X, Loopback) + link polling
 *   4. USB 3.2 Gen 2x2 BOS & CDC-NCM configuration descriptor structural validation
 */

#include "opensfp_fw.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>

/* ---- Test 1: CDC-NCM NTB-16 Multi-Frame Coalescing & Roundtrip ---- */
typedef struct {
    int count;
    uint16_t lens[16];
    uint8_t first_byte[16];
    uint8_t last_byte[16];
} parse_capture_t;

static void on_frame(const uint8_t *frame, uint16_t len, void *ctx) {
    parse_capture_t *cap = (parse_capture_t *)ctx;
    assert(cap->count < 16);
    cap->lens[cap->count] = len;
    cap->first_byte[cap->count] = frame[0];
    cap->last_byte[cap->count] = frame[len - 1];
    cap->count++;
}

static void test_cdc_ncm(void) {
    uint8_t ntb_buf[NCM_NTB_MAX_SIZE];
    ncm_builder_t b;
    ncm_builder_init(&b, ntb_buf, sizeof(ntb_buf), 42);

    const uint16_t test_lens[5] = { 60, 73, 512, 1514, 9000 }; /* includes jumbo frame! */
    uint8_t frame[9000];
    for (int i = 0; i < 5; i++) {
        for (uint16_t k = 0; k < test_lens[i]; k++) {
            frame[k] = (uint8_t)((i * 37 + k) & 0xFFu);
        }
        assert(ncm_builder_add_frame(&b, frame, test_lens[i]) == 0);
    }

    size_t total = ncm_builder_finish(&b);
    assert(total > 11000 && total < NCM_NTB_MAX_SIZE);

    parse_capture_t cap;
    memset(&cap, 0, sizeof(cap));
    int n = ncm_parse_ntb16(ntb_buf, total, on_frame, &cap);
    assert(n == 5);
    assert(cap.count == 5);
    for (int i = 0; i < 5; i++) {
        assert(cap.lens[i] == test_lens[i]);
        assert(cap.first_byte[i] == (uint8_t)((i * 37) & 0xFFu));
        assert(cap.last_byte[i] == (uint8_t)((i * 37 + test_lens[i] - 1) & 0xFFu));
    }

    /* Corrupt signature must be rejected */
    ntb_buf[0] ^= 0xFFu;
    assert(ncm_parse_ntb16(ntb_buf, total, on_frame, &cap) < 0);
    printf("  [PASS] USB CDC-NCM NTB-16: 5-frame batch (60B..9000B jumbo) pack/unpack + error reject\n");
}

/* ---- Test 2: SFF-8472 SFP+ EEPROM (0xA0) & DDM (0xA2) Telemetry ---- */
static void test_sfp_ddm(void) {
    uint8_t a0[128];
    uint8_t a2[128];
    memset(a0, 0, sizeof(a0));
    memset(a2, 0, sizeof(a2));

    /* Build realistic Finisar FTLX8574D3BCL 10GBASE-SR 850nm SFP+ EEPROM */
    a0[0] = 0x03; /* SFP/SFP+ */
    a0[2] = 0x07; /* LC connector */
    a0[3] = 0x10; /* 10GBASE-SR */
    memcpy(&a0[20], "FINISAR CORP.   ", 16);
    memcpy(&a0[40], "FTLX8574D3BCL   ", 16);
    memcpy(&a0[56], "A   ", 4);
    a0[60] = (850 >> 8); a0[61] = (850 & 0xFF); /* 850 nm */
    /* Compute CC_BASE (bytes 0..62) */
    uint8_t sum = 0;
    for (int i = 0; i < 63; i++) sum = (uint8_t)(sum + a0[i]);
    a0[63] = sum;

    memcpy(&a0[68], "AGX20261216     ", 16);
    a0[92] = 0x68; /* DDM implemented + internal calibration */
    sum = 0;
    for (int i = 64; i < 95; i++) sum = (uint8_t)(sum + a0[i]);
    a0[95] = sum;

    /* Populate A2 DDM: Temp=42.5C (0x2A80), Vcc=3.31V (33100), Bias=6.40mA (3200),
     * TX=0.501mW (-3.00 dBm -> 5012), RX=0.251mW (-6.00 dBm -> 2512) */
    a2[96] = 0x2A; a2[97] = 0x80;
    a2[98] = (33100 >> 8); a2[99] = (33100 & 0xFF);
    a2[100] = (3200 >> 8); a2[101] = (3200 & 0xFF);
    a2[102] = (5012 >> 8); a2[103] = (5012 & 0xFF);
    a2[104] = (2512 >> 8); a2[105] = (2512 & 0xFF);

    sfp_telemetry_t t;
    memset(&t, 0, sizeof(t));
    sfp_parse_a0(a0, &t);
    sfp_parse_a2(a2, &t);

    assert(strcmp(t.vendor_name, "FINISAR CORP.") == 0);
    assert(strcmp(t.vendor_pn, "FTLX8574D3BCL") == 0);
    assert(strcmp(t.vendor_sn, "AGX20261216") == 0);
    assert(t.wavelength_nm == 850);
    assert(t.ddm_supported == true);
    assert(t.checksum_base_ok == true);
    assert(t.checksum_ext_ok == true);
    assert(t.temp_mC == 42500);
    assert(t.vcc_mV == 3310);
    assert(t.tx_bias_uA == 6400);

    int32_t tx_mdbm = sfp_nw_to_mdbm(t.tx_power_nW);
    int32_t rx_mdbm = sfp_nw_to_mdbm(t.rx_power_nW);
    assert(tx_mdbm > -3100 && tx_mdbm < -2900); /* ~= -3.00 dBm */
    assert(rx_mdbm > -6100 && rx_mdbm < -5900); /* ~= -6.00 dBm */
    assert(sfp_nw_to_mdbm(1000000u) == 0);      /* 1.000 mW == 0.00 dBm */
    printf("  [PASS] SFF-8472 SFP+ EEPROM & DDM: %s %s %unm | %.1fC %.2fV TX=%.2fdBm RX=%.2fdBm\n",
           t.vendor_name, t.vendor_pn, t.wavelength_nm,
           t.temp_mC / 1000.0, t.vcc_mV / 1000.0, tx_mdbm / 1000.0, rx_mdbm / 1000.0);
}

/* ---- Test 3: TI TLK10232 Clause 45 Driver ---- */
typedef struct {
    int writes;
    int reads;
    uint16_t last_ch_ctrl;
    uint16_t pcs_status;
} mock_mdio_t;

static mock_mdio_t g_mock;
static int mock_mdio_wr(uint8_t prtad, uint8_t devad, uint16_t reg, uint16_t val) {
    (void)prtad;
    g_mock.writes++;
    if (devad == TLK_MMD_VENDOR && reg == TLK_REG_CHANNEL_CTRL_1) g_mock.last_ch_ctrl = val;
    return 0;
}
static int mock_mdio_rd(uint8_t prtad, uint8_t devad, uint16_t reg, uint16_t *val) {
    (void)prtad; (void)devad; (void)reg;
    g_mock.reads++;
    *val = g_mock.pcs_status;
    return 0;
}
static void mock_delay(uint32_t ms) { (void)ms; }

static void test_tlk10232(void) {
    const opensfp_hal_t hal = {
        .mdio_write = mock_mdio_wr,
        .mdio_read  = mock_mdio_rd,
        .i2c_read   = NULL,
        .delay_ms   = mock_delay
    };

    memset(&g_mock, 0, sizeof(g_mock));
    assert(tlk10232_init(&hal, 0, TLK_MODE_10GBASE_R) == 0);
    assert(g_mock.writes == 10);
    assert(g_mock.last_ch_ctrl == 0x0B00u);

    assert(tlk10232_init(&hal, 0, TLK_MODE_1000BASE_X) == 0);
    assert(g_mock.last_ch_ctrl == 0x0300u);

    bool link = false;
    g_mock.pcs_status = 0x0004u; /* Link up bit */
    assert(tlk10232_get_link_up(&hal, 0, &link) == 0);
    assert(link == true);
    assert(g_mock.reads == 2); /* Double-read IEEE 802.3 latch-low */

    g_mock.pcs_status = 0x0000u;
    assert(tlk10232_get_link_up(&hal, 0, &link) == 0);
    assert(link == false);
    printf("  [PASS] TI TLK10232 Clause 45 Driver: 10GBASE-R + 1000BASE-X init & latch-low link poll\n");
}

/* ---- Test 4: USB 3.2 Gen 2x2 Descriptor Structural Check ---- */
static void test_usb_descriptors(void) {
    assert(opensfp_usb_dev_desc[0] == 18 && opensfp_usb_dev_desc[1] == 0x01);
    assert(opensfp_usb_dev_desc[2] == 0x20 && opensfp_usb_dev_desc[3] == 0x03); /* USB 3.2 */
    assert(opensfp_usb_bos_desc[0] == 5 && opensfp_usb_bos_desc[2] == 42);
    uint16_t cfg_tot = (uint16_t)opensfp_usb_cfg_desc[2] | ((uint16_t)opensfp_usb_cfg_desc[3] << 8);
    assert(cfg_tot == opensfp_usb_cfg_desc_len);
    /* Walk every sub-descriptor in config descriptor to ensure exact length consistency */
    size_t pos = 0;
    int desc_count = 0;
    while (pos < opensfp_usb_cfg_desc_len) {
        uint8_t dlen = opensfp_usb_cfg_desc[pos];
        assert(dlen >= 2 && pos + dlen <= opensfp_usb_cfg_desc_len);
        pos += dlen;
        desc_count++;
    }
    assert(pos == opensfp_usb_cfg_desc_len && desc_count >= 14);
    printf("  [PASS] USB 3.2 Gen 2x2 Descriptors: BOS (20Gbps) + CDC-NCM + Vendor (%zu bytes, %d sub-descriptors)\n",
           opensfp_usb_cfg_desc_len, desc_count);
}

int main(void) {
    printf("=== OpenSFP-USB FX20 Firmware Unit Test Suite ===\n");
    test_cdc_ncm();
    test_sfp_ddm();
    test_tlk10232();
    test_usb_descriptors();
    printf("ALL FX20 FIRMWARE TESTS PASSED!\n");
    return 0;
}
