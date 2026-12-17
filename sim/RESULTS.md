# cdc_ncm kernel harness: results

Run: `make -C sim kernel-test` on 2026-12-17, Linux 6.1.0-53-amd64 (Debian 12, `vhci-hcd`, `cdc_ncm` of
this kernel), Verilator 5.006, gateware at commit 658e34a (rev2/ncm-kernel): 15 passed
(vhci smoke + 14 cdc_ncm tests) in ~2 min, 0 protocol/NTB/FCS violations.

The DUT is the product `USB3DeviceCore` minus its Link Layer + CDC-NCM + 10GBASE-R frame engines
(`fpga/rev2/sim/ncm_usb_top.py`), sys 125 MHz / eth 156.25 MHz simulated at ~240k sys cycles/s:
throughput numbers are simulation speed (~0.2 % of real time), not product speed (the product
model gives 3.44/3.43 Gb/s, `fpga/rev2/test/test_throughput.py`).

Counters to read with care: `ev.eth_rx_drops` are whole frames the RX ring dropped while the
partner offered UDP at 20 Mb/s to a 7 Mb/s simulation (the frame-drop FIFO policy); the
`ev.ncm_bad_ntb` count (1 here) is OUT transfers the host cancelled mid-NTB (if down/unplug under load: the rest of
the NTB is lost, as with an xHCI); `ev.eth_rx_errors` 2 are the deliberate 1614-byte oversize frames.

## dmesg (attach)

```
[6855156.675114] vhci_hcd vhci_hcd.0: pdev(0) rhport(0) sockfd(17)
[6855156.679617] vhci_hcd vhci_hcd.0: devid(65538) speed(5) speed_str(super-speed)
[6855156.684635] vhci_hcd vhci_hcd.0: Device attached
[6855156.950642] usb 10-1: SetAddress Request (69) to port 0
[6855156.955821] usb 10-1: new SuperSpeed USB device number 69 using vhci_hcd
[6855156.988806] usb 10-1: LPM exit latency is zeroed, disabling LPM.
[6855157.002855] usb 10-1: New USB device found, idVendor=1209, idProduct=f1be, bcdDevice= 1.00
[6855157.009584] usb 10-1: New USB device strings: Mfr=1, Product=2, SerialNumber=3
[6855157.015708] usb 10-1: Product: OpenSFP-USB NCM
[6855157.020142] usb 10-1: Manufacturer: OpenSFP
[6855157.024328] usb 10-1: SerialNumber: E6614103E7452D2F
[6855157.057976] cdc_ncm 10-1:1.0: MAC-Address: 02:03:e7:45:2d:2f
[6855157.060987] cdc_ncm 10-1:1.0 usb0: register 'cdc_ncm' at usb-vhci_hcd.0-1, CDC NCM (NO ZLP), 02:03:e7:45:2d:2f
[6855157.076516] cdc_ncm 10-1:1.0 enx0203e7452d2f: renamed from usb0
```

## ip -d link (netns osfp-host)

```
14988: enx0203e7452d2f: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP mode DEFAULT group default qlen 1000
    link/ether 02:03:e7:45:2d:2f brd ff:ff:ff:ff:ff:ff promiscuity 0  allmulti 0 minmtu 0 maxmtu 1500 addrgenmode eui64 numtxqueues 1 numrxqueues 1 gso_max_size 65536 gso_max_segs 65535 tso_max_size 65536 tso_max_segs 65535 gro_max_size 65536 parentbus usb parentdev 10-1:1.0
```

## ethtool -i

```
driver: cdc_ncm
version: 6.1.0-53-amd64
firmware-version: CDC NCM (NO ZLP)
expansion-rom-version: 
bus-info: usb-vhci_hcd.0-1
supports-statistics: yes
supports-test: no
supports-eeprom-access: no
supports-register-dump: no
supports-priv-flags: no
```

## cdc_ncm sysfs after bind

```
cdc_ncm.bmNtbFormatsSupported = 0x0001
cdc_ncm.dwNtbInMaxSize = 16384
cdc_ncm.dwNtbOutMaxSize = 8192
cdc_ncm.min_tx_pkt = 5120
cdc_ncm.ndp_to_end = N
cdc_ncm.rx_max = 16384
cdc_ncm.tx_max = 8192
cdc_ncm.tx_timer_usecs = 400
cdc_ncm.wNdpInAlignment = 4
cdc_ncm.wNdpInDivisor = 4
cdc_ncm.wNdpInPayloadRemainder = 2
cdc_ncm.wNdpOutAlignment = 4
cdc_ncm.wNdpOutDivisor = 4
cdc_ncm.wNdpOutPayloadRemainder = 2
cdc_ncm.wNtbOutMaxDatagrams = 0
```

