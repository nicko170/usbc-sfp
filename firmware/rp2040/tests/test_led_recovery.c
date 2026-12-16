/* Host tests: LED policy table, watchdog safe-mode decision, safe-mode refusals (Task 8).
 * MIT License */
#include "console.h"
#include "frame.h"
#include "led_policy.h"
#include "mgmt_if.h"
#include "mgmt_proto.h"
#include "recovery.h"
#include "unit.h"

#include <string.h>

static const struct {
    const char *name;
    fpga_state_t f; sfp_state_t s; bool los; sfp_deny_t deny; hb_state_t hb;
    uint32_t t; bool status, link;
    bool check_status, check_link;
} tbl[] = {
    /* ---- LED_STATUS ---- */
    { "fault 8Hz on",      FPGA_ST_FAULT, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 0,   1, 0, 1, 0 },
    { "fault 8Hz off",     FPGA_ST_FAULT, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 62,  0, 0, 1, 0 },
    { "fault 8Hz on2",     FPGA_ST_FAULT, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 124, 1, 0, 1, 0 },
    { "hold 4Hz on",       FPGA_ST_HOLD,  SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 100, 1, 0, 1, 0 },
    { "hold 4Hz off",      FPGA_ST_HOLD,  SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 125, 0, 0, 1, 0 },
    { "cfgfail 2Hz on",    FPGA_ST_CONFIG_FAILED, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 249, 1, 0, 1, 0 },
    { "cfgfail 2Hz off",   FPGA_ST_CONFIG_FAILED, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 250, 0, 0, 1, 0 },
    { "running solid a",   FPGA_ST_RUNNING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_UP, 0,    1, 0, 1, 0 },
    { "running solid b",   FPGA_ST_RUNNING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_UP, 777,  1, 0, 1, 0 },
    { "off blip on",       FPGA_ST_OFF, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 2010,   1, 0, 1, 0 },
    { "off blip off",      FPGA_ST_OFF, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 2050,   0, 0, 1, 0 },
    { "configuring 1Hz a", FPGA_ST_CONFIGURING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 100, 1, 0, 1, 0 },
    { "configuring 1Hz b", FPGA_ST_CONFIGURING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_DOWN, 600, 0, 0, 1, 0 },
    { "wrongid t0",        FPGA_ST_RUNNING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_WRONG_ID, 0,   1, 0, 1, 0 },
    { "wrongid t100",      FPGA_ST_RUNNING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_WRONG_ID, 100, 0, 0, 1, 0 },
    { "wrongid t200",      FPGA_ST_RUNNING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_WRONG_ID, 200, 1, 0, 1, 0 },
    { "wrongid t300",      FPGA_ST_RUNNING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_WRONG_ID, 300, 0, 0, 1, 0 },
    { "wrongid t500",      FPGA_ST_RUNNING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_WRONG_ID, 500, 0, 0, 1, 0 },
    { "wrongid t1000",     FPGA_ST_RUNNING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_WRONG_ID, 1000, 1, 0, 1, 0 },
    /* ---- LED_LINK ---- */
    { "link ready solid",  FPGA_ST_RUNNING, SFP_ST_READY, 0, SFP_DENY_NONE, HB_UP, 123,  1, 1, 0, 1 },
    { "link los 1Hz on",   FPGA_ST_RUNNING, SFP_ST_READY, 1, SFP_DENY_NONE, HB_UP, 100,  1, 1, 0, 1 },
    { "link los 1Hz off",  FPGA_ST_RUNNING, SFP_ST_READY, 1, SFP_DENY_NONE, HB_UP, 600,  1, 0, 0, 1 },
    { "host-power t0",     FPGA_ST_RUNNING, SFP_ST_READY, 0, SFP_DENY_HOST_POWER, HB_UP, 0,   1, 1, 0, 1 },
    { "host-power t150",   FPGA_ST_RUNNING, SFP_ST_READY, 0, SFP_DENY_HOST_POWER, HB_UP, 150, 1, 0, 0, 1 },
    { "host-power t300",   FPGA_ST_RUNNING, SFP_ST_READY, 0, SFP_DENY_HOST_POWER, HB_UP, 300, 1, 1, 0, 1 },
    { "host-power t450",   FPGA_ST_RUNNING, SFP_ST_READY, 0, SFP_DENY_HOST_POWER, HB_UP, 450, 1, 0, 0, 1 },
    { "host-power t600",   FPGA_ST_RUNNING, SFP_ST_READY, 0, SFP_DENY_HOST_POWER, HB_UP, 600, 1, 1, 0, 1 },
    { "host-power t1000",  FPGA_ST_RUNNING, SFP_ST_READY, 0, SFP_DENY_HOST_POWER, HB_UP, 1000, 1, 0, 0, 1 },
    { "module-power 8Hz",  FPGA_ST_RUNNING, SFP_ST_READY, 0, SFP_DENY_MODULE_POWER, HB_UP, 0,  1, 1, 0, 1 },
    { "module-power 8Hz b",FPGA_ST_RUNNING, SFP_ST_READY, 0, SFP_DENY_MODULE_POWER, HB_UP, 62, 1, 0, 0, 1 },
    { "sfp error 8Hz",     FPGA_ST_RUNNING, SFP_ST_ERROR, 0, SFP_DENY_MODULE_UNREADABLE, HB_UP, 62, 1, 0, 0, 1 },
    { "sfp absent off",    FPGA_ST_RUNNING, SFP_ST_ABSENT, 0, SFP_DENY_NONE, HB_UP, 0,   1, 0, 0, 1 },
    { "rails-down no blink", FPGA_ST_OFF, SFP_ST_ABSENT, 0, SFP_DENY_RAILS_DOWN, HB_DOWN, 62, 0, 0, 0, 1 },
};

