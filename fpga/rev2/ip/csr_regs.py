#
# OpenSFP-USB rev2: C4 register map (LiteX CSRs, read/written by the RP2040 over UARTBone, C2),
# runtime USB serial number, LEDs.
# MIT License.
#
# Names (csr.csv): ctrl_id, ctrl_scratch, usb_status, usb_ctrl, usb_serial0, usb_serial1,
# usb_counters_{rx_frames,tx_frames,errors}, eth_status, eth_counters_{rx_frames,tx_frames,
# crc_errors,drops,rx_errors}, leds_override. Counters: 32-bit, saturating.

from migen import *
from migen.genlib.cdc import MultiReg

from litex.gen import *

from litex.soc.interconnect.csr import CSRStatus, CSRStorage, CSRField

CTRL_ID = 0x0F5F0002

def add_counter(module, csr, *events):
    """32-bit saturating counter (carry out holds it) of 1-bit event pulses (several per cycle)."""
    inc = Signal(2)
    nxt = Signal(33)
    module.comb += [
        inc.eq(Reduce("ADD", [Cat(e, C(0, 1)) for e in events])),
        nxt.eq(csr.status + inc),
    ]
    module.sync += If(~nxt[32], csr.status.eq(nxt[:32]))

class Stable(LiteXModule):
    """Debounced level: follows i after it has been stable for `cycles`."""
    def __init__(self, i, cycles):
        self.o = Signal()
        count = Signal(max=cycles + 1)
        self.sync += If(i == self.o,
            count.eq(0)
        ).Elif(count == cycles,
            self.o.eq(i),
            count.eq(0),
        ).Else(
            count.eq(count + 1)
        )

class CtrlCSR(LiteXModule):
    def __init__(self):
        self._id      = CSRStatus(32, reset=CTRL_ID, description="Identifier: 0x0F5F0002 (OpenSFP rev2).")
        self._scratch = CSRStorage(32, reset=0x12345678, description="Scratch register.")

class USBCSR(LiteXModule):
    def __init__(self, sys_clk_freq, ready, configured, active, lane, ev, connect_delay=500e-3):
        self._status = CSRStatus(fields=[
            CSRField("u0",         size=1, offset=0, description="SuperSpeed link in U0 (stable 2 ms)."),
            CSRField("lane",       size=1, offset=1, description="GTR12 lane in use: 0 (CC1 pair), 1 (CC2 pair)."),
            CSRField("gen",        size=2, offset=2, description="USB 3.2 generation: 1 (Gen 1)."),
            CSRField("configured", size=1, offset=4, description="SET_CONFIGURATION done."),
            CSRField("active",     size=1, offset=5, description="NCM data interface in alternate setting 1."),
            CSRField("enabled",    size=1, offset=6, description="SuperSpeed PHY enabled (connect policy)."),
        ])
        self._ctrl = CSRStorage(fields=[
            CSRField("enable",     size=1, offset=0, description="Enable the SuperSpeed PHY now (else 500 ms after configuration)."),
            CSRField("lane_force", size=2, offset=1, description="0: automatic lane, 1: lane 0, 2: lane 1."),
        ])
        self._serial0 = CSRStorage(32, description="iSerialNumber characters 0-7 (hex digits, MSB first).")
        self._serial1 = CSRStorage(32, description="iSerialNumber characters 8-15.")
        self._counters_rx_frames = CSRStatus(32, description="Datagrams received from the host (valid).")
        self._counters_tx_frames = CSRStatus(32, description="Datagrams sent to the host.")
        self._counters_errors    = CSRStatus(32, description="Malformed NTBs/datagrams from the host.")
        self.lane_force = self._ctrl.fields.lane_force
        self.enabled    = Signal()

        # # #

        self.stable = Stable(ready, int(2e-3*sys_clk_freq))
        delay = int(connect_delay*sys_clk_freq)
        count = Signal(max=delay + 1)
        self.sync += If(count != delay, count.eq(count + 1))
        self.sync += self.enabled.eq(self._ctrl.fields.enable | (count == delay)) # Registered: PHY reset.
        self.comb += [

            self._status.fields.u0.eq(self.stable.o),
            self._status.fields.lane.eq(lane),
            self._status.fields.gen.eq(1),
            self._status.fields.configured.eq(configured),
            self._status.fields.active.eq(active),
            self._status.fields.enabled.eq(self.enabled),
        ]
        add_counter(self, self._counters_rx_frames, ev["eth_tx_frames"], ev["eth_tx_drops"])
        add_counter(self, self._counters_tx_frames, ev["usb_tx_frames"])
        add_counter(self, self._counters_errors, ev["ncm_bad_ntb"], ev["ncm_bad_dg"])

