/* Host tests: CRC-32, management framing, SPI NOR driver and the FPGA config-flash update path
 * driven end-to-end through the management interface (mgmt_if) against a flash simulator.
 * MIT License
 */
#include "crc32.h"
#include "flash_layout.h"
#include "flash_update.h"
#include "fpga_ctrl.h"
#include "image_header.h"
#include "frame.h"
#include "mgmt_if.h"
#include "mgmt_proto.h"
#include "nor_sim.h"
#include "unit.h"

#include <stdlib.h>
#include <string.h>

/* ------------------------------------------------------------------ CRC / framing */
static void test_crc32(void) {
    CHECK_EQ(crc32_calc("123456789", 9), 0xCBF43926u);
    CHECK_EQ(crc32_calc("", 0), 0);
    uint8_t buf[1000];
    for (int i = 0; i < 1000; i++) buf[i] = (uint8_t)(i * 7 + 3);
    uint32_t a = crc32_calc(buf, 1000);
    uint32_t b = crc32_update(crc32_update(0, buf, 333), buf + 333, 667);
    CHECK_EQ(a, b);
}

typedef struct { int n; frame_t f[8]; uint8_t data[8][FRAME_MAX_PAYLOAD]; } cap_t;
static void capture(const frame_t *f, void *ctx) {
    cap_t *c = (cap_t *)ctx;
    if (c->n < 8) { c->f[c->n] = *f; memcpy(c->data[c->n], f->payload, f->len); c->f[c->n].payload = c->data[c->n]; }
    c->n++;
}

/* Golden vector shared with host/opensfp_mgmt.py selftest: cmd 0x13 seq 7 payload 00..09 */
static const char *GOLDEN = "5346130700000a00000102030405060708098c3efefb";

static void test_frame_golden(void) {
    uint8_t p[10], out[64];
    for (int i = 0; i < 10; i++) p[i] = (uint8_t)i;
    size_t n = frame_encode(out, sizeof out, 0x13, 7, 0, p, 10);
    char hex[129] = { 0 };
    for (size_t i = 0; i < n; i++) sprintf(hex + 2 * i, "%02x", out[i]);
    printf("    golden frame %s\n", hex);
    CHECK_EQ(n, 22);
    CHECK(strcmp(hex, GOLDEN) == 0);
}

static void test_frame_roundtrip_and_split(void) {
    uint8_t p[300], fr[400];
    for (int i = 0; i < 300; i++) p[i] = (uint8_t)(255 - i);
    size_t n = frame_encode(fr, sizeof fr, 0x14, 42, 0, p, 300);
    CHECK_EQ(n, 312);
    frame_rx_t rx;
    cap_t c;
    /* byte-at-a-time */
    frame_rx_init(&rx);
    memset(&c, 0, sizeof c);
    for (size_t i = 0; i < n; i++) frame_rx_feed(&rx, fr + i, 1, 0, capture, &c);
    CHECK_EQ(c.n, 1);
    CHECK(c.f[0].cmd == 0x14 && c.f[0].seq == 42 && c.f[0].len == 300 && !memcmp(c.data[0], p, 300));
    /* garbage + two concatenated frames + garbage, one feed */
    uint8_t big[1000];
    size_t k = 0;
    const uint8_t junk[] = { 0x00, 0x53, 0x53, 0x99, 0x46, 0x53 };
    memcpy(big + k, junk, sizeof junk); k += sizeof junk;
    memcpy(big + k, fr, n); k += n;
    k += frame_encode(big + k, sizeof big - k, 0x01, 1, 0, NULL, 0);
    big[k++] = 0x53;
    frame_rx_init(&rx);
    memset(&c, 0, sizeof c);
    frame_rx_feed(&rx, big, k, 0, capture, &c);
    CHECK_EQ(c.n, 2);
    CHECK(c.f[1].cmd == 0x01 && c.f[1].len == 0);
    CHECK_EQ(rx.n, 1);   /* trailing partial magic kept */
}

