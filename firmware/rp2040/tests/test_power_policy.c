/* Host tests: USB-C advert classification, SFP power budget policy (Task 4).
 * Thresholds: USB Type-C spec Table 4-36 (sink Rd = 5.1k): <0.2 V none, 0.2-0.66 default,
 * 0.66-1.23 1.5 A, 1.23-2.04 3.0 A.
 * MIT License */
#include "frame.h"
#include "mgmt_if.h"
#include "mgmt_proto.h"
#include "sfp_mgmt.h"
#include "unit.h"
#include "usbc_power.h"

#include <string.h>

static void feed3(usbc_power_t *p, uint16_t a, uint16_t b) { for (int i = 0; i < 3; i++) usbc_power_sample(p, a, b); }

#ifndef BASE_OVERRIDE_TEST
static void test_cc_thresholds(void) {
    static const struct { uint16_t c1, c2; usbc_advert_t adv; usbc_orient_t o; } t[] = {
        { 0, 0, USBC_ADV_NONE, USBC_ORIENT_UNKNOWN },
        { 400, 0, USBC_ADV_DEFAULT, USBC_ORIENT_CC1 },
        { 0, 900, USBC_ADV_1A5, USBC_ORIENT_CC2 },
        { 1600, 0, USBC_ADV_3A0, USBC_ORIENT_CC1 },
        { 199, 0, USBC_ADV_NONE, USBC_ORIENT_UNKNOWN },
        { 200, 0, USBC_ADV_DEFAULT, USBC_ORIENT_CC1 },
        { 659, 0, USBC_ADV_DEFAULT, USBC_ORIENT_CC1 },
        { 660, 0, USBC_ADV_1A5, USBC_ORIENT_CC1 },
        { 1229, 0, USBC_ADV_1A5, USBC_ORIENT_CC1 },
        { 1230, 0, USBC_ADV_3A0, USBC_ORIENT_CC1 },
        { 2039, 0, USBC_ADV_3A0, USBC_ORIENT_CC1 },
        { 2100, 0, USBC_ADV_NONE, USBC_ORIENT_UNKNOWN },     /* out of range: vRa/fault */
        { 300, 800, USBC_ADV_NONE, USBC_ORIENT_ACCESSORY },  /* Rp on both CC: debug accessory */
        { 1600, 250, USBC_ADV_NONE, USBC_ORIENT_ACCESSORY },
        { 150, 800, USBC_ADV_1A5, USBC_ORIENT_CC2 },         /* other CC below 200 mV = Ra/open */
    };
    for (unsigned i = 0; i < sizeof t / sizeof t[0]; i++) {
        usbc_power_t p;
        usbc_power_init(&p);
        feed3(&p, t[i].c1, t[i].c2);
        if (p.advert != t[i].adv || p.orient != t[i].o) fprintf(stderr, "case %u (%u,%u)\n", i, t[i].c1, t[i].c2);
        CHECK_EQ(p.advert, t[i].adv);
        CHECK_EQ(p.orient, t[i].o);
        CHECK_EQ(p.cc1_mV, t[i].c1);
        CHECK_EQ(p.cc2_mV, t[i].c2);
    }
}

