/* OpenSFP-USB rev2 — FPGA configuration-flash update path. See flash_update.h.
 * MIT License
 */
#include "flash_update.h"
#include "crc32.h"
#include "flash_layout.h"
#include "mgmt_proto.h"
#include <string.h>

static uint8_t map_nor(int rc) {
    switch (rc) {
    case NOR_OK:            return MGMT_ST_OK;
    case NOR_ERR_TIMEOUT:   return MGMT_ST_TIMEOUT;
    case NOR_ERR_ALIGN:
    case NOR_ERR_RANGE:     return MGMT_ST_BAD_ARG;
    case NOR_ERR_NO_DEVICE: return MGMT_ST_NO_DEVICE;
    case NOR_ERR_PROTECTED: return MGMT_ST_PROTECTED;
    default:                return MGMT_ST_IO;
    }
}

#if FLASH_MULTIBOOT
const flash_layout_t FLASH_LAYOUT = { 0x800000u, 0x000000u, 0x7FF000u, 0x800000u, 0xFFF000u, true };
#else
const flash_layout_t FLASH_LAYOUT = { 0x000000u, 0x000000u, 0xFFF000u, 0xFFF000u, 0xFFF000u, true };
#endif

/* Multiboot: updates only ever touch [0, 0x800000), so an interrupted update leaves the golden image at
 * 0x800000 intact and the FPGA falls back to it. Single-image layout: the only image is the golden
 * image, so it is protected too and a failed update needs JTAG/BOOTSEL recovery (MGMT_PROTOCOL.md 5). */
static bool overlaps(uint32_t a, uint32_t alen, uint32_t b, uint32_t blen) {
    return (uint64_t)a < (uint64_t)b + blen && (uint64_t)b < (uint64_t)a + alen;
}

/* MGMT_ST_OK if [addr, addr+len) may be erased/programmed right now. Range errors are left to the
 * NOR driver (BAD_ARG) so callers see the same status as before. */
static uint8_t check_access(const flash_update_t *fu, uint32_t addr, uint32_t len) {
    if (len == 0) return MGMT_ST_OK;
    if (fu->nor.size && (addr > fu->nor.size || len > fu->nor.size - addr)) return MGMT_ST_OK;
    if (overlaps(addr, len, FLASH_LAYOUT.header_addr, NOR_SECTOR_SIZE)) return MGMT_ST_PROTECTED;
    if (FLASH_LAYOUT.protect_golden && !fu->golden_ok &&
        overlaps(addr, len, FLASH_LAYOUT.golden_addr, FLASH_LAYOUT.golden_size))
        return MGMT_ST_PROTECTED;
    return MGMT_ST_OK;
}

/* First erase/write that touches the update image: drop the header so an interrupted update (USB pull,
 * host crash) cannot leave a valid header vouching for a half-written image. */
static uint8_t invalidate_header(flash_update_t *fu, uint32_t addr, uint32_t len) {
    if (fu->header_dropped || len == 0) return MGMT_ST_OK;
    /* The header describes the update image (== the single image when golden and update coincide), so
     * touching the golden slot of a multiboot layout does not invalidate it. */
    if (!overlaps(addr, len, FLASH_LAYOUT.update_addr, FLASH_LAYOUT.update_size)) return MGMT_ST_OK;
    image_header_t h;
    int rc = spi_nor_read(&fu->nor, FLASH_LAYOUT.header_addr, (uint8_t *)&h, sizeof(h));
    if (rc == NOR_OK && image_header_valid(&h))
        rc = spi_nor_erase(&fu->nor, FLASH_LAYOUT.header_addr, NOR_SECTOR_SIZE);
    if (rc != NOR_OK) return map_nor(rc);
    fu->header_dropped = true;
    return MGMT_ST_OK;
}

void flash_update_init(flash_update_t *fu, const flash_update_ops_t *ops, const spi_nor_ops_t *nor_ops) {
    memset(fu, 0, sizeof(*fu));
    fu->ops = *ops;
    spi_nor_init(&fu->nor, nor_ops);
}

uint8_t flash_update_acquire(flash_update_t *fu, uint8_t jedec[3], uint8_t *sr1, uint32_t *size) {
    return flash_update_acquire2(fu, 0, jedec, sr1, size);
}

uint8_t flash_update_acquire2(flash_update_t *fu, uint8_t flags, uint8_t jedec[3], uint8_t *sr1, uint32_t *size) {
    if (flags & ~MGMT_FLASH_F_GOLDEN) return MGMT_ST_BAD_ARG;
    if (!fu->acquired) {
        const spi_nor_ops_t *o = &fu->nor.ops;
        uint32_t t0 = o->millis(o->ctx);
        while (!fu->ops.hold(fu->ops.ctx)) {
            if ((uint32_t)(o->millis(o->ctx) - t0) > FLASH_ACQUIRE_TIMEOUT_MS) {
                fu->ops.release(fu->ops.ctx, false);
                return MGMT_ST_BUSY;   /* FPGA not powered or hold refused */
            }
            if (o->yield) o->yield(o->ctx);
        }
        fu->acquired = true;
        fu->header_dropped = false;
    }
    fu->golden_ok = (flags & MGMT_FLASH_F_GOLDEN) != 0;
    int rc = spi_nor_probe(&fu->nor);
    if (rc == NOR_OK) rc = spi_nor_unprotect(&fu->nor);
    if (jedec) memcpy(jedec, fu->nor.jedec, 3);
    if (sr1) spi_nor_read_sr1(&fu->nor, sr1);
    if (size) *size = fu->nor.size;
    if (rc != NOR_OK) {
        fu->ops.release(fu->ops.ctx, false);
        fu->acquired = false;
        fu->golden_ok = false;
    }
    return map_nor(rc);
}