## ethtool (link up)

```
Settings for enx0203e7452d2f:
	Supported ports: [  ]
	Supported link modes:   Not reported
	Supported pause frame use: No
	Supports auto-negotiation: No
	Supported FEC modes: Not reported
	Advertised link modes:  Not reported
	Advertised pause frame use: No
	Advertised auto-negotiation: No
	Advertised FEC modes: Not reported
	Speed: 4000Mb/s
	Duplex: Half
	Auto-negotiation: off
	Port: Twisted Pair
	PHYAD: 0
	Transceiver: internal
	MDI-X: Unknown
        Current message level: 0x00000007 (7)
                               drv probe link
	Link detected: yes
```

## ping (osfp-host -> osfp-peer)

```
PING 10.77.0.2 (10.77.0.2) 56(84) bytes of data.
64 bytes from 10.77.0.2: icmp_seq=1 ttl=64 time=5.77 ms
64 bytes from 10.77.0.2: icmp_seq=2 ttl=64 time=3.96 ms
64 bytes from 10.77.0.2: icmp_seq=3 ttl=64 time=5.45 ms
64 bytes from 10.77.0.2: icmp_seq=4 ttl=64 time=4.26 ms
64 bytes from 10.77.0.2: icmp_seq=5 ttl=64 time=4.12 ms
64 bytes from 10.77.0.2: icmp_seq=6 ttl=64 time=7.18 ms
64 bytes from 10.77.0.2: icmp_seq=7 ttl=64 time=4.92 ms
64 bytes from 10.77.0.2: icmp_seq=8 ttl=64 time=6.14 ms
64 bytes from 10.77.0.2: icmp_seq=9 ttl=64 time=4.01 ms
64 bytes from 10.77.0.2: icmp_seq=10 ttl=64 time=4.99 ms

--- 10.77.0.2 ping statistics ---
10 packets transmitted, 10 received, 0% packet loss, time 2707ms
rtt min/avg/max/mdev = 3.964/5.080/7.175/1.007 ms
```

## ping -s 1472 over VLAN 10 (1522-byte wire frames)

```
PING 10.78.0.2 (10.78.0.2) 1472(1500) bytes of data.
1480 bytes from 10.78.0.2: icmp_seq=1 ttl=64 time=92.8 ms
1480 bytes from 10.78.0.2: icmp_seq=2 ttl=64 time=9.93 ms
1480 bytes from 10.78.0.2: icmp_seq=3 ttl=64 time=20.9 ms
1480 bytes from 10.78.0.2: icmp_seq=4 ttl=64 time=9.25 ms
1480 bytes from 10.78.0.2: icmp_seq=5 ttl=64 time=10.4 ms

--- 10.78.0.2 ping statistics ---
5 packets transmitted, 5 received, 0% packet loss, time 1203ms
rtt min/avg/max/mdev = 9.252/28.657/92.819/32.369 ms
```

## datagrams per NTB (UDP 32-byte payload, 20 Mb/s offered each way)

```json
{
 "dg_per_ntb_in.1": 1651,
 "dg_per_ntb_in.15": 1618,
 "dg_per_ntb_in.2": 3,
 "dg_per_ntb_in.3": 1,
 "dg_per_ntb_in.4": 531,
 "dg_per_ntb_in.5": 1066,
 "dg_per_ntb_in.6": 21,
 "dg_per_ntb_out.1": 14,
 "dg_per_ntb_out.15": 1,
 "dg_per_ntb_out.2": 3,
 "dg_per_ntb_out.3": 6,
 "dg_per_ntb_out.40": 775,
 "max_dg_per_ntb_in": 15,
 "max_dg_per_ntb_out": 40
}
```

## iperf3 TCP, 10 s each way (simulation speed, not product speed)

```
host->line: 5.77 Mbit/s, 4 retransmits
line->host: 6.78 Mbit/s, 121 retransmits
simulation: 222k sys cycles/s (0.177 % of real time at 125 MHz)
```

## rx_max 4096 / tx_max 4096 (effective 4097)

```
GET_NTB_INPUT_SIZE = 4096
largest IN NTB 3712, largest OUT NTB 4097
```

## rx_max 2048 / tx_max 2048 (effective 2049)

```
GET_NTB_INPUT_SIZE = 2048
largest IN NTB 2032, largest OUT NTB 1836
```

## dmesg (replug)

