/* IEEE 1149.1 TAP simulator used as the JTAG target in host tests. Models a single Gowin-like
 * device: IR = 8 bits (capture 0x01), IDCODE (0x11) -> 32-bit idcode, SCRATCH (0x42) -> 64-bit
 * read/write register, everything else BYPASS. Shift on TCK rise, TDO/Update on TCK fall.
 * MIT License
 */
#ifndef OPENSFP_TAP_SIM_H
#define OPENSFP_TAP_SIM_H

#include <stdbool.h>
#include <stdint.h>

enum { TAP_TLR, TAP_RTI, TAP_SELDR, TAP_CAPDR, TAP_SHDR, TAP_EX1DR, TAP_PADR, TAP_EX2DR, TAP_UPDR,
       TAP_SELIR, TAP_CAPIR, TAP_SHIR, TAP_EX1IR, TAP_PAIR, TAP_EX2IR, TAP_UPIR };

#define TAP_IR_IDCODE  0x11u
#define TAP_IR_SCRATCH 0x42u
#define TAP_IR_BYPASS  0xFFu

typedef struct {
    int      state;
    uint8_t  ir, ir_shift;
    uint64_t dr;
    unsigned dr_len;
    uint64_t scratch;
    uint32_t idcode;
    bool     tck, tdo, driven;
    uint32_t rising_edges, undriven_edges;
} tap_sim_t;

extern tap_sim_t tap;

void tap_sim_reset(uint32_t idcode);
void tap_sim_pins(bool tck, bool tms, bool tdi);
bool tap_sim_tdo(void);
void tap_sim_set_driven(bool driven);

#endif
