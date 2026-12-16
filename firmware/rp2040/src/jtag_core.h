/* OpenSFP-USB rev2 — JTAG bit-shifting core (portable).
 *
 * Bit-banged through the inline pin layer in "jtag_port.h", which is resolved by include path:
 *   src/port/rp2040/jtag_port.h  — SIO register access on the RP2040
 *   tests/port/jtag_port.h       — drives the IEEE 1149.1 TAP simulator in the host tests
 * Waveform per bit: TCK low + TDI/TMS set -> half period -> TCK rise -> sample TDO -> half period;
 * TCK idles low. The target shifts on the rising edge and updates TDO on the falling edge, so
 * TDO sampled just after the rising edge is the bit being shifted out (standard JTAG timing; also
 * matches SPI mode 0 as used by the GW5A JTAG-to-SPI passthrough in openFPGALoader).
 *
 * Bit packing (DirtyJTAG wire order): bit i of a vector lives in byte i/8 under mask 0x80>>(i%8).
 * MIT License
 */
#ifndef OPENSFP_JTAG_CORE_H
#define OPENSFP_JTAG_CORE_H

#include <stdbool.h>
#include <stdint.h>

/* DirtyJTAG signal bits (CMD_SETSIG / CMD_GETSIG) */
#define DJ_SIG_TCK   (1u << 1)
#define DJ_SIG_TDI   (1u << 2)
#define DJ_SIG_TDO   (1u << 3)
#define DJ_SIG_TMS   (1u << 4)
#define DJ_SIG_TRST  (1u << 5)
#define DJ_SIG_SRST  (1u << 6)

typedef struct {
    bool     tck, tms, tdi;
    bool     enabled;          /* pins driven (false = all Hi-Z, external probe may be used) */
    uint32_t khz;
    uint32_t half_period;      /* port delay units, from jtag_port_khz_to_delay() */
    uint32_t bits_shifted;     /* statistics */
} jtag_core_t;

void    jtag_core_init(jtag_core_t *j, uint32_t khz);
void    jtag_core_enable(jtag_core_t *j, bool enable);
void    jtag_core_set_khz(jtag_core_t *j, uint32_t khz);
/* Shift nbits with TMS low. tdo may be NULL (no capture); captured bytes are fully overwritten. */
void    jtag_core_xfer(jtag_core_t *j, const uint8_t *tdi, uint8_t *tdo, uint32_t nbits);
/* n TCK pulses with TMS/TDI held; returns the TDO level sampled at the last rising edge
 * (current TDO if n == 0). */
bool    jtag_core_clk(jtag_core_t *j, bool tms, bool tdi, uint32_t n);
void    jtag_core_setsig(jtag_core_t *j, uint8_t mask, uint8_t value);
uint8_t jtag_core_getsig(jtag_core_t *j);

#endif
