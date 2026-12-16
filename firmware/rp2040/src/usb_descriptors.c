/* OpenSFP-USB rev2 — USB descriptors for the RP2040 management device. See usb_descriptors.h.
 * MIT License
 */
#include "usb_descriptors.h"
#include "fw_config.h"
#include "pico/unique_id.h"
#include "pico/usb_reset.h"
#include "tusb.h"
#include <string.h>

#define EP_JTAG_OUT      0x01
#define EP_JTAG_IN       0x82
#define EP_CON_NOTIF     0x83
#define EP_CON_OUT       0x04
#define EP_CON_IN        0x84
#define EP_UART_NOTIF    0x85
#define EP_UART_OUT      0x06
#define EP_UART_IN       0x86
#define EP_MGMT_OUT      0x07
#define EP_MGMT_IN       0x87

enum { STR_LANG = 0, STR_MANUF, STR_PRODUCT, STR_SERIAL, STR_JTAG, STR_CONSOLE, STR_UART, STR_MGMT,
       STR_RESET, STR_COUNT };

static const tusb_desc_device_t desc_device = {
    .bLength            = sizeof(tusb_desc_device_t),
    .bDescriptorType    = TUSB_DESC_DEVICE,
    .bcdUSB             = 0x0210,              /* 2.1: BOS (MS OS 2.0) */
    .bDeviceClass       = TUSB_CLASS_MISC,     /* IAD composite */
    .bDeviceSubClass    = MISC_SUBCLASS_COMMON,
    .bDeviceProtocol    = MISC_PROTOCOL_IAD,
    .bMaxPacketSize0    = CFG_TUD_ENDPOINT0_SIZE,
    .idVendor           = MGMT_USB_VID,
    .idProduct          = MGMT_USB_PID,
    .bcdDevice          = MGMT_FW_VERSION,
    .iManufacturer      = STR_MANUF,
    .iProduct           = STR_PRODUCT,
    .iSerialNumber      = STR_SERIAL,
    .bNumConfigurations = 1,
};

const uint8_t *tud_descriptor_device_cb(void) { return (const uint8_t *)&desc_device; }

#define MGMT_DESCRIPTOR(_itf, _str, _out, _in) \
    9, TUSB_DESC_INTERFACE, _itf, 0, 2, TUSB_CLASS_VENDOR_SPECIFIC, MGMT_ITF_SUBCLASS, MGMT_ITF_PROTOCOL, _str, \
    7, TUSB_DESC_ENDPOINT, _out, TUSB_XFER_BULK, U16_TO_U8S_LE(64), 0, \
    7, TUSB_DESC_ENDPOINT, _in, TUSB_XFER_BULK, U16_TO_U8S_LE(64), 0

#define CONFIG_TOTAL_LEN (TUD_CONFIG_DESC_LEN + TUD_VENDOR_DESC_LEN + 2 * TUD_CDC_DESC_LEN + \
                          TUD_VENDOR_DESC_LEN + TUD_RPI_RESET_DESC_LEN)

static const uint8_t desc_configuration[] = {
    /* bus powered, 100 mA: the RP2040 domain only — the FPGA's SuperSpeed device declares its own */
    TUD_CONFIG_DESCRIPTOR(1, ITF_NUM_TOTAL, 0, CONFIG_TOTAL_LEN, 0, 100),
    TUD_VENDOR_DESCRIPTOR(ITF_NUM_JTAG, STR_JTAG, EP_JTAG_OUT, EP_JTAG_IN, 64),
    TUD_CDC_DESCRIPTOR(ITF_NUM_CDC_CONSOLE, STR_CONSOLE, EP_CON_NOTIF, 8, EP_CON_OUT, EP_CON_IN, 64),
    TUD_CDC_DESCRIPTOR(ITF_NUM_CDC_UART, STR_UART, EP_UART_NOTIF, 8, EP_UART_OUT, EP_UART_IN, 64),
    MGMT_DESCRIPTOR(ITF_NUM_MGMT, STR_MGMT, EP_MGMT_OUT, EP_MGMT_IN),
    TUD_RPI_RESET_DESCRIPTOR(ITF_NUM_RESET, STR_RESET),
};
TU_VERIFY_STATIC(sizeof(desc_configuration) == CONFIG_TOTAL_LEN, "config descriptor length");

const uint8_t *tud_descriptor_configuration_cb(uint8_t index) {
    (void)index;
    return desc_configuration;
}

/* ---- BOS + Microsoft OS 2.0 descriptor set (WinUSB for itf 0, 5, 6) ---- */
#define VENDOR_REQUEST_MICROSOFT 1

/* Function subset: WINUSB compatible ID + DeviceInterfaceGUIDs (REG_MULTI_SZ). 160 bytes. */
#define MS_OS_20_WINUSB_FUNCTION_LEN 0xA0
#define MS_OS_20_WINUSB_FUNCTION(_itf, ...) \
    U16_TO_U8S_LE(0x0008), U16_TO_U8S_LE(MS_OS_20_SUBSET_HEADER_FUNCTION), _itf, 0, \
    U16_TO_U8S_LE(MS_OS_20_WINUSB_FUNCTION_LEN), \
    U16_TO_U8S_LE(0x0014), U16_TO_U8S_LE(MS_OS_20_FEATURE_COMPATBLE_ID), \
    'W', 'I', 'N', 'U', 'S', 'B', 0x00, 0x00, 0, 0, 0, 0, 0, 0, 0, 0, \
    U16_TO_U8S_LE(0x0084), U16_TO_U8S_LE(MS_OS_20_FEATURE_REG_PROPERTY), \
    U16_TO_U8S_LE(0x0007), U16_TO_U8S_LE(0x002A), \
    'D', 0, 'e', 0, 'v', 0, 'i', 0, 'c', 0, 'e', 0, 'I', 0, 'n', 0, 't', 0, 'e', 0, 'r', 0, \
    'f', 0, 'a', 0, 'c', 0, 'e', 0, 'G', 0, 'U', 0, 'I', 0, 'D', 0, 's', 0, 0, 0, \
    U16_TO_U8S_LE(0x0050), __VA_ARGS__, 0, 0, 0, 0

