"""Backend interface between the USB/IP server and whatever implements the USB device."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

# USB speeds as numbered by Linux (enum usb_device_speed)
SPEED_FULL, SPEED_HIGH, SPEED_SUPER, SPEED_SUPER_PLUS = 2, 3, 5, 6

DIR_OUT, DIR_IN = 0, 1


@dataclass
class DeviceSummary:
    vid: int
    pid: int
    bcd_device: int = 0x0100
    dev_class: int = 0
    dev_subclass: int = 0
    dev_protocol: int = 0
    configuration_value: int = 1
    num_configurations: int = 1
    # (class, subclass, protocol) per interface
    interfaces: list[tuple[int, int, int]] = field(default_factory=list)
    speed: int = SPEED_SUPER


class UsbDeviceBackend(Protocol):
    def descriptor_summary(self) -> DeviceSummary: ...

    async def submit(self, ep: int, direction: int, setup: bytes, buffer: bytes, length: int) -> tuple[int, bytes]:
        """Run one URB. Returns (status, data); data is the IN payload (empty for OUT).
        status is 0 or a negative errno."""
        ...

    async def unlink(self, seqnum: int) -> int: ...