```
[6855266.812039] usb 10-1: SetAddress Request (70) to port 0
[6855266.813880] usb 10-1: new SuperSpeed USB device number 70 using vhci_hcd
[6855266.840588] usb 10-1: LPM exit latency is zeroed, disabling LPM.
[6855266.847622] usb 10-1: New USB device found, idVendor=1209, idProduct=f1be, bcdDevice= 1.00
[6855266.853020] usb 10-1: New USB device strings: Mfr=1, Product=2, SerialNumber=3
[6855266.857877] usb 10-1: Product: OpenSFP-USB NCM
[6855266.861224] usb 10-1: Manufacturer: OpenSFP
[6855266.864594] usb 10-1: SerialNumber: E6614103E7452D2F
[6855266.893545] cdc_ncm 10-1:1.0: MAC-Address: 02:03:e7:45:2d:2f
[6855266.897588] cdc_ncm 10-1:1.0 usb0: register 'cdc_ncm' at usb-vhci_hcd.0-1, CDC NCM (NO ZLP), 02:03:e7:45:2d:2f
[6855266.913402] cdc_ncm 10-1:1.0 enx0203e7452d2f: renamed from usb0
```

## ping after two link resets racing Bulk OUT DPPs

```
PING 10.77.0.2 (10.77.0.2) 56(84) bytes of data.
64 bytes from 10.77.0.2: icmp_seq=1 ttl=64 time=77.8 ms
64 bytes from 10.77.0.2: icmp_seq=2 ttl=64 time=5.88 ms
64 bytes from 10.77.0.2: icmp_seq=3 ttl=64 time=4.81 ms
64 bytes from 10.77.0.2: icmp_seq=4 ttl=64 time=5.00 ms
64 bytes from 10.77.0.2: icmp_seq=5 ttl=64 time=3.91 ms
64 bytes from 10.77.0.2: icmp_seq=6 ttl=64 time=4.05 ms

--- 10.77.0.2 ping statistics ---
6 packets transmitted, 6 received, 0% packet loss, time 5009ms
rtt min/avg/max/mdev = 3.910/16.903/77.768/27.227 ms
```

## harness statistics (counters since start, maxima since the last step)

```json
{
 "active": 1,
 "armed_link_resets": 2,
 "configured": 1,
 "connects": 5,
 "cycles": 28495872,
 "datagrams_in": 60621,
 "datagrams_out": 55944,
 "dev_dps": 45263,
 "dg_per_ntb_in.1": 6542,
 "dg_per_ntb_in.10": 2,
 "dg_per_ntb_in.2": 668,
 "dg_per_ntb_in.3": 271,
 "dg_per_ntb_in.4": 154,
 "dg_per_ntb_in.5": 147,
 "dg_per_ntb_in.6": 57,
 "dg_per_ntb_in.7": 27,
 "dg_per_ntb_in.8": 15,
 "dg_per_ntb_in.9": 3,
 "dg_per_ntb_out.1": 3467,
 "dg_per_ntb_out.10": 5,
 "dg_per_ntb_out.2": 2502,
 "dg_per_ntb_out.3": 560,
 "dg_per_ntb_out.4": 232,
 "dg_per_ntb_out.5": 208,
 "dg_per_ntb_out.6": 109,
 "dg_per_ntb_out.7": 17,
 "dg_per_ntb_out.8": 4,
 "dg_per_ntb_out.9": 2,
 "erdy": 11443,
 "ev.eth_crc_errors": 0,
 "ev.eth_rx_drops": 77683,
 "ev.eth_rx_errors": 2,
 "ev.eth_rx_frames": 60630,
 "ev.eth_tx_drops": 9,
 "ev.eth_tx_frames": 55496,
 "ev.ncm_bad_dg": 0,
 "ev.ncm_bad_ntb": 1,
 "ev.usb_rx_ntbs": 14962,
 "ev.usb_tx_frames": 60626,
 "ev.usb_tx_ntbs": 21787,
 "in_dropped_after_unlink": 1,
 "line_down_cmds": 3,
 "line_rx_frames": 138328,
 "line_tx_frames": 55496,
 "line_tx_max_len": 1518,
 "line_up_cmds": 3,
 "link_up": 1,
 "max_dg_per_ntb_in": 10,
 "max_dg_per_ntb_out": 10,
 "max_ntb_len_in": 12224,
 "max_ntb_len_out": 8192,
 "notif_connected": 9,
 "notif_disconnected": 9,
 "notif_speed": 18,
 "notif_speed_dl": 4000000000,
 "notif_speed_ul": 4000000000,
 "nrdy": 8904,
 "ntbs_in": 21783,
 "ntbs_out": 15177,
 "out_nump0": 2507,
 "out_unlinked_in_flight": 4,
 "set_configuration": 6,
 "set_interface": 19,
 "tap_rx_frames": 138328,
 "unlinks": 680,
 "wall_ms": 126473,
 "xfers_in": 21880,
 "xfers_out": 15003
}
```
