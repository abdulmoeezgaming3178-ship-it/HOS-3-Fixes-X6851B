#!/usr/bin/env python3
"""
In-place ARM64 patcher for Infinix Note 40 Pro (X6851B) stock
/vendor/bin/hw/android.hardware.lights-service.mediatek (29032 B).

Fixes low brightness limit (capped at 65/511 = 12.7%) and sawtooth jumps caused
by HyperOS 3 sending raw 14-bit brightness (0..16383, alpha=0) to stock Android 15
lights HAL which expected 8-bit ARGB.

Mapping onto Novatek NT37703A (max_brightness=511, kernel knee at 255->3197, 511->4095):
  - (color & 0x00ffffff) == 0    -> 0 (OFF)
  - alpha == 0 (14-bit 1..16383) -> clamp((color + 31) >> 5, 1..511)
      1..8191     -> 1..256 (SDR: 12..3200 mapped_level)
      8192..16383 -> 256..511 (HBM: 3200..4095 mapped_level)
  - alpha != 0 (8-bit ARGB)      -> clamp(((R + 2*G + B) >> 2) << 1, 0..511)
"""
import hashlib
import struct
import sys
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

def enc_b(pc, target):
    imm26 = ((target - pc) >> 2) & 0x03FFFFFF
    return 0x14000000 | imm26

def enc_b_cond(pc, target, cond):
    imm19 = ((target - pc) >> 2) & 0x7FFFF
    return 0x54000000 | (imm19 << 5) | cond

# ARM64 instructions:
NOP = 0xD503201F

def build_patch():
    # 0x3b20..0x3b28: 3x NOP (always enter the 0x3b2c..0x3bb4 path regardless of 0x7594)
    p1 = [NOP, NOP, NOP]

    # 0x3b58..0x3bb4 (24 instructions, 96 bytes, 0x3b58 + 24*4 = 0x3bb8)
    # Verify exact encodings with Capstone below!
    p2 = [
        0xB94002A8,                  # 0x3b58: ldr   w8, [x21]
        0x2A1F03F5,                  # 0x3b5c: mov   w21, wzr
        0x72005D1F,                  # 0x3b60: tst   w8, #0x00ffffff
        enc_b_cond(0x3b64, 0x3e88, 0),  # 0x3b64: b.eq  0x3e88
        0x72081D1F,                  # 0x3b68: tst   w8, #0xff000000
        enc_b_cond(0x3b6c, 0x3b7c, 1),  # 0x3b6c: b.ne  0x3b7c (aosp_8bit)
        # 14-bit HyperOS path (1..16383 -> 1..511)
        0x11007D08,                  # 0x3b70: add   w8, w8, #0x1f (31)
        0x53057D15,                  # 0x3b74: lsr   w21, w8, #5
        enc_b(0x3b78, 0x3b98),       # 0x3b78: b     0x3b98 (clamp_511)
        # aosp_8bit @ 0x3b7c
        0x12001D09,                  # 0x3b7c: and   w9, w8, #0xff
        0x53083D0A,                  # 0x3b80: ubfx  w10, w8, #8, #8
        0x53105D0B,                  # 0x3b84: ubfx  w11, w8, #16, #8
        0x0B0A0529,                  # 0x3b88: add   w9, w9, w10, lsl #1
        0x0B0B0129,                  # 0x3b8c: add   w9, w9, w11
        0x53027D35,                  # 0x3b90: lsr   w21, w9, #2
        0x531F7AB5,                  # 0x3b94: lsl   w21, w21, #1
        # clamp_511 @ 0x3b98
        0x52803FE9,                  # 0x3b98: mov   w9, #0x1ff (511)
        0x6B0902BF,                  # 0x3b9c: cmp   w21, w9
        0x1A958135,                  # 0x3ba0: csel  w21, w9, w21, hi
        enc_b(0x3ba4, 0x3e88),       # 0x3ba4: b     0x3e88
        NOP,                         # 0x3ba8
        NOP,                         # 0x3bac
        NOP,                         # 0x3bb0
        NOP,                         # 0x3bb4
    ]
    return p1, p2

def patch(src, dst):
    data = bytearray(open(src, "rb").read())
    assert len(data) == 29032, f"Unexpected size {len(data)}"
    assert struct.unpack_from("<I", data, 0x3b20)[0] == 0x90000028, "0x3b20 mismatch"
    assert struct.unpack_from("<I", data, 0x3b58)[0] == 0xB94002A8, "0x3b58 mismatch"
    assert struct.unpack_from("<I", data, 0x3bb4)[0] == 0x140000B5, "0x3bb4 mismatch"

    p1, p2 = build_patch()
    for i, ins in enumerate(p1):
        struct.pack_into("<I", data, 0x3b20 + i*4, ins)
    for i, ins in enumerate(p2):
        struct.pack_into("<I", data, 0x3b58 + i*4, ins)

    # Disassemble and verify with Capstone!
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    print("=== Verified Disassembly (0x3b20..0x3b2c) ===")
    for ins in md.disasm(bytes(data[0x3b20:0x3b2c]), 0x3b20):
        print(f"  {ins.address:#x}: {ins.mnemonic:8s} {ins.op_str}")
    print("=== Verified Disassembly (0x3b58..0x3bb8) ===")
    for ins in md.disasm(bytes(data[0x3b58:0x3bb8]), 0x3b58):
        print(f"  {ins.address:#x}: {ins.mnemonic:8s} {ins.op_str}")

    open(dst, "wb").write(data)
    print(f"\nWrote {dst} (SHA256={hashlib.sha256(data).hexdigest()})")

if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\work\re_fixes\android.hardware.lights-service.mediatek.stock"
    dst = sys.argv[2] if len(sys.argv) > 2 else r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\work\re_fixes\android.hardware.lights-service.mediatek"
    patch(src, dst)
