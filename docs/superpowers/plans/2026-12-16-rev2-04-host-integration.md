# OpenSFP-USB rev2 — Plan 04: Host Software, Simulation Harness & Integration

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Retire rev1 and give rev2 its user-facing host CLI. Build a simulation harness in which the real Linux `cdc_ncm` driver enumerates the gateware's USB device and passes traffic. Then wire everything into one `make test`, write the rev A bring-up procedure, rewrite the docs with honest numbers, and produce an audited, order-ready JLC pack.

**Architecture:**
- `opensfp-ctl` (Rust) speaks the RP2040 management protocol (`firmware/rp2040/src/frame.h` + `mgmt_proto.h`) over a vendor bulk interface. It reaches FPGA registers (C4) through `MGMT_CMD_FPGA_REG_*` and updates the config flash per C5.
- The simulation harness runs the gateware's USB device core, NCM function and LiteEth MAC under Verilator via cocotb. A Python USB/IP server exports it to the kernel's `vhci_hcd`, and a TAP peer stands in for the SFP+ link partner.
- Integration is by generated files and make targets only.

**Tech Stack:**
- Rust 2021 + `nusb` (pure-Rust USB, MIT/Apache, Linux/macOS/Windows)
- Python 3.11 in `.venv` (cocotb, Verilator 5 from `/usr/bin`)
- Linux `vhci-hcd` (present: `/lib/modules/6.1.0-53-amd64/kernel/drivers/usb/usbip/vhci-hcd.ko`, host is a KVM VM, not a container)
- GNU make
- `kicad-cli` 9.0.8

**Spec:** `docs/superpowers/specs/2026-12-16-rev2-usbc-sfp-design.md`. **Contracts:** `docs/superpowers/plans/2026-12-16-rev2-00-index.md` (C1–C6).

## Global Constraints

- Branch `rev2-gw5at`. `third_party/`, `vendor/`, `.venv*/` are never committed; the Gowin licence never enters the repo.
- Licences: hardware CERN-OHL-S-2.0; software, scripts and docs code MIT; third-party code keeps its own licence, recorded in `THIRD_PARTY.md`.
- USB identities (C6), placeholders until the owner approves registration:
  - FPGA NCM device: `0x1209:0x0001`.
  - RP2040 management: `0x1209:0x0002`.
  - Manufacturer "OpenSFP"; products "OpenSFP-USB NCM" / "OpenSFP-USB Mgmt".
  - Serial = RP2040 flash unique ID.
- FPGA register map: consume only `fpga/rev2/generated/csr.csv` (C4). Required names: `ctrl_id` (RO `0x0F5F0002`), `ctrl_scratch`, `usb_status`, `usb_counters`, `eth_status`, `eth_counters`, `leds_override`.
- Flash layout (C5):
  - Golden image at `0x000000`, written only with `--golden`.
  - Update image at `0x800000` if multiboot is confirmed, else a single image at `0x000000`.
  - Header sector at `0xFFF000`: magic `OSFP`, version, length, CRC32 of the image.
- Supported modules: SFF-8472 power class ≤ 1.5 W; others refused with a host-visible reason.
- Throughput claims, rev A: USB Gen 1x1 → ~3.2 Gbps real. Never claim more in docs.
- "Tests" means tests against an external reference: the C headers compiled by a C compiler, the real Linux `cdc_ncm` driver, the USB/IP kernel protocol docs, live JLC data, `kicad-cli`. Never only against our own output.
- **OWNER-GATED actions:** anything public or that spends money, i.e. a pid.codes PR, placing a JLC order, or buying parts. The executing agent prepares the action, then stops and asks the owner. It never performs it.

## Cross-plan interfaces this plan consumes (reconcile names with Plans 01–03 at execution start)

| From | Exact artefact this plan expects |
|---|---|
| Plan 01 | `make -C fpga/rev2 test` (sims), `make -C fpga/rev2 bitstream` → `fpga/rev2/build/opensfp_rev2.fs`, `fpga/rev2/generated/csr.csv`, a Python-importable datapath module without SerDes (USB3DeviceCore → USB3CDCNCMFunction → converters → LiteEthMACCore), today in `fpga/rev2/ncm_bridge.py` |
| Plan 02 | `make -C hardware/rev2 check` (lib check + ERC + DRC, non-zero exit on any violation), `make -C hardware/rev2 fab` → `hardware/rev2/fab/{opensfp_rev2_gerbers.zip,bom_jlc.csv,cpl_jlc.csv}`, `hardware/rev2/generated/pinmap.csv` |
| Plan 03 | `make -C firmware/rp2040 test`, `make -C firmware/rp2040 firmware` (existing target) / `ci` → `firmware/rp2040/build/opensfp_mgmt.uf2`; protocol headers `firmware/rp2040/src/{frame.h,mgmt_proto.h}` (`MGMT_PROTO_VERSION` **2** after Plan 03 Task 1, frame magic `"SF"`); the CLI reads the version from `mgmt_proto.h`, never hard-codes it |

If a plan names a target differently, the first step of Task 9 adapts the top-level Makefile, not the other plan.

## Review Focus

1. **Host unplugs or crashes mid flash-update.** Expected: the golden image still boots, the update header is invalid because it is written last, and the next `opensfp-ctl status` reports `update image: invalid (interrupted)` with no device left unbootable. Test: Task 4, `flash_update_interrupted_leaves_header_invalid`.
2. **RP2040 present but FPGA off, unconfigured or config-failed.** Expected: `status` returns within 1 s and shows the FPGA state; no hang on UARTBone register reads. Test: Task 3, `status_fpga_unconfigured_is_fast`.
3. **Two boards attached.** Expected: commands without `--serial` fail and list both serials; with `--serial` they target only that board. Test: Task 2, `select_device_ambiguous_lists_serials`.
4. **CLI/firmware protocol version mismatch.** Expected: refuse with `firmware speaks protocol N, this opensfp-ctl speaks 1; update opensfp-ctl or firmware` and send nothing else. Test: Task 3, `info_proto_mismatch_refuses`.
5. **Linux user without udev permission.** Expected: an error naming the udev rule path and the install command, not a raw `EACCES`. Test: Task 2, `open_permission_denied_message`.

