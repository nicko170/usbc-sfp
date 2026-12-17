// OpenSFP-USB rev2: Verilator harness of fpga/rev2/sim/ncm_usb_top.py for the USB/IP kernel test.
//
// - Host controller model (USB 3.2 chapter 8, transaction level, as an xHCI schedules a device's
//   endpoints): control transfers (SETUP DP / Data stage DPs + ACK TPs / STATUS TP), Bulk/Interrupt
//   IN (ACK TP requests with NumP, NRDY/ERDY flow control, EOB, short packets end the transfer),
//   Bulk OUT (bursts within the device NumP window, retries, ERDY after NumP=0, ZLP on
//   URB_ZERO_PACKET). Endpoint parameters come from the configuration descriptor the kernel read
//   (wMaxPacketSize, bMaxBurst), as an xHCI's Configure Endpoint. Protocol violations by the device
//   are logged and counted (stats "violations"): the test fails on any.
// - URBs from the Python USB/IP server (sim/ncm_dut/dut_backend.py) over a Unix socket.
// - Line partner: XGMII frames <-> a TAP device (or MAC loopback), FCS checked on TX.
// - NTB16 checks/statistics: every IN transfer of the data interface is parsed (NTH16/NDP16,
//   datagrams per NTB), every OUT transfer too (what Linux cdc_ncm sends).
//
// MIT License.

#include "Vncm_usb_top.h"
#include "verilated.h"

#include <algorithm>
#include <cerrno>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <fcntl.h>
#include <linux/if.h>
#include <linux/if_tun.h>
#include <map>
#include <poll.h>
#include <signal.h>
#include <string>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <vector>

typedef std::vector<uint8_t> Bytes;

// Globals ---------------------------------------------------------------------------------------

static Vncm_usb_top *top;
static uint64_t cyc = 0;           // sys cycles.
static FILE *logfp = stderr;
static bool verbose = false;
static std::map<std::string, uint64_t> stats;
static std::map<std::string, std::string> last_violation;

static void logmsg(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    fprintf(logfp, "[%10llu] ", (unsigned long long)cyc);
    vfprintf(logfp, fmt, ap);
    fprintf(logfp, "\n");
    fflush(logfp);
    va_end(ap);
}

static void violation(const char *kind, const char *fmt, ...) {
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    stats[std::string("violation.") + kind]++;
    stats["violations"]++;
    last_violation[kind] = buf;
    logmsg("VIOLATION %s: %s", kind, buf);
}

// Protocol constants (USB 3.2 8.x) ---------------------------------------------------------------

enum { TYPE_TP = 0x04, TYPE_DP = 0x08 };
enum { TP_ACK = 1, TP_NRDY = 2, TP_ERDY = 3, TP_STATUS = 4, TP_STALL = 5, TP_DEV_NOTIF = 6,
       TP_PING = 7, TP_PING_RESP = 8 };
enum { URB_ZERO_PACKET = 0x40 };
static const int EP0_MAXP = 512;

static uint32_t tp_dw1(int sub, int ept, int dir, int nump, int seq, int retry = 0) {
    return (sub & 0xf) | ((retry & 1) << 6) | ((dir & 1) << 7) | ((ept & 0xf) << 8) |
           ((nump & 0x1f) << 16) | ((seq & 0x1f) << 21);
}
static uint32_t dph_dw1(int seq, int ept, int dir, int len, int setup = 0) {
    return (seq & 0x1f) | ((dir & 1) << 7) | ((ept & 0xf) << 8) | ((setup & 1) << 15) |
           ((uint32_t)(len & 0xffff) << 16);
}

// Host -> device packets (the "wire": one Header Packet, then its DPP) --------------------------

struct HostPkt {
    uint32_t dw0, dw1, dw2;
    bool dpp;
    Bytes data;
    int ept;
    bool setup;
};
static std::deque<HostPkt> host_tx;
static int dev_addr = 0; // Address the host uses (after its SET_ADDRESS).

static void send_tp(int sub, int ept, int dir, int nump, int seq, int retry = 0, int pp = 0) {
    host_tx.push_back({(uint32_t)(TYPE_TP | (dev_addr << 25)), tp_dw1(sub, ept, dir, nump, seq, retry),
                       (uint32_t)pp << 27, false, {}, ept, false});
}
static void send_dp(int ept, int seq, const uint8_t *p, int len, bool setup = false) {
    HostPkt k{(uint32_t)(TYPE_DP | (dev_addr << 25)), dph_dw1(seq, ept, 0, len, setup), 0, true,
              Bytes(p, p + len), ept, setup};
    host_tx.push_back(k);
}

// Transfers --------------------------------------------------------------------------------------

struct Xfer {
    uint32_t id;
    int ep, dir;
    uint32_t flags;
    uint8_t setup[8];
    uint32_t length;
    Bytes buf;       // OUT data / IN data received.
    bool internal;   // Host model's own request (SET_ADDRESS): no completion message.
    uint64_t t0;
};
static void complete(Xfer *x, int status);

static int packets_of(uint32_t n, int maxp) { return n == 0 ? 1 : (int)((n + maxp - 1) / maxp); }

// NTB16 checks -----------------------------------------------------------------------------------

static uint16_t le16(const Bytes &b, size_t o) { return o + 2 <= b.size() ? b[o] | (b[o + 1] << 8) : 0; }
static uint32_t le32(const Bytes &b, size_t o) { return le16(b, o) | ((uint32_t)le16(b, o + 2) << 16); }

static int in_ntb_seq = -1;
static bool in_resync = false; // Host dropped IN data (unlinked transfer): next NTB may be a fragment.
static void hist(const char *name, int v) {
    char k[64];
    snprintf(k, sizeof k, "%s.%d", name, v);
    stats[k]++;
}

