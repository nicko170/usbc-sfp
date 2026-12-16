/* OpenSFP-USB rev2 — RP2040 management firmware: build-time configuration.
 * MIT License
 */
#ifndef OPENSFP_FW_CONFIG_H
#define OPENSFP_FW_CONFIG_H

#define MGMT_FW_VERSION_MAJOR   0
#define MGMT_FW_VERSION_MINOR   1
#define MGMT_FW_VERSION         ((MGMT_FW_VERSION_MAJOR << 8) | MGMT_FW_VERSION_MINOR)

/* USB identity (C6). 0x1209 = pid.codes; 0x10AD is the RP2040 management PID allocated for this
 * project via pid.codes (PR #1467; the FPGA NCM device uses 0xF1BE).
 * openFPGALoader usage: `-c dirtyJtag --vid 0x1209 --pid 0x10ad`. */
#ifndef MGMT_USB_VID
#define MGMT_USB_VID            0x1209
#endif
#ifndef MGMT_USB_PID
#define MGMT_USB_PID            0x10AD
#endif

/* DirtyJTAG protocol revision advertised by CMD_INFO ("DJTAG2\n" / "DJTAG3\n").
 * openFPGALoader >= 0.13 understands v3 (16-bit length, up to 4000 bits/transfer); v2 is limited
 * to 496 bits/transfer but is the variant exercised by pico-dirtyJtag. Both are host-tested. */
#define MGMT_USB_MANUFACTURER   "OpenSFP"
#define MGMT_USB_PRODUCT        "OpenSFP-USB Mgmt"

#ifndef DJTAG_PROTO_VERSION
#define DJTAG_PROTO_VERSION     3
#endif
#define DJTAG_DEFAULT_KHZ       6000u

#endif /* OPENSFP_FW_CONFIG_H */