---

### Task 1: Retire rev1 (delete + archive tag)

**Recommendation:** delete rev1 from the tree, keep it reachable through an annotated tag, and write a short postmortem.
- Rejected: moving it to `legacy/rev1/`. That keeps Gerbers that look orderable (`hardware/gerbers/opensfp_usb_rev1_gerbers.zip`) and invented ball maps one `ls` away from a buyer, and the anti-goals forbid invented pinouts.
- Git history plus the tag preserve everything.

**Files:**
- Delete:
  - `hardware/{kicad,scripts,bom,gerbers,3d}/`
  - `fpga/{rtl,sim,constraints,build,Makefile}`
  - `firmware/{src,include,linker,tests,build,Makefile}`
  - `renders/`
  - `docs/{ARCHITECTURE,ORDER_AND_BUILD,PRE_ORDER_CHECKLIST,PRICING}.md` (rewritten in Task 11)
  - `tools/viewer_server.py` (rev1 GLB viewer)
- Keep:
  - `software/opensfp-ctl/` (reworked in Tasks 2–4)
  - `enclosure/opensfp_enclosure.scad` (header comment: "rev1 dimensions; rework for rev2 outline pending")
  - `LICENSE`
- Create: `docs/REV1_POSTMORTEM.md`
- Test: `tools/check_no_rev1.sh`

- [ ] **Step 1: Write the check.** `tools/check_no_rev1.sh` exits 1 if any of these paths exist:
  - `hardware/kicad`, `hardware/gerbers`, `fpga/rtl`, `firmware/src`, `renders`;
  - any file matching `*TLK10232*`, `*CYUSB4024*` or `*FX20*` outside `docs/REV1_POSTMORTEM.md` and `.git`.
- [ ] **Step 2: Run it.** `bash tools/check_no_rev1.sh` → expected exit 1, listing the rev1 paths.
- [ ] **Step 3: Tag, then delete.**
  - `git tag -a rev1-final -m "rev1 archive: FX20+ECP5-25F+TLK10232; NOT orderable — invented BGA ball maps, fictional FX20 registers, ECP5-25F lacks 4 SERDES lanes. See docs/REV1_POSTMORTEM.md"` on the current `main` tip.
  - Then `git rm -r` the paths above.
- [ ] **Step 4: Write `docs/REV1_POSTMORTEM.md`** (≤ 1 page): what was wrong (the four findings above, plus missing buck feedback networks and decoupling, and self-referential tests), what was kept, the lesson ("every pin from a vendor file, every test against an external reference"), and the tag name.
- [ ] **Step 5: Run the check.** `bash tools/check_no_rev1.sh` → exit 0.
- [ ] **Step 6: Commit.** `git commit -m "chore: retire rev1 (tag rev1-final); add postmortem"`

### Task 2: `opensfp-ctl` protocol codec + device discovery

**Files:**
- Modify:
  - `software/opensfp-ctl/Cargo.toml`: add `nusb = "0.1"` (pin the exact latest 0.1.x at execution, record it). Description becomes "host CLI for OpenSFP-USB rev2". Drop the "zero dependencies" claim.
- Create:
  - `software/opensfp-ctl/src/proto.rs`
  - `software/opensfp-ctl/src/device.rs`
  - `software/opensfp-ctl/tests/vectors/gen_vectors.c`
  - `software/opensfp-ctl/tests/proto_vectors.rs`
  - `software/opensfp-ctl/build.rs`: compiles `gen_vectors.c` with `cc` from `PATH` against `-I../../firmware/rp2040/src` and writes vectors into `OUT_DIR`. If no C compiler is present, it emits `cargo:warning`, and the vector tests skip with a printed reason; they do not silently pass.
- Delete: `src/transport.rs` (rev1 TLK10232/MDIO model).

**Interfaces:**
- Consumes: `firmware/rp2040/src/frame.h`, `mgmt_proto.h`.
- Produces:
  - In `proto.rs`:
    - `pub const MAGIC: [u8; 2] = *b"SF";` and `pub const PROTO_VERSION: u16 = 1;`
    - `#[repr(u8)] pub enum Cmd` with the 16 values from `mgmt_proto.h` (`Info = 0x01` … `FpgaRegWrite = 0x41`).
    - `#[repr(u8)] pub enum Status { Ok = 0, BadCmd, BadLen, BadArg, NotOwner, Io, Timeout, Busy, Unsupported, NoDevice, Protected }`
    - `pub struct Frame { pub cmd: u8, pub seq: u8, pub status: u8, pub payload: Vec<u8> }`
    - `pub fn encode(cmd: u8, seq: u8, status: u8, payload: &[u8]) -> Result<Vec<u8>, ProtoError>`: the header is `<2sBBBBH`, followed by the payload, then the CRC-32/ISO-HDLC of header+payload, little-endian. The payload must be ≤ the `max_payload` from INFO, default 1024.
    - `pub struct Deframer`, with `new()` and `feed(&mut self, data: &[u8]) -> Vec<Frame>`. It resyncs on the magic and drops frames with a bad CRC.
    - Packed decoders `MgmtInfo`, `FlashInfo`, `FpgaStatus`, `SfpStatus`, mirroring the C structs field by field: `fn parse(b: &[u8]) -> Result<Self, ProtoError>`.
  - In `device.rs`:
    - `pub trait Link { fn xfer(&mut self, req: &[u8], timeout: Duration) -> Result<Vec<u8>, LinkError>; }`
    - `pub struct UsbLink`, built on nusb: it opens the interface with class `0xFF`, subclass `0x53`, protocol `0x01`.
    - `pub fn select_device(serial: Option<&str>) -> Result<UsbLink, LinkError>`

