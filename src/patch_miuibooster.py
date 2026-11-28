#!/usr/bin/env python3
"""
Patch /system_ext/xbin/miuibooster for Infinix X6871 (MT6895).

Stock HyperOS 3 miuibooster hardcodes Xiaomi's thermal node:
  /sys/class/thermal/thermal_message/board_sensor_temp  (VA 0x114fd, 53 bytes w/ NUL)
which does not exist on MT6895, causing 335/335 (100%) requestCpuHighFreq() calls
from com.miui.home / SystemUI to abort with:
  "open panel thermal zone temp node failed!" -> "Failed to read temperature!!!"

In-place string replacement to MT6895's native board NTC sensor (exact millidegrees C,
identical unit to 0x33718 default limit 0x9c40 = 40000; SELinux u:r:miuibooster:s0
already has read access to u:object_r:sysfs_therm:s0 with 0 AVC denials):
  /sys/class/thermal/thermal_zone34/temp  (ap_ntc, 39 bytes w/ NUL, NUL-padded to 53)
"""
import hashlib
import sys
from pathlib import Path

OLD = b"/sys/class/thermal/thermal_message/board_sensor_temp\x00"
NEW = b"/sys/class/thermal/thermal_zone34/temp\x00"


def main():
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_miuibooster> <out_miuibooster>")
        sys.exit(2)
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2])
    buf = bytearray(src.read_bytes())

    idx = buf.find(OLD)
    assert idx >= 0, f"OLD thermal path not found in {src}"
    assert buf.find(OLD, idx + 1) < 0, "Expected single occurrence of board_sensor_temp"
    assert len(NEW) <= len(OLD), "Replacement path longer than original slot"

    buf[idx:idx + len(OLD)] = NEW.ljust(len(OLD), b"\x00")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(buf)
    h = hashlib.sha256(buf).hexdigest()[:16]
    print(f"Patched {src} -> {dst} ({len(buf)} bytes, off=0x{idx:x}, sha256={h})")


if __name__ == "__main__":
    main()
