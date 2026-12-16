/* Fixture in the exact format emitted by Plan 02's export_pinmap.py (C1): one
 * `#define PIN_<NET> <gpio>` per RP2040 net. A valid ALTERNATIVE allocation (differs from the
 * placeholders) so the generated-header path is genuinely exercised. */
#ifndef BOARD_PINS_GENERATED_H
#define BOARD_PINS_GENERATED_H
#define BOARD_PINS_GENERATED 1
#define PIN_FPGA_UART_TX 12
#define PIN_FPGA_UART_RX 13
#define PIN_FPGA_IRQ_N 2
#define PIN_FPGA_DONE 3
#define PIN_FPGA_RECONFIG_N 20
#define PIN_FPGA_READY 21
#define PIN_JTAG_TCK 16
#define PIN_JTAG_TMS 17
#define PIN_JTAG_TDI 18
#define PIN_JTAG_TDO 19
#define PIN_FLASH_CS_N 9
#define PIN_FLASH_SCK 14
#define PIN_FLASH_MOSI 15
#define PIN_FLASH_MISO 8
#define PIN_SFP_SDA 4
#define PIN_SFP_SCL 5
#define PIN_SFP_MOD_ABS 6
#define PIN_SFP_TX_FAULT 7
#define PIN_SFP_RX_LOS 10
#define PIN_SFP_TX_DISABLE 11
#define PIN_SFP_RS0 0
#define PIN_SFP_RS1 1
#define PIN_USB_CC1_SENSE 26
#define PIN_USB_CC2_SENSE 27
#define PIN_VBUS_SENSE BOARD_PIN_NONE
#define PIN_USB_LANE_SEL 28
#define PIN_PWR_EN_SFP 22
#define PIN_PWR_EN_AUX 23
#define PIN_PWR_EN_CORE 24
#define PIN_PWR_PG 29
#define PIN_LED_STATUS 25
#define PIN_LED_LINK BOARD_PIN_NONE
#endif
