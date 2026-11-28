#!/usr/bin/env python3
"""
In-place ARM64 patcher for stock X6871 android.hardware.health-service.example.

Fixes the Transsion MT6895 power_supply unit mismatch where kernel sysfs nodes
  /sys/class/power_supply/battery/charge_full_design  (500000 -> 500 mAh)
  /sys/class/power_supply/battery/charge_full         (500000 -> 500 mAh)
  /sys/class/power_supply/battery/charge_counter      (375000 -> 375 mAh)
report in 10 uAh units instead of standard Android 1 uAh units.

Appends a 60-byte ARM64 helper into the zero-padded tail of PT_LOAD#1 (0x2db50,
well inside page 0x2d000..0x2e000) that calls BatteryMonitor::getIntField() and
scales values in (0, 1000000) by 10x, then redirects the 5 charge_full /
charge_full_design / charge_counter call sites:
  - 0x28ae8: BatteryMonitor::update() charge_full (+0x58)
  - 0x28b30: BatteryMonitor::update() charge_counter (+0x50)
  - 0x28ba0: BatteryMonitor::update() charge_full_design (+0x78)
  - 0x2a084: BatteryMonitor::getProperty(CHARGE_COUNTER) (+0x50)
  - 0x2a700: BatteryMonitor::dumpState() charge_counter (+0x50)
"""
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile

CAVE_VA = 0x2DB50
CAVE_LEN = 0x40
GET_INT_FIELD_VA = 0x29530
GET_PROP_CONT_VA = 0x2A100

ASM = f"""
.text
.org 0x{CAVE_VA:x}
getIntField_x10:
    stp     x29, x30, [sp, #-16]!
    bl      getIntField_target
    cmp     w0, #0
    b.le    1f
    mov     w9, #0x4240
    movk    w9, #0xf, lsl #16
    cmp     w0, w9
    b.ge    1f
    add     w0, w0, w0, lsl #2
    lsl     w0, w0, #1
1:
    ldp     x29, x30, [sp], #16
    ret

getProp_charge_counter:
    bl      getIntField_x10
    b       getPropCont_target
"""

def encode_bl(src_va, dst_va):
    diff = dst_va - src_va
    assert diff % 4 == 0
    imm26 = (diff >> 2) & 0x03FFFFFF
    return 0x94000000 | imm26

def encode_b(src_va, dst_va):
    diff = dst_va - src_va
    assert diff % 4 == 0
    imm26 = (diff >> 2) & 0x03FFFFFF
    return 0x14000000 | imm26