// Parses an NTB16; returns the datagram count (-1: invalid, reason logged as a violation when
// strict, else counted).
static int parse_ntb(const Bytes &b, const char *dir, bool strict) {
    char what[64];
    snprintf(what, sizeof what, "ntb_%s", dir);
    auto bad = [&](const char *why) {
        if (strict) violation(what, "%s (len %zu)", why, b.size());
        else stats[std::string(what) + ".invalid"]++;
        return -1;
    };
    if (b.size() < 12 || le32(b, 0) != 0x484d434e) return bad("NTH16 signature");
    if (le16(b, 4) != 12) return bad("wHeaderLength");
    uint16_t block = le16(b, 8);
    if (block != b.size() && !(block == 0 && b.size() > 0)) {
        // Linux pads OUT NTBs (block length < transfer length allowed for OUT? no: wBlockLength =
        // transfer length, padding included).
        return bad("wBlockLength != transfer length");
    }
    if (std::string(dir) == "in") {
        int seq = le16(b, 6);
        if (in_ntb_seq >= 0 && !in_resync && seq != ((in_ntb_seq + 1) & 0xffff) && seq != 0) {
            violation("ntb_in", "wSequence %d after %d", seq, in_ntb_seq);
        }
        in_ntb_seq = seq;
    }
    size_t ndp = le16(b, 10);
    int n = 0;
    int guard = 0;
    while (ndp) {
        if (++guard > 64) return bad("NDP chain loop");
        if (ndp % 4 || ndp + 16 > b.size()) return bad("wNdpIndex");
        uint32_t sig = le32(b, ndp);
        if (sig != 0x304d434e && sig != 0x314d434e) return bad("NDP16 signature");
        size_t len = le16(b, ndp + 4);
        if (len < 16 || len % 4 || ndp + len > b.size()) return bad("NDP16 wLength");
        for (size_t e = ndp + 8; e + 4 <= ndp + len; e += 4) {
            size_t di = le16(b, e), dl = le16(b, e + 2);
            if (di == 0 || dl == 0) break;
            if (di + dl > b.size()) return bad("datagram past the block");
            if (dl < 14) return bad("datagram shorter than an Ethernet header");
            n++;
            hist((std::string("dg_len_") + dir).c_str(), dl > 1500 ? (int)dl : (int)(dl / 100) * 100);
        }
        ndp = le16(b, ndp + 6);
    }
    hist((std::string("dg_per_ntb_") + dir).c_str(), n);
    stats[std::string("datagrams_") + dir] += n;
    stats[std::string("ntbs_") + dir]++;
    uint64_t &mx = stats[std::string("max_dg_per_ntb_") + dir];
    if ((uint64_t)n > mx) mx = n;
    uint64_t &ml = stats[std::string("max_ntb_len_") + dir];
    if (b.size() > ml) ml = b.size();
    return n;
}

// Endpoint parameters (configuration descriptor) -------------------------------------------------

struct EpParams { int maxp = 1024, burst = 1, type = 2, iface = -1; bool known = false; };
static EpParams ep_params[16][2];
static int notif_ept = -1, bulk_in_ept = -1, bulk_out_ept = -1;

static void parse_config(const Bytes &d) {
    int last_ep = -1, last_dir = 0, cur_if = -1;
    for (size_t i = 0; i + 2 <= d.size() && d[i] >= 2; i += d[i]) {
        int len = d[i], type = d[i + 1];
        if (i + len > d.size()) break;
        if (type == 4 && len >= 9) cur_if = d[i + 2];
        if (type == 5 && len >= 7) {
            int addr = d[i + 2], attr = d[i + 3] & 3;
            int ept = addr & 0xf, dir = addr >> 7;
            EpParams &p = ep_params[ept][dir];
            p.maxp = (d[i + 4] | (d[i + 5] << 8)) & 0x7ff;
            p.type = attr;
            p.burst = 1;
            p.known = true;
            p.iface = cur_if;
            last_ep = ept;
            last_dir = dir;
            if (attr == 3 && dir) notif_ept = ept;
            if (attr == 2 && dir) bulk_in_ept = ept;
            if (attr == 2 && !dir) bulk_out_ept = ept;
        } else if (type == 0x30 && len >= 6 && last_ep >= 0) {
            ep_params[last_ep][last_dir].burst = d[i + 2] + 1;
        }
    }
    for (int e = 1; e < 16; e++)
        for (int dir = 0; dir < 2; dir++)
            if (ep_params[e][dir].known && verbose)
                logmsg("endpoint %d %s: type %d maxp %d burst %d", e, dir ? "IN" : "OUT",
                       ep_params[e][dir].type, ep_params[e][dir].maxp, ep_params[e][dir].burst);
}

// Control endpoint -------------------------------------------------------------------------------

struct CtrlEp {
    std::deque<Xfer *> q;
    Xfer *cur = nullptr;
    enum { IDLE, SETUP, DIN, DOUT, STATUS } st = IDLE;
    int seq = 0;
    uint32_t off = 0;
    int chunk = 0;
    uint64_t t0 = 0;

    uint16_t wlength() const { return cur->setup[6] | (cur->setup[7] << 8); }
    bool is_in() const { return cur->setup[0] & 0x80; }

    void kick() {
        if (cur || q.empty() || drain_until) return;
        cur = q.front();
        q.pop_front();
        st = SETUP;
        t0 = cyc;
        send_dp(0, 0, cur->setup, 8, true);
    }
    void next_out() {
        chunk = std::min<int>(EP0_MAXP, (int)cur->buf.size() - (int)off);
        send_dp(0, seq, cur->buf.data() + off, chunk);
    }
    void finish(int status) {
        Xfer *x = cur;
        cur = nullptr;
        st = IDLE;
        complete(x, status);
        kick();
    }
    void status_stage() {
        st = STATUS;
        send_tp(TP_STATUS, 0, 0, 0, 0);
    }
    void on_tp(int sub, int nump, int tseq, int retry) {
        if (drain_until) return;
        if (!cur) { violation("ep0", "TP subtype %d without a control transfer", sub); return; }
        if (sub == TP_STALL) {
            stats["ep0_stalls"]++;
            if (verbose) logmsg("ep0 STALL bmRequestType %02x bRequest %02x wValue %04x", cur->setup[0],
                                cur->setup[1], cur->setup[2] | (cur->setup[3] << 8));
            finish(-EPIPE);
            return;
        }
        if (sub != TP_ACK) { violation("ep0", "TP subtype %d in stage %d", sub, st); return; }
        switch (st) {
        case SETUP:
            if (retry) { send_dp(0, 0, cur->setup, 8, true); return; }
            if (tseq != 1) violation("ep0", "SETUP ACK seq %d", tseq);
            if (wlength() == 0) status_stage();
            else if (is_in()) { st = DIN; seq = 0; send_tp(TP_ACK, 0, 1, 1, 0, 0, 1); }
            else { st = DOUT; seq = 0; off = 0; next_out(); }
            break;
        case DOUT:
            if (retry) { next_out(); return; }
            if (tseq != ((seq + 1) & 31)) { violation("ep0", "OUT data ACK seq %d (sent %d)", tseq, seq); }
            seq = (seq + 1) & 31;
            off += chunk;
            if (off >= cur->buf.size()) status_stage();
            else next_out();
            break;
        case STATUS:
            finish(0);
            break;
        default:
            violation("ep0", "ACK TP in stage %d", st);
        }
    }
    void on_dp(int dseq, const Bytes &data) {
        if (drain_until) return;
        if (!cur || st != DIN) { violation("ep0", "unexpected DP"); return; }
        if (dseq != seq) { violation("ep0", "IN DP seq %d expected %d", dseq, seq); return; }
        if ((int)data.size() > EP0_MAXP) violation("ep0", "IN DP of %zu bytes", data.size());
        uint32_t room = wlength() - cur->buf.size();
        if (data.size() > room) {
            violation("ep0", "IN data stage longer than wLength (%zu > %u)", data.size(), room);
        }
        cur->buf.insert(cur->buf.end(), data.begin(), data.begin() + std::min<size_t>(data.size(), room));
        seq = (seq + 1) & 31;
        if ((int)data.size() < EP0_MAXP || cur->buf.size() >= wlength()) {
            send_tp(TP_ACK, 0, 1, 0, seq);
            status_stage();
        } else {
            send_tp(TP_ACK, 0, 1, 1, seq, 0, 1);
        }
    }
    uint64_t drain_until = 0;
    void abort() {
        // Control transfer cancelled mid-flight: the device's late responses are ignored for a
        // while, the next SETUP restarts the control pipe.
        cur = nullptr;
        st = IDLE;
        drain_until = cyc + 20000;
    }
    void watchdog() {
        if (!cur && drain_until && cyc >= drain_until) { drain_until = 0; kick(); }
        if (cur && cyc - t0 > 4000000) {
            violation("ep0", "control transfer %02x %02x stuck in stage %d", cur->setup[0], cur->setup[1], st);
            finish(-ETIMEDOUT);
        }
    }
};

