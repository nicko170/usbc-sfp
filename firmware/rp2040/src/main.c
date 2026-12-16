/* OpenSFP-USB rev2 — RP2040 management MCU firmware.
 *
 * Single cooperative main loop (no RTOS). USB (TinyUSB) composite device:
 *   DirtyJTAG probe for the GW5AT-15 (openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0xf1a5),
 *   CDC console/log, CDC <-> FPGA UART bridge (LiteX UARTBone), management vendor interface
 *   (FPGA config-flash update, FPGA/SFP control + status), pico-sdk reset interface (picotool).
 * Subsystems: sfp_mgmt (SFF-8472), fpga_ctrl (power sequencing, READY hold / RECONFIG_N pulse / DONE, flash
 * ownership), fpga_link (UARTBone), flash_update (SPI NOR).
 * MIT License
 */
#include "board_pins.h"
#include "console.h"
#include "djtag.h"
#include "flash_update.h"
#include "fpga_ctrl.h"
#include "fpga_heartbeat.h"
#include "fpga_link.h"
#include "fw_config.h"
#include "hal_rp2040.h"
#include "led_policy.h"
#include "log.h"
#include "mgmt_if.h"
#include "recovery.h"
#include "sfp_mgmt.h"
#include "usb_descriptors.h"
#include "usbc_power.h"

#include "pico/binary_info.h"
#include "pico/stdlib.h"
#include "pico/unique_id.h"
#include "tusb.h"
#include <string.h>

#ifndef MGMT_BUILD_ID
#define MGMT_BUILD_ID "dev"
#endif

#define LINK_POLL_MS          1000u
#define POWER_POLL_MS         100u

static struct {
    jtag_core_t    jtag;
    djtag_t        dj;
    sfp_mgmt_t     sfp;
    fpga_ctrl_t    fpga;
    fpga_link_t    link;
    flash_update_t flash;
    mgmt_if_t      mgmt;
    usbc_power_t   power;
    uint32_t       power_next;
    bool           lane_sel;
    bool           safe_mode;     /* BOOT_SAFE: repeated watchdog resets; FPGA + SFP stay off */
    uint32_t       run_base_s;    /* persisted runtime clock (watchdog scratch[2]) */
    uint32_t       run_next_ms;
    sfp_deny_t     last_deny;
    console_t      con;
    fpga_heartbeat_t hb;
    hb_state_t     hb_logged;
    uint8_t        uid[8];
    uint32_t       link_next;
    bool           console_was_connected;
    bool           bridge_open;
    mgmt_reboot_t  reboot;
    uint32_t       reboot_at;
} g;

/* ---------------------------------------------------------------- USB write helpers */
static void vendor_write_all(uint8_t idx, const uint8_t *p, size_t n) {
    uint32_t t0 = hal_millis();
    while (n && tud_vendor_n_mounted(idx)) {
        uint32_t k = tud_vendor_n_write(idx, p, (uint32_t)n);
        p += k;
        n -= k;
        tud_vendor_n_write_flush(idx);
        if (n) {
            tud_task();
            if (hal_millis() - t0 > 1000u) return;   /* host stopped reading */
        }
    }
}

static void djtag_out(void *ctx, const uint8_t *data, size_t len) {
    (void)ctx;
    vendor_write_all(VENDOR_IDX_JTAG, data, len);
}

static void mgmt_out(void *ctx, const uint8_t *data, size_t len) {
    (void)ctx;
    vendor_write_all(VENDOR_IDX_MGMT, data, len);
}

static void console_write(void *ctx, const char *s, size_t n) {
    (void)ctx;
    if (!tud_cdc_n_connected(CDC_IDX_CONSOLE)) return;   /* never block on a closed terminal */
    uint32_t t0 = hal_millis();
    while (n) {
        uint32_t k = tud_cdc_n_write(CDC_IDX_CONSOLE, s, (uint32_t)n);
        s += k;
        n -= k;
        tud_cdc_n_write_flush(CDC_IDX_CONSOLE);
        if (n) {
            tud_task();
            if (hal_millis() - t0 > 200u || !tud_cdc_n_connected(CDC_IDX_CONSOLE)) return;
        }
    }
}

static void djtag_bootloader(void *ctx) {
    (void)ctx;
    g.reboot = MGMT_REBOOT_BOOTSEL;
    g.reboot_at = hal_millis() + 50u;
}

static bool link_available(void *ctx) {
    (void)ctx;
    return !g.bridge_open;
}