static void test_lane_sel_mapping(void) {
    usbc_power_t p;
    /* CC1 orientation -> lane 0 ; CC2 orientation -> lane 1 */
    usbc_power_init(&p);
    feed3(&p, 900, 0);
    CHECK_EQ(usbc_lane_sel(&p, 1), 0);
    usbc_power_init(&p);
    feed3(&p, 0, 900);
    CHECK_EQ(usbc_lane_sel(&p, 0), 1);
    /* no attach (no Rp on either pin): hold the previous selection, default lane 0 */
    usbc_power_init(&p);
    feed3(&p, 0, 0);
    CHECK_EQ(usbc_lane_sel(&p, 0), 0);
    CHECK_EQ(usbc_lane_sel(&p, 1), 1);
    /* both CC pins carry Rp (debug accessory): orientation undefined, hold */
    usbc_power_init(&p);
    feed3(&p, 400, 700);
    CHECK_EQ(p.orient, USBC_ORIENT_ACCESSORY);
    CHECK_EQ(usbc_lane_sel(&p, 0), 0);
    CHECK_EQ(usbc_lane_sel(&p, 1), 1);
    CHECK_EQ(usbc_power_sfp_budget_mw(&p), 0);             /* default-power advert, no SuperSpeed link: 2500 mW */
    usbc_power_set_link_u0(&p, true);
    CHECK_EQ(usbc_power_sfp_budget_mw(&p), 1500);          /* ... with U0 up: default-power budget */
    /* detach then reattach flipped: follows the new orientation (after hysteresis) */
    usbc_power_init(&p);
    feed3(&p, 900, 0);
    bool lane = usbc_lane_sel(&p, 0);
    CHECK_EQ(lane, 0);
    feed3(&p, 0, 0);
    lane = usbc_lane_sel(&p, lane);
    CHECK_EQ(lane, 0);                                     /* detached: held */
    usbc_power_sample(&p, 0, 900);
    CHECK_EQ(usbc_lane_sel(&p, lane), 0);                  /* one sample: not yet */
    usbc_power_sample(&p, 0, 900);
    usbc_power_sample(&p, 0, 900);
    lane = usbc_lane_sel(&p, lane);
    CHECK_EQ(lane, 1);
}

static void test_budget_math(void) {
    usbc_power_t p;
    usbc_power_init(&p);
    usbc_power_set_link_u0(&p, true);
    feed3(&p, 400, 0);
    CHECK_EQ(p.host_budget_mw, 4500);
    CHECK_EQ(usbc_power_sfp_budget_mw(&p), 1500);          /* 4500-2500 = 2000, clamped */
    CHECK_EQ(p.sfp_budget_mw, 1500);
    feed3(&p, 900, 0);
    CHECK_EQ(p.host_budget_mw, 7500);
    feed3(&p, 1600, 0);
    CHECK_EQ(p.host_budget_mw, 15000);
    CHECK_EQ(usbc_power_sfp_budget_mw(&p), 1500);
}

/* Controller ruling: Default / no-Rp = 4500 mW only with a SuperSpeed U0 link, else 2500 mW (SFP off);
 * the 1.5 A and 3.0 A adverts keep their CC-based budgets whatever the link does. */
static void test_default_advert_needs_u0(void) {
    static const struct { uint16_t c1, c2; usbc_advert_t adv; uint16_t no_u0, u0, sfp_no_u0, sfp_u0; } t[] = {
        { 400, 0,    USBC_ADV_DEFAULT, 2500, 4500, 0, 1500 },
        { 0, 0,      USBC_ADV_NONE,    2500, 4500, 0, 1500 },
        { 900, 0,    USBC_ADV_1A5,     7500, 7500, 1500, 1500 },
        { 0, 1600,   USBC_ADV_3A0,     15000, 15000, 1500, 1500 },
    };
    for (unsigned i = 0; i < sizeof t / sizeof t[0]; i++) {
        usbc_power_t p;
        usbc_power_init(&p);
        feed3(&p, t[i].c1, t[i].c2);
        CHECK_EQ(p.advert, t[i].adv);
        CHECK(!p.link_u0);
        CHECK_EQ(p.host_budget_mw, t[i].no_u0);
        CHECK_EQ(usbc_power_sfp_budget_mw(&p), t[i].sfp_no_u0);
        usbc_power_set_link_u0(&p, true);
        CHECK_EQ(p.host_budget_mw, t[i].u0);
        CHECK_EQ(p.sfp_budget_mw, t[i].sfp_u0);
        usbc_power_set_link_u0(&p, false);                 /* link loss */
        CHECK_EQ(p.host_budget_mw, t[i].no_u0);
        CHECK_EQ(p.sfp_budget_mw, t[i].sfp_no_u0);
    }
    /* u0 survives a class change */
    usbc_power_t p;
    usbc_power_init(&p);
    usbc_power_set_link_u0(&p, true);
    feed3(&p, 400, 0);
    CHECK_EQ(p.host_budget_mw, 4500);
}

