#!/usr/bin/env python3
"""
In-place ARM64 patcher for stock X6871 android.hardware.lights-service.mediatek.

Replaces 30 instructions at 0x5518..0x5590 in setLightState() so the MediaTek
AIDL Lights HAL decodes HyperOS 3 raw 14-bit backlight values (0..16383)
instead of treating the lower 16 bits as 8-bit ARGB (which caused sawtooth
brightness jumps and low max brightness):
  - color & 0x00ffffff == 0        -> 0 (OFF)
  - alpha == 0, color in 1..8191   -> (color + 1) >> 1            (1..4096 SDR)
  - alpha == 0, color in 8192..16383 -> 4096 + ((color - 8192) >> 3) (4096..5119 HBM)
  - alpha != 0 (AOSP 0xFFbbbbbb)   -> ((R + 2*G + B) >> 2) * 20   (0..5100 fallback)
  - Clamped to max_brightness loaded from [0xc018] (5119 on X6871).

Requires zig (for assembling ARM64 via `zig cc` + `zig ld.lld`).

Usage:
    python patch_lights.py <stock_lights_binary> <out_lights_binary> [path_to_zig]
"""
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile

ASM = r"""
.text
.org 0x5518
patch_start:
    ldr     w8, [x22]
    mov     w21, wzr
    tst     w8, #0x00ffffff
    b.eq    patch_end
    tst     w8, #0xff000000
    b.ne    aosp_8bit

    cmp     w8, #0x2000
    b.hs    hbm_14bit
    add     w8, w8, #1
    lsr     w21, w8, #1
    b       clamp_max

hbm_14bit:
    sub     w8, w8, #0x2000
    mov     w9, #0x1000
    add     w21, w9, w8, lsr #3
    b       clamp_max

aosp_8bit:
    and     w9, w8, #0xff
    ubfx    w10, w8, #8, #8
    ubfx    w11, w8, #16, #8
    add     w9, w9, w10, lsl #1
    add     w9, w9, w11
    lsr     w9, w9, #2
    add     w9, w9, w9, lsl #2
    lsl     w21, w9, #2

clamp_max:
    adrp    x9, data_page_c000
    ldr     w9, [x9, #0x18]
    cmp     w21, w9
    csel    w21, w9, w21, hi

patch_end:
    nop
    nop
    nop
.org 0x5590
    nop
.org 0xc000
data_page_c000:
    .word 0
"""


def main() -> int:
    if len(sys.argv) not in (3, 4):
        print(f"Usage: {sys.argv[0]} <stock_lights_bin> <out_lights_bin> [zig_exe]")
        return 1

    src, dst = sys.argv[1], sys.argv[2]
    zig = sys.argv[3] if len(sys.argv) == 4 else shutil.which("zig")
    if not zig:
        raise RuntimeError("zig executable not found; pass path as 3rd argument")

    data = bytearray(open(src, "rb").read())
    if struct.unpack_from("<I", data, 0x5518)[0] != 0xB94002C8:
        raise ValueError("Expected stock ldr w8, [x22] at 0x5518")
    if struct.unpack_from("<I", data, 0x558C)[0] != 0x0B090115:
        raise ValueError("Expected stock add w21, w8, w9 at 0x558c")
    if struct.unpack_from("<I", data, 0x5590)[0] != 0xD503201F:
        raise ValueError("Expected stock nop at 0x5590")

    with tempfile.TemporaryDirectory() as td:
        s_path = os.path.join(td, "patch.S")
        o_path = os.path.join(td, "patch.o")
        bin_path = os.path.join(td, "patch.bin")
        ld_path = os.path.join(td, "link.ld")
        with open(s_path, "w", encoding="ascii") as f:
            f.write(ASM)
        with open(ld_path, "w", encoding="ascii") as f:
            f.write("SECTIONS { . = 0x0; .text : { *(.text) } }\n")
        subprocess.check_call([zig, "cc", "-target", "aarch64-linux-musl", "-c", s_path, "-o", o_path])
        subprocess.check_call([zig, "ld.lld", "-T", ld_path, "--oformat=binary", o_path, "-o", bin_path])
        patch_bytes = open(bin_path, "rb").read()[0x5518:0x5590]

    if len(patch_bytes) != 0x78:
        raise ValueError(f"Expected 120 patch bytes, got {len(patch_bytes)}")

    data[0x5518:0x5590] = patch_bytes
    with open(dst, "wb") as f:
        f.write(data)

    print(f"Wrote {dst}")
    print(f"SHA256={hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