/* ---------------------------------------------------------------- USB-C power policy */
/* Every POWER_POLL_MS: sample CC1/CC2, derive the SFP budget, hand it to the SFP state machine and
 * gate the cage load switch on the FPGA rails (C3). A budget drop disables TX within one poll. */
static void service_power(uint32_t now) {
    if ((int32_t)(now - g.power_next) < 0) return;
    g.power_next = now + POWER_POLL_MS;
    usbc_power_sample(&g.power, hal_cc_mV(PIN_USB_CC1_SENSE), hal_cc_mV(PIN_USB_CC2_SENSE));
    bool lane = usbc_lane_sel(&g.power, g.lane_sel);
    if (lane != g.lane_sel) {                        /* re-attach in the other orientation */
        g.lane_sel = lane;
        hal_set_lane_sel(lane);
        LOGI("usb-c: orientation %s, USB_LANE_SEL=%d", lane ? "CC2" : "CC1", lane);
    }
    /* Default/no-Rp adverts only count as 900 mA once the FPGA reports SuperSpeed U0 (C4 usb_status) */
    usbc_power_set_link_u0(&g.power, g.hb.state == HB_UP && g.hb.usb_u0);
    sfp_mgmt_set_host_budget(&g.sfp, usbc_power_sfp_budget_mw(&g.power));
    sfp_mgmt_set_rails_good(&g.sfp, sfp_power_allowed(fpga_ctrl_rails_good(&g.fpga), &g.sfp));
}

/* ---------------------------------------------------------------- services */
static void service_jtag(uint32_t now) {
    uint8_t buf[256];
    while (tud_vendor_n_available(VENDOR_IDX_JTAG)) {
        uint32_t n = tud_vendor_n_read(VENDOR_IDX_JTAG, buf, sizeof(buf));
        if (!n) break;
        djtag_feed(&g.dj, buf, n, now);
    }
    djtag_tick(&g.dj, now);
}

static void service_mgmt(uint32_t now) {
    if (g.mgmt.busy) return;   /* nested from a long flash operation's yield */
    uint8_t buf[256];
    while (tud_vendor_n_available(VENDOR_IDX_MGMT)) {
        uint32_t n = tud_vendor_n_read(VENDOR_IDX_MGMT, buf, sizeof(buf));
        if (!n) break;
        mgmt_if_feed(&g.mgmt, buf, n, now);
    }
    mgmt_if_tick(&g.mgmt, now);
    if (g.mgmt.pending_reboot && !g.reboot) {
        g.reboot = g.mgmt.pending_reboot;
        g.reboot_at = now + 50u;   /* let the response reach the host */
        g.mgmt.pending_reboot = MGMT_REBOOT_NONE;
    }
}

static void service_console_output(void) {
    bool connected = tud_cdc_n_connected(CDC_IDX_CONSOLE);
    if (connected && !g.console_was_connected) {
        log_replay();
        console_printf(&g.con, "\r\nOpenSFP-USB rev2 management %d.%d (%s) — type help\r\n",
                       MGMT_FW_VERSION_MAJOR, MGMT_FW_VERSION_MINOR, MGMT_BUILD_ID);
    }
    g.console_was_connected = connected;
    if (!connected) return;
    if (g.con.replay_log) {
        g.con.replay_log = false;
        log_replay();
    }
    char buf[128];
    size_t n;
    while (tud_cdc_n_write_available(CDC_IDX_CONSOLE) >= sizeof(buf) && (n = log_drain(buf, sizeof(buf))))
        console_write(NULL, buf, n);
}

static void service_console_input(void) {
    char buf[64];
    while (tud_cdc_n_available(CDC_IDX_CONSOLE)) {
        uint32_t n = tud_cdc_n_read(CDC_IDX_CONSOLE, buf, sizeof(buf));
        if (!n) break;
        console_input(&g.con, buf, n);
    }
    if (g.con.pending_reboot && !g.reboot) {
        g.reboot = g.con.pending_reboot;
        g.reboot_at = hal_millis() + 50u;
        g.con.pending_reboot = MGMT_REBOOT_NONE;
    }
}

