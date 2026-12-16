/* OpenSFP-USB rev2 — FPGA power + configuration control. See fpga_ctrl.h.
 * MIT License
 */
#include "fpga_ctrl.h"
#include <string.h>

static bool due(uint32_t now, uint32_t t) { return (int32_t)(now - t) >= 0; }

static void enter(fpga_ctrl_t *f, fpga_state_t st) {
    f->state = st;
    f->t_state = f->now;
}

static void give_flash(fpga_ctrl_t *f) {
    if (f->flash_owned) {
        f->ops.flash_bus(f->ops.ctx, false);
        f->flash_owned = false;
        if (f->ops.bus_lost) f->ops.bus_lost(f->ops.ctx);
    }
}

static void core_off(fpga_ctrl_t *f) {
    if (!f->n_rails) return;
    if (f->core_on && f->ops.pre_core_off) f->ops.pre_core_off(f->ops.ctx);   /* SFP off before VCC drops */
    f->ops.set_rail(f->ops.ctx, f->n_rails - 1, false);
    f->core_on = false;
}

static void all_off(fpga_ctrl_t *f) {
    give_flash(f);
    f->ops.reconfig_n_low(f->ops.ctx, false);    /* RECONFIG_N is only ever pulsed; Hi-Z otherwise */
    if (f->core_on) core_off(f);
    for (unsigned i = f->n_rails > 1 ? f->n_rails - 1 : 0; i-- > 0;) f->ops.set_rail(f->ops.ctx, i, false);
    f->ops.ready_low(f->ops.ctx, false);
    f->core_on = false;
    f->rails_on = false;
    f->pulse_active = false;
    f->want_hold = false;
}

void fpga_ctrl_init(fpga_ctrl_t *f, const fpga_ctrl_ops_t *ops, unsigned n_rails,
                    const uint16_t *settle_ms, uint32_t now_ms) {
    memset(f, 0, sizeof(*f));
    f->ops = *ops;
    f->n_rails = n_rails > FPGA_RAIL_MAX ? FPGA_RAIL_MAX : n_rails;
    for (unsigned i = 0; i < f->n_rails; i++) f->rail_settle_ms[i] = settle_ms ? settle_ms[i] : 5;
    f->now = now_ms;
    all_off(f);
    enter(f, FPGA_ST_OFF);
}

void fpga_ctrl_power(fpga_ctrl_t *f, bool on) {
    if (on) {
        if (f->state == FPGA_ST_OFF || f->state == FPGA_ST_FAULT) {
            f->rail_idx = 0;
            f->t_mark = f->now;
            f->pg_seen = false;
            /* C3: RECONFIG_N stays Hi-Z (pulled up) through power-up; READY low delays configuration
             * until PG has been stable for debounce + 1 ms. */
            f->ops.ready_low(f->ops.ctx, true);
            enter(f, FPGA_ST_POWERING);
        }
    } else {
        all_off(f);
        enter(f, FPGA_ST_OFF);
    }
}

static bool powered(const fpga_ctrl_t *f) {
    return f->state != FPGA_ST_OFF && f->state != FPGA_ST_POWERING && f->state != FPGA_ST_FAULT;
}

bool fpga_ctrl_reconfigure(fpga_ctrl_t *f) {
    if (!powered(f)) return false;      /* OFF / POWERING / FAULT: nothing to reconfigure */
    if (f->state == FPGA_ST_HOLD) {     /* CORE is off: restoring it IS the reconfiguration */
        fpga_ctrl_release(f, true);
        return true;
    }
    give_flash(f);
    f->ops.ready_low(f->ops.ctx, false);
    f->ops.reconfig_n_low(f->ops.ctx, true);
    f->pulse_active = true;
    f->want_hold = false;
    f->t_mark = f->now;
    enter(f, FPGA_ST_CONFIGURING);
    return true;
}

/* C3: the RP2040 takes the shared config-flash bus only with AUX on and CORE (FPGA VCC) off, so the
 * FPGA's MSPI pins are in the hot-socket Hi-Z state (DS981 Table 3-10). The SFP goes off first
 * (pre_core_off); READY is held low so the FPGA does not configure when VCC returns. */
bool fpga_ctrl_hold(fpga_ctrl_t *f) {
    if (f->state == FPGA_ST_HOLD) return f->flash_owned;
    if (!powered(f)) return false;   /* flash is powered from the FPGA's VCCIO rail */
    f->ops.ready_low(f->ops.ctx, true);
    core_off(f);
    f->pulse_active = false;
    f->want_hold = true;
    f->t_mark = f->now;
    enter(f, FPGA_ST_HOLD);
    return false;                     /* flash bus handed over after FPGA_HOLD_SETTLE_MS */
}

/* Restore the previous power state (CORE back on) and let the FPGA configure from the new flash
 * contents: bus Hi-Z first, then CORE, then READY once PG is debounced (the POWERING path). The
 * `reconfigure` flag is kept for API compatibility: a power-cycled FPGA always configures. */