static void test_frame_corruption(void) {
    uint8_t a[64], b[64];
    size_t na = frame_encode(a, sizeof a, 0x20, 1, 0, (const uint8_t *)"abc", 3);
    size_t nb = frame_encode(b, sizeof b, 0x21, 2, 0, (const uint8_t *)"xyz", 3);
    frame_rx_t rx;
    cap_t c;
    frame_rx_init(&rx);
    memset(&c, 0, sizeof c);
    a[9] ^= 0x01;                                   /* payload bit flip -> CRC error */
    frame_rx_feed(&rx, a, na, 0, capture, &c);
    frame_rx_feed(&rx, b, nb, 1, capture, &c);
    CHECK_EQ(c.n, 1);
    CHECK_EQ(c.f[0].cmd, 0x21);
    CHECK_EQ(rx.crc_errors, 1);

    /* oversized length field: resync to the next frame */
    uint8_t bad[8] = { 0x53, 0x46, 0x10, 0, 0, 0, 0xFF, 0xFF };
    frame_rx_init(&rx);
    memset(&c, 0, sizeof c);
    frame_rx_feed(&rx, bad, 8, 0, capture, &c);
    frame_rx_feed(&rx, b, nb, 0, capture, &c);
    CHECK_EQ(c.n, 1);

    /* truncated frame, then idle: discarded, next frame fine */
    frame_rx_init(&rx);
    memset(&c, 0, sizeof c);
    frame_rx_feed(&rx, b, nb - 2, 0, capture, &c);
    frame_rx_tick(&rx, FRAME_IDLE_RESET_MS + 5);
    CHECK_EQ(rx.n, 0);
    CHECK_EQ(rx.idle_resets, 1);
    frame_rx_feed(&rx, b, nb, FRAME_IDLE_RESET_MS + 6, capture, &c);
    CHECK_EQ(c.n, 1);

    /* max payload encodes, max+1 refused */
    static uint8_t big[FRAME_MAX_LEN + 8], pl[FRAME_MAX_PAYLOAD + 1];
    CHECK_EQ(frame_encode(big, sizeof big, 1, 1, 0, pl, FRAME_MAX_PAYLOAD), FRAME_MAX_LEN);
    CHECK_EQ(frame_encode(big, sizeof big, 1, 1, 0, pl, FRAME_MAX_PAYLOAD + 1), 0);
    frame_rx_init(&rx);
    memset(&c, 0, sizeof c);
    frame_encode(big, sizeof big, 1, 9, 0, pl, FRAME_MAX_PAYLOAD);
    frame_rx_feed(&rx, big, FRAME_MAX_LEN, 0, capture, &c);
    CHECK_EQ(c.n, 1);
}

/* ------------------------------------------------------------------ SPI NOR driver */
static nor_sim_t sim;

static void test_spi_nor(void) {
    nor_sim_init(&sim, 16u << 20);
    sim.owned = true;
    spi_nor_ops_t ops = nor_sim_ops(&sim);
    spi_nor_t nor;
    spi_nor_init(&nor, &ops);
    CHECK_EQ(spi_nor_probe(&nor), NOR_OK);
    CHECK_EQ(nor.size, 16u << 20);
    CHECK_EQ(nor.jedec[0], 0xEF);

    sim.sr1 = 0x1C;                                       /* BP bits set (factory/Gowin locked) */
    CHECK_EQ(spi_nor_unprotect(&nor), NOR_OK);
    CHECK_EQ(sim.sr1 & 0x7C, 0);
    CHECK_EQ(sim.wrsr, 1);

    CHECK_EQ(spi_nor_erase(&nor, 100, 4096), NOR_ERR_ALIGN);
    CHECK_EQ(spi_nor_erase(&nor, 0, 1000), NOR_ERR_ALIGN);
    CHECK_EQ(spi_nor_erase(&nor, (16u << 20) - 4096, 8192), NOR_ERR_RANGE);
    memset(sim.mem, 0x00, 0x30000);
    CHECK_EQ(spi_nor_erase(&nor, 0xF000, 0x21000), NOR_OK);   /* 4K + 2x64K + 0 */
    CHECK_EQ(sim.sector_erases, 1);
    CHECK_EQ(sim.block_erases, 2);
    CHECK(sim.mem[0xEFFF] == 0x00 && sim.mem[0xF000] == 0xFF && sim.mem[0x2FFFF] == 0xFF);

    uint8_t data[300], back[300];
    for (int i = 0; i < 300; i++) data[i] = (uint8_t)(i * 13);
    CHECK_EQ(spi_nor_program(&nor, 0x10000 + 250, data, 300), NOR_OK);   /* spans 3 pages */
    CHECK_EQ(sim.page_programs, 3);
    CHECK_EQ(spi_nor_read(&nor, 0x10000 + 250, back, 300), NOR_OK);
    CHECK(memcmp(back, data, 300) == 0);
    CHECK_EQ(sim.mem[0x10000 + 249], 0xFF);
    CHECK_EQ(sim.mem[0x10000 + 550], 0xFF);
    uint32_t crc;
    CHECK_EQ(spi_nor_crc32(&nor, 0x10000 + 250, 300, &crc), NOR_OK);
    CHECK_EQ(crc, crc32_calc(data, 300));
    CHECK_EQ(sim.ops_without_wel, 0);
    CHECK_EQ(sim.ops_while_busy, 0);

    nor_sim_t dead;
    nor_sim_init(&dead, 1u << 20);
    dead.jedec[0] = 0xFF;
    spi_nor_ops_t dops = nor_sim_ops(&dead);
    spi_nor_init(&nor, &dops);
    CHECK_EQ(spi_nor_probe(&nor), NOR_ERR_NO_DEVICE);
    nor_sim_free(&dead);
    nor_sim_free(&sim);
}