/* CDC1 <-> FPGA UART transparent bridge while the host holds DTR (litex_server --uart). */
static void service_uart_bridge(void) {
    bool open = tud_cdc_n_connected(CDC_IDX_UART);
    if (open != g.bridge_open) {
        g.bridge_open = open;
        if (!open) hal_fpga_uart_set_baud(FPGA_UART_BAUD);
        LOGI("fpga uart bridge %s", open ? "opened by host" : "closed");
    }
    if (!open) return;
    uint8_t buf[64];
    uint32_t n;
    while ((n = tud_cdc_n_read(CDC_IDX_UART, buf, sizeof(buf))) > 0)
        hal_link_ops.write(NULL, buf, n);
    /* a heartbeat response still in flight must not reach the host's session */
    if (fpga_heartbeat_bridge_busy(&g.hb, &g.link)) return;
    size_t room = tud_cdc_n_write_available(CDC_IDX_UART);
    if (room > sizeof(buf)) room = sizeof(buf);
    size_t k = room ? hal_link_ops.read(NULL, buf, room) : 0;
    if (k) {
        tud_cdc_n_write(CDC_IDX_UART, buf, (uint32_t)k);
        tud_cdc_n_write_flush(CDC_IDX_UART);
    }
}

static void service_link(uint32_t now) {
    if ((int32_t)(now - g.link_next) < 0) return;
    g.link_next = now + LINK_POLL_MS;
    hb_state_t st = fpga_heartbeat_poll(&g.hb, &g.link, g.fpga.state == FPGA_ST_RUNNING, g.bridge_open, g.uid);
    if (g.hb.misses && st != HB_UP) g.link_next = now + FPGA_LINK_RESYNC_MS + LINK_POLL_MS;
    if (st != g.hb_logged) {
        g.hb_logged = st;
        LOGI("fpga heartbeat: %s (ctrl_id %08lx)", st == HB_UP ? "up" : st == HB_WRONG_ID ? "WRONG ID" : "down",
             (unsigned long)g.hb.last_id);
    }
}

static void service_leds(uint32_t now) {
    led_out_t o = led_policy(g.fpga.state, g.sfp.state, g.sfp.pin_rx_los, g.sfp.deny, g.hb.state, now);
    hal_led(0, g.safe_mode ? led_status_safe(now) : o.status);
    hal_led(1, o.link);          /* no-op while PIN_LED_LINK is BOARD_PIN_NONE */
}

static void log_state_changes(void) {
    if (g.sfp.deny != g.last_deny) {
        g.last_deny = g.sfp.deny;
        LOGI("sfp: deny reason: %s", sfp_deny_name(g.last_deny));
    }
    static fpga_state_t fs = (fpga_state_t)-1;
    static sfp_state_t ss = (sfp_state_t)-1;
    if (g.fpga.state != fs) {
        fs = g.fpga.state;
        LOGI("fpga: %s", fpga_state_name(fs));
    }
    if (g.sfp.state != ss) {
        ss = g.sfp.state;
        if (ss == SFP_ST_READY && g.sfp.have_info)
            LOGI("sfp: ready: %s %s sn %s, %u nm, %s, power L%u%s", g.sfp.info.vendor_name,
                 g.sfp.info.vendor_pn, g.sfp.info.vendor_sn, g.sfp.info.wavelength_nm,
                 g.sfp.rate_high ? "rate high" : "rate low", g.sfp.info.power_level,
                 g.sfp.power_denied ? " DENIED (over budget, TX held off)" : "");
        else
            LOGI("sfp: %s", sfp_state_name(ss));
    }
}

/* Minimal service used while a long operation (flash erase) blocks the main loop. */
static void service_nested(void *ctx) {
    (void)ctx;
    uint32_t now = hal_millis();
    hal_watchdog_feed();                      /* long flash erases/UARTBone waits stay alive */
    tud_task();
    flash_update_touch(&g.flash, now);        /* a long erase is host-driven progress, not silence */
    fpga_ctrl_poll(&g.fpga, now);
    service_leds(now);
}

static void service(void) {
    uint32_t now = hal_millis();
    hal_watchdog_feed();
    if ((int32_t)(now - g.run_next_ms) >= 0) {        /* runtime clock that survives watchdog resets */
        g.run_next_ms = now + 1000u;
        hal_scratch_write(2, g.run_base_s + now / 1000u);
    }
    tud_task();
    service_jtag(now);
    service_mgmt(now);
    service_console_input();
    service_uart_bridge();
    fpga_ctrl_poll(&g.fpga, now);
    flash_update_tick(&g.flash, now);          /* host vanished mid-update: release the FPGA */
    service_power(now);
    sfp_mgmt_poll(&g.sfp, now);
    service_link(now);
    log_state_changes();
    service_console_output();
    service_leds(now);
    if (g.reboot && (int32_t)(now - g.reboot_at) >= 0) {
        LOGI("rebooting%s", g.reboot == MGMT_REBOOT_BOOTSEL ? " to BOOTSEL" : "");
        if (g.fpga.flash_owned) fpga_ctrl_release(&g.fpga, true);
        sleep_ms(5);
        hal_reboot(g.reboot == MGMT_REBOOT_BOOTSEL);
    }
}