static void test_cc_no_rp_is_default(void) {
    usbc_power_t p;
    usbc_power_init(&p);
    usbc_power_set_link_u0(&p, true);
    feed3(&p, 0, 0);
    CHECK_EQ(p.advert, USBC_ADV_NONE);
    CHECK_EQ(p.host_budget_mw, 4500);
    CHECK(usbc_power_sfp_budget_mw(&p) >= 1500);           /* a 1500 mW module is allowed */
}

static void test_hysteresis(void) {
    usbc_power_t p;
    usbc_power_init(&p);
    feed3(&p, 400, 0);
    CHECK_EQ(p.advert, USBC_ADV_DEFAULT);
    usbc_power_sample(&p, 1600, 0);                        /* single outlier */
    CHECK_EQ(p.advert, USBC_ADV_DEFAULT);
    usbc_power_sample(&p, 400, 0);
    usbc_power_sample(&p, 1600, 0);
    usbc_power_sample(&p, 1600, 0);                        /* 2 in a row: not yet */
    CHECK_EQ(p.advert, USBC_ADV_DEFAULT);
    usbc_power_sample(&p, 1600, 0);                        /* 3rd consecutive */
    CHECK_EQ(p.advert, USBC_ADV_3A0);
}
#else
static void test_base_override(void) {
    usbc_power_t p;
    usbc_power_init(&p);
    usbc_power_set_link_u0(&p, true);
    feed3(&p, 400, 0);
    CHECK_EQ(USBC_BOARD_BASE_MW, 4000);
    CHECK_EQ(usbc_power_sfp_budget_mw(&p), 500);           /* 4500-4000 */
    usbc_power_init(&p);
    usbc_power_set_link_u0(&p, true);
    feed3(&p, 0, 0);
    CHECK_EQ(usbc_power_sfp_budget_mw(&p), 500);
}
#endif

#ifndef BASE_OVERRIDE_TEST
/* ------------------------------------------------------------------ SFP policy */
static struct {
    bool present, tx_disable, power, rx_los, tx_fault, eeprom_unpowered, power_ever;
    uint8_t a0[256], a2[256];
} cage;
static uint32_t T;
static sfp_mgmt_t S;

static void module(uint8_t power_opt, bool good_eeprom) {
    bool unpowered = cage.eeprom_unpowered;               /* set by the test before up() */
    memset(&cage, 0, sizeof cage);
    cage.eeprom_unpowered = unpowered;
    uint8_t *a0 = cage.a0;
    if (!good_eeprom) { memset(a0, 0xFF, sizeof cage.a0); return; }
    a0[0] = 0x03; a0[2] = 0x07; a0[3] = 0x10; a0[12] = 0x67;
    memcpy(&a0[20], "ACME OPTICS     ", 16);
    memcpy(&a0[40], "SFP-10G-SR      ", 16);
    a0[64] = power_opt;
    uint8_t s = 0;
    for (int i = 0; i < 63; i++) s = (uint8_t)(s + a0[i]);
    a0[63] = s;
    s = 0;
    for (int i = 64; i < 95; i++) s = (uint8_t)(s + a0[i]);
    a0[95] = s;
}
static int i2c_r(void *c, uint8_t a, uint8_t off, uint8_t *b, size_t n) {
    (void)c;
    if (!cage.present || (!cage.power && !cage.eeprom_unpowered) || off + n > 256) return -1;
    memcpy(b, (a == 0x50 ? cage.a0 : cage.a2) + off, n);
    return 0;
}
static int i2c_w(void *c, uint8_t a, uint8_t off, const uint8_t *b, size_t n) {
    (void)c; (void)a; (void)off; (void)b; (void)n; return 0;
}
static bool f_abs(void *c) { (void)c; return !cage.present; }
static bool f_fault(void *c) { (void)c; return cage.tx_fault; }
static bool f_los(void *c) { (void)c; return cage.rx_los; }
static void f_txdis(void *c, bool d) { (void)c; cage.tx_disable = d; }
static void f_rs(void *c, bool a, bool b) { (void)c; (void)a; (void)b; }
static void f_pwr(void *c, bool on) { (void)c; cage.power = on; if (on) cage.power_ever = true; }
static const sfp_mgmt_ops_t ops = { .i2c_read = i2c_r, .i2c_write = i2c_w, .mod_abs = f_abs, .tx_fault = f_fault,
    .rx_los = f_los, .set_tx_disable = f_txdis, .set_rate_select = f_rs, .set_power = f_pwr };