void fpga_ctrl_release(fpga_ctrl_t *f, bool reconfigure) {
    (void)reconfigure;
    if (f->state != FPGA_ST_HOLD) return;
    give_flash(f);                    /* RP2040 pins Hi-Z before VCC returns */
    f->want_hold = false;
    if (f->n_rails) f->ops.set_rail(f->ops.ctx, f->n_rails - 1, true);   /* AUX has been up all along */
    f->core_on = true;
    f->pg_seen = true;                /* PG debounce window restarts at the CORE enable */
    f->pg_level = f->ops.power_good ? f->ops.power_good(f->ops.ctx) : true;
    f->t_pg = f->now;
    f->rail_idx = f->n_rails;
    f->t_mark = f->now;
    enter(f, FPGA_ST_POWERING);
}

bool fpga_ctrl_rails_good(const fpga_ctrl_t *f) {
    return f->state == FPGA_ST_CONFIGURING || f->state == FPGA_ST_RUNNING ||
           f->state == FPGA_ST_UNCONFIGURED;       /* not HOLD: CORE is off, the SFP stays off */
}

bool fpga_ctrl_flash_owned(const fpga_ctrl_t *f) { return f->flash_owned; }

void fpga_ctrl_poll(fpga_ctrl_t *f, uint32_t now) {
    f->now = now;
    bool pg = f->ops.power_good ? f->ops.power_good(f->ops.ctx) : true;

    if (!f->pg_seen || pg != f->pg_level) { f->pg_seen = true; f->pg_level = pg; f->t_pg = now; }
    bool pg_stable = due(now, f->t_pg + FPGA_PG_DEBOUNCE_MS);

    if (powered(f) && f->state != FPGA_ST_HOLD && !pg && pg_stable) {   /* HOLD: CORE off, PG low is expected */     /* glitches shorter than the debounce are ignored */
        f->power_faults++;
        all_off(f);
        enter(f, FPGA_ST_FAULT);
        return;
    }

    switch (f->state) {
    case FPGA_ST_OFF:
    case FPGA_ST_FAULT:
        break;
    case FPGA_ST_POWERING:
        if (f->rail_idx < f->n_rails) {
            if (f->rail_idx == 0 || due(now, f->t_mark + f->rail_settle_ms[f->rail_idx - 1])) {
                f->ops.set_rail(f->ops.ctx, f->rail_idx, true);
                f->rails_on = true;
                if (f->rail_idx + 1 == f->n_rails) {
                    f->core_on = true;      /* last rail (CORE): PG must now prove itself */
                    f->pg_seen = true;                    /* stable-high window restarts here (C3), whatever */
                    f->pg_level = pg;                     /* PG was doing before this rail came up */
                    f->t_pg = now;
                }
                f->rail_idx++;
                f->t_mark = now;
            }
        } else if (due(now, f->t_mark + f->rail_settle_ms[f->n_rails ? f->n_rails - 1 : 0])) {
            if (pg && due(now, f->t_pg + FPGA_PG_DEBOUNCE_MS + FPGA_READY_RELEASE_DELAY_MS)) {
                if (f->ops.pre_release) f->ops.pre_release(f->ops.ctx);
                f->ops.ready_low(f->ops.ctx, false);        /* release READY: FPGA starts MSPI config */
                enter(f, FPGA_ST_CONFIGURING);
            } else if (due(now, f->t_mark + f->rail_settle_ms[f->n_rails ? f->n_rails - 1 : 0] +
                                    FPGA_PG_TIMEOUT_MS)) {
                f->power_faults++;
                all_off(f);
                enter(f, FPGA_ST_FAULT);
            }
        }
        break;
    case FPGA_ST_CONFIGURING:
        if (f->pulse_active) {
            if (due(now, f->t_mark + FPGA_RECONFIG_PULSE_MS)) {
                f->ops.reconfig_n_low(f->ops.ctx, false);
                f->pulse_active = false;
                f->t_state = now;            /* config timeout counts from the rising edge */
            }
            break;
        }
        if (f->ops.done(f->ops.ctx)) {
            f->configs_ok++;
            f->last_config_ms = now - f->t_state;
            enter(f, FPGA_ST_RUNNING);
        } else if (due(now, f->t_state + FPGA_CONFIG_TIMEOUT_MS)) {
            f->config_failures++;
            enter(f, FPGA_ST_CONFIG_FAILED);
        }
        break;
    case FPGA_ST_RUNNING:
        if (!f->ops.done(f->ops.ctx)) enter(f, FPGA_ST_UNCONFIGURED);
        break;
    case FPGA_ST_UNCONFIGURED:
    case FPGA_ST_CONFIG_FAILED:
        if (f->ops.done(f->ops.ctx)) {        /* e.g. SRAM loaded over JTAG */
            f->configs_ok++;
            enter(f, FPGA_ST_RUNNING);
        }
        break;
    case FPGA_ST_HOLD:
        if (f->want_hold && !f->flash_owned && due(now, f->t_mark + FPGA_HOLD_SETTLE_MS)) {
            f->ops.flash_bus(f->ops.ctx, true);
            f->flash_owned = true;
        }
        break;
    }
}

const char *fpga_state_name(fpga_state_t st) {
    static const char *const n[] = { "off", "powering", "configuring", "running", "unconfigured",
                                     "config-failed", "hold", "power-fault" };
    return (unsigned)st < sizeof(n) / sizeof(n[0]) ? n[st] : "?";
}