- [ ] **Step 1: Write the failing tests.**
  - `proto::tests::golden_flash_write_frame`: `encode(0x13, 0x07, 0, &[0,1,2,3,4,5,6,7,8,9])` equals hex `5346130700000a00000102030405060708098c3efefb`. This is the same vector as `firmware/rp2040/tests/test_flash_update.c` and `host/opensfp_mgmt.py:GOLDEN`.
  - `deframer_resyncs_after_garbage_and_bad_crc`: the input `b"xx"`, then a frame with one CRC byte flipped, then a good frame, yields exactly 1 frame.
  - `proto_vectors::info_layout_matches_c`, `fpga_status_layout_matches_c`, `sfp_status_layout_matches_c`: `gen_vectors.c` fills each C struct with distinct sentinel values (e.g. `fw_version = 0x0102`) and writes `sizeof` + bytes. Rust `parse` must recover every sentinel, and Rust's computed size must equal the C `sizeof`.
  - `select_device_ambiguous_lists_serials`: `select_from(&[dev("AAA"), dev("BBB")], None)` returns `Err(LinkError::Ambiguous(vec!["AAA","BBB"]))`. Test `select_from(list, serial) -> Result<usize, LinkError>`, the pure function `select_device` uses.
  - `open_permission_denied_message`: `LinkError::from_io(io::ErrorKind::PermissionDenied).to_string()` contains `/etc/udev/rules.d/99-opensfp.rules` and `sudo cp software/opensfp-ctl/udev/99-opensfp.rules`.
- [ ] **Step 2: Run them.** `cd software/opensfp-ctl && cargo test` → expected to fail to compile (modules missing).
- [ ] **Step 3: Implement `proto.rs`, `device.rs`, `build.rs`, `gen_vectors.c` and `udev/99-opensfp.rules`.** The udev rule covers `1209:0001` and `1209:0002` with `MODE="0660", TAG+="uaccess"`.
- [ ] **Step 4: Run them.** `cargo test` → expected PASS, with the three layout tests actually executed (not skipped) on this machine.
- [ ] **Step 5: Commit.** `git commit -m "feat(ctl): rev2 mgmt protocol codec, C-layout vectors, nusb device selection"`

### Task 3: `opensfp-ctl` mock device + status / sfp / fpga / reg commands

**Files:**
- Create:
  - `software/opensfp-ctl/src/mock.rs`
  - `software/opensfp-ctl/src/csr_generated.rs` (generated)
  - `software/opensfp-ctl/tools/gen_csr_rs.py`
  - `software/opensfp-ctl/tests/cli.rs`
- Modify: `software/opensfp-ctl/src/main.rs` (new command set), `src/sfp.rs` (keep the parser; delete `sample_10g_sr_pages` or move it to `mock.rs`)

**Interfaces:**
- Consumes: Task 2 `Link`, `encode`/`Deframer`, struct parsers; `fpga/rev2/generated/csr.csv` (LiteX format `csr_register,<name>,<addr>,<size>,<mode>`).
- Produces:
  - `pub struct MockMgmt: Link`, an in-memory firmware emulation. It has an FPGA state (the 8 `FPGA_STATES`), a 16 MiB NOR array with erase-to-0xFF semantics, SFP A0/A2 pages, a CSR map, and `pub fail_after_writes: Option<usize>` for fault injection.
  - CLI commands, each also available with `--json`:
    - `opensfp-ctl status`
    - `opensfp-ctl sfp [info|ddm|tx on|tx off]`
    - `opensfp-ctl fpga [status|reconfig|power on|power off]`
    - `opensfp-ctl stats` (reads `usb_*` / `eth_*` CSRs)
    - `opensfp-ctl reg read <name|addr> [n]` and `reg write <name|addr> <val>`
  - Global flags: `--serial`, `--mock`.
  - `gen_csr_rs.py <csr.csv>` writes `pub const CSR_<NAME>: u32 = <addr>;` for every `csr_register` row, plus `pub const CSR_MAP_SHA256: &str` (hash of the input csv).

- [ ] **Step 1: Write the failing tests.** These are in `tests/cli.rs` against `MockMgmt`.
  - `status_reports_ids_and_states`: the output contains `ctrl_id 0x0F5F0002`, `fpga running`, `sfp ready`, `proto 1`.
  - `status_fpga_unconfigured_is_fast`: the mock is in state `unconfigured`, and register reads return `Status::NoDevice` after a 2 s simulated delay. `status` must finish in < 1 s wall time, print `fpga unconfigured`, and skip CSR reads.
  - `info_proto_mismatch_refuses`: the mock reports `proto_version = 2`. Every command returns an error whose text equals the Review Focus #4 message, and the mock's `requests_seen` stays 1 (INFO only).
  - `sfp_power_denied_is_explained`: SFP status flag `MGMT_SFP_F_POWER_DENIED` is set and `power_class_mw = 2000`. The output contains `refused: module needs 2.0 W, board budget 1.5 W`.
  - `ddm_values_match_sff8472_reference`: the A2h page is built from SFF-8472 rev 12.4 §9 example raw values. Expect 42.5 °C, 3.31 V, TX −3.00 dBm, RX −6.00 dBm, each within 0.01.
  - `csr_generated_in_sync`: `CSR_MAP_SHA256` equals the sha256 of `fpga/rev2/generated/csr.csv` if that file exists. If it doesn't exist yet, the test is marked `#[ignore]` with the reason printed by `make check-csr`.
