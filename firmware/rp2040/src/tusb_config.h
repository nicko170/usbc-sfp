/* TinyUSB configuration — OpenSFP-USB rev2 RP2040 management device (composite).
 * MIT License
 */
#ifndef OPENSFP_TUSB_CONFIG_H
#define OPENSFP_TUSB_CONFIG_H

#ifndef CFG_TUSB_MCU
#error CFG_TUSB_MCU must be defined (pico-sdk sets OPT_MCU_RP2040)
#endif

#define CFG_TUSB_RHPORT0_MODE      OPT_MODE_DEVICE
#define CFG_TUSB_OS                OPT_OS_PICO
#define CFG_TUD_ENABLED            1
#define CFG_TUD_ENDPOINT0_SIZE     64

#define CFG_TUD_CDC                2   /* 0: console/log, 1: FPGA UART (UARTBone) bridge */
#define CFG_TUD_VENDOR             2   /* 0: DirtyJTAG (interface 0), 1: management */
#define CFG_TUD_MSC                0
#define CFG_TUD_HID                0
#define CFG_TUD_MIDI               0

#define CFG_TUD_CDC_RX_BUFSIZE     512
#define CFG_TUD_CDC_TX_BUFSIZE     1024
#define CFG_TUD_CDC_EP_BUFSIZE     64

#define CFG_TUD_VENDOR_RX_BUFSIZE  1024
#define CFG_TUD_VENDOR_TX_BUFSIZE  2048
#define CFG_TUD_VENDOR_EPSIZE      64

#endif
