/* OpenSFP-USB rev2 — SFP+ cage management state machine. See sfp_mgmt.h.
 * MIT License
 */
#include "sfp_mgmt.h"
#include <string.h>

static void enter(sfp_mgmt_t *s, sfp_state_t st, uint32_t now) {
    s->state = st;
    s->t_state = now;
    s->t_next = now;
}

static bool due(uint32_t now, uint32_t t) { return (int32_t)(now - t) >= 0; }

static uint16_t effective_budget(const sfp_mgmt_t *s) {
    return s->host_budget_mw < s->power_budget_mw ? s->host_budget_mw : s->power_budget_mw;
}

/* Does the module fit the budget? An unread module is assumed to draw SFF-8431 power level 1 at
 * power-up, so it needs at least that much budget to be powered at all (even for the EEPROM read). */
static bool fits(const sfp_mgmt_t *s) {
    uint16_t b = effective_budget(s);
    return s->have_info ? s->info.max_power_mw <= b : b >= SFP_LEVEL1_MW;
}

/* Recompute power_denied / deny from the current facts. A host-budget deny that clears while READY holds TX
 * off for SFP_T_INIT_MS so a flapping budget cannot chatter the laser. */
static void update_deny(sfp_mgmt_t *s) {
    sfp_deny_t d = SFP_DENY_NONE;
    s->power_denied = false;
    if (!s->rails_good) {
        d = SFP_DENY_RAILS_DOWN;
    } else if (s->state == SFP_ST_ERROR) {
        d = SFP_DENY_MODULE_UNREADABLE;
    } else if (s->have_info) {
        if (s->info.max_power_mw > s->power_budget_mw) d = SFP_DENY_MODULE_POWER;
        else if (s->info.max_power_mw > s->host_budget_mw) d = SFP_DENY_HOST_POWER;
    } else if (s->state == SFP_ST_DENIED && !fits(s)) {   /* class never read: unpowered, budget < level 1 */
        d = s->power_budget_mw < SFP_LEVEL1_MW ? SFP_DENY_MODULE_POWER : SFP_DENY_HOST_POWER;
    }
    s->power_denied = d == SFP_DENY_MODULE_POWER || d == SFP_DENY_HOST_POWER;
    if (s->deny == SFP_DENY_HOST_POWER && d == SFP_DENY_NONE && s->state == SFP_ST_READY) {
        s->tx_hold = true;
        s->tx_hold_until = s->now + SFP_T_INIT_MS;
    }
    s->deny = d;
}

static void apply_tx(sfp_mgmt_t *s) {
    update_deny(s);
    if (s->tx_hold && due(s->now, s->tx_hold_until)) s->tx_hold = false;
    bool dis = s->user_tx_disable || s->power_denied || s->state != SFP_ST_READY || s->tx_hold ||
               s->deny != SFP_DENY_NONE ||
               (s->fault_hold && !due(s->now, s->fault_hold_until));
    if (dis != s->tx_disabled) {
        s->tx_disabled = dis;
        s->ops.set_tx_disable(s->ops.ctx, dis);
    }
}

static void apply_rate(sfp_mgmt_t *s) {
    bool high;
    switch (s->rate_policy) {
    case SFP_RATE_LOW:  high = false; break;
    case SFP_RATE_HIGH: high = true; break;
    default:            high = s->have_info && s->info.is_10g; break;
    }
    s->rate_high = high;
    s->ops.set_rate_select(s->ops.ctx, high, high);
    /* soft rate select (A2h[110] bit 3 / [118] bit 3) where implemented */
    if (s->have_info && s->a2_ok && (s->info.enhanced_options & SFP_ENH_SOFT_RS) && s->ops.i2c_write) {
        uint8_t sc, ext;
        if (s->ops.i2c_read(s->ops.ctx, SFP_I2C_ADDR_A2, 110, &sc, 1) == 0 &&
            s->ops.i2c_read(s->ops.ctx, SFP_I2C_ADDR_A2, 118, &ext, 1) == 0) {
            sc  = high ? (uint8_t)(sc | SFP_SC_SOFT_RS0) : (uint8_t)(sc & ~SFP_SC_SOFT_RS0);
            ext = high ? (uint8_t)(ext | SFP_EXT_SOFT_RS1) : (uint8_t)(ext & ~SFP_EXT_SOFT_RS1);
            if (s->ops.i2c_write(s->ops.ctx, SFP_I2C_ADDR_A2, 110, &sc, 1) ||
                s->ops.i2c_write(s->ops.ctx, SFP_I2C_ADDR_A2, 118, &ext, 1))
                s->i2c_errors++;
        } else {
            s->i2c_errors++;
        }
    }
}

static void forget(sfp_mgmt_t *s) {
    s->have_info = s->have_ddm = s->have_thresholds = s->a2_ok = false;
    s->power_denied = false;
    s->tx_hold = false;
    s->fault_retries = 0;
    s->fault_hold = false;
    memset(&s->info, 0, sizeof(s->info));
    memset(&s->ddm, 0, sizeof(s->ddm));
}

