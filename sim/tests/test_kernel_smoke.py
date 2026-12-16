"""Kernel path: the USB/IP server, attached to the real vhci_hcd, enumerates as a SuperSpeed device."""
import os
import subprocess
import sys

import pytest

pytestmark = pytest.mark.kernel

needs_root = pytest.mark.skipif(os.geteuid() != 0 or not os.path.isdir("/sys/devices/platform/vhci_hcd.0"),
                                reason="needs root and loaded vhci-hcd")


@needs_root
def test_vhci_superspeed_enumeration():
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run([sys.executable, os.path.join(here, "..", "spike", "vhci_smoke.py")],
                       capture_output=True, text=True, timeout=60)
    assert "KERNEL_PATH=vhci" in r.stdout, r.stdout + r.stderr
    assert "speed=5000" in r.stdout and "version=3.20" in r.stdout
