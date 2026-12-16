/* OpenSFP-USB rev2 — image header at FLASH_LAYOUT.header_addr (C5). Written by the RP2040
 * updater after the image CRC verified; blank (0xFF) or corrupt means "no valid header".
 * MIT License
 */
#ifndef OPENSFP_IMAGE_HEADER_H
#define OPENSFP_IMAGE_HEADER_H

#include <stdbool.h>
#include <stdint.h>

#define IMAGE_MAGIC        0x5046534Fu   /* "OSFP" little-endian */
#define IMAGE_HDR_VERSION  1u

typedef struct __attribute__((packed)) {
    uint32_t magic;
    uint16_t hdr_version;
    uint16_t slot;                       /* 0 golden, 1 update */
    uint32_t image_addr, image_len, image_crc32;   /* CRC-32/ISO-HDLC (crc32.c) */
    uint32_t image_version;
    uint32_t hdr_crc32;                  /* over all preceding bytes */
} image_header_t;                        /* 28 bytes */

_Static_assert(sizeof(image_header_t) == 28, "image_header_t layout");

void image_header_build(image_header_t *h, uint16_t slot, uint32_t addr, uint32_t len, uint32_t crc,
                        uint32_t ver);
bool image_header_valid(const image_header_t *h);

#endif
