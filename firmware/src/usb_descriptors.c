/* OpenSFP-USB — USB 3.2 Gen 2x2 (20 Gbps) CDC-NCM + Vendor Control Descriptors
 * Works plug-and-play with Linux (cdc_ncm), macOS (AppleUSBCDC), and Windows (UsbNcm).
 * MIT License
 */

#include "opensfp_fw.h"

/* Standard USB 3.2 Device Descriptor (bcdUSB = 0x0320) */
const uint8_t opensfp_usb_dev_desc[18] = {
    18,         /* bLength */
    0x01,       /* bDescriptorType: DEVICE */
    0x20, 0x03, /* bcdUSB: USB 3.2 */
    0xEF,       /* bDeviceClass: Miscellaneous (IAD) */
    0x02,       /* bDeviceSubClass: Common Class */
    0x01,       /* bDeviceProtocol: Interface Association Descriptor */
    0x09,       /* bMaxPacketSize0: 2^9 = 512 bytes (USB 3.x) */
    (uint8_t)(OPENSFP_USB_VID & 0xFFu), (uint8_t)(OPENSFP_USB_VID >> 8),
    (uint8_t)(OPENSFP_USB_PID & 0xFFu), (uint8_t)(OPENSFP_USB_PID >> 8),
    (uint8_t)(OPENSFP_FW_VERSION & 0xFFu), (uint8_t)(OPENSFP_FW_VERSION >> 8),
    0x01,       /* iManufacturer */
    0x02,       /* iProduct */
    0x03,       /* iSerialNumber */
    0x01        /* bNumConfigurations */
};

/* Binary Device Object Store (BOS) Descriptor advertising USB 3.2 Gen 2x2 (20 Gbps) */
const uint8_t opensfp_usb_bos_desc[42] = {
    /* BOS Header */
    0x05, 0x0F, 42, 0x00, 0x03,
    /* USB 2.0 Extension Capability */
    0x07, 0x10, 0x02, 0x02, 0x00, 0x00, 0x00,
    /* SuperSpeed USB Device Capability (5 Gbps) */
    0x0A, 0x10, 0x03, 0x00, 0x0E, 0x00, 0x03, 0x0A, 0x64, 0x00,
    /* SuperSpeedPlus USB Device Capability (10 Gbps & 20 Gbps Gen 2x2) */
    0x14, 0x10, 0x0A, 0x00,
    0x01, 0x00, 0x00, 0x00, /* 2 Sublink Speed Attributes (RX/TX 10Gbps x 2 lanes = 20Gbps) */
    0x00, 0x11,             /* wFunctionalitySupport: SSIC min lane speed = 10Gbps */
    0x00, 0x00,
    0x34, 0x00, 0x0A, 0x00, /* RX Asymmetric/Symmetric 10 Gbps lane */
    0xB4, 0x00, 0x0A, 0x00  /* TX Asymmetric/Symmetric 10 Gbps lane */
};

/* Configuration Descriptor:
 *   - IAD associating Interface 0 (CDC-NCM Control) + Interface 1 (CDC-NCM Data, 16KB Bulk Burst)
 *   - Interface 2 (Vendor-Specific Diagnostic/DDM Control Interface for opensfp-ctl)
 */
const uint8_t opensfp_usb_cfg_desc[] = {
    /* Configuration Descriptor (9 bytes, wTotalLength = 121 bytes) */
    0x09, 0x02, 121, 0x00, 0x03, 0x01, 0x00, 0x80, 0xFA, /* Bus powered, max 896mA (USB3 unit=8mA -> 3A via Type-C) */

    /* Interface Association Descriptor (CDC-NCM: IF 0 + IF 1) */
    0x08, 0x0B, 0x00, 0x02, 0x02, 0x0D, 0x00, 0x00,

    /* Interface 0: CDC-NCM Communication Class */
    0x09, 0x04, 0x00, 0x00, 0x01, 0x02, 0x0D, 0x00, 0x00,
    /* CDC Header Functional Descriptor */
    0x05, 0x24, 0x00, 0x10, 0x01,
    /* CDC Union Functional Descriptor (Master=0, Slave=1) */
    0x05, 0x24, 0x06, 0x00, 0x01,
    /* CDC Ethernet Networking Functional Descriptor (MTU 9216 jumbo!) */
    0x0D, 0x24, 0x0F, 0x04, 0x00, 0x00, 0x00, 0x00, 0x00, 0x24, 0x00, 0x00, 0x00,
    /* CDC NCM Functional Descriptor (v1.0, NTB-16) */
    0x06, 0x24, 0x1A, 0x00, 0x01, 0x00,
    /* Notification Interrupt IN Endpoint (EP 0x81) + SS Companion */
    0x07, 0x05, 0x81, 0x03, 0x40, 0x00, 0x08,
    0x06, 0x30, 0x00, 0x00, 0x40, 0x00,

    /* Interface 1 Alt 0: CDC-NCM Data (Idle) */
    0x09, 0x04, 0x01, 0x00, 0x00, 0x0A, 0x00, 0x01, 0x00,
    /* Interface 1 Alt 1: CDC-NCM Data Active (Bulk IN 0x82 + Bulk OUT 0x02, 16KB Burst!) */
    0x09, 0x04, 0x01, 0x01, 0x02, 0x0A, 0x00, 0x01, 0x00,
    0x07, 0x05, 0x82, 0x02, 0x00, 0x04, 0x00, /* EP 0x82 Bulk IN, 1024B */
    0x06, 0x30, 0x0F, 0x00, 0x00, 0x00,       /* bMaxBurst = 15 (16 x 1024B = 16KB burst!) */
    0x07, 0x05, 0x02, 0x02, 0x00, 0x04, 0x00, /* EP 0x02 Bulk OUT, 1024B */
    0x06, 0x30, 0x0F, 0x00, 0x00, 0x00,       /* bMaxBurst = 15 (16KB burst!) */

    /* Interface 2: Vendor Control (SFP+ DDM/DOM, MDIO Clause 45, Diagnostics) */
    0x09, 0x04, 0x02, 0x00, 0x00, 0xFF, 0x53, 0x46, 0x00
};

const size_t opensfp_usb_cfg_desc_len = sizeof(opensfp_usb_cfg_desc);
