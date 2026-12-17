# Vendor toolchain (rev2, Gowin GW5AT-LV15MG132)

All gateware is open (LiteX / LiteEth 10GBASE-R / usb3_pipe). Gowin EDA is used only for synthesis,
place and route, and the bitstream. Apicula/nextpnr do not support GW5AT-15 or GTR12. This file
covers vendor tooling only. The Python/LiteX stack is documented separately.

## TL;DR

```sh
sudo tools/bootstrap-gowin.sh          # idempotent: Gowin EDA 1.9.12.04 + openFPGALoader + licence wiring
. /etc/profile.d/gowin.sh              # PATH, GOWIN_HOME, QT_QPA_PLATFORM=offscreen (headless)
fpga/gowin_smoke/run.sh                # blinky: synth + P&R + bitstream on GW5AT-LV15MG132C1/I0
fpga/gowin_serdes/gen.sh --check       # regenerate the GTR12 quad CSR and diff it against the committed one
```

## What is installed

| Item | Version / pin | Path |
|---|---|---|
| Gowin EDA **Standard**, Linux x64 | **V1.9.12.04** (newest Linux release on 2026-12-16) | `/opt/gowin/1.9.12.04`, symlink `/opt/gowin/current` |
| openFPGALoader | git `552c8e200093d52a29b058d1438f805ea1080b50` (v1.2.0+96, 2026-12-14) | `/usr/local/bin/openFPGALoader`, source in `/usr/local/src/openFPGALoader` |
| Gowin licence (node-locked) | `MODE = NODELOCK`, `TYPE = STD`, `HOST_ID = BC2411C88B4E`, `EXP_DATE = 2027-12-16` | `/opt/gowin-license/gowin_E_BC2411C88B4E.lic` (outside the repo, never commit it) |

### Download source and checksums

- Gowin's own download buttons (gowinsemi.com/en and gowinsemi.com.cn) need a login.
  `cdn.gowinsemi.com.cn` now returns `403 origin auth`. The public direct mirror is
  **`https://eda.gowinsemi.cn/Gowin_V<ver>_linux.tar.gz`**. The AUR `gowin-eda` package also uses it.
  - It rate-limits per IP. After one full ~920 MB download, further GETs return 403 for a while.
  - If you hit the limit: wait and rerun, or put the archive into `/tmp/gowin-dl/Gowin_V<ver>/` by hand. The checksums still gate it.
- `Gowin_V1.9.12.04_linux.tar.gz` (966,430,263 bytes):
  - MD5 `afe74da86c9e2fd51c32f88ec4492bdf`, **published by Gowin** at https://www.gowinsemi.com.cn/software/1.
  - SHA-256 `62978d54f2845be94098d2d016930c18866c2755d82e5bbb04ec2d104582545f`, which matches AUR `gowin-eda` 1.9.12.04.