/* ---------------------------------------------------------------- flash ownership glue */
static bool fu_hold(void *ctx) { (void)ctx; return fpga_ctrl_hold(&g.fpga); }
static void fu_release(void *ctx, bool reconfigure) { (void)ctx; fpga_ctrl_release(&g.fpga, reconfigure); }
/* C3: the SFP must be off (power switch open, TX_DISABLE Hi-Z) before FPGA VCC drops. */
static void fu_sfp_off(void *ctx) {
    (void)ctx;
    sfp_mgmt_set_rails_good(&g.sfp, false);
    sfp_mgmt_poll(&g.sfp, hal_millis());
}
static void fu_bus_lost(void *ctx) { (void)ctx; flash_update_bus_lost(&g.flash); }

/* ---------------------------------------------------------------- TinyUSB callbacks */
void tud_umount_cb(void) { jtag_core_enable(&g.jtag, false); }

void tud_suspend_cb(bool remote_wakeup_en) {
    (void)remote_wakeup_en;
    jtag_core_enable(&g.jtag, false);
}

/* CDC line coding: console at 1200 baud = BOOTSEL (Arduino-style touch); the FPGA UART bridge
 * follows the host's baud rate so `litex_server --uart --uart-baudrate N` works for any N. */
void tud_cdc_line_coding_cb(uint8_t itf, const cdc_line_coding_t *lc) {
    if (itf == CDC_IDX_CONSOLE && lc->bit_rate == 1200u) {
        g.reboot = MGMT_REBOOT_BOOTSEL;
        g.reboot_at = hal_millis() + 50u;
    } else if (itf == CDC_IDX_UART && lc->bit_rate >= 9600u) {
        hal_fpga_uart_set_baud(lc->bit_rate);
    }
}

