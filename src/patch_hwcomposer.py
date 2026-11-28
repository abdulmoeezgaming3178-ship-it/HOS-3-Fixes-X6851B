#!/usr/bin/env python3
"""
In-place patcher for stock X6871 hwcomposer.mtk_common.so.
Replaces the Transsion FOD dim-layer match string at 0x51f7f
("OnScreenFingerprintDimLayer") with HyperOS 3's FOD illumination window name
("VRI[gxzw_icon]") so the MediaTek HWC triggers RM69220 hardware Local-HBM.

Usage:
    python patch_hwcomposer.py <stock_hwcomposer.mtk_common.so> <out_hwcomposer.mtk_common.so>
"""
import hashlib
import sys

OFFSET = 0x51F7F
ORIG = b"OnScreenFingerprintDimLayer\x00"
NEW = b"VRI[gxzw_icon]\x00".ljust(len(ORIG), b"\x00")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_hwcomposer.mtk_common.so> <output.so>")
        return 1

    src, dst = sys.argv[1], sys.argv[2]
    data = bytearray(open(src, "rb").read())

    found = bytes(data[OFFSET : OFFSET + len(ORIG)])
    if found != ORIG:
        raise ValueError(f"Expected {ORIG!r} at 0x{OFFSET:x}, found {found!r}")

    data[OFFSET : OFFSET + len(ORIG)] = NEW
    with open(dst, "wb") as f:
        f.write(data)

    print(f"Wrote {dst}")
    print(f"SHA256={hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
