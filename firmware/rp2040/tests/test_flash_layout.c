/* Host tests: C5 flash layout, golden protection, verify-after-write, OSFP image header, hold idle
 * timeout. Built twice: -DFLASH_MULTIBOOT=1 and =0.
 * MIT License */
#include "crc32.h"
#include "flash_layout.h"
#include "flash_update.h"
#include "image_header.h"
#include "mgmt_proto.h"
#include "nor_sim.h"
#include "unit.h"

#include <stdlib.h>
#include <string.h>

static nor_sim_t sim;
static flash_update_t fu;
static struct { int holds, releases; bool last_reconf; uint32_t yields, last_yield_ms, max_gap; bool yield_seen; } own;

static bool o_hold(void *c) { (void)c; own.holds++; sim.owned = true; return true; }
static void o_release(void *c, bool reconf) { (void)c; own.releases++; own.last_reconf = reconf; sim.owned = false; }
static void o_yield(void *c) {
    (void)c;
    if (own.yield_seen) { uint32_t gap = sim.ms - own.last_yield_ms; if (gap > own.max_gap) own.max_gap = gap; }
    own.yield_seen = true;
    own.last_yield_ms = sim.ms;
    own.yields++;
}

static void setup(bool with_yield) {
    memset(&own, 0, sizeof own);
    nor_sim_init(&sim, 16u << 20);
    spi_nor_ops_t ops = nor_sim_ops(&sim);
    if (with_yield) ops.yield = o_yield;
    flash_update_ops_t fo = { .ctx = NULL, .hold = o_hold, .release = o_release };
    flash_update_init(&fu, &fo, &ops);
}
static void teardown(void) { nor_sim_free(&sim); }
static uint8_t acquire(uint8_t flags) {
    uint8_t j[3], sr; uint32_t sz;
    uint8_t st = flash_update_acquire2(&fu, flags, j, &sr, &sz);
    flash_update_touch(&fu, 0);
    return st;
}

/* flags needed to touch the update slot: in the single-image layout it IS the golden image */
#define UPD_FLAGS (FLASH_LAYOUT.update_addr == FLASH_LAYOUT.golden_addr ? MGMT_FLASH_F_GOLDEN : 0)

static uint8_t *rand_buf(uint32_t n, unsigned seed) {
    uint8_t *b = malloc(n);
    srand(seed);
    for (uint32_t i = 0; i < n; i++) b[i] = (uint8_t)rand();
    return b;
}

static uint8_t write_all(uint32_t addr, const uint8_t *d, uint32_t len) {
    for (uint32_t off = 0; off < len; off += 1000) {
        uint32_t k = len - off < 1000 ? len - off : 1000;
        uint8_t st = flash_update_write(&fu, addr + off, d + off, k);
        if (st) return st;
    }
    return MGMT_ST_OK;
}

static void test_layout_constants(void) {
    CHECK_EQ(FLASH_LAYOUT.header_addr, 0xFFF000);
#if FLASH_MULTIBOOT
    /* GW5A fallback order: the FPGA loads 0x000000, falls back to the golden image at 0x800000 */
    CHECK_EQ(FLASH_LAYOUT.update_addr, 0x000000);
    CHECK_EQ(FLASH_LAYOUT.golden_addr, 0x800000);
    CHECK_EQ(FLASH_LAYOUT.update_size, 0x800000);
    CHECK_EQ(FLASH_LAYOUT.golden_size, 0x7FF000);
    CHECK_EQ(FLASH_LAYOUT.golden_addr + FLASH_LAYOUT.golden_size, FLASH_LAYOUT.header_addr);
#else
    CHECK_EQ(FLASH_LAYOUT.golden_addr, 0);
    CHECK_EQ(FLASH_LAYOUT.update_addr, 0);
    CHECK_EQ(FLASH_LAYOUT.update_size, 0xFFF000);
    CHECK_EQ(FLASH_LAYOUT.golden_size, 0xFFF000);
#endif
    CHECK(FLASH_LAYOUT.protect_golden);                   /* the golden image always needs the GOLDEN flag */
}