// IN endpoint (Bulk, Interrupt) ------------------------------------------------------------------


struct InEp {
    int ept = 0;
    std::deque<Xfer *> q;
    Xfer *cur = nullptr;
    int seq = 0;             // Next DP Sequence Number expected.
    uint64_t abs = 0;        // Absolute count of DPs received (seq = abs mod 32).
    uint64_t win_end = 0;    // abs end of the last window opened (ACK TP with NumP > 0).
    enum { IDLE, REQ, WAIT_ERDY } st = IDLE;
    bool halted = false;

    EpParams &p() { return ep_params[ept][1]; }
    int want() {
        uint32_t rem = cur->length - cur->buf.size();
        return std::max(1, std::min(p().burst, packets_of(rem, p().maxp)));
    }
    void ack(int nump) {
        if (nump > 0) win_end = abs + nump;
        send_tp(TP_ACK, ept, 1, nump, seq, 0, nump > 0);
    }
    void request() {
        cur = q.front();
        st = REQ;
        ack(want());
    }
    void kick() {
        if (halted) return;
        if (st == IDLE && !q.empty()) request();
    }
    void reset() {
        seq = 0;
        abs = win_end = 0;
        st = IDLE;
        cur = nullptr;
        halted = false;
    }
    void on_tp(int sub, int nump) {
        if (sub == TP_NRDY) {
            if (st != REQ) violation("in", "EP%d NRDY without a request", ept);
            st = WAIT_ERDY;
            stats["nrdy"]++;
        } else if (sub == TP_ERDY) {
            stats["erdy"]++;
            // An ERDY outside WAIT_ERDY is legal: NumP = 0 ACK TPs crossing the device's ERDY
            // (e.g. after dropped packets) make it send another one. Counted, not a violation.
            if (st != WAIT_ERDY) { stats["erdy_extra"]++; if (st == REQ) return; }
            if (nump == 0) violation("in", "EP%d ERDY with NumP 0", ept);
            st = IDLE;
            kick();
        } else if (sub == TP_STALL) {
            violation("in", "EP%d STALL", ept);
            halted = true;
            if (cur) { Xfer *x = cur; q.pop_front(); cur = nullptr; complete(x, -EPIPE); }
        } else {
            violation("in", "EP%d TP subtype %d", ept, sub);
        }
    }
    void on_dp(int dseq, bool eob, const Bytes &data) {
        // DPs are legitimate within the last window opened (also after the host closed it with
        // NumP = 0: packets the device sent before it saw the ACK TP).
        if (abs >= win_end) violation("in", "EP%d DP seq %d beyond the requested window (state %d)", ept, dseq, st);
        if (dseq != seq) {
            violation("in", "EP%d DP seq %d expected %d", ept, dseq, seq);
            send_tp(TP_ACK, ept, 1, (int)(win_end - abs), seq, 1, 1); // Retry.
            return;
        }
        seq = (seq + 1) & 31;
        abs++;
        if ((int)data.size() > p().maxp) violation("in", "EP%d DP of %zu bytes > wMaxPacketSize %d", ept, data.size(), p().maxp);
        if (!cur) {
            // Transfer unlinked while requested: data dropped (as a stopped xHCI endpoint), window
            // closed, the next transfer after the device's ERDY.
            stats["in_dropped_after_unlink"]++;
            if (ept == bulk_in_ept) in_resync = true;
            ack(0);
            st = WAIT_ERDY;
            return;
        }
        if (st != REQ) violation("in", "EP%d DP in state %d", ept, st);
        bool overflow = cur->buf.size() + data.size() > cur->length;
        size_t take = std::min<size_t>(data.size(), cur->length - cur->buf.size());
        cur->buf.insert(cur->buf.end(), data.begin(), data.begin() + take);
        bool ended = overflow || (int)data.size() < p().maxp || cur->buf.size() == cur->length;
        if (overflow) violation("babble", "EP%d %zu bytes past the %u-byte transfer", ept, data.size() - take, cur->length);
        if (ended) {
            Xfer *x = cur;
            q.pop_front();
            cur = nullptr;
            complete(x, overflow ? -EOVERFLOW : 0);
            if (!q.empty() && !eob) {
                cur = q.front();
                ack(want());
                st = REQ;
            } else {
                ack(0);
                st = WAIT_ERDY;
            }
        } else if (eob) {
            ack(0);
            st = WAIT_ERDY;
        } else {
            ack(want());
        }
    }
    bool unlink(Xfer *x) {
        auto it = std::find(q.begin(), q.end(), x);
        if (it == q.end()) return false;
        q.erase(it);
        if (x == cur) cur = nullptr; // Requested packets still arriving are dropped.
        return true;
    }
    void reset_seq() {
        // Endpoint (re)configured (SET_CONFIGURATION/SET_INTERFACE/CLEAR_FEATURE(HALT)): Sequence
        // Number 0, flow control state cleared (an xHCI Configure/Reset Endpoint), queued
        // transfers kept.
        seq = 0;
        abs = win_end = 0;
        st = IDLE;
        cur = nullptr;
        halted = false;
        kick();
    }
};

// OUT endpoint (Bulk) ----------------------------------------------------------------------------

struct OutEp {
    int ept = 0;
    std::deque<Xfer *> q;
    Xfer *cur = nullptr;
    std::vector<std::pair<uint32_t, int>> pkts; // (offset, length).
    int base_seq = 0;  // Sequence Number of pkts[0] (= next expected by the device at start).
    int next = 0;      // Next packet to send.
    int acked = 0;     // Packets acknowledged.
    int window = 0;    // NumP of the last ACK/ERDY (from acked).
    bool wait_erdy = false;
    bool halted = false;
    bool canceled = false; // cur unlinked with packets in flight: their ACKs still awaited.

