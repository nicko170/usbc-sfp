/* OpenSFP-USB rev2 — image header build/validate. See image_header.h.
 * MIT License
 */
#include "image_header.h"
#include "crc32.h"
#include <stddef.h>
#include <string.h>

void image_header_build(image_header_t *h, uint16_t slot, uint32_t addr, uint32_t len, uint32_t crc,
                        uint32_t ver) {
    memset(h, 0, sizeof(*h));
    h->magic = IMAGE_MAGIC;
    h->hdr_version = IMAGE_HDR_VERSION;
    h->slot = slot;
    h->image_addr = addr;
    h->image_len = len;
    h->image_crc32 = crc;
    h->image_version = ver;
    h->hdr_crc32 = crc32_calc(h, offsetof(image_header_t, hdr_crc32));
}

bool image_header_valid(const image_header_t *h) {
    if (h->magic != IMAGE_MAGIC || h->hdr_version != IMAGE_HDR_VERSION) return false;
    return h->hdr_crc32 == crc32_calc(h, offsetof(image_header_t, hdr_crc32));
}
