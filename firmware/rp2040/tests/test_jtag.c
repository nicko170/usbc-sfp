/* Host tests: JTAG bit-shifting core + DirtyJTAG protocol engine against a TAP simulator.
 *
 * The "host" side below re-implements, from the protocol semantics, the command sequences that
 * openFPGALoader's DirtyJtag driver emits (writeTMS = SETSIG triples, writeTDI = XFER chunks of
 * 496 (v2) / 4000 (v3) bits + a final TMS=1 bit via SETSIG/GETSIG or CLK, toggleClk = CLK x64),
 * and splits them into 64-byte USB packets (or random sizes) exactly as a bulk pipe would.
 * MIT License
 */
#include "djtag.h"
#include "jtag_core.h"
#include "tap_sim.h"
#include "unit.h"

#include <stdlib.h>
#include <string.h>

#define GW5AT15_IDCODE 0x0001681Bu

/* ------------------------------------------------------------------ host model */
typedef struct {
    djtag_t     dj;
    jtag_core_t jtag;
    uint8_t     resp[8192];
    size_t      resp_n;
    uint32_t    now;
    int         pkt_mode;   /* 0 = 64-byte packets, 1 = random 1..64 */
    int         bootloader_calls;
    uint8_t     tms, tdi;   /* host-side signal shadow, like openFPGALoader's _tms/_tdi */
} host_t;

static host_t H;

static void on_out(void *ctx, const uint8_t *d, size_t n) {
    host_t *h = (host_t *)ctx;
    if (h->resp_n + n <= sizeof(h->resp)) memcpy(h->resp + h->resp_n, d, n);
    h->resp_n += n;
}

static void on_boot(void *ctx) { ((host_t *)ctx)->bootloader_calls++; }

static void host_init(int version, int pkt_mode) {
    tap_sim_reset(GW5AT15_IDCODE);
    memset(&H, 0, sizeof(H));
    jtag_core_init(&H.jtag, 6000);
    djtag_init(&H.dj, &H.jtag, (uint8_t)version, on_out, &H);
    H.dj.bootloader = on_boot;
    H.pkt_mode = pkt_mode;
    srand(1234);
}

/* One host bulk OUT transfer: delivered to the device in USB packets. */
static void bulk_out(const uint8_t *buf, size_t n) {
    while (n) {
        size_t k = H.pkt_mode ? (size_t)(1 + rand() % 64) : 64u;
        if (k > n) k = n;
        djtag_feed(&H.dj, buf, k, H.now);
        buf += k;
        n -= k;
        H.now++;
    }
}

/* Take n response bytes (the host's bulk IN). */
static int bulk_in(uint8_t *dst, size_t n) {
    if (H.resp_n < n) return -1;
    memcpy(dst, H.resp, n);
    memmove(H.resp, H.resp + n, H.resp_n - n);
    H.resp_n -= n;
    return 0;
}

static bool bit_lsb(const uint8_t *v, uint32_t i) { return (v[i >> 3] >> (i & 7)) & 1u; }
static void set_lsb(uint8_t *v, uint32_t i, bool b) {
    if (b) v[i >> 3] |= (uint8_t)(1u << (i & 7)); else v[i >> 3] &= (uint8_t)~(1u << (i & 7));
}

/* openFPGALoader writeTMS(): per bit SETSIG(tck=0) + SETSIG(tck=1), final SETSIG(tck=0). */
static void h_tms(const uint8_t *tms, uint32_t len, bool tdi) {
    uint8_t buf[64];
    size_t bi = 0;
    H.tdi = tdi ? DJ_SIG_TDI : 0;
    const uint8_t mask = DJ_SIG_TCK | DJ_SIG_TMS | DJ_SIG_TDI;
    for (uint32_t i = 0; i < len; i++) {
        H.tms = bit_lsb(tms, i) ? DJ_SIG_TMS : 0;
        uint8_t val = (uint8_t)(H.tdi | H.tms);
        buf[bi++] = DJ_CMD_SETSIG; buf[bi++] = mask; buf[bi++] = val;
        buf[bi++] = DJ_CMD_SETSIG; buf[bi++] = mask; buf[bi++] = (uint8_t)(val | DJ_SIG_TCK);
        if (bi + 9 >= sizeof(buf) || i == len - 1) {
            if (i == len - 1) { buf[bi++] = DJ_CMD_SETSIG; buf[bi++] = mask; buf[bi++] = val; }
            buf[bi++] = DJ_CMD_STOP;
            bulk_out(buf, bi);
            bi = 0;
        }
    }
}

