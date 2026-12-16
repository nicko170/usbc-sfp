/* Host tests: SFP cage state machine, FPGA power/config control, UARTBone side channel,
 * console and log plumbing.
 * MIT License
 */
#include "console.h"
#include "fpga_ctrl.h"
#include "fpga_link.h"
#include "log.h"
#include "mgmt_if.h"
#include "mgmt_proto.h"
#include "sfp_mgmt.h"
#include "unit.h"

#include <string.h>

/* ------------------------------------------------------------------ fake SFP cage */
static struct {
    bool     present, tx_fault, rx_los, tx_disable, rs0, rs1, power;
    uint8_t  a0[256], a2[256];
    bool     i2c_fail;
    int      tx_disable_edges;
} cage;

static void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)(v >> 8); p[1] = (uint8_t)v; }

static void cage_module(uint8_t power_opt, bool ten_g) {
    memset(cage.a0, 0, sizeof cage.a0);
    memset(cage.a2, 0, sizeof cage.a2);
    uint8_t *a0 = cage.a0;
    a0[0] = 0x03; a0[2] = 0x07; a0[3] = ten_g ? 0x10 : 0x00; a0[12] = ten_g ? 0x67 : 0x0D;
    memcpy(&a0[20], "ACME OPTICS     ", 16);
    memcpy(&a0[40], "SFP-10G-SR      ", 16);
    memcpy(&a0[68], "SN0001          ", 16);
    put16(&a0[60], 850);
    a0[64] = power_opt;
    a0[92] = 0x68;
    a0[93] = 0x08;                                   /* soft rate select implemented */
    uint8_t s = 0;
    for (int i = 0; i < 63; i++) s = (uint8_t)(s + a0[i]);
    a0[63] = s;
    s = 0;
    for (int i = 64; i < 95; i++) s = (uint8_t)(s + a0[i]);
    a0[95] = s;
    put16(&cage.a2[96], 0x1980);                     /* 25.5 C */
    put16(&cage.a2[98], 33000);
    put16(&cage.a2[104], 5000);
}

static int c_i2c_read(void *ctx, uint8_t a, uint8_t off, uint8_t *buf, size_t len) {
    (void)ctx;
    if (cage.i2c_fail || !cage.present || !cage.power) return -1;
    const uint8_t *m = a == 0x50 ? cage.a0 : a == 0x51 ? cage.a2 : NULL;
    if (!m || off + len > 256) return -1;
    memcpy(buf, m + off, len);
    return 0;
}
static int c_i2c_write(void *ctx, uint8_t a, uint8_t off, const uint8_t *buf, size_t len) {
    (void)ctx;
    if (cage.i2c_fail || !cage.present || a != 0x51 || off + len > 256) return -1;
    memcpy(cage.a2 + off, buf, len);
    return 0;
}
static bool c_abs(void *ctx) { (void)ctx; return !cage.present; }
static bool c_fault(void *ctx) { (void)ctx; return cage.tx_fault; }
static bool c_los(void *ctx) { (void)ctx; return cage.rx_los; }
static void c_txdis(void *ctx, bool d) {
    (void)ctx;
    if (d != cage.tx_disable) cage.tx_disable_edges++;
    cage.tx_disable = d;
    if (d) cage.tx_fault = false;            /* the fault clears on reset */
}
static void c_rs(void *ctx, bool a, bool b) { (void)ctx; cage.rs0 = a; cage.rs1 = b; }
static void c_pwr(void *ctx, bool on) { (void)ctx; cage.power = on; }

static const sfp_mgmt_ops_t cage_ops = {
    .ctx = NULL, .i2c_read = c_i2c_read, .i2c_write = c_i2c_write, .mod_abs = c_abs, .tx_fault = c_fault,
    .rx_los = c_los, .set_tx_disable = c_txdis, .set_rate_select = c_rs, .set_power = c_pwr,
};

static sfp_mgmt_t S;
static uint32_t T;
static void run_sfp(uint32_t ms) { for (uint32_t i = 0; i < ms; i++) sfp_mgmt_poll(&S, ++T); }