- [ ] **Step 2: Run them.** `cargo test` → FAIL.
- [ ] **Step 3: Implement `mock.rs`, the command set in `main.rs` and `gen_csr_rs.py`.** Until Plan 01 publishes `csr.csv`, generate `csr_generated.rs` from a stub `tests/fixtures/csr_stub.csv` that contains exactly the C4 names. Every register read in `status` goes through a per-call timeout of 250 ms.
- [ ] **Step 4: Run them.** `cargo test` → PASS. Also run `cargo run -- --mock status --json | python3 -m json.tool` → valid JSON.
- [ ] **Step 5: Commit.** `git commit -m "feat(ctl): status/sfp/fpga/stats/reg commands with firmware-faithful mock"`

### Task 4: `opensfp-ctl` flash update (C5)

**Files:**
- Create: `software/opensfp-ctl/src/update.rs`, `software/opensfp-ctl/src/gowin_fs.rs`
- Test: `software/opensfp-ctl/tests/update.rs`

**Interfaces:**
- Consumes: Task 2/3 `Link`, `MockMgmt`; Plan 01's decision on multiboot. The constant `UPDATE_BASE: u32` is `0x800000` if confirmed, else `0x000000` and `--golden` becomes the only mode.
- Produces:
  - `pub fn fs_to_bin(text: &str) -> Result<Vec<u8>, FsError>`: same semantics as `opensfp_mgmt.py:fs_to_bin`. ASCII bit lines, MSB first; `/` comment lines skipped; stop at the first empty line.
  - `pub struct ImageHeader { magic: [u8;4] /* "OSFP" */, version: u32, length: u32, crc32: u32 }`, written at `0xFFF000`.
  - `pub fn update(link: &mut dyn Link, image: &[u8], golden: bool, progress: &mut dyn FnMut(u32,u32)) -> Result<(), UpdateError>`. Its order is fixed:
    1. ACQUIRE;
    2. erase the header sector;
    3. erase, write and CRC-verify the image region;
    4. write the header last;
    5. CRC-verify the header;
    6. RELEASE(reconfigure=1).
  - CLI: `opensfp-ctl flash write <file.fs|file.bin> [--golden]` and `opensfp-ctl flash verify`.

- [ ] **Step 1: Write the failing tests.**
  - `fs_to_bin_matches_python_tool`: a 3-line `.fs` fixture with a comment line gives the same bytes as `python3 firmware/rp2040/host/opensfp_mgmt.py` would. Fixture and expected bytes are committed under `tests/fixtures/`, and the expected bytes are produced once by running the Python function.
  - `update_writes_image_then_header`: the mock records the write order, and the last write lands at `0xFFF000`.
  - `flash_update_interrupted_leaves_header_invalid`: `fail_after_writes = Some(3)`. `update` returns `Err`; the next `status` prints `update image: invalid (interrupted)`; the golden region bytes are unchanged.
  - `golden_region_protected_without_flag`: when `UPDATE_BASE != 0`, a non-golden update never issues ERASE/WRITE below `UPDATE_BASE`. The mock asserts this.
  - `crc_mismatch_detected`: the mock flips one byte after a write, so `update` returns `Err(UpdateError::Verify { addr })`.
- [ ] **Step 2: Run them.** `cargo test --test update` → FAIL.
- [ ] **Step 3: Implement `update.rs` and `gowin_fs.rs`.**
- [ ] **Step 4: Run them.** `cargo test` → PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(ctl): crash-safe flash update with header-last ordering (C5)"`

### Task 5: Simulation feasibility spike — kernel path and attach layer

This decides the harness architecture. It produces a short decision doc plus a smoke script; it is not product code.

**Files:**
- Create: `sim/README.md` (the decision record), `sim/spike/vhci_smoke.py`, `sim/spike/attach_layer_probe.py`

**Interfaces:**
- Produces:
  - The decision `ATTACH_LAYER ∈ {"link", "protocol", "endpoint"}`, recorded in `sim/README.md` with measured numbers.
  - `KERNEL_PATH ∈ {"vhci", "model"}`.
  - The privilege requirement (root, `modprobe vhci-hcd`, `CAP_NET_ADMIN` for netns/TAP).

- [ ] **Step 1: Kernel path.**
  - `sudo modprobe vhci-hcd && ls /sys/devices/platform/vhci_hcd.0/` must show `attach`, `detach`, `status`. The `status` file must list `ss` ports (SuperSpeed hub).
  - `vhci_smoke.py` exports a trivial software device (one config, vendor class, one bulk pair) through a minimal USB/IP responder. It attaches by writing `"<port> <sockfd> <devid> 5"` to `attach` on an `ss` port, where 5 is `USB_SPEED_SUPER`.
  - Then `lsusb -d 1209:0001 -v` must show `bcdUSB 3.20`, and `dmesg` must show `new SuperSpeed USB device`.
  - Expected: pass on this VM. If it fails, record `KERNEL_PATH=model` and the exact error.
- [ ] **Step 2: Attach-layer probe.** For each candidate below, build the smallest Verilator/cocotb top that includes `USB3DeviceCore` + `USB3CDCNCMFunction`, then time one GET_DESCRIPTOR(config, 0xFF bytes) round trip in wall-clock:
  - **link**: the device `USB3PHY` link-layer packet interface, with the host side as a Python port of `third_party/usb3_pipe/test/model/host.py:PyHost`;
  - **protocol**: inject Transaction/Data Packets directly into the device core's protocol layer;
  - **endpoint**: drive control/bulk endpoint streams.
  - Also check whether `third_party/usb3_pipe/usb3_core/host_model` can take requests at runtime; today it is scripted.