static void run(uint32_t ms) { for (uint32_t i = 0; i < ms; i++) sfp_mgmt_poll(&S, ++T); }
static void up(uint8_t power_opt, bool good) {
    module(power_opt, good);
    T = 0;
    sfp_mgmt_init(&S, &ops, T);
    cage.present = true;
    run(SFP_DEBOUNCE_MS + SFP_T_INIT_MS + SFP_ID_RETRIES * SFP_ID_RETRY_MS + 20);
}

static void test_module_over_budget_denied(void) {
    up(0x22, true);                                        /* power level 3: 2000 mW */
    CHECK_EQ(S.info.max_power_mw, 2000);
    CHECK_EQ(S.deny, SFP_DENY_MODULE_POWER);
    CHECK(cage.tx_disable);
    CHECK_EQ(S.state, SFP_ST_DENIED);
    CHECK(!cage.power);                                    /* a denied module is NOT left powered */
    CHECK(cage.power_ever);                                /* it had to be powered (level 1) to be read */
    CHECK(S.have_info);
    run(5000);
    CHECK(!cage.power && S.state == SFP_ST_DENIED);        /* stays off */
}

static void test_denied_module_readable_unpowered_never_powered(void) {
    memset(&cage, 0, sizeof cage);
    cage.eeprom_unpowered = true;
    up(0x22, true);                                        /* 2000 mW > 1500 */
    CHECK_EQ(S.state, SFP_ST_DENIED);
    CHECK_EQ(S.deny, SFP_DENY_MODULE_POWER);
    CHECK(!cage.power_ever);
    CHECK(cage.tx_disable);
    CHECK_EQ(S.info.max_power_mw, 2000);
    CHECK_EQ(S.i2c_errors, 0);
    /* a fitting module that is readable unpowered still gets powered to run */
    memset(&cage, 0, sizeof cage);
    cage.eeprom_unpowered = true;
    up(0x02, true);
    CHECK_EQ(S.state, SFP_ST_READY);
    CHECK(cage.power);
}

static void test_budget_rise_repowers_denied_module(void) {
    up(0x22, true);
    CHECK_EQ(S.state, SFP_ST_DENIED);
    sfp_mgmt_set_power_budget(&S, 2000);
    run(1);
    CHECK_EQ(S.deny, SFP_DENY_NONE);
    CHECK(cage.power);                                     /* re-evaluated on the budget change */
    CHECK(cage.tx_disable);
    run(SFP_T_INIT_MS + 20);
    CHECK_EQ(S.state, SFP_ST_READY);
    CHECK(!cage.tx_disable);
    CHECK(cage.power);
}