static void test_led_table(void) {
    for (unsigned i = 0; i < sizeof tbl / sizeof tbl[0]; i++) {
        led_out_t o = led_policy(tbl[i].f, tbl[i].s, tbl[i].los, tbl[i].deny, tbl[i].hb, tbl[i].t);
        if (tbl[i].check_status && o.status != tbl[i].status) fprintf(stderr, "status mismatch: %s\n", tbl[i].name);
        if (tbl[i].check_link && o.link != tbl[i].link) fprintf(stderr, "link mismatch: %s\n", tbl[i].name);
        if (tbl[i].check_status) CHECK_EQ(o.status, tbl[i].status);
        if (tbl[i].check_link) CHECK_EQ(o.link, tbl[i].link);
    }
    /* safe mode: distinct 2.5 Hz status blink */
    CHECK(led_status_safe(0) && !led_status_safe(200) && led_status_safe(400));
}

static void test_safe_mode_after_three_wd(void) {
    uint32_t cnt = 0, win = 0;
    CHECK_EQ(recovery_decide(RST_POWER_ON, &cnt, &win, 0), BOOT_NORMAL);
    CHECK_EQ(recovery_decide(RST_WATCHDOG, &cnt, &win, 5), BOOT_NORMAL);
    CHECK_EQ(recovery_decide(RST_WATCHDOG, &cnt, &win, 20), BOOT_NORMAL);
    CHECK_EQ(recovery_decide(RST_WATCHDOG, &cnt, &win, 40), BOOT_SAFE);        /* third within 60 s */
    CHECK_EQ(recovery_decide(RST_WATCHDOG, &cnt, &win, 45), BOOT_SAFE);        /* stays safe */
    /* a deliberate soft reboot (REBOOT 0) leaves safe mode */
    CHECK_EQ(recovery_decide(RST_SOFT, &cnt, &win, 50), BOOT_NORMAL);
    CHECK_EQ(cnt, 0);
    /* power-on clears the streak */
    recovery_decide(RST_WATCHDOG, &cnt, &win, 100);
    recovery_decide(RST_WATCHDOG, &cnt, &win, 101);
    CHECK_EQ(recovery_decide(RST_POWER_ON, &cnt, &win, 0), BOOT_NORMAL);
    CHECK_EQ(cnt, 0);
    CHECK_EQ(recovery_decide(RST_WATCHDOG, &cnt, &win, 1), BOOT_NORMAL);
    CHECK_EQ(recovery_decide(RST_WATCHDOG, &cnt, &win, 2), BOOT_NORMAL);
    /* resets spaced more than the window apart never accumulate */
    cnt = 0; win = 0;
    uint32_t t = 0;
    for (int i = 0; i < 10; i++) {
        t += 61;
        CHECK_EQ(recovery_decide(RST_WATCHDOG, &cnt, &win, t), BOOT_NORMAL);
    }
    /* exactly the window apart still counts as inside it (<= 60 s) */
    cnt = 0; win = 0;
    recovery_decide(RST_WATCHDOG, &cnt, &win, 1000);
    recovery_decide(RST_WATCHDOG, &cnt, &win, 1030);
    CHECK_EQ(recovery_decide(RST_WATCHDOG, &cnt, &win, 1060), BOOT_SAFE);
}

