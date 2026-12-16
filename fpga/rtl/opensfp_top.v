// OpenSFP-USB — Lattice ECP5-5G (LFE5UM5G-25F-8BG381C) Top-Level RTL
// Connects:
//   - Infineon FX20 32-bit WideLink GPIF III Slave FIFO <-> Dual-Clock Async Packet FIFOs
//   - 64-bit @ 156.25 MHz 10GbE XGMII TX & RX MACs (full hardware CRC-32)
//   - 4-Lane XAUI PCS (4x 3.125 Gbps 8b/10b) <-> ECP5 DCUA0/DCUA1 SERDES -> TI TLK10232
//   - SPI Control/Status Register Slave <-> Clause 45 MDIO Master + SFF-8472 SFP+ I2C Master
//   - Hardware Status LEDs (USB20G, 10G_LINK, ACT/LOS)
// 100% Open-Source Verilog (Yosys + nextpnr-ecp5 + Project Trellis) — Zero Licensed IP.

`timescale 1ns/1ps

module opensfp_top #(
    parameter integer MDIO_CLK_DIV    = 32,
    parameter integer I2C_QUARTER_DIV = 390
) (
    input  wire        clk_156m25,      // 156.25 MHz shared 10GbE fabric & SERDES word clock
    input  wire        gpif_pclk,       // 160 MHz / 80 MHz WideLink GPIF III clock from FX20
    input  wire        sys_rst_n,       // Active-low reset from TPS3808G01 supervisor

    // FX20 32-bit WideLink GPIF III Bus
    input  wire [31:0] gpif_dq_in,
    output wire [31:0] gpif_dq_out,
    output wire        gpif_dq_oe,
    input  wire        gpif_slwr_n,
    input  wire        gpif_slrd_n,
    input  wire        gpif_sloe_n,
    output wire        gpif_flag_tx_rdy,
    output wire        gpif_flag_rx_rdy,

    // FX20 SPI Control Bus
    input  wire        spi_cs_n,
    input  wire        spi_sck,
    input  wire        spi_mosi,
    output wire        spi_miso,
    output wire        fpga_irq,

    // 4-Lane XAUI Parallel SERDES Interface (connects to ECP5 DCUA0/DCUA1 hard macro)
    output wire [63:0] serdes_tx_data,
    output wire [7:0]  serdes_tx_k,
    input  wire [63:0] serdes_rx_data,
    input  wire [7:0]  serdes_rx_k,
    input  wire [3:0]  serdes_rx_sync,

    // TI TLK10232 IEEE 802.3 Clause 45 MDIO
    output wire        mdio_mdc,
    output wire        mdio_out,
    output wire        mdio_oe,
    input  wire        mdio_in,

    // SFP+ SFF-8472 I2C & Sideband Control Pins
    output wire        sfp_scl_oe,
    output wire        sfp_sda_oe,
    input  wire        sfp_sda_in,
    output wire        sfp_tx_disable,
    output wire        sfp_rs0,
    output wire        sfp_rs1,
    input  wire        sfp_mod_abs,
    input  wire        sfp_rx_los,
    input  wire        sfp_tx_fault,

    // Front Bezel Status LEDs
    output wire        led_usb20g,
    output wire        led_10g_lnk,
    output wire        led_act_los
);
    // -----------------------------------------------------------------------
    // Internal Signals
    // -----------------------------------------------------------------------
    wire        mac_loopback;
    wire        xaui_aligned;
    wire [3:0]  lane_align_err;

    // GPIF <-> TX FIFO (gpif_pclk -> clk_156m25)
    wire [63:0] gpif_tx_tdata;
    wire [7:0]  gpif_tx_tkeep;
    wire        gpif_tx_tvalid, gpif_tx_tlast, gpif_tx_tready;

    wire        tx_fifo_full, tx_fifo_empty;
    wire [72:0] tx_fifo_rd_data;
    wire        mac_tx_tready;
    reg         tx_fifo_valid_q;

    // Store-and-forward frame counter (prevents 10GbE TX underrun when 32-bit GPIF fills slower than 10Gbps!)
    reg         tx_wr_pkt_tog;
    reg  [2:0]  tx_wr_pkt_sync;
    reg  [5:0]  tx_pkt_cnt;
    reg         tx_pkt_active;

    always @(posedge gpif_pclk or negedge sys_rst_n) begin
        if (!sys_rst_n)
            tx_wr_pkt_tog <= 1'b0;
        else if (gpif_tx_tvalid && gpif_tx_tlast && !tx_fifo_full)
            tx_wr_pkt_tog <= ~tx_wr_pkt_tog;
    end

    wire tx_pkt_enq = (tx_wr_pkt_sync[2] ^ tx_wr_pkt_sync[1]);
    wire tx_pkt_deq = tx_fifo_valid_q && mac_tx_tready && tx_fifo_rd_data[72];

    always @(posedge clk_156m25 or negedge sys_rst_n) begin
        if (!sys_rst_n) begin
            tx_wr_pkt_sync <= 3'b000;
            tx_pkt_cnt     <= 6'd0;
            tx_pkt_active  <= 1'b0;
        end else begin
            tx_wr_pkt_sync <= {tx_wr_pkt_sync[1:0], tx_wr_pkt_tog};
            case ({tx_pkt_enq, tx_pkt_deq})
                2'b10: tx_pkt_cnt <= tx_pkt_cnt + 6'd1;
                2'b01: tx_pkt_cnt <= tx_pkt_cnt - 6'd1;
                default: ;
            endcase
            if (!tx_pkt_active && (tx_pkt_cnt > 6'd0))
                tx_pkt_active <= 1'b1;
            else if (tx_pkt_deq && (tx_pkt_cnt <= 6'd1) && !tx_pkt_enq)
                tx_pkt_active <= 1'b0;
        end
    end

    wire tx_sf_allow = tx_pkt_active || (tx_pkt_cnt > 6'd0);

    // RX MAC -> RX FIFO (clk_156m25 -> gpif_pclk) -> GPIF
    wire [63:0] mac_rx_tdata;
    wire [7:0]  mac_rx_tkeep;
    wire        mac_rx_tvalid, mac_rx_tlast, mac_rx_tuser_err;

    wire        rx_fifo_full, rx_fifo_empty;
    wire [73:0] rx_fifo_rd_data;
    wire        gpif_rx_tready;
    reg         rx_fifo_valid_q;

    // XGMII
    wire [63:0] xgmii_txd, xgmii_pcs_rxd, xgmii_mac_rxd;
    wire [7:0]  xgmii_txc, xgmii_pcs_rxc, xgmii_mac_rxc;

    // MDIO & I2C Control Wires
    wire        mdio_start, mdio_is_write, mdio_busy, mdio_done;
    wire [4:0]  mdio_prtad, mdio_devad;
    wire [15:0] mdio_reg_addr, mdio_wdata, mdio_rdata;

    wire        i2c_start, i2c_is_write, i2c_busy, i2c_done, i2c_ack_err;
    wire [6:0]  i2c_dev_addr;
    wire [7:0]  i2c_reg_addr, i2c_wdata, i2c_rdata;

    // Statistics
    wire [31:0] stat_tx_frames, stat_tx_bytes;
    wire [31:0] stat_rx_frames, stat_rx_crc_err, stat_rx_bytes;

    // -----------------------------------------------------------------------
    // 1. FX20 32-Bit WideLink GPIF III Bridge
    // -----------------------------------------------------------------------
    assign gpif_tx_tready = !tx_fifo_full;

    // 1-word prefetch adapter on RX FIFO read side (gpif_pclk domain)
    wire rx_fifo_pop = !rx_fifo_empty && (!rx_fifo_valid_q || gpif_rx_tready);
    always @(posedge gpif_pclk or negedge sys_rst_n) begin
        if (!sys_rst_n)
            rx_fifo_valid_q <= 1'b0;
        else if (rx_fifo_pop)
            rx_fifo_valid_q <= 1'b1;
        else if (gpif_rx_tready)
            rx_fifo_valid_q <= 1'b0;
    end

    gpif3_bridge u_gpif3 (
        .gpif_clk         (gpif_pclk),
        .rst_n            (sys_rst_n),
        .gpif_dq_in       (gpif_dq_in),
        .gpif_dq_out      (gpif_dq_out),
        .gpif_dq_oe       (gpif_dq_oe),
        .gpif_slwr_n      (gpif_slwr_n),
        .gpif_slrd_n      (gpif_slrd_n),
        .gpif_sloe_n      (gpif_sloe_n),
        .gpif_flag_tx_rdy (gpif_flag_tx_rdy),
        .gpif_flag_rx_rdy (gpif_flag_rx_rdy),
        .m_tx_tdata       (gpif_tx_tdata),
        .m_tx_tkeep       (gpif_tx_tkeep),
        .m_tx_tvalid      (gpif_tx_tvalid),
        .m_tx_tlast       (gpif_tx_tlast),
        .m_tx_tready      (gpif_tx_tready),
        .s_rx_tdata       (rx_fifo_rd_data[63:0]),
        .s_rx_tkeep       (rx_fifo_rd_data[71:64]),
        .s_rx_tvalid      (rx_fifo_valid_q),
        .s_rx_tlast       (rx_fifo_rd_data[72]),
        .s_rx_tuser_err   (rx_fifo_rd_data[73]),
        .s_rx_tready      (gpif_rx_tready)
    );

    // -----------------------------------------------------------------------
    // 2. Dual-Clock Asynchronous Packet FIFOs (EBR BRAM)
    // -----------------------------------------------------------------------
    wire tx_fifo_pop = tx_sf_allow && !tx_fifo_empty && (!tx_fifo_valid_q || mac_tx_tready);
    async_fifo #(.DATA_W(73), .ADDR_W(9)) u_tx_fifo (
        .wr_clk   (gpif_pclk),
        .wr_rst_n (sys_rst_n),
        .wr_en    (gpif_tx_tvalid),
        .wr_data  ({gpif_tx_tlast, gpif_tx_tkeep, gpif_tx_tdata}),
        .wr_full  (tx_fifo_full),
        .wr_level (),
        .rd_clk   (clk_156m25),
        .rd_rst_n (sys_rst_n),
        .rd_en    (tx_fifo_pop),
        .rd_data  (tx_fifo_rd_data),
        .rd_empty (tx_fifo_empty)
    );

    always @(posedge clk_156m25 or negedge sys_rst_n) begin
        if (!sys_rst_n)
            tx_fifo_valid_q <= 1'b0;
        else if (tx_fifo_pop)
            tx_fifo_valid_q <= 1'b1;
        else if (mac_tx_tready)
            tx_fifo_valid_q <= 1'b0;
    end

    async_fifo #(.DATA_W(74), .ADDR_W(9)) u_rx_fifo (
        .wr_clk   (clk_156m25),
        .wr_rst_n (sys_rst_n),
        .wr_en    (mac_rx_tvalid && !rx_fifo_full),
        .wr_data  ({mac_rx_tuser_err, mac_rx_tlast, mac_rx_tkeep, mac_rx_tdata}),
        .wr_full  (rx_fifo_full),
        .wr_level (),
        .rd_clk   (gpif_pclk),
        .rd_rst_n (sys_rst_n),
        .rd_en    (rx_fifo_pop),
        .rd_data  (rx_fifo_rd_data),
        .rd_empty (rx_fifo_empty)
    );

    // -----------------------------------------------------------------------
    // 3. 10GbE XGMII TX & RX MACs (64-bit @ 156.25 MHz)
    // -----------------------------------------------------------------------
    xgmii_mac_tx u_mac_tx (
        .clk            (clk_156m25),
        .rst_n          (sys_rst_n),
        .s_axis_tdata   (tx_fifo_rd_data[63:0]),
        .s_axis_tkeep   (tx_fifo_rd_data[71:64]),
        .s_axis_tvalid  (tx_fifo_valid_q),
        .s_axis_tlast   (tx_fifo_rd_data[72]),
        .s_axis_tready  (mac_tx_tready),
        .xgmii_txd      (xgmii_txd),
        .xgmii_txc      (xgmii_txc),
        .stat_tx_frames (stat_tx_frames),
        .stat_tx_bytes  (stat_tx_bytes)
    );

    assign xgmii_mac_rxd = mac_loopback ? xgmii_txd : xgmii_pcs_rxd;
    assign xgmii_mac_rxc = mac_loopback ? xgmii_txc : xgmii_pcs_rxc;

    xgmii_mac_rx u_mac_rx (
        .clk              (clk_156m25),
        .rst_n            (sys_rst_n),
        .xgmii_rxd        (xgmii_mac_rxd),
        .xgmii_rxc        (xgmii_mac_rxc),
        .m_axis_tdata     (mac_rx_tdata),
        .m_axis_tkeep     (mac_rx_tkeep),
        .m_axis_tvalid    (mac_rx_tvalid),
        .m_axis_tlast     (mac_rx_tlast),
        .m_axis_tuser_err (mac_rx_tuser_err),
        .stat_rx_frames   (stat_rx_frames),
        .stat_rx_crc_err  (stat_rx_crc_err),
        .stat_rx_bytes    (stat_rx_bytes)
    );

    // -----------------------------------------------------------------------
    // 4. IEEE 802.3 Clause 48 4-Lane XAUI PCS
    // -----------------------------------------------------------------------
    xaui_pcs u_xaui_pcs (
        .clk            (clk_156m25),
        .rst_n          (sys_rst_n),
        .xgmii_txd      (xgmii_txd),
        .xgmii_txc      (xgmii_txc),
        .xgmii_rxd      (xgmii_pcs_rxd),
        .xgmii_rxc      (xgmii_pcs_rxc),
        .serdes_tx_data (serdes_tx_data),
        .serdes_tx_k    (serdes_tx_k),
        .serdes_rx_data (serdes_rx_data),
        .serdes_rx_k    (serdes_rx_k),
        .serdes_rx_sync (serdes_rx_sync),
        .xaui_aligned   (xaui_aligned),
        .lane_align_err (lane_align_err)
    );

    // -----------------------------------------------------------------------
    // 5. Management Plane: SPI Control Slave + Clause 45 MDIO + SFP+ I2C
    // -----------------------------------------------------------------------
    mdio_c45_master #(.CLK_DIV(MDIO_CLK_DIV)) u_mdio (
        .clk        (clk_156m25),
        .rst_n      (sys_rst_n),
        .start      (mdio_start),
        .is_write   (mdio_is_write),
        .prtad      (mdio_prtad),
        .devad      (mdio_devad),
        .reg_addr   (mdio_reg_addr),
        .write_data (mdio_wdata),
        .read_data  (mdio_rdata),
        .busy       (mdio_busy),
        .done       (mdio_done),
        .mdc        (mdio_mdc),
        .mdio_out   (mdio_out),
        .mdio_oe    (mdio_oe),
        .mdio_in    (mdio_in)
    );

    i2c_sfp_master #(.QUARTER_DIV(I2C_QUARTER_DIV)) u_i2c_sfp (
        .clk        (clk_156m25),
        .rst_n      (sys_rst_n),
        .start      (i2c_start),
        .is_write   (i2c_is_write),
        .dev_addr   (i2c_dev_addr),
        .reg_addr   (i2c_reg_addr),
        .write_data (i2c_wdata),
        .read_data  (i2c_rdata),
        .busy       (i2c_busy),
        .done       (i2c_done),
        .ack_err    (i2c_ack_err),
        .scl_oe     (sfp_scl_oe),
        .sda_oe     (sfp_sda_oe),
        .sda_in     (sfp_sda_in)
    );

    spi_ctrl_slave u_spi_ctrl (
        .clk            (clk_156m25),
        .rst_n          (sys_rst_n),
        .spi_cs_n       (spi_cs_n),
        .spi_sck        (spi_sck),
        .spi_mosi       (spi_mosi),
        .spi_miso       (spi_miso),
        .sfp_tx_disable (sfp_tx_disable),
        .mac_loopback   (mac_loopback),
        .sfp_rs0        (sfp_rs0),
        .sfp_rs1        (sfp_rs1),
        .xaui_aligned   (xaui_aligned),
        .sfp_mod_abs    (sfp_mod_abs),
        .sfp_rx_los     (sfp_rx_los),
        .sfp_tx_fault   (sfp_tx_fault),
        .mdio_start     (mdio_start),
        .mdio_is_write  (mdio_is_write),
        .mdio_prtad     (mdio_prtad),
        .mdio_devad     (mdio_devad),
        .mdio_reg_addr  (mdio_reg_addr),
        .mdio_wdata     (mdio_wdata),
        .mdio_rdata     (mdio_rdata),
        .mdio_busy      (mdio_busy),
        .i2c_start      (i2c_start),
        .i2c_is_write   (i2c_is_write),
        .i2c_dev_addr   (i2c_dev_addr),
        .i2c_reg_addr   (i2c_reg_addr),
        .i2c_wdata      (i2c_wdata),
        .i2c_rdata      (i2c_rdata),
        .i2c_busy       (i2c_busy),
        .i2c_ack_err    (i2c_ack_err),
        .stat_tx_frames (stat_tx_frames),
        .stat_tx_bytes  (stat_tx_bytes),
        .stat_rx_frames (stat_rx_frames),
        .stat_rx_crc_err(stat_rx_crc_err),
        .stat_rx_bytes  (stat_rx_bytes)
    );

    // Interrupt on SFP+ hot-plug / LOS / TX_FAULT change or RX packet arrival
    assign fpga_irq    = !rx_fifo_empty || sfp_rx_los || sfp_tx_fault;
    assign led_usb20g  = sys_rst_n;
    assign led_10g_lnk = xaui_aligned && !sfp_mod_abs && !sfp_rx_los;
    assign led_act_los = sfp_rx_los || mac_rx_tvalid || tx_fifo_valid_q;
endmodule