    EpParams &p() { return ep_params[ept][0]; }
    void reset() {
        if (canceled && cur) delete cur;
        canceled = false;
        cur = nullptr;
        pkts.clear();
        base_seq = next = acked = 0;
        window = -1;
        wait_erdy = false;
        halted = false;
    }
    void reset_seq() {
        if (canceled && cur) delete cur;
        canceled = false;
        cur = nullptr;
        pkts.clear();
        base_seq = next = acked = 0;
        window = -1;
        wait_erdy = false;
        halted = false;
        pump();
    }
    void start() {
        cur = q.front();
        pkts.clear();
        int maxp = p().maxp;
        uint32_t n = cur->buf.size();
        for (uint32_t o = 0; o < n; o += maxp) pkts.push_back({o, (int)std::min<uint32_t>(maxp, n - o)});
        if (n == 0 || (n % maxp == 0 && (cur->flags & URB_ZERO_PACKET))) pkts.push_back({n, 0});
        next = acked = 0;
        if (window < 0) window = p().burst;
    }
    void pump() {
        if (halted) return;
        if (!cur && !q.empty()) start();
        if (cur && canceled && next >= (int)pkts.size()) return;
        if (!cur || wait_erdy) return;
        while (next < (int)pkts.size() && next - acked < window) {
            send_dp(ept, (base_seq + next) & 31, cur->buf.data() + pkts[next].first, pkts[next].second);
            next++;
        }
    }
    void on_tp(int sub, int nump, int tseq, int retry) {
        if (sub == TP_ACK) {
            if (!cur) { violation("out", "EP%d ACK TP without a transfer", ept); return; }
            int a = (tseq - base_seq) & 31;
            if (a > next) { violation("out", "EP%d ACK seq %d past the sent packets", ept, tseq); return; }
            if (a < acked) { violation("out", "EP%d ACK seq %d went back (acked %d)", ept, tseq, acked); return; }
            acked = a;
            if (retry) { next = acked; stats["out_retries"]++; }
            window = nump;
            if (nump == 0) { wait_erdy = true; stats["out_nump0"]++; }
            if (acked == (int)pkts.size()) {
                Xfer *x = cur;
                cur = nullptr;
                base_seq = tseq;
                if (canceled) { canceled = false; delete x; }
                else { q.pop_front(); complete(x, 0); }
            }
            pump();
        } else if (sub == TP_ERDY) {
            stats["erdy"]++;
            if (!wait_erdy) violation("out", "EP%d ERDY without NumP 0", ept);
            wait_erdy = false;
            window = nump;
            pump();
        } else if (sub == TP_NRDY) {
            wait_erdy = true;
            next = acked;
        } else if (sub == TP_STALL) {
            violation("out", "EP%d STALL", ept);
            halted = true;
            if (cur) {
                Xfer *x = cur;
                cur = nullptr;
                if (canceled) { canceled = false; delete x; } else { q.pop_front(); complete(x, -EPIPE); }
            }
        } else {
            violation("out", "EP%d TP subtype %d", ept, sub);
        }
    }
    // Returns true when x can be freed by the caller.
    bool unlink(Xfer *x) {
        auto it = std::find(q.begin(), q.end(), x);
        if (it == q.end()) return false;
        q.erase(it);
        if (x == cur) {
            if (next == acked) {
                // Nothing in flight: the next transfer starts at the device's expected Sequence
                // Number.
                base_seq = (base_seq + acked) & 31;
                cur = nullptr;
            } else {
                // Packets in flight (as a stopped xHCI endpoint): no new packets, the ACKs of the
                // sent ones still awaited before the next transfer (Sequence Numbers in sync).
                pkts.resize(next);
                canceled = true;
                stats["out_unlinked_in_flight"]++;
                return false;
            }
        }
        return true;
    }
};

static CtrlEp ep0;
static InEp ins[16];
static OutEp outs[16];
static std::map<uint32_t, Xfer *> xfers;

// IPC (Python USB/IP server) ---------------------------------------------------------------------

static int lsock = -1, csock = -1;
static Bytes rxbuf;

static void ipc_send(uint8_t type, const Bytes &payload) {
    if (csock < 0) return;
    Bytes m(5);
    uint32_t n = payload.size() + 1;
    memcpy(m.data(), &n, 4);
    m[4] = type;
    m.insert(m.end(), payload.begin(), payload.end());
    size_t o = 0;
    while (o < m.size()) {
        ssize_t r = send(csock, m.data() + o, m.size() - o, MSG_NOSIGNAL);
        if (r < 0) {
            if (errno == EAGAIN || errno == EINTR) { usleep(50); continue; }
            logmsg("ipc send: %s", strerror(errno));
            close(csock);
            csock = -1;
            return;
        }
        o += r;
    }
}
static void put32(Bytes &b, uint32_t v) { for (int i = 0; i < 4; i++) b.push_back(v >> (8 * i)); }

static void notif_check(const Bytes &d);
static void endpoint_requests(const uint8_t *setup);

static void complete(Xfer *x, int status) {
    stats[x->dir ? "xfers_in" : "xfers_out"]++;
    if (x->ep != 0 && x->dir && status == 0) {
        if (x->ep == bulk_in_ept) {
            // After the host dropped IN data, the next transfer can be the rest of that NTB.
            int n = parse_ntb(x->buf, "in", !in_resync);
            if (in_resync) {
                if (n >= 0) in_resync = false;
                else stats["ntb_in.fragments_after_drop"]++;
            }
        }
        if (x->ep == notif_ept) notif_check(x->buf);
    }
    if (x->ep == 0 && status == 0 && x->setup[0] == 0x80 && x->setup[1] == 6 && x->setup[3] == 2)
        parse_config(x->buf);
    if (x->internal && x->ep == 0 && x->setup[1] == 0x05 && status == 0) dev_addr = x->setup[2];
    if (x->ep == 0 && status == 0) endpoint_requests(x->setup);
    if (verbose && (x->ep == 0 || status))
        logmsg("complete id %u ep %d %s len %u status %d actual %zu", x->id, x->ep, x->dir ? "IN" : "OUT",
               x->length, status, x->dir ? x->buf.size() : (size_t)x->length);
    xfers.erase(x->id);
    if (!x->internal) {
        Bytes p;
        put32(p, x->id);
        put32(p, (uint32_t)status);
        uint32_t actual = x->dir ? x->buf.size() : (status == 0 ? x->length : 0);
        put32(p, actual);
        if (x->dir) p.insert(p.end(), x->buf.begin(), x->buf.end());
        ipc_send(0x81, p);
    }
    delete x;
}

static void submit(Xfer *x) {
    xfers[x->id] = x;
    x->t0 = cyc;
    if (x->ep == 0) {
        // The host model handles SET_ADDRESS itself (vhci-hcd answers it locally).
        x->dir = (x->setup[0] & 0x80) ? 1 : 0;
        ep0.q.push_back(x);
        ep0.kick();
    } else if (x->dir) {
        ins[x->ep].ept = x->ep;
        ins[x->ep].q.push_back(x);
        ins[x->ep].kick();
    } else {
        outs[x->ep].ept = x->ep;
        if (x->ep == bulk_out_ept) parse_ntb(x->buf, "out", false);
        outs[x->ep].q.push_back(x);
        outs[x->ep].pump();
    }
}

