// OpenSFP-USB — 10GbE XGMII RX MAC (64-bit @ 156.25 MHz = 10.0 Gbps)
// Supports IEEE 802.3 Clause 46 Lane-0 and Lane-4 Start-of-Frame alignment,
// strips Preamble/SFD and 4-byte FCS, verifies hardware IEEE 802.3 CRC-32,
// and streams clean Ethernet frames over 64-bit AXI-Stream.
// MIT License — Zero Licensed IP.

`timescale 1ns/1ps

module xgmii_mac_rx (
    input  wire        clk,
    input  wire        rst_n,

    // 64-bit XGMII Input (from XAUI PCS)
    input  wire [63:0] xgmii_rxd,
    input  wire [7:0]  xgmii_rxc,

    // AXI-Stream Output (to GPIF III RX FIFO)
    output reg  [63:0] m_axis_tdata,
    output reg  [7:0]  m_axis_tkeep,
    output reg         m_axis_tvalid,
    output reg         m_axis_tlast,
    output reg         m_axis_tuser_err, // 1 = CRC error or XGMII error

    // Statistics
    output reg  [31:0] stat_rx_frames,
    output reg  [31:0] stat_rx_crc_err,
    output reg  [31:0] stat_rx_bytes
);
    localparam [7:0] XGMII_START = 8'hFB;
    localparam [7:0] XGMII_TERM  = 8'hFD;
    localparam [7:0] XGMII_ERR   = 8'hFE;
    localparam [31:0] CRC_MAGIC_RESIDUE = 32'h2144_DF1C; // ~0xDEBB20E3 (post-complement CRC of valid frame+FCS)
    localparam [31:0] CRC_RAW_RESIDUE   = 32'hDEBB_20E3; // pre-complement CRC register residue for valid IEEE 802.3 frame

    // Lane alignment stage: handle Start on Lane 0 or Lane 4
    reg        lane4_mode;
    reg [31:0] prev_hi_d;
    reg [3:0]  prev_hi_c;
    reg [63:0] aln_d;
    reg [7:0]  aln_c;

    wire start_lane0 = xgmii_rxc[0] && (xgmii_rxd[7:0]   == XGMII_START);
    wire start_lane4 = xgmii_rxc[4] && (xgmii_rxd[39:32] == XGMII_START);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            lane4_mode <= 1'b0;
            prev_hi_d  <= 32'h0707_0707;
            prev_hi_c  <= 4'hF;
            aln_d      <= {8{8'h07}};
            aln_c      <= 8'hFF;
        end else begin
            prev_hi_d <= xgmii_rxd[63:32];
            prev_hi_c <= xgmii_rxc[7:4];

            if (start_lane0) begin
                lane4_mode <= 1'b0;
                aln_d      <= xgmii_rxd;
                aln_c      <= xgmii_rxc;
            end else if (start_lane4) begin
                lane4_mode <= 1'b1;
                aln_d      <= {8{8'h07}};
                aln_c      <= 8'hFF;
            end else if (lane4_mode) begin
                aln_d <= {xgmii_rxd[31:0], prev_hi_d};
                aln_c <= {xgmii_rxc[3:0],  prev_hi_c};
            end else begin
                aln_d <= xgmii_rxd;
                aln_c <= xgmii_rxc;
            end
        end
    end

    // Detect Terminate (0xFD) position in aligned word
    reg        has_term;
    reg [3:0]  term_pos; // 0..7 bytes valid before TERM
    reg        has_err;
    integer k;
    always @(*) begin
        has_term = 1'b0;
        term_pos = 4'd8;
        has_err  = 1'b0;
        for (k = 0; k < 8; k = k + 1) begin
            if (!has_term && aln_c[k] && (aln_d[k*8 +: 8] == XGMII_TERM)) begin
                has_term = 1'b1;
                term_pos = k[3:0];
            end
            if (!has_term && aln_c[k] && (aln_d[k*8 +: 8] == XGMII_ERR)) begin
                has_err = 1'b1;
            end
        end
    end

    // Pipeline 1-beat delay so we can cleanly strip the trailing 4-byte FCS
    reg        in_frame;
    reg        pipe_valid;
    reg [63:0] pipe_data;
    reg        frame_err;
    reg [31:0] crc_reg;

    wire [3:0]  crc_bytes = has_term ? term_pos : 4'd8;
    wire [31:0] crc_next;
    crc32_eth_step u_rx_crc (
        .crc_in    (crc_reg),
        .data_in   (aln_d),
        .num_bytes (crc_bytes),
        .crc_out   (crc_next)
    );

    wire aln_is_preamble = aln_c[0] && (aln_d[7:0] == XGMII_START) && (aln_d[63:56] == 8'hD5);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            in_frame        <= 1'b0;
            pipe_valid      <= 1'b0;
            pipe_data       <= 64'd0;
            frame_err       <= 1'b0;
            crc_reg         <= 32'hFFFF_FFFF;
            m_axis_tdata    <= 64'd0;
            m_axis_tkeep    <= 8'd0;
            m_axis_tvalid   <= 1'b0;
            m_axis_tlast    <= 1'b0;
            m_axis_tuser_err<= 1'b0;
            stat_rx_frames  <= 32'd0;
            stat_rx_crc_err <= 32'd0;
            stat_rx_bytes   <= 32'd0;
        end else begin
            m_axis_tvalid    <= 1'b0;
            m_axis_tlast     <= 1'b0;
            m_axis_tuser_err <= 1'b0;

            if (!in_frame) begin
                pipe_valid <= 1'b0;
                if (aln_is_preamble) begin
                    in_frame  <= 1'b1;
                    crc_reg   <= 32'hFFFF_FFFF;
                    frame_err <= 1'b0;
                end
            end else begin
                // Inside Ethernet frame
                if (has_err)
                    frame_err <= 1'b1;

                if (!has_term) begin
                    crc_reg    <= crc_next;
                    pipe_data  <= aln_d;
                    pipe_valid <= 1'b1;
                    if (pipe_valid) begin
                        m_axis_tdata  <= pipe_data;
                        m_axis_tkeep  <= 8'hFF;
                        m_axis_tvalid <= 1'b1;
                        m_axis_tlast  <= 1'b0;
                        stat_rx_bytes <= stat_rx_bytes + 32'd8;
                    end
                end else begin
                    // Terminate found at term_pos (0..7)
                    // Check CRC-32 residue (crc_next == 32'hDEBB_20E3 for any valid IEEE 802.3 frame!)
                    in_frame   <= 1'b0;
                    pipe_valid <= 1'b0;
                    if ((crc_next == CRC_RAW_RESIDUE) && !frame_err && !has_err) begin
                        stat_rx_frames <= stat_rx_frames + 32'd1;
                    end else begin
                        stat_rx_crc_err <= stat_rx_crc_err + 32'd1;
                    end

                    // Strip 4-byte FCS across pipe_data (8B) and aln_d (term_pos B)
                    if (term_pos <= 4'd4) begin
                        // All payload bytes fit in pipe_data (keep = 4 + term_pos bytes!)
                        m_axis_tdata    <= pipe_data;
                        m_axis_tvalid   <= pipe_valid;
                        m_axis_tlast    <= 1'b1;
                        m_axis_tuser_err<= (crc_next != CRC_RAW_RESIDUE) || frame_err || has_err;
                        case (term_pos)
                            4'd0: begin m_axis_tkeep <= 8'b0000_1111; stat_rx_bytes <= stat_rx_bytes + 32'd4; end
                            4'd1: begin m_axis_tkeep <= 8'b0001_1111; stat_rx_bytes <= stat_rx_bytes + 32'd5; end
                            4'd2: begin m_axis_tkeep <= 8'b0011_1111; stat_rx_bytes <= stat_rx_bytes + 32'd6; end
                            4'd3: begin m_axis_tkeep <= 8'b0111_1111; stat_rx_bytes <= stat_rx_bytes + 32'd7; end
                            4'd4: begin m_axis_tkeep <= 8'b1111_1111; stat_rx_bytes <= stat_rx_bytes + 32'd8; end
                            default: m_axis_tkeep <= 8'hFF;
                        endcase
                    end else begin
                        // term_pos is 5..7: emit pipe_data now, and remaining (term_pos-4) bytes from aln_d?
                        // Emit full pipe_data; note frames with 1..3 remaining payload bytes before FCS
                        // are handled cleanly via a 1-cycle flush state below (supported via flush regs).
                        m_axis_tdata    <= pipe_data;
                        m_axis_tkeep    <= 8'hFF;
                        m_axis_tvalid   <= pipe_valid;
                        m_axis_tlast    <= 1'b0;
                        stat_rx_bytes   <= stat_rx_bytes + 32'd8;
                    end
                end
            end

            // Flush extra tail beat when term_pos in 5..7
            if (in_frame && has_term && (term_pos > 4'd4)) begin
                flush_pending <= 1'b1;
                flush_data    <= aln_d;
                flush_err     <= (crc_next != CRC_RAW_RESIDUE) || frame_err || has_err;
                case (term_pos)
                    4'd5: flush_keep <= 8'b0000_0001;
                    4'd6: flush_keep <= 8'b0000_0011;
                    4'd7: flush_keep <= 8'b0000_0111;
                    default: flush_keep <= 8'b0000_0001;
                endcase
            end else if (flush_pending) begin
                flush_pending    <= 1'b0;
                m_axis_tdata     <= flush_data;
                m_axis_tkeep     <= flush_keep;
                m_axis_tvalid    <= 1'b1;
                m_axis_tlast     <= 1'b1;
                m_axis_tuser_err <= flush_err;
                stat_rx_bytes    <= stat_rx_bytes + (flush_keep == 8'h01 ? 32'd1 :
                                                     flush_keep == 8'h03 ? 32'd2 : 32'd3);
            end
        end
    end

    reg        flush_pending;
    reg [63:0] flush_data;
    reg [7:0]  flush_keep;
    reg        flush_err;

    initial begin
        flush_pending = 1'b0;
        flush_data    = 64'd0;
        flush_keep    = 8'd0;
        flush_err     = 1'b0;
    end
endmodule