static void test_header_crc(void) {
    image_header_t h;
    CHECK_EQ(sizeof(image_header_t), 28);
    image_header_build(&h, 1, 0x000000, 600000, 0xDEADBEEF, 7);
    CHECK_EQ(h.magic, 0x5046534Fu);
    CHECK_EQ(h.hdr_version, 1);
    CHECK(image_header_valid(&h));
    /* byte-exact vector shared with fpga/rev2/tools/mkimage.py (test_mkimage.py:FIRMWARE_VECTOR) */
    static const uint8_t vec[28] = { 0x4f,0x53,0x46,0x50,0x01,0x00,0x01,0x00,0x00,0x00,0x00,0x00,0xc0,0x27,0x09,0x00,
                                     0xef,0xbe,0xad,0xde,0x07,0x00,0x00,0x00,0xef,0xa7,0xe6,0xbe };
    CHECK(memcmp(&h, vec, sizeof vec) == 0);
    for (unsigned i = 0; i < sizeof h; i++) {
        image_header_t g = h;
        ((uint8_t *)&g)[i] ^= 0x10;
        if (image_header_valid(&g)) { fprintf(stderr, "byte %u flip not detected\n", i); CHECK(0); }
    }
    uint8_t blank[28]; memset(blank, 0xFF, sizeof blank);
    CHECK(!image_header_valid((const image_header_t *)blank));
}

static void test_update_slot_write_commit(void) {
    setup(false);
    CHECK_EQ(acquire(UPD_FLAGS), MGMT_ST_OK);
    const uint32_t len = 600000, base = FLASH_LAYOUT.update_addr;
    uint8_t *img = rand_buf(len, 3);
    CHECK_EQ(flash_update_erase(&fu, base, (len + 4095u) & ~4095u), MGMT_ST_OK);
    CHECK_EQ(write_all(base, img, len), MGMT_ST_OK);
    CHECK_EQ(flash_update_commit(&fu, base, len, crc32_calc(img, len), 42), MGMT_ST_OK);
    image_header_t h;
    memcpy(&h, sim.mem + FLASH_LAYOUT.header_addr, sizeof h);
    CHECK(image_header_valid(&h));
    CHECK_EQ(h.slot, FLASH_MULTIBOOT ? 1 : 0);
    CHECK_EQ(h.image_len, len);
    CHECK_EQ(h.image_addr, base);
    CHECK_EQ(h.image_crc32, crc32_calc(img, len));
    CHECK_EQ(h.image_version, 42);
    /* IMAGE_INFO reads it back */
    image_header_t r; bool valid = false;
    CHECK_EQ(flash_update_read_header(&fu, &r, &valid), MGMT_ST_OK);
    CHECK(valid && !memcmp(&r, &h, sizeof h));
    CHECK_EQ(sim.access_without_ownership, 0);
    free(img);
    teardown();
}

static void test_commit_bad_crc_leaves_header(void) {
    setup(false);
    acquire(UPD_FLAGS);
    const uint32_t len = 20000, base = FLASH_LAYOUT.update_addr;
    uint8_t *img = rand_buf(len, 4);
    flash_update_erase(&fu, base, (len + 4095u) & ~4095u);
    write_all(base, img, len);
    uint32_t sector_erases = sim.sector_erases;
    CHECK_EQ(flash_update_commit(&fu, base, len, crc32_calc(img, len) ^ 1u, 1), MGMT_ST_BAD_ARG);
    CHECK_EQ(sim.sector_erases, sector_erases);           /* header sector never touched */
    int blank = 1;
    for (uint32_t i = 0; i < 4096; i++) if (sim.mem[FLASH_LAYOUT.header_addr + i] != 0xFF) blank = 0;
    CHECK(blank);
    free(img);
    teardown();
}

