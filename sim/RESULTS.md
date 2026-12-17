# cdc_ncm kernel harness: results

Run: `make -C sim kernel-test` on 2026-12-17, Linux 6.1.0-53-amd64 (Debian 12, `vhci-hcd`, `cdc_ncm` of
this kernel), Verilator 5.006, gateware at commit 78dbb3a (rev2/ncm-kernel): 15 passed
(vhci smoke + 14 cdc_ncm tests) in ~2 min, 0 protocol/NTB/FCS violations.

The DUT is the product `USB3DeviceCore` minus its Link Layer + CDC-NCM + 10GBASE-R frame engines
(`fpga/rev2/sim/ncm_usb_top.py`), sys 125 MHz / eth 156.25 MHz simulated at ~240k sys cycles/s:
throughput numbers are simulation speed (~0.2 % of real time), not product speed (the product
model gives 3.44/3.43 Gb/s, `fpga/rev2/test/test_throughput.py`).

Counters to read with care: `ev.eth_rx_drops` are whole frames the RX ring dropped while the
partner offered UDP at 20 Mb/s to a 7 Mb/s simulation (the frame-drop FIFO policy); the 2
`ev.ncm_bad_ntb` are OUT transfers the host cancelled mid-NTB (if down/unplug under load: the rest of
the NTB is lost, as with an xHCI); `ev.eth_rx_errors` 2 are the deliberate 1614-byte oversize frames.

## dmesg (attach)

```
[6848880.774645] vhci_hcd vhci_hcd.0: pdev(0) rhport(0) sockfd(17)
[6848880.778753] vhci_hcd vhci_hcd.0: devid(65538) speed(5) speed_str(super-speed)
[6848880.783578] vhci_hcd vhci_hcd.0: Device attached
[6848881.050144] usb 10-1: SetAddress Request (56) to port 0
[6848881.054006] usb 10-1: new SuperSpeed USB device number 56 using vhci_hcd
[6848881.084476] usb 10-1: LPM exit latency is zeroed, disabling LPM.
[6848881.095922] usb 10-1: New USB device found, idVendor=1209, idProduct=f1be, bcdDevice= 1.00
[6848881.099012] usb 10-1: New USB device strings: Mfr=1, Product=2, SerialNumber=3
[6848881.101493] usb 10-1: Product: OpenSFP-USB NCM
[6848881.103269] usb 10-1: Manufacturer: OpenSFP
[6848881.105003] usb 10-1: SerialNumber: E6614103E7452D2F
[6848881.132677] cdc_ncm 10-1:1.0: MAC-Address: 02:03:e7:45:2d:2f
[6848881.135461] cdc_ncm 10-1:1.0 usb0: register 'cdc_ncm' at usb-vhci_hcd.0-1, CDC NCM (NO ZLP), 02:03:e7:45:2d:2f
[6848881.145408] cdc_ncm 10-1:1.0 enx0203e7452d2f: renamed from usb0
```

## ip -d link (netns osfp-host)

```
14967: enx0203e7452d2f: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP mode DEFAULT group default qlen 1000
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
64 bytes from 10.77.0.2: icmp_seq=1 ttl=64 time=27.0 ms
64 bytes from 10.77.0.2: icmp_seq=2 ttl=64 time=4.24 ms
64 bytes from 10.77.0.2: icmp_seq=3 ttl=64 time=5.51 ms
64 bytes from 10.77.0.2: icmp_seq=4 ttl=64 time=4.57 ms
64 bytes from 10.77.0.2: icmp_seq=5 ttl=64 time=5.21 ms
64 bytes from 10.77.0.2: icmp_seq=6 ttl=64 time=3.80 ms
64 bytes from 10.77.0.2: icmp_seq=7 ttl=64 time=5.86 ms
64 bytes from 10.77.0.2: icmp_seq=8 ttl=64 time=4.34 ms
64 bytes from 10.77.0.2: icmp_seq=9 ttl=64 time=4.23 ms
64 bytes from 10.77.0.2: icmp_seq=10 ttl=64 time=7.45 ms

--- 10.77.0.2 ping statistics ---
10 packets transmitted, 10 received, 0% packet loss, time 2708ms
rtt min/avg/max/mdev = 3.795/7.217/26.967/6.660 ms
```