static void test_unknown_class_needs_level1_budget_to_power(void) {
    memset(&cage, 0, sizeof cage);
    module(0x02, true);
    T = 0;
    sfp_mgmt_init(&S, &ops, T);
    sfp_mgmt_set_host_budget(&S, 0);                       /* default advert, no SuperSpeed link: SFP budget 0 */
    cage.present = true;
    run(SFP_DEBOUNCE_MS + SFP_T_INIT_MS + 1000);
    CHECK_EQ(S.state, SFP_ST_DENIED);
    CHECK(!cage.power_ever);                               /* not even for the EEPROM read (1 W inrush) */
    CHECK(cage.tx_disable);
    CHECK(S.power_denied);
    CHECK_EQ(S.deny, SFP_DENY_HOST_POWER);
    sfp_mgmt_set_host_budget(&S, 999);
    run(10);
    CHECK(!cage.power_ever);                               /* below level 1 still off */
    sfp_mgmt_set_host_budget(&S, 1500);                    /* U0 came up */
    run(SFP_T_INIT_MS + 50);
    CHECK_EQ(S.state, SFP_ST_READY);
    CHECK(cage.power && !cage.tx_disable);
}

/* usbc_power + sfp_mgmt together: Default advert, link comes up, then drops */
static void test_link_loss_reevaluates_sfp(void) {
    usbc_power_t p;
    usbc_power_init(&p);
    feed3(&p, 400, 0);                                     /* Default advert */
    up(0x02, true);
    sfp_mgmt_set_host_budget(&S, usbc_power_sfp_budget_mw(&p));   /* what main's service_power does */
    run(5);
    CHECK_EQ(S.state, SFP_ST_DENIED);                      /* no U0: 2500 mW, SFP stays off */
    CHECK(!cage.power);
    usbc_power_set_link_u0(&p, true);
    sfp_mgmt_set_host_budget(&S, usbc_power_sfp_budget_mw(&p));
    run(SFP_T_INIT_MS + 20);
    CHECK_EQ(S.state, SFP_ST_READY);
    CHECK(cage.power && !cage.tx_disable);
    usbc_power_set_link_u0(&p, false);                     /* link loss */
    sfp_mgmt_set_host_budget(&S, usbc_power_sfp_budget_mw(&p));
    run(1);
    CHECK_EQ(S.state, SFP_ST_DENIED);
    CHECK(!cage.power && cage.tx_disable);
    CHECK_EQ(S.deny, SFP_DENY_HOST_POWER);
    usbc_power_set_link_u0(&p, true);
    sfp_mgmt_set_host_budget(&S, usbc_power_sfp_budget_mw(&p));
    run(SFP_T_INIT_MS + 20);
    CHECK_EQ(S.state, SFP_ST_READY);
    /* 1.5 A advert: independent of the link */
    usbc_power_init(&p);
    feed3(&p, 900, 0);
    sfp_mgmt_set_host_budget(&S, usbc_power_sfp_budget_mw(&p));
    run(5);
    CHECK_EQ(S.state, SFP_ST_READY);
}

static void test_budget_drop_disables_tx(void) {
    up(0x02, true);                                        /* level 2: 1500 mW */
    CHECK_EQ(S.state, SFP_ST_READY);
    CHECK(!cage.tx_disable);
    CHECK_EQ(S.deny, SFP_DENY_NONE);
    sfp_mgmt_set_host_budget(&S, 1000);                    /* host renegotiated down */
    run(1);
    CHECK(cage.tx_disable);
    CHECK(!cage.power);                                    /* not just TX: the cage is powered off */
    CHECK_EQ(S.state, SFP_ST_DENIED);
    CHECK_EQ(S.deny, SFP_DENY_HOST_POWER);
    sfp_mgmt_set_host_budget(&S, 1500);
    run(1);
    CHECK_EQ(S.deny, SFP_DENY_NONE);
    CHECK(cage.tx_disable);                                /* re-powered, still t_init from TX */
    run(SFP_T_INIT_MS + 20);
    CHECK(!cage.tx_disable);
    CHECK_EQ(S.state, SFP_ST_READY);
}

static void test_bad_eeprom_checksum_denies(void) {
    up(0x02, false);                                       /* all 0xFF */
    CHECK_EQ(S.state, SFP_ST_ERROR);
    CHECK(cage.tx_disable);
    CHECK_EQ(S.deny, SFP_DENY_MODULE_UNREADABLE);
}