static void test_header_sector_only_via_commit(void) {
    setup(false);
    acquire(MGMT_FLASH_F_GOLDEN);
    uint8_t b = 0;
    CHECK_EQ(flash_update_erase(&fu, FLASH_LAYOUT.header_addr, 4096), MGMT_ST_PROTECTED);
    CHECK_EQ(flash_update_write(&fu, FLASH_LAYOUT.header_addr, &b, 1), MGMT_ST_PROTECTED);
    CHECK_EQ(flash_update_write(&fu, FLASH_LAYOUT.header_addr - 1, (uint8_t[2]){0, 0}, 2), MGMT_ST_PROTECTED);
    CHECK_EQ(sim.sector_erases, 0);
    CHECK_EQ(sim.page_programs, 0);
    /* wild commit parameters */
    CHECK_EQ(flash_update_commit(&fu, FLASH_LAYOUT.header_addr, 100, 0, 0), MGMT_ST_BAD_ARG);
    CHECK_EQ(flash_update_commit(&fu, FLASH_LAYOUT.update_addr, 0, 0, 0), MGMT_ST_BAD_ARG);
    CHECK_EQ(flash_update_commit(&fu, FLASH_LAYOUT.update_addr, FLASH_LAYOUT.update_size + 1, 0, 0), MGMT_ST_BAD_ARG);
    teardown();
}

static void test_verify_after_write_detects_stuck_bit(void) {
    setup(false);
    const uint32_t base = FLASH_LAYOUT.update_addr, bad = base + 0x123;
    acquire(UPD_FLAGS);
    uint8_t *img = rand_buf(4096, 5);
    img[0x123] |= 0x40;                                   /* the stuck bit must want to be 1 */
    flash_update_erase(&fu, base, 4096);
    sim.stuck_en = true; sim.stuck_addr = bad; sim.stuck_mask = 0x40;
    sim.mem[bad] &= (uint8_t)~0x40;                       /* stuck at 0 even after erase */
    CHECK_EQ(flash_update_write(&fu, base, img, 0x100), MGMT_ST_OK);   /* page 0 unaffected */
    CHECK_EQ(flash_update_write(&fu, base + 0x100, img + 0x100, 0x100), MGMT_ST_IO);
    free(img);
    teardown();
}

static void test_hold_auto_release_on_host_silence(void) {
    setup(false);
    CHECK_EQ(acquire(0), MGMT_ST_OK);                     /* touch at t = 0 */
    uint32_t sector_erases = sim.sector_erases, programs = sim.page_programs;
    flash_update_tick(&fu, 29999);
    CHECK(fu.acquired);
    CHECK_EQ(own.releases, 0);
    flash_update_tick(&fu, 30000);
    CHECK_EQ(own.releases, 1);
    CHECK(own.last_reconf);
    CHECK(!fu.acquired);
    CHECK_EQ(sim.sector_erases, sector_erases);
    CHECK_EQ(sim.page_programs, programs);                /* no header written */
    flash_update_tick(&fu, 60000);
    CHECK_EQ(own.releases, 1);                            /* idempotent */
    /* activity refreshes the timer */
    acquire(0);
    flash_update_touch(&fu, 20000);
    flash_update_tick(&fu, 49999);
    CHECK(fu.acquired);
    flash_update_tick(&fu, 50000);
    CHECK(!fu.acquired);
    teardown();
}

static void test_yield_during_long_erase(void) {
    setup(true);
    acquire(MGMT_FLASH_F_GOLDEN);
    uint32_t len = 8u << 20;
    uint32_t base = 0;
    if (len > FLASH_LAYOUT.header_addr) len = FLASH_LAYOUT.header_addr;
    CHECK_EQ(flash_update_erase(&fu, base, len), MGMT_ST_OK);
    CHECK(own.yields > 100);
    CHECK(own.max_gap <= 100);                            /* watchdog feed cadence, simulated ms */
    teardown();
}

#if FLASH_MULTIBOOT
static bool header_valid_in_flash(void);

