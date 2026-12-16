/* LD_PRELOAD libusb-1.0 shim: presents ONE fake USB device (VID 0x1209 / PID 0x10AD) to the real
 * openFPGALoader and routes the dirtyJtag bulk endpoints into the firmware's DirtyJTAG engine
 * (djtag -> jtag_core -> tap_sim).
 *
 * Symbols implemented = every libusb_* call reachable from src/dirtyJtag.cpp and the
 * libusb_ll device-open path used with --vid/--pid (openFPGALoader 552c8e2):
 *   libusb_init, libusb_exit, libusb_get_device_list, libusb_free_device_list,
 *   libusb_get_bus_number, libusb_get_device_address, libusb_get_device_descriptor,
 *   libusb_open, libusb_close, libusb_claim_interface, libusb_release_interface,
 *   libusb_bulk_transfer, libusb_get_string_descriptor_ascii, libusb_strerror.
 * Env: OFL_SHIM_IDCODE (default 0x0001681B), OFL_SHIM_VERSION (2|3, default 3).
 * MIT License
 */
#define _GNU_SOURCE
#include "djtag.h"
#include "jtag_core.h"
#include "tap_sim.h"

#include <libusb.h>
#include <stdlib.h>
#include <string.h>

#define EP_OUT 0x01
#define EP_IN  0x82

static struct {
    bool       up;
    jtag_core_t jtag;
    djtag_t    dj;
    uint8_t    q[1 << 16];
    size_t     qn, qpos;
    uint32_t   now_ms;
    bool       claimed;
} S;

static int fake_dev_token, fake_handle_token;

static void shim_out(void *ctx, const uint8_t *data, size_t len) {
    (void)ctx;
    if (S.qn + len > sizeof(S.q)) { S.qn = S.qpos = 0; }
    memcpy(S.q + S.qn, data, len);
    S.qn += len;
}

static void bring_up(void) {
    if (S.up) return;
    const char *e = getenv("OFL_SHIM_IDCODE");
    uint32_t idcode = e ? (uint32_t)strtoul(e, NULL, 0) : 0x0001681Bu;
    e = getenv("OFL_SHIM_VERSION");
    uint8_t ver = (e && atoi(e) == 2) ? 2 : 3;
    memset(&S, 0, sizeof S);
    tap_sim_reset(idcode);
    jtag_core_init(&S.jtag, 6000);
    jtag_core_enable(&S.jtag, true);
    djtag_init(&S.dj, &S.jtag, ver, shim_out, NULL);
    S.up = true;
}

int libusb_init(libusb_context **ctx) {
    if (ctx) *ctx = (libusb_context *)&fake_dev_token;
    bring_up();
    return 0;
}
void libusb_exit(libusb_context *ctx) { (void)ctx; }

ssize_t libusb_get_device_list(libusb_context *ctx, libusb_device ***list) {
    (void)ctx;
    libusb_device **l = calloc(2, sizeof(*l));
    l[0] = (libusb_device *)&fake_dev_token;
    *list = l;
    return 1;
}
void libusb_free_device_list(libusb_device **list, int unref) { (void)unref; free(list); }
uint8_t libusb_get_bus_number(libusb_device *dev) { (void)dev; return 1; }
uint8_t libusb_get_device_address(libusb_device *dev) { (void)dev; return 2; }

int libusb_get_device_descriptor(libusb_device *dev, struct libusb_device_descriptor *d) {
    (void)dev;
    memset(d, 0, sizeof(*d));
    d->bLength = LIBUSB_DT_DEVICE_SIZE;
    d->bDescriptorType = LIBUSB_DT_DEVICE;
    d->bcdUSB = 0x0200;
    d->bMaxPacketSize0 = 64;
    d->idVendor = 0x1209;
    d->idProduct = 0x10AD;
    d->bcdDevice = 0x0100;
    d->iManufacturer = 1;
    d->iProduct = 2;
    d->iSerialNumber = 3;
    d->bNumConfigurations = 1;
    return 0;
}

int libusb_open(libusb_device *dev, libusb_device_handle **h) {
    (void)dev;
    *h = (libusb_device_handle *)&fake_handle_token;
    return 0;
}
void libusb_close(libusb_device_handle *h) { (void)h; }
int libusb_claim_interface(libusb_device_handle *h, int intf) {
    (void)h;
    if (intf != 0) return LIBUSB_ERROR_NOT_FOUND;   /* the dirtyJTAG interface is #0 */
    S.claimed = true;
    return 0;
}
int libusb_release_interface(libusb_device_handle *h, int intf) { (void)h; (void)intf; S.claimed = false; return 0; }

int libusb_get_string_descriptor_ascii(libusb_device_handle *h, uint8_t idx, unsigned char *data, int len) {
    (void)h;
    static const char *const str[] = { "", "OpenSFP", "OpenSFP-USB Mgmt", "0123456789ABCDEF" };
    if (idx == 0 || idx > 3) return LIBUSB_ERROR_INVALID_PARAM;
    int n = (int)strlen(str[idx]);
    if (n >= len) n = len - 1;
    memcpy(data, str[idx], (size_t)n);
    data[n] = 0;
    return n;
}

int libusb_bulk_transfer(libusb_device_handle *h, unsigned char ep, unsigned char *data, int len,
                         int *actual, unsigned int timeout) {
    (void)h; (void)timeout;
    if (!S.claimed) return LIBUSB_ERROR_NOT_FOUND;
    if (ep == EP_OUT) {
        S.now_ms += 1;
        djtag_feed(&S.dj, data, (size_t)len, S.now_ms);
        if (actual) *actual = len;
        return 0;
    }
    if (ep == EP_IN) {
        size_t avail = S.qn - S.qpos;
        if (!avail) { if (actual) *actual = 0; S.qn = S.qpos = 0; return LIBUSB_ERROR_TIMEOUT; }
        size_t k = avail < (size_t)len ? avail : (size_t)len;
        if (k > 64) k = 64;                         /* one full-speed bulk packet per transfer */
        memcpy(data, S.q + S.qpos, k);
        S.qpos += k;
        if (S.qpos == S.qn) S.qn = S.qpos = 0;
        if (actual) *actual = (int)k;
        return 0;
    }
    return LIBUSB_ERROR_INVALID_PARAM;
}

const char *libusb_strerror(int errcode) { (void)errcode; return "libusb shim error"; }