- **Standard and Education are separate tarballs.**
  - Education is only at **V1.9.11.03**: `https://eda.gowinsemi.cn/Gowin_V1.9.11.03_Education_Linux.tar.gz`, MD5 `d65912e3da9cdbebed92f0ccc5feb498` (Gowin-published, https://www.gowinsemi.com.cn/software/3).
  - That is older than the 1.9.12.04 minimum that LiteEth's GW5 10G PHY needs, so it is not usable for this project.
  - `bootstrap-gowin.sh --with-education` installs it to `/opt/gowin/1.9.11.03_Education`, for comparison only.
- Also published on the same page but not installed:
  - Programmer for Linux V1.9.12.04 (MD5 `405deb35cedd321104c76dad05e8573b`). We use openFPGALoader instead.
  - Gowin License Server for Linux V2.2 (MD5 `fc1030e2912a501b3b8f8c22f626b61f`). Only needed for floating licences.

## Gowin licence

### How it works (verified on this box)

- **Configuration file:** Gowin EDA finds its licence **only** through `<install>/IDE/bin/gwlicense.ini`:
  ```ini
  [license]
  lic="/opt/gowin-license/gowin_E_BC2411C88B4E.lic"   ; node-locked file
  ; lic="<host>:10559"                                 ; floating server
  ```
  - There is **no environment variable**: `LM_LICENSE_FILE` etc. are ignored, and the binaries reference only `gwlicense.ini`.
  - The shipped ini contains `lic="jinan3016:10559"`, a Gowin-internal server.
  - `tools/bootstrap-gowin.sh` keeps the original as `gwlicense.ini.dist`. It rewrites the ini to point at the newest `*.lic` in `/opt/gowin-license/` (override with `GOWIN_LIC_DIR`), preferring a file whose name contains this host's MAC.
  - Reinstalling or upgrading Gowin overwrites the ini, so **rerun the bootstrap afterwards**.
- **Licence types:**
  - **Node-locked** (`MODE = NODELOCK`): a signed text file bound to `HOST_ID`.
  - **Floating**: served by `license_server -s gowin.lic [-p 10559]` from the separate "Gowin License Server" package. It is bound to the server's MAC and allows 10 users by default.
  - Both are free. They are valid for 1 year and can be re-applied for after expiry. Since 1.9.8.01 the format is "license 2.0", and old licences are rejected.
- **What the licence binds to:** the MAC address entered on the form.
  - The form also offers "System UUID", "Disk Serial" and "Machine ID" as machine-code types. We use **MAC Address**.
  - This host's licence is `HOST_ID = BC2411C88B4E`, which is **eth0 `bc:24:11:c8:8b:4e`**. That MAC is assigned by Proxmox, so keep it pinned in the VM config.
  - If the MAC changes, gw_sh stops working until a new licence is issued.
- **Error messages** (all exit 1 before synthesis starts):
  - Shipped ini: `License verification failed  Connection timeout.`
  - Missing file: `License verification failed  File can not be opened.`
  - Wrong or edited file: `License verification failed  Invalid license file, check if this file has been modified.`
- **No public evaluation licence server exists.**
  - Only `jinan3016:10559`, which is internal and does not resolve, is referenced.
  - Evaluation means the free 1-year licence above.
  - Education needs no licence, but it is non-commercial only and its newest Linux build is 1.9.11.03.

### Owner steps: renewal, a new build host, or a changed MAC

The current licence expires on **2027-12-16**. The bootstrap warns 16 days before expiry, and so does Gowin.

1. On the build host, run `sudo tools/bootstrap-gowin.sh`. With no licence present it prints the MAC to use. Or read it directly:
   `cat /sys/class/net/eth0/address | tr -d : | tr a-f A-F`. This host gives `BC2411C88B4E`.
2. Open https://www.gowinsemi.com/en/support/license/ (EN) or https://www.gowinsemi.com.cn/software/1?section=license (CN). Fill in:
   - Company/organisation name and website, applicant name, phone, the e-mail that should receive the licence, and region/province. This is your own information; the agent did not fill it in.
   - **Machine code type: `MAC Address`**.
   - **Machine code: `BC2411C88B4E`**: 12 hex digits, no separators. Separate several MACs with spaces.
   - **License type: `Node-locked` (单机型)**. Choose Floating only if you will also run `license_server`.
   - Recommended distributor: none.
3. Approval takes ≤ 2 working days. You will receive `gowin_E_<MAC>.lic` by e-mail. Do not edit it: the signature covers the whole file.
4. `sudo install -D -m 644 gowin_E_<MAC>.lic /opt/gowin-license/` (outside the repo).
5. `sudo tools/bootstrap-gowin.sh`. It points `gwlicense.ini` at the file and checks `HOST_ID` against eth0.
6. `fpga/gowin_smoke/run.sh` should print `PASS`.

## Headless use

- `gw_sh` is a Qt application. Once the licence check passes, it aborts with
  `Could not load the Qt platform plugin "xcb"` if there is no display. Export `QT_QPA_PLATFORM=offscreen`.
  `/etc/profile.d/gowin.sh` does this when `DISPLAY` and `WAYLAND_DISPLAY` are both empty.
- Don't wrap `gw_sh` in `/usr/local/bin`. LiteX derives `<gowin>/lib` from
  `dirname(dirname(which gw_sh))`, so put `/opt/gowin/current/IDE/bin` on `PATH` instead.
- **Device string:** part `GW5AT-LV15MG132C1/I0`, device `GW5AT-15B`. Device version **B** is the 1.9.12+ name.
  - In gw_sh: `set_device -name GW5AT-15B GW5AT-LV15MG132C1/I0` (LiteX) or `create_project -pn GW5AT-LV15MG132C1/I0 -device_version B`.

## Smoke-test results (`fpga/gowin_smoke/`, 2026-12-16)

| Build | Part | Result |
|---|---|---|
| Standard 1.9.12.04, licensed | GW5AT-LV15MG132C1/I0 (B) | **PASS**: synth + P&R + bitstream. 26 LUT/ALU, 26 FF, ~10 s, `blinky.fs` 3.94 MB |
| Standard 1.9.12.04, licensed | GW5ART-LV15MG132PC1/I0 (B) | Device supported. Fails only on `CT2018: Please constrain all embedded pins of PSRAM` (GW5ART has in-package PSRAM). This is a design constraint issue, not a tool issue |
| Standard 1.9.12.04, **no licence** | any | `License verification failed  Connection timeout.` Nothing runs: no synth, no P&R, and no IP generator through gw_sh |
| Education 1.9.11.03 | GW5AT / GW5ART-15 | Not tested on this host: eda.gowinsemi.cn rate-limited (403) the second download. Gowin's 1.9.10.03 Education release note lists **GW5ART-15 (ver. A)** and GW5A-25, but **not GW5AT-15**. Education does not ship 1.9.12.04 either way |

## GTR12 SerDes configuration (fully scripted)

**Finding: no encrypted IP and no GUI are needed.** LiteX, LiteEth and usb3_pipe instantiate the
`GTR12_QUADB`/`GTR12_UPARA` primitives directly on the GW5AT-15. They load the quad's register
settings with **`set_csr <file>.csr`** in the gw_sh Tcl. That file is a list of `upar_write_driver(addr,data)` lines.
LiteX writes it from Python strings via `liteiclink gtr12_add_csr_config` or `liteeth/phy/serial/gw5_serdes.py`.

The CSR is produced from a TOML by Gowin's **headless converter**:
`/opt/gowin/current/IDE/bin/serdes_toml_to_csr.dist/serdes_toml_to_csr_15k.bin <abs>.toml -o <abs>.csr --comment`.
The `_60k` and `_138k` variants are for the other devices. The converter needs absolute paths and **no licence**.

### Rev2 quad (`fpga/gowin_serdes/`)

- **Lanes:**
  - **Q0 lanes 0–1:** USB 3.2 Gen1, 5 Gb/s, **QPLL0**, **REFCLK0 = 125 MHz**, 20-bit PMA, 1:2 gear (40-bit fabric): the usb3_pipe GW5AT-15 Gen1 lane, one lane per USB-C orientation.
  - **Q0 lane 2:** 10GBASE-R, 10.3125 Gb/s, **CPLL**, **REFCLK0 = 125 MHz**, 16-bit PMA, 1:4 gear (64-bit fabric). REFCLK1 is not connected on the rev A board; the TOML sets `ref_pad1_freq = "0M"`.
  - *Historical (first tool-gate experiment, superseded):* lanes 0–1 as USB 3.2 Gen2 10.0 Gb/s on the CPLL, lane 2 on a 156.25 MHz REFCLK1. Gen2 moved to the scale-up board.
  - **Lane 3:** off.
- **Files:**
  - `gen_quad_toml.py` builds the TOML from `base_gw5at15_q0.toml`, a usb3_pipe 1.9.12-schema GW5AT-15 TOML (BSD-2).
  - `gen.sh` runs the converter. Outputs: `rev2_quad.toml` and `rev2_quad.csr`, with 434 register writes (533 for the PRBS profile).
- **TOML keys found:** `refimux0_sel = 0`, `refimux1_sel = 0`, `cpll_ref_sel = 0` on lanes 0–1, and `cpll_ref_sel = 1` on lane 2.
  - The converter rejects refimux values 1 and 3 (`unsupport mux setting`).
  - In the gate-1 experiment above, the CPLL feedback field changed as expected: `0x28` (40) on lanes 0–1 and `0x21` (33) on lane 2. That is consistent with ×80 from 125 MHz and ×66 from 156.25 MHz. This is my reading of the register, not documented by Gowin.
- **Toolchain check:** `pnr_check.py` instantiates a LiteX GTR12 on lane 0 with this CSR and runs the licensed flow. It completes synth, P&R and bitstream on GW5AT-LV15MG132C1/I0 (~19 s). The resources used include `GTR12_QUADB 1/1` and `GTR12_UPARA 1/1`.
  - Gowin does **not validate** CSR contents in P&R. The lock, link and eye checks need hardware.
  - usb3_pipe needed CDR overrides on top of the generated values, and LiteEth needed a VCO-bias override.

### Gowin IP Core Generator: can it be scripted?

- **SerDes IP is present in the Linux build.** `IDE/ipcore/SERDES_IP` contains CUSTOMIZED, USB30PHY/USB31PHY/USB32PHY, PCIE, 10GSERETH and others. The 15k PCIe CSR presets are in `PCIE/csrDoc/15k_pcie_gen*_x*.csr`.
  - The PHY RTL is **encrypted** (`pragma protect`, GOWIN Encrypt 2.3). The design spec forbids encrypted IP, so we don't use it.
- **gw_sh IPFlow** (`create_ipc` / `generate_target`) does not script SerDes.
  - `create_ipc -name Serdes` returns OK but writes nothing and exposes no properties.
  - SUG1220 Table 3-1 lists only PLL, FIFO, RAM, MIPI, DDR3 and similar cores.
- **`GowinModGen -do <file>.mod`** runs headless. It was verified with a JESD204B `.mod` retargeted to GW5AT-15. It produces only the `Serdes_Top` wrapper Verilog.
  - The register TOML is written by the GUI plugin (`libCUSTOMIZED.so`). For a reproducible build, generate the TOML with our script and convert it with `serdes_toml_to_csr_15k.bin`, as above.

## openFPGALoader

- **GW5AT support:** `--list-fpga` includes `0x0001681b Gowin GW5AT GW5AT-15`, plus GW5A-25, GW5AT-60, GW5AT-138 and GW5AST-138.
  - It loads `.fs` to SRAM (`-m`), writes flash (`-f`), and writes external MSPI flash (`--external-flash`).
  - Not yet tested on hardware.
- **Cables:** Gowin support works over plain JTAG, so any JTAG cable works. The build enables:
  - FTDI (`ft2232`, `ft232`, `ft4232`, `tigard`, …), **`dirtyJtag` (1209:c0ca)**, **`cmsisdap` (v1 HID + v2 bulk)**, `ch347_jtag`, `gwu2x` (Gowin USB bridge), `jlink`, `usb-blaster`, `remote-bitbang`, `xvc-client` and `libgpiod`.
  - For the RP2040 on-board probe, **dirtyJtag** firmware (`-c dirtyJtag`) and a CMSIS-DAP firmware such as debugprobe (`-c cmsisdap`) both work.
  - The udev rules are installed as `/etc/udev/rules.d/99-openfpgaloader.rules`.
