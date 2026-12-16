/* OpenSFP-USB rev2 — RP2040 management MCU: the ONLY place GPIO numbers live.
 *
 * STATUS: PLACEHOLDERS (reconciled with Plan 02's allocation: CC1/CC2/VBUS sense on GPIO26/27/28,
 * PWR_PG on 29, no flash bus switch, no RP2040 link LED). When the schematic-generated
 * board_pins_generated.h (C1, written by Plan 02's export_pinmap.py) exists it wins and the
 * placeholders below are not compiled. The numbers below are a consistent,
 * buildable allocation that respects RP2040 pin-function constraints (marked [fixed-fn]); the PCB
 * designer may move anything not marked [fixed-fn] freely, and [fixed-fn] pins to any other GPIO
 * offering the same peripheral function (RP2040 datasheet §1.4.3 / §2.19.2).
 * Set a signal to BOARD_PIN_NONE if it is not wired; the firmware degrades gracefully.
 *
 * All 30 GPIOs are allocated. IOVDD = 3.3 V. FPGA config banks (3, 4, 10) must therefore be
 * 3.3 V with CFGBVS strapped high, otherwise every FPGA-side signal below needs a level shifter.
 *
 * MIT License
 */
#ifndef OPENSFP_BOARD_PINS_H
#define OPENSFP_BOARD_PINS_H

#define BOARD_PIN_NONE              (-1)

#if !defined(BOARD_PINS_FORCE_PLACEHOLDER) && __has_include("board_pins_generated.h")
#include "board_pins_generated.h"
#else

/* ---- FPGA side channel: UART carrying LiteX UARTBone (Wishbone bridge) ---------------------
 * RP2040 UART0. [fixed-fn] UART0 TX ∈ {0,12,16,28}, RX ∈ {1,13,17,29}.
 * Also bridged 1:1 to the second CDC-ACM port so the host can run `litex_server --uart`.   */
#define PIN_FPGA_UART_TX            0   /* -> FPGA user I/O (UARTBone rx)                      */
#define PIN_FPGA_UART_RX            1   /* <- FPGA user I/O (UARTBone tx); 10k pull-up on PCB  */
#define PIN_FPGA_IRQ_N              2   /* <- FPGA user I/O, active-low event/attention         */

/* ---- FPGA configuration control (GW5AT-15, UG720/UG984) ------------------------------------ */
#define PIN_FPGA_DONE               3   /* <- DONE (open-drain, ext 4.7k pull-up to VCCIO3)      */
#define PIN_FPGA_RECONFIG_N         20  /* -> RECONFIG_N: Hi-Z (ext 4.7k pull-up to VCCIO3 keeps it high,
                                         *    1k series per UG984 fig3-1) through power-up; firmware only
                                         *    pulses it low (>= 25 ns, UG720 Trecfglw) to re-configure   */
#define PIN_FPGA_READY              21  /* <> READY (open-drain, ext 4.7k pull-up); firmware holds it low
                                         *    from before the first rail until debounced PG + 1 ms, which
                                         *    delays configuration (C3)                               */

/* ---- FPGA JTAG (DirtyJTAG probe). Any GPIOs; keep the four on one side, short, 33R series on
 *      TCK/TDO at the source, 4.7k pull-down on TCK (UG984 fig 4-1). Also bring the four nets +
 *      GND + VCCIO4 to a test pad/Tag-Connect so an external probe can be used: the firmware
 *      keeps these pins Hi-Z until the DirtyJTAG interface is used.                           */
#define PIN_JTAG_TCK                16
#define PIN_JTAG_TMS                17
#define PIN_JTAG_TDI                18
#define PIN_JTAG_TDO                19

/* ---- FPGA SPI configuration flash (W25Q128JV or similar on the FPGA MSPI pins), shared bus:
 *      the RP2040 drives it ONLY with PWR_EN_AUX on and PWR_EN_CORE off (FPGA VCC off, MSPI pins in
 *      the DS981 Table 3-10 hot-socket Hi-Z state) — see fpga_ctrl.c / hal_rp2040.c. 100R series
 *      resistors on all four RP2040 lines (were 33R); Hi-Z whenever the FPGA rails are off.
 *      [fixed-fn] SPI1: RX ∈ {8,12,28}, SCK ∈ {10,14,26}, TX ∈ {11,15,27}; CS is a plain GPIO.  */
