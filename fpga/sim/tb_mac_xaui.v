// OpenSFP-USB Testbench 1: 10GbE XGMII TX/RX MAC + 4-Lane XAUI PCS with Inter-Lane Skew
`timescale 1ns/1ps

module tb_mac_xaui;
    reg clk = 0;
    always #3.2 clk = ~clk; // 156.25 MHz (6.4 ns period)

    reg rst_n = 0;

    // TX AXI-Stream
    reg  [63:0] tx_tdata = 0;
    reg  [7:0]  tx_tkeep = 0;
    reg         tx_tvalid = 0;
    reg         tx_tlast = 0;
    wire        tx_tready;

    wire [63:0] xgmii_txd, xgmii_rxd;
    wire [7:0]  xgmii_txc, xgmii_rxc;

    wire [63:0] serdes_tx_data;
    wire [7:0]  serdes_tx_k;

    // Skewed 4-lane XAUI loopback (Lane0=0, Lane1=2, Lane2=1, Lane3=3 cycles skew!)
    reg [15:0] l1_d0, l1_d1; reg [1:0] l1_k0, l1_k1;
    reg [15:0] l2_d0;        reg [1:0] l2_k0;
    reg [15:0] l3_d0, l3_d1, l3_d2; reg [1:0] l3_k0, l3_k1, l3_k2;
    reg        inject_bit_flip = 0;

    always @(posedge clk) begin
        l1_d0 <= serdes_tx_data[31:16]; l1_d1 <= l1_d0;
        l1_k0 <= serdes_tx_k[3:2];      l1_k1 <= l1_k0;

        l2_d0 <= serdes_tx_data[47:32];
        l2_k0 <= serdes_tx_k[5:4];

        l3_d0 <= serdes_tx_data[63:48]; l3_d1 <= l3_d0; l3_d2 <= l3_d1;
        l3_k0 <= serdes_tx_k[7:6];      l3_k1 <= l3_k0; l3_k2 <= l3_k1;
    end

    wire [63:0] serdes_rx_data = {l3_d2, l2_d0, l1_d1, serdes_tx_data[15:0] ^ (inject_bit_flip ? 16'h0001 : 16'h0000)};
    wire [7:0]  serdes_rx_k    = {l3_k2, l2_k0, l1_k1, serdes_tx_k[1:0]};
    wire        xaui_aligned;

    wire [63:0] rx_tdata;
    wire [7:0]  rx_tkeep;
    wire        rx_tvalid, rx_tlast, rx_tuser_err;
    wire [31:0] stat_tx_frames, stat_tx_bytes, stat_rx_frames, stat_rx_crc_err, stat_rx_bytes;

    xgmii_mac_tx u_tx (
        .clk(clk), .rst_n(rst_n),
        .s_axis_tdata(tx_tdata), .s_axis_tkeep(tx_tkeep),
        .s_axis_tvalid(tx_tvalid), .s_axis_tlast(tx_tlast), .s_axis_tready(tx_tready),
        .xgmii_txd(xgmii_txd), .xgmii_txc(xgmii_txc),
        .stat_tx_frames(stat_tx_frames), .stat_tx_bytes(stat_tx_bytes)
    );

    xaui_pcs u_pcs (
        .clk(clk), .rst_n(rst_n),
        .xgmii_txd(xgmii_txd), .xgmii_txc(xgmii_txc),
        .xgmii_rxd(xgmii_rxd), .xgmii_rxc(xgmii_rxc),
        .serdes_tx_data(serdes_tx_data), .serdes_tx_k(serdes_tx_k),
        .serdes_rx_data(serdes_rx_data), .serdes_rx_k(serdes_rx_k),
        .serdes_rx_sync(4'b1111),
        .xaui_aligned(xaui_aligned), .lane_align_err()
    );

    xgmii_mac_rx u_rx (
        .clk(clk), .rst_n(rst_n),
        .xgmii_rxd(xgmii_rxd), .xgmii_rxc(xgmii_rxc),
        .m_axis_tdata(rx_tdata), .m_axis_tkeep(rx_tkeep),
        .m_axis_tvalid(rx_tvalid), .m_axis_tlast(rx_tlast), .m_axis_tuser_err(rx_tuser_err),
        .stat_rx_frames(stat_rx_frames), .stat_rx_crc_err(stat_rx_crc_err), .stat_rx_bytes(stat_rx_bytes)
    );

    // Capture RX bytes for bit-exact verification
    reg [7:0] rx_buf [0:255];
    integer   rx_len = 0;
    reg       rx_got_pkt = 0;
    reg       rx_last_err = 0;
    integer   bi;

    always @(posedge clk) begin
        if (rx_tvalid) begin
            for (bi = 0; bi < 8; bi = bi + 1) begin
                if (rx_tkeep[bi]) begin
                    rx_buf[rx_len] = rx_tdata[bi*8 +: 8];
                    rx_len = rx_len + 1;
                end
            end
            if (rx_tlast) begin
                rx_got_pkt  <= 1'b1;
                rx_last_err <= rx_tuser_err;
            end
        end
    end

    task send_frame;
        input integer nbytes;
        input integer seed;
        integer i, b, rem;
        reg [63:0] w;
        reg [7:0]  k;
        begin
            rx_len = 0;
            rx_got_pkt = 0;
            // Wait until idle
            @(posedge clk);
            i = 0;
            while (i < nbytes) begin
                w = 64'd0;
                k = 8'd0;
                rem = nbytes - i;
                for (b = 0; b < 8; b = b + 1) begin
                    if (i + b < nbytes) begin
                        w[b*8 +: 8] = ((i + b) * 7 + seed) & 8'hFF;
                        k[b] = 1'b1;
                    end
                end
                tx_tdata  <= w;
                tx_tkeep  <= k;
                tx_tvalid <= 1'b1;
                tx_tlast  <= (rem <= 8);
                @(posedge clk);
                while (!tx_tready) @(posedge clk);
                i = i + 8;
            end
            tx_tvalid <= 1'b0;
            tx_tlast  <= 1'b0;
        end
    endtask

    integer idx, exp_byte, errs = 0;

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;

        // 1. Wait for 4-lane XAUI deskew alignment across skewed lanes (0, 2, 1, 3 cycles!)
        wait (xaui_aligned == 1'b1);
        $display("[PASS] XAUI 4-lane deskew aligned across skewed lanes (0, +2, +1, +3 cycles)");
        repeat (5) @(posedge clk);

        // 2. Test 64-byte aligned frame (60B payload + 4B hardware FCS)
        send_frame(60, 8'h11);
        wait (rx_got_pkt == 1'b1);
        @(posedge clk);
        if (rx_len !== 60 || rx_last_err !== 1'b0) begin
            $display("[FAIL] 60B frame: got len=%0d err=%0d", rx_len, rx_last_err);
            errs = errs + 1;
        end else begin
            for (idx = 0; idx < 60; idx = idx + 1) begin
                exp_byte = (idx * 7 + 8'h11) & 8'hFF;
                if (rx_buf[idx] !== exp_byte[7:0]) errs = errs + 1;
            end
            $display("[PASS] 60B (64B wire) frame TX->XAUI->RX bit-exact match, CRC-32 OK");
        end
        repeat (6) @(posedge clk);

        // 3. Test 73-byte odd-length frame (tests non-8-byte-aligned FCS + tail beat!)
        send_frame(73, 8'h33);
        wait (rx_got_pkt == 1'b1);
        @(posedge clk);
        if (rx_len !== 73 || rx_last_err !== 1'b0) begin
            $display("[FAIL] 73B frame: got len=%0d err=%0d", rx_len, rx_last_err);
            errs = errs + 1;
        end else begin
            for (idx = 0; idx < 73; idx = idx + 1) begin
                exp_byte = (idx * 7 + 8'h33) & 8'hFF;
                if (rx_buf[idx] !== exp_byte[7:0]) errs = errs + 1;
            end
            $display("[PASS] 73B odd-length frame TX->XAUI->RX bit-exact match, CRC-32 OK");
        end
        repeat (6) @(posedge clk);

        // 4. Test 69-byte frame (tests term_pos == 5 flush tail!)
        send_frame(69, 8'h55);
        wait (rx_got_pkt == 1'b1);
        @(posedge clk);
        if (rx_len !== 69 || rx_last_err !== 1'b0) begin
            $display("[FAIL] 69B frame: got len=%0d err=%0d", rx_len, rx_last_err);
            errs = errs + 1;
        end else begin
            for (idx = 0; idx < 69; idx = idx + 1) begin
                exp_byte = (idx * 7 + 8'h55) & 8'hFF;
                if (rx_buf[idx] !== exp_byte[7:0]) errs = errs + 1;
            end
            $display("[PASS] 69B frame (tail-flush case) TX->XAUI->RX bit-exact match, CRC-32 OK");
        end
        repeat (6) @(posedge clk);

        // 5. Test CRC error detection by injecting a single-bit error mid-frame on XAUI Lane 0
        fork
            send_frame(64, 8'h77);
            begin
                repeat (4) @(posedge clk);
                inject_bit_flip = 1'b1;
                @(posedge clk);
                inject_bit_flip = 1'b0;
            end
        join
        wait (rx_got_pkt == 1'b1);
        @(posedge clk);
        if (rx_last_err !== 1'b1 || stat_rx_crc_err !== 32'd1) begin
            $display("[FAIL] Corrupted frame not caught: err=%0d crc_cnt=%0d", rx_last_err, stat_rx_crc_err);
            errs = errs + 1;
        end else begin
            $display("[PASS] Corrupted frame caught cleanly by hardware IEEE 802.3 CRC-32 (stat_rx_crc_err=%0d)", stat_rx_crc_err);
        end

        if (stat_tx_frames !== 32'd4 || stat_rx_frames !== 32'd3) begin
            $display("[FAIL] Counter mismatch: tx=%0d rx=%0d", stat_tx_frames, stat_rx_frames);
            errs = errs + 1;
        end else begin
            $display("[PASS] MAC Counters verified: TX=%0d, RX_GOOD=%0d, RX_CRC_ERR=%0d", stat_tx_frames, stat_rx_frames, stat_rx_crc_err);
        end

        if (errs == 0) begin
            $display("ALL tb_mac_xaui TESTS PASSED!");
            $finish;
        end else begin
            $display("tb_mac_xaui FAILED with %0d errors!", errs);
            $fatal(1);
        end
    end
endmodule