void sfp_mgmt_init(sfp_mgmt_t *s, const sfp_mgmt_ops_t *ops, uint32_t now_ms) {
    memset(s, 0, sizeof(*s));
    s->ops = *ops;
    s->power_budget_mw = 1500;
    s->host_budget_mw = 0xFFFFu;
    s->rails_good = true;
    s->tx_disabled = true;
    s->ops.set_tx_disable(s->ops.ctx, true);
    s->ops.set_rate_select(s->ops.ctx, false, false);
    if (s->ops.set_power) s->ops.set_power(s->ops.ctx, false);
    enter(s, SFP_ST_ABSENT, now_ms);
}

/* Modules above power level 1 must be allowed to draw it: A2h[118] bit 0 (SFF-8472 §9.12). */
static void request_power_level(sfp_mgmt_t *s) {
    if (s->info.power_level < 2 || !s->a2_ok || !s->ops.i2c_write) return;
    uint8_t ext;
    if (s->ops.i2c_read(s->ops.ctx, SFP_I2C_ADDR_A2, 118, &ext, 1) == 0) {
        if (ext & SFP_EXT_POWER_LEVEL_SELECT) return;
        ext |= SFP_EXT_POWER_LEVEL_SELECT;
        if (s->ops.i2c_write(s->ops.ctx, SFP_I2C_ADDR_A2, 118, &ext, 1)) s->i2c_errors++;
    } else {
        s->i2c_errors++;
    }
}

/* quiet: an unpowered attempt is expected to fail on most modules and is not an I2C error */
static bool identify(sfp_mgmt_t *s, bool quiet) {
    if (s->ops.i2c_read(s->ops.ctx, SFP_I2C_ADDR_A0, 0, s->a0, sizeof(s->a0))) {
        if (!quiet) s->i2c_errors++;
        return false;
    }
    sfp_decode_a0(s->a0, &s->info);
    if (!s->info.checksum_base_ok) return false;   /* likely a torn read during insertion: retry */
    s->have_info = true;

    s->a2_ok = s->info.ddm_supported && !s->info.ddm_addr_change;
    sfp_decode_cal(&s->info, NULL, &s->cal);
    if (s->a2_ok) {
        uint8_t a2[96];
        if (s->ops.i2c_read(s->ops.ctx, SFP_I2C_ADDR_A2, 0, a2, sizeof(a2)) == 0) {
            sfp_decode_cal(&s->info, a2, &s->cal);
            sfp_decode_thresholds(a2, &s->cal, &s->thr);
            s->have_thresholds = sfp_a2_checksum_ok(a2);
        } else {
            s->i2c_errors++;
            s->a2_ok = false;
        }
    }
    return true;
}

/* Cut the cage load switch and hold the module off until it fits the budget. The module data stays
 * (have_info) so the host can see what was refused and why. */
static void deny_off(sfp_mgmt_t *s, uint32_t now) {
    if (s->ops.set_power) s->ops.set_power(s->ops.ctx, false);
    enter(s, SFP_ST_DENIED, now);
}

/* After the debounce: read the class with the cage unpowered if the module allows it; power the cage
 * (level 1 inrush state) only for a module that fits, or whose class is unknown while the budget
 * covers level 1. */
static void probe(sfp_mgmt_t *s, uint32_t now) {
    if (!s->have_info) identify(s, true);
    if (!fits(s)) {
        deny_off(s, now);
        return;
    }
    if (s->ops.set_power) s->ops.set_power(s->ops.ctx, true);
    enter(s, SFP_ST_POWERING, now);
}

/* Budget re-evaluation for every state: over budget -> power off + DENIED; denied and fits again ->
 * power on again (via a fresh probe/identify). */
static void check_budget(sfp_mgmt_t *s, uint32_t now) {
    switch (s->state) {
    case SFP_ST_POWERING:
    case SFP_ST_IDENTIFY:
    case SFP_ST_READY:
    case SFP_ST_ERROR:
        if (!fits(s)) deny_off(s, now);
        break;
    case SFP_ST_DENIED:
        if (s->rails_good && fits(s)) probe(s, now);
        break;
    default:
        break;
    }
}

static void poll_ddm(sfp_mgmt_t *s) {
    if (!s->a2_ok) return;
    uint8_t live[24];
    if (s->ops.i2c_read(s->ops.ctx, SFP_I2C_ADDR_A2, 96, live, sizeof(live))) {
        s->i2c_errors++;
        return;
    }
    sfp_decode_ddm(live, &s->cal, &s->ddm);
    s->have_ddm = true;
}

