#!/usr/bin/env python3
"""
Surgical 2-instruction ARM64 ELF patcher for HyperOS 3 /system_ext/lib64/libsurfaceflinger.so
on Infinix X6871 (MT6895 + Iris5 HWC 3.4).

Root causes (verified from Stock X6871 + live HOS3 logs + ARM64 disassembly):
  1. Stock X6871 hwcomposer.mtk_common.so requires separate validateDisplay() + presentDisplay()
     rather than combined presentOrValidateDisplay(), but vendor_init is SELinux-blocked from
     setting `vendor.debug.sf.validate_separate=1`, latching Output::mValidateSeparate=false.
     Patch 1 (0x4f0c84): `cset w8, ne` (0x1A9F07E8) -> `mov w8, #1` (0x52800028) forces
     mValidateSeparate = true from frame 0.
  2. Even with mValidateSeparate=true, HWComposer::getDeviceCompositionChanges() still calls
     presentOrValidateDisplay() on the `w27 != 0` fast-path (0x309d60: cbz w27, #0x309ecc),
     causing 3,893 `E HwcComposer: presentOrValidateDisplay 0 presentFence:-1` frame drops on
     MT6895 HWC 3.4 + Pixelworks Iris5.
     Patch 2 (0x309d60): `cbz w27, #0x309ecc` (0x34000B7B) -> `b #0x309ecc` (0x1400005B)
     unconditionally routes through validateDisplay() (0x309ecc..0x309ef4) followed by
     presentDisplay(), eliminating 100% of presentOrValidateDisplay presentFence:-1 drops.

Usage:
    python patch_surfaceflinger.py <stock_libsurfaceflinger.so> <out_libsurfaceflinger.so>
"""

import hashlib
import os
import struct
import sys

PATCHES = [
    (
        "Output::mValidateSeparate=true",
        0x4F0C7C,
        (
            0x94147831,  # 0x4f0c7c: bl atoi
            0x7100001F,  # 0x4f0c80: cmp w0, #0
            0x1A9F07E8,  # 0x4f0c84: cset w8, ne
            0x390F3668,  # 0x4f0c88: strb w8, [x19, #0x3cd]
        ),
        0x4F0C84,
        0x52800028,      # mov w8, #1
    ),
    (
        "HWComposer::getDeviceCompositionChanges -> validateDisplay",
        0x309D58,
        (
            0x3901829F,  # 0x309d58: strb wzr, [x20, #0x60]
            0x941C0E6D,  # 0x309d5c: bl traceFormatBegin
            0x34000B7B,  # 0x309d60: cbz w27, #0x309ecc
        ),
        0x309D60,
        0x1400005B,      # b #0x309ecc
    ),
]


def patch_sf(src: str, dst: str) -> None:
    buf = bytearray(open(src, "rb").read())
    if buf[:4] != b"\x7fELF" or buf[4] != 2:
        raise ValueError("Not an ELF64 binary")
    for label, ctx_off, orig_ctx, patch_off, repl_insn in PATCHES:
        cur = struct.unpack_from(f"<{len(orig_ctx)}I", buf, ctx_off)
        if cur != orig_ctx:
            raise ValueError(
                f"Context mismatch for {label} at 0x{ctx_off:x}: "
                f"got {[hex(x) for x in cur]}, expected {[hex(x) for x in orig_ctx]}"
            )
        struct.pack_into("<I", buf, patch_off, repl_insn)
        print(f"  Applied [{label}] @ 0x{patch_off:x}: 0x{orig_ctx[(patch_off - ctx_off)//4]:08x} -> 0x{repl_insn:08x}")
    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(dst, "wb") as f:
        f.write(buf)
    print(f"Patched {src} -> {dst} ({len(buf)} bytes)")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_libsurfaceflinger.so> <out_libsurfaceflinger.so>")
        return 1
    patch_sf(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