static void h_tms_str(const char *bits) {   /* "11111" etc., first char shifted first */
    uint8_t v[8] = { 0 };
    uint32_t n = (uint32_t)strlen(bits);
    for (uint32_t i = 0; i < n; i++) set_lsb(v, i, bits[i] == '1');
    h_tms(v, n, true);
}

/* openFPGALoader toggleClk(): CLK commands of <= 64 pulses. */
static void h_clk(uint32_t n) {
    while (n) {
        uint8_t k = (uint8_t)(n > 64 ? 64 : n);
        uint8_t buf[4] = { DJ_CMD_CLK, (uint8_t)(H.tms | H.tdi), k, DJ_CMD_STOP };
        bulk_out(buf, 4);
        n -= k;
    }
}

/* openFPGALoader writeTDI(tx, rx, len, end). Vectors are LSB-first (bit i = byte i/8 bit i%8). */
static int h_tdi(const uint8_t *tx, uint8_t *rx, uint32_t len, bool end) {
    uint32_t real = len - (end ? 1u : 0u);
    uint32_t max_bits = H.dj.version >= 3 ? 4000u : 496u;
    uint32_t pos = 0;
    uint8_t buf[512], in[512];
    while (real) {
        uint32_t nb = real > max_bits ? max_bits : real;
        size_t hdr;
        buf[0] = (uint8_t)(DJ_CMD_XFER | (rx ? 0 : DJ_MOD_NO_READ));
        if (H.dj.version >= 3) {
            buf[1] = (uint8_t)(nb >> 8); buf[2] = (uint8_t)nb; hdr = 3;
        } else if (nb > 255) {
            buf[0] |= DJ_MOD_EXTEND_LENGTH; buf[1] = (uint8_t)(nb - 256); hdr = 2;
        } else {
            buf[1] = (uint8_t)nb; hdr = 2;
        }
        memset(buf + hdr, 0, (nb + 7) / 8);
        for (uint32_t i = 0; i < nb; i++)
            if (bit_lsb(tx, pos + i)) buf[hdr + (i >> 3)] |= (uint8_t)(0x80u >> (i & 7));
        bulk_out(buf, hdr + (nb + 7) / 8);
        if (rx) {
            if (bulk_in(in, (nb + 7) / 8)) return -1;
            for (uint32_t i = 0; i < nb; i++) set_lsb(rx, pos + i, (in[i >> 3] << (i & 7)) & 0x80u);
        }
        pos += nb;
        real -= nb;
    }
    if (end) {
        H.tdi = bit_lsb(tx, len - 1) ? DJ_SIG_TDI : 0;
        H.tms = DJ_SIG_TMS;
        const uint8_t mask = DJ_SIG_TMS | DJ_SIG_TDI | DJ_SIG_TCK;
        uint8_t val = (uint8_t)(H.tms | H.tdi);
        if (rx) {
            uint8_t b[8] = { DJ_CMD_SETSIG, mask, val, DJ_CMD_SETSIG, mask, (uint8_t)(val | DJ_SIG_TCK),
                             DJ_CMD_GETSIG, DJ_CMD_STOP };
            bulk_out(b, 8);
            uint8_t sig;
            if (bulk_in(&sig, 1)) return -1;
            set_lsb(rx, len - 1, sig & DJ_SIG_TDO);
            uint8_t b2[4] = { DJ_CMD_SETSIG, mask, val, DJ_CMD_STOP };
            bulk_out(b2, 4);
        } else {
            h_clk(1);
        }
    }
    return 0;
}

/* TAP navigation (from Run-Test/Idle), like openFPGALoader's Jtag::shiftIR/shiftDR */
static void h_reset_to_idle(void) { h_tms_str("111110"); }

static void h_shift_ir(uint8_t ir) {
    h_tms_str("1100");                  /* RTI -> SHIFT-IR */
    h_tdi(&ir, NULL, 8, true);          /* -> EXIT1-IR */
    h_tms_str("10");                    /* -> UPDATE-IR -> RTI */
}

static int h_shift_dr(const uint8_t *tx, uint8_t *rx, uint32_t len) {
    h_tms_str("100");                   /* RTI -> SHIFT-DR */
    int rc = h_tdi(tx, rx, len, true);  /* -> EXIT1-DR */
    h_tms_str("10");                    /* -> UPDATE-DR -> RTI */
    return rc;
}

