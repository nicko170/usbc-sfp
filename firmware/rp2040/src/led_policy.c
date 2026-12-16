/* OpenSFP-USB rev2 — LED policy. See led_policy.h.
 * MIT License
 */
#include "led_policy.h"

/* square wave, ON for the first half of each period (so t = 0 is always on) */
static bool blink(uint32_t now, uint32_t half_ms) { return ((now / half_ms) & 1u) == 0u; }

static bool status_led(fpga_state_t f, hb_state_t hb, uint32_t now) {
    switch (f) {
    case FPGA_ST_FAULT:         return blink(now, 62);                  /* 8 Hz */
    case FPGA_ST_HOLD:          return blink(now, 125);                 /* 4 Hz: flash update */
    case FPGA_ST_CONFIG_FAILED: return blink(now, 250);                 /* 2 Hz */
    case FPGA_ST_RUNNING:
        if (hb == HB_WRONG_ID) {                                        /* 2 x 100 ms every 1 s */
            uint32_t ph = now % 1000u;
            return ph < 100u || (ph >= 200u && ph < 300u);
        }
        return true;
    case FPGA_ST_OFF:           return (now % 2000u) < 50u;             /* heartbeat blip */
    default:                    return blink(now, 500);                 /* 1 Hz */
    }
}

static bool link_led(sfp_state_t s, bool los, sfp_deny_t deny, uint32_t now) {
    if (deny == SFP_DENY_HOST_POWER) {                                  /* triple blink / 2 s */
        uint32_t ph = now % 2000u;
        return ph < 900u && (ph % 300u) < 100u;
    }
    if (deny != SFP_DENY_NONE && deny != SFP_DENY_RAILS_DOWN) return blink(now, 62);
    if (s == SFP_ST_ERROR) return blink(now, 62);
    if (s == SFP_ST_READY) return los ? blink(now, 500) : true;
    return false;
}

led_out_t led_policy(fpga_state_t f, sfp_state_t s, bool rx_los, sfp_deny_t deny, hb_state_t hb,
                     uint32_t now_ms) {
    led_out_t o = { status_led(f, hb, now_ms), link_led(s, rx_los, deny, now_ms) };
    return o;
}

bool led_status_safe(uint32_t now_ms) { return blink(now_ms, 200); }