static void unlink_xfer(uint32_t id) {
    auto it = xfers.find(id);
    if (it == xfers.end()) return;
    Xfer *x = it->second;
    int ep = x->ep, dir = x->dir;
    bool free_it = false;
    if (ep == 0) {
        auto qi = std::find(ep0.q.begin(), ep0.q.end(), x);
        if (qi != ep0.q.end()) { ep0.q.erase(qi); free_it = true; }
        else if (ep0.cur == x) { ep0.abort(); free_it = true; }
    } else if (dir) free_it = ins[ep].unlink(x);
    else free_it = outs[ep].unlink(x);
    stats["unlinks"]++;
    xfers.erase(it);
    if (free_it) delete x;
    if (ep && !dir) outs[ep].pump();
}

// Standard requests reconfiguring endpoints: the host side follows (as an xHCI).
static void endpoint_requests(const uint8_t *st) {
    int bm = st[0], req = st[1], val = st[2] | (st[3] << 8), idx = st[4] | (st[5] << 8);
    for (int e = 1; e < 16; e++) {
        for (int dir = 0; dir < 2; dir++) {
            bool hit = false;
            if (bm == 0x00 && req == 0x09) hit = true;                                   // SET_CONFIGURATION
            if (bm == 0x01 && req == 0x0b && ep_params[e][dir].iface == (idx & 0xff)) hit = true; // SET_INTERFACE
            if (bm == 0x02 && req == 0x01 && val == 0 && (idx & 0xf) == e && ((idx >> 7) & 1) == dir) hit = true;
            if (!hit) continue;
            if (dir) ins[e].reset_seq(); else outs[e].reset_seq();
        }
    }
    if (bm == 0x01 && req == 0x0b) { stats["set_interface"]++; logmsg("SET_INTERFACE(%d, alt %d)", idx, val); }
    if (bm == 0x00 && req == 0x09) stats["set_configuration"]++;
}

// Line partner (XGMII <-> TAP / loopback) --------------------------------------------------------

static int tapfd = -1;
static bool loopback = false;
static std::deque<Bytes> line_rx;  // Frames to the device (without FCS).
static uint32_t crc_table[256];
static void crc_init() {
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++) c = (c & 1) ? 0xedb88320 ^ (c >> 1) : c >> 1;
        crc_table[i] = c;
    }
}
static uint32_t crc32(const uint8_t *p, size_t n) {
    uint32_t c = 0xffffffff;
    for (size_t i = 0; i < n; i++) c = crc_table[(c ^ p[i]) & 0xff] ^ (c >> 8);
    return c ^ 0xffffffff;
}

static void line_tx_frame(const Bytes &f) {
    // f: preamble/SFD stripped, FCS included.
    if (f.size() < 64) { violation("eth_tx", "runt frame of %zu bytes", f.size()); return; }
    uint32_t fcs = f[f.size() - 4] | (f[f.size() - 3] << 8) | (f[f.size() - 2] << 16) | ((uint32_t)f[f.size() - 1] << 24);
    if (crc32(f.data(), f.size() - 4) != fcs) { violation("eth_tx", "bad FCS (len %zu)", f.size()); return; }
    stats["line_tx_frames"]++;
    hist("line_tx_len", f.size() > 1500 ? (int)f.size() : (int)(f.size() / 100) * 100);
    uint64_t &mx = stats["line_tx_max_len"];
    if (f.size() > mx) mx = f.size();
    Bytes payload(f.begin(), f.end() - 4);
    if (loopback) {
        if (line_rx.size() < 256) line_rx.push_back(payload);
    } else if (tapfd >= 0) {
        if (write(tapfd, payload.data(), payload.size()) < 0) stats["tap_write_errors"]++;
    }
}

// XGMII TX parser (eth domain).
static Bytes txf;
static bool tx_in_frame = false;
static void xgmii_tx_word(uint64_t d, uint8_t c) {
    for (int l = 0; l < 8; l++) {
        uint8_t b = d >> (8 * l);
        bool k = (c >> l) & 1;
        if (!tx_in_frame) {
            if (k && b == 0xfb) {
                if (l != 0 && l != 4) violation("eth_tx", "start in lane %d", l);
                tx_in_frame = true;
                txf.clear();
            } else if (!(k && b == 0x07) && !(k && b == 0xfd)) {
                violation("eth_tx", "unexpected XGMII %s 0x%02x out of a frame", k ? "control" : "data", b);
            }
        } else if (k) {
            if (b == 0xfd) {
                tx_in_frame = false;
                if (txf.size() < 7 || txf[6] != 0xd5) { violation("eth_tx", "bad preamble"); continue; }
                for (int i = 0; i < 6; i++) if (txf[i] != 0x55) { violation("eth_tx", "bad preamble"); break; }
                line_tx_frame(Bytes(txf.begin() + 7, txf.end()));
            } else {
                violation("eth_tx", "control 0x%02x in a frame", b);
                tx_in_frame = false;
            }
        } else {
            txf.push_back(b);
        }
    }
}

// XGMII RX generator (eth domain): each frame as a symbol stream /S/ preamble SFD frame FCS /T/,
// idles to the word end and one idle word (IPG >= 12 bytes with the idles after /T/).
static std::vector<uint16_t> rxsym; // (ctrl << 8) | byte.
static size_t rxsym_pos = 0;
static void xgmii_rx_word(uint64_t &d, uint8_t &c) {
    if (rxsym_pos >= rxsym.size() && !line_rx.empty()) {
        Bytes f = line_rx.front();
        line_rx.pop_front();
        if (f.size() < 60) f.resize(60, 0);
        uint32_t fcs = crc32(f.data(), f.size());
        rxsym.clear();
        rxsym.push_back(0x1fb);
        for (int i = 0; i < 6; i++) rxsym.push_back(0x55);
        rxsym.push_back(0xd5);
        for (uint8_t b : f) rxsym.push_back(b);
        for (int i = 0; i < 4; i++) rxsym.push_back((fcs >> (8 * i)) & 0xff);
        rxsym.push_back(0x1fd);
        while (rxsym.size() % 8) rxsym.push_back(0x107);
        for (int i = 0; i < 8; i++) rxsym.push_back(0x107);
        rxsym_pos = 0;
        stats["line_rx_frames"]++;
    }
    d = 0;
    c = 0;
    for (int l = 0; l < 8; l++) {
        uint16_t sym = rxsym_pos < rxsym.size() ? rxsym[rxsym_pos++] : 0x107;
        d |= (uint64_t)(sym & 0xff) << (8 * l);
        c |= ((sym >> 8) & 1) << l;
    }
}

// Device -> host packets -------------------------------------------------------------------------

struct DevPkt { uint32_t dw0, dw1, dw2; bool dpp; Bytes data; bool done; };
static std::deque<DevPkt> dev_rx;