void sfp_mgmt_poll(sfp_mgmt_t *s, uint32_t now) {
    s->now = now;
    bool absent = s->ops.mod_abs(s->ops.ctx);
    s->pin_tx_fault = s->ops.tx_fault(s->ops.ctx);
    s->pin_rx_los = s->ops.rx_los(s->ops.ctx);

    if (!s->rails_good && s->state != SFP_ST_ABSENT) {
        /* FPGA rails dropped: cage power off, forget the module, re-detect once rails return */
        if (s->ops.set_power) s->ops.set_power(s->ops.ctx, false);
        forget(s);
        enter(s, SFP_ST_ABSENT, now);
        s->ops.set_rate_select(s->ops.ctx, false, false);
        apply_tx(s);
        return;
    }

    if (absent && s->state != SFP_ST_ABSENT) {
        /* removal (or bounce during debounce): fail safe immediately */
        if (s->ops.set_power) s->ops.set_power(s->ops.ctx, false);
        forget(s);
        enter(s, SFP_ST_ABSENT, now);
        s->ops.set_rate_select(s->ops.ctx, false, false);
        apply_tx(s);
        return;
    }

    check_budget(s, now);
    switch (s->state) {
    case SFP_ST_ABSENT:
        if (!absent && s->rails_good) enter(s, SFP_ST_DEBOUNCE, now);
        break;
    case SFP_ST_DEBOUNCE:
        if (due(now, s->t_state + SFP_DEBOUNCE_MS)) {
            s->insertions++;
            probe(s, now);
        }
        break;
    case SFP_ST_POWERING:
        if (due(now, s->t_state + SFP_T_INIT_MS)) {
            s->retries = 0;
            enter(s, SFP_ST_IDENTIFY, now);
        }
        break;
    case SFP_ST_IDENTIFY:
        if (!due(now, s->t_next)) break;
        if (identify(s, false)) {
            if (!fits(s)) {                      /* class read: too much for the budget, cut power again */
                deny_off(s, now);
                break;
            }
            request_power_level(s);
            enter(s, SFP_ST_READY, now);
            apply_rate(s);
            poll_ddm(s);
            s->t_next = now + SFP_POLL_MS;
        } else if (++s->retries >= SFP_ID_RETRIES) {
            enter(s, SFP_ST_ERROR, now);
            s->t_next = now + SFP_ERROR_RETRY_MS;
        } else {
            s->t_next = now + SFP_ID_RETRY_MS;
        }
        break;
    case SFP_ST_READY:
        /* TX_FAULT is only meaningful with TX enabled and t_init after the last reset pulse */
        if (s->pin_tx_fault && !s->tx_disabled &&
            (!s->fault_hold || due(now, s->fault_hold_until + SFP_T_INIT_MS))) {
            s->tx_faults++;
            if (s->fault_retries < SFP_FAULT_RETRIES) {
                /* SFF-8431 fault reset: TX_DISABLE high >= t_reset, then low; module re-inits */
                s->fault_retries++;
                s->fault_hold = true;
                s->fault_hold_until = now + SFP_TX_DISABLE_PULSE_MS;
            } else {
                s->user_tx_disable = true;   /* give up: latch off until the host re-enables */
            }
        }
        if (due(now, s->t_next)) {
            poll_ddm(s);
            s->t_next = now + SFP_POLL_MS;
        }
        break;
    case SFP_ST_ERROR:
        if (due(now, s->t_next)) {
            s->retries = 0;
            enter(s, SFP_ST_IDENTIFY, now);
        }
        break;
    case SFP_ST_DENIED:
        break;                    /* power stays off; check_budget() re-probes when the budget grows */
    }
    apply_tx(s);
}

void sfp_mgmt_set_tx_disable(sfp_mgmt_t *s, bool disable) {
    s->user_tx_disable = disable;
    if (!disable) { s->fault_retries = 0; s->fault_hold = false; }
    apply_tx(s);
}

void sfp_mgmt_set_rate_policy(sfp_mgmt_t *s, sfp_rate_policy_t p) {
    s->rate_policy = p;
    apply_rate(s);
}

static void budget_changed(sfp_mgmt_t *s) {
    check_budget(s, s->now);
    apply_tx(s);
}

void sfp_mgmt_set_power_budget(sfp_mgmt_t *s, uint16_t mw) {
    s->power_budget_mw = mw;
    budget_changed(s);
}

void sfp_mgmt_set_host_budget(sfp_mgmt_t *s, uint16_t mw) {
    s->host_budget_mw = mw;
    budget_changed(s);
}

void sfp_mgmt_set_rails_good(sfp_mgmt_t *s, bool good) { s->rails_good = good; }

bool sfp_power_allowed(bool rails_good, const sfp_mgmt_t *s) {
    (void)s;
    return rails_good;
}

const char *sfp_deny_name(sfp_deny_t d) {
    static const char *const n[] = { "none", "module-power", "host-power", "module-unreadable", "rails-down" };
    return (unsigned)d < sizeof(n) / sizeof(n[0]) ? n[d] : "?";
}

const char *sfp_state_name(sfp_state_t st) {
    static const char *const n[] = { "absent", "debounce", "powering", "identify", "ready", "error", "denied" };
    return (unsigned)st < sizeof(n) / sizeof(n[0]) ? n[st] : "?";
}