void flash_update_bus_lost(flash_update_t *fu) {
    fu->acquired = false;
    fu->golden_ok = false;
    fu->header_dropped = false;
}

uint8_t flash_update_release(flash_update_t *fu, bool reconfigure) {
    if (!fu->acquired) return MGMT_ST_NOT_OWNER;
    fu->ops.release(fu->ops.ctx, reconfigure);
    fu->acquired = false;
    fu->golden_ok = false;
    return MGMT_ST_OK;
}

uint8_t flash_update_erase(flash_update_t *fu, uint32_t addr, uint32_t len) {
    if (!fu->acquired) return MGMT_ST_NOT_OWNER;
    uint8_t st = check_access(fu, addr, len);
    if (st) return st;
    st = invalidate_header(fu, addr, len);
    if (st) return st;
    st = map_nor(spi_nor_erase(&fu->nor, addr, len));
    if (st == MGMT_ST_OK) fu->sectors_erased += len / NOR_SECTOR_SIZE;
    return st;
}

/* Read back what was just programmed and compare (stuck bits, marginal cells). */
static uint8_t verify(flash_update_t *fu, uint32_t addr, const uint8_t *data, uint32_t len) {
    uint8_t buf[256];
    while (len) {
        uint32_t k = len < sizeof(buf) ? len : (uint32_t)sizeof(buf);
        int rc = spi_nor_read(&fu->nor, addr, buf, k);
        if (rc) return map_nor(rc);
        if (memcmp(buf, data, k) != 0) return MGMT_ST_IO;
        addr += k;
        data += k;
        len -= k;
    }
    return MGMT_ST_OK;
}

uint8_t flash_update_write(flash_update_t *fu, uint32_t addr, const uint8_t *data, uint32_t len) {
    if (!fu->acquired) return MGMT_ST_NOT_OWNER;
    uint8_t st = check_access(fu, addr, len);
    if (st) return st;
    st = invalidate_header(fu, addr, len);
    if (st) return st;
    st = map_nor(spi_nor_program(&fu->nor, addr, data, len));
    if (st == MGMT_ST_OK) st = verify(fu, addr, data, len);
    if (st == MGMT_ST_OK) fu->bytes_written += len;
    return st;
}

uint8_t flash_update_read(flash_update_t *fu, uint32_t addr, uint8_t *buf, uint32_t len) {
    if (!fu->acquired) return MGMT_ST_NOT_OWNER;
    return map_nor(spi_nor_read(&fu->nor, addr, buf, len));
}

uint8_t flash_update_crc32(flash_update_t *fu, uint32_t addr, uint32_t len, uint32_t *crc) {
    if (!fu->acquired) return MGMT_ST_NOT_OWNER;
    return map_nor(spi_nor_crc32(&fu->nor, addr, len, crc));
}

uint8_t flash_update_commit(flash_update_t *fu, uint32_t addr, uint32_t len, uint32_t crc, uint32_t version) {
    if (!fu->acquired) return MGMT_ST_NOT_OWNER;
    bool is_golden = addr == FLASH_LAYOUT.golden_addr;
    bool is_update = addr == FLASH_LAYOUT.update_addr;   /* in the single-image layout both are true */
    if (!is_golden && !is_update) return MGMT_ST_BAD_ARG;
    bool single = FLASH_LAYOUT.golden_addr == FLASH_LAYOUT.update_addr;
    uint32_t max = is_update ? FLASH_LAYOUT.update_size : FLASH_LAYOUT.golden_size;
    if (len == 0 || len > max) return MGMT_ST_BAD_ARG;
    if (is_golden && FLASH_LAYOUT.protect_golden && !fu->golden_ok) return MGMT_ST_PROTECTED;

    uint32_t got = 0;
    int rc = spi_nor_crc32(&fu->nor, addr, len, &got);
    if (rc) return map_nor(rc);
    if (got != crc) return MGMT_ST_BAD_ARG;            /* header left untouched */

    /* Multiboot: the header vouches for the update image only. A verified golden image needs no
     * header and must not replace the update image's. */
    if (is_golden && !single) return MGMT_ST_OK;

    image_header_t h;
    image_header_build(&h, is_update && !single ? 1 : 0, addr, len, crc, version);
    rc = spi_nor_erase(&fu->nor, FLASH_LAYOUT.header_addr, NOR_SECTOR_SIZE);
    if (rc) return map_nor(rc);
    rc = spi_nor_program(&fu->nor, FLASH_LAYOUT.header_addr, (const uint8_t *)&h, sizeof(h));
    if (rc) return map_nor(rc);
    uint8_t st = verify(fu, FLASH_LAYOUT.header_addr, (const uint8_t *)&h, sizeof(h));
    if (st == MGMT_ST_OK) fu->header_dropped = false;   /* a later erase must drop the new header too */
    return st;
}

uint8_t flash_update_read_header(flash_update_t *fu, image_header_t *h, bool *valid) {
    if (!fu->acquired) return MGMT_ST_NOT_OWNER;
    int rc = spi_nor_read(&fu->nor, FLASH_LAYOUT.header_addr, (uint8_t *)h, sizeof(*h));
    if (rc) return map_nor(rc);
    *valid = image_header_valid(h);
    return MGMT_ST_OK;
}

void flash_update_touch(flash_update_t *fu, uint32_t now_ms) { fu->last_activity_ms = now_ms; }

void flash_update_tick(flash_update_t *fu, uint32_t now_ms) {
    if (!fu->acquired) return;
    if ((uint32_t)(now_ms - fu->last_activity_ms) >= FLASH_HOLD_IDLE_TIMEOUT_MS)
        flash_update_release(fu, true);               /* host vanished: let the FPGA boot; no header */
}