static void test_golden_protected(void) {
    const uint32_t G = FLASH_LAYOUT.golden_addr;
    setup(false);
    CHECK_EQ(acquire(0), MGMT_ST_OK);
    CHECK_EQ(flash_update_erase(&fu, G, 4096), MGMT_ST_PROTECTED);
    CHECK_EQ(sim.sector_erases, 0);
    uint8_t b = 0x55;
    CHECK_EQ(flash_update_write(&fu, G + 0x100, &b, 1), MGMT_ST_PROTECTED);
    CHECK_EQ(flash_update_erase(&fu, G - 4096, 8192), MGMT_ST_PROTECTED);               /* straddles into golden */
    CHECK_EQ(flash_update_erase(&fu, G + FLASH_LAYOUT.golden_size - 4096, 4096), MGMT_ST_PROTECTED);
    CHECK_EQ(sim.sector_erases + sim.block_erases, 0);
    CHECK_EQ(flash_update_commit(&fu, G, 4096, 0, 1), MGMT_ST_PROTECTED);
    /* the update slot below it is open without the flag */
    CHECK_EQ(flash_update_erase(&fu, 0, 4096), MGMT_ST_OK);
    CHECK_EQ(flash_update_release(&fu, false), MGMT_ST_OK);
    teardown();

    /* golden flag: write + commit; the update image's header is left alone */
    setup(false);
    uint8_t *upd = rand_buf(8192, 21);
    CHECK_EQ(acquire(0), MGMT_ST_OK);
    CHECK_EQ(flash_update_erase(&fu, 0, 8192), MGMT_ST_OK);
    CHECK_EQ(write_all(0, upd, 8192), MGMT_ST_OK);
    CHECK_EQ(flash_update_commit(&fu, 0, 8192, crc32_calc(upd, 8192), 5), MGMT_ST_OK);
    image_header_t before; memcpy(&before, sim.mem + FLASH_LAYOUT.header_addr, sizeof before);
    CHECK_EQ(flash_update_release(&fu, false), MGMT_ST_OK);

    CHECK_EQ(acquire(MGMT_FLASH_F_GOLDEN), MGMT_ST_OK);
    uint8_t *img = rand_buf(4096, 6);
    CHECK_EQ(flash_update_erase(&fu, G, 4096), MGMT_ST_OK);
    CHECK_EQ(write_all(G, img, 4096), MGMT_ST_OK);
    CHECK(header_valid_in_flash());                         /* golden writes never drop the update header */
    CHECK_EQ(flash_update_commit(&fu, G, 4096, crc32_calc(img, 4096), 1), MGMT_ST_OK);
    image_header_t after; memcpy(&after, sim.mem + FLASH_LAYOUT.header_addr, sizeof after);
    CHECK(!memcmp(&before, &after, sizeof before));
    CHECK_EQ(after.slot, 1);
    CHECK_EQ(after.image_addr, 0);
    CHECK_EQ(after.image_version, 5);
    CHECK(!memcmp(sim.mem + G, img, 4096));
    /* golden commit with a wrong CRC is still refused */
    CHECK_EQ(flash_update_commit(&fu, G, 4096, crc32_calc(img, 4096) ^ 1u, 1), MGMT_ST_BAD_ARG);
    free(img); free(upd);
    teardown();
}