/* ------------------------------------------------------------------ tests */
static void test_info_and_freq(void) {
    for (int v = 2; v <= 3; v++) {
        host_init(v, 0);
        uint8_t cmd[2] = { DJ_CMD_INFO, DJ_CMD_STOP }, rsp[10];
        bulk_out(cmd, 2);
        CHECK_EQ(H.resp_n, 10);
        CHECK(bulk_in(rsp, 10) == 0);
        CHECK(memcmp(rsp, v == 3 ? "DJTAG3\n" : "DJTAG2\n", 7) == 0);
        CHECK(!H.jtag.enabled);                         /* INFO alone does not grab the pins */
        uint8_t f[4] = { DJ_CMD_FREQ, 0x17, 0x70, DJ_CMD_STOP };   /* 6000 kHz */
        bulk_out(f, 4);
        CHECK_EQ(H.jtag.khz, 6000);
        CHECK(H.jtag.enabled);
    }
}

static void idcode_case(int version, int pkt_mode) {
    host_init(version, pkt_mode);
    h_reset_to_idle();
    CHECK_EQ(tap.state, TAP_RTI);
    h_shift_ir(TAP_IR_IDCODE);
    CHECK_EQ(tap.ir, TAP_IR_IDCODE);
    CHECK_EQ(tap.state, TAP_RTI);
    uint8_t tx[4] = { 0 }, rx[4] = { 0 };
    CHECK(h_shift_dr(tx, rx, 32) == 0);
    uint32_t id = (uint32_t)rx[0] | ((uint32_t)rx[1] << 8) | ((uint32_t)rx[2] << 16) | ((uint32_t)rx[3] << 24);
    CHECK_EQ(id, GW5AT15_IDCODE);
    CHECK_EQ(H.resp_n, 0);           /* no stray response bytes */
    CHECK_EQ(tap.undriven_edges, 0);
    CHECK_EQ(H.dj.errors, 0);
}

static void test_idcode_v3(void) { idcode_case(3, 0); }
static void test_idcode_v2(void) { idcode_case(2, 0); }
static void test_idcode_random_packets(void) { idcode_case(3, 1); idcode_case(2, 1); }

static void bypass_case(int version, int pkt_mode, uint32_t nbits) {
    host_init(version, pkt_mode);
    h_reset_to_idle();
    h_shift_ir(TAP_IR_BYPASS);
    static uint8_t tx[2048], rx[2048];
    memset(rx, 0xAA, sizeof(rx));
    for (uint32_t i = 0; i < (nbits + 7) / 8; i++) tx[i] = (uint8_t)rand();
    CHECK(h_shift_dr(tx, rx, nbits) == 0);
    /* BYPASS = 1-bit register captured as 0: out = 0, in[0], in[1], ... */
    int bad = 0;
    if (bit_lsb(rx, 0)) bad++;
    for (uint32_t i = 1; i < nbits; i++)
        if (bit_lsb(rx, i) != bit_lsb(tx, i - 1)) bad++;
    CHECK_EQ(bad, 0);
    CHECK_EQ(H.dj.errors, 0);
    CHECK_EQ(H.resp_n, 0);
}

static void test_bypass_long_v3(void) { bypass_case(3, 0, 9001); }    /* 4000 + 4000 + 1000 + end */
static void test_bypass_long_v2(void) { bypass_case(2, 0, 2000); }    /* 496-bit chunks w/ EXTEND */
static void test_bypass_odd_lengths(void) {
    for (uint32_t n = 2; n <= 41; n++) bypass_case(3, 1, n);
    bypass_case(2, 1, 257);
    bypass_case(2, 1, 255);
}

static void test_scratch_write_read(void) {
    host_init(3, 1);
    h_reset_to_idle();
    h_shift_ir(TAP_IR_SCRATCH);
    uint8_t v[8] = { 0xEF, 0xBE, 0xAD, 0xDE, 0x78, 0x56, 0x34, 0x12 }, rx[8] = { 0 };
    CHECK(h_shift_dr(v, NULL, 64) == 0);                 /* write (NO_READ path) */
    CHECK_EQ(tap.scratch, 0x12345678DEADBEEFull);
    uint8_t z[8] = { 0 };
    CHECK(h_shift_dr(z, rx, 64) == 0);                   /* read back captured value */
    CHECK(memcmp(rx, v, 8) == 0);
    CHECK_EQ(tap.scratch, 0);
}

