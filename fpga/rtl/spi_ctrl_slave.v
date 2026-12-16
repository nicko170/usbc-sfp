// OpenSFP-USB — SPI Control & Status Register Slave (FX20 Cortex-M4F <-> ECP5)
// 40-bit SPI Mode 0 Frame: {1'bW/R, 7'bADDR, 32'bDATA}
// Register Map:
//   0x00 (RO): MAGIC_ID      = 32'h5346_5031 ("SFP1")
//   0x01 (RO): FW_VERSION    = 32'h0001_0000 (Rev 1.0.0)
//   0x02 (RW): CTRL          = [0]=sfp_tx_disable, [1]=mac_loopback, [2]=sfp_rs0, [3]=sfp_rs1
//   0x03 (RO): STATUS        = [0]=xaui_aligned, [1]=sfp_mod_abs, [2]=sfp_rx_los, [3]=sfp_tx_fault,
//                              [4]=mdio_busy, [5]=i2c_busy, [6]=i2c_ack_err
//   0x04 (RW): MDIO_ADDR     = [25:21]=prtad, [20:16]=devad, [15:0]=reg_addr
//   0x05 (RW): MDIO_CMD      = [31]=start_wr, [30]=start_rd, [15:0]=wdata (RO returns rdata in [15:0])
//   0x06 (RW): I2C_CMD       = [31]=start_wr, [30]=start_rd, [22:16]=dev_addr, [15:8]=reg_addr, [7:0]=wdata
//   0x07 (RO): I2C_RDATA     = [7:0]=i2c_read_data
//   0x08 (RO): STAT_TX_FRAMES
//   0x09 (RO): STAT_TX_BYTES
//   0x0A (RO): STAT_RX_FRAMES
//   0x0B (RO): STAT_RX_CRC_ERR
//   0x0C (RO): STAT_RX_BYTES
// MIT License — Zero Licensed IP.

