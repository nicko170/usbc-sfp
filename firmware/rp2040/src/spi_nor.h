/* Generic SPI NOR (W25Q/GD25/IS25/MX25 family, 3-byte addressing, <= 16 MiB) — portable driver
 * used by flash_update for the FPGA configuration flash. Bus access goes through spi_nor_ops_t so
 * the same code runs against the RP2040 SPI1 block and the host-side flash simulator.
 * MIT License
 */
#ifndef OPENSFP_SPI_NOR_H
#define OPENSFP_SPI_NOR_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define NOR_PAGE_SIZE      256u
#define NOR_SECTOR_SIZE    4096u
#define NOR_BLOCK_SIZE     65536u
#define NOR_MAX_SIZE       (16u * 1024u * 1024u)  /* 3-byte addressing limit */

/* status codes */
#define NOR_OK              0
#define NOR_ERR_TIMEOUT    -1
#define NOR_ERR_ALIGN      -2
#define NOR_ERR_RANGE      -3
#define NOR_ERR_NO_DEVICE  -4
#define NOR_ERR_PROTECTED  -5

typedef struct {
    void     *ctx;
    void     (*cs)(void *ctx, bool asserted);
    void     (*xfer)(void *ctx, const uint8_t *tx, uint8_t *rx, size_t n); /* tx or rx may be NULL */
    uint32_t (*millis)(void *ctx);
    void     (*yield)(void *ctx);  /* optional: called while polling WIP (keep USB alive) */
    void     (*delay_us)(void *ctx, uint32_t us);   /* optional */
} spi_nor_ops_t;

typedef struct {
    spi_nor_ops_t ops;
    uint8_t       jedec[3];
    uint32_t      size;      /* bytes, 0 until probed */
} spi_nor_t;

void spi_nor_init(spi_nor_t *nor, const spi_nor_ops_t *ops);
int  spi_nor_probe(spi_nor_t *nor);                 /* wake, read JEDEC id, derive size */
int  spi_nor_read_sr1(spi_nor_t *nor, uint8_t *sr1);
int  spi_nor_unprotect(spi_nor_t *nor);             /* clear SR1 block-protect bits if set */
int  spi_nor_read(spi_nor_t *nor, uint32_t addr, uint8_t *buf, size_t len);
int  spi_nor_erase(spi_nor_t *nor, uint32_t addr, uint32_t len);   /* 4 KiB aligned */
int  spi_nor_program(spi_nor_t *nor, uint32_t addr, const uint8_t *data, size_t len);
int  spi_nor_crc32(spi_nor_t *nor, uint32_t addr, uint32_t len, uint32_t *crc_out);

#endif