- [ ] **Step 3: Decide and record in `sim/README.md`.**
  - Rule: choose the lowest layer whose control round trip is ≤ 2 s and whose 1500-byte bulk OUT+IN is ≤ 5 s.
  - It must at least include the device core's control handling and the NCM function; that is the "endpoint" minimum.
  - Expected outcome: "link" if the PyHost port meets the budget, else "endpoint".
- [ ] **Step 4: Commit.** `git commit -m "sim: feasibility spike — vhci SuperSpeed attach + attach-layer decision"`

### Task 6: USB/IP server (Python)

**Files:**
- Create: `sim/usbip/server.py`, `sim/usbip/attach.py`, `sim/usbip/backend.py`
- Test: `sim/tests/test_usbip_protocol.py`

**Interfaces:**
- Produces:
  - In `backend.py`: `class UsbDeviceBackend(Protocol)`, with:
    - `descriptor_summary() -> DeviceSummary` (VID, PID, bcdDevice, class, configuration count, interface list, speed);
    - `async submit(ep: int, direction: int, setup: bytes, buffer: bytes, length: int) -> tuple[int, bytes]` (status, data);
    - `async unlink(seqnum: int) -> int`.
  - In `server.py`: `class UsbipServer`, with `__init__(backend, busid="1-1")` and `async serve(host="127.0.0.1", port=3240)`. It implements, big-endian per the Linux `Documentation/usb/usbip_protocol.rst`:
    - `OP_REQ_DEVLIST` (0x8005) and `OP_REQ_IMPORT` (0x8003), version 0x0111;
    - `USBIP_CMD_SUBMIT`/`RET_SUBMIT` (1/3) and `CMD_UNLINK`/`RET_UNLINK` (2/4).
  - In `attach.py`: `def attach_local(port: int = 3240, busid: str = "1-1") -> int`. It connects, performs OP_REQ_IMPORT, finds a free `ss` port in `vhci_hcd.0/status`, writes `attach`, and returns the vhci port. Also `def detach(vhci_port: int) -> None`.

- [ ] **Step 1: Write the failing tests.**
  - `test_devlist_reply_layout`: the byte layout of an OP_REP_DEVLIST for one device with one interface equals the field table in `usbip_protocol.rst`, checked by offsets: path 256 bytes, busid 32, then busnum/devnum/speed u32 …
  - `test_import_then_submit_control_in`: a fake backend returns 18 descriptor bytes. A client sends CMD_SUBMIT with a GET_DESCRIPTOR(DEVICE) setup, and RET_SUBMIT echoes the seqnum, sets `actual_length = 18`, and `status = 0`.
  - `test_unlink_pending_urb`: a backend `submit` that never completes, plus a CMD_UNLINK, gives RET_UNLINK `status = -ECONNRESET` (-104).
  - `test_iso_rejected`: a submit carrying `number_of_packets > 0` gets `status = -EINVAL` back.
- [ ] **Step 2: Run them.** `.venv/bin/pytest sim/tests/test_usbip_protocol.py -v` → FAIL.
- [ ] **Step 3: Implement** with asyncio, one task per connection, and a dict `seqnum → asyncio.Task` for unlink.
- [ ] **Step 4: Run them.** PASS. Then re-run `sim/spike/vhci_smoke.py` using `UsbipServer`, expecting the same `lsusb` result as Task 5.
- [ ] **Step 5: Commit.** `git commit -m "sim: USB/IP server + vhci attach helper with protocol-layout tests"`

### Task 7: Gateware-in-the-loop harness — real `cdc_ncm`, ping, iperf

**Files:**
- Create:
  - `sim/ncm_dut/build_dut.py`: generates the Verilog top for `ATTACH_LAYER` from Plan 01's datapath, SerDes removed, with the MAC PHY side exposed as a 64-bit XGMII-like stream.
  - `sim/ncm_dut/dut_backend.py`: `class GatewareBackend(UsbDeviceBackend)`, the cocotb coroutines.
  - `sim/ncm_dut/tap_peer.py`: `class TapPeer`, MAC stream ↔ `/dev/net/tun` in netns `osfp-peer`.
  - `sim/run_ncm_sim.sh`
  - `sim/Makefile`
- Test: `sim/tests/test_ncm_kernel.py` (pytest marker `kernel`, needs root)

**Interfaces:**
- Consumes: Task 5 decisions, Task 6 `UsbipServer`/`attach_local`, and Plan 01's datapath module plus its NCM/MAC parameters. The sim uses the same Python configuration as the Gowin build, so there's no second copy.
- Produces:
  - `make -C sim test`, which is the non-root subset: protocol tests plus a cocotb enumeration test with a Python control-request sequence.
  - `make -C sim kernel-test`, which needs root.

