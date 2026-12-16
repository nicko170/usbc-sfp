/* Generic SPI NOR driver. See spi_nor.h.
 * MIT License
 */
#include "spi_nor.h"
#include "crc32.h"
#include <string.h>

#define CMD_WREN        0x06u
#define CMD_RDSR1       0x05u
#define CMD_WRSR1       0x01u
#define CMD_READ        0x03u
#define CMD_PP          0x02u
#define CMD_SE_4K       0x20u
#define CMD_BE_64K      0xD8u
#define CMD_JEDEC_ID    0x9Fu
#define CMD_RELEASE_PD  0xABu

#define SR1_WIP         0x01u
#define SR1_WEL         0x02u
#define SR1_BP_MASK     0x7Cu   /* BP0..BP2, TB, SEC (Winbond); BP0..BP3 + TB on others */

#define TMO_PP_MS       20u
#define TMO_SE_MS       1000u
#define TMO_BE_MS       4000u
#define TMO_WRSR_MS     100u

void spi_nor_init(spi_nor_t *nor, const spi_nor_ops_t *ops) {
    memset(nor, 0, sizeof(*nor));
    nor->ops = *ops;
}

static void cmd_simple(spi_nor_t *nor, uint8_t cmd) {
    nor->ops.cs(nor->ops.ctx, true);
    nor->ops.xfer(nor->ops.ctx, &cmd, NULL, 1);
    nor->ops.cs(nor->ops.ctx, false);
}

static void cmd_addr(spi_nor_t *nor, uint8_t cmd, uint32_t addr) {
    uint8_t hdr[4] = { cmd, (uint8_t)(addr >> 16), (uint8_t)(addr >> 8), (uint8_t)addr };
    nor->ops.xfer(nor->ops.ctx, hdr, NULL, sizeof(hdr));
}

int spi_nor_read_sr1(spi_nor_t *nor, uint8_t *sr1) {
    uint8_t cmd = CMD_RDSR1;
    nor->ops.cs(nor->ops.ctx, true);
    nor->ops.xfer(nor->ops.ctx, &cmd, NULL, 1);
    nor->ops.xfer(nor->ops.ctx, NULL, sr1, 1);
    nor->ops.cs(nor->ops.ctx, false);
    return NOR_OK;
}

static int wait_ready(spi_nor_t *nor, uint32_t timeout_ms) {
    uint32_t t0 = nor->ops.millis(nor->ops.ctx);
    for (;;) {
        uint8_t sr1;
        spi_nor_read_sr1(nor, &sr1);
        if (!(sr1 & SR1_WIP)) return NOR_OK;
        if ((uint32_t)(nor->ops.millis(nor->ops.ctx) - t0) > timeout_ms) return NOR_ERR_TIMEOUT;
        if (nor->ops.yield) nor->ops.yield(nor->ops.ctx);
    }
}

static int write_enable(spi_nor_t *nor) {
    cmd_simple(nor, CMD_WREN);
    uint8_t sr1;
    spi_nor_read_sr1(nor, &sr1);
    return (sr1 & SR1_WEL) ? NOR_OK : NOR_ERR_PROTECTED;
}

int spi_nor_probe(spi_nor_t *nor) {
    cmd_simple(nor, CMD_RELEASE_PD);   /* harmless if not in deep power-down */
    if (nor->ops.delay_us) nor->ops.delay_us(nor->ops.ctx, 50u);   /* tRES1 = 3 us (W25Q) */

    uint8_t cmd = CMD_JEDEC_ID;
    nor->ops.cs(nor->ops.ctx, true);
    nor->ops.xfer(nor->ops.ctx, &cmd, NULL, 1);
    nor->ops.xfer(nor->ops.ctx, NULL, nor->jedec, 3);
    nor->ops.cs(nor->ops.ctx, false);

    nor->size = 0;
    if (nor->jedec[0] == 0x00u || nor->jedec[0] == 0xFFu) return NOR_ERR_NO_DEVICE;
    uint8_t cap = nor->jedec[2];       /* capacity code: size = 2^cap bytes for 0x10..0x20 */
    if (cap < 0x10u || cap > 0x20u) return NOR_ERR_NO_DEVICE;
    uint32_t sz = (cap >= 24u) ? NOR_MAX_SIZE : (1u << cap);
    nor->size = sz;                    /* >16 MiB parts are used in 3-byte mode: lower 16 MiB only */
    return NOR_OK;
}