## ping -s 1472 over VLAN 10 (1522-byte wire frames)

```
PING 10.78.0.2 (10.78.0.2) 1472(1500) bytes of data.
1480 bytes from 10.78.0.2: icmp_seq=1 ttl=64 time=69.3 ms
1480 bytes from 10.78.0.2: icmp_seq=2 ttl=64 time=10.7 ms
1480 bytes from 10.78.0.2: icmp_seq=3 ttl=64 time=18.7 ms
1480 bytes from 10.78.0.2: icmp_seq=4 ttl=64 time=19.6 ms
1480 bytes from 10.78.0.2: icmp_seq=5 ttl=64 time=9.60 ms

--- 10.78.0.2 ping statistics ---
5 packets transmitted, 5 received, 0% packet loss, time 1205ms
rtt min/avg/max/mdev = 9.603/25.586/69.346/22.252 ms
```

## datagrams per NTB (UDP 32-byte payload, 20 Mb/s offered each way)

```json
{
 "dg_per_ntb_in.1": 1876,
 "dg_per_ntb_in.13": 1,
 "dg_per_ntb_in.14": 1,
 "dg_per_ntb_in.15": 1843,
 "dg_per_ntb_in.2": 5,
 "dg_per_ntb_in.3": 2,
 "dg_per_ntb_in.4": 613,
 "dg_per_ntb_in.5": 1227,
 "dg_per_ntb_in.6": 2,
 "dg_per_ntb_in.8": 1,
 "dg_per_ntb_out.1": 14,
 "dg_per_ntb_out.15": 1,
 "dg_per_ntb_out.2": 3,
 "dg_per_ntb_out.20": 1,
 "dg_per_ntb_out.3": 6,
 "dg_per_ntb_out.37": 1,
 "dg_per_ntb_out.38": 1,
 "dg_per_ntb_out.40": 863,
 "max_dg_per_ntb_in": 15,
 "max_dg_per_ntb_out": 40
}
```

## iperf3 TCP, 10 s each way (simulation speed, not product speed)

```
host->line: 6.50 Mbit/s, 6 retransmits
line->host: 7.93 Mbit/s, 112 retransmits
simulation: 244k sys cycles/s (0.195 % of real time at 125 MHz)
```

## rx_max 4096 / tx_max 4096 (effective 4097)

```
GET_NTB_INPUT_SIZE = 4096
largest IN NTB 3712, largest OUT NTB 4097
```

## rx_max 2048 / tx_max 2048 (effective 2049)

```
GET_NTB_INPUT_SIZE = 2048
largest IN NTB 2032, largest OUT NTB 1860
```

## dmesg (replug)

```
[6848989.727767] usb 10-1: SetAddress Request (57) to port 0
[6848989.732241] usb 10-1: new SuperSpeed USB device number 57 using vhci_hcd
[6848989.760966] usb 10-1: LPM exit latency is zeroed, disabling LPM.
[6848989.772757] usb 10-1: New USB device found, idVendor=1209, idProduct=f1be, bcdDevice= 1.00
[6848989.778327] usb 10-1: New USB device strings: Mfr=1, Product=2, SerialNumber=3
[6848989.782965] usb 10-1: Product: OpenSFP-USB NCM
[6848989.786292] usb 10-1: Manufacturer: OpenSFP
[6848989.789706] usb 10-1: SerialNumber: E6614103E7452D2F
[6848989.822023] cdc_ncm 10-1:1.0: MAC-Address: 02:03:e7:45:2d:2f
[6848989.825110] cdc_ncm 10-1:1.0 usb0: register 'cdc_ncm' at usb-vhci_hcd.0-1, CDC NCM (NO ZLP), 02:03:e7:45:2d:2f
[6848989.842614] cdc_ncm 10-1:1.0 enx0203e7452d2f: renamed from usb0
```