static void test_sfp_insert_remove(void) {
    memset(&cage, 0, sizeof cage);
    cage_module(0x02, true);
    T = 0;
    sfp_mgmt_init(&S, &cage_ops, T);
    CHECK(cage.tx_disable);
    run_sfp(10);
    CHECK_EQ(S.state, SFP_ST_ABSENT);
    cage.present = true;
    run_sfp(SFP_DEBOUNCE_MS / 2);
    CHECK_EQ(S.state, SFP_ST_DEBOUNCE);
    CHECK(!cage.power);
    run_sfp(SFP_DEBOUNCE_MS);
    CHECK_EQ(S.state, SFP_ST_POWERING);
    CHECK(cage.power && cage.tx_disable);
    run_sfp(SFP_T_INIT_MS + 5);
    CHECK_EQ(S.state, SFP_ST_READY);
    CHECK(S.have_info && S.have_ddm);
    CHECK(strcmp(S.info.vendor_name, "ACME OPTICS") == 0);
    CHECK(!cage.tx_disable);                            /* laser enabled once identified */
    CHECK(cage.rs0 && cage.rs1);                        /* 10G -> rate select high */
    CHECK(cage.a2[110] & SFP_SC_SOFT_RS0);              /* soft RS written too */
    CHECK(cage.a2[118] & SFP_EXT_SOFT_RS1);
    CHECK(cage.a2[118] & SFP_EXT_POWER_LEVEL_SELECT);   /* level 2 requested */
    CHECK_EQ(S.ddm.temp_mC, 25500);
    put16(&cage.a2[96], 0x1A00);                        /* 26 C, picked up by the next poll */
    run_sfp(SFP_POLL_MS + 1);
    CHECK_EQ(S.ddm.temp_mC, 26000);

    sfp_mgmt_set_tx_disable(&S, true);
    CHECK(cage.tx_disable);
    sfp_mgmt_set_tx_disable(&S, false);
    CHECK(!cage.tx_disable);
    sfp_mgmt_set_rate_policy(&S, SFP_RATE_LOW);
    CHECK(!cage.rs0 && !(cage.a2[110] & SFP_SC_SOFT_RS0));

    cage.present = false;                               /* yank it */
    run_sfp(1);
    CHECK_EQ(S.state, SFP_ST_ABSENT);
    CHECK(cage.tx_disable && !cage.power && !S.have_info);
    CHECK_EQ(S.insertions, 1);
}

static void test_sfp_power_budget(void) {
    memset(&cage, 0, sizeof cage);
    cage_module(0x22, false);                           /* level 3 (2 W), 1G */
    T = 0;
    sfp_mgmt_init(&S, &cage_ops, T);
    cage.present = true;
    run_sfp(SFP_DEBOUNCE_MS + SFP_T_INIT_MS + 10);
    CHECK_EQ(S.state, SFP_ST_DENIED);                   /* class read at level 1, then cut: never READY */
    CHECK(S.power_denied);
    CHECK(cage.tx_disable);
    CHECK(!cage.power);                                 /* load switch OFF while denied */
    CHECK(S.have_info);                                 /* refusal stays visible */
    CHECK(!(cage.a2[118] & SFP_EXT_POWER_LEVEL_SELECT));
    sfp_mgmt_set_power_budget(&S, 2000);
    run_sfp(SFP_T_INIT_MS + 20);
    CHECK_EQ(S.state, SFP_ST_READY);
    CHECK(cage.power);
    CHECK(!S.power_denied && !cage.tx_disable);
    CHECK(!cage.rs0);                                   /* 1G module -> rate low */
    CHECK(cage.a2[118] & SFP_EXT_POWER_LEVEL_SELECT);
}

static void test_sfp_tx_fault_recovery(void) {
    memset(&cage, 0, sizeof cage);
    cage_module(0x00, true);
    T = 0;
    sfp_mgmt_init(&S, &cage_ops, T);
    cage.present = true;
    run_sfp(SFP_DEBOUNCE_MS + SFP_T_INIT_MS + 10);
    CHECK(!cage.tx_disable);
    int e0 = cage.tx_disable_edges;
    for (unsigned k = 0; k < SFP_FAULT_RETRIES; k++) {
        cage.tx_fault = true;
        run_sfp(3);                                     /* pulse >= t_reset, then re-enabled */
        CHECK(!cage.tx_disable);
        run_sfp(SFP_T_INIT_MS + 2);
    }
    CHECK_EQ(cage.tx_disable_edges - e0, 2 * (int)SFP_FAULT_RETRIES);
    cage.tx_fault = true;                               /* one more: give up, latch off */
    run_sfp(2);
    CHECK(cage.tx_disable && S.user_tx_disable);
    CHECK_EQ(S.tx_faults, SFP_FAULT_RETRIES + 1);
}

static void test_sfp_i2c_failure(void) {
    memset(&cage, 0, sizeof cage);
    cage_module(0x00, true);
    T = 0;
    sfp_mgmt_init(&S, &cage_ops, T);
    cage.present = true;
    cage.i2c_fail = true;
    run_sfp(SFP_DEBOUNCE_MS + SFP_T_INIT_MS + SFP_ID_RETRIES * SFP_ID_RETRY_MS + 10);
    CHECK_EQ(S.state, SFP_ST_ERROR);
    CHECK(cage.tx_disable);
    cage.i2c_fail = false;
    run_sfp(SFP_ERROR_RETRY_MS + 10);
    CHECK_EQ(S.state, SFP_ST_READY);
}

/* ------------------------------------------------------------------ fake FPGA board */
static struct {
    bool rail[2], pg_ok, reconfig_low, ready_low, done, bus_rp;
    int  rn_low_edges;                      /* RECONFIG_N driven low (any reason) */
    int  bus_with_core;                     /* bus handed to the RP2040 while CORE (FPGA VCC) was on */
    int  sfp_off_calls, sfp_off_before_core;
    char log[512];
} B;

