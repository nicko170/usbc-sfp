// NOTE: rev1 dimensions; rework for rev2 outline pending (rev2 uses GW5AT-15 + RP2040, no FX20/ECP5/TLK10232).
// OpenSFP-USB Rev 1.0 — CNC 6061-T6 Aluminum Heatsink Enclosure
// Fits 118.0 x 46.0 x 1.60 mm 6-layer PCB with direct thermal pad coupling
// to CYUSB4024 (FX20), LFE5UM5G-25F (ECP5), TLK10232 (10G PHY), and SFP+ Cage.
// License: CERN-OHL-S-2.0

$fn = 48;

pcb_w = 118.0;
pcb_h = 46.0;
pcb_t = 1.6;
wall  = 2.2;
clr   = 0.4;

enc_w = pcb_w + 2 * (wall + clr);  // 123.2 mm
enc_d = pcb_h + 2 * (wall + clr);  // 51.2 mm
bot_h = 6.5;
top_h = 14.5;
fin_count = 11;

module rounded_box(w, d, h, r=3.0) {
    linear_extrude(height=h)
        offset(r=r) offset(r=-r)
            square([w, d], center=true);
}

module bottom_shell() {
    difference() {
        rounded_box(enc_w, enc_d, bot_h, 3.0);
        // Inner PCB cavity
        translate([0, 0, 2.0])
            rounded_box(pcb_w + 2*clr, pcb_h + 2*clr, bot_h, 2.0);
        // Bottom-side component clearance pocket
        translate([0, 0, 1.2])
            cube([pcb_w - 6, pcb_h - 6, 1.5], center=true);
        // M2.5 countersunk screw holes matching PCB (4.5,4.5), (4.5,41.5), (113.5,4.5), (113.5,41.5)
        for (sx = [-54.5, 54.5])
            for (sy = [-18.5, 18.5]) {
                translate([sx, sy, -0.1]) cylinder(d=2.8, h=bot_h + 1);
                translate([sx, sy, -0.1]) cylinder(d1=5.2, d2=2.8, h=1.8);
            }
    }
    // 4x M2.5 PCB mounting standoffs
    for (sx = [-54.5, 54.5])
        for (sy = [-18.5, 18.5])
            difference() {
                translate([sx, sy, 2.0]) cylinder(d=5.5, h=2.0);
                translate([sx, sy, 1.9]) cylinder(d=2.8, h=2.5);
            }
}

module top_heatsink_lid() {
    difference() {
        union() {
            rounded_box(enc_w, enc_d, top_h, 3.0);
        }
        // Main interior cavity above PCB
        translate([0, 0, -0.1])
            rounded_box(pcb_w + 2*clr, pcb_h + 2*clr, top_h - 3.6, 2.0);
        // Longitudinal CNC cooling fins along top face
        for (i = [0 : fin_count - 1]) {
            fy = -enc_d/2 + 4.5 + i * ((enc_d - 9.0) / (fin_count - 1));
            translate([0, fy, top_h - 1.8])
                cube([enc_w - 8.0, 1.6, 2.4], center=true);
        }
        // Left bezel: USB-C receptacle opening (X = -enc_w/2)
        translate([-enc_w/2 + 1.0, 0, 3.2])
            cube([5.0, 10.0, 4.2], center=true);
        // Right bezel: SFP+ optical cage opening (X = +enc_w/2, 14.8 x 9.8 mm)
        translate([enc_w/2 - 1.0, 0, 5.2])
            cube([5.0, 15.2, 10.2], center=true);
        // 4x Light-pipe holes for status LEDs flanking SFP+ bezel
        for (ly = [-10.8, -7.3, 7.3, 10.8])
            translate([enc_w/2 - 1.0, ly, 3.5])
                rotate([0, 90, 0]) cylinder(d=2.0, h=6.0, center=true);
    }
    // Internal thermal bosses (coupling via 1.5mm 6W/mK silicone pads to FX20, ECP5, TLK10232)
    // FX20 at PCB X=22.5 -> centered X = -25.5
    translate([-25.5, 0, top_h - 9.0]) cube([10.5, 10.5, 6.0], center=true);
    // ECP5-5G at PCB X=44.0 -> centered X = -4.0
    translate([-4.0, 0, top_h - 8.8]) cube([17.5, 17.5, 5.6], center=true);
    // TLK10232 at PCB X=66.0 -> centered X = +18.0
    translate([18.0, 0, top_h - 8.9]) cube([13.5, 13.5, 5.8], center=true);
    // Threaded M2.5 corner bosses
    for (sx = [-44.0, 44.0])
        for (sy = [-18.0, 18.0])
            difference() {
                translate([sx, sy, 0]) cylinder(d=5.8, h=top_h - 3.0);
                translate([sx, sy, -0.1]) cylinder(d=2.1, h=8.0); // tap M2.5
            }
}

// Render assembled (exploded vertically by 22mm for inspection)
bottom_shell();
translate([0, 0, 22]) top_heatsink_lid();