/* ------------------------------------------------------------------ end-to-end via mgmt_if */
typedef struct {
    int  hold_calls, release_calls, hold_after;
    bool last_reconfigure;
} own_t;
static own_t own;

static bool fake_hold(void *ctx) {
    (void)ctx;
    own.hold_calls++;
    if (own.hold_after < 0 || own.hold_calls < own.hold_after) return false;
    sim.owned = true;
    return true;
}
static void fake_release(void *ctx, bool reconfigure) {
    (void)ctx;
    own.release_calls++;
    own.last_reconfigure = reconfigure;
    sim.owned = false;
}

static mgmt_if_t M;
static frame_rx_t resp_rx;
static cap_t resp;
static uint8_t seq;

static void mgmt_out(void *ctx, const uint8_t *d, size_t n) {
    (void)ctx;
    frame_rx_feed(&resp_rx, d, n, 0, capture, &resp);
}

/* send one request (split into 64-byte packets), return response status (or -1) */
static int request(uint8_t cmd, const uint8_t *p, uint16_t len, uint8_t *out, uint16_t *out_len) {
    static uint8_t fr[FRAME_MAX_LEN];
    size_t n = frame_encode(fr, sizeof fr, cmd, ++seq, 0, p, len);
    memset(&resp, 0, sizeof resp);
    for (size_t o = 0; o < n; o += 64) mgmt_if_feed(&M, fr + o, n - o < 64 ? n - o : 64, 0);
    if (resp.n != 1) return -1;
    if (resp.f[0].cmd != (cmd | FRAME_RESP_FLAG) || resp.f[0].seq != seq) return -2;
    if (out) memcpy(out, resp.data[0], resp.f[0].len);
    if (out_len) *out_len = resp.f[0].len;
    return resp.f[0].status;
}

static void le32(uint8_t *p, uint32_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24); }

static void mgmt_setup(flash_update_t *fu, spi_nor_ops_t *ops) {
    nor_sim_init(&sim, 16u << 20);
    memset(&own, 0, sizeof own);
    *ops = nor_sim_ops(&sim);
    flash_update_ops_t fo = { .ctx = NULL, .hold = fake_hold, .release = fake_release };
    flash_update_init(fu, &fo, ops);
    mgmt_if_init(&M);
    M.out = mgmt_out;
    M.flash = fu;
    M.build_id = "test";
    M.djtag_version = 3;
    frame_rx_init(&resp_rx);
}