static void ev(const char *s) { strncat(B.log, s, sizeof(B.log) - strlen(B.log) - 1); }
static void b_rail(void *c, unsigned r, bool on) {
    (void)c; B.rail[r] = on;
    char t[16]; snprintf(t, sizeof t, "R%u%c ", r, on ? '+' : '-'); ev(t);
}
static bool b_pg(void *c) { (void)c; return B.pg_ok && B.rail[0] && B.rail[1]; }
static void b_reconf(void *c, bool low) { (void)c; if (low != B.reconfig_low) ev(low ? "RN- " : "RN+ "); if (low && !B.reconfig_low) B.rn_low_edges++; B.reconfig_low = low; if (low) B.done = false; }
static void b_ready(void *c, bool low) { (void)c; if (low != B.ready_low) ev(low ? "RDY- " : "RDY+ "); B.ready_low = low; if (low) B.done = false; }
static bool b_done(void *c) { (void)c; return B.done; }
static bool b_rdy(void *c) { (void)c; return !B.ready_low; }
static void b_bus(void *c, bool rp) { (void)c; if (rp != B.bus_rp) ev(rp ? "BUS-RP " : "BUS-FPGA "); if (rp && B.rail[1]) B.bus_with_core++; B.bus_rp = rp; }
static void b_sfp_off(void *c) { (void)c; ev("SFP- "); B.sfp_off_calls++; if (B.rail[1]) B.sfp_off_before_core++; }

static const fpga_ctrl_ops_t board_ops = {
    .ctx = NULL, .set_rail = b_rail, .power_good = b_pg, .reconfig_n_low = b_reconf,
    .ready_low = b_ready, .done = b_done, .ready = b_rdy, .flash_bus = b_bus, .pre_core_off = b_sfp_off,
};

static fpga_ctrl_t F;
static void run_fpga(uint32_t ms) { for (uint32_t i = 0; i < ms; i++) fpga_ctrl_poll(&F, ++T); }

static void fpga_setup(void) {
    memset(&B, 0, sizeof B);
    B.pg_ok = true;
    T = 0;
    static const uint16_t settle[2] = { 5, 7 };
    fpga_ctrl_init(&F, &board_ops, 2, settle, T);
    B.log[0] = 0;
}

static void test_fpga_power_sequence(void) {
    fpga_setup();
    fpga_ctrl_power(&F, true);
    run_fpga(1);
    CHECK(B.rail[0] && !B.rail[1]);
    run_fpga(3);
    CHECK(!B.rail[1]);                                  /* AUX settle (5 ms) not over */
    run_fpga(3);
    CHECK(B.rail[1]);
    CHECK(strcmp(B.log, "RDY- R0+ R1+ ") == 0);
    run_fpga(10);
    CHECK_EQ(F.state, FPGA_ST_CONFIGURING);
    B.done = true;
    run_fpga(1);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    CHECK_EQ(F.configs_ok, 1);

    B.log[0] = 0;
    B.pg_ok = false;                                    /* brown-out */
    run_fpga(FPGA_PG_DEBOUNCE_MS + 1);
    CHECK_EQ(F.state, FPGA_ST_FAULT);
    CHECK(strcmp(B.log, "SFP- R1- R0- ") == 0);          /* SFP off first, then reverse order */
    CHECK_EQ(F.power_faults, 1);
    run_fpga(100);
    CHECK_EQ(F.state, FPGA_ST_FAULT);                   /* latched */
    B.pg_ok = true;
    fpga_ctrl_power(&F, true);
    B.done = true;
    run_fpga(30);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
}

static void test_fpga_pg_timeout_and_config_timeout(void) {
    fpga_setup();
    B.pg_ok = false;
    fpga_ctrl_power(&F, true);
    run_fpga(5 + 7 + FPGA_PG_TIMEOUT_MS + 5);
    CHECK_EQ(F.state, FPGA_ST_FAULT);
    CHECK(!B.rail[0] && !B.rail[1]);

    fpga_setup();
    fpga_ctrl_power(&F, true);
    run_fpga(20);
    CHECK_EQ(F.state, FPGA_ST_CONFIGURING);
    run_fpga(FPGA_CONFIG_TIMEOUT_MS + 1);
    CHECK_EQ(F.state, FPGA_ST_CONFIG_FAILED);           /* empty flash */
    B.done = true;                                      /* ... then loaded over JTAG */
    run_fpga(1);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    B.done = false;                                     /* JTAG erase SRAM: not a failure */
    run_fpga(FPGA_CONFIG_TIMEOUT_MS * 2);
    CHECK_EQ(F.state, FPGA_ST_UNCONFIGURED);
}