static void dispatch_dev() {
    while (!dev_rx.empty() && (!dev_rx.front().dpp || dev_rx.front().done)) {
        DevPkt k = std::move(dev_rx.front());
        dev_rx.pop_front();
        int type = k.dw0 & 0x1f;
        int addr = k.dw0 >> 25;
        if (addr != dev_addr) violation("address", "device packet with address %d (expected %d)", addr, dev_addr);
        if (type == TYPE_TP) {
            int sub = k.dw1 & 0xf, dir = (k.dw1 >> 7) & 1, ept = (k.dw1 >> 8) & 0xf;
            int nump = (k.dw1 >> 16) & 0x1f, tseq = (k.dw1 >> 21) & 0x1f, retry = (k.dw1 >> 6) & 1;
            if (verbose) logmsg("dev TP sub %d ept %d dir %d nump %d seq %d", sub, ept, dir, nump, tseq);
            if (sub == TP_DEV_NOTIF) { stats["dev_notifications"]++; continue; }
            if (ept == 0) ep0.on_tp(sub, nump, tseq, retry);
            else if (dir) ins[ept].on_tp(sub, nump);
            else outs[ept].on_tp(sub, nump, tseq, retry);
        } else if (type == TYPE_DP) {
            int dseq = k.dw1 & 0x1f, eob = (k.dw1 >> 6) & 1, dir = (k.dw1 >> 7) & 1, ept = (k.dw1 >> 8) & 0xf;
            int len = k.dw1 >> 16;
            if (!k.dpp) { violation("dp", "DPH without DPP flag"); continue; }
            if ((int)k.data.size() != len) violation("dp", "EP%d DPH length %d, DPP %zu bytes", ept, len, k.data.size());
            if (!dir) { violation("dp", "device DP with direction OUT"); continue; }
            if (verbose && ept == 0) logmsg("dev DP ept %d seq %d len %d eob %d", ept, dseq, len, eob);
            stats["dev_dps"]++;
            if (ept == 0) ep0.on_dp(dseq, k.data);
            else ins[ept].on_dp(dseq, eob, k.data);
        } else {
            violation("hp", "device Header Packet type %d", type);
        }
    }
}

// Notifications ----------------------------------------------------------------------------------

static void notif_check(const Bytes &d) {
    if (d.size() >= 8 && d[0] == 0xa1 && d[1] == 0x00) {
        if (d.size() != 8) violation("notif", "NETWORK_CONNECTION of %zu bytes", d.size());
        stats[d[2] ? "notif_connected" : "notif_disconnected"]++;
        logmsg("notification NETWORK_CONNECTION %s", d[2] ? "connected" : "disconnected");
    } else if (d.size() >= 8 && d[0] == 0xa1 && d[1] == 0x2a) {
        if (d.size() != 16) { violation("notif", "CONNECTION_SPEED_CHANGE of %zu bytes", d.size()); return; }
        uint32_t dl = le32(d, 8), ul = le32(d, 12);
        stats["notif_speed"]++;
        stats["notif_speed_dl"] = dl;
        stats["notif_speed_ul"] = ul;
        logmsg("notification CONNECTION_SPEED_CHANGE %u/%u b/s", dl, ul);
    } else {
        violation("notif", "unknown notification (%zu bytes, %02x %02x)", d.size(), d.size() > 0 ? d[0] : 0,
                  d.size() > 1 ? d[1] : 0);
    }
}

// Link (connect/disconnect) ----------------------------------------------------------------------

static int link_reset_cycles = 0;
static bool connected = false;
static bool reset_on_out_dpp = false; // CMD 10: link reset right after the next Bulk OUT DPP end.

static void link_drop(const char *why);
static void drop_all() {
    for (auto &kv : xfers) delete kv.second;
    xfers.clear();
    ep0 = CtrlEp();
    for (int i = 0; i < 16; i++) {
        ins[i].q.clear(); ins[i].reset(); ins[i].ept = i;
        outs[i].q.clear(); outs[i].reset(); outs[i].ept = i;
    }
    host_tx.clear();
    dev_rx.clear();
    in_ntb_seq = -1;
    in_resync = false;
}

static void link_connect() {
    // Link training -> U0: link reset (Protocol Layer, Control Endpoint, endpoints), then the
    // host's Address Device: SET_ADDRESS (vhci-hcd completes the kernel's SET_ADDRESS locally).
    drop_all();
    for (int e = 1; e < 16; e++) ep_params[e][0] = ep_params[e][1] = EpParams();
    dev_addr = 0;
    link_reset_cycles = 16;
    connected = true;
    static uint32_t addr = 1;
    addr = addr % 120 + 1;
    Xfer *x = new Xfer();
    x->id = 0xffff0000u | addr;
    x->ep = 0;
    x->dir = 0;
    x->flags = 0;
    uint8_t s[8] = {0x00, 0x05, (uint8_t)addr, 0, 0, 0, 0, 0};
    memcpy(x->setup, s, 8);
    x->length = 0;
    x->internal = true;
    // Submitted after the reset (see main loop).
    xfers[x->id] = x;
    ep0.q.push_back(x);
    stats["connects"]++;
    logmsg("link: connect (reset, SET_ADDRESS %u)", addr);
}

// Main -------------------------------------------------------------------------------------------

static uint64_t ev_prev[11];
static const char *ev_names[] = {"eth_tx_frames", "ncm_bad_ntb", "ncm_bad_dg", "eth_tx_drops", "eth_rx_frames",
                                 "eth_crc_errors", "eth_rx_errors", "eth_rx_drops", "usb_rx_ntbs", "usb_tx_ntbs",
                                 "usb_tx_frames"};
static struct timespec t_start;
static volatile bool quit = false;
static void on_sig(int) { quit = true; }