static void test_rails_down_holds_sfp_power(void) {
    up(0x02, true);
    CHECK(sfp_power_allowed(true, &S));
    CHECK(!sfp_power_allowed(false, &S));
    sfp_mgmt_set_rails_good(&S, false);
    run(1);
    CHECK_EQ(S.deny, SFP_DENY_RAILS_DOWN);
    CHECK(!cage.power && cage.tx_disable);
    run(SFP_DEBOUNCE_MS * 4);
    CHECK(!cage.power);                                    /* does not re-power while rails are down */
    sfp_mgmt_set_rails_good(&S, true);
    run(SFP_DEBOUNCE_MS + SFP_T_INIT_MS + 20);
    CHECK(cage.power);
    CHECK_EQ(S.state, SFP_ST_READY);
    CHECK_EQ(S.deny, SFP_DENY_NONE);
}

/* ------------------------------------------------------------------ mgmt 0x33 */
static uint8_t last[FRAME_MAX_LEN];
static size_t last_n;
static void grab(void *c, const uint8_t *d, size_t n) { (void)c; memcpy(last, d, n); last_n = n; }

static void test_power_status_layout(void) {
    CHECK_EQ(sizeof(mgmt_power_status_t), 16);
    up(0x22, true);
    usbc_power_t p;
    usbc_power_init(&p);
    feed3(&p, 0x0101, 0);                                  /* 257 mV -> default */
    feed3(&p, 900, 0x0063);                                /* ... then 900 / 99 mV -> 1.5 A on CC1 */
    mgmt_if_t m;
    mgmt_if_init(&m);
    m.out = grab;
    m.sfp = &S;
    m.power = &p;
    uint8_t fr[32];
    size_t n = frame_encode(fr, sizeof fr, MGMT_CMD_POWER_STATUS, 1, 0, NULL, 0);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last[4], MGMT_ST_OK);
    CHECK_EQ(last_n, FRAME_HDR_LEN + 16 + FRAME_CRC_LEN);
    const uint8_t *r = last + FRAME_HDR_LEN;
    CHECK_EQ(rd_le16(r + 0), 900);
    CHECK_EQ(rd_le16(r + 2), 0x0063);
    CHECK_EQ(r[4], USBC_ADV_1A5);
    CHECK_EQ(r[5], USBC_ORIENT_CC1);
    CHECK_EQ(r[6], SFP_DENY_MODULE_POWER);
    CHECK_EQ(r[7], 0);                                     /* usb_u0 */
    usbc_power_set_link_u0(&p, true);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last[FRAME_HDR_LEN + 7], 1);
    CHECK_EQ(rd_le16(last + FRAME_HDR_LEN + 8), 7500);
    CHECK_EQ(rd_le16(r + 8), 7500);
    CHECK_EQ(rd_le16(r + 10), 1500);
    CHECK_EQ(rd_le16(r + 12), 2000);
    /* no power context -> unsupported */
    m.power = NULL;
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last[4], MGMT_ST_UNSUPPORTED);
}
#endif

int main(void) {
#ifdef BASE_OVERRIDE_TEST
    RUN(test_base_override);
    UNIT_END("test_power_policy_base4000");
#else
    RUN(test_cc_thresholds);
    RUN(test_lane_sel_mapping);
    RUN(test_budget_math);
    RUN(test_default_advert_needs_u0);
    RUN(test_cc_no_rp_is_default);
    RUN(test_hysteresis);
    RUN(test_module_over_budget_denied);
    RUN(test_denied_module_readable_unpowered_never_powered);
    RUN(test_budget_rise_repowers_denied_module);
    RUN(test_unknown_class_needs_level1_budget_to_power);
    RUN(test_link_loss_reevaluates_sfp);
    RUN(test_budget_drop_disables_tx);
    RUN(test_bad_eeprom_checksum_denies);
    RUN(test_rails_down_holds_sfp_power);
    RUN(test_power_status_layout);
    UNIT_END("test_power_policy");
#endif
}