static void test_mgmt_info_and_errors(void) {
    flash_update_t fu;
    spi_nor_ops_t ops;
    mgmt_setup(&fu, &ops);
    uint8_t out[FRAME_MAX_PAYLOAD];
    uint16_t n = 0;
    CHECK_EQ(request(MGMT_CMD_INFO, NULL, 0, out, &n), MGMT_ST_OK);
    CHECK_EQ(n, sizeof(mgmt_info_t));
    mgmt_info_t info;
    memcpy(&info, out, sizeof info);
    CHECK_EQ(info.magic, MGMT_INFO_MAGIC);
    CHECK_EQ(info.proto_version, MGMT_PROTO_VERSION);
    CHECK_EQ(info.max_payload, FRAME_MAX_PAYLOAD);
    CHECK(strcmp(info.build, "test") == 0);
    CHECK_EQ(request(0x7E, NULL, 0, NULL, NULL), MGMT_ST_BAD_CMD);
    CHECK_EQ(request(MGMT_CMD_FPGA_STATUS, NULL, 0, NULL, NULL), MGMT_ST_UNSUPPORTED);
    uint8_t r = 1;
    CHECK_EQ(request(MGMT_CMD_REBOOT, &r, 1, NULL, NULL), MGMT_ST_OK);
    CHECK_EQ(M.pending_reboot, MGMT_REBOOT_BOOTSEL);
    /* flash ops before acquire are refused, and the bus is never touched */
    uint8_t er[8];
    le32(er, 0); le32(er + 4, 4096);
    CHECK_EQ(request(MGMT_CMD_FLASH_ERASE, er, 8, NULL, NULL), MGMT_ST_NOT_OWNER);
    CHECK_EQ(request(MGMT_CMD_FLASH_ERASE, er, 7, NULL, NULL), MGMT_ST_BAD_LEN);
    CHECK_EQ(sim.access_without_ownership, 0);
    nor_sim_free(&sim);
}