static uint32_t rn_fall_t, rn_pulse_ms;
static void rnp_reconf(void *c, bool low) {
    if (low && !B.reconfig_low) rn_fall_t = T;
    if (!low && B.reconfig_low) rn_pulse_ms = T - rn_fall_t;
    b_reconf(c, low);
}
static void test_fpga_reconfig_pulse(void) {
    static const fpga_ctrl_ops_t ops = {
        .ctx = NULL, .set_rail = b_rail, .power_good = b_pg, .reconfig_n_low = rnp_reconf,
        .ready_low = b_ready, .done = b_done, .ready = b_rdy, .flash_bus = b_bus };
    memset(&B, 0, sizeof B); B.pg_ok = true; T = 0; rn_pulse_ms = 0;
    static const uint16_t st[2] = { 5, 7 };
    fpga_ctrl_init(&F, &ops, 2, st, T);
    B.log[0] = 0;
    fpga_ctrl_power(&F, true);
    B.done = true;
    run_fpga(20);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    CHECK_EQ(B.rn_low_edges, 0);                         /* power-up never touched RECONFIG_N */
    B.log[0] = 0;
    fpga_ctrl_reconfigure(&F);
    CHECK(B.reconfig_low);
    run_fpga(FPGA_RECONFIG_PULSE_MS + 1);
    CHECK(!B.reconfig_low);
    CHECK(strcmp(B.log, "RN- RN+ ") == 0);
    CHECK_EQ(F.state, FPGA_ST_CONFIGURING);
    /* UG720 Table 4-1 Trecfglw: RECONFIG_N low >= 25 ns (we hold it for whole ms ticks) */
    CHECK_EQ(FPGA_RECONFIG_PULSE_MIN_NS, 25);
    CHECK((uint64_t)FPGA_RECONFIG_PULSE_MS * 1000000u >= FPGA_RECONFIG_PULSE_MIN_NS);
    CHECK(rn_pulse_ms >= 1 && (uint64_t)rn_pulse_ms * 1000000u >= FPGA_RECONFIG_PULSE_MIN_NS);
    B.done = true;
    run_fpga(1);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
}

static void test_fpga_flash_hold_order(void) {
    fpga_setup();
    CHECK(!fpga_ctrl_hold(&F));                         /* refused while unpowered */
    CHECK_EQ(F.state, FPGA_ST_OFF);
    fpga_ctrl_power(&F, true);
    B.done = true;
    run_fpga(20);
    B.log[0] = 0;
    CHECK(!fpga_ctrl_hold(&F));
    /* C3: SFP off, READY held, CORE (VCC) off with AUX still on; RECONFIG_N is never driven */
    CHECK(B.rail[0] && !B.rail[1] && B.ready_low && !B.reconfig_low && !B.bus_rp);
    CHECK(strcmp(B.log, "RDY- SFP- R1- ") == 0);
    CHECK(!fpga_ctrl_rails_good(&F));                   /* SFP load switch must stay off in HOLD */
    run_fpga(1);
    CHECK(!fpga_ctrl_hold(&F));
    run_fpga(FPGA_HOLD_SETTLE_MS);
    CHECK(fpga_ctrl_hold(&F));
    CHECK(B.bus_rp && fpga_ctrl_flash_owned(&F));
    CHECK_EQ(B.bus_with_core, 0);
    run_fpga(200);                                      /* PG is low with CORE off: not a fault */
    CHECK_EQ(F.state, FPGA_ST_HOLD);
    CHECK_EQ(F.power_faults, 0);
    B.log[0] = 0;
    fpga_ctrl_release(&F, true);
    /* bus Hi-Z BEFORE VCC returns; READY still held until PG is debounced after CORE is back */
    CHECK(strcmp(B.log, "BUS-FPGA R1+ ") == 0);
    CHECK_EQ(F.state, FPGA_ST_POWERING);
    run_fpga(1);
    CHECK(B.ready_low);
    run_fpga(7 + FPGA_PG_DEBOUNCE_MS + FPGA_READY_RELEASE_DELAY_MS + 2);   /* CORE settle 7 ms */
    CHECK(!B.ready_low);
    CHECK(strcmp(B.log, "BUS-FPGA R1+ RDY+ ") == 0);
    CHECK_EQ(B.rn_low_edges, 0);
    CHECK_EQ(F.state, FPGA_ST_CONFIGURING);
    B.done = true;
    run_fpga(1);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    CHECK(fpga_ctrl_rails_good(&F));                    /* previous power state restored */

    /* power-off while holding hands the bus back first */
    fpga_ctrl_hold(&F);
    run_fpga(FPGA_HOLD_SETTLE_MS + 1);
    CHECK(B.bus_rp);
    B.log[0] = 0;
    fpga_ctrl_power(&F, false);
    CHECK(strncmp(B.log, "BUS-FPGA ", 9) == 0);
    CHECK(!B.rail[0] && !B.rail[1]);

    /* a reconfigure request while holding takes the same restore path (no RECONFIG_N pulse needed) */
    fpga_ctrl_power(&F, true);
    run_fpga(30);
    fpga_ctrl_hold(&F);
    run_fpga(FPGA_HOLD_SETTLE_MS + 1);
    CHECK(fpga_ctrl_reconfigure(&F));
    CHECK(!B.bus_rp && B.rail[1]);
    CHECK_EQ(F.state, FPGA_ST_POWERING);
}