#define PIN_FLASH_MISO              8   /* <- flash DO/IO1 (FPGA DIN)                            */
#define PIN_FLASH_CS_N              9   /* -> flash /CS (FPGA MCS_N); 10k pull-up on the flash side */
#define PIN_FLASH_SCK               10  /* -> flash CLK (FPGA CCLK)                              */
#define PIN_FLASH_MOSI              11  /* -> flash DI/IO0 (FPGA MOSI)                           */

/* ---- SFP+ cage management (SFF-8431 / SFF-8472). Host-side pull-ups 4.7k-10k to 3.3 V on
 *      MOD_ABS, TX_FAULT, RX_LOS, SDA, SCL. [fixed-fn] I2C0 SDA ∈ {0,4,8,...}, SCL ∈ {1,5,9,...}. */
#define PIN_SFP_SDA                 4
#define PIN_SFP_SCL                 5
#define PIN_SFP_MOD_ABS             6   /* <- high = no module                                   */
#define PIN_SFP_TX_FAULT            7   /* <- high = fault                                       */
#define PIN_SFP_RX_LOS              12  /* <- high = loss of signal                              */
#define PIN_SFP_TX_DISABLE          13  /* -> Hi-Z = laser off (4.7k pull-up to 3V3_SFP); driven
                                         *    low only once the module is admitted                   */
#define PIN_SFP_RS0                 14  /* -> rate select 0 (Rx)                                 */
#define PIN_SFP_RS1                 15  /* -> rate select 1 (Tx)                                 */

/* ---- Power sequencing (UG984 §2.3: VCCX before VCC) -------------------------------------- */
#define PIN_PWR_EN_SFP              22  /* -> SFP+ VccT/VccR load switch (soft-start, >=1 A)     */
#define PIN_PWR_EN_AUX              23  /* -> FPGA VCCX/VCCIO 3V3 + VDDHAQ/VCCLDO 1V8 regulators */
#define PIN_PWR_EN_CORE             24  /* -> FPGA VCC 0V9 + VDDAQ/VDDTQ 0V9 regulators          */
#define PIN_PWR_PG                  29  /* <- wired-AND open-drain PGOOD of all FPGA regulators,
                                         *    10k pull-up to 3V3 (always-on RP2040 rail)          */

/* ---- USB-C sensing (ADC, RP2040 datasheet §4.9: GPIO26..29 = ADC0..3). CC lines are <= 2.04 V
 *      with Rd = 5.1k so no divider; VBUS through 100k/47k (droop / brown-out detection).    */
#define PIN_USB_CC1_SENSE           26  /* ADC0: CC1 (Type-C Rp advert + orientation)            */
#define PIN_USB_CC2_SENSE           27  /* ADC1: CC2                                             */
#define PIN_VBUS_SENSE              BOARD_PIN_NONE  /* optional ADC2 VBUS divider: GPIO28 was needed for
                                         *    USB_LANE_SEL (all 30 GPIOs taken); move it to any ADC
                                         *    pin if the schematic finds one                      */

/* ---- USB lane select (C1, added 2026-12-16): RP2040 -> FPGA. 0 = SuperSpeed lane0 (CC1
 *      orientation), 1 = lane1 (CC2). Driven from the CC1/CC2 ADC readings before RECONFIG_N is
 *      released and updated on a re-attach with a different orientation (the FPGA resets its PHY).
 *      Placeholder GPIO: every GPIO was already allocated, so the optional VBUS sense gave it up. */
#define PIN_USB_LANE_SEL            28

/* ---- Status LEDs (active-high, 1k to GND) -------------------------------------------------- */
#define PIN_LED_STATUS              25
#define PIN_LED_LINK                BOARD_PIN_NONE  /* link LED is FPGA-driven (LED_LINK_FPGA) */

#endif /* board_pins_generated.h */

/* Electrical parameters are not pins: shared by the placeholder and the generated allocation. */
#define FPGA_UART_BAUD              3000000u   /* C2: UARTBone 8N1 */
#define FLASH_SPI_HZ                20000000u   /* kept with 100R series: read-path budget in
                                                 * docs/MGMT_PROTOCOL.md s5, tests/test_hal_pins.c */
#define SFP_I2C_HZ                  100000u    /* SFF-8431: 100 kHz max for A0h/A2h */

#endif /* OPENSFP_BOARD_PINS_H */
