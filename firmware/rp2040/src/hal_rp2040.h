/* OpenSFP-USB rev2 — RP2040 implementations of the portable modules' ops tables.
 * MIT License
 */
#ifndef OPENSFP_HAL_RP2040_H
#define OPENSFP_HAL_RP2040_H

#include "fpga_ctrl.h"
#include "fpga_link.h"
#include "sfp_mgmt.h"
#include "spi_nor.h"
#include <stdbool.h>
#include <stdint.h>

#define HAL_FPGA_RAILS 2   /* 0 = AUX (VCCX/VCCIO/1V8), 1 = CORE (VCC 0V9) */

void     hal_init(void);
uint32_t hal_millis(void);
void     hal_reboot(bool bootsel);
bool     hal_fpga_done(void *ctx);
bool     hal_fpga_ready(void *ctx);
bool     hal_power_good(void *ctx);
uint32_t hal_vbus_mv(void);
void     hal_set_lane_sel(bool lane1);   /* USB_LANE_SEL to the FPGA (0 = lane0/CC1, 1 = lane1/CC2) */
uint16_t hal_cc_mV(int pin);          /* ADC read of a CC sense pin (12 bit, 3.3 V ref, no divider) */
void     hal_led(unsigned which, bool on);   /* 0 = status, 1 = link */
void     hal_fpga_uart_set_baud(uint32_t baud);

extern const sfp_mgmt_ops_t  hal_sfp_ops;
extern const fpga_ctrl_ops_t hal_fpga_ops;
extern const uint16_t        hal_fpga_rail_settle_ms[HAL_FPGA_RAILS];
extern const spi_nor_ops_t   hal_nor_ops;     /* .yield filled in by main */
extern const fpga_link_ops_t hal_link_ops;    /* .yield filled in by main */

#endif
