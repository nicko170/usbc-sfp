// Trivial Gowin toolchain smoke test: divide an external clock down to ~1 Hz on an LED.
module blinky (
    input  wire clk,   // any GCLK-capable pin
    output wire led
);
    reg [25:0] cnt = 26'd0;
    always @(posedge clk) cnt <= cnt + 26'd1;
    assign led = cnt[25];
endmodule