static void test_mgmt_flash_update_e2e(void) {
    flash_update_t fu;
    spi_nor_ops_t ops;
    mgmt_setup(&fu, &ops);
    own.hold_after = 3;                         /* FPGA needs a few polls to reach HOLD */
    uint8_t out[FRAME_MAX_PAYLOAD];
    uint16_t n = 0;
    CHECK_EQ(request(MGMT_CMD_FLASH_ACQUIRE, NULL, 0, out, &n), MGMT_ST_OK);
    CHECK_EQ(n, sizeof(mgmt_flash_info_t));
    uint8_t er0[8] = { 0, 0, 0, 0, 0, 0x10, 0, 0 };       /* the golden image (0x800000 multiboot, 0 single): flag required */
    le32(er0, FLASH_LAYOUT.golden_addr);
    CHECK_EQ(request(MGMT_CMD_FLASH_ERASE, er0, 8, NULL, NULL), MGMT_ST_PROTECTED);
#if FLASH_MULTIBOOT
    le32(er0, 0);                                         /* ...but the update slot at 0 is open without it */
    CHECK_EQ(request(MGMT_CMD_FLASH_ERASE, er0, 8, NULL, NULL), MGMT_ST_OK);
    CHECK_EQ(sim.sector_erases, 1);
    sim.sector_erases = 0;
#endif
    uint8_t gold = MGMT_FLASH_F_GOLDEN;
    CHECK_EQ(request(MGMT_CMD_FLASH_ACQUIRE, &gold, 1, out, &n), MGMT_ST_OK);
    mgmt_flash_info_t fi;
    memcpy(&fi, out, sizeof fi);
    CHECK(fi.jedec[0] == 0xEF && fi.jedec[1] == 0x40 && fi.jedec[2] == 0x18);
    CHECK_EQ(fi.size, 16u << 20);

    /* a ~200 KiB "bitstream", written the way host/opensfp_mgmt.py does it */
    const uint32_t base = 0x000000, len = 200000;
    uint8_t *img = malloc(len);
    srand(7);
    for (uint32_t i = 0; i < len; i++) img[i] = (uint8_t)rand();
    uint32_t elen = (len + 4095u) & ~4095u;
    uint8_t er[8];
    le32(er, base); le32(er + 4, elen);
    CHECK_EQ(request(MGMT_CMD_FLASH_ERASE, er, 8, NULL, NULL), MGMT_ST_OK);
    CHECK_EQ(sim.block_erases, 3);
    CHECK_EQ(sim.sector_erases, 1);
    static uint8_t wr[FRAME_MAX_PAYLOAD];
    int bad = 0;
    for (uint32_t off = 0; off < len; off += 1000) {     /* deliberately not page aligned */
        uint32_t k = len - off < 1000 ? len - off : 1000;
        le32(wr, base + off);
        memcpy(wr + 4, img + off, k);
        if (request(MGMT_CMD_FLASH_WRITE, wr, (uint16_t)(4 + k), NULL, NULL) != MGMT_ST_OK) bad++;
    }
    CHECK_EQ(bad, 0);
    CHECK(memcmp(sim.mem + base, img, len) == 0);
    CHECK_EQ(sim.mem[base + len], 0xFF);

    uint8_t cq[8];
    le32(cq, base); le32(cq + 4, len);
    CHECK_EQ(request(MGMT_CMD_FLASH_CRC32, cq, 8, out, &n), MGMT_ST_OK);
    CHECK_EQ(n, 4);
    uint32_t crc = (uint32_t)out[0] | ((uint32_t)out[1] << 8) | ((uint32_t)out[2] << 16) | ((uint32_t)out[3] << 24);
    CHECK_EQ(crc, crc32_calc(img, len));

    uint8_t rq[6];
    le32(rq, base + 4096); rq[4] = 0x00; rq[5] = 0x04;   /* 1024 bytes */
    CHECK_EQ(request(MGMT_CMD_FLASH_READ, rq, 6, out, &n), MGMT_ST_OK);
    CHECK_EQ(n, 1024);
    CHECK(memcmp(out, img + 4096, 1024) == 0);
    rq[5] = 0x05;                                         /* 1280 > max payload */
    CHECK_EQ(request(MGMT_CMD_FLASH_READ, rq, 6, NULL, NULL), MGMT_ST_BAD_ARG);
    le32(er, 0xFFF000); le32(er + 4, 0x2000);             /* beyond the end */
    CHECK_EQ(request(MGMT_CMD_FLASH_ERASE, er, 8, NULL, NULL), MGMT_ST_BAD_ARG);

    /* commit flow: IMAGE_COMMIT verifies the CRC and writes the OSFP header; IMAGE_INFO reads it */
    uint8_t cm[16];
    le32(cm, base); le32(cm + 4, len); le32(cm + 8, crc32_calc(img, len) ^ 1u); le32(cm + 12, 9);
    CHECK_EQ(request(MGMT_CMD_IMAGE_COMMIT, cm, 16, NULL, NULL), MGMT_ST_BAD_ARG);
    CHECK_EQ(request(MGMT_CMD_IMAGE_INFO, NULL, 0, out, &n), MGMT_ST_OK);
    CHECK_EQ(n, sizeof(mgmt_image_info_t));
    CHECK_EQ(out[28], 0);                                 /* no valid header yet */
    le32(cm + 8, crc32_calc(img, len));
    CHECK_EQ(request(MGMT_CMD_IMAGE_COMMIT, cm, 16, NULL, NULL), MGMT_ST_OK);
    CHECK_EQ(request(MGMT_CMD_IMAGE_INFO, NULL, 0, out, &n), MGMT_ST_OK);
    CHECK_EQ(out[28], 1);
    image_header_t hdr;
    memcpy(&hdr, out, sizeof hdr);
    CHECK(image_header_valid(&hdr) && hdr.image_len == len && hdr.image_version == 9);
    uint8_t acq_bad[2] = { 0x80, 0 };
    CHECK_EQ(request(MGMT_CMD_FLASH_ACQUIRE, acq_bad, 2, NULL, NULL), MGMT_ST_BAD_LEN);

    uint8_t rc = 1;
    CHECK_EQ(request(MGMT_CMD_FLASH_RELEASE, &rc, 1, NULL, NULL), MGMT_ST_OK);
    CHECK_EQ(own.release_calls, 1);
    CHECK(own.last_reconfigure);
    CHECK_EQ(request(MGMT_CMD_FLASH_CRC32, cq, 8, NULL, NULL), MGMT_ST_NOT_OWNER);
    CHECK_EQ(sim.access_without_ownership, 0);
    CHECK_EQ(sim.ops_without_wel, 0);
    CHECK_EQ(sim.ops_while_busy, 0);
    CHECK_EQ(fu.bytes_written, len);
    free(img);
    nor_sim_free(&sim);
}

static void test_mgmt_acquire_refused(void) {
    flash_update_t fu;
    spi_nor_ops_t ops;
    mgmt_setup(&fu, &ops);
    own.hold_after = -1;                        /* e.g. FPGA unpowered */
    CHECK_EQ(request(MGMT_CMD_FLASH_ACQUIRE, NULL, 0, NULL, NULL), MGMT_ST_BUSY);
    CHECK_EQ(own.release_calls, 1);             /* half-taken hold is undone */
    CHECK(!fu.acquired);
    CHECK_EQ(sim.access_without_ownership, 0);

    sim.jedec[0] = 0x00;                        /* bus owned but no flash answers */
    own.hold_after = 0;
    own.hold_calls = 0;
    CHECK_EQ(request(MGMT_CMD_FLASH_ACQUIRE, NULL, 0, NULL, NULL), MGMT_ST_NO_DEVICE);
    CHECK(!fu.acquired);
    nor_sim_free(&sim);
}

