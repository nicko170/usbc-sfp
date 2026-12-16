/* Host tests: SFF-8472 decoding (ported rev1 vectors + rev2 extensions).
 * MIT License
 */
#include "sfp_ddm.h"
#include "unit.h"

#include <math.h>
#include <string.h>

static void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)(v >> 8); p[1] = (uint8_t)v; }
static void putf(uint8_t *p, float f) {
    uint32_t u;
    memcpy(&u, &f, 4);
    p[0] = (uint8_t)(u >> 24); p[1] = (uint8_t)(u >> 16); p[2] = (uint8_t)(u >> 8); p[3] = (uint8_t)u;
}
static void fix_cc(uint8_t *a0) {
    uint8_t s = 0;
    for (int i = 0; i < 63; i++) s = (uint8_t)(s + a0[i]);
    a0[63] = s;
    s = 0;
    for (int i = 64; i < 95; i++) s = (uint8_t)(s + a0[i]);
    a0[95] = s;
}

/* The rev1 reference module: Finisar FTLX8574D3BCL 10GBASE-SR 850 nm, internally calibrated. */
static void make_finisar(uint8_t a0[128], uint8_t a2[128]) {
    memset(a0, 0, 128);
    memset(a2, 0, 128);
    a0[0] = 0x03; a0[2] = 0x07; a0[3] = 0x10; a0[12] = 0x67;   /* 10.3 GBd */
    memcpy(&a0[20], "FINISAR CORP.   ", 16);
    a0[37] = 0x00; a0[38] = 0x90; a0[39] = 0x65;
    memcpy(&a0[40], "FTLX8574D3BCL   ", 16);
    memcpy(&a0[56], "A   ", 4);
    put16(&a0[60], 850);
    a0[64] = 0x02;                                              /* power level 2 */
    memcpy(&a0[68], "AGX20261216     ", 16);
    memcpy(&a0[84], "26121600", 8);
    a0[92] = 0x68;                                              /* DDM + internal cal + avg power */
    a0[93] = 0xF0;
    a0[94] = 0x08;
    fix_cc(a0);
    put16(&a2[96], 0x2A80);     /* 42.5 C */
    put16(&a2[98], 33100);      /* 3.3100 V */
    put16(&a2[100], 3200);      /* 6.400 mA */
    put16(&a2[102], 5012);      /* 0.5012 mW = -3.00 dBm */
    put16(&a2[104], 2512);      /* 0.2512 mW = -6.00 dBm */
    put16(&a2[112], 0x0000);
    put16(&a2[116], 0x0040);
}

static void test_rev1_vectors(void) {
    uint8_t a0[128], a2[128];
    make_finisar(a0, a2);
    sfp_telemetry_t t;
    memset(&t, 0, sizeof(t));
    sfp_parse_a0(a0, &t);
    sfp_parse_a2(a2, &t);
    CHECK(strcmp(t.vendor_name, "FINISAR CORP.") == 0);
    CHECK(strcmp(t.vendor_pn, "FTLX8574D3BCL") == 0);
    CHECK(strcmp(t.vendor_sn, "AGX20261216") == 0);
    CHECK_EQ(t.wavelength_nm, 850);
    CHECK(t.ddm_supported && t.checksum_base_ok && t.checksum_ext_ok);
    CHECK_EQ(t.temp_mC, 42500);
    CHECK_EQ(t.vcc_mV, 3310);
    CHECK_EQ(t.tx_bias_uA, 6400);
    int32_t tx = sfp_nw_to_mdbm(t.tx_power_nW), rx = sfp_nw_to_mdbm(t.rx_power_nW);
    CHECK(tx > -3100 && tx < -2900);
    CHECK(rx > -6100 && rx < -5900);
    CHECK_EQ(sfp_nw_to_mdbm(1000000u), 0);
    CHECK_EQ(t.warn_flags, 0x0040);
}

static void test_a0_extended(void) {
    uint8_t a0[128], a2[128];
    make_finisar(a0, a2);
    sfp_info_t i;
    sfp_decode_a0(a0, &i);
    CHECK_EQ(i.identifier, 3);
    CHECK_EQ(i.br_nominal_mbd, 10300);
    CHECK(i.is_10g);
    CHECK_EQ(i.power_level, 2);
    CHECK_EQ(i.max_power_mw, 1500);
    CHECK(strcmp(i.date_code, "26121600") == 0);
    CHECK_EQ(i.vendor_oui[1], 0x90);
    CHECK(!i.ddm_ext_cal && !i.ddm_addr_change);

    a0[12] = 0xFF; a0[66] = 0x29;           /* BR via byte 66: 41 * 250 = 10250 MBd */
    a0[3] = 0; a0[64] = 0x22;               /* power level 3 */
    a0[8] = 0x04;                           /* passive copper: no wavelength */
    a0[25] = 0x01;                          /* non-printable vendor char */
    fix_cc(a0);
    sfp_decode_a0(a0, &i);
    CHECK_EQ(i.br_nominal_mbd, 10250);
    CHECK(i.is_10g);
    CHECK_EQ(i.power_level, 3);
    CHECK_EQ(i.wavelength_nm, 0);
    CHECK(strchr(i.vendor_name, '?') != NULL);
    a0[64] = 0x40;
    sfp_decode_a0(a0, &i);
    CHECK_EQ(i.power_level, 4);
    a0[0] ^= 1;                              /* corrupt without fixing CC_BASE */
    sfp_decode_a0(a0, &i);
    CHECK(!i.checksum_base_ok);
}