static void ipc_poll() {
    if (csock < 0 && lsock >= 0) {
        int s = accept4(lsock, nullptr, nullptr, SOCK_NONBLOCK);
        if (s >= 0) { csock = s; logmsg("ipc: client connected"); }
    }
    if (csock < 0) return;
    uint8_t buf[65536];
    for (;;) {
        ssize_t r = recv(csock, buf, sizeof buf, MSG_DONTWAIT);
        if (r == 0) { logmsg("ipc: client gone"); close(csock); csock = -1; drop_all(); connected = false; return; }
        if (r < 0) break;
        rxbuf.insert(rxbuf.end(), buf, buf + r);
    }
    while (rxbuf.size() >= 5) {
        uint32_t n;
        memcpy(&n, rxbuf.data(), 4);
        if (rxbuf.size() < 4 + n) break;
        uint8_t type = rxbuf[4];
        const uint8_t *p = rxbuf.data() + 5;
        uint32_t plen = n - 1;
        if (type == 1 && plen >= 22) {
            Xfer *x = new Xfer();
            memcpy(&x->id, p, 4);
            x->ep = p[4];
            x->dir = p[5];
            memcpy(&x->flags, p + 6, 4);
            memcpy(x->setup, p + 10, 8);
            memcpy(&x->length, p + 18, 4);
            x->buf.assign(p + 22, p + plen);
            x->internal = false;
            if (x->ep == 0 && x->setup[0] == 0x00 && x->setup[1] == 0x05) {
                // SET_ADDRESS from the kernel (not expected through vhci): done by the host model.
                xfers[x->id] = x;
                complete(x, 0);
            } else if (!connected) {
                xfers[x->id] = x;
                complete(x, -ESHUTDOWN);
            } else {
                submit(x);
            }
        } else if (type == 2 && plen >= 4) {
            uint32_t id;
            memcpy(&id, p, 4);
            unlink_xfer(id);
        } else if (type == 3 && plen >= 5) {
            uint8_t cmd = p[0];
            uint32_t arg;
            memcpy(&arg, p + 1, 4);
            if (cmd == 1) link_connect();
            else if (cmd == 2) link_drop("USB/IP connection closed");
            else if (cmd == 3) {
                // Line: 1 up; 0 cable pulled (no light: invalid blocks and the PMA's CDR lock
                // loss, eth_rx domain reset); 2 line errors only (invalid sync headers, CDR locked).
                top->line_up = arg == 1;
                top->eth_rx_rst = arg == 0;
                logmsg("line: %s", arg == 1 ? "up" : arg == 0 ? "down (CDR lock lost)" : "errors (CDR locked)");
                stats[arg == 1 ? "line_up_cmds" : "line_down_cmds"]++;
            }
            else if (cmd == 4) {
                for (int i = 0; i < 11; i++) stats[std::string("ev.") + ev_names[i]] = ev_prev[i];
                std::string j = "{";
                char t[160];
                struct timespec tn;
                clock_gettime(CLOCK_MONOTONIC, &tn);
                snprintf(t, sizeof t, "\"cycles\": %llu, \"wall_ms\": %llu, \"link_up\": %d, \"configured\": %d, \"active\": %d",
                         (unsigned long long)cyc, (unsigned long long)((tn.tv_sec - t_start.tv_sec) * 1000 + (tn.tv_nsec - t_start.tv_nsec) / 1000000),
                         top->link_up, top->configured, top->active);
                j += t;
                for (auto &kv : stats) {
                    snprintf(t, sizeof t, ", \"%s\": %llu", kv.first.c_str(), (unsigned long long)kv.second);
                    j += t;
                }
                for (auto &kv : last_violation) {
                    std::string v;
                    for (char ch : kv.second) if (ch != '"' && ch != '\\') v += ch;
                    j += ", \"last." + kv.first + "\": \"" + v + "\"";
                }
                j += "}";
                ipc_send(0x83, Bytes(j.begin(), j.end()));
            } else if (cmd == 5) top->serial0 = arg;
            else if (cmd == 6) top->serial1 = arg;
            else if (cmd == 7) quit = true;
            else if (cmd == 8) verbose = arg;
            else if (cmd == 10) { reset_on_out_dpp = true; logmsg("armed: link reset at the next Bulk OUT DPP end"); }
            else if (cmd == 9) {
                // Maxima/histograms reset (per test step); counters and violations are kept.
                static const char *pre[] = {"max_", "dg_per_ntb", "dg_len", "line_tx_len", "line_tx_max_len"};
                for (auto it = stats.begin(); it != stats.end();) {
                    bool clr = false;
                    for (const char *p : pre) clr |= it->first.rfind(p, 0) == 0;
                    it = clr ? stats.erase(it) : std::next(it);
                }
            }
        }
        rxbuf.erase(rxbuf.begin(), rxbuf.begin() + 4 + n);
    }
}

static void tap_poll() {
    if (tapfd < 0) return;
    uint8_t buf[2048];
    for (int i = 0; i < 8 && line_rx.size() < 64; i++) {
        ssize_t r = read(tapfd, buf, sizeof buf);
        if (r <= 0) break;
        line_rx.push_back(Bytes(buf, buf + r));
        stats["tap_rx_frames"]++;
    }
}

static int tap_open(const char *name) {
    int fd = open("/dev/net/tun", O_RDWR | O_NONBLOCK);
    if (fd < 0) { perror("/dev/net/tun"); exit(1); }
    struct ifreq ifr;
    memset(&ifr, 0, sizeof ifr);
    ifr.ifr_flags = IFF_TAP | IFF_NO_PI;
    strncpy(ifr.ifr_name, name, IFNAMSIZ - 1);
    if (ioctl(fd, TUNSETIFF, &ifr) < 0) { perror("TUNSETIFF"); exit(1); }
    return fd;
}

// Host -> device wire state.
static int hw_state = 0; // 0 idle, 1 header, 2 dpp words, 3 done pulse.
static HostPkt hw_pkt;
static size_t hw_off = 0;

static void drive_host_inputs() {
    top->hh_valid = 0;
    top->hd_valid = 0;
    top->hd_done = 0;
    top->hd_ok = 0;
    top->hd_first = 0;
    top->hd_last = 0;
    if (hw_state == 0 && !host_tx.empty() && link_reset_cycles == 0 && top->link_ready) {
        hw_pkt = std::move(host_tx.front());
        host_tx.pop_front();
        hw_state = 1;
        hw_off = 0;
    }
    if (hw_state == 1) {
        top->hh_valid = 1;
        top->hh_dw0 = hw_pkt.dw0;
        top->hh_dw1 = hw_pkt.dw1;
        top->hh_dw2 = hw_pkt.dw2;
    } else if (hw_state == 2) {
        size_t n = std::min<size_t>(4, hw_pkt.data.size() - hw_off);
        uint32_t w = 0;
        for (size_t i = 0; i < n; i++) w |= (uint32_t)hw_pkt.data[hw_off + i] << (8 * i);
        top->hd_valid = 1;
        top->hd_data = w;
        top->hd_bytes = n; // dpp_layout bytes: 1-4 valid bytes.
        top->hd_first = hw_off == 0;
        top->hd_last = hw_off + n >= hw_pkt.data.size();
        top->hd_ept = hw_pkt.ept;
        top->hd_setup = hw_pkt.setup;
    } else if (hw_state == 3) {
        top->hd_done = 1;
        top->hd_ok = 1;
        top->hd_ept = hw_pkt.ept;
        top->hd_setup = hw_pkt.setup;
    }
}

static void link_drop(const char *why) {
    drop_all();
    connected = false;
    top->link_ready = 0;
    link_reset_cycles = 16;
    logmsg("link: disconnect (%s)", why);
}

static void advance_host_wire(bool hh_fire) {
    if (hw_state == 3 && reset_on_out_dpp && hw_pkt.ept != 0 && !hw_pkt.setup) {
        // The DPP has just ended (done pulse this cycle): its DPH is still queued in the Protocol
        // Layer. A link reset now (Hot Reset / Warm Reset racing the transfer).
        reset_on_out_dpp = false;
        hw_state = 0;
        stats["armed_link_resets"]++;
        link_drop("armed: link reset right after a Bulk OUT DPP");
        return;
    }
    if (hw_state == 1 && hh_fire) {
        hw_state = hw_pkt.dpp ? (hw_pkt.data.empty() ? 3 : 2) : 0;
    } else if (hw_state == 2) {
        hw_off += 4;
        if (hw_off >= hw_pkt.data.size()) hw_state = 3;
    } else if (hw_state == 3) {
        hw_state = 0;
    }
}



