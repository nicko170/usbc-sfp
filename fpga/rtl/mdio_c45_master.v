// OpenSFP-USB — IEEE 802.3 Clause 45 MDIO Master for TI TLK10232 10GbE PHY
// Supports Clause 45 OP codes:
//   2'b00 = ADDRESS  (ST=00, OP=00)
//   2'b01 = WRITE    (ST=00, OP=01)
//   2'b11 = READ     (ST=00, OP=11)
//   2'b10 = POST_INC (ST=00, OP=10)
// Automatically runs two-frame transactions (ADDRESS frame -> WRITE or READ frame)
// when `start` is pulsed!
// MIT License — Zero Licensed IP.

`timescale 1ns/1ps

module mdio_c45_master #(
    parameter integer CLK_DIV = 32 // 156.25 MHz / (2*32) ~= 2.44 MHz MDC (<= 2.5 MHz IEEE 802.3)
) (
    input  wire        clk,
    input  wire        rst_n,

    // Command Interface
    input  wire        start,
    input  wire        is_write,   // 1 = Clause 45 Addr + Write, 0 = Clause 45 Addr + Read
    input  wire [4:0]  prtad,      // TI TLK10232 Port Address (0..31)
    input  wire [4:0]  devad,      // MMD Device Address (0x01=PMA, 0x03=PCS, 0x07=AN, 0x1E=Vendor)
    input  wire [15:0] reg_addr,   // 16-bit MMD Register Address
    input  wire [15:0] write_data, // 16-bit Write Data
    output reg  [15:0] read_data,  // 16-bit Read Data
    output reg         busy,
    output reg         done,

    // Physical MDIO Pins (split in/out/oe for clean ECP5 BB pad + simulation)
    output reg         mdc,
    output reg         mdio_out,
    output reg         mdio_oe,
    input  wire        mdio_in
);
    localparam [1:0]
        ST_IDLE  = 2'd0,
        ST_ADDR  = 2'd1,
        ST_DATA  = 2'd2,
        ST_DONE  = 2'd3;

    reg [1:0]  state;
    reg [7:0]  div_cnt;
    reg [6:0]  bit_idx;    // 0..63 (32 preamble + 32 frame bits)
    reg [63:0] shift_out;
    reg        cmd_write;
    reg [4:0]  cmd_prtad, cmd_devad;
    reg [15:0] cmd_wdata;
    reg [15:0] rx_accum;

    wire [63:0] frame_addr = {
        32'hFFFF_FFFF,     // 32-bit Preamble
        2'b00,             // ST = 00 (Clause 45)
        2'b00,             // OP = 00 (Address)
        prtad,             // PRTAD[4:0]
        devad,             // DEVAD[4:0]
        2'b10,             // TA = 10
        reg_addr           // 16-bit Register Address
    };

    wire [63:0] frame_data = {
        32'hFFFF_FFFF,     // 32-bit Preamble
        2'b00,             // ST = 00 (Clause 45)
        cmd_write ? 2'b01 : 2'b11, // OP = 01 (Write) or 11 (Read)
        cmd_prtad,
        cmd_devad,
        2'b10,             // TA (high-Z on Read)
        cmd_write ? cmd_wdata : 16'hFFFF
    };

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state     <= ST_IDLE;
            div_cnt   <= 8'd0;
            mdc       <= 1'b0;
            mdio_out  <= 1'b1;
            mdio_oe   <= 1'b0;
            busy      <= 1'b0;
            done      <= 1'b0;
            read_data <= 16'd0;
            bit_idx   <= 7'd0;
            shift_out <= 64'hFFFF_FFFF_FFFF_FFFF;
            cmd_write <= 1'b0;
            cmd_prtad <= 5'd0;
            cmd_devad <= 5'd0;
            cmd_wdata <= 16'd0;
            rx_accum  <= 16'd0;
        end else begin
            done <= 1'b0;

            if (state == ST_IDLE) begin
                mdc      <= 1'b0;
                mdio_oe  <= 1'b0;
                mdio_out <= 1'b1;
                busy     <= 1'b0;
                div_cnt  <= 8'd0;
                if (start) begin
                    cmd_write <= is_write;
                    cmd_prtad <= prtad;
                    cmd_devad <= devad;
                    cmd_wdata <= write_data;
                    shift_out <= frame_addr;
                    bit_idx   <= 7'd63;
                    busy      <= 1'b1;
                    state     <= ST_ADDR;
                end
            end else begin
                if (div_cnt < CLK_DIV - 1) begin
                    div_cnt <= div_cnt + 8'd1;
                end else begin
                    div_cnt <= 8'd0;
                    mdc     <= ~mdc;

                    if (mdc == 1'b0) begin
                        // Rising edge of MDC: sample MDIO during read data phase (bits 15..0)
                        if (state == ST_DATA && !cmd_write && (bit_idx <= 7'd15)) begin
                            rx_accum[bit_idx[3:0]] <= mdio_in;
                        end
                    end else begin
                        // Falling edge of MDC: advance bit & drive MDIO for next rising edge
                        if (bit_idx == 7'd0) begin
                            if (state == ST_ADDR) begin
                                shift_out <= frame_data;
                                bit_idx   <= 7'd63;
                                state     <= ST_DATA;
                                mdio_oe   <= 1'b1;
                                mdio_out  <= 1'b1;
                            end else if (state == ST_DATA) begin
                                read_data <= rx_accum;
                                mdio_oe   <= 1'b0;
                                busy      <= 1'b0;
                                done      <= 1'b1;
                                state     <= ST_IDLE;
                            end
                        end else begin
                            bit_idx <= bit_idx - 7'd1;
                            // During Read DATA frame, release MDIO during TA & Data (bits 17..0)
                            if (state == ST_DATA && !cmd_write && (bit_idx <= 7'd18)) begin
                                mdio_oe  <= 1'b0;
                                mdio_out <= 1'b1;
                            end else begin
                                mdio_oe  <= 1'b1;
                                mdio_out <= shift_out[bit_idx - 7'd1];
                            end
                        end
                    end
                end
            end
        end
    end
endmodule
