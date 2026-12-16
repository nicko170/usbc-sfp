// OpenSFP-USB — Dual-Clock Gray-Code Asynchronous FIFO (ECP5 EBR BRAM-Friendly)
// MIT License — Zero Licensed IP.

`timescale 1ns/1ps

module async_fifo #(
    parameter integer DATA_W = 73, // 64 data + 8 keep + 1 last
    parameter integer ADDR_W = 9   // 512 entries (4 KB per FIFO; scales to 64 KB on ECP5)
) (
    input  wire              wr_clk,
    input  wire              wr_rst_n,
    input  wire              wr_en,
    input  wire [DATA_W-1:0] wr_data,
    output wire              wr_full,
    output wire [ADDR_W:0]   wr_level,

    input  wire              rd_clk,
    input  wire              rd_rst_n,
    input  wire              rd_en,
    output reg  [DATA_W-1:0] rd_data,
    output wire              rd_empty
);
    localparam integer DEPTH = (1 << ADDR_W);

    reg [DATA_W-1:0] mem [0:DEPTH-1];

    reg [ADDR_W:0] wr_bin, wr_gray;
    reg [ADDR_W:0] rd_bin, rd_gray;
    reg [ADDR_W:0] rd_gray_sync1, rd_gray_sync2;
    reg [ADDR_W:0] wr_gray_sync1, wr_gray_sync2;

    wire [ADDR_W:0] wr_bin_next  = wr_bin + ((wr_en && !wr_full) ? 1'b1 : 1'b0);
    wire [ADDR_W:0] wr_gray_next = (wr_bin_next >> 1) ^ wr_bin_next;

    wire [ADDR_W:0] rd_bin_next  = rd_bin + ((rd_en && !rd_empty) ? 1'b1 : 1'b0);
    wire [ADDR_W:0] rd_gray_next = (rd_bin_next >> 1) ^ rd_bin_next;

    // Full / empty flags in Gray domain
    assign wr_full  = (wr_gray == {~rd_gray_sync2[ADDR_W:ADDR_W-1], rd_gray_sync2[ADDR_W-2:0]});
    assign rd_empty = (rd_gray == wr_gray_sync2);

    // Gray-to-binary helper for approximate write-side fill level
    function [ADDR_W:0] gray2bin;
        input [ADDR_W:0] g;
        integer i;
        begin
            gray2bin[ADDR_W] = g[ADDR_W];
            for (i = ADDR_W - 1; i >= 0; i = i - 1)
                gray2bin[i] = gray2bin[i + 1] ^ g[i];
        end
    endfunction
    assign wr_level = wr_bin - gray2bin(rd_gray_sync2);

    // Dual-port Block RAM inference (maps directly to Lattice ECP5 DP16KD EBR!)
    always @(posedge wr_clk) begin
        if (wr_en && !wr_full)
            mem[wr_bin[ADDR_W-1:0]] <= wr_data;
    end

    always @(posedge rd_clk) begin
        if (rd_en && !rd_empty)
            rd_data <= mem[rd_bin[ADDR_W-1:0]];
    end

    // Write pointer domain
    always @(posedge wr_clk or negedge wr_rst_n) begin
        if (!wr_rst_n) begin
            wr_bin        <= 0;
            wr_gray       <= 0;
            rd_gray_sync1 <= 0;
            rd_gray_sync2 <= 0;
        end else begin
            wr_bin        <= wr_bin_next;
            wr_gray       <= wr_gray_next;
            rd_gray_sync1 <= rd_gray;
            rd_gray_sync2 <= rd_gray_sync1;
        end
    end

    // Read pointer domain
    always @(posedge rd_clk or negedge rd_rst_n) begin
        if (!rd_rst_n) begin
            rd_bin        <= 0;
            rd_gray       <= 0;
            wr_gray_sync1 <= 0;
            wr_gray_sync2 <= 0;
        end else begin
            rd_bin        <= rd_bin_next;
            rd_gray       <= rd_gray_next;
            wr_gray_sync1 <= wr_gray;
            wr_gray_sync2 <= wr_gray_sync1;
        end
    end
endmodule
