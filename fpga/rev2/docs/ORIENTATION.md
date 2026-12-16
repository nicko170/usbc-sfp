# USB-C orientation: lane select (plan Task 3)

Choice: **lane select** (`ip/lane_select.py`), not usb3_pipe's two-lane PHY. Gate 2 measurement:
upstream `USB3PHY(lanes=2)` = +2,715 logic and 36/35 BSRAM (does not fit); lane select = +11 logic
for the datapath steering, ~+90 logic with the selector and the idle writer (vg_attrib `ls`: 96).

- One USB3 PHY; GTR12 Q0 lane 0 (CC1-orientation pair) and lane 1 (CC2) both receive the PHY TX
  words; the selected lane's RX words/status/recovered clock (glitch-free DCS) feed the PHY.
- TX Electrical Idle register writes go to the selected lane (0x8003a4 + 0x200·lane); the other
  lane is written idle at start and after every switch, so a x2-capable host never sees LFPS on
  the unused pair.
- Selection: `usb_ctrl.lane_force` 1/2 forces lane 0/1; 0 = automatic: while not in U0, ≥ 8 LFPS
  bursts in 1 ms on the unselected lane and none on the selected one switch lanes (PHY reset 2 µs,
  20 ms hold-off for training). Plug re-insertion in the other orientation retrains without an
  FPGA reload. `usb_status.lane` reports the lane.
- Tests (`test/test_orientation.py`): stays on lane 0 with the host on lane 0; switches to lane 1
  (flipped plug); ignores the other lane in U0 then follows a flipped re-insertion; returns after
  the hold-off when training fails; lane_force overrides; the product top drives lane 1 from the PHY
  and has two UPAR users (TX idle of the selected lane, idle of the other).
- Not simulated: the GTR12 itself (encrypted-free but a black box): bring-up checks on boards:
  enumeration in both plug orientations, `usb_status.lane` follows, no LFPS on the unused pair.
