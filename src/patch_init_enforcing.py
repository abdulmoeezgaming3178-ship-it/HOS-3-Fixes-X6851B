#!/usr/bin/env python3
"""
Surgical 4-byte ARM64 patcher for HyperOS 3 /system/bin/init on Infinix X6871.

Root cause:
  X6871's stock vendor_boot bootconfig passes `androidboot.selinux = "permissive"`.
  Stock X6871 /system/bin/init ignores it because it was compiled with
  ALLOW_PERMISSIVE_SELINUX=0 (user build), whereas the HyperOS 3 port's
  /system/bin/init (3,599,360 bytes) was compiled with ALLOW_PERMISSIVE_SELINUX=1
  and branches to VA 0x188cb8 (`mov w22, wzr`) -> `security_setenforce(0)`.

Fix:
  Patch 4 bytes at file/VA offset 0x188cb8:
    f6 03 1f 2a  (mov w22, wzr)  ->  36 00 80 52  (mov w22, #1)
  so init always invokes security_setenforce(1) (Enforcing) on boot without
  modifying stock boot/vendor_boot partitions.

Usage:
    python patch_init_enforcing.py <stock_dna_init> <out_init>
"""

import hashlib
import os
import sys

PATCH_OFF = 0x188CB8
ORIG_BYTES = bytes.fromhex("f6031f2a")  # mov w22, wzr
PATCH_BYTES = bytes.fromhex("36008052")  # mov w22, #1


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_dna_init> <out_init>")
        return 1
    src, dst = sys.argv[1], sys.argv[2]
    data = bytearray(open(src, "rb").read())
    cur = bytes(data[PATCH_OFF : PATCH_OFF + 4])
    if cur != ORIG_BYTES:
        raise ValueError(f"Mismatch at 0x{PATCH_OFF:x}: got {cur.hex()}, expected {ORIG_BYTES.hex()}")
    data[PATCH_OFF : PATCH_OFF + 4] = PATCH_BYTES
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(dst, "wb") as f:
        f.write(data)
    print(f"Wrote {dst} ({len(data)} bytes)")
    print(f"SHA256={hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
