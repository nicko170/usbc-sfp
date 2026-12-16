/* Emits "<name> <sizeof> <hex bytes>" for each management struct filled with distinct sentinels.
 * Compiled by build.rs against firmware/rp2040/src; the Rust parsers must recover every sentinel. */
#include <stdio.h>
#include <string.h>
#include "mgmt_proto.h"
#include "frame.h"

static void dump(const char *name, const void *p, size_t n) {
    printf("%s %zu ", name, n);
    for (size_t i = 0; i < n; i++) printf("%02x", ((const uint8_t *)p)[i]);
    printf("\n");
}

int main(void) {
    mgmt_info_t i; memset(&i, 0, sizeof i);
    i.magic = MGMT_INFO_MAGIC; i.fw_version = 0x0102; i.proto_version = 0x0304; i.max_payload = 0x0506;
    i.djtag_version = 7; i.reserved = 8; strcpy(i.build, "sentinel-build-01");
    dump("info", &i, sizeof i);

    mgmt_flash_info_t f; memset(&f, 0, sizeof f);
    f.jedec[0] = 0xEF; f.jedec[1] = 0x40; f.jedec[2] = 0x18; f.sr1 = 0x1C; f.size = 0x01000000;
    dump("flash", &f, sizeof f);

    mgmt_fpga_status_t s; memset(&s, 0, sizeof s);
    s.state = 3; s.done = 1; s.ready = 1; s.flash_owned = 0; s.configs_ok = 0x11223344;
    s.config_failures = 0x55667788; s.power_faults = 0x99AABBCC; s.last_config_ms = 0xDDEEFF01;
    dump("fpga", &s, sizeof s);

    mgmt_sfp_status_t p; memset(&p, 0, sizeof p);
    p.state = 4; p.flags = MGMT_SFP_F_INFO | MGMT_SFP_F_DDM | MGMT_SFP_F_10G; p.power_level = 2; p.connector = 7;
    p.temp_mC = -12345; p.vcc_mV = 3310; p.tx_bias_uA = 6200; p.tx_power_nW = 562000; p.rx_power_nW = 316000;
    p.alarm_flags = 0x1234; p.warn_flags = 0x5678; p.wavelength_nm = 850; p.br_nominal_mbd = 10300;
    memcpy(p.vendor, "VENDOR-SENTINEL ", 16); memcpy(p.part, "PART-SENTINEL-01", 16);
    memcpy(p.serial, "SERIAL-SENTINEL ", 16); memcpy(p.rev, "A1  ", 4);
    p.insertions = 0xA1A2A3A4; p.i2c_errors = 0xB1B2B3B4;
    dump("sfp", &p, sizeof p);

    /* framing: golden FLASH_WRITE vector via the C encoder */
    uint8_t out[FRAME_MAX_LEN]; uint8_t pl[10] = {0,1,2,3,4,5,6,7,8,9};
    size_t n = frame_encode(out, sizeof out, 0x13, 7, 0, pl, 10);
    dump("frame", out, n);
    return 0;
}