## ping after two link resets racing Bulk OUT DPPs

```
PING 10.77.0.2 (10.77.0.2) 56(84) bytes of data.
64 bytes from 10.77.0.2: icmp_seq=1 ttl=64 time=70.3 ms
64 bytes from 10.77.0.2: icmp_seq=2 ttl=64 time=3.76 ms
64 bytes from 10.77.0.2: icmp_seq=3 ttl=64 time=5.13 ms
64 bytes from 10.77.0.2: icmp_seq=4 ttl=64 time=5.50 ms
64 bytes from 10.77.0.2: icmp_seq=5 ttl=64 time=3.85 ms
64 bytes from 10.77.0.2: icmp_seq=6 ttl=64 time=4.47 ms

--- 10.77.0.2 ping statistics ---
6 packets transmitted, 6 received, 0% packet loss, time 5009ms
rtt min/avg/max/mdev = 3.760/15.492/70.253/24.497 ms
```

## harness statistics (counters since start, maxima since the last step)

```json
{
 "active": 1,
 "armed_link_resets": 2,
 "configured": 1,
 "connects": 5,
 "cycles": 30891200,
 "datagrams_in": 67506,
 "datagrams_out": 61995,
 "dev_dps": 49356,
 "dg_per_ntb_in.1": 7251,
 "dg_per_ntb_in.10": 2,
 "dg_per_ntb_in.2": 747,
 "dg_per_ntb_in.3": 295,
 "dg_per_ntb_in.4": 147,
 "dg_per_ntb_in.5": 138,
 "dg_per_ntb_in.6": 44,
 "dg_per_ntb_in.7": 25,
 "dg_per_ntb_in.8": 9,
 "dg_per_ntb_in.9": 2,
 "dg_per_ntb_out.1": 3809,
 "dg_per_ntb_out.10": 2,
 "dg_per_ntb_out.2": 2548,
 "dg_per_ntb_out.3": 702,
 "dg_per_ntb_out.4": 274,
 "dg_per_ntb_out.5": 222,
 "dg_per_ntb_out.6": 127,
 "dg_per_ntb_out.7": 23,
 "dg_per_ntb_out.8": 6,
 "dg_per_ntb_out.9": 1,
 "erdy": 13016,
 "ev.eth_crc_errors": 0,
 "ev.eth_rx_drops": 88432,
 "ev.eth_rx_errors": 2,
 "ev.eth_rx_frames": 67512,
 "ev.eth_tx_drops": 5,
 "ev.eth_tx_frames": 61470,
 "ev.ncm_bad_dg": 0,
 "ev.ncm_bad_ntb": 2,
 "ev.usb_rx_ntbs": 16221,
 "ev.usb_tx_frames": 67511,
 "ev.usb_tx_ntbs": 24113,
 "in_dropped_after_unlink": 7,
 "line_down_cmds": 3,
 "line_rx_frames": 155956,
 "line_tx_frames": 61470,
 "line_tx_max_len": 1518,
 "line_up_cmds": 3,
 "link_up": 1,
 "max_dg_per_ntb_in": 10,
 "max_dg_per_ntb_out": 10,
 "max_ntb_len_in": 10848,
 "max_ntb_len_out": 8192,
 "notif_connected": 9,
 "notif_disconnected": 9,
 "notif_speed": 18,
 "notif_speed_dl": 4000000000,
 "notif_speed_ul": 4000000000,
 "nrdy": 10042,
 "ntbs_in": 24109,
 "ntbs_out": 16448,
 "out_nump0": 2942,
 "out_unlinked_in_flight": 4,
 "set_configuration": 6,
 "set_interface": 19,
 "tap_rx_frames": 155956,
 "unlinks": 681,
 "wall_ms": 125411,
 "xfers_in": 24206,
 "xfers_out": 16261
}
```