/* ---- Task 3: C3 sequencing hardening ---- */
static void test_ready_held_low_until_pg(void) {
    fpga_setup();
    B.pg_ok = false;
    fpga_ctrl_power(&F, true);
    CHECK(B.ready_low);                                   /* READY low before any rail moves */
    CHECK(strncmp(B.log, "RDY- ", 5) == 0);
    run_fpga(40);                                         /* rails up, PG still low */
    CHECK(B.rail[0] && B.rail[1] && B.ready_low);
    CHECK_EQ(F.state, FPGA_ST_POWERING);
    B.pg_ok = true;
    uint32_t t_pg = T;
    run_fpga(FPGA_PG_DEBOUNCE_MS + FPGA_READY_RELEASE_DELAY_MS - 1);
    CHECK(B.ready_low);                                   /* debounce + 1 ms not yet elapsed */
    run_fpga(2);
    CHECK(!B.ready_low);
    CHECK_EQ(F.state, FPGA_ST_CONFIGURING);
    CHECK(T - t_pg >= FPGA_PG_DEBOUNCE_MS + FPGA_READY_RELEASE_DELAY_MS);
    run_fpga(50);
    int n = 0;
    for (const char *p = B.log; (p = strstr(p, "RDY+")) != NULL; p++) n++;
    CHECK_EQ(n, 1);                                       /* released exactly once */
    CHECK(strcmp(B.log, "RDY- R0+ R1+ RDY+ ") == 0);
}

/* UG720 s4.1 / UG984 Table 3-1: RECONFIG_N must stay high (pulled up, pin Hi-Z) from power-up on. */
static void test_reconfig_n_never_driven_at_powerup(void) {
    fpga_setup();
    fpga_ctrl_power(&F, true);
    B.done = true;
    run_fpga(60);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    CHECK_EQ(B.rn_low_edges, 0);
    CHECK(strstr(B.log, "RN") == NULL);
    B.pg_ok = false;                                      /* fault + recovery power-up: same */
    run_fpga(5);
    B.pg_ok = true;
    fpga_ctrl_power(&F, true);
    run_fpga(60);
    CHECK_EQ(B.rn_low_edges, 0);
}

static struct { uint32_t t; unsigned rail; bool on; } rl[8];
static unsigned rln;
static void rl_rail(void *c, unsigned r, bool on) { (void)c; B.rail[r] = on; if (rln < 8) { rl[rln].t = T; rl[rln].rail = r; rl[rln].on = on; rln++; } }

static void b_prerelease(void *c) { (void)c; ev("LS "); }
static void test_lane_sel_before_reconfig_release(void) {
    static const fpga_ctrl_ops_t ops = {
        .ctx = NULL, .set_rail = b_rail, .power_good = b_pg, .reconfig_n_low = b_reconf,
        .ready_low = b_ready, .done = b_done, .ready = b_rdy, .flash_bus = b_bus,
        .pre_release = b_prerelease };
    memset(&B, 0, sizeof B); B.pg_ok = true; T = 0;
    static const uint16_t settle[2] = { 5, 7 };
    fpga_ctrl_init(&F, &ops, 2, settle, T);
    B.log[0] = 0;
    fpga_ctrl_power(&F, true);
    run_fpga(40);
    CHECK(strcmp(B.log, "RDY- R0+ R1+ LS RDY+ ") == 0);    /* USB_LANE_SEL driven, THEN READY released */
}

static void test_rail_order_and_settle(void) {
    static const fpga_ctrl_ops_t ops = {
        .ctx = NULL, .set_rail = rl_rail, .power_good = b_pg, .reconfig_n_low = b_reconf,
        .ready_low = b_ready, .done = b_done, .ready = b_rdy, .flash_bus = b_bus };
    memset(&B, 0, sizeof B); B.pg_ok = true; T = 0; rln = 0;
    static const uint16_t settle[2] = { 5, 5 };
    fpga_ctrl_init(&F, &ops, 2, settle, T);
    rln = 0;                                              /* ignore the init-time all-off */
    fpga_ctrl_power(&F, true);
    fpga_ctrl_poll(&F, T);                                /* t = 0 */
    run_fpga(20);
    CHECK_EQ(rln, 2);
    CHECK(rl[0].t == 0 && rl[0].rail == 0 && rl[0].on);   /* AUX */
    CHECK(rl[1].t == 5 && rl[1].rail == 1 && rl[1].on);   /* CORE after 5 ms settle */
    fpga_ctrl_power(&F, false);
    CHECK_EQ(rln, 4);
    CHECK(rl[2].rail == 1 && !rl[2].on);                  /* reverse order */
    CHECK(rl[3].rail == 0 && !rl[3].on);
}

