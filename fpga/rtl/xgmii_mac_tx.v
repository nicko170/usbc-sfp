// OpenSFP-USB — 10GbE XGMII TX MAC (64-bit @ 156.25 MHz = 10.0 Gbps)
// Prepends IEEE 802.3 Preamble/SFD, pads runt frames (<60B), appends
// hardware CRC-32 FCS, Terminate (0xFD), and enforces 12-byte IFG.
// MIT License — Zero Licensed IP.

`timescale 1ns/1ps

module xgmii_mac_tx (
    input  wire        clk,          // 156.25 MHz
    input  wire        rst_n,

    // AXI-Stream Input (from GPIF III TX FIFO)
    input  wire [63:0] s_axis_tdata,
    input  wire [7:0]  s_axis_tkeep,
    input  wire        s_axis_tvalid,
    input  wire        s_axis_tlast,
    output reg         s_axis_tready,

    // 64-bit XGMII Output (to XAUI PCS)
    output reg  [63:0] xgmii_txd,
    output reg  [7:0]  xgmii_txc,

    // Statistics
    output reg  [31:0] stat_tx_frames,
    output reg  [31:0] stat_tx_bytes
);
    localparam [7:0] XGMII_IDLE = 8'h07;
    localparam [7:0] XGMII_START = 8'hFB;
    localparam [7:0] XGMII_TERM  = 8'hFD;
    localparam [63:0] IDLE_WORD  = {8{XGMII_IDLE}};
    localparam [63:0] PREAMBLE_WORD = 64'hD555_5555_5555_55FB;

    localparam [2:0]
        ST_IDLE     = 3'd0,
        ST_PREAMBLE = 3'd1,
        ST_PAYLOAD  = 3'd2,
        ST_PAD      = 3'd3,
        ST_FCS_TAIL = 3'd4,
        ST_IFG      = 3'd5;

    reg [2:0]  state;
    reg [31:0] crc_reg;
    reg [15:0] byte_cnt;
    reg [63:0] tail_data;
    reg [7:0]  tail_ctrl;
    reg [1:0]  ifg_cnt;

    // Count valid bytes in tkeep (contiguous from LSB)
    function [3:0] count_keep;
        input [7:0] k;
        begin
            case (k)
                8'b0000_0001: count_keep = 4'd1;
                8'b0000_0011: count_keep = 4'd2;
                8'b0000_0111: count_keep = 4'd3;
                8'b0000_1111: count_keep = 4'd4;
                8'b0001_1111: count_keep = 4'd5;
                8'b0011_1111: count_keep = 4'd6;
                8'b0111_1111: count_keep = 4'd7;
                8'b1111_1111: count_keep = 4'd8;
                default:      count_keep = 4'd8;
            endcase
        end
    endfunction

    wire [3:0]  beat_bytes = count_keep(s_axis_tkeep);
    wire [3:0]  pad_rem    = (byte_cnt < 16'd60) ? ((16'd60 - byte_cnt >= 16'd8) ? 4'd8 : (16'd60 - byte_cnt)) : 4'd0;
    wire [3:0]  crc_nbytes = (state == ST_PAD) ? pad_rem :
                             (s_axis_tlast && (byte_cnt + {12'd0, beat_bytes} < 16'd60)) ? 4'd8 : beat_bytes;

    // Zero-padded payload word when last beat needs padding
    reg [63:0] padded_word;
    integer b;
    always @(*) begin
        for (b = 0; b < 8; b = b + 1) begin
            if (state == ST_PAD)
                padded_word[b*8 +: 8] = 8'h00;
            else if (s_axis_tkeep[b])
                padded_word[b*8 +: 8] = s_axis_tdata[b*8 +: 8];
            else
                padded_word[b*8 +: 8] = 8'h00;
        end
    end

    wire [31:0] crc_next;
    crc32_eth_step u_crc (
        .crc_in    (crc_reg),
        .data_in   (padded_word),
        .num_bytes (crc_nbytes),
        .crc_out   (crc_next)
    );

    wire [31:0] fcs = ~crc_next;

    // Ready only when in PAYLOAD (or accepting first beat after PREAMBLE)
    always @(*) begin
        s_axis_tready = (state == ST_PAYLOAD);
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state          <= ST_IDLE;
            xgmii_txd      <= IDLE_WORD;
            xgmii_txc      <= 8'hFF;
            crc_reg        <= 32'hFFFF_FFFF;
            byte_cnt       <= 16'd0;
            tail_data      <= IDLE_WORD;
            tail_ctrl      <= 8'hFF;
            ifg_cnt        <= 2'd0;
            stat_tx_frames <= 32'd0;
            stat_tx_bytes  <= 32'd0;
        end else begin
            case (state)
                ST_IDLE: begin
                    xgmii_txd <= IDLE_WORD;
                    xgmii_txc <= 8'hFF;
                    crc_reg   <= 32'hFFFF_FFFF;
                    byte_cnt  <= 16'd0;
                    if (s_axis_tvalid) begin
                        xgmii_txd <= PREAMBLE_WORD;
                        xgmii_txc <= 8'h01; // Lane 0 is Start (0xFB)
                        state     <= ST_PAYLOAD;
                    end
                end

                ST_PAYLOAD: begin
                    if (s_axis_tvalid) begin
                        crc_reg <= crc_next;
                        if (!s_axis_tlast) begin
                            xgmii_txd     <= s_axis_tdata;
                            xgmii_txc     <= 8'h00;
                            byte_cnt      <= byte_cnt + 16'd8;
                            stat_tx_bytes <= stat_tx_bytes + 32'd8;
                        end else if (byte_cnt + {12'd0, beat_bytes} < 16'd60) begin
                            // Need zero-padding to reach minimum 60-byte payload (64B w/ FCS)
                            xgmii_txd     <= padded_word;
                            xgmii_txc     <= 8'h00;
                            byte_cnt      <= byte_cnt + 16'd8;
                            stat_tx_bytes <= stat_tx_bytes + 32'd8;
                            state         <= ST_PAD;
                        end else begin
                            // End of frame >= 60 bytes: pack FCS + XGMII_TERM into current + optional tail beat
                            stat_tx_frames <= stat_tx_frames + 32'd1;
                            stat_tx_bytes  <= stat_tx_bytes + {28'd0, beat_bytes} + 32'd4;
                            case (beat_bytes)
                                4'd1: begin
                                    xgmii_txd <= {XGMII_IDLE, XGMII_IDLE, XGMII_TERM, fcs, padded_word[7:0]};
                                    xgmii_txc <= 8'b1110_0000;
                                    ifg_cnt   <= 2'd1;
                                    state     <= ST_IFG;
                                end
                                4'd2: begin
                                    xgmii_txd <= {XGMII_IDLE, XGMII_TERM, fcs, padded_word[15:0]};
                                    xgmii_txc <= 8'b1100_0000;
                                    ifg_cnt   <= 2'd1;
                                    state     <= ST_IFG;
                                end
                                4'd3: begin
                                    xgmii_txd <= {XGMII_TERM, fcs, padded_word[23:0]};
                                    xgmii_txc <= 8'b1000_0000;
                                    ifg_cnt   <= 2'd1;
                                    state     <= ST_IFG;
                                end
                                4'd4: begin
                                    xgmii_txd <= {fcs, padded_word[31:0]};
                                    xgmii_txc <= 8'b0000_0000;
                                    tail_data <= {{7{XGMII_IDLE}}, XGMII_TERM};
                                    tail_ctrl <= 8'b1111_1111;
                                    state     <= ST_FCS_TAIL;
                                end
                                4'd5: begin
                                    xgmii_txd <= {fcs[23:0], padded_word[39:0]};
                                    xgmii_txc <= 8'b0000_0000;
                                    tail_data <= {{6{XGMII_IDLE}}, XGMII_TERM, fcs[31:24]};
                                    tail_ctrl <= 8'b1111_1110;
                                    state     <= ST_FCS_TAIL;
                                end
                                4'd6: begin
                                    xgmii_txd <= {fcs[15:0], padded_word[47:0]};
                                    xgmii_txc <= 8'b0000_0000;
                                    tail_data <= {{5{XGMII_IDLE}}, XGMII_TERM, fcs[31:16]};
                                    tail_ctrl <= 8'b1111_1100;
                                    state     <= ST_FCS_TAIL;
                                end
                                4'd7: begin
                                    xgmii_txd <= {fcs[7:0], padded_word[55:0]};
                                    xgmii_txc <= 8'b0000_0000;
                                    tail_data <= {{4{XGMII_IDLE}}, XGMII_TERM, fcs[31:8]};
                                    tail_ctrl <= 8'b1111_1000;
                                    state     <= ST_FCS_TAIL;
                                end
                                default: begin // 8 bytes
                                    xgmii_txd <= padded_word;
                                    xgmii_txc <= 8'b0000_0000;
                                    tail_data <= {{3{XGMII_IDLE}}, XGMII_TERM, fcs};
                                    tail_ctrl <= 8'b1111_0000;
                                    state     <= ST_FCS_TAIL;
                                end
                            endcase
                        end
                    end else begin
                        // Underrun guard: emit XGMII Error (0xFE)
                        xgmii_txd <= {8{8'hFE}};
                        xgmii_txc <= 8'hFF;
                        state     <= ST_IFG;
                        ifg_cnt   <= 2'd2;
                    end
                end

                ST_PAD: begin
                    crc_reg <= crc_next;
                    if (byte_cnt + 16'd8 < 16'd60) begin
                        xgmii_txd     <= 64'd0;
                        xgmii_txc     <= 8'h00;
                        byte_cnt      <= byte_cnt + 16'd8;
                        stat_tx_bytes <= stat_tx_bytes + 32'd8;
                    end else begin
                        // Final pad beat: 60 % 8 == 4 -> 4 zero bytes + 4-byte FCS!
                        xgmii_txd      <= {fcs, 32'h0000_0000};
                        xgmii_txc      <= 8'h00;
                        tail_data      <= {{7{XGMII_IDLE}}, XGMII_TERM};
                        tail_ctrl      <= 8'hFF;
                        stat_tx_frames <= stat_tx_frames + 32'd1;
                        stat_tx_bytes  <= stat_tx_bytes + 32'd8;
                        state          <= ST_FCS_TAIL;
                    end
                end

                ST_FCS_TAIL: begin
                    xgmii_txd <= tail_data;
                    xgmii_txc <= tail_ctrl;
                    ifg_cnt   <= 2'd1;
                    state     <= ST_IFG;
                end

                ST_IFG: begin
                    xgmii_txd <= IDLE_WORD;
                    xgmii_txc <= 8'hFF;
                    if (ifg_cnt == 2'd0)
                        state <= ST_IDLE;
                    else
                        ifg_cnt <= ifg_cnt - 2'd1;
                end

                default: state <= ST_IDLE;
            endcase
        end
    end
endmodule
