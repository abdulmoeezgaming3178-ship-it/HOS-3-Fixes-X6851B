#!/usr/bin/env python3
"""
Surgical 2-instruction patcher for stock Infinix X6871 vendor/lib64/libpwirisservice.so.

Eliminates per-frame & per-layer logd socket spam inside android.hardware.graphics.composer@3.4-service:
  1. 0x50880 (pxlw::IrisService::CommitLayerStack):
     bl __android_log_print (0x940165F4, "IRIS_LOG_SERV: ==========CommitLayerStack type=%d ======================")
     -> nop (0xD503201F)
  2. 0x5DBA4 (pxlw::IrisHWC::CreateLayer):
     bl __android_log_print (0x9401312B, "E IrisHWC: CreateLayer ...")
     -> nop (0xD503201F); next insn at 0x5DBA8 immediately overwrites w0 (#0x188).

Preserves all argument registers and leaves Pixelworks Iris composition 100% intact.

Usage:
    python patch_pwiris.py <stock_libpwirisservice.so> <out_libpwirisservice.so>
"""

import hashlib
import os
import struct
import sys

NOP_WORD = 0xD503201F

PATCHES = [
    # (patch_off, context_start_off, expected_words_tuple, label)
    (
        0x50880,
        0x50878,
        (0xAA0903E2, 0x2A1403E4, 0x940165F4, 0x2A1503E2, 0x2A1403E1),
        "IrisService::CommitLayerStack",
    ),
    (
        0x5DBA4,
        0x5DB9C,
        (0x2A1503E5, 0xF81F83A8, 0x9401312B, 0x52803100, 0x94013111),
        "IrisHWC::CreateLayer",
    ),
]


def patch_pwiris(src: str, dst: str) -> None:
    buf = bytearray(open(src, "rb").read())
    if buf[:4] != b"\x7fELF" or buf[4] != 2:
        raise ValueError("Not an ELF64 binary")
    for patch_off, ctx_off, exp_ctx, label in PATCHES:
        cur = struct.unpack_from(f"<{len(exp_ctx)}I", buf, ctx_off)
        if cur != exp_ctx:
            raise ValueError(f"Context mismatch in {label} at 0x{ctx_off:x}: got {[hex(x) for x in cur]}")
        struct.pack_into("<I", buf, patch_off, NOP_WORD)
        print(f"  Patched 0x{patch_off:x} ({label}): bl __android_log_print -> nop")
    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(dst, "wb") as f:
        f.write(buf)
    print(f"Wrote {dst} ({len(buf)} bytes)")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_libpwirisservice.so> <out_libpwirisservice.so>")
        return 1
    patch_pwiris(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
