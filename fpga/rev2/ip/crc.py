#
# OpenSFP-USB rev2: 64-bit CRC-32 (IEEE 802.3 / USB 3.2 DPP) engines.
# MIT License.
#
# One 8-byte equation set only (the 1..7-byte sets of a classic multi-width CRC are ~2x its area):
#   - bytes outside the frame (leading 0/4 garbage bytes of the first word, trailing bytes of the
#     last word) are zero (masked by the engine or known zero/constant by construction);
#   - leading bytes: the initial state is chosen so that processing them gives the standard initial
#     value (zero bytes: I = A^-8n * 0xffffffff; known constant bytes: folded in the same way);
#   - trailing zero bytes: the CRC register is multiplied by A^8 per byte. The generator undoes it
#     with A^-8 steps (one per cycle) after the last word; the checker compares the register with
#     the residue (0xc704dd7b) multiplied by A^8k (8 constants).
# The data contribution (B*data) is registered before the state loop (161 MHz eth clocks): the
# state update is A64*state ^ D, a shallow XOR of ~17 terms.
#
# Register domain as usb3_pipe.crc: non-reflected state, data bit i of the word in order, value =
# inverted and bit-reversed state (== zlib.crc32).

from migen import *

from litex.gen import *

POLY  = 0x04c11db7
MASK  = 0xffffffff
RESIDUE = 0xc704dd7b

# GF(2) helpers (rows: bit masks over the inputs) --------------------------------------------------

def crc_matrices(nbits, width=32, poly=POLY):
    """(A, B): next state = A*state ^ B*data for nbits data bits (rows are masks over state bits /
    data bits)."""
    state = [1 << i for i in range(width)]
    for i in range(nbits):
        msb   = state[width - 1]
        state = [0] + state[:-1]
        fb    = msb ^ (1 << (width + i))
        for j in range(width):
            if (poly >> j) & 0x1:
                state[j] ^= fb
    A = [r & ((1 << width) - 1) for r in state]
    B = [r >> width for r in state]
    return A, B

def gf2_apply(M, v):
    return sum((bin(m & v).count("1") & 1) << i for i, m in enumerate(M))

def gf2_matmul(A, B):
    """Rows of A*B (apply B then A)."""
    out = []
    for a in A:
        r = 0
        for j in range(32):
            if (a >> j) & 1:
                r ^= B[j]
        out.append(r)
    return out

def gf2_inv(A, n=32):
    rows = [[A[i], 1 << i] for i in range(n)]
    for c in range(n):
        p = next(r for r in range(c, n) if (rows[r][0] >> c) & 1)
        rows[c], rows[p] = rows[p], rows[c]
        for r in range(n):
            if r != c and (rows[r][0] >> c) & 1:
                rows[r][0] ^= rows[c][0]
                rows[r][1] ^= rows[c][1]
    return [rows[i][1] for i in range(n)]

def crc_step(state, data, nbytes):
    A, B = crc_matrices(8*nbytes)
    return gf2_apply(A, state) ^ gf2_apply(B, data)

def crc_value_int(state):
    return int("{:032b}".format(state)[::-1], 2) ^ MASK

def init_for_leading(prefix):
    """Initial state such that processing the bytes `prefix` gives 0xffffffff."""
    n = len(prefix)
    if n == 0:
        return MASK
    A, B = crc_matrices(8*n)
    d = int.from_bytes(bytes(prefix), "little")
    return gf2_apply(gf2_inv(A), MASK ^ gf2_apply(B, d))

def residue_after_zeros(k):
    A, _ = crc_matrices(8*k) if k else ([1 << i for i in range(32)], None)
    return gf2_apply(A, RESIDUE)

def xor_rows(rows, bits):
    """Migen expressions: bit i = XOR of bits selected by rows[i]."""
    out = []
    for r in rows:
        terms = [bits[j] for j in range(len(bits)) if (r >> j) & 1]
        out.append(Reduce("XOR", terms) if terms else C(0, 1))
    return out

def value_of(state):
    return Cat(*[~state[31 - i] for i in range(32)])

# Engines ------------------------------------------------------------------------------------------