/* ---------------------------------------------------------------- main */
int main(void) {
    /* pin map visible via `picotool info -a` (board_pins.h placeholders) */
    bi_decl(bi_4pins_with_names(PIN_JTAG_TCK, "JTAG TCK", PIN_JTAG_TMS, "JTAG TMS", PIN_JTAG_TDI, "JTAG TDI",
                                PIN_JTAG_TDO, "JTAG TDO"));
    bi_decl(bi_3pins_with_names(PIN_FPGA_RECONFIG_N, "FPGA RECONFIG_N", PIN_FPGA_READY, "FPGA READY",
                                PIN_FPGA_DONE, "FPGA DONE"));
    bi_decl(bi_4pins_with_names(PIN_FLASH_SCK, "CFG FLASH SCK", PIN_FLASH_MOSI, "CFG FLASH MOSI",
                                PIN_FLASH_MISO, "CFG FLASH MISO", PIN_FLASH_CS_N, "CFG FLASH CS_N"));
    bi_decl(bi_2pins_with_func(PIN_SFP_SDA, PIN_SFP_SCL, GPIO_FUNC_I2C));
    bi_decl(bi_2pins_with_func(PIN_FPGA_UART_TX, PIN_FPGA_UART_RX, GPIO_FUNC_UART));
    bi_decl(bi_4pins_with_names(PIN_SFP_MOD_ABS, "SFP MOD_ABS", PIN_SFP_TX_FAULT, "SFP TX_FAULT",
                                PIN_SFP_RX_LOS, "SFP RX_LOS", PIN_SFP_TX_DISABLE, "SFP TX_DISABLE"));
    bi_decl(bi_2pins_with_names(PIN_SFP_RS0, "SFP RS0", PIN_SFP_RS1, "SFP RS1"));
    bi_decl(bi_4pins_with_names(PIN_PWR_EN_AUX, "PWR EN AUX", PIN_PWR_EN_CORE, "PWR EN CORE",
                                PIN_PWR_EN_SFP, "PWR EN SFP", PIN_PWR_PG, "PWR PGOOD"));
    hal_init();
    log_init(hal_millis);

    /* Boot-time recovery decision (scratch regs survive a watchdog reset): C: 3 resets in 60 s */
    reset_reason_t rr = hal_reset_reason();
    if (rr == RST_POWER_ON) hal_scratch_write(2, 0);
    g.run_base_s = hal_scratch_read(2);
    uint32_t wd_count = rr == RST_POWER_ON ? 0 : hal_scratch_read(0);
    uint32_t wd_win = hal_scratch_read(1);
    g.safe_mode = recovery_decide(rr, &wd_count, &wd_win, g.run_base_s) == BOOT_SAFE;
    hal_scratch_write(0, wd_count);
    hal_scratch_write(1, wd_win);
    uint32_t now = hal_millis();

    jtag_core_init(&g.jtag, DJTAG_DEFAULT_KHZ);
    djtag_init(&g.dj, &g.jtag, DJTAG_PROTO_VERSION, djtag_out, NULL);
    g.dj.bootloader = djtag_bootloader;

    fpga_ctrl_ops_t fops_hw = hal_fpga_ops;
    fops_hw.pre_core_off = fu_sfp_off;
    fops_hw.bus_lost = fu_bus_lost;    /* console `fpga power off|reconfig` must not leave a stale acquire */
    fpga_ctrl_init(&g.fpga, &fops_hw, HAL_FPGA_RAILS, hal_fpga_rail_settle_ms, now);
    sfp_mgmt_init(&g.sfp, &hal_sfp_ops, now);
    usbc_power_init(&g.power);
    sfp_mgmt_set_rails_good(&g.sfp, false);   /* until the FPGA rails are up (C3) */

    fpga_link_ops_t lops = hal_link_ops;
    lops.yield = service_nested;
    fpga_link_init(&g.link, &lops);
    fpga_heartbeat_init(&g.hb);
    pico_unique_board_id_t uid;
    pico_get_unique_board_id(&uid);
    memcpy(g.uid, uid.id, sizeof g.uid);

    spi_nor_ops_t nops = hal_nor_ops;
    nops.yield = service_nested;
    const flash_update_ops_t fops = { .ctx = NULL, .hold = fu_hold, .release = fu_release };
    flash_update_init(&g.flash, &fops, &nops);

    mgmt_if_init(&g.mgmt);
    g.mgmt.out = mgmt_out;
    g.mgmt.flash = &g.flash;
    g.mgmt.fpga = &g.fpga;
    g.mgmt.fpga_done = hal_fpga_done;
    g.mgmt.fpga_ready = hal_fpga_ready;
    g.mgmt.sfp = &g.sfp;
    g.mgmt.power = &g.power;
    g.mgmt.link = &g.link;
    g.mgmt.link_available = link_available;
    g.mgmt.build_id = MGMT_BUILD_ID;
    g.mgmt.djtag_version = DJTAG_PROTO_VERSION;
    g.mgmt.safe_mode = g.safe_mode;

    console_init(&g.con);
    g.con.write = console_write;
    g.con.sfp = &g.sfp;
    g.con.fpga = &g.fpga;
    g.con.link = &g.link;
    g.con.jtag = &g.jtag;
    g.con.djtag = &g.dj;
    g.con.link_available = link_available;
    g.con.fpga_done = hal_fpga_done;
    g.con.fpga_ready = hal_fpga_ready;
    g.con.power_good = hal_power_good;
    g.con.build_id = MGMT_BUILD_ID;
    g.con.safe_mode = g.safe_mode;

    tusb_init();
    hal_watchdog_start(WATCHDOG_TIMEOUT_MS);   /* after USB init; fed in service() and every yield */

    LOGI("OpenSFP-USB rev2 mgmt %d.%d (%s), VBUS %lu mV", MGMT_FW_VERSION_MAJOR, MGMT_FW_VERSION_MINOR,
         MGMT_BUILD_ID, (unsigned long)hal_vbus_mv());
    /* Orientation must be known before READY is released (C1/C3): sample CC now. */
    for (unsigned i = 0; i < USBC_STABLE_SAMPLES; i++) {
        usbc_power_sample(&g.power, hal_cc_mV(PIN_USB_CC1_SENSE), hal_cc_mV(PIN_USB_CC2_SENSE));
        sleep_ms(1);
    }
    g.lane_sel = usbc_lane_sel(&g.power, false);
    hal_set_lane_sel(g.lane_sel);
    if (g.safe_mode)
        LOGW("SAFE MODE after %lu watchdog resets: FPGA and SFP power stay off; REBOOT 0 to leave",
             (unsigned long)wd_count);
    else
        fpga_ctrl_power(&g.fpga, true);

    for (;;) service();
}