/* ---- bus loss through fpga_ctrl (console `fpga power off|reconfig`, PG fault) must clear `acquired` */
static flash_update_t *bl_fu;
static fpga_ctrl_t bl_f;
static uint32_t bl_t;
static void bl_rail(void *c, unsigned r, bool on) { (void)c; (void)r; (void)on; }
static bool bl_true(void *c) { (void)c; return true; }
static void bl_rc(void *c, bool low) { (void)c; (void)low; }
static void bl_bus(void *c, bool rp) { (void)c; sim.owned = rp; }
static void bl_lost(void *c) { (void)c; flash_update_bus_lost(bl_fu); }
static bool bl_hold(void *c) { (void)c; return fpga_ctrl_hold(&bl_f); }
static void bl_rel(void *c, bool r) { (void)c; fpga_ctrl_release(&bl_f, r); }
static void bl_yield(void *c) { (void)c; fpga_ctrl_poll(&bl_f, ++bl_t); }

static void bl_setup(flash_update_t *fu, bool with_cb) {
    nor_sim_init(&sim, 16u << 20);
    bl_fu = fu;
    bl_t = 0;
    fpga_ctrl_ops_t o = { .set_rail = bl_rail, .power_good = bl_true, .reconfig_n_low = bl_rc, .ready_low = bl_rc,
                          .done = bl_true, .ready = bl_true, .flash_bus = bl_bus,
                          .bus_lost = with_cb ? bl_lost : NULL };
    static const uint16_t settle[2] = { 1, 1 };
    fpga_ctrl_init(&bl_f, &o, 2, settle, 0);
    fpga_ctrl_power(&bl_f, true);
    for (int i = 0; i < 30; i++) fpga_ctrl_poll(&bl_f, ++bl_t);
    spi_nor_ops_t nops = nor_sim_ops(&sim);
    nops.yield = bl_yield;
    flash_update_ops_t fo = { .ctx = NULL, .hold = bl_hold, .release = bl_rel };
    flash_update_init(fu, &fo, &nops);
}

static void test_bus_loss_clears_acquired(void) {
    for (int how = 0; how < 3; how++) {     /* 0 power off, 1 reconfigure, 2 PG fault is covered by 0's path */
        flash_update_t fu;
        bl_setup(&fu, true);
        uint8_t j[3], sr; uint32_t sz;
        CHECK_EQ(flash_update_acquire2(&fu, MGMT_FLASH_F_GOLDEN, j, &sr, &sz), MGMT_ST_OK);
        CHECK(fu.acquired && fpga_ctrl_flash_owned(&bl_f));
        if (how == 0) fpga_ctrl_power(&bl_f, false);
        if (how == 1) fpga_ctrl_reconfigure(&bl_f);
        if (how == 2) fpga_ctrl_release(&bl_f, true);
        CHECK(!fu.acquired);
        uint8_t b[4];
        CHECK_EQ(flash_update_read(&fu, 0, b, 4), MGMT_ST_NOT_OWNER);
        CHECK_EQ(flash_update_erase(&fu, 0, 4096), MGMT_ST_NOT_OWNER);
        CHECK_EQ(flash_update_write(&fu, 0, b, 4), MGMT_ST_NOT_OWNER);
        CHECK_EQ(sim.access_without_ownership, 0);
        nor_sim_free(&sim);
    }
}

int main(void) {
    printf("=== CRC-32, framing, SPI NOR, flash update ===\n");
    RUN(test_crc32);
    RUN(test_frame_golden);
    RUN(test_frame_roundtrip_and_split);
    RUN(test_frame_corruption);
    RUN(test_spi_nor);
    RUN(test_mgmt_info_and_errors);
    RUN(test_mgmt_flash_update_e2e);
    RUN(test_mgmt_acquire_refused);
    RUN(test_bus_loss_clears_acquired);
    UNIT_END("test_flash_update");
}
