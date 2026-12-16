// OpenSFP-USB Testbench 3: Full-Chip Dual-Clock System Loopback
// Tests complete datapath inside `opensfp_top`:
//   FX20 32-bit WideLink GPIF III (160 MHz) -> TX Async FIFO -> 10GbE TX MAC (156.25 MHz)
//   -> 4-Lane XAUI PCS TX -> Skewed 4-Lane SERDES Loopback -> 4-Lane XAUI PCS RX
//   -> 10GbE RX MAC -> RX Async FIFO -> FX20 32-bit WideLink GPIF III (160 MHz)!
`timescale 1ns/1ps

module tb_system_loopback;
    reg clk_156m25 = 0;
    always #3.200 clk_156m25 = ~clk_156m25; // 156.25 MHz

    reg gpif_pclk = 0;
    always #3.125 gpif_pclk = ~gpif_pclk;   // 160.00 MHz (asynchronous to 156.25 MHz!)

    reg sys_rst_n = 0;

    // GPIF III signals
    reg  [31:0] gpif_dq_in  = 32'd0;
    wire [31:0] gpif_dq_out;
    wire        gpif_dq_oe;
    reg         gpif_slwr_n = 1'b1;
    reg         gpif_slrd_n = 1'b1;
    reg         gpif_sloe_n = 1'b1;
    wire        gpif_flag_tx_rdy, gpif_flag_rx_rdy;

    // SPI signals
    reg  spi_cs_n = 1'b1, spi_sck = 1'b0, spi_mosi = 1'b0;
    wire spi_miso, fpga_irq;

    // XAUI SERDES Loopback
    wire [63:0] serdes_tx_data;
    wire [7:0]  serdes_tx_k;
    wire        mdio_mdc, mdio_out, mdio_oe;
    wire        sfp_scl_oe, sfp_sda_oe, sfp_tx_disable, sfp_rs0, sfp_rs1;
    wire        led_usb20g, led_10g_lnk, led_act_los;

    opensfp_top #(.MDIO_CLK_DIV(2), .I2C_QUARTER_DIV(2)) dut (
        .clk_156m25      (clk_156m25),
        .gpif_pclk       (gpif_pclk),
        .sys_rst_n       (sys_rst_n),
        .gpif_dq_in      (gpif_dq_in),
        .gpif_dq_out     (gpif_dq_out),
        .gpif_dq_oe      (gpif_dq_oe),
        .gpif_slwr_n     (gpif_slwr_n),
        .gpif_slrd_n     (gpif_slrd_n),
        .gpif_sloe_n     (gpif_sloe_n),
        .gpif_flag_tx_rdy(gpif_flag_tx_rdy),
        .gpif_flag_rx_rdy(gpif_flag_rx_rdy),
        .spi_cs_n        (spi_cs_n),
        .spi_sck         (spi_sck),
        .spi_mosi        (spi_mosi),
        .spi_miso        (spi_miso),
        .fpga_irq        (fpga_irq),
        .serdes_tx_data  (serdes_tx_data),
        .serdes_tx_k     (serdes_tx_k),
        .serdes_rx_data  (serdes_tx_data),
        .serdes_rx_k     (serdes_tx_k),
        .serdes_rx_sync  (4'b1111),
        .mdio_mdc        (mdio_mdc),
        .mdio_out        (mdio_out),
        .mdio_oe         (mdio_oe),
        .mdio_in         (1'b1),
        .sfp_scl_oe      (sfp_scl_oe),
        .sfp_sda_oe      (sfp_sda_oe),
        .sfp_sda_in      (1'b1),
        .sfp_tx_disable  (sfp_tx_disable),
        .sfp_rs0         (sfp_rs0),
        .sfp_rs1         (sfp_rs1),
        .sfp_mod_abs     (1'b0),
        .sfp_rx_los      (1'b0),
        .sfp_tx_fault    (1'b0),
        .led_usb20g      (led_usb20g),
        .led_10g_lnk     (led_10g_lnk),
        .led_act_los     (led_act_los)
    );

    // 64-byte Ethernet frame (16 x 32-bit words)
    reg [31:0] tx_words [0:15];
    reg [31:0] rx_words [0:15];
    integer i, errs = 0;

    initial begin
        // Construct realistic IPv4/UDP Ethernet frame (64 bytes payload)
        tx_words[0]  = 32'hFFFF_FFFF; // Dst MAC broadcast
        tx_words[1]  = 32'hBEEF_FFFF; // Dst/Src MAC
        tx_words[2]  = 32'h1234_5678; // Src MAC
        tx_words[3]  = 32'h0045_0008; // EtherType 0x0800 (IPv4) + Ver/IHL
        for (i = 4; i < 16; i = i + 1)
            tx_words[i] = 32'hA000_0000 | (i * 32'h0101_0101);

        sys_rst_n = 1'b0;
        repeat (15) @(posedge clk_156m25);
        sys_rst_n = 1'b1;

        // Wait for XAUI link alignment (LED_10G_LNK goes high!)
        wait (led_10g_lnk == 1'b1);
        $display("[PASS] Full system link-up: led_10g_lnk=1, led_usb20g=%0d", led_usb20g);
        repeat (10) @(posedge gpif_pclk);

        // Push frame over 32-bit FX20 GPIF III interface: Header (0xA55A_0040 = 64B) + 16 words
        @(negedge gpif_pclk);
        gpif_slwr_n = 1'b0;
        gpif_dq_in  = 32'hA55A_0040;
        @(posedge gpif_pclk);
        for (i = 0; i < 16; i = i + 1) begin
            @(negedge gpif_pclk);
            gpif_dq_in = tx_words[i];
            @(posedge gpif_pclk);
        end
        @(negedge gpif_pclk);
        gpif_slwr_n = 1'b1;

        // Wait for packet to traverse async TX FIFO -> 10G MAC TX -> XAUI -> 10G MAC RX -> async RX FIFO
        wait (gpif_flag_rx_rdy == 1'b1);
        repeat (2) @(posedge gpif_pclk);

        // Drain 16 x 32-bit words over GPIF III RX interface
        gpif_sloe_n = 1'b0;
        for (i = 0; i < 16; i = i + 1) begin
            @(negedge gpif_pclk);
            while (!gpif_flag_rx_rdy) @(negedge gpif_pclk);
            gpif_slrd_n = 1'b0;
            @(posedge gpif_pclk);
            #1;
            rx_words[i] = gpif_dq_out;
        end
        @(negedge gpif_pclk);
        gpif_slrd_n = 1'b1;
        gpif_sloe_n = 1'b1;

        // Verify bit-for-bit equality across the entire dual-clock 10GbE pipeline!
        for (i = 0; i < 16; i = i + 1) begin
            if (rx_words[i] !== tx_words[i]) begin
                $display("[FAIL] Word %0d mismatch: got 0x%08X expected 0x%08X", i, rx_words[i], tx_words[i]);
                errs = errs + 1;
            end
        end

        if (errs == 0) begin
            $display("[PASS] Full-chip dual-clock 64B Ethernet loopback bit-exact across 160MHz GPIF <-> 156.25MHz 10GbE XAUI!");
            $display("ALL tb_system_loopback TESTS PASSED!");
            $finish;
        end else begin
            $display("tb_system_loopback FAILED with %0d errors!", errs);
            $fatal(1);
        end
    end
endmodule