static uint8_t last[FRAME_MAX_LEN];
static void grab(void *c, const uint8_t *d, size_t n) { (void)c; memcpy(last, d, n); }

static bool nul_flag;
static void s_rail(void *c, unsigned r, bool on) { (void)c; (void)r; (void)on; nul_flag = true; }
static bool s_pg(void *c) { (void)c; return true; }
static void s_rc(void *c, bool low) { (void)c; (void)low; }
static bool s_done(void *c) { (void)c; return false; }
static void s_bus(void *c, bool o) { (void)c; (void)o; }

static void test_safe_mode_refuses_power(void) {
    fpga_ctrl_ops_t ops = { .set_rail = s_rail, .power_good = s_pg, .reconfig_n_low = s_rc, .ready_low = s_rc,
                            .done = s_done, .ready = s_done, .flash_bus = s_bus };
    fpga_ctrl_t f;
    static const uint16_t settle[2] = { 5, 5 };
    fpga_ctrl_init(&f, &ops, 2, settle, 0);
    nul_flag = false;
    mgmt_if_t m;
    mgmt_if_init(&m);
    m.out = grab;
    m.fpga = &f;
    m.safe_mode = true;
    uint8_t fr[32], one = 1, zero = 0;
    size_t n = frame_encode(fr, sizeof fr, MGMT_CMD_FPGA_POWER, 1, 0, &one, 1);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last[2], MGMT_CMD_FPGA_POWER | 0x80);
    CHECK_EQ(last[4], MGMT_ST_BUSY);
    CHECK_EQ(f.state, FPGA_ST_OFF);
    CHECK(!nul_flag);
    n = frame_encode(fr, sizeof fr, MGMT_CMD_FPGA_RECONFIG, 2, 0, NULL, 0);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last[4], MGMT_ST_BUSY);
    uint8_t sc[4] = { 0, 0xFF, 0, 0 };
    sfp_mgmt_t dummy; memset(&dummy, 0, sizeof dummy);
    m.sfp = &dummy;
    n = frame_encode(fr, sizeof fr, MGMT_CMD_SFP_CTRL, 3, 0, sc, 4);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last[4], MGMT_ST_BUSY);
    /* INFO reports safe mode in reserved bit 0 */
    n = frame_encode(fr, sizeof fr, MGMT_CMD_INFO, 4, 0, NULL, 0);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last[4], MGMT_ST_OK);
    mgmt_info_t info; memcpy(&info, last + FRAME_HDR_LEN, sizeof info);
    CHECK(info.reserved & 1);
    /* REBOOT 0 is accepted and is the way out */
    n = frame_encode(fr, sizeof fr, MGMT_CMD_REBOOT, 5, 0, &zero, 1);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last[4], MGMT_ST_OK);
    CHECK_EQ(m.pending_reboot, MGMT_REBOOT_APP);
    /* outside safe mode the same request is accepted */
    m.safe_mode = false;
    n = frame_encode(fr, sizeof fr, MGMT_CMD_FPGA_POWER, 6, 0, &one, 1);
    mgmt_if_feed(&m, fr, n, 0);
    CHECK_EQ(last[4], MGMT_ST_OK);
    CHECK_EQ(f.state, FPGA_ST_POWERING);
}

static char outbuf[512];
static size_t outn;
static void cwrite(void *c, const char *s, size_t n) { (void)c; if (outn + n < sizeof outbuf) { memcpy(outbuf + outn, s, n); outn += n; outbuf[outn] = 0; } }

static void test_console_safe_mode(void) {
    fpga_ctrl_ops_t ops = { .set_rail = s_rail, .power_good = s_pg, .reconfig_n_low = s_rc, .ready_low = s_rc,
                            .done = s_done, .ready = s_done, .flash_bus = s_bus };
    fpga_ctrl_t f;
    fpga_ctrl_init(&f, &ops, 2, NULL, 0);
    console_t c;
    console_init(&c);
    c.write = cwrite;
    c.fpga = &f;
    c.safe_mode = true;
    char line[] = "fpga power on";
    outn = 0; outbuf[0] = 0;
    console_exec(&c, line);
    CHECK_EQ(f.state, FPGA_ST_OFF);
    CHECK(strstr(outbuf, "safe mode") != NULL);
    char rb[] = "reboot";
    console_exec(&c, rb);
    CHECK_EQ(c.pending_reboot, MGMT_REBOOT_APP);
}

int main(void) {
    RUN(test_led_table);
    RUN(test_safe_mode_after_three_wd);
    RUN(test_safe_mode_refuses_power);
    RUN(test_console_safe_mode);
    UNIT_END("test_led_recovery");
}
