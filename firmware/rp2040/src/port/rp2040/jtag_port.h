/* JTAG pin layer for the RP2040 (SIO bit-bang). Included only by jtag_core.c.
 * Throughput: ~8-10 MHz TCK at half_period 0 with clk_sys 125 MHz; the USB 1.1 full-speed link
 * (~1 MB/s best case) remains the bottleneck for openFPGALoader, so PIO offload buys nothing here.
 * MIT License
 */
#ifndef OPENSFP_JTAG_PORT_H
#define OPENSFP_JTAG_PORT_H

#include <stdbool.h>
#include <stdint.h>
#include "board_pins.h"
#include "hardware/clocks.h"
#include "hardware/gpio.h"
#include "hardware/structs/sio.h"
#include "hardware/sync.h"
#include "hal_rp2040.h"

#define JTAG_OUT_MASK ((1u << PIN_JTAG_TCK) | (1u << PIN_JTAG_TMS) | (1u << PIN_JTAG_TDI))
#define JTAG_LOOP_OVERHEAD_CYCLES 6u

static inline void jtag_port_init(void) {
    gpio_init_mask(JTAG_OUT_MASK | (1u << PIN_JTAG_TDO));   /* SIO function, input, out = 0 */
    gpio_disable_pulls(PIN_JTAG_TCK);                         /* board has 4.7k pull-down     */
    gpio_disable_pulls(PIN_JTAG_TMS);                         /* FPGA has internal pull-ups   */
    gpio_disable_pulls(PIN_JTAG_TDI);
    gpio_pull_up(PIN_JTAG_TDO);                               /* TDO is Hi-Z outside Shift-xR */
    gpio_set_slew_rate(PIN_JTAG_TCK, GPIO_SLEW_RATE_FAST);
}

/* Output enable goes through the HAL: it keeps the pins Hi-Z while the FPGA rails are off (C3). */
static inline void jtag_port_enable(bool en) { hal_jtag_oe(en); }

static inline void jtag_port_write(bool tck, bool tms, bool tdi) {
    uint32_t v = ((uint32_t)tck << PIN_JTAG_TCK) | ((uint32_t)tms << PIN_JTAG_TMS) |
                 ((uint32_t)tdi << PIN_JTAG_TDI);
    sio_hw->gpio_togl = (sio_hw->gpio_out ^ v) & JTAG_OUT_MASK;
}

static inline bool jtag_port_read_tdo(void) { return (sio_hw->gpio_in >> PIN_JTAG_TDO) & 1u; }

static inline void jtag_port_delay(uint32_t cycles) {
    if (cycles) busy_wait_at_least_cycles(cycles);
}

static inline uint32_t jtag_port_khz_to_delay(uint32_t khz) {
    uint32_t half = clock_get_hz(clk_sys) / 2000u / khz;
    return half > JTAG_LOOP_OVERHEAD_CYCLES ? half - JTAG_LOOP_OVERHEAD_CYCLES : 0u;
}

#endif
