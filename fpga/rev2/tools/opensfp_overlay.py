# pytest plugin: apply the OpenSFP-USB usb3_pipe overlays (fpga/rev2/ip/usb3_overlay.py) before
# running upstream suites: cd third_party/usb3_pipe && pytest -p opensfp_overlay test/...
# (PYTHONPATH=fpga/rev2/tools:fpga/rev2). MIT License.
from ip import usb3_overlay
usb3_overlay.install()
