// OpenSFP-USB — IEEE 802.3 Ethernet CRC-32 (LSB-first, Poly 0xEDB88320)
// Pure combinational helper supporting 1..8 valid bytes per 64-bit beat.
// Zero licensed IP cores — MIT License.

`timescale 1ns/1ps

module crc32_eth_step (
    input  wire [31:0] crc_in,
    input  wire [63:0] data_in,
    input  wire [3:0]  num_bytes, // 1..8 valid bytes (LSB-first: data_in[7:0] first)
    output reg  [31:0] crc_out
);
    function [31:0] crc32_byte;
        input [31:0] c;
        input [7:0]  d;
        integer b;
        reg [31:0] tmp;
        begin
            tmp = c ^ {24'h0, d};
            for (b = 0; b < 8; b = b + 1) begin
                if (tmp[0])
                    tmp = (tmp >> 1) ^ 32'hEDB88320;
                else
                    tmp = (tmp >> 1);
            end
            crc32_byte = tmp;
        end
    endfunction

    integer i;
    reg [31:0] c;
    always @(*) begin
        c = crc_in;
        for (i = 0; i < 8; i = i + 1) begin
            if (i < num_bytes)
                c = crc32_byte(c, data_in[i*8 +: 8]);
        end
        crc_out = c;
    end
endmodule
