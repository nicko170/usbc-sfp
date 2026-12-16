/* SPI NOR flash simulator (W25Q128JV-like) for host tests: JEDEC id, RDSR/WREN/WRSR with BP
 * protection, READ, page program (AND semantics, wraps inside the 256-byte page like real parts),
 * 4K/64K erase, WIP busy for a number of status polls, deep power-down release.
 * MIT License
 */
#ifndef OPENSFP_NOR_SIM_H
#define OPENSFP_NOR_SIM_H

#include "spi_nor.h"
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    uint8_t *mem;
    uint32_t size;
    uint8_t  jedec[3];
    uint8_t  sr1;
    bool     cs;
    uint8_t  cmd;
    uint32_t nbytes;       /* bytes clocked in this CS cycle */
    uint32_t addr;
    uint8_t  page[256];
    bool     page_dirty;
    uint32_t busy;         /* remaining RDSR polls reporting WIP */
    uint32_t ms;
    /* statistics / violations */
    uint32_t page_programs, sector_erases, block_erases, ops_without_wel, ops_while_busy, wrsr;
    bool     stuck_en;     /* fault injection: one bit that always reads 0 (stuck-at-0) */
    uint32_t stuck_addr;
    uint8_t  stuck_mask;
    bool     owned;        /* bus currently handed to the "RP2040" (asserted by the tests) */
    uint32_t access_without_ownership;
} nor_sim_t;

void          nor_sim_init(nor_sim_t *s, uint32_t size);
void          nor_sim_free(nor_sim_t *s);
spi_nor_ops_t nor_sim_ops(nor_sim_t *s);

#endif