int spi_nor_unprotect(spi_nor_t *nor) {
    uint8_t sr1;
    spi_nor_read_sr1(nor, &sr1);
    if (!(sr1 & SR1_BP_MASK)) return NOR_OK;
    if (write_enable(nor) != NOR_OK) return NOR_ERR_PROTECTED;
    uint8_t buf[2] = { CMD_WRSR1, (uint8_t)(sr1 & ~SR1_BP_MASK) };
    nor->ops.cs(nor->ops.ctx, true);
    nor->ops.xfer(nor->ops.ctx, buf, NULL, 2);
    nor->ops.cs(nor->ops.ctx, false);
    int rc = wait_ready(nor, TMO_WRSR_MS);
    if (rc) return rc;
    spi_nor_read_sr1(nor, &sr1);
    return (sr1 & SR1_BP_MASK) ? NOR_ERR_PROTECTED : NOR_OK;   /* e.g. /WP low with SRP set */
}

static int check_range(const spi_nor_t *nor, uint32_t addr, uint32_t len) {
    if (!nor->size) return NOR_ERR_NO_DEVICE;
    if (addr > nor->size || len > nor->size - addr) return NOR_ERR_RANGE;
    return NOR_OK;
}

int spi_nor_read(spi_nor_t *nor, uint32_t addr, uint8_t *buf, size_t len) {
    int rc = check_range(nor, addr, (uint32_t)len);
    if (rc) return rc;
    nor->ops.cs(nor->ops.ctx, true);
    cmd_addr(nor, CMD_READ, addr);
    nor->ops.xfer(nor->ops.ctx, NULL, buf, len);
    nor->ops.cs(nor->ops.ctx, false);
    return NOR_OK;
}

int spi_nor_erase(spi_nor_t *nor, uint32_t addr, uint32_t len) {
    int rc = check_range(nor, addr, len);
    if (rc) return rc;
    if ((addr % NOR_SECTOR_SIZE) || (len % NOR_SECTOR_SIZE)) return NOR_ERR_ALIGN;
    while (len) {
        bool block = !(addr % NOR_BLOCK_SIZE) && len >= NOR_BLOCK_SIZE;
        if ((rc = write_enable(nor))) return rc;
        nor->ops.cs(nor->ops.ctx, true);
        cmd_addr(nor, block ? CMD_BE_64K : CMD_SE_4K, addr);
        nor->ops.cs(nor->ops.ctx, false);
        if ((rc = wait_ready(nor, block ? TMO_BE_MS : TMO_SE_MS))) return rc;
        uint32_t step = block ? NOR_BLOCK_SIZE : NOR_SECTOR_SIZE;
        addr += step;
        len -= step;
    }
    return NOR_OK;
}

int spi_nor_program(spi_nor_t *nor, uint32_t addr, const uint8_t *data, size_t len) {
    int rc = check_range(nor, addr, (uint32_t)len);
    if (rc) return rc;
    while (len) {
        size_t chunk = NOR_PAGE_SIZE - (addr % NOR_PAGE_SIZE);   /* never cross a page boundary */
        if (chunk > len) chunk = len;
        if ((rc = write_enable(nor))) return rc;
        nor->ops.cs(nor->ops.ctx, true);
        cmd_addr(nor, CMD_PP, addr);
        nor->ops.xfer(nor->ops.ctx, data, NULL, chunk);
        nor->ops.cs(nor->ops.ctx, false);
        if ((rc = wait_ready(nor, TMO_PP_MS))) return rc;
        addr += (uint32_t)chunk;
        data += chunk;
        len -= chunk;
    }
    return NOR_OK;
}

int spi_nor_crc32(spi_nor_t *nor, uint32_t addr, uint32_t len, uint32_t *crc_out) {
    int rc = check_range(nor, addr, len);
    if (rc) return rc;
    uint8_t buf[256];
    uint32_t crc = 0;
    nor->ops.cs(nor->ops.ctx, true);
    cmd_addr(nor, CMD_READ, addr);
    while (len) {
        size_t k = len < sizeof(buf) ? len : sizeof(buf);
        nor->ops.xfer(nor->ops.ctx, NULL, buf, k);
        crc = crc32_update(crc, buf, k);
        len -= (uint32_t)k;
    }
    nor->ops.cs(nor->ops.ctx, false);
    *crc_out = crc;
    return NOR_OK;
}