static void test_pg_glitch_debounced(void) {
    fpga_setup();
    fpga_ctrl_power(&F, true);
    B.done = true;
    run_fpga(30);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    B.pg_ok = false; run_fpga(1); B.pg_ok = true;          /* 1 ms glitch */
    run_fpga(5);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    CHECK_EQ(F.power_faults, 0);
    B.log[0] = 0;
    B.pg_ok = false; run_fpga(3);                          /* 3 ms: real fault */
    CHECK_EQ(F.state, FPGA_ST_FAULT);
    CHECK_EQ(F.power_faults, 1);
    CHECK(strstr(B.log, "R1- R0- ") != NULL);
}

/* PG that is already high (stale / tied high) when the last rail is enabled must not release RECONFIG_N
 * before it has been stable for the debounce window AFTER that enable. */
static bool pg_const_high(void *c) { (void)c; return true; }
static uint32_t core_on_t, release_t;
static void pgd_rail(void *c, unsigned r, bool on) { (void)c; B.rail[r] = on; if (r == 1 && on) core_on_t = T; }
static void pgd_ready(void *c, bool low) { (void)c; if (B.ready_low && !low) release_t = T; B.ready_low = low; }

static void test_pg_debounce_tied_to_last_rail_enable(void) {
    static const fpga_ctrl_ops_t ops = {
        .ctx = NULL, .set_rail = pgd_rail, .power_good = pg_const_high, .reconfig_n_low = b_reconf,
        .ready_low = pgd_ready, .done = b_done, .ready = b_rdy, .flash_bus = b_bus };
    memset(&B, 0, sizeof B); T = 0; core_on_t = release_t = 0;
    static const uint16_t settle[2] = { 5, 1 };           /* CORE settles in less than the debounce */
    fpga_ctrl_init(&F, &ops, 2, settle, T);
    fpga_ctrl_power(&F, true);
    run_fpga(40);
    CHECK(core_on_t > 0);
    CHECK(release_t > 0);
    CHECK(release_t - core_on_t >= FPGA_PG_DEBOUNCE_MS + FPGA_READY_RELEASE_DELAY_MS);  /* old code: released 1 ms after CORE */

    /* PG glitching low right after CORE restarts the window */
    memset(&B, 0, sizeof B); T = 0; core_on_t = release_t = 0;
    static bool glitch_pg;
    glitch_pg = true;
    static const fpga_ctrl_ops_t ops2 = {
        .ctx = NULL, .set_rail = pgd_rail, .power_good = b_pg, .reconfig_n_low = b_reconf,
        .ready_low = pgd_ready, .done = b_done, .ready = b_rdy, .flash_bus = b_bus };
    B.pg_ok = true;
    fpga_ctrl_init(&F, &ops2, 2, settle, T);
    fpga_ctrl_power(&F, true);
    run_fpga(7);                                           /* CORE enabled at 5; PG follows the rails */
    CHECK(B.rail[1]);
    CHECK(B.ready_low);
    B.pg_ok = false; run_fpga(1); B.pg_ok = true;          /* 1 ms dip: window restarts */
    uint32_t dip = T;
    run_fpga(40);
    CHECK(release_t >= dip + FPGA_PG_DEBOUNCE_MS + FPGA_READY_RELEASE_DELAY_MS);
    (void)glitch_pg;
}

static uint8_t resp[FRAME_MAX_LEN];
static void cap_resp(void *c, const uint8_t *d, size_t n) { (void)c; memcpy(resp, d, n); }

static void test_reconfig_refused_when_not_powered(void) {
    fpga_setup();
    mgmt_if_t m; mgmt_if_init(&m);
    m.fpga = &F;
    m.out = cap_resp;
    uint8_t fr[32];
    size_t n = frame_encode(fr, sizeof fr, MGMT_CMD_FPGA_RECONFIG, 1, 0, NULL, 0);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(resp[4], MGMT_ST_BUSY);                       /* OFF */
    CHECK_EQ(F.state, FPGA_ST_OFF);
    fpga_ctrl_power(&F, true);
    n = frame_encode(fr, sizeof fr, MGMT_CMD_FPGA_RECONFIG, 2, 0, NULL, 0);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(resp[4], MGMT_ST_BUSY);                       /* POWERING */
    B.pg_ok = false;
    run_fpga(5 + 7 + FPGA_PG_TIMEOUT_MS + 5);
    CHECK_EQ(F.state, FPGA_ST_FAULT);
    n = frame_encode(fr, sizeof fr, MGMT_CMD_FPGA_RECONFIG, 3, 0, NULL, 0);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(resp[4], MGMT_ST_BUSY);                       /* FAULT */
    CHECK_EQ(F.state, FPGA_ST_FAULT);
    B.pg_ok = true;
    fpga_ctrl_power(&F, true);
    B.done = true;
    run_fpga(30);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    n = frame_encode(fr, sizeof fr, MGMT_CMD_FPGA_RECONFIG, 4, 0, NULL, 0);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(resp[4], MGMT_ST_OK);                         /* running: accepted */
    CHECK_EQ(F.state, FPGA_ST_CONFIGURING);
}