- [ ] **Step 1: Write the failing tests** (in `test_ncm_kernel.py`).
  - `test_enumerates_as_cdc_ncm`: after `attach_local()`, within 120 s, `/sys/bus/usb/devices/*/idProduct == 0001` exists and its interface driver symlink resolves to `cdc_ncm`. `ip -br link` shows a new interface whose MAC matches the gateware's descriptor iMACAddress string.
  - `test_ping_across_sfp_peer`:
    - The host-side interface gets `10.77.0.1/24`; the TAP in netns `osfp-peer` gets `10.77.0.2/24`.
    - `ping -c 5 -W 5 10.77.0.2` reports 0% loss.
    - The TAP side captures ICMP frames with a valid FCS, which means the gateware CRC ran.
  - `test_iperf_smoke`: `iperf3 -c 10.77.0.2 -t 10 -l 1400`, with the server in `osfp-peer`, completes with > 0 bytes and 0 retransmit-induced stalls > 5 s. Throughput is recorded in `sim/RESULTS.md`, not asserted. Simulation speed isn't product speed.
  - `test_ntb_sizes_respected`: kernel-negotiated `dwNtbInMaxSize`/`dwNtbOutMaxSize` (read via `ethtool -g` or debugfs) equal the gateware's NTB parameters reported by GET_NTB_PARAMETERS.
- [ ] **Step 2: Run them.** `sudo make -C sim kernel-test` → FAIL (no harness).
- [ ] **Step 3: Implement `build_dut.py`, `dut_backend.py`, `tap_peer.py` and `run_ncm_sim.sh`.**
  - The script sets up the netns and TAP, starts cocotb+Verilator with `UsbipServer` inside the cocotb process, calls `attach_local`, and tears everything down on exit, including `detach` and `ip netns del`.
- [ ] **Step 4: Run them.** `sudo make -C sim kernel-test` → PASS.
- [ ] **Step 5: Fallback, executed only if Task 5 recorded `KERNEL_PATH=model`.**
  - Create `sim/ncm_host_model.py`, a Python port of the NTB16 TX/RX paths of Linux `drivers/net/usb/cdc_ncm.c` (v6.1): `cdc_ncm_fill_tx_frame` and `cdc_ncm_rx_fixup` logic, NDP16 signatures `NCMH`/`NCM0`, and alignment from GET_NTB_PARAMETERS.
  - Run the same three scenarios against it.
  - Record in `sim/README.md` that kernel validation is pending hardware.
- [ ] **Step 6: Commit.** `git commit -m "sim: gateware NCM device enumerated by real Linux cdc_ncm over USB/IP; ping/iperf via TAP peer"`

### Task 8: `opensfp-ctl` against the simulated board

**Files:**
- Create: `sim/mgmt_bridge.py`, which connects the RP2040's `MockMgmt`-equivalent firmware logic to the simulated FPGA's CSR bus over the simulated UARTBone.
- Test: `sim/tests/test_ctl_sim.py`

**Interfaces:**
- Consumes:
  - From Task 3: the CLI `--link tcp:127.0.0.1:3250` transport. Add `struct TcpLink: Link`, which carries the same frames over TCP for sims.
  - From Task 7: the harness.
  - From Plan 03: the host-built firmware objects, if Plan 03 exposes a host build of `mgmt_if.c`. If not, `MockMgmt` semantics are used.
- Produces: `opensfp-ctl --link tcp:… stats` showing live counters from the gateware sim.

- [ ] **Step 1: Write the failing test.** `test_stats_count_ping_frames`: after `ping -c 5`, `opensfp-ctl --link tcp:127.0.0.1:3250 stats --json` shows `eth_counters.tx_frames ≥ 5` and `usb_counters.rx_frames ≥ 5`.
- [ ] **Step 2: Run it.** `sudo make -C sim kernel-test` → FAIL.
- [ ] **Step 3: Implement `TcpLink` and `mgmt_bridge.py`.** Register reads go through the real UARTBone gateware in the sim if Plan 01 includes it in the datapath top; otherwise they go through a Wishbone shim, and the docs record which.
- [ ] **Step 4: Run it.** PASS.
- [ ] **Step 5: Commit.** `git commit -m "sim: opensfp-ctl reads live gateware counters in simulation"`

### Task 9: Top-level `make all` / `make test`

**Files:**
- Rewrite: `Makefile`
- Create: `tools/ci.sh`, `THIRD_PARTY.md`

**Interfaces:**
- Consumes: the targets in the cross-plan table above.
- Produces:
  - `make test`, non-root, no hardware: lib check + ERC + DRC, gateware sims, RP2040 host tests, `cargo test`, `make -C sim test`, `tools/check_no_rev1.sh`, CSR sync check.
  - `make all`: test, then bitstream, `make -C firmware/rp2040 firmware` (UF2), fab outputs and the CLI release build.
  - `make kernel-test`: root only.
  - `make check-csr` and `make bootstrap`, which runs the four `tools/bootstrap-*.sh` scripts.
  - The Gowin bitstream target prints `SKIP (no Gowin licence on this host)` and exits 0 only under `make test`; `make all` fails hard without the licence.

- [ ] **Step 1: Write the failing check.** `tools/ci.sh` runs `make test` and asserts that the log contains one `PASS` line per subsystem tag: `[hw]`, `[fpga]`, `[rp2040]`, `[ctl]`, `[sim]`, `[rev1]`, `[csr]`.
- [ ] **Step 2: Run it.** `bash tools/ci.sh` → FAIL.
- [ ] **Step 3: Rewrite the `Makefile`.** Each sub-target echoes `[tag] PASS` only on success, and `set -o pipefail` is used throughout. Adapt target names to what Plans 01–03 actually provide, as noted above. Write `THIRD_PARTY.md` from `tools/gateware-pins.txt` and `tools/rp2040-pins.txt`: repo, sha and licence for each, plus nusb and its licence.
- [ ] **Step 4: Run it.** `bash tools/ci.sh` → PASS, recording total wall time in the commit message.
- [ ] **Step 5: Commit.** `git commit -m "build: top-level make test/all across hw, fpga, rp2040, ctl, sim"`

### Task 10: Rev A bring-up procedure (Mellanox ConnectX link partner)

