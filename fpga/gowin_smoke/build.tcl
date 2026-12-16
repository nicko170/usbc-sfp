# gw_sh build.tcl <part> <device_version> <outdir> <srcdir>
# Headless synth + P&R + bitstream for the blinky smoke test.
lassign $argv part devver outdir srcdir
puts "SMOKE: part=$part device_version=$devver outdir=$outdir"
create_project -name blinky -dir $outdir -pn $part -device_version $devver -force
add_file $srcdir/blinky.v
add_file $srcdir/blinky.cst
add_file $srcdir/blinky.sdc
set_option -top_module blinky
set_option -output_base_name blinky
set_option -verilog_std v2001
set_option -use_mspi_as_gpio 1
set_option -use_sspi_as_gpio 1
set_option -bit_compress 0
puts "SMOKE: run syn"
run syn
puts "SMOKE: run pnr"
run pnr
puts "SMOKE: done"
