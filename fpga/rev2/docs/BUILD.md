# Gateware build and reproducibility (plan Task 10)

Toolchain: Gowin EDA 1.9.12.04 (`/opt/gowin/current`, `QT_QPA_PLATFORM=offscreen`), pinned LiteX /
usb3_pipe / LiteEth stack (`tools/bootstrap-gateware.sh`).

| Target | Output |
|---|---|
| `make -C fpga/rev2 product` | `build/product/opensfp_rev2.fs`, `img_golden.bin`, `img_update.bin` (C5 images), `generated/csr.{csv,h}` |
| `make -C fpga/rev2 product-1g` | `build/product/opensfp_rev2_1g.fs`, `img_update_1g.bin` |
| `make -C fpga/rev2 bringup` | `build/bringup/{heartbeat,prbs,usbloop}.fs` (docs/BRINGUP_IMAGES.md) |
| `make -C fpga/rev2 sweep` | P&R sweep + robust margin (docs/TIMING.md) |
| `make -C fpga/rev2 repro` | two clean product builds in parallel, compared (`tools/repro_compare.py`) |
| `make -C fpga/rev2 check` | sim + cocotb + upstream suites + product + product-1g + sweep |

## Reproducibility (2026-12-16, commit b51f434, `make repro`)

Two clean product builds (separate output directories, run concurrently):

- Verilog (`ncm_bridge.v`): identical except LiteX's generation timestamp comment.
- `generated/csr.csv`, `csr.h`: written without the LiteX timestamp: identical.
- Gowin synthesis and P&R are deterministic: identical resource and timing reports (also seen
  across all sweep reruns of one netlist and option set).
- `opensfp_rev2.fs`: identical **except the `//Created Time:` header comment** (2 bytes differ).
  Without that line the SHA-256 is `20e1704f80a3d2dd…`. The configuration data is identical: the
  flash images built from it are bit-identical:
  `img_golden.bin` SHA-256 `3905340fd1c9d00d1122…`, `img_update.bin` `b5cd9cb1037571a6daf5…`.
- 1G: `img_update_1g.bin` `4295a62916086d190ca2…` (single build).

`tools/repro_compare.py` treats the `.fs` as reproducible when only the `//Created Time:` line
differs, and requires bit-identical flash images.

Note: the `.fs` header prints `//MultiBootSPIAddr: 0x0x000000` (Gowin prefixes `0x` to the option
string `0x000000`). The address is 0, so the result is the same; a non-zero
`multiboot_spi_flash_address` should be checked against Gowin's expected format first.
