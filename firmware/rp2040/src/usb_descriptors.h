/* OpenSFP-USB rev2 — composite USB 2.0 full-speed device layout (RP2040 USB on the Type-C
 * D+/D- pair; the FPGA's SuperSpeed NIC is a separate device on the SS pairs).
 *
 *   itf 0    vendor FF/00/00  "OpenSFP JTAG (DirtyJTAG)"  EP 0x01 OUT / 0x82 IN
 *            (openFPGALoader hard-codes interface 0 and these endpoints for -c dirtyJtag)
 *   itf 1-2  CDC-ACM (IAD)    "OpenSFP console"           EP 0x83 notif, 0x04 OUT / 0x84 IN
 *   itf 3-4  CDC-ACM (IAD)    "OpenSFP FPGA UART"         EP 0x85 notif, 0x06 OUT / 0x86 IN
 *   itf 5    vendor FF/53/01  "OpenSFP Mgmt"              EP 0x07 OUT / 0x87 IN
 *   itf 6    vendor FF/00/01  "Reset" (pico-sdk usb_reset: picotool reboot -f / -u)
 * BOS + MS OS 2.0 descriptors bind WinUSB to itf 0, 5 and 6 on Windows (no INF needed).
 * MIT License
 */
#ifndef OPENSFP_USB_DESCRIPTORS_H
#define OPENSFP_USB_DESCRIPTORS_H

enum {
    ITF_NUM_JTAG = 0,
    ITF_NUM_CDC_CONSOLE,
    ITF_NUM_CDC_CONSOLE_DATA,
    ITF_NUM_CDC_UART,
    ITF_NUM_CDC_UART_DATA,
    ITF_NUM_MGMT,
    ITF_NUM_RESET,
    ITF_NUM_TOTAL
};

#define VENDOR_IDX_JTAG   0
#define VENDOR_IDX_MGMT   1
#define CDC_IDX_CONSOLE   0
#define CDC_IDX_UART      1

#define MGMT_ITF_SUBCLASS 0x53
#define MGMT_ITF_PROTOCOL 0x01

#endif