/* The no-brick guarantee: whatever happens to the update slot, golden stays byte-identical. */
static void test_interrupted_update_never_touches_golden(void) {
    const uint32_t G = FLASH_LAYOUT.golden_addr;
    setup(false);
    uint8_t *gold = rand_buf(100000, 31);
    CHECK_EQ(acquire(MGMT_FLASH_F_GOLDEN), MGMT_ST_OK);
    CHECK_EQ(flash_update_erase(&fu, G, 100000 + 4096 - (100000 % 4096)), MGMT_ST_OK);
    CHECK_EQ(write_all(G, gold, 100000), MGMT_ST_OK);
    CHECK_EQ(flash_update_release(&fu, false), MGMT_ST_OK);
    uint8_t snap[100000]; memcpy(snap, sim.mem + G, sizeof snap);

    uint8_t *upd = rand_buf(70000, 32);
    CHECK_EQ(acquire(0), MGMT_ST_OK);                       /* no GOLDEN flag, as the CLI does for updates */
    CHECK_EQ(flash_update_erase(&fu, 0, 70000 + 4096 - (70000 % 4096)), MGMT_ST_OK);
    CHECK_EQ(write_all(0, upd, 30000), MGMT_ST_OK);          /* pulled mid-write */
    flash_update_tick(&fu, 30000);
    CHECK(!fu.acquired);
    CHECK(!header_valid_in_flash());
    CHECK(!memcmp(sim.mem + G, snap, sizeof snap));
    /* even a runaway write beyond the update slot cannot reach golden */
    CHECK_EQ(acquire(0), MGMT_ST_OK);
    uint8_t b = 0;
    CHECK_EQ(flash_update_write(&fu, 0x7FFFFF, (uint8_t[2]){0, 0}, 2), MGMT_ST_PROTECTED);
    CHECK_EQ(flash_update_write(&fu, G, &b, 1), MGMT_ST_PROTECTED);
    CHECK(!memcmp(sim.mem + G, snap, sizeof snap));
    free(gold); free(upd);
    teardown();
}
#else
static void test_single_image_layout(void) {
    setup(false);
    CHECK_EQ(acquire(0), MGMT_ST_OK);
    CHECK_EQ(FLASH_LAYOUT.update_addr, 0);
    uint8_t b = 0x55;
    uint8_t *img = rand_buf(4096, 8);
    /* the single image is the golden image: nothing overlapping 0x000000 without GOLDEN */
    CHECK_EQ(flash_update_erase(&fu, 0, 4096), MGMT_ST_PROTECTED);
    CHECK_EQ(flash_update_write(&fu, 0, &b, 1), MGMT_ST_PROTECTED);
    CHECK_EQ(flash_update_write(&fu, 0x10, &b, 1), MGMT_ST_PROTECTED);
    CHECK_EQ(flash_update_commit(&fu, 0, 4096, crc32_calc(img, 4096), 3), MGMT_ST_PROTECTED);
    CHECK_EQ(sim.sector_erases + sim.block_erases, 0);
    CHECK_EQ(sim.page_programs, 0);
    CHECK_EQ(flash_update_release(&fu, false), MGMT_ST_OK);
    CHECK_EQ(acquire(MGMT_FLASH_F_GOLDEN), MGMT_ST_OK);
    CHECK_EQ(flash_update_erase(&fu, 0, 4096), MGMT_ST_OK);
    CHECK_EQ(flash_update_write(&fu, 0, img, 4096), MGMT_ST_OK);
    CHECK_EQ(flash_update_commit(&fu, 0, 4096, crc32_calc(img, 4096), 3), MGMT_ST_OK);
    image_header_t h; memcpy(&h, sim.mem + FLASH_LAYOUT.header_addr, sizeof h);
    CHECK(image_header_valid(&h));
    CHECK_EQ(h.slot, 0);
    free(img);
    teardown();
}
#endif

static bool header_valid_in_flash(void) {
    image_header_t h;
    memcpy(&h, sim.mem + FLASH_LAYOUT.header_addr, sizeof h);
    return image_header_valid(&h);
}