#define G(c) c, 0
#define MS_OS_20_DESC_LEN (0x0A + 0x08 + 2 * MS_OS_20_WINUSB_FUNCTION_LEN + RPI_RESET_MS_OS_20_DESC_LEN)

static const uint8_t desc_ms_os_20[] = {
    U16_TO_U8S_LE(0x000A), U16_TO_U8S_LE(MS_OS_20_SET_HEADER_DESCRIPTOR), U32_TO_U8S_LE(0x06030000),
    U16_TO_U8S_LE(MS_OS_20_DESC_LEN),
    U16_TO_U8S_LE(0x0008), U16_TO_U8S_LE(MS_OS_20_SUBSET_HEADER_CONFIGURATION), 0, 0,
    U16_TO_U8S_LE(MS_OS_20_DESC_LEN - 0x0A),
    /* {96e6bd4b-df68-4584-9744-2cfe7b529538} OpenSFP JTAG */
    MS_OS_20_WINUSB_FUNCTION(ITF_NUM_JTAG,
        G('{'), G('9'), G('6'), G('e'), G('6'), G('b'), G('d'), G('4'), G('b'), G('-'), G('d'), G('f'),
        G('6'), G('8'), G('-'), G('4'), G('5'), G('8'), G('4'), G('-'), G('9'), G('7'), G('4'), G('4'),
        G('-'), G('2'), G('c'), G('f'), G('e'), G('7'), G('b'), G('5'), G('2'), G('9'), G('5'), G('3'),
        G('8'), G('}')),
    /* {6fd3e395-95e6-42cb-bf90-5914f519470c} OpenSFP Mgmt */
    MS_OS_20_WINUSB_FUNCTION(ITF_NUM_MGMT,
        G('{'), G('6'), G('f'), G('d'), G('3'), G('e'), G('3'), G('9'), G('5'), G('-'), G('9'), G('5'),
        G('e'), G('6'), G('-'), G('4'), G('2'), G('c'), G('b'), G('-'), G('b'), G('f'), G('9'), G('0'),
        G('-'), G('5'), G('9'), G('1'), G('4'), G('f'), G('5'), G('1'), G('9'), G('4'), G('7'), G('0'),
        G('c'), G('}')),
    RPI_RESET_MS_OS_20_DESCRIPTOR(ITF_NUM_RESET),
};
TU_VERIFY_STATIC(sizeof(desc_ms_os_20) == MS_OS_20_DESC_LEN, "MS OS 2.0 descriptor length");

#define BOS_TOTAL_LEN (TUD_BOS_DESC_LEN + TUD_BOS_MICROSOFT_OS_DESC_LEN)
static const uint8_t desc_bos[] = {
    TUD_BOS_DESCRIPTOR(BOS_TOTAL_LEN, 1),
    TUD_BOS_MS_OS_20_DESCRIPTOR(MS_OS_20_DESC_LEN, VENDOR_REQUEST_MICROSOFT),
};

const uint8_t *tud_descriptor_bos_cb(void) { return desc_bos; }

bool tud_vendor_control_xfer_cb(uint8_t rhport, uint8_t stage, const tusb_control_request_t *request) {
    if (stage != CONTROL_STAGE_SETUP) return true;
    if (request->bmRequestType_bit.type == TUSB_REQ_TYPE_VENDOR &&
        request->bRequest == VENDOR_REQUEST_MICROSOFT && request->wIndex == 7)
        return tud_control_xfer(rhport, request, (void *)(uintptr_t)desc_ms_os_20, sizeof(desc_ms_os_20));
    return false;
}

/* ---- strings ---- */
static char serial_str[2 * PICO_UNIQUE_BOARD_ID_SIZE_BYTES + 1];
static const char *const strings[STR_COUNT] = {
    [STR_MANUF]   = "OpenSFP-USB",
    [STR_PRODUCT] = "OpenSFP-USB rev2 management",
    [STR_SERIAL]  = serial_str,
    [STR_JTAG]    = "OpenSFP JTAG (DirtyJTAG)",
    [STR_CONSOLE] = "OpenSFP console",
    [STR_UART]    = "OpenSFP FPGA UART",
    [STR_MGMT]    = "OpenSFP Mgmt",
    [STR_RESET]   = "Reset",
};

const uint16_t *tud_descriptor_string_cb(uint8_t index, uint16_t langid) {
    static uint16_t buf[1 + 32];
    (void)langid;
    size_t n;
    if (index == STR_LANG) {
        buf[1] = 0x0409;
        n = 1;
    } else {
        if (index >= STR_COUNT || !strings[index]) return NULL;
        if (index == STR_SERIAL && !serial_str[0])
            pico_get_unique_board_id_string(serial_str, sizeof(serial_str));
        const char *s = strings[index];
        n = strlen(s);
        if (n > 32) n = 32;
        for (size_t i = 0; i < n; i++) buf[1 + i] = (uint8_t)s[i];
    }
    buf[0] = (uint16_t)((TUSB_DESC_STRING << 8) | (2 * n + 2));
    return buf;
}
