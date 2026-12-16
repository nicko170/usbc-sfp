// OpenSFP-USB — 32-Bit WideLink GPIF III Slave FIFO Packet Bridge (FX20 <-> FPGA)
// Framing header (32-bit word 0):
//   [31:16] Magic = 16'hA55A
//   [15:14] Flags (bit 15 = RX CRC error, bit 14 = reserved)
//   [13:0]  Payload length in bytes (1..9216)
// Followed by ceil(length/4) 32-bit little-endian data words.
// Bridges cleanly between FX20 32-bit GPIF III bus and 64-bit 10GbE AXI-Stream FIFOs.
// MIT License — Zero Licensed IP.

`timescale 1ns/1ps

module gpif3_bridge (
    input  wire        gpif_clk,       // 160 MHz RX / 80 MHz TX WideLink clock
    input  wire        rst_n,

    // FX20 GPIF III 32-bit Bidirectional Interface (split in/out/oe for clean synthesis & sim)
    input  wire [31:0] gpif_dq_in,
    output reg  [31:0] gpif_dq_out,
    output reg         gpif_dq_oe,     // 1 = FPGA driving bus (RX -> FX20), 0 = FX20 driving (TX -> FPGA)
    input  wire        gpif_slwr_n,    // Active-low write strobe from FX20 (TX -> FPGA)
    input  wire        gpif_slrd_n,    // Active-low read strobe from FX20 (RX -> FX20)
    input  wire        gpif_sloe_n,    // Active-low output enable from FX20
    output wire        gpif_flag_tx_rdy, // 1 = TX FIFO can accept a frame
    output wire        gpif_flag_rx_rdy, // 1 = RX FIFO has data ready for FX20

    // TX AXI-Stream Output (64-bit -> TX Async FIFO -> 10GbE MAC TX)
    output reg  [63:0] m_tx_tdata,
    output reg  [7:0]  m_tx_tkeep,
    output reg         m_tx_tvalid,
    output reg         m_tx_tlast,
    input  wire        m_tx_tready,

    // RX AXI-Stream Input (64-bit <- RX Async FIFO <- 10GbE MAC RX)
    input  wire [63:0] s_rx_tdata,
    input  wire [7:0]  s_rx_tkeep,
    input  wire        s_rx_tvalid,
    input  wire        s_rx_tlast,
    input  wire        s_rx_tuser_err,
    output reg         s_rx_tready
);
    localparam [15:0] FRAME_MAGIC = 16'hA55A;

    assign gpif_flag_tx_rdy = m_tx_tready;
    assign gpif_flag_rx_rdy = s_rx_tvalid || rx_hi_valid;

    // -----------------------------------------------------------------------
    // TX Path: 32-bit GPIF III writes from FX20 -> 64-bit AXI-Stream TX MAC
    // -----------------------------------------------------------------------
    reg        tx_active;
    reg [13:0] tx_rem_bytes;
    reg        tx_has_lo;
    reg [31:0] tx_lo_word;

    function [7:0] bytes_to_keep;
        input [3:0] n;
        begin
            case (n)
                4'd1: bytes_to_keep = 8'b0000_0001;
                4'd2: bytes_to_keep = 8'b0000_0011;
                4'd3: bytes_to_keep = 8'b0000_0111;
                4'd4: bytes_to_keep = 8'b0000_1111;
                4'd5: bytes_to_keep = 8'b0001_1111;
                4'd6: bytes_to_keep = 8'b0011_1111;
                4'd7: bytes_to_keep = 8'b0111_1111;
                default: bytes_to_keep = 8'b1111_1111;
            endcase
        end
    endfunction

    always @(posedge gpif_clk or negedge rst_n) begin
        if (!rst_n) begin
            tx_active    <= 1'b0;
            tx_rem_bytes <= 14'd0;
            tx_has_lo    <= 1'b0;
            tx_lo_word   <= 32'd0;
            m_tx_tdata   <= 64'd0;
            m_tx_tkeep   <= 8'd0;
            m_tx_tvalid  <= 1'b0;
            m_tx_tlast   <= 1'b0;
        end else begin
            m_tx_tvalid <= 1'b0;
            m_tx_tlast  <= 1'b0;

            if (!gpif_slwr_n && m_tx_tready) begin
                if (!tx_active) begin
                    // Expect 32-bit magic + length header word
                    if (gpif_dq_in[31:16] == FRAME_MAGIC && gpif_dq_in[13:0] != 14'd0) begin
                        tx_active    <= 1'b1;
                        tx_rem_bytes <= gpif_dq_in[13:0];
                        tx_has_lo    <= 1'b0;
                    end
                end else begin
                    if (!tx_has_lo) begin
                        if (tx_rem_bytes <= 14'd4) begin
                            // Final 1..4 bytes in lower half of 64-bit beat
                            m_tx_tdata  <= {32'd0, gpif_dq_in};
                            m_tx_tkeep  <= bytes_to_keep(tx_rem_bytes[3:0]);
                            m_tx_tvalid <= 1'b1;
                            m_tx_tlast  <= 1'b1;
                            tx_active   <= 1'b0;
                            tx_rem_bytes<= 14'd0;
                        end else begin
                            tx_lo_word   <= gpif_dq_in;
                            tx_has_lo    <= 1'b1;
                            tx_rem_bytes <= tx_rem_bytes - 14'd4;
                        end
                    end else begin
                        // Complete 64-bit beat
                        m_tx_tdata  <= {gpif_dq_in, tx_lo_word};
                        m_tx_tvalid <= 1'b1;
                        tx_has_lo   <= 1'b0;
                        if (tx_rem_bytes <= 14'd4) begin
                            m_tx_tkeep   <= bytes_to_keep(tx_rem_bytes[3:0] + 4'd4);
                            m_tx_tlast   <= 1'b1;
                            tx_active    <= 1'b0;
                            tx_rem_bytes <= 14'd0;
                        end else begin
                            m_tx_tkeep   <= 8'hFF;
                            m_tx_tlast   <= 1'b0;
                            tx_rem_bytes <= tx_rem_bytes - 14'd4;
                        end
                    end
                end
            end
        end
    end

    // -----------------------------------------------------------------------
    // RX Path: 64-bit AXI-Stream RX MAC -> 32-bit GPIF III reads by FX20
    // -----------------------------------------------------------------------
    reg        rx_hi_valid;
    reg [31:0] rx_hi_word;
    reg        rx_hi_last;

    always @(*) begin
        gpif_dq_oe  = !gpif_sloe_n;
        s_rx_tready = (!gpif_slrd_n) && (!rx_hi_valid) && s_rx_tvalid;
    end

    always @(posedge gpif_clk or negedge rst_n) begin
        if (!rst_n) begin
            gpif_dq_out <= 32'd0;
            rx_hi_valid <= 1'b0;
            rx_hi_word  <= 32'd0;
            rx_hi_last  <= 1'b0;
        end else begin
            if (!gpif_slrd_n) begin
                if (rx_hi_valid) begin
                    gpif_dq_out <= rx_hi_word;
                    rx_hi_valid <= 1'b0;
                end else if (s_rx_tvalid) begin
                    gpif_dq_out <= s_rx_tdata[31:0];
                    // If upper 32 bits carry valid bytes, stage them for next 32-bit read
                    if (|s_rx_tkeep[7:4]) begin
                        rx_hi_valid <= 1'b1;
                        rx_hi_word  <= s_rx_tdata[63:32];
                        rx_hi_last  <= s_rx_tlast;
                    end
                end
            end
        end
    end
endmodule