class _CRC64Core(LiteXModule):
    """Registered data contribution + state loop. Inputs (same cycle): `valid`, `data` (64), `mask`
    (8, byte enables: masked bytes are zero). `init` loads `init_value` (Signal(32) or constant,
    priority over the data). One cycle of latency from valid to the state update."""
    def __init__(self, with_mask=True):
        self.init       = Signal()
        self.init_value = Signal(32)
        self.valid      = Signal()
        self.data       = Signal(64)
        self.mask       = Signal(8, reset=0xff)
        self.state      = Signal(32, reset=MASK)
        self.busy       = Signal() # Data contribution pending.

        # # #

        A, B = crc_matrices(64)
        d = self.data
        if with_mask:
            d = Signal(64)
            self.comb += d.eq(Cat(*[self.data[8*i:8*(i + 1)] & Replicate(self.mask[i], 8)
                for i in range(8)]))
        contrib   = Signal(32)
        contrib_v = Signal()
        self.sync += [
            contrib.eq(Cat(*xor_rows(B, d))),
            contrib_v.eq(self.valid),
        ]
        self.contrib_v = contrib_v
        nxt = Signal(32)
        self.comb += nxt.eq(Cat(*xor_rows(A, self.state)))
        self.next = Signal(32)
        self.comb += [
            self.next.eq(nxt ^ contrib),
            self.busy.eq(contrib_v),
        ]


class CRC32Gen64(LiteXModule):
    """Frame CRC generator (Ethernet FCS), 64-bit words.

    init (pulse, before the first word): s4 selects 4 leading zero bytes (frame at byte 4 of its
    first word). valid/data/mask: words (mask: frame bytes; the bytes before/after the frame
    masked). last (with valid): last word, pad: trailing masked bytes of the last word (0-7).
    done (level): value (FCS, byte 0 first on value[0:8]) valid, until the next init.
    """
    def __init__(self):
        self.init  = Signal()
        self.s4    = Signal()
        self.valid = Signal()
        self.data  = Signal(64)
        self.mask  = Signal(8)
        self.last  = Signal()
        self.pad   = Signal(3)
        self.done  = Signal()
        self.value = Signal(32)

        # # #

        self.core = core = _CRC64Core(with_mask=True)
        self.comb += [
            core.valid.eq(self.valid),
            core.data.eq(self.data),
            core.mask.eq(self.mask),
        ]
        ainv  = gf2_inv(crc_matrices(8)[0])
        corr  = Signal(32)
        self.comb += corr.eq(Cat(*xor_rows(ainv, core.state)))
        i0    = init_for_leading([])
        i4    = init_for_leading([0]*4)
        last_d = Signal()
        count  = Signal(3)
        phase  = Signal(2) # 0: data, 1: last pending, 2: correcting, 3: done.
        self.sync += [
            last_d.eq(self.valid & self.last),
            If(self.init,
                core.state.eq(Mux(self.s4, i4, i0)),
                phase.eq(0),
            ).Elif(core.contrib_v,
                core.state.eq(core.next),
                If(last_d,
                    phase.eq(Mux(count == 0, 3, 2)),
                )
            ).Elif(phase == 2,
                core.state.eq(corr),
                count.eq(count - 1),
                If(count == 1, phase.eq(3)),
            ),
            If(self.valid & self.last, count.eq(self.pad)),
        ]
        self.comb += [
            self.done.eq(phase == 3),
            self.value.eq(value_of(core.state)),
        ]


class CRC32Check64(LiteXModule):
    """Frame CRC checker (residue), 64-bit words, data including the FCS.

    init (pulse, before the first word): init_value selects the leading bytes (see
    init_for_leading: zero bytes or a known preamble). valid/data: words (no mask: bytes after the
    frame must be zero), last (with valid), pad: trailing zero bytes of the last word. ok (pulse,
    two cycles after the last word): CRC correct; done (pulse, same cycle): result valid.
    """
    def __init__(self, init_values, pad0_is_8=False):
        self.init  = Signal()
        self.sel   = Signal(max=max(2, len(init_values)))
        self.valid = Signal()
        self.data  = Signal(64)
        self.last  = Signal()
        self.pad   = Signal(3)
        self.ok    = Signal()
        self.done  = Signal()

        # # #

        self.core = core = _CRC64Core(with_mask=False)
        self.comb += [
            core.valid.eq(self.valid),
            core.data.eq(self.data),
        ]
        inits   = Array(C(v, 32) for v in init_values)
        last_d  = Signal()
        last_dd = Signal()
        pad_d   = Signal(3)
        self.sync += [
            last_d.eq(self.valid & self.last),
            last_dd.eq(last_d),
            If(self.valid & self.last, pad_d.eq(self.pad)),
            If(self.init,
                core.state.eq(inits[self.sel]),
            ).Elif(core.contrib_v,
                core.state.eq(core.next),
            ),
        ]
        residues = Array(C(residue_after_zeros(8 if (k == 0 and pad0_is_8) else k), 32) for k in range(8))
        self.comb += [
            self.done.eq(last_dd),
            self.ok.eq(last_dd & (core.state == residues[pad_d])),
        ]