static void test_negative_temp_and_thresholds(void) {
    uint8_t a2[128];
    memset(a2, 0, sizeof(a2));
    put16(&a2[96], (uint16_t)(int16_t)-1280);     /* -5.0 C */
    sfp_ddm_t d;
    sfp_decode_ddm(&a2[96], NULL, &d);
    CHECK_EQ(d.temp_mC, -5000);

    put16(&a2[0], 0x5500);   /* temp high alarm 85 C */
    put16(&a2[2], 0xFB00);   /* low alarm -5 C */
    put16(&a2[8], 36300);    /* vcc high alarm 3.63 V */
    put16(&a2[32], 10000);   /* rx high alarm 1 mW */
    sfp_thresholds_t th;
    sfp_decode_thresholds(a2, NULL, &th);
    CHECK_EQ(th.temp_mC[0], 85000);
    CHECK_EQ(th.temp_mC[1], -5000);
    CHECK_EQ(th.vcc_mV[0], 3630);
    CHECK_EQ(th.rx_power_nW[0], 1000000);

    uint8_t s = 0;
    for (int k = 0; k < 95; k++) s = (uint8_t)(s + a2[k]);
    a2[95] = s;
    CHECK(sfp_a2_checksum_ok(a2));
    a2[10] ^= 1;
    CHECK(!sfp_a2_checksum_ok(a2));
}

static void test_external_calibration(void) {
    uint8_t a0[128], a2[128];
    make_finisar(a0, a2);
    a0[92] = 0x58;                            /* DDM + EXTERNAL cal + avg power */
    fix_cc(a0);
    sfp_info_t info;
    sfp_decode_a0(a0, &info);
    CHECK(info.ddm_ext_cal);

    /* Rx_PWR = 10 + 2*ADC (0.1 uW); Tx_I slope 0.5; Tx_PWR slope 2 offset -100;
     * T slope 1.0 offset +256 (= +1 C); V slope 1.0 offset +100 (= +10 mV) */
    putf(&a2[56], 0.0f); putf(&a2[60], 0.0f); putf(&a2[64], 0.0f);
    putf(&a2[68], 2.0f); putf(&a2[72], 10.0f);
    put16(&a2[76], 128); put16(&a2[78], 0);
    put16(&a2[80], 512); put16(&a2[82], (uint16_t)(int16_t)-100);
    put16(&a2[84], 256); put16(&a2[86], 256);
    put16(&a2[88], 256); put16(&a2[90], 100);
    sfp_cal_t cal;
    sfp_decode_cal(&info, a2, &cal);
    sfp_ddm_t d;
    sfp_decode_ddm(&a2[96], &cal, &d);
    CHECK_EQ(d.temp_mC, 43500);                   /* 42.5 + 1 */
    CHECK_EQ(d.vcc_mV, 3320);                     /* (33100 + 100) / 10 */
    CHECK_EQ(d.tx_bias_uA, 3200);                 /* 3200 * 0.5 * 2 uA */
    CHECK_EQ(d.tx_power_nW, (5012u * 2u - 100u) * 100u);
    CHECK_EQ(d.rx_power_nW, (2512u * 2u + 10u) * 100u);

    putf(&a2[72], -1e9f);                         /* negative result clamps to 0 */
    sfp_decode_cal(&info, a2, &cal);
    sfp_decode_ddm(&a2[96], &cal, &d);
    CHECK_EQ(d.rx_power_nW, 0);

    sfp_decode_cal(&info, NULL, &cal);            /* no A2 -> identity */
    sfp_decode_ddm(&a2[96], &cal, &d);
    CHECK_EQ(d.temp_mC, 42500);
}

static void test_mdbm_accuracy(void) {
    int32_t worst = 0;
    for (uint32_t p = 1; p < 70000000u; p = p + p / 97u + 1u) {
        int32_t got = sfp_nw_to_mdbm(p);
        int32_t want = (int32_t)lround(10000.0 * log10((double)p / 1e6));
        int32_t err = got > want ? got - want : want - got;
        if (err > worst) worst = err;
    }
    printf("    worst |error| = %d mdB\n", worst);
    CHECK(worst <= 5);                       /* rev1 quadratic: ~80 mdB */
    CHECK_EQ(sfp_nw_to_mdbm(0), -40000);
    CHECK_EQ(sfp_nw_to_mdbm(500000), -3010);
    CHECK_EQ(sfp_nw_to_mdbm(2000000), 3010);
    CHECK(sfp_nw_to_mdbm(100) >= -40002 && sfp_nw_to_mdbm(100) <= -39998);   /* 100 nW = -40 dBm */
}

int main(void) {
    printf("=== SFF-8472 decoding ===\n");
    RUN(test_rev1_vectors);
    RUN(test_a0_extended);
    RUN(test_negative_temp_and_thresholds);
    RUN(test_external_calibration);
    RUN(test_mdbm_accuracy);
    UNIT_END("test_sfp_ddm");
}
