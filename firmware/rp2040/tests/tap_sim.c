/* IEEE 1149.1 TAP simulator. See tap_sim.h.
 * MIT License
 */
#include "tap_sim.h"
#include <string.h>

tap_sim_t tap;

static const int next_state[16][2] = {
    /* TLR   */ { TAP_RTI, TAP_TLR },     /* RTI   */ { TAP_RTI, TAP_SELDR },
    /* SELDR */ { TAP_CAPDR, TAP_SELIR }, /* CAPDR */ { TAP_SHDR, TAP_EX1DR },
    /* SHDR  */ { TAP_SHDR, TAP_EX1DR },  /* EX1DR */ { TAP_PADR, TAP_UPDR },
    /* PADR  */ { TAP_PADR, TAP_EX2DR },  /* EX2DR */ { TAP_SHDR, TAP_UPDR },
    /* UPDR  */ { TAP_RTI, TAP_SELDR },   /* SELIR */ { TAP_CAPIR, TAP_TLR },
    /* CAPIR */ { TAP_SHIR, TAP_EX1IR },  /* SHIR  */ { TAP_SHIR, TAP_EX1IR },
    /* EX1IR */ { TAP_PAIR, TAP_UPIR },   /* PAIR  */ { TAP_PAIR, TAP_EX2IR },
    /* EX2IR */ { TAP_SHIR, TAP_UPIR },   /* UPIR  */ { TAP_RTI, TAP_SELDR },
};

void tap_sim_reset(uint32_t idcode) {
    memset(&tap, 0, sizeof(tap));
    tap.idcode = idcode;
    tap.state = TAP_TLR;
    tap.ir = TAP_IR_IDCODE;
    tap.tdo = true;
}

void tap_sim_set_driven(bool driven) { tap.driven = driven; }

static void capture_dr(void) {
    switch (tap.ir) {
    case TAP_IR_IDCODE:  tap.dr = tap.idcode;  tap.dr_len = 32; break;
    case TAP_IR_SCRATCH: tap.dr = tap.scratch; tap.dr_len = 64; break;
    default:             tap.dr = 0;           tap.dr_len = 1;  break;
    }
}

void tap_sim_pins(bool tck, bool tms, bool tdi) {
    bool rising = tck && !tap.tck, falling = !tck && tap.tck;
    tap.tck = tck;
    if (!tap.driven) {                 /* pins Hi-Z: the target sees nothing */
        if (rising) tap.undriven_edges++;
        return;
    }
    if (rising) {
        tap.rising_edges++;
        switch (tap.state) {
        case TAP_CAPDR: capture_dr(); break;
        case TAP_SHDR:
            tap.dr = (tap.dr >> 1) | ((uint64_t)tdi << (tap.dr_len - 1));
            break;
        case TAP_CAPIR: tap.ir_shift = 0x01; break;
        case TAP_SHIR:  tap.ir_shift = (uint8_t)((tap.ir_shift >> 1) | (tdi << 7)); break;
        default: break;
        }
        tap.state = next_state[tap.state][tms ? 1 : 0];
        if (tap.state == TAP_TLR) tap.ir = TAP_IR_IDCODE;
    } else if (falling) {
        if (tap.state == TAP_UPIR) tap.ir = tap.ir_shift;
        if (tap.state == TAP_UPDR && tap.ir == TAP_IR_SCRATCH) tap.scratch = tap.dr;
        if (tap.state == TAP_SHDR)      tap.tdo = tap.dr & 1u;
        else if (tap.state == TAP_SHIR) tap.tdo = tap.ir_shift & 1u;
        else                            tap.tdo = true;   /* Hi-Z, pulled up */
    }
}

bool tap_sim_tdo(void) { return tap.tdo; }