static void test_rails_good_gate(void) {
    fpga_setup();
    CHECK(!fpga_ctrl_rails_good(&F));                      /* OFF */
    fpga_ctrl_power(&F, true);
    run_fpga(2);
    CHECK_EQ(F.state, FPGA_ST_POWERING);
    CHECK(!fpga_ctrl_rails_good(&F));
    B.done = true;
    run_fpga(30);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    CHECK(fpga_ctrl_rails_good(&F));
    fpga_ctrl_hold(&F);
    CHECK(!fpga_ctrl_rails_good(&F));                      /* HOLD: CORE is off, SFP stays off */
    fpga_ctrl_release(&F, false);
    CHECK(!fpga_ctrl_rails_good(&F));                      /* POWERING again */
    run_fpga(30);
    B.done = true;
    run_fpga(1);
    CHECK(fpga_ctrl_rails_good(&F));                       /* back to RUNNING */
    B.pg_ok = false;
    run_fpga(5);
    CHECK_EQ(F.state, FPGA_ST_FAULT);
    CHECK(!fpga_ctrl_rails_good(&F));
}

/* ------------------------------------------------------------------ UARTBone */
static struct { uint8_t tx[64]; size_t txn; uint8_t rx[64]; size_t rxn, rxpos; uint32_t ms; bool silent; } U;
static void u_write(void *c, const uint8_t *b, size_t n) {
    (void)c;
    memcpy(U.tx + U.txn, b, n);
    U.txn += n;
    if (!U.silent && U.tx[0] == UARTBONE_CMD_READ_INCR && U.txn >= 6) {   /* gateware answers */
        uint32_t cnt = U.tx[1];
        for (uint32_t i = 0; i < cnt; i++) {
            uint32_t w = 0xA0000000u + i;
            U.rx[U.rxn++] = (uint8_t)(w >> 24); U.rx[U.rxn++] = (uint8_t)(w >> 16);
            U.rx[U.rxn++] = (uint8_t)(w >> 8);  U.rx[U.rxn++] = (uint8_t)w;
        }
    }
}
static size_t u_read(void *c, uint8_t *b, size_t n) {
    (void)c;
    size_t k = 0;
    if (U.rxpos < U.rxn) b[k++] = U.rx[U.rxpos++];   /* trickle one byte per call */
    (void)n;
    return k;
}
static uint32_t u_ms(void *c) { (void)c; return U.ms++; }

static void test_uartbone(void) {
    uint8_t b[64];
    CHECK_EQ(uartbone_encode_read(b, sizeof b, 0x00000004, 1, true), 6);
    static const uint8_t r[6] = { 0x02, 0x01, 0x00, 0x00, 0x00, 0x01 };   /* word address 1 */
    CHECK(memcmp(b, r, 6) == 0);
    uint32_t w[2] = { 0x12345678u, 0xCAFEF00Du };
    CHECK_EQ(uartbone_encode_write(b, sizeof b, 0xF0000800u, w, 2, false), 14);
    static const uint8_t wr[14] = { 0x03, 0x02, 0x3C, 0x00, 0x02, 0x00,
                                    0x12, 0x34, 0x56, 0x78, 0xCA, 0xFE, 0xF0, 0x0D };
    CHECK(memcmp(b, wr, 14) == 0);
    CHECK_EQ(uartbone_encode_read(b, 5, 0, 1, true), 0);

    fpga_link_ops_t ops = { .ctx = NULL, .write = u_write, .read = u_read, .millis = u_ms, .yield = NULL };
    fpga_link_t l;
    fpga_link_init(&l, &ops);
    memset(&U, 0, sizeof U);
    uint32_t got[3];
    CHECK_EQ(fpga_link_read(&l, 0x100, got, 3), 0);
    CHECK(got[0] == 0xA0000000u && got[2] == 0xA0000002u);
    memset(&U, 0, sizeof U);
    U.silent = true;                                    /* no FPGA / no gateware */
    CHECK_EQ(fpga_link_read(&l, 0x100, got, 1), -1);
    CHECK_EQ(l.timeouts, 1);
}

/* ------------------------------------------------------------------ console + log */
static char conbuf[8192];
static size_t conn;
static void con_write(void *ctx, const char *s, size_t n) {
    (void)ctx;
    if (conn + n < sizeof conbuf) { memcpy(conbuf + conn, s, n); conn += n; conbuf[conn] = 0; }
}
static uint32_t fake_ms(void) { return 1234; }