**Files:**
- Create:
  - `docs/BRINGUP.md`
  - `tools/bringup/capture.sh`, which collects `lsusb -t`, `dmesg`, `ethtool`, `ethtool -S`, `ethtool -m` (on the Mellanox side) and `opensfp-ctl status --json` into a timestamped dir.
  - `tools/bringup/iperf_matrix.sh`, which runs both directions, `-P 1/4`, MTU 1500/9000, and records JSON.
- Test: `tools/bringup/test_scripts.sh`, a dry run with `--mock` and fake command shims on `PATH` that checks output files are produced.

**Interfaces:**
- Consumes:
  - From Plan 02: the test-point list, rail isolation links and the lane-3 loopback pads, all from the schematic.
  - From Plan 03: the UF2 and the DirtyJTAG usage `openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0x0002`.
  - From Plan 01: the bitstream and a PRBS lane-3 test bitstream.

- [ ] **Step 1: Write `test_scripts.sh` and run it.** Expected: FAIL (scripts absent).
- [ ] **Step 2: Write `docs/BRINGUP.md`.** It's ordered; each step has a pass criterion and the capture command.
  1. Visual and X-ray report check.
  2. Rails, using a current-limited 5 V supply at 0.3 A then 0.6 A, one isolation link closed at a time, with the measured voltage against nominal ±3%.
  3. RP2040 enumerates as `1209:0002`.
  4. JTAG IDCODE `0x0001681b` via openFPGALoader.
  5. SRAM load of the PRBS bitstream; lane-3 loopback has 0 errors over 10¹² bits.
  6. Flash program; `ctrl_id` reads `0x0F5F0002`.
  7. SFP: DAC or SR optic to the owner's ConnectX. On the Mellanox side, note `mlx4_en` (CX-3) vs `mlx5_core` (CX-4+): `ethtool <if>` shows 10000baseSR/CR Full and link detected, and `ethtool -m` DDM agrees with `opensfp-ctl sfp ddm` within ±1 dB and ±3 °C.
  8. USB Gen 1: `lsusb -t` shows `5000M`, `cdc_ncm` binds, in both plug orientations, with `usb_status.lane` toggling 0/1.
  9. Traffic: `iperf3`. Pass is ≥ 3.0 Gbps in at least one direction (spec ~3.2 Gbps); record both directions.
  10. Windows 11 and macOS enumeration check, recorded and not blocking.
  11. 1000BASE-X with a 1G SX optic.
  12. Power: VBUS current at idle and full traffic against the 4.5 W budget.
- [ ] **Step 3: Write the two scripts.** Run `test_scripts.sh` → PASS.
- [ ] **Step 4: Commit.** `git commit -m "docs: rev A bring-up procedure + capture/iperf scripts"`

### Task 11: Docs rewrite with honest, generated numbers

**Files:**
- Rewrite: `README.md`
- Create:
  - `docs/ARCHITECTURE.md`, derived from the spec: blocks, clocking, power, lanes, gates and their status.
  - `docs/PRICING.md`, generated.
  - `tools/jlc_stock.py`, a live JLC parts lookup. It ports `/tmp/jlc-research/scripts/live.py` logic into the repo, MIT, with the endpoint `https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList`.
- Test: `tools/test_jlc_stock.py`, offline with recorded JSON fixtures.

**Interfaces:**
- Consumes: `hardware/rev2/fab/bom_jlc.csv` (Plan 02).
- Produces:
  - `tools/jlc_stock.py <bom_jlc.csv> --qty 5,10,20 --md docs/PRICING.md --json build/stock.json`. It writes per-line stock, basic/extended, unit price at each qty, and totals. It also adds JLC setup/stencil/extended-fee/X-ray lines, with the rates as constants and their source URL and date in comments. It exits 1 if any line has stock < qty × 1.2 or no LCSC number.

- [ ] **Step 1: Write the failing tests.**
  - `test_price_break_selection`: fixture price tiers, and qty 10 picks the right tier.
  - `test_low_stock_fails`: one line with stock 8 at qty 10 makes `main()` return 1 and name the line.
  - `test_fee_lines_present`: the PRICING markdown contains `Extended part loading` and `X-ray`.
- [ ] **Step 2: Run them.** `.venv/bin/pytest tools/test_jlc_stock.py` → FAIL.
- [ ] **Step 3: Implement `jlc_stock.py`.** Then write `README.md` and `ARCHITECTURE.md`:
  - The throughput table must read: rev A Gen 1 ~3.2 Gbps real, SFP+ link at 10G.
  - Include the GW5AT-15 resource numbers from gate 2.
  - Mark Gen 2 as "scale-up board".
  - No claim without a source.
- [ ] **Step 4: Run them.** `pytest` → PASS. Then run `tools/jlc_stock.py` live once with the network and commit the generated `docs/PRICING.md` with its date.
- [ ] **Step 5: Commit.** `git commit -m "docs: rev2 README/ARCHITECTURE; live-generated PRICING with JLC fees"`

### Task 12: JLC order pack

**Files:**
- Create: `tools/make_order_pack.py`, `release/.gitignore` (ignore all but `MANIFEST.md`)
- Test: `tools/test_make_order_pack.py`

**Interfaces:**
- Consumes: `hardware/rev2/fab/*`, `fpga/rev2/build/opensfp_rev2.fs`, `firmware/rp2040/build/opensfp_mgmt.uf2`, `build/stock.json`.
- Produces: `release/rev-a/` containing the gerbers zip, `bom_jlc.csv`, `cpl_jlc.csv`, the `.fs`, the `.uf2`, `opensfp-ctl` Linux x86_64 binary, `stock.json`, `MANIFEST.md` (sha256 of each file, git commit, tool versions: KiCad, Gowin, pico-sdk, rustc), and `ORDER_SETTINGS.md`. The order settings must match Plan 02's stackup and its JLC capability check: 6 layers, impedance stackup name, via-in-pad, surface finish, qty 5, assembly side, X-ray.

