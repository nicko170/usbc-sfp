/* JTAG pin layer for host tests: drives the TAP simulator. Included only by jtag_core.c.
 * MIT License
 */
#ifndef OPENSFP_JTAG_PORT_H
#define OPENSFP_JTAG_PORT_H

#include "tap_sim.h"
#include <stdbool.h>
#include <stdint.h>

static inline void jtag_port_init(void) { tap_sim_set_driven(false); }
static inline void jtag_port_enable(bool en) { tap_sim_set_driven(en); }
static inline void jtag_port_write(bool tck, bool tms, bool tdi) { tap_sim_pins(tck, tms, tdi); }
static inline bool jtag_port_read_tdo(void) { return tap_sim_tdo(); }
static inline void jtag_port_delay(uint32_t cycles) { (void)cycles; }
static inline uint32_t jtag_port_khz_to_delay(uint32_t khz) { return 125000u / 2u / khz; }

#endif
