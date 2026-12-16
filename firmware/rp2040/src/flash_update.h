/* OpenSFP-USB rev2 — FPGA configuration-flash update path (RP2040 owns the SPI bus while the
 * FPGA is held in reconfiguration). Ownership is obtained through the hold/release callbacks
 * (fpga_ctrl in the firmware, a stub in the host tests); every flash operation is refused with
 * MGMT_ST_NOT_OWNER unless flash_update_acquire() succeeded.
 * MIT License
 */
#ifndef OPENSFP_FLASH_UPDATE_H
#define OPENSFP_FLASH_UPDATE_H

#include "image_header.h"
#include "spi_nor.h"
#include <stdbool.h>
#include <stdint.h>

#define FLASH_ACQUIRE_TIMEOUT_MS  100u
#define FLASH_HOLD_IDLE_TIMEOUT_MS 30000u   /* host silent this long while holding -> auto-release */

typedef struct {
    void *ctx;
    bool (*hold)(void *ctx);                        /* true once the RP2040 owns the bus */
    void (*release)(void *ctx, bool reconfigure);
} flash_update_ops_t;

typedef struct {
    flash_update_ops_t ops;
    spi_nor_t          nor;
    bool               acquired;
    bool               golden_ok;      /* acquired with MGMT_FLASH_F_GOLDEN */
    bool               header_dropped; /* header sector already invalidated this session */
    uint32_t           last_activity_ms;
    uint32_t           bytes_written, sectors_erased;
} flash_update_t;

void    flash_update_init(flash_update_t *fu, const flash_update_ops_t *ops, const spi_nor_ops_t *nor_ops);
/* All return MGMT_ST_* codes. */
uint8_t flash_update_acquire(flash_update_t *fu, uint8_t jedec[3], uint8_t *sr1, uint32_t *size);
uint8_t flash_update_acquire2(flash_update_t *fu, uint8_t flags, uint8_t jedec[3], uint8_t *sr1, uint32_t *size);
/* CRC-checks [addr, addr+len) against `crc`, then writes the OSFP header (slot 1 for the update
 * address, 0 for golden). Header untouched on any failure. */
uint8_t flash_update_commit(flash_update_t *fu, uint32_t addr, uint32_t len, uint32_t crc, uint32_t version);
uint8_t flash_update_read_header(flash_update_t *fu, image_header_t *h, bool *valid);
void    flash_update_touch(flash_update_t *fu, uint32_t now_ms);   /* any host activity */
void    flash_update_tick(flash_update_t *fu, uint32_t now_ms);    /* idle auto-release (reconfigure) */
/* The bus was taken away underneath us (power off, reconfigure): forget ownership. */
void    flash_update_bus_lost(flash_update_t *fu);
uint8_t flash_update_release(flash_update_t *fu, bool reconfigure);
uint8_t flash_update_erase(flash_update_t *fu, uint32_t addr, uint32_t len);
uint8_t flash_update_write(flash_update_t *fu, uint32_t addr, const uint8_t *data, uint32_t len);
uint8_t flash_update_read(flash_update_t *fu, uint32_t addr, uint8_t *buf, uint32_t len);
uint8_t flash_update_crc32(flash_update_t *fu, uint32_t addr, uint32_t len, uint32_t *crc);

#endif