static void test_no_read_has_no_response(void) {
    host_init(3, 0);
    h_reset_to_idle();
    h_tms_str("100");
    uint8_t x[64];
    memset(x, 0x5A, sizeof x);
    h_tdi(x, NULL, 500, false);
    CHECK_EQ(H.resp_n, 0);
    CHECK_EQ(tap.state, TAP_SHDR);
}

static void test_clk_counts(void) {
    host_init(3, 0);
    h_reset_to_idle();
    uint32_t e0 = tap.rising_edges;
    H.tms = 0; H.tdi = 0;
    h_clk(1000);                                         /* e.g. Gowin's toggleClk(1000) */
    CHECK_EQ(tap.rising_edges - e0, 1000);
    CHECK_EQ(tap.state, TAP_RTI);
    uint8_t c[4] = { (uint8_t)(DJ_CMD_CLK | DJ_MOD_READOUT), DJ_SIG_TMS, 5, DJ_CMD_STOP };
    bulk_out(c, 4);                                      /* 5 x TMS=1 -> Test-Logic-Reset */
    CHECK_EQ(tap.state, TAP_TLR);
    CHECK_EQ(H.resp_n, 1);
}

static void test_core_bit_order(void) {
    /* Direct core check: 12 bits through BYPASS, MSB-first packing on both sides. */
    host_init(3, 0);
    h_reset_to_idle();
    h_shift_ir(TAP_IR_BYPASS);
    h_tms_str("100");
    uint8_t tdi[2] = { 0xA5, 0xF0 }, tdo[2] = { 0, 0 };
    jtag_core_xfer(&H.jtag, tdi, tdo, 12);
    /* stream in: 1010 0101 1111 ; out = 0 then in delayed by one */
    CHECK_EQ(tdo[0], 0x52);   /* 0101 0010 */
    CHECK_EQ(tdo[1], 0xF0);   /* 1111 (0000 pad) */
}

static void test_idle_reset_and_unknown(void) {
    host_init(3, 0);
    uint8_t partial[5] = { DJ_CMD_XFER, 0x00, 0x40, 0x11, 0x22 };   /* 64 bits announced, 2 sent */
    bulk_out(partial, 5);
    CHECK(H.dj.n > 0);
    H.now += DJTAG_IDLE_RESET_MS + 1;
    uint8_t info[2] = { DJ_CMD_INFO, DJ_CMD_STOP }, rsp[10];
    bulk_out(info, 2);
    CHECK_EQ(H.dj.idle_resets, 1);
    CHECK(bulk_in(rsp, 10) == 0 && rsp[0] == 'D');

    uint8_t bad[3] = { 0x0F, DJ_CMD_INFO, DJ_CMD_STOP };   /* unknown -> buffer dropped */
    bulk_out(bad, 3);
    CHECK_EQ(H.dj.errors, 1);
    CHECK_EQ(H.resp_n, 0);
    bulk_out(info, 2);
    CHECK_EQ(H.resp_n, 10);

    uint8_t huge[3] = { DJ_CMD_XFER, 0xFF, 0xFF };          /* > DJTAG_MAX_BITS */
    bulk_out(huge, 3);
    CHECK_EQ(H.dj.errors, 2);
}

static void test_bootloader_cmd(void) {
    host_init(3, 0);
    uint8_t c[2] = { DJ_CMD_GOTOBOOTLOADER, DJ_CMD_STOP };
    bulk_out(c, 2);
    CHECK_EQ(H.bootloader_calls, 1);
}

static void test_release_hiz(void) {
    host_init(3, 0);
    h_reset_to_idle();
    CHECK(H.jtag.enabled && tap.driven);
    jtag_core_enable(&H.jtag, false);
    CHECK(!tap.driven);
    uint32_t e = tap.rising_edges;
    h_tms_str("11111");          /* next host command re-acquires the pins automatically */
    CHECK(tap.driven);
    CHECK_EQ(tap.rising_edges - e, 5);
}

int main(void) {
    printf("=== JTAG core + DirtyJTAG protocol ===\n");
    RUN(test_info_and_freq);
    RUN(test_idcode_v3);
    RUN(test_idcode_v2);
    RUN(test_idcode_random_packets);
    RUN(test_bypass_long_v3);
    RUN(test_bypass_long_v2);
    RUN(test_bypass_odd_lengths);
    RUN(test_scratch_write_read);
    RUN(test_no_read_has_no_response);
    RUN(test_clk_counts);
    RUN(test_core_bit_order);
    RUN(test_idle_reset_and_unknown);
    RUN(test_bootloader_cmd);
    RUN(test_release_hiz);
    UNIT_END("test_jtag");
}
