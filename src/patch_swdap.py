#!/usr/bin/env python3
"""
Surgical ARM64 binary patcher for Infinix X6871 vendor/lib64/soundfx/libswdapaidl.so.

Root cause (verified live on HyperOS 3 DSU + Capstone disassembly of stock libswdapaidl.so):
  During any audio/music/video/game playback, HyperOS 3 AudioFlinger / MiAudio sends custom
  vendor parameter ID 16 (0x10) on every 2048-sample mixer cycle (42.67 ms = 23.4 Hz) to the
  active global DAP effect (UUID 9d4921da-8225-4f29-aefa-39537a04bcaa).
  DapEffectContext::setParamImpl delegates unknown IDs to DlbEffectContext::setParamImpl (0x290620),
  which only handles 0x14 (EFFECT_PARAM_IO_HANDLE) and 0x12 (EFFECT_PARAM_SET_BYPASS) and rejects
  0x10 with RetCode::ERROR_ILLEGAL_PARAMETER (-2), spamming 3 ALOGE lines every 42.67 ms
  (~70 error lines/sec = ~252,000 errors/hour across AHAL_DlbEffectContext & AHAL_DlbDapSwEffectImpl),
  wasting CPU & heat in audioserver, audio-hal, and logd.

Fix (5 ARM64 instructions inside DlbEffectContext::setParamImpl @ 0x290654..0x290684):
  - 0x290654: b.lt #0x290678 -> b #0x290678 (skips unused verbose log_level >= 4 entry log block,
              repurposing 0x290658..0x290660 as a local trampoline)
  - 0x290658: cmp  w22, #0x10       ; HyperOS custom audio param 16?
  - 0x29065c: b.eq #0x290740        ; yes -> mov w19, wzr; b #0x290770 (return RetCode::SUCCESS)
  - 0x290660: b    #0x290748        ; no  -> preserve original unknown-param error log & return -2
  - 0x290684: b.ne #0x290748 -> b.ne #0x290658

All genuine Dolby Atmos parameters (0, 4, 5, 18, 19, 20, 21) and all audio processing paths
remain 100% unchanged.

Usage:
    python patch_swdap.py <stock_libswdapaidl.so> <out_libswdapaidl.so>
"""

import hashlib
import os
import struct
import sys

PATCHES = [
    # 0x290654: b.lt #0x290678 (0x5400012b) -> b #0x290678 (0x14000009)
    (0x290654, 0x5400012B, 0x14000009),
    # 0x290658: adrp x1, #0xb7000 (0xf0fff121) -> cmp w22, #0x10 (0x710042df)
    (0x290658, 0xF0FFF121, 0x710042DF),
    # 0x29065c: add x1, x1, #0x8d8 (0x91236021) -> b.eq #0x290740 (0x54000720)
    (0x29065C, 0x91236021, 0x54000720),
    # 0x290660: adrp x2, #0xaa000 (0xd0fff0c2) -> b #0x290748 (0x1400003a)
    (0x290660, 0xD0FFF0C2, 0x1400003A),
    # 0x290684: b.ne #0x290748 (0x54000621) -> b.ne #0x290658 (0x54fffea1)
    (0x290684, 0x54000621, 0x54FFFEA1),
]


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_libswdapaidl.so> <out_libswdapaidl.so>")
        return 1
    src, dst = sys.argv[1], sys.argv[2]
    buf = bytearray(open(src, "rb").read())
    assert buf[:4] == b"\x7fELF" and buf[4] == 2, "Not an ELF64 binary"

    for off, orig, repl in PATCHES:
        cur = struct.unpack_from("<I", buf, off)[0]
        if cur != orig:
            raise ValueError(f"Mismatch at 0x{off:x}: got 0x{cur:08x}, expected 0x{orig:08x}")
        struct.pack_into("<I", buf, off, repl)

    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(dst, "wb") as f:
        f.write(buf)
    print(f"Wrote {dst} ({len(buf)} bytes)")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
