# OpenSFP-USB — Lattice ECP5-5G Open-Source FPGA Build & Simulation Makefile
# Uses 100% open-source tools: Icarus Verilog (iverilog/vvp) + Yosys (synth_ecp5) + nextpnr-ecp5

RTL_SRCS = \
	rtl/crc32_eth.v \
	rtl/xgmii_mac_tx.v \
	rtl/xgmii_mac_rx.v \
	rtl/xaui_pcs.v \
	rtl/async_fifo.v \
	rtl/gpif3_bridge.v \
	rtl/mdio_c45_master.v \
	rtl/i2c_sfp_master.v \
	rtl/spi_ctrl_slave.v \
	rtl/opensfp_top.v

BUILD = build

.PHONY: all sim synth clean

all: sim synth

$(BUILD):
	mkdir -p $(BUILD)

sim: $(BUILD)
	@echo "=== [FPGA SIM 1/3] 10GbE XGMII MAC + 4-Lane XAUI PCS (Skewed) ==="
	iverilog -g2012 -Wall -o $(BUILD)/tb_mac_xaui.vvp rtl/crc32_eth.v rtl/xgmii_mac_tx.v rtl/xgmii_mac_rx.v rtl/xaui_pcs.v sim/tb_mac_xaui.v
	vvp $(BUILD)/tb_mac_xaui.vvp
	@echo "=== [FPGA SIM 2/3] SPI Control + Clause 45 MDIO (TLK10232) + SFP+ I2C ==="
	iverilog -g2012 -Wall -o $(BUILD)/tb_mgmt.vvp rtl/mdio_c45_master.v rtl/i2c_sfp_master.v rtl/spi_ctrl_slave.v sim/tb_mgmt.v
	vvp $(BUILD)/tb_mgmt.vvp
	@echo "=== [FPGA SIM 3/3] Full-Chip Dual-Clock System Loopback (160MHz GPIF <-> 156.25MHz XAUI) ==="
	iverilog -g2012 -Wall -o $(BUILD)/tb_system_loopback.vvp $(RTL_SRCS) sim/tb_system_loopback.v
	vvp $(BUILD)/tb_system_loopback.vvp

synth: $(BUILD)
	@echo "=== [FPGA SYNTH] Yosys Lattice ECP5-5G Synthesis (LFE5UM5G-25F) ==="
	yosys -q -l $(BUILD)/yosys_ecp5.log -p "read_verilog $(RTL_SRCS); synth_ecp5 -top opensfp_top -json $(BUILD)/opensfp_top.json; stat"
	@grep -A 25 "Printing statistics." $(BUILD)/yosys_ecp5.log | tail -n 26

clean:
	rm -rf $(BUILD)/*.vvp $(BUILD)/*.json $(BUILD)/*.log $(BUILD)/*.vcd
