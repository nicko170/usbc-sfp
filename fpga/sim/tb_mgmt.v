// OpenSFP-USB Testbench 2: SPI Control Slave + Clause 45 MDIO Master (TLK10232) + SFP+ I2C Master
`timescale 1ns/1ps

module tb_mgmt;
    reg clk = 0;
    always #3.2 clk = ~clk;

    reg rst_n = 0;

    // SPI signals
    reg  spi_cs_n = 1;
    reg  spi_sck  = 0;
    reg  spi_mosi = 0;
    wire spi_miso;

    // MDIO signals + simulated TI TLK10232 Clause 45 slave
    wire mdio_mdc, mdio_out, mdio_oe;
    reg  mdio_slave_drv = 1;
    reg  mdio_slave_oe  = 0;
    wire mdio_in = mdio_slave_oe ? mdio_slave_drv : (mdio_oe ? mdio_out : 1'b1);

    // I2C signals + simulated SFF-8472 SFP+ DDM slave (0x51, reg 0x60 -> 0x2A = 42C)
    wire sfp_scl_oe, sfp_sda_oe;
    reg  i2c_slave_sda_low = 0;
    wire sfp_scl = !sfp_scl_oe;
    wire sfp_sda = !(sfp_sda_oe || i2c_slave_sda_low);

    wire mdio_start, mdio_is_write, mdio_busy, mdio_done;
    wire [4:0]  mdio_prtad, mdio_devad;
    wire [15:0] mdio_reg_addr, mdio_wdata, mdio_rdata;

    wire i2c_start, i2c_is_write, i2c_busy, i2c_done, i2c_ack_err;
    wire [6:0]  i2c_dev_addr;
    wire [7:0]  i2c_reg_addr, i2c_wdata, i2c_rdata;

    wire sfp_tx_disable, mac_loopback, sfp_rs0, sfp_rs1;

    mdio_c45_master #(.CLK_DIV(2)) u_mdio (
        .clk(clk), .rst_n(rst_n),
        .start(mdio_start), .is_write(mdio_is_write),
        .prtad(mdio_prtad), .devad(mdio_devad),
        .reg_addr(mdio_reg_addr), .write_data(mdio_wdata),
        .read_data(mdio_rdata), .busy(mdio_busy), .done(mdio_done),
        .mdc(mdio_mdc), .mdio_out(mdio_out), .mdio_oe(mdio_oe), .mdio_in(mdio_in)
    );

    i2c_sfp_master #(.QUARTER_DIV(2)) u_i2c (
        .clk(clk), .rst_n(rst_n),
        .start(i2c_start), .is_write(i2c_is_write),
        .dev_addr(i2c_dev_addr), .reg_addr(i2c_reg_addr),
        .write_data(i2c_wdata), .read_data(i2c_rdata),
        .busy(i2c_busy), .done(i2c_done), .ack_err(i2c_ack_err),
        .scl_oe(sfp_scl_oe), .sda_oe(sfp_sda_oe), .sda_in(sfp_sda)
    );

    spi_ctrl_slave u_spi (
        .clk(clk), .rst_n(rst_n),
        .spi_cs_n(spi_cs_n), .spi_sck(spi_sck), .spi_mosi(spi_mosi), .spi_miso(spi_miso),
        .sfp_tx_disable(sfp_tx_disable), .mac_loopback(mac_loopback),
        .sfp_rs0(sfp_rs0), .sfp_rs1(sfp_rs1),
        .xaui_aligned(1'b1), .sfp_mod_abs(1'b0), .sfp_rx_los(1'b0), .sfp_tx_fault(1'b0),
        .mdio_start(mdio_start), .mdio_is_write(mdio_is_write),
        .mdio_prtad(mdio_prtad), .mdio_devad(mdio_devad),
        .mdio_reg_addr(mdio_reg_addr), .mdio_wdata(mdio_wdata),
        .mdio_rdata(mdio_rdata), .mdio_busy(mdio_busy),
        .i2c_start(i2c_start), .i2c_is_write(i2c_is_write),
        .i2c_dev_addr(i2c_dev_addr), .i2c_reg_addr(i2c_reg_addr),
        .i2c_wdata(i2c_wdata), .i2c_rdata(i2c_rdata),
        .i2c_busy(i2c_busy), .i2c_ack_err(i2c_ack_err),
        .stat_tx_frames(32'd12), .stat_tx_bytes(32'd1024),
        .stat_rx_frames(32'd11), .stat_rx_crc_err(32'd0), .stat_rx_bytes(32'd960)
    );

    // ---- Behavioral TI TLK10232 Clause 45 MDIO Slave ----
    reg [15:0] tlk_reg_ptr = 16'd0;
    reg [15:0] tlk_reg_val = 16'h1562; // Default Vendor reg 0x1E.0x001D
    reg [63:0] mdio_rx_shift = 0;
    integer    mdio_bit_cnt = 0;
    reg        mdio_in_frame = 0;
    reg [1:0]  mdio_op = 0;

    always @(posedge mdio_mdc) begin
        if (!mdio_in_frame) begin
            mdio_rx_shift <= {mdio_rx_shift[62:0], mdio_in};
            // Detect Clause 45 ST = 2'b00 after 1s preamble (2 bits received: bit31=0, bit30=0)
            if (mdio_rx_shift[3:0] == 4'b1110 && mdio_in == 1'b0) begin
                mdio_in_frame <= 1'b1;
                mdio_bit_cnt  <= 2;
            end
        end else begin
            mdio_rx_shift <= {mdio_rx_shift[62:0], mdio_in};
            mdio_bit_cnt  <= mdio_bit_cnt + 1;
            if (mdio_bit_cnt == 3) mdio_op <= {mdio_rx_shift[0], mdio_in};
            if (mdio_bit_cnt == 31) begin
                mdio_in_frame <= 1'b0;
                if (mdio_op == 2'b00) tlk_reg_ptr <= {mdio_rx_shift[14:0], mdio_in};
                if (mdio_op == 2'b01) tlk_reg_val <= {mdio_rx_shift[14:0], mdio_in};
            end
        end
    end
    always @(negedge mdio_mdc) begin
        if (mdio_in_frame && mdio_op == 2'b11 && mdio_bit_cnt >= 16 && mdio_bit_cnt <= 31) begin
            mdio_slave_oe  <= 1'b1;
            mdio_slave_drv <= tlk_reg_val[31 - mdio_bit_cnt];
        end else begin
            mdio_slave_oe  <= 1'b0;
            mdio_slave_drv <= 1'b1;
        end
    end

    // ---- Behavioral SFF-8472 SFP+ I2C Slave (returns 0x2A for DDM temp reg 0x60) ----
    reg [7:0] i2c_byte_out = 8'h2A;
    integer   i2c_scl_edges = 0;
    reg       i2c_reading = 0;
    reg [2:0] i2c_out_bit = 7;
    always @(negedge sfp_sda) begin
        if (sfp_scl) begin // START / RESTART
            i2c_scl_edges <= 0;
        end
    end
    always @(negedge sfp_scl) begin
        i2c_scl_edges <= i2c_scl_edges + 1;
        // ACK on 9th clock of DEV_W (edge 8), REG (edge 17), DEV_R (edge 8 after restart)
        if (i2c_scl_edges == 8 || i2c_scl_edges == 17) begin
            i2c_slave_sda_low <= 1'b1;
        end else if (i2c_reading && i2c_scl_edges >= 9 && i2c_scl_edges <= 16) begin
            i2c_slave_sda_low <= ~i2c_byte_out[16 - i2c_scl_edges];
        end else begin
            i2c_slave_sda_low <= 1'b0;
        end
    end
    // Flag when entering read phase (after RESTART)
    always @(posedge i2c_start) i2c_reading <= 1'b0;
    always @(posedge sfp_scl) begin
        if (i2c_scl_edges == 7 && sfp_sda == 1'b1)
            i2c_reading <= 1'b1;
    end

    // ---- SPI Master Helper Task ----
    task spi_xfer;
        input        is_wr;
        input  [6:0] addr;
        input  [31:0] wdata;
        output [31:0] rdata;
        reg [39:0] tx_frame;
        integer i;
        begin
            tx_frame = {is_wr, addr, wdata};
            rdata = 32'd0;
            spi_cs_n = 1'b0;
            repeat (4) @(posedge clk);
            for (i = 39; i >= 0; i = i - 1) begin
                spi_mosi = tx_frame[i];
                repeat (4) @(posedge clk);
                spi_sck = 1'b1;
                repeat (4) @(posedge clk);
                spi_sck = 1'b0;
                if (i < 32) rdata[i] = spi_miso;
            end
            repeat (4) @(posedge clk);
            spi_cs_n = 1'b1;
            repeat (6) @(posedge clk);
        end
    endtask

    reg [31:0] rv;
    integer errs = 0;

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        repeat (10) @(posedge clk);

        // 1. Read FPGA Magic ID over SPI
        spi_xfer(1'b0, 7'h00, 32'd0, rv);
        if (rv !== 32'h5346_5031) begin
            $display("[FAIL] SPI MAGIC_ID: got 0x%08X expected 0x53465031", rv);
            errs = errs + 1;
        end else $display("[PASS] SPI Read MAGIC_ID = 0x%08X (\"SFP1\")", rv);

        // 2. Write & Readback CTRL Register (enable mac_loopback)
        spi_xfer(1'b1, 7'h02, 32'h0000_000E, rv);
        spi_xfer(1'b0, 7'h02, 32'd0, rv);
        if (rv[3:0] !== 4'hE || mac_loopback !== 1'b1) begin
            $display("[FAIL] SPI CTRL write/readback: got 0x%08X", rv);
            errs = errs + 1;
        end else $display("[PASS] SPI CTRL write/readback verified (mac_loopback=1, rs0=1, rs1=1)");

        // 3. Clause 45 MDIO Write to TLK10232 MMD 0x1E Reg 0x001D = 0xA5C3
        spi_xfer(1'b1, 7'h04, {6'd0, 5'd0, 5'h1E, 16'h001D}, rv);
        spi_xfer(1'b1, 7'h05, {1'b1, 1'b0, 14'd0, 16'hA5C3}, rv);
        wait (mdio_done == 1'b1);
        repeat (5) @(posedge clk);
        if (tlk_reg_ptr !== 16'h001D || tlk_reg_val !== 16'hA5C3) begin
            $display("[FAIL] MDIO C45 Write: ptr=0x%04X val=0x%04X", tlk_reg_ptr, tlk_reg_val);
            errs = errs + 1;
        end else $display("[PASS] Clause 45 MDIO Write verified: TLK10232 MMD 0x1E.0x001D = 0x%04X", tlk_reg_val);

        // 4. Clause 45 MDIO Read back from TLK10232 MMD 0x1E Reg 0x001D
        spi_xfer(1'b1, 7'h05, {1'b0, 1'b1, 14'd0, 16'h0000}, rv);
        wait (mdio_done == 1'b1);
        repeat (5) @(posedge clk);
        spi_xfer(1'b0, 7'h05, 32'd0, rv);
        if (rv[15:0] !== 16'hA5C3) begin
            $display("[FAIL] MDIO C45 Read: got 0x%04X expected 0xA5C3", rv[15:0]);
            errs = errs + 1;
        end else $display("[PASS] Clause 45 MDIO Readback verified: 0x%04X", rv[15:0]);

        // 5. SFF-8472 I2C Read from SFP+ DDM (0x51, Reg 0x60 -> 0x2A = 42C)
        spi_xfer(1'b1, 7'h06, {1'b0, 1'b1, 7'd0, 7'h51, 8'h60, 8'h00}, rv);
        wait (i2c_done == 1'b1);
        repeat (5) @(posedge clk);
        spi_xfer(1'b0, 7'h07, 32'd0, rv);
        if (rv[7:0] !== 8'h2A || i2c_ack_err !== 1'b0) begin
            $display("[FAIL] SFP+ I2C Read: got 0x%02X ack_err=%0d", rv[7:0], i2c_ack_err);
            errs = errs + 1;
        end else $display("[PASS] SFF-8472 SFP+ I2C Read verified: 0x51[0x60] = 0x%02X (42.0 C)", rv[7:0]);

        if (errs == 0) begin
            $display("ALL tb_mgmt TESTS PASSED!");
            $finish;
        end else begin
            $display("tb_mgmt FAILED with %0d errors!", errs);
            $fatal(1);
        end
    end
endmodule
