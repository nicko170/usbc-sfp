/* OpenSFP-USB rev2 — FPGA configuration-flash update path. See flash_update.h.
 * MIT License
 */
#include "flash_update.h"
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

void flash_update_init(flash_update_t *fu, const flash_update_ops_t *ops, const spi_nor_ops_t *nor_ops) {
    memset(fu, 0, sizeof(*fu));
    fu->ops = *ops;
    spi_nor_init(&fu->nor, nor_ops);
}

uint8_t flash_update_acquire(flash_update_t *fu, uint8_t jedec[3], uint8_t *sr1, uint32_t *size) {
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
    }
    int rc = spi_nor_probe(&fu->nor);
    if (rc == NOR_OK) rc = spi_nor_unprotect(&fu->nor);
    if (jedec) memcpy(jedec, fu->nor.jedec, 3);
    if (sr1) spi_nor_read_sr1(&fu->nor, sr1);
    if (size) *size = fu->nor.size;
    if (rc != NOR_OK) {
        fu->ops.release(fu->ops.ctx, false);
        fu->acquired = false;
    }
    return map_nor(rc);
}

uint8_t flash_update_release(flash_update_t *fu, bool reconfigure) {
    if (!fu->acquired) return MGMT_ST_NOT_OWNER;
    fu->ops.release(fu->ops.ctx, reconfigure);
    fu->acquired = false;
    return MGMT_ST_OK;
}

uint8_t flash_update_erase(flash_update_t *fu, uint32_t addr, uint32_t len) {
    if (!fu->acquired) return MGMT_ST_NOT_OWNER;
    uint8_t st = map_nor(spi_nor_erase(&fu->nor, addr, len));
    if (st == MGMT_ST_OK) fu->sectors_erased += len / NOR_SECTOR_SIZE;
    return st;
}

uint8_t flash_update_write(flash_update_t *fu, uint32_t addr, const uint8_t *data, uint32_t len) {
    if (!fu->acquired) return MGMT_ST_NOT_OWNER;
    uint8_t st = map_nor(spi_nor_program(&fu->nor, addr, data, len));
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