static void test_console_and_log(void) {
    memset(&cage, 0, sizeof cage);
    cage_module(0x02, true);
    T = 0;
    sfp_mgmt_init(&S, &cage_ops, T);
    cage.present = true;
    run_sfp(SFP_DEBOUNCE_MS + SFP_T_INIT_MS + 10);
    fpga_setup();

    console_t c;
    memset(&c, 0, sizeof c);
    console_init(&c);
    c.write = con_write;
    c.sfp = &S;
    c.fpga = &F;
    c.build_id = "test";
    conn = 0;
    console_input(&c, "help\r", 5);
    CHECK(strstr(conbuf, "sfp tx on|off") != NULL);
    conn = 0;
    console_input(&c, "sfp\r\n", 5);
    CHECK(strstr(conbuf, "ACME OPTICS SFP-10G-SR") != NULL);
    CHECK(strstr(conbuf, "temp 25.5 C") != NULL);
    conn = 0;
    console_input(&c, "status\r", 7);
    CHECK(strstr(conbuf, "fpga: off") != NULL && strstr(conbuf, "sfp:  ready") != NULL);
    conn = 0;
    console_input(&c, "sfp tx off\r", 11);
    CHECK(cage.tx_disable);
    console_input(&c, "frobnicate\r", 11);
    CHECK(strstr(conbuf, "unknown command 'frobnicate'") != NULL);
    console_input(&c, "bootx\x7fsel\r", 11);           /* line editing */
    CHECK_EQ(c.pending_reboot, MGMT_REBOOT_BOOTSEL);

    log_init(fake_ms);
    for (int i = 0; i < 200; i++) log_printf("line %d of a fairly long log message to wrap the ring", i);
    char out[LOG_RING_SIZE + 64];
    size_t n = log_drain(out, sizeof out);
    CHECK_EQ(n, LOG_RING_SIZE);
    CHECK(log_dropped() > 0);
    CHECK_EQ(log_drain(out, sizeof out), 0);
    log_replay();
    CHECK_EQ(log_drain(out, sizeof out), LOG_RING_SIZE);
    log_printf("x");
    n = log_drain(out, sizeof out);
    out[n] = 0;
    CHECK(strcmp(out, "[    1.234] x\r\n") == 0);
}

/* mgmt_if SFP / FPGA status plumbing (layout the host tool decodes) */
static uint8_t last_resp[FRAME_MAX_LEN];
static size_t last_n;
static void grab(void *ctx, const uint8_t *d, size_t n) { (void)ctx; memcpy(last_resp, d, n); last_n = n; }

static void test_mgmt_status_layouts(void) {
    memset(&cage, 0, sizeof cage);
    cage_module(0x02, true);
    T = 0;
    sfp_mgmt_init(&S, &cage_ops, T);
    cage.present = true;
    run_sfp(SFP_DEBOUNCE_MS + SFP_T_INIT_MS + 10);
    mgmt_if_t m;
    mgmt_if_init(&m);
    m.out = grab;
    m.sfp = &S;
    uint8_t fr[64];
    size_t n = frame_encode(fr, sizeof fr, MGMT_CMD_SFP_STATUS, 5, 0, NULL, 0);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last_n, FRAME_HDR_LEN + sizeof(mgmt_sfp_status_t) + FRAME_CRC_LEN);
    mgmt_sfp_status_t st;
    memcpy(&st, last_resp + FRAME_HDR_LEN, sizeof st);
    CHECK_EQ(st.state, SFP_ST_READY);
    CHECK(st.flags & MGMT_SFP_F_10G);
    CHECK_EQ(st.temp_mC, 25500);
    CHECK(memcmp(st.vendor, "ACME OPTICS", 11) == 0);
    uint8_t rd[3] = { 0x50, 20, 11 };
    n = frame_encode(fr, sizeof fr, MGMT_CMD_SFP_READ, 6, 0, rd, 3);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK(memcmp(last_resp + FRAME_HDR_LEN, "ACME OPTICS", 11) == 0);
    uint8_t ctl[4] = { 1, 0xFF, 0, 0 };
    n = frame_encode(fr, sizeof fr, MGMT_CMD_SFP_CTRL, 7, 0, ctl, 4);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last_resp[4], MGMT_ST_OK);
    CHECK(cage.tx_disable);
}

int main(void) {
    printf("=== SFP management, FPGA control, side channel, console ===\n");
    RUN(test_sfp_insert_remove);
    RUN(test_sfp_power_budget);
    RUN(test_sfp_tx_fault_recovery);
    RUN(test_sfp_i2c_failure);
    RUN(test_fpga_power_sequence);
    RUN(test_fpga_pg_timeout_and_config_timeout);
    RUN(test_fpga_reconfig_pulse);
    RUN(test_fpga_flash_hold_order);
    RUN(test_ready_held_low_until_pg);
    RUN(test_reconfig_n_never_driven_at_powerup);
    RUN(test_lane_sel_before_reconfig_release);
    RUN(test_rail_order_and_settle);
    RUN(test_pg_glitch_debounced);
    RUN(test_pg_debounce_tied_to_last_rail_enable);
    RUN(test_reconfig_refused_when_not_powered);
    RUN(test_rails_good_gate);
    RUN(test_uartbone);
    RUN(test_console_and_log);
    RUN(test_mgmt_status_layouts);
    UNIT_END("test_mgmt");
}