def main():
    if len(sys.argv) not in (3, 4):
        print(f"Usage: {sys.argv[0]} <stock_health_bin> <out_health_bin> [zig_exe]")
        return 1

    src, dst = sys.argv[1], sys.argv[2]
    zig = sys.argv[3] if len(sys.argv) == 4 else shutil.which("zig")
    if not zig:
        default_zig = r"C:\Users\Admin\Videos\X6871-Ports\HOS-3\tools\zig-x86_64-windows-0.17.1\zig.exe"
        if os.path.exists(default_zig):
            zig = default_zig
        else:
            raise RuntimeError("zig executable not found")

    data = bytearray(open(src, "rb").read())

    # Verify PT_LOAD #1 (exec) and zero-padded cave at 0x2db50..0x2db90
    e_phoff = struct.unpack_from("<Q", data, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 54)
    exec_ph_off = None
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_flags, p_off, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from("<IIQQQQQQ", data, off)
        if p_type == 1 and p_vaddr == 0x10000 and p_filesz == 0x1DB50:
            exec_ph_off = off
            break
    if exec_ph_off is None:
        raise ValueError("Expected stock PT_LOAD#1 at vaddr=0x10000 filesz=0x1db50")
    if any(b != 0 for b in data[CAVE_VA:CAVE_VA + CAVE_LEN]):
        raise ValueError("Cave at 0x2db50 is not zero-filled")

    # Verify all 5 stock branch instructions
    expected = [
        (0x28AE8, encode_bl(0x28AE8, GET_INT_FIELD_VA)),
        (0x28B30, encode_bl(0x28B30, GET_INT_FIELD_VA)),
        (0x28BA0, encode_bl(0x28BA0, GET_INT_FIELD_VA)),
        (0x2A084, encode_b(0x2A084, 0x2A0FC)),
        (0x2A700, encode_bl(0x2A700, GET_INT_FIELD_VA)),
    ]
    for va, exp_word in expected:
        got = struct.unpack_from("<I", data, va)[0]
        if got != exp_word:
            raise ValueError(f"Mismatch at 0x{va:x}: got 0x{got:08x}, expected 0x{exp_word:08x}")

    # Assemble cave with zig
    with tempfile.TemporaryDirectory() as td:
        s_path = os.path.join(td, "cave.S")
        o_path = os.path.join(td, "cave.o")
        bin_path = os.path.join(td, "cave.bin")
        ld_path = os.path.join(td, "link.ld")
        with open(s_path, "w", encoding="ascii") as f:
            f.write(ASM)
        with open(ld_path, "w", encoding="ascii") as f:
            f.write(
                f"getIntField_target = 0x{GET_INT_FIELD_VA:x};\n"
                f"getPropCont_target = 0x{GET_PROP_CONT_VA:x};\n"
                "SECTIONS { . = 0x0; .text : { *(.text) } }\n"
            )
        subprocess.check_call([zig, "cc", "-target", "aarch64-linux-musl", "-c", s_path, "-o", o_path])
        subprocess.check_call([zig, "ld.lld", "-T", ld_path, "--oformat=binary", o_path, "-o", bin_path])
        cave_bytes = open(bin_path, "rb").read()[CAVE_VA:]

    assert len(cave_bytes) <= CAVE_LEN, f"Cave too large: {len(cave_bytes)}"
    # 12 insns in getIntField_x10 = 48 bytes (0x30) -> getProp_charge_counter is at CAVE_VA + 0x30
    getprop_stub_va = CAVE_VA + 0x30
    assert struct.unpack_from("<I", cave_bytes, 0x04)[0] == encode_bl(CAVE_VA + 0x04, GET_INT_FIELD_VA), "Bad bl getIntField"
    assert struct.unpack_from("<I", cave_bytes, 0x2C)[0] == 0xD65F03C0, "Expected ret at cave+0x2c"
    assert struct.unpack_from("<I", cave_bytes, 0x30)[0] == encode_bl(CAVE_VA + 0x30, CAVE_VA), "Bad bl getIntField_x10"
    assert struct.unpack_from("<I", cave_bytes, 0x34)[0] == encode_b(CAVE_VA + 0x34, GET_PROP_CONT_VA), "Bad b getPropCont"

    data[CAVE_VA:CAVE_VA + len(cave_bytes)] = cave_bytes

    # Extend PT_LOAD#1 p_filesz and p_memsz to include cave (0x1db50 -> 0x1db90, still <= 0x1e000 page)
    new_sz = 0x1DB50 + CAVE_LEN
    struct.pack_into("<QQ", data, exec_ph_off + 32, new_sz, new_sz)

    # Patch the 5 call sites
    struct.pack_into("<I", data, 0x28AE8, encode_bl(0x28AE8, CAVE_VA))
    struct.pack_into("<I", data, 0x28B30, encode_bl(0x28B30, CAVE_VA))
    struct.pack_into("<I", data, 0x28BA0, encode_bl(0x28BA0, CAVE_VA))
    struct.pack_into("<I", data, 0x2A084, encode_b(0x2A084, getprop_stub_va))
    struct.pack_into("<I", data, 0x2A700, encode_bl(0x2A700, CAVE_VA))

    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(dst, "wb") as f:
        f.write(data)
    print(f"Wrote {dst} ({len(data)} bytes)")
    print(f"SHA256={hashlib.sha256(data).hexdigest()}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
