// OpenSFP-USB — SFF-8472 SFP+ EEPROM & DDM I2C Master (0xA0 / 0xA2)
// Supports single-byte register read (START -> DEV_W -> REG -> RESTART -> DEV_R -> DATA -> NACK -> STOP)
// and single-byte register write (START -> DEV_W -> REG -> DATA -> STOP).
// Open-drain outputs (`scl_oe`, `sda_oe`: 1 = pull low, 0 = release high-Z).
// MIT License — Zero Licensed IP.

`timescale 1ns/1ps

module i2c_sfp_master #(
    parameter integer QUARTER_DIV = 390 // 156.25 MHz / (4*390) ~= 100 kHz Standard I2C
) (
    input  wire       clk,
    input  wire       rst_n,

    input  wire       start,
    input  wire       is_write,
    input  wire [6:0] dev_addr,   // 7'h50 (0xA0 EEPROM) or 7'h51 (0xA2 DDM)
    input  wire [7:0] reg_addr,
    input  wire [7:0] write_data,
    output reg  [7:0] read_data,
    output reg        busy,
    output reg        done,
    output reg        ack_err,

    // Open-drain I2C pins (oe=1 drives LOW, oe=0 high-Z pulled up by 4.7k)
    output reg        scl_oe,
    output reg        sda_oe,
    input  wire       sda_in
);
    localparam [3:0]
        ST_IDLE     = 4'd0,
        ST_START1   = 4'd1,
        ST_TX_BYTE  = 4'd2,
        ST_RX_ACK   = 4'd3,
        ST_RESTART  = 4'd4,
        ST_RX_BYTE  = 4'd5,
        ST_TX_NACK  = 4'd6,
        ST_STOP     = 4'd7;

    reg [3:0]  state;
    reg [1:0]  phase;       // 0..3 quarter-bit SCL phase
    reg [11:0] div_cnt;
    reg [2:0]  bit_cnt;
    reg [1:0]  byte_stage;  // 0=dev_w, 1=reg_addr, 2=wdata or dev_r
    reg [7:0]  shreg;
    reg        cmd_wr;
    reg [6:0]  cmd_dev;
    reg [7:0]  cmd_reg, cmd_wd;

    wire tick = (div_cnt == QUARTER_DIV - 1);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state      <= ST_IDLE;
            phase      <= 2'd0;
            div_cnt    <= 12'd0;
            bit_cnt    <= 3'd7;
            byte_stage <= 2'd0;
            shreg      <= 8'd0;
            cmd_wr     <= 1'b0;
            cmd_dev    <= 7'd0;
            cmd_reg    <= 8'd0;
            cmd_wd     <= 8'd0;
            read_data  <= 8'd0;
            busy       <= 1'b0;
            done       <= 1'b0;
            ack_err    <= 1'b0;
            scl_oe     <= 1'b0;
            sda_oe     <= 1'b0;
        end else begin
            done <= 1'b0;

            if (state == ST_IDLE) begin
                scl_oe  <= 1'b0;
                sda_oe  <= 1'b0;
                busy    <= 1'b0;
                div_cnt <= 12'd0;
                phase   <= 2'd0;
                if (start) begin
                    cmd_wr     <= is_write;
                    cmd_dev    <= dev_addr;
                    cmd_reg    <= reg_addr;
                    cmd_wd     <= write_data;
                    ack_err    <= 1'b0;
                    busy       <= 1'b1;
                    byte_stage <= 2'd0;
                    state      <= ST_START1;
                end
            end else if (!tick) begin
                div_cnt <= div_cnt + 12'd1;
            end else begin
                div_cnt <= 12'd0;
                phase   <= phase + 2'd1;

                case (state)
                    ST_START1: begin
                        // SDA falls while SCL is high, then SCL falls
                        if (phase == 2'd0) begin scl_oe <= 1'b0; sda_oe <= 1'b0; end
                        if (phase == 2'd1) begin scl_oe <= 1'b0; sda_oe <= 1'b1; end
                        if (phase == 2'd2) begin scl_oe <= 1'b1; sda_oe <= 1'b1; end
                        if (phase == 2'd3) begin
                            shreg   <= {cmd_dev, 1'b0}; // Write address first
                            bit_cnt <= 3'd7;
                            state   <= ST_TX_BYTE;
                        end
                    end

                    ST_TX_BYTE: begin
                        if (phase == 2'd0) begin scl_oe <= 1'b1; sda_oe <= ~shreg[bit_cnt]; end
                        if (phase == 2'd1) begin scl_oe <= 1'b0; end
                        if (phase == 2'd2) begin scl_oe <= 1'b0; end
                        if (phase == 2'd3) begin
                            scl_oe <= 1'b1;
                            if (bit_cnt == 3'd0) state <= ST_RX_ACK;
                            else bit_cnt <= bit_cnt - 3'd1;
                        end
                    end

                    ST_RX_ACK: begin
                        if (phase == 2'd0) begin scl_oe <= 1'b1; sda_oe <= 1'b0; end
                        if (phase == 2'd1) begin scl_oe <= 1'b0; end
                        if (phase == 2'd2) begin
                            if (sda_in) ack_err <= 1'b1;
                        end
                        if (phase == 2'd3) begin
                            scl_oe <= 1'b1;
                            if (byte_stage == 2'd0) begin
                                byte_stage <= 2'd1;
                                shreg      <= cmd_reg;
                                bit_cnt    <= 3'd7;
                                state      <= ST_TX_BYTE;
                            end else if (byte_stage == 2'd1) begin
                                byte_stage <= 2'd2;
                                if (cmd_wr) begin
                                    shreg   <= cmd_wd;
                                    bit_cnt <= 3'd7;
                                    state   <= ST_TX_BYTE;
                                end else begin
                                    state <= ST_RESTART;
                                end
                            end else if (byte_stage == 2'd2 && !cmd_wr) begin
                                bit_cnt <= 3'd7;
                                shreg   <= 8'd0;
                                state   <= ST_RX_BYTE;
                            end else begin
                                state <= ST_STOP;
                            end
                        end
                    end

                    ST_RESTART: begin
                        if (phase == 2'd0) begin scl_oe <= 1'b1; sda_oe <= 1'b0; end
                        if (phase == 2'd1) begin scl_oe <= 1'b0; sda_oe <= 1'b0; end
                        if (phase == 2'd2) begin scl_oe <= 1'b0; sda_oe <= 1'b1; end
                        if (phase == 2'd3) begin
                            scl_oe  <= 1'b1;
                            shreg   <= {cmd_dev, 1'b1}; // Read address
                            bit_cnt <= 3'd7;
                            state   <= ST_TX_BYTE;
                        end
                    end

                    ST_RX_BYTE: begin
                        if (phase == 2'd0) begin scl_oe <= 1'b1; sda_oe <= 1'b0; end
                        if (phase == 2'd1) begin scl_oe <= 1'b0; end
                        if (phase == 2'd2) begin shreg[bit_cnt] <= sda_in; end
                        if (phase == 2'd3) begin
                            scl_oe <= 1'b1;
                            if (bit_cnt == 3'd0) begin
                                read_data <= {shreg[7:1], sda_in};
                                state     <= ST_TX_NACK;
                            end else begin
                                bit_cnt <= bit_cnt - 3'd1;
                            end
                        end
                    end

                    ST_TX_NACK: begin
                        if (phase == 2'd0) begin scl_oe <= 1'b1; sda_oe <= 1'b0; end // NACK = release SDA high
                        if (phase == 2'd1) begin scl_oe <= 1'b0; end
                        if (phase == 2'd3) begin scl_oe <= 1'b1; state <= ST_STOP; end
                    end

                    ST_STOP: begin
                        if (phase == 2'd0) begin scl_oe <= 1'b1; sda_oe <= 1'b1; end
                        if (phase == 2'd1) begin scl_oe <= 1'b0; sda_oe <= 1'b1; end
                        if (phase == 2'd2) begin scl_oe <= 1'b0; sda_oe <= 1'b0; end
                        if (phase == 2'd3) begin
                            busy  <= 1'b0;
                            done  <= 1'b1;
                            state <= ST_IDLE;
                        end
                    end

                    default: state <= ST_IDLE;
                endcase
            end
        end
    end
endmodule
