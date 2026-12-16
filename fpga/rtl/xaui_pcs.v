// OpenSFP-USB — IEEE 802.3 Clause 48 4-Lane XAUI PCS
// Bridges 64-bit XGMII @ 156.25 MHz <-> 4x 16-bit SERDES Parallel Lanes
// (Lattice ECP5-5G DCUA0 + DCUA1 running 4x 3.125 Gbps 8b/10b to TI TLK10232).
// Implements:
//   - TX: XGMII-to-XAUI code translation + LFSR-randomized ||A||/||K||/||R|| idle insertion
//   - RX: 4-lane ||A|| (K28.3) multi-lane deskew buffer (compensates up to 7 cycles skew)
//         + XAUI-to-XGMII decoding + link alignment status.
// MIT License — Zero Licensed IP.

`timescale 1ns/1ps

module xaui_pcs (
    input  wire        clk,            // 156.25 MHz shared SERDES word clock
    input  wire        rst_n,

    // XGMII TX (from MAC)
    input  wire [63:0] xgmii_txd,
    input  wire [7:0]  xgmii_txc,

    // XGMII RX (to MAC)
    output reg  [63:0] xgmii_rxd,
    output reg  [7:0]  xgmii_rxc,

    // 4-Lane SERDES Parallel TX (2 bytes + 2 k-char flags per lane @ 156.25 MHz = 3.125 Gbps/lane)
    output reg  [63:0] serdes_tx_data, // lane L bytes: {hi_byte, lo_byte} -> lane L gets [L*16 +: 16]
    output reg  [7:0]  serdes_tx_k,    // lane L k-flags: [L*2 +: 2]

    // 4-Lane SERDES Parallel RX (from ECP5 DCUA0/DCUA1 8b/10b decoders)
    input  wire [63:0] serdes_rx_data,
    input  wire [7:0]  serdes_rx_k,
    input  wire [3:0]  serdes_rx_sync, // Per-lane comma (K28.5) lock from DCUA

    // Status
    output reg         xaui_aligned,
    output reg  [3:0]  lane_align_err
);
    // IEEE 802.3 Clause 48 Special Control Characters (8b/10b unencoded)
    localparam [7:0] K28_0_R   = 8'h1C; // ||R|| Skip / Random Idle
    localparam [7:0] K28_3_A   = 8'h7C; // ||A|| Lane Alignment Column
    localparam [7:0] K28_5_K   = 8'hBC; // ||K|| Comma / Sync Column
    localparam [7:0] K27_7_S   = 8'hFB; // Start of Packet (/S/)
    localparam [7:0] K29_7_T   = 8'hFD; // Terminate (/T/)
    localparam [7:0] K30_7_E   = 8'hFE; // Error (/E/)

    localparam [7:0] XGMII_IDLE  = 8'h07;
    localparam [7:0] XGMII_START = 8'hFB;
    localparam [7:0] XGMII_TERM  = 8'hFD;
    localparam [7:0] XGMII_ERR   = 8'hFE;

    // -----------------------------------------------------------------------
    // TX Path: XGMII (2 columns/cycle) -> 4-Lane XAUI with ||A||/||K||/||R||
    // -----------------------------------------------------------------------
    reg [6:0] lfsr;
    reg [4:0] align_cnt;
    wire      emit_align_col0 = (align_cnt == 5'd0);
    wire [7:0] idle_char_col0 = emit_align_col0 ? K28_3_A : (lfsr[0] ? K28_5_K : K28_0_R);
    wire [7:0] idle_char_col1 = lfsr[1] ? K28_5_K : K28_0_R;

    function [8:0] enc_xaui_byte; // {is_k, byte}
        input [7:0] d;
        input       c;
        input [7:0] idle_sub;
        begin
            if (!c) begin
                enc_xaui_byte = {1'b0, d};
            end else begin
                case (d)
                    XGMII_IDLE:  enc_xaui_byte = {1'b1, idle_sub};
                    XGMII_START: enc_xaui_byte = {1'b1, K27_7_S};
                    XGMII_TERM:  enc_xaui_byte = {1'b1, K29_7_T};
                    default:     enc_xaui_byte = {1'b1, K30_7_E};
                endcase
            end
        end
    endfunction

    integer l;
    reg [8:0] enc0, enc1;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            lfsr           <= 7'h5A;
            align_cnt      <= 5'd0;
            serdes_tx_data <= {8{K28_5_K}};
            serdes_tx_k    <= 8'hFF;
        end else begin
            lfsr      <= {lfsr[5:0], lfsr[6] ^ lfsr[5]};
            align_cnt <= (align_cnt == 5'd19) ? 5'd0 : (align_cnt + 5'd1);

            // Column 0 = XGMII lanes 0..3 -> lo byte of SERDES lanes 0..3
            // Column 1 = XGMII lanes 4..7 -> hi byte of SERDES lanes 0..3
            for (l = 0; l < 4; l = l + 1) begin
                enc0 = enc_xaui_byte(xgmii_txd[l*8 +: 8],      xgmii_txc[l],     idle_char_col0);
                enc1 = enc_xaui_byte(xgmii_txd[(l+4)*8 +: 8],  xgmii_txc[l + 4], idle_char_col1);
                serdes_tx_data[l*16 +: 8]     <= enc0[7:0];
                serdes_tx_data[l*16 + 8 +: 8] <= enc1[7:0];
                serdes_tx_k[l*2]              <= enc0[8];
                serdes_tx_k[l*2 + 1]          <= enc1[8];
            end
        end
    end

    // -----------------------------------------------------------------------
    // RX Path: 4-Lane Deskew Elastic Buffer + XAUI -> XGMII Decoder
    // -----------------------------------------------------------------------
    // Per-lane 8-deep shift register to compensate up to 7 cycles of inter-lane skew
    reg [15:0] lane_pipe_d [0:3][0:7];
    reg [1:0]  lane_pipe_k [0:3][0:7];
    reg [2:0]  lane_tap    [0:3];
    reg [3:0]  a_seen;
    reg [2:0]  a_pos       [0:3];

    integer li, ti;
    reg [3:0]  a_now;
    reg [3:0]  a_in_pipe;

    // Helper: decode single XAUI byte back to XGMII {ctrl, data}
    function [8:0] dec_xaui_byte;
        input [7:0] d;
        input       k;
        begin
            if (!k) begin
                dec_xaui_byte = {1'b0, d};
            end else begin
                case (d)
                    K28_0_R, K28_3_A, K28_5_K: dec_xaui_byte = {1'b1, XGMII_IDLE};
                    K27_7_S:                   dec_xaui_byte = {1'b1, XGMII_START};
                    K29_7_T:                   dec_xaui_byte = {1'b1, XGMII_TERM};
                    default:                   dec_xaui_byte = {1'b1, XGMII_ERR};
                endcase
            end
        end
    endfunction

    reg [8:0] dec0, dec1;
    reg [15:0] sel_d;
    reg [1:0]  sel_k;
    reg        all_a_found;
    reg [2:0]  found_idx [0:3];
    reg [3:0]  found_lane;

    // Combinational search for ||A|| (K28.3) in each lane's deskew pipe
    always @(*) begin
        for (li = 0; li < 4; li = li + 1) begin
            found_lane[li] = 1'b0;
            found_idx[li]  = 3'd0;
            for (ti = 0; ti < 8; ti = ti + 1) begin
                if (!found_lane[li] && lane_pipe_k[li][ti][0] && (lane_pipe_d[li][ti][7:0] == K28_3_A)) begin
                    found_lane[li] = 1'b1;
                    found_idx[li]  = ti[2:0];
                end
            end
        end
        all_a_found = (&found_lane) && (&serdes_rx_sync);
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            xaui_aligned   <= 1'b0;
            lane_align_err <= 4'h0;
            xgmii_rxd      <= {8{XGMII_IDLE}};
            xgmii_rxc      <= 8'hFF;
            for (li = 0; li < 4; li = li + 1) begin
                lane_tap[li] <= 3'd0;
                for (ti = 0; ti < 8; ti = ti + 1) begin
                    lane_pipe_d[li][ti] <= {2{K28_5_K}};
                    lane_pipe_k[li][ti] <= 2'b11;
                end
            end
        end else begin
            // Shift new SERDES data into all 4 lane delay pipes
            for (li = 0; li < 4; li = li + 1) begin
                lane_pipe_d[li][0] <= serdes_rx_data[li*16 +: 16];
                lane_pipe_k[li][0] <= serdes_rx_k[li*2 +: 2];
                for (ti = 1; ti < 8; ti = ti + 1) begin
                    lane_pipe_d[li][ti] <= lane_pipe_d[li][ti - 1];
                    lane_pipe_k[li][ti] <= lane_pipe_k[li][ti - 1];
                end
            end

            // Lock deskew tap offsets as soon as ||A|| is present across all 4 pipes simultaneously
            if (!(&serdes_rx_sync)) begin
                xaui_aligned <= 1'b0;
            end else if (!xaui_aligned && all_a_found) begin
                for (li = 0; li < 4; li = li + 1)
                    lane_tap[li] <= found_idx[li];
                xaui_aligned   <= 1'b1;
                lane_align_err <= 4'h0;
            end

            // Emit deskewed 64-bit XGMII output
            if (!xaui_aligned) begin
                xgmii_rxd <= {8{XGMII_IDLE}};
                xgmii_rxc <= 8'hFF;
            end else begin
                for (li = 0; li < 4; li = li + 1) begin
                    sel_d = lane_pipe_d[li][lane_tap[li]];
                    sel_k = lane_pipe_k[li][lane_tap[li]];
                    dec0  = dec_xaui_byte(sel_d[7:0],  sel_k[0]);
                    dec1  = dec_xaui_byte(sel_d[15:8], sel_k[1]);
                    xgmii_rxd[li*8 +: 8]     <= dec0[7:0];
                    xgmii_rxd[(li+4)*8 +: 8] <= dec1[7:0];
                    xgmii_rxc[li]            <= dec0[8];
                    xgmii_rxc[li + 4]        <= dec1[8];
                end
            end
        end
    end
endmodule
