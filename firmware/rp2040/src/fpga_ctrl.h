/* OpenSFP-USB rev2 — GW5AT-15 power sequencing + configuration control (portable).
 *
 * C3: RECONFIG_N is driven low before the first rail is enabled and released only after PG has
 * been high for FPGA_PG_DEBOUNCE_MS.
 *
 * Power: rails are enabled in table order (AUX = VCCX/VCCIO/1V8 first, then CORE = VCC 0V9, per
 * UG984 §2.3 "VCCX before VCC"), each followed by a settle delay; then the combined PGOOD must
 * assert within FPGA_PG_TIMEOUT_MS. PGOOD dropping while on latches FAULT and powers everything
 * down in reverse order. Power-down is always reverse order.
 *
 * Configuration (UG720): after power-good the FPGA self-configures from SPI flash (MSPI,
 * MODE=11); DONE high = user mode. RECONFIG_N low pulse (>= 25 ns) restarts configuration.
 * Flash ownership ("hold"): RECONFIG_N held low and READY pulled low => the FPGA stays out of
 * configuration, its MSPI pins are released (edit mode: GPIO outputs Hi-Z), and the RP2040 may
 * drive the flash. Release: RP2040 pins Hi-Z first, then READY, then RECONFIG_N => the FPGA
 * reconfigures from the freshly written flash.
 * DONE low is NOT a failure in general (openFPGALoader may be loading SRAM over JTAG): state
 * UNCONFIGURED; only an explicit power-up/reconfigure arms the FPGA_CONFIG_TIMEOUT_MS check.
 * MIT License
 */
#ifndef OPENSFP_FPGA_CTRL_H
#define OPENSFP_FPGA_CTRL_H

#include <stdbool.h>
#include <stdint.h>

#define FPGA_RAIL_MAX            4
#define FPGA_PG_TIMEOUT_MS       50u
#define FPGA_CONFIG_TIMEOUT_MS   3000u    /* MSPI x1 @ default CCLK, ~4 MB bitstream worst case */
#define FPGA_RECONFIG_PULSE_MS   1u
#define FPGA_HOLD_SETTLE_MS      2u
#define FPGA_PG_DEBOUNCE_MS      2u      /* PG must be stable this long (high to release RECONFIG_N,
                                          * low to latch a fault) */

typedef struct {
    void *ctx;
    void (*set_rail)(void *ctx, unsigned rail, bool on);
    bool (*power_good)(void *ctx);            /* NULL => assume good after settle */
    void (*reconfig_n_low)(void *ctx, bool low);   /* true = drive low, false = release (Hi-Z) */
    void (*ready_low)(void *ctx, bool low);
    bool (*done)(void *ctx);
    bool (*ready)(void *ctx);
    void (*pre_release)(void *ctx);   /* optional: runs right before RECONFIG_N is released after
                                       * power-up (drives USB_LANE_SEL, C1) */
    void (*flash_bus)(void *ctx, bool rp2040_owns);  /* enable RP2040 SPI pins / bus switch */
    void (*bus_lost)(void *ctx);      /* optional: the RP2040 lost the flash bus (power off, reconfigure,
                                       * fault, release): the updater must forget its ownership */
} fpga_ctrl_ops_t;

typedef enum {
    FPGA_ST_OFF = 0,
    FPGA_ST_POWERING,
    FPGA_ST_CONFIGURING,      /* waiting for DONE after power-up / reconfigure */
    FPGA_ST_RUNNING,          /* DONE high */
    FPGA_ST_UNCONFIGURED,     /* powered, DONE low, no timeout armed (e.g. JTAG session) */
    FPGA_ST_CONFIG_FAILED,
    FPGA_ST_HOLD,             /* in reconfiguration, flash owned by the RP2040 */
    FPGA_ST_FAULT,            /* power-good lost or never came: rails off, latched */
} fpga_state_t;

typedef struct {
    fpga_ctrl_ops_t ops;
    unsigned        n_rails;
    uint16_t        rail_settle_ms[FPGA_RAIL_MAX];
    fpga_state_t    state;
    unsigned        rail_idx;       /* POWERING: next rail to enable */
    bool            rails_on;
    bool            pulse_active;   /* RECONFIG_N pulse in progress */
    bool            flash_owned;
    bool            want_hold;      /* POWERING/pulse finished -> go to HOLD */
    uint32_t        t_state, t_mark;
    bool            pg_level;
    bool            pg_seen;        /* edge tracking for the PG debounce */
    uint32_t        t_pg;           /* time of the last PG edge */
    uint32_t        now;
    /* statistics / diagnostics */
    uint32_t        configs_ok, config_failures, power_faults, last_config_ms;
} fpga_ctrl_t;

void         fpga_ctrl_init(fpga_ctrl_t *f, const fpga_ctrl_ops_t *ops, unsigned n_rails,
                            const uint16_t *settle_ms, uint32_t now_ms);
void         fpga_ctrl_poll(fpga_ctrl_t *f, uint32_t now_ms);
void         fpga_ctrl_power(fpga_ctrl_t *f, bool on);      /* on: also clears a latched FAULT */
bool         fpga_ctrl_reconfigure(fpga_ctrl_t *f);   /* false (no-op) unless the FPGA is powered */
/* Take/give the config flash. take: returns true once HOLD is reached (poll until true).
 * give: reconfigure=true lets the FPGA boot from flash; false keeps RECONFIG_N released but
 * without arming the timeout (same effect electrically — kept for API clarity). */
bool         fpga_ctrl_hold(fpga_ctrl_t *f);
void         fpga_ctrl_release(fpga_ctrl_t *f, bool reconfigure);
bool         fpga_ctrl_flash_owned(const fpga_ctrl_t *f);
/* True when the FPGA rails are up and stable (CONFIGURING/RUNNING/UNCONFIGURED/HOLD). The SFP
 * load switch may only close while this holds (C3). */
bool         fpga_ctrl_rails_good(const fpga_ctrl_t *f);
const char  *fpga_state_name(fpga_state_t st);

#endif