- [ ] **Step 1: Write the failing tests.**
  - `test_manifest_hashes_match_files`.
  - `test_refuses_dirty_tree`: uncommitted changes in `hardware/rev2` → exit 1.
  - `test_refuses_failed_stock`: `stock.json` with a failing line → exit 1.
  - `test_cpl_refdes_match_bom`: every CPL designator is in the BOM and vice versa, excluding DNP parts that are marked.
- [ ] **Step 2: Run them.** FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** PASS. Then run `make all && python3 tools/make_order_pack.py` → `release/rev-a/MANIFEST.md`.
- [ ] **Step 5: Commit** the tool, tests and `MANIFEST.md` only: `git commit -m "release: rev A order pack generator"`

### Task 13: Pre-order audit by a fresh reviewer

**Files:**
- Create:
  - `docs/PRE_ORDER_AUDIT.md`, the checklist: one line per item, each with a "how verified" column.
  - `docs/audits/<date>-rev-a.md`, the reviewer's findings.

**Interfaces:**
- Consumes: everything in `release/rev-a/`, the KiCad project and the vendor docs under `vendor/gowin/`.

- [ ] **Step 1: Write the checklist** in `docs/PRE_ORDER_AUDIT.md`. Each item names its independent reference.
  1. Every GW5AT-15 net-to-ball assignment in `pinmap.csv` cross-checked against `vendor/gowin/UG1224E.pdf` by a separate script written by the reviewer, not `gen_gw5at15.py`.
  2. Bank VCCIO voltages against the IO standards used. Config banks are 3.3 V with CFGBVS high, per the RP2040 PCB requirements.
  3. MODE[1:0]=11, PUDC_B, SSPI_CS_N and the JTAG TCK pull-down per UG984.
  4. Every regulator's feedback divider computed from its datasheet Vref, giving the target rail ±2%.
  5. Decoupling per Gowin's hardware design guide, compared with the GW5ART-15 dev-kit schematic.
  6. Power sequencing matches C3 and UG984 §2.3.
  7. USB-C pinout for both rows, against the Molex 105450 drawing and the Type-C spec. SS pairs map lane0 = CC1 orientation and lane1 = CC2. TX AC caps of 220 nF sit on the device side.
  8. SFP+ 20-pin assignment against the SFF-8431 host connector table. TD AC coupling is on the host side. VccT/VccR filters follow SFF-8431. Pull-ups go on MOD_ABS, TX_FAULT, RX_LOS, SDA and SCL.
  9. REFCLK0/1 frequencies and LVDS termination; oscillator enable pin polarity works either way, as the lib README noted it as unverified.
  10. CPL rotations and polarity for diodes, LEDs, ICs and the BGA pin-1, checked against JLC's preview after a mock upload of the order files, if possible without ordering. If not possible, a rendered overlay.
  11. Impedance: trace widths match JLC's calculator for the chosen stackup (90 Ω USB, 100 Ω SFP/REFCLK).
  12. DRC with JLC's 6-layer rules has zero violations and zero unconnected items; ERC is also zero.
  13. Live stock ≥ qty × 1.2 for every line, with no consigned parts.
  14. Gowin build of the shipped `.fs` meets timing; utilisation ≤ 13,500 LUT and ≤ 35 BSRAM.
  15. Every RP2040 GPIO in `board_pins_generated.h` matches the schematic.
  16. Licences present (`LICENSE`, CERN-OHL-S text in `hardware/`, `THIRD_PARTY.md`); no Gowin licence or vendor PDFs in git.
  17. Owner-gated items still open: PIDs, order.
- [ ] **Step 2: Dispatch a fresh reviewer agent.** Its brief is only "audit `release/rev-a` against `docs/PRE_ORDER_AUDIT.md`; write findings with severity blocking/major/minor to `docs/audits/<date>-rev-a.md`". Give it no conclusions.
- [ ] **Step 3: Fix every blocking and major finding** in the owning plan's files. Then re-run `make all`, Task 12 and the audit until there are zero blocking/major findings.
- [ ] **Step 4: Commit.** `git commit -m "audit: rev A pre-order audit — 0 blocking"`

### Task 14: Owner-gated actions (prepare, then STOP)

**Files:**
- Create: `docs/OWNER_ACTIONS.md`

- [ ] **Step 1: Prepare the pid.codes request.**
  - Draft the two PID entries for `pid.codes` (`1209/0001` → a real PID request for the NCM device, and the management device) using the pid.codes repository's own template, saved as `docs/pidcodes/` drafts.
  - **OWNER-GATED: do not fork, push or open the PR.** Write in `docs/OWNER_ACTIONS.md` exactly what will be published (a public GitHub PR under the owner's account) and wait for the owner.
- [ ] **Step 2: Prepare the JLC order.** `docs/OWNER_ACTIONS.md` lists:
  - the upload files from `release/rev-a/`;
  - the settings from `ORDER_SETTINGS.md`;
  - the expected total from `docs/PRICING.md` at qty 5;
  - the stock-check date, to re-run within 24 h of ordering.
  - **OWNER-GATED: do not place the order or enter payment.**
- [ ] **Step 3: After the owner approves new PIDs, update them** in one commit: C6 in the index, the firmware descriptors, `opensfp-ctl` and the udev rule.
- [ ] **Step 4: Commit.** `git commit -m "docs: owner action list (PIDs, JLC order) — awaiting owner"`