/* An interrupted update must not leave a header that still vouches for the half-written slot. */
static void test_interrupted_update_leaves_no_valid_header(void) {
    for (int phase = 0; phase < 2; phase++) {     /* 0: pull after erase only, 1: pull mid-write */
        setup(false);
        const uint32_t base = FLASH_LAYOUT.update_addr, len = 40000;
        uint8_t *img = rand_buf(len, 11);
        CHECK_EQ(acquire(UPD_FLAGS), MGMT_ST_OK);
        CHECK_EQ(flash_update_erase(&fu, base, (len + 4095u) & ~4095u), MGMT_ST_OK);
        CHECK_EQ(write_all(base, img, len), MGMT_ST_OK);
        CHECK_EQ(flash_update_commit(&fu, base, len, crc32_calc(img, len), 1), MGMT_ST_OK);
        CHECK(header_valid_in_flash());
        CHECK_EQ(flash_update_release(&fu, true), MGMT_ST_OK);

        /* second update: erase, (maybe write some), then the USB cable is pulled */
        CHECK_EQ(acquire(UPD_FLAGS), MGMT_ST_OK);
        CHECK_EQ(flash_update_erase(&fu, base, 8192), MGMT_ST_OK);
        CHECK(!header_valid_in_flash());
        if (phase) CHECK_EQ(flash_update_write(&fu, base, img, 5000), MGMT_ST_OK);
        flash_update_tick(&fu, 30000);                /* host silent -> auto release, no commit */
        CHECK(!fu.acquired);
        CHECK(!header_valid_in_flash());
        free(img);
        teardown();
    }
    /* a write without a preceding erase also invalidates (first touch of the slot) */
    setup(false);
    uint8_t *img = rand_buf(4096, 12);
    acquire(UPD_FLAGS);
    flash_update_erase(&fu, FLASH_LAYOUT.update_addr, 4096);
    flash_update_write(&fu, FLASH_LAYOUT.update_addr, img, 4096);
    CHECK_EQ(flash_update_commit(&fu, FLASH_LAYOUT.update_addr, 4096, crc32_calc(img, 4096), 1), MGMT_ST_OK);
    CHECK(header_valid_in_flash());
    flash_update_release(&fu, false);
    acquire(UPD_FLAGS);
    uint8_t b = 0;
    CHECK_EQ(flash_update_write(&fu, FLASH_LAYOUT.update_addr + 0x100000, &b, 1), MGMT_ST_OK);
    CHECK(!header_valid_in_flash());
    free(img);
    teardown();
}

static void test_bus_lost_clears_acquired(void) {
    setup(false);
    CHECK_EQ(acquire(UPD_FLAGS), MGMT_ST_OK);
    flash_update_bus_lost(&fu);
    CHECK(!fu.acquired);
    CHECK(!fu.golden_ok);
    uint8_t b[4];
    CHECK_EQ(flash_update_read(&fu, 0, b, 4), MGMT_ST_NOT_OWNER);
    CHECK_EQ(flash_update_erase(&fu, FLASH_LAYOUT.update_addr, 4096), MGMT_ST_NOT_OWNER);
    CHECK_EQ(flash_update_write(&fu, FLASH_LAYOUT.update_addr, b, 4), MGMT_ST_NOT_OWNER);
    CHECK_EQ(flash_update_crc32(&fu, 0, 4, (uint32_t[1]){0}), MGMT_ST_NOT_OWNER);
    CHECK_EQ(flash_update_commit(&fu, FLASH_LAYOUT.update_addr, 4, 0, 0), MGMT_ST_NOT_OWNER);
    CHECK_EQ(sim.access_without_ownership, 0);
    teardown();
}

int main(void) {
    RUN(test_layout_constants);
    RUN(test_header_crc);
    RUN(test_update_slot_write_commit);
    RUN(test_commit_bad_crc_leaves_header);
    RUN(test_header_sector_only_via_commit);
    RUN(test_verify_after_write_detects_stuck_bit);
    RUN(test_hold_auto_release_on_host_silence);
    RUN(test_yield_during_long_erase);
    RUN(test_interrupted_update_leaves_no_valid_header);
    RUN(test_bus_lost_clears_acquired);
#if FLASH_MULTIBOOT
    RUN(test_golden_protected);
    RUN(test_interrupted_update_never_touches_golden);
    UNIT_END("test_flash_layout_mb1");
#else
    RUN(test_single_image_layout);
    UNIT_END("test_flash_layout_mb0");
#endif
}