class ETHCSR(LiteXModule):
    def __init__(self, block_lock, link_up, ev, speed=0):
        self._status = CSRStatus(fields=[
            CSRField("block_lock", size=1, offset=0, description="10GBASE-R block lock."),
            CSRField("link_up",    size=1, offset=1, description="Link up (PCS status)."),
            CSRField("speed",      size=1, offset=2, description="0: 10G, 1: 1G."),
        ])
        self._counters_rx_frames  = CSRStatus(32, description="Frames received (good FCS) from the line.")
        self._counters_tx_frames  = CSRStatus(32, description="Frames sent on the line.")
        self._counters_crc_errors = CSRStatus(32, description="Frames received with an FCS error.")
        self._counters_drops      = CSRStatus(32, description="Whole frames dropped (ring full, link down, inactive).")
        self._counters_rx_errors  = CSRStatus(32, description="Frames received with other errors (runt, oversize, block errors).")

        # # #

        lock = Signal()
        self.specials += MultiReg(block_lock, lock)
        self.comb += [
            self._status.fields.block_lock.eq(lock),
            self._status.fields.link_up.eq(link_up),
            self._status.fields.speed.eq(speed),
        ]
        add_counter(self, self._counters_rx_frames, ev["eth_rx_frames"])
        add_counter(self, self._counters_tx_frames, ev["eth_tx_frames"])
        add_counter(self, self._counters_crc_errors, ev["eth_crc_errors"])
        add_counter(self, self._counters_drops, ev["eth_rx_drops"], ev["eth_tx_drops"])
        add_counter(self, self._counters_rx_errors, ev["eth_rx_errors"])

class LEDs(LiteXModule):
    """led_link: on with U0 and the Ethernet link; led_act: >= 50 ms pulse per frame (stretched).
    leds_override: en[i] forces LED i to val[i] (0: link, 1: activity)."""
    def __init__(self, sys_clk_freq, link, activity, pads=None, stretch=50e-3):
        self._override = CSRStorage(fields=[
            CSRField("en",  size=2, offset=0, description="Override LED i (0: link, 1: activity)."),
            CSRField("val", size=2, offset=2, description="LED i value when overridden."),
        ])
        self.led_link = Signal()
        self.led_act  = Signal()

        # # #

        n     = int(stretch*sys_clk_freq)
        count = Signal(max=n + 1)
        self.sync += If(activity, count.eq(n)).Elif(count != 0, count.eq(count - 1))
        en, val = self._override.fields.en, self._override.fields.val
        self.comb += [
            self.led_link.eq(Mux(en[0], val[0], link)),
            self.led_act.eq(Mux(en[1], val[1], count != 0)),
        ]
        if pads is not None:
            self.comb += [pads[0].eq(self.led_link), pads[1].eq(self.led_act)]

def hex_char(nibble):
    """ASCII hex digit (uppercase) of a 4-bit value."""
    return Mux(nibble < 10, nibble + ord("0"), nibble + (ord("A") - 10))

class RegisteredCSRBridge:
    """SoC mixin: registered Wishbone -> CSR bridge (timings: the CSR decode fan-out behind the
    UARTBone address; LiteX registers it only in SDRAM SoCs). One more cycle per CSR access."""
    def add_csr_bridge(self, name="csr", origin=None, with_register=False):
        return super().add_csr_bridge(name=name, origin=origin, with_register=True)

def _expr_bits(e):
    """Bits of a Migen expression, LSB first: ints for constant bits, 1-bit expressions else
    (Cat operands walked, so constant parts of a Cat stay known)."""
    from migen.fhdl.structure import Cat as _Cat, Constant
    if isinstance(e, _Cat):
        return [b for op in e.l for b in _expr_bits(op)]
    if isinstance(e, Constant):
        return [(e.value >> i) & 1 for i in range(len(e))]
    return [e[i] for i in range(len(e))]