`timescale 1ns/1ps

module spi_ctrl_slave (
    input  wire        clk,
    input  wire        rst_n,

    // SPI Mode 0 Pins (synchronized into clk domain)
    input  wire        spi_cs_n,
    input  wire        spi_sck,
    input  wire        spi_mosi,
    output reg         spi_miso,

    // Control Outputs
    output reg         sfp_tx_disable,
    output reg         mac_loopback,
    output reg         sfp_rs0,
    output reg         sfp_rs1,

    // Status Inputs
    input  wire        xaui_aligned,
    input  wire        sfp_mod_abs,
    input  wire        sfp_rx_los,
    input  wire        sfp_tx_fault,

    // MDIO Master Bridge
    output reg         mdio_start,
    output reg         mdio_is_write,
    output reg  [4:0]  mdio_prtad,
    output reg  [4:0]  mdio_devad,
    output reg  [15:0] mdio_reg_addr,
    output reg  [15:0] mdio_wdata,
    input  wire [15:0] mdio_rdata,
    input  wire        mdio_busy,

    // I2C SFP Master Bridge
    output reg         i2c_start,
    output reg         i2c_is_write,
    output reg  [6:0]  i2c_dev_addr,
    output reg  [7:0]  i2c_reg_addr,
    output reg  [7:0]  i2c_wdata,
    input  wire [7:0]  i2c_rdata,
    input  wire        i2c_busy,
    input  wire        i2c_ack_err,

    // MAC Counters
    input  wire [31:0] stat_tx_frames,
    input  wire [31:0] stat_tx_bytes,
    input  wire [31:0] stat_rx_frames,
    input  wire [31:0] stat_rx_crc_err,
    input  wire [31:0] stat_rx_bytes
);
    // 2-FF Synchronizers for SPI inputs
    reg [2:0] cs_sync, sck_sync, mosi_sync;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cs_sync   <= 3'b111;
            sck_sync  <= 3'b000;
            mosi_sync <= 3'b000;
        end else begin
            cs_sync   <= {cs_sync[1:0], spi_cs_n};
            sck_sync  <= {sck_sync[1:0], spi_sck};
            mosi_sync <= {mosi_sync[1:0], spi_mosi};
        end
    end

    wire cs_active = !cs_sync[1];
    wire sck_rise  = (sck_sync[2:1] == 2'b01);
    wire sck_fall  = (sck_sync[2:1] == 2'b10);
    wire mosi_bit  = mosi_sync[1];

    reg [5:0]  bit_cnt;
    reg [7:0]  cmd_byte;
    reg [31:0] rx_data;
    reg [31:0] tx_shift;

    // Register read mux
    function [31:0] read_reg;
        input [6:0] addr;
        begin
            case (addr)
                7'h00: read_reg = 32'h5346_5031; // "SFP1"
                7'h01: read_reg = 32'h0001_0000; // Rev 1.0.0
                7'h02: read_reg = {28'd0, sfp_rs1, sfp_rs0, mac_loopback, sfp_tx_disable};
                7'h03: read_reg = {25'd0, i2c_ack_err, i2c_busy, mdio_busy, sfp_tx_fault, sfp_rx_los, sfp_mod_abs, xaui_aligned};
                7'h04: read_reg = {6'd0, mdio_prtad, mdio_devad, mdio_reg_addr};
                7'h05: read_reg = {16'd0, mdio_rdata};
                7'h06: read_reg = {9'd0, i2c_dev_addr, i2c_reg_addr, i2c_wdata};
                7'h07: read_reg = {24'd0, i2c_rdata};
                7'h08: read_reg = stat_tx_frames;
                7'h09: read_reg = stat_tx_bytes;
                7'h0A: read_reg = stat_rx_frames;
                7'h0B: read_reg = stat_rx_crc_err;
                7'h0C: read_reg = stat_rx_bytes;
                default: read_reg = 32'hDEAD_BEEF;
            endcase
        end
    endfunction

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bit_cnt        <= 6'd0;
            cmd_byte       <= 8'd0;
            rx_data        <= 32'd0;
            tx_shift       <= 32'd0;
            spi_miso       <= 1'b0;
            sfp_tx_disable <= 1'b0;
            mac_loopback   <= 1'b0;
            sfp_rs0        <= 1'b1; // Default 10G high-rate select
            sfp_rs1        <= 1'b1;
            mdio_start     <= 1'b0;
            mdio_is_write  <= 1'b0;
            mdio_prtad     <= 5'd0;
            mdio_devad     <= 5'd0;
            mdio_reg_addr  <= 16'd0;
            mdio_wdata     <= 16'd0;
            i2c_start      <= 1'b0;
            i2c_is_write   <= 1'b0;
            i2c_dev_addr   <= 7'h50;
            i2c_reg_addr   <= 8'd0;
            i2c_wdata      <= 8'd0;
        end else begin
            mdio_start <= 1'b0;
            i2c_start  <= 1'b0;

            if (!cs_active) begin
                bit_cnt  <= 6'd0;
                spi_miso <= 1'b0;
            end else begin
                if (sck_rise) begin
                    if (bit_cnt < 6'd8) begin
                        cmd_byte <= {cmd_byte[6:0], mosi_bit};
                        if (bit_cnt == 6'd7) begin
                            tx_shift <= read_reg({cmd_byte[5:0], mosi_bit});
                        end
                    end else begin
                        rx_data <= {rx_data[30:0], mosi_bit};
                        if (bit_cnt == 6'd39 && cmd_byte[7]) begin
                            // Commit 32-bit write on final bit
                            case (cmd_byte[6:0])
                                7'h02: begin
                                    sfp_tx_disable <= mosi_bit; // bit 0
                                    mac_loopback   <= rx_data[0];
                                    sfp_rs0        <= rx_data[1];
                                    sfp_rs1        <= rx_data[2];
                                end
                                7'h04: begin
                                    mdio_prtad    <= rx_data[24:20];
                                    mdio_devad    <= rx_data[19:15];
                                    mdio_reg_addr <= {rx_data[14:0], mosi_bit};
                                end
                                7'h05: begin
                                    mdio_wdata    <= {rx_data[14:0], mosi_bit};
                                    mdio_is_write <= rx_data[30];
                                    mdio_start    <= rx_data[30] | rx_data[29];
                                end
                                7'h06: begin
                                    i2c_dev_addr  <= rx_data[21:15];
                                    i2c_reg_addr  <= rx_data[14:7];
                                    i2c_wdata     <= {rx_data[6:0], mosi_bit};
                                    i2c_is_write  <= rx_data[30];
                                    i2c_start     <= rx_data[30] | rx_data[29];
                                end
                                default: ;
                            endcase
                        end
                    end
                    bit_cnt <= bit_cnt + 6'd1;
                end

                if (sck_fall && bit_cnt >= 6'd8) begin
                    spi_miso <= tx_shift[31];
                    tx_shift <= {tx_shift[30:0], 1'b0};
                end
            end
        end
    end
endmodule