int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    const char *sock_path = "/tmp/osfp-ncm.sock";
    const char *tap_name = nullptr;
    const char *datadir = nullptr;
    const char *logpath = nullptr;
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        if (a == "--sock" && i + 1 < argc) sock_path = argv[++i];
        else if (a == "--tap" && i + 1 < argc) tap_name = argv[++i];
        else if (a == "--loopback") loopback = true;
        else if (a == "--datadir" && i + 1 < argc) datadir = argv[++i];
        else if (a == "--log" && i + 1 < argc) logpath = argv[++i];
        else if (a == "-v") verbose = true;
    }
    if (logpath) logfp = fopen(logpath, "w");
    if (datadir && chdir(datadir) != 0) { perror("chdir"); return 1; }
    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);
    signal(SIGPIPE, SIG_IGN);
    crc_init();
    clock_gettime(CLOCK_MONOTONIC, &t_start);
    if (tap_name) tapfd = tap_open(tap_name);

    lsock = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0);
    struct sockaddr_un sa;
    memset(&sa, 0, sizeof sa);
    sa.sun_family = AF_UNIX;
    strncpy(sa.sun_path, sock_path, sizeof sa.sun_path - 1);
    unlink(sock_path);
    if (bind(lsock, (struct sockaddr *)&sa, sizeof sa) < 0 || listen(lsock, 1) < 0) { perror("bind"); return 1; }

    top = new Vncm_usb_top;
    top->clk = 0;
    top->eth_clk = 0;
    top->rst = 1;
    top->link_ready = 0;
    top->line_up = 1;
    top->eth_rx_rst = 0;
    top->dh_ready = 1;
    top->dd_ready = 1;
    top->serial0 = 0;
    top->serial1 = 0;
    top->xgmii_rxd = 0x0707070707070707ull;
    top->xgmii_rxc = 0xff;
    top->eval();
    for (int i = 0; i < 64; i++) {
        top->clk = 1; top->eth_clk = 1; top->eval();
        top->clk = 0; top->eth_clk = 0; top->eval();
    }
    top->rst = 0;
    top->eval();
    logmsg("harness: up (socket %s, %s)", sock_path, tap_name ? tap_name : (loopback ? "loopback" : "no line"));
    fprintf(stdout, "READY\n");
    fflush(stdout);

    // Clocks: sys 8000 ps (125 MHz), eth 6400 ps (156.25 MHz: the 161 MHz eth clock net of the
    // 32/33 gearbox enable). Half periods.
    const uint64_t SYS_H = 4000, ETH_H = 3200;
    uint64_t t_sys = SYS_H, t_eth = ETH_H;
    uint64_t idle_cycles = 0;
    struct timespec t0;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    uint64_t cyc_report = 0;
    while (!quit) {
        if (t_sys <= t_eth) {
            uint64_t t = t_sys;
            t_sys += SYS_H;
            if (!top->clk) {
                // Rising edge: sample the handshakes (inputs and outputs settled), then clock.
                bool hh_fire = top->hh_valid && top->hh_ready;
                bool dh_fire = top->dh_valid && top->dh_ready;
                DevPkt hp{top->dh_dw0, top->dh_dw1, top->dh_dw2, (bool)top->dh_dpp, {}, false};
                bool dd_fire = top->dd_valid && top->dd_ready;
                uint32_t dd_data = top->dd_data;
                int dd_bytes = top->dd_bytes;
                bool dd_last = top->dd_last;
                uint8_t evs[11] = {top->ev_eth_tx_frames, top->ev_ncm_bad_ntb, top->ev_ncm_bad_dg, top->ev_eth_tx_drops,
                                   top->ev_eth_rx_frames, top->ev_eth_crc_errors, top->ev_eth_rx_errors,
                                   top->ev_eth_rx_drops, top->ev_usb_rx_ntbs, top->ev_usb_tx_ntbs, top->ev_usb_tx_frames};
                top->clk = 1;
                top->eval();
                cyc++;
                for (int i = 0; i < 11; i++) if (evs[i]) ev_prev[i]++;
                if (evs[7] && verbose) logmsg("gateware: eth_rx drop (active %d link_up %d)", top->active, top->link_up);
                bool activity = hh_fire || dh_fire || dd_fire || hw_state != 0;
                advance_host_wire(hh_fire);
                // Link down/in reset: whatever the device was transmitting is lost (as on a link
                // reset), not checked.
                bool link_live = connected && link_reset_cycles == 0;
                if (!link_live) { dh_fire = dd_fire = false; }
                if (dh_fire) dev_rx.push_back(hp);
                if (dd_fire) {
                    DevPkt *k = nullptr;
                    for (auto &d : dev_rx) if (d.dpp && !d.done) { k = &d; break; }
                    if (!k) violation("dpp", "DPP word without a DPH");
                    else {
                        int n = dd_bytes == 0 ? 0 : dd_bytes;
                        for (int i = 0; i < n; i++) k->data.push_back(dd_data >> (8 * i));
                        if (dd_last) k->done = true;
                    }
                }
                // Zero-length DPPs: the DPP reader sends one word with bytes=0 and last (checked
                // as received): nothing more to do here.
                dispatch_dev();
                if (link_reset_cycles > 0) {
                    top->link_reset = 1;
                    top->link_ready = 0;
                    if (--link_reset_cycles == 0) {
                        top->link_reset = 0;
                        top->link_ready = connected ? 1 : 0;
                        if (connected) ep0.kick();
                    }
                }
                if ((cyc & 63) == 0) {
                    ipc_poll();
                    tap_poll();
                    ep0.watchdog();
                }
                drive_host_inputs();
                if (activity) idle_cycles = 0; else idle_cycles++;
                if (idle_cycles > 50000 && (cyc % 10000) == 0 && line_rx.empty() && rxsym_pos >= rxsym.size() && !tx_in_frame) {
                    struct pollfd pf[3];
                    int n = 0;
                    if (csock >= 0) pf[n++] = {csock, POLLIN, 0};
                    if (lsock >= 0) pf[n++] = {lsock, POLLIN, 0};
                    if (tapfd >= 0) pf[n++] = {tapfd, POLLIN, 0};
                    poll(pf, n, 1);
                }
                if (cyc - cyc_report >= 50000000) {
                    struct timespec t1;
                    clock_gettime(CLOCK_MONOTONIC, &t1);
                    double s = (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) * 1e-9;
                    logmsg("sim rate: %.0f sys cycles/s", (cyc - cyc_report) / s);
                    t0 = t1;
                    cyc_report = cyc;
                }
            } else {
                top->clk = 0;
                top->eval();
            }
            (void)t;
        } else {
            t_eth += ETH_H;
            if (!top->eth_clk) {
                uint64_t d = top->xgmii_txd;
                uint8_t c = top->xgmii_txc;
                top->eth_clk = 1;
                top->eval();
                xgmii_tx_word(d, c);
                uint64_t rd;
                uint8_t rc;
                xgmii_rx_word(rd, rc);
                top->xgmii_rxd = rd;
                top->xgmii_rxc = rc;
            } else {
                top->eth_clk = 0;
                top->eval();
            }
        }
    }
    logmsg("harness: exit after %llu sys cycles", (unsigned long long)cyc);
    top->final();
    delete top;
    unlink(sock_path);
    return 0;
}