def patch_ep0_rom(top, ep0, descriptors, key, words):
    """Replace the control endpoint ROM data words of one request response on read (its read port
    data intercepted): key = (bmRequestType, bRequest, wValue), words = 32-bit expressions (LE byte
    order, as the ROM). Only the bits that can differ from the ROM word are multiplexed (a constant
    bit equal to the table response is the ROM's own). Chains with other patches of the same ROM."""
    from migen.fhdl.specials import Memory
    # ROM offsets as built by USB3EndpointControl (requests in order, 4-byte words).
    rom = 0
    offset = None
    for bmRequestType, bRequest, wValue, response, kind in descriptors.get_requests():
        if (bmRequestType, bRequest, wValue) == key:
            offset = rom
            data = list(response) + [0]*(4*len(words) - len(response))
            rom_words = [int.from_bytes(bytes(data[4*j:4*j + 4]), "little") for j in range(len(words))]
            assert len(response) <= 4*len(words)
        if response is not None:
            rom += (len(response) + 3)//4
    assert offset is not None, f"request {key} not in the control endpoint table"
    mems  = [s for s in ep0._fragment.specials if isinstance(s, Memory)]
    assert len(mems) == 1
    mem   = mems[0]
    port  = next(p for p in mem.ports if p.we is None and not p.async_read)
    old   = port.dat_r
    raw   = Signal(32)
    port.dat_r = raw
    adr_q = Signal(len(port.adr))
    top.sync += If(port.re, adr_q.eq(port.adr))
    top.comb += old.eq(raw)
    for j, w in enumerate(words):
        bits = _expr_bits(w)
        assert len(bits) == 32
        diffs = [old[b].eq(v) for b, v in enumerate(bits)
            if not (isinstance(v, int) and v == (rom_words[j] >> b) & 1)]
        if diffs:
            top.comb += If(adr_q == offset + j, *diffs)

def add_runtime_serial(top, ep0, descriptors, serial0, serial1, serial_index=3):
    """iSerialNumber string descriptor (16 characters) from serial0/serial1 (64 bits, MSB first,
    rendered as hex digits), patched into the control endpoint ROM on read (patch_ep0_rom). The
    descriptor string must be 16 characters. Returns the characters (UTF-16 code units, for
    add_runtime_mac)."""
    assert len(descriptors.string(serial_index)) == 34, "serial string: 16 characters"
    nib  = [Cat(serial1, serial0)[60 - 4*i:64 - 4*i] for i in range(16)] # Character i.
    char = [Cat(hex_char(n)[:7], C(0, 9)) for n in nib]                   # UTF-16LE (16-bit).
    # Bytes: [34, 3, c0, c1, ..., c15] (2 bytes per character) -> 9 words.
    words = [Cat(C(34, 8), C(3, 8), char[0])] + \
            [Cat(char[2*j - 1], char[2*j]) for j in range(1, 8)] + [Cat(char[15], C(0, 16))]
    patch_ep0_rom(top, ep0, descriptors, (0x80, 0x06, (3 << 8) | serial_index), words)
    return char

def mac_from_serial(serial):
    """MAC address (48-bit int) of a board from its 64-bit serial (usb_serial0 << 32 | usb_serial1,
    the RP2040 flash unique ID): 02:xx:xx:xx:xx:xx, locally administered unicast, xx = the
    serial's low 40 bits (its last 10 hex digits: the varying part of the flash unique IDs; the
    first digits are shared by flash lots). Serial 0 (not written yet): 02:00:00:00:00:00."""
    return (0x02 << 40) | (serial & 0xffffffffff)

def add_runtime_mac(top, ep0, descriptors, serial_chars, mac_index=4):
    """CDC iMACAddress string (12 hex digits: the host's interface MAC address) of the board,
    mac_from_serial: "02" + the last 10 characters of the runtime iSerialNumber (serial_chars:
    add_runtime_serial's characters, shared: only the ROM data multiplexing is added), patched into
    the control endpoint ROM on read (patch_ep0_rom). A constant iMACAddress gave every board the
    same host MAC address (collisions as soon as two adapters share a LAN). The table string must
    be mac_from_serial(0)."""
    assert descriptors.string(mac_index)[2::2] == list("{:012X}".format(mac_from_serial(0)).encode()), \
        "MAC string: mac_from_serial(0)"
    char = [Cat(C(ord("0"), 7), C(0, 9)), Cat(C(ord("2"), 7), C(0, 9))] + serial_chars[6:16]
    # Bytes: [26, 3, c0, c1, ..., c11] -> 7 words.
    words = [Cat(C(26, 8), C(3, 8), char[0])] + \
            [Cat(char[2*j - 1], char[2*j]) for j in range(1, 6)] + [Cat(char[11], C(0, 16))]
    patch_ep0_rom(top, ep0, descriptors, (0x80, 0x06, (3 << 8) | mac_index), words)
