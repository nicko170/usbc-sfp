/* SPI NOR flash simulator. See nor_sim.h.
 * MIT License
 */
#include "nor_sim.h"
#include <stdlib.h>
#include <string.h>

#define WIP 0x01u
#define WEL 0x02u
#define BP  0x7Cu

void nor_sim_init(nor_sim_t *s, uint32_t size) {
    memset(s, 0, sizeof(*s));
    s->size = size;
    s->mem = malloc(size);
    memset(s->mem, 0xFF, size);
    s->jedec[0] = 0xEF; s->jedec[1] = 0x40; s->jedec[2] = 0x18;   /* W25Q128JV */
}

void nor_sim_free(nor_sim_t *s) { free(s->mem); s->mem = NULL; }

static void stuck(nor_sim_t *s) { if (s->stuck_en) s->mem[s->stuck_addr] &= (uint8_t)~s->stuck_mask; }

static bool may_write(nor_sim_t *s) {
    if (s->busy) { s->ops_while_busy++; return false; }
    if (!(s->sr1 & WEL)) { s->ops_without_wel++; return false; }
    return true;
}

static void cs(void *ctx, bool asserted) {
    nor_sim_t *s = (nor_sim_t *)ctx;
    if (!s->owned) s->access_without_ownership++;
    if (asserted) {
        s->cs = true;
        s->nbytes = 0;
        s->addr = 0;
        s->page_dirty = false;
        return;
    }
    /* CS rising edge: commit */
    s->cs = false;
    switch (s->cmd) {
    case 0x02:
        if (s->nbytes > 4 && may_write(s)) {
            if (!(s->sr1 & BP)) {
                uint32_t base = s->addr & ~0xFFu;
                for (int i = 0; i < 256; i++) s->mem[base + (uint32_t)i] &= s->page[i];
                stuck(s);
            }
            s->page_programs++;
            s->busy = 3;
        }
        s->sr1 &= (uint8_t)~WEL;
        break;
    case 0x20:
    case 0xD8:
        if (s->nbytes == 4 && may_write(s)) {
            uint32_t len = s->cmd == 0x20 ? 4096u : 65536u;
            uint32_t base = s->addr & ~(len - 1u);
            if (!(s->sr1 & BP)) { memset(s->mem + base, 0xFF, len); stuck(s); }
            if (s->cmd == 0x20) s->sector_erases++; else s->block_erases++;
            s->busy = s->cmd == 0x20 ? 10 : 40;
        }
        s->sr1 &= (uint8_t)~WEL;
        break;
    case 0x01:
        if (s->nbytes >= 2 && may_write(s)) { s->wrsr++; s->busy = 2; }
        s->sr1 &= (uint8_t)~WEL;
        break;
    default:
        break;
    }
}

static uint8_t byte(nor_sim_t *s, uint8_t in) {
    uint32_t i = s->nbytes++;
    if (i == 0) {
        s->cmd = in;
        if (in == 0x06 && !s->busy) s->sr1 |= WEL;
        if (s->cmd == 0x02) memset(s->page, 0xFF, sizeof(s->page));
        return 0xFF;
    }
    switch (s->cmd) {
    case 0x9F:
        return i <= 3 ? s->jedec[i - 1] : 0xFF;
    case 0x05: {
        uint8_t v = (uint8_t)(s->sr1 | (s->busy ? WIP : 0));
        if (s->busy) s->busy--;
        return v;
    }
    case 0x01:
        if (i == 1 && (s->sr1 & WEL)) s->sr1 = (uint8_t)((s->sr1 & (WIP | WEL)) | (in & BP));
        return 0xFF;
    case 0x03:
        if (i <= 3) { s->addr = (s->addr << 8) | in; return 0xFF; }
        if (s->busy) { s->ops_while_busy++; return 0xFF; }
        return s->mem[(s->addr + (i - 4)) % s->size];
    case 0x02:
        if (i <= 3) { s->addr = (s->addr << 8) | in; return 0xFF; }
        s->page[(s->addr + (i - 4)) & 0xFFu] &= in;    /* wraps inside the page */
        return 0xFF;
    case 0x20:
    case 0xD8:
        if (i <= 3) s->addr = (s->addr << 8) | in;
        return 0xFF;
    default:
        return 0xFF;
    }
}

static void xfer(void *ctx, const uint8_t *tx, uint8_t *rx, size_t n) {
    nor_sim_t *s = (nor_sim_t *)ctx;
    for (size_t k = 0; k < n; k++) {
        uint8_t r = byte(s, tx ? tx[k] : 0xFF);
        if (rx) rx[k] = r;
    }
}

static uint32_t millis(void *ctx) { return ((nor_sim_t *)ctx)->ms++; }

spi_nor_ops_t nor_sim_ops(nor_sim_t *s) {
    spi_nor_ops_t o = { .ctx = s, .cs = cs, .xfer = xfer, .millis = millis, .yield = NULL, .delay_us = NULL };
    return o;
}
