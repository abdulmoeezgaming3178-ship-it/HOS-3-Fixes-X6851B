#!/usr/bin/env python3
"""
patch_cameraserver_torch_x6851b.py - Native Android 16 Camera2 / HyperOS 3 Adjustable
Flashlight Intensity (1..100 -> AW36515 20-step 10..200mA via /sys/class/torch/torch/torch_level)
in /system/bin/cameraserver for Infinix Note 40 Pro (X6851B, MT6855 HIDL 2.6 vendor).

Patches:
  1. fixupTorchStrengthTags (0x13e940, 0x13e990, 0x13ebc0, 0x13ec10):
       ANDROID_FLASH_INFO_STRENGTH_MAXIMUM_LEVEL    = 100  (HyperOS 3 slider unlock)
       ANDROID_FLASH_INFO_STRENGTH_DEFAULT_LEVEL    = 50
       ANDROID_FLASH_TORCH_STRENGTH_MAX_LEVEL       = 100
       ANDROID_FLASH_TORCH_STRENGTH_DEFAULT_LEVEL   = 50
  2. HidlDeviceInfo3::getTorchStrengthLevel (0x14e9c0, inline):
       Returns this->mTorchStrengthLevel ([x0, #0xb8], or 50 if 0) and 0 (OK).
  3. HidlDeviceInfo3::turnOnTorchWithStrengthLevel (0x14e990 -> cave 0x381f00):
       - For Rear camera ("0"): if g_torch_active==0, calls orig_setTorchMode(this, 1)
         so camerahalserver fires torchModeStatusChange(AVAILABLE_ON) and tracks HAL state;
         then maps strength 1..100 -> 101..120 and writes to /sys/class/torch/torch/torch_level
         via raw ARM64 syscalls (openat/write/close), updates [x0, #0xb8] = strength & g_torch_active = 1.
       - Returns 0 (OK) so CameraService broadcasts onTorchStrengthLevelChanged.
  4. HidlDeviceInfo3::setTorchMode (0x14e820 -> cave):
       - On enabled==0 (OFF): if Rear ("0") and g_torch_active!=0, writes "0\n" to
         /sys/class/torch/torch/torch_level, clears g_torch_active=0 and [x0, #0xb8]=0,
         then falls through to orig_setTorchMode(this, 0) (displaced sub sp, sp, #0x70 + b 0x14e824).
       - On enabled==1 (ON): sets [x0, #0xb8]=50 and falls through to orig_setTorchMode(this, 1).
  5. PT_LOAD[1] (RX) filesz/memsz extended by +0x300 (0x2cdf00 -> 0x2ce200, VA 0x381f00..0x382200)
     and PT_LOAD[3] (RW .bss) memsz extended to 0xf40 (g_torch_active @ 0x3bcf20).
"""
import hashlib
import os
import shutil
import struct
import capstone

ROOT = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B"
RE = os.path.join(ROOT, "work", "re_fixes")
BACKUP_DIR = os.path.join(ROOT, "backups", "hos3_system")
os.makedirs(BACKUP_DIR, exist_ok=True)

SRC = os.path.join(RE, "cameraserver_hos3")
BAK = os.path.join(BACKUP_DIR, "cameraserver.orig")
DST = os.path.join(RE, "cameraserver_patched")

if not os.path.exists(BAK):
    shutil.copy2(SRC, BAK)

buf = bytearray(open(BAK, "rb").read())

# --- Tiny verified ARM64 assembler helpers ---
def b_imm(pc, target):
    diff = (target - pc) >> 2
    assert -(1 << 25) <= diff < (1 << 25)
    return 0x14000000 | (diff & 0x03ffffff)

def bl_imm(pc, target):
    diff = (target - pc) >> 2
    assert -(1 << 25) <= diff < (1 << 25)
    return 0x94000000 | (diff & 0x03ffffff)

def cbz_x(rt, pc, target):
    diff = (target - pc) >> 2
    return 0xb4000000 | ((diff & 0x7ffff) << 5) | rt

def cbz_w(rt, pc, target):
    diff = (target - pc) >> 2
    return 0x34000000 | ((diff & 0x7ffff) << 5) | rt

def cbnz_w(rt, pc, target):
    diff = (target - pc) >> 2
    return 0x35000000 | ((diff & 0x7ffff) << 5) | rt

def b_cond(cond, pc, target):
    # cond: eq=0, ne=1, hs=2, lo=3, mi=4, pl=5, gt=12, lt=11, ge=10, le=13
    diff = (target - pc) >> 2
    return 0x54000000 | ((diff & 0x7ffff) << 5) | cond

def adr_x(rd, pc, target):
    diff = target - pc
    assert -(1 << 20) <= diff < (1 << 20)
    immlo = diff & 3
    immhi = (diff >> 2) & 0x7ffff
    return 0x10000000 | (immlo << 29) | (immhi << 5) | rd

def adrp_x(rd, pc, target):
    diff = ((target & ~0xfff) - (pc & ~0xfff)) >> 12
    assert -(1 << 20) <= diff < (1 << 20)
    immlo = diff & 3
    immhi = (diff >> 2) & 0x7ffff
    return 0x90000000 | (immlo << 29) | (immhi << 5) | rd

def movz_w(rd, imm16):
    return 0x52800000 | ((imm16 & 0xffff) << 5) | rd

def movz_x(rd, imm16):
    return 0xd2800000 | ((imm16 & 0xffff) << 5) | rd

def movn_x(rd, imm16):
    # mov xD, #~(imm16) -> e.g. mov x0, #-100 => imm16 = 99
    return 0x92800000 | ((imm16 & 0xffff) << 5) | rd

def movn_w(rd, imm16):
    return 0x12800000 | ((imm16 & 0xffff) << 5) | rd

def mov_x(rd, rm):
    return 0xaa0003e0 | (rm << 16) | rd

def mov_w(rd, rm):
    return 0x2a0003e0 | (rm << 16) | rd

def add_x_imm(rd, rn, imm12):
    return 0x91000000 | ((imm12 & 0xfff) << 10) | (rn << 5) | rd

def sub_x_imm(rd, rn, imm12):
    return 0xd1000000 | ((imm12 & 0xfff) << 10) | (rn << 5) | rd

def add_w_imm(rd, rn, imm12):
    return 0x11000000 | ((imm12 & 0xfff) << 10) | (rn << 5) | rd

def sub_w_imm(rd, rn, imm12):
    return 0x51000000 | ((imm12 & 0xfff) << 10) | (rn << 5) | rd

def cmp_w_imm(rn, imm12):
    return 0x7100001f | ((imm12 & 0xfff) << 10) | (rn << 5)

def cmp_w_reg(rn, rm):
    return 0x6b00001f | (rm << 16) | (rn << 5)

def mul_w(rd, rn, rm):
    return 0x1b007c00 | (rm << 16) | (rn << 5) | rd

def msub_w(rd, rn, rm, ra):
    return 0x1b008000 | (rm << 16) | (ra << 10) | (rn << 5) | rd

def udiv_w(rd, rn, rm):
    return 0x1ac00800 | (rm << 16) | (rn << 5) | rd

def ldr_w_uoff(rt, rn, off):
    assert off % 4 == 0
    return 0xb9400000 | ((off // 4) << 10) | (rn << 5) | rt

def str_w_uoff(rt, rn, off):
    assert off % 4 == 0
    return 0xb9000000 | ((off // 4) << 10) | (rn << 5) | rt

def ldrb_uoff(rt, rn, off):
    return 0x39400000 | ((off & 0xfff) << 10) | (rn << 5) | rt

def ldrb_reg(rt, rn, rm):
    # ldrb wT, [xN, xM]
    return 0x38606800 | (rm << 16) | (rn << 5) | rt

def lsr_w_imm(rd, rn, shift):
    # lsr wD, wN, #shift => ubfm wD, wN, #shift, #31
    return 0x53007c00 | ((shift & 0x1f) << 16) | (rn << 5) | rd

def tbnz_w(rt, bit, pc, target):
    diff = (target - pc) >> 2
    return 0x37000000 | ((bit & 0x1f) << 19) | ((diff & 0x3fff) << 5) | rt

def strb_uoff(rt, rn, off):
    return 0x39000000 | ((off & 0xfff) << 10) | (rn << 5) | rt

def stp_pre(rt, rt2, rn, off):
    imm7 = (off // 8) & 0x7f
    return 0xa9800000 | (imm7 << 15) | (rt2 << 10) | (rn << 5) | rt

def ldp_post(rt, rt2, rn, off):
    imm7 = (off // 8) & 0x7f
    return 0xa8c00000 | (imm7 << 15) | (rt2 << 10) | (rn << 5) | rt

def stp_off(rt, rt2, rn, off):
    imm7 = (off // 8) & 0x7f
    return 0xa9000000 | (imm7 << 15) | (rt2 << 10) | (rn << 5) | rt

def ldp_off(rt, rt2, rn, off):
    imm7 = (off // 8) & 0x7f
    return 0xa9400000 | (imm7 << 15) | (rt2 << 10) | (rn << 5) | rt

RET = 0xd65f03c0
SVC0 = 0xd4000001
SP = 31
WZR = 31
XZR = 31

# ==============================================================================
# 1. Patch fixupTorchStrengthTags: max=100, default=50
# ==============================================================================
expected_mov_w8_1 = movz_w(8, 1)  # 0x52800028
for addr, val, desc in [
    (0x13e940, 50,  "ANDROID_FLASH_INFO_STRENGTH_DEFAULT_LEVEL = 50"),
    (0x13e990, 100, "ANDROID_FLASH_INFO_STRENGTH_MAXIMUM_LEVEL = 100"),
    (0x13ebc0, 100, "ANDROID_FLASH_TORCH_STRENGTH_MAX_LEVEL = 100"),
    (0x13ec10, 50,  "ANDROID_FLASH_TORCH_STRENGTH_DEFAULT_LEVEL = 50"),
]:
    cur = struct.unpack_from("<I", buf, addr)[0]
    assert cur == expected_mov_w8_1, f"Unexpected insn at {hex(addr)}: {hex(cur)}"
    struct.pack_into("<I", buf, addr, movz_w(8, val))
    print(f"[+] Patched {hex(addr)}: {desc}")

# ==============================================================================
# 2. Patch HidlDeviceInfo3::getTorchStrengthLevel inline at 0x14e9c0..0x14e9ec
#    status_t getTorchStrengthLevel(this=x0, int32_t* out=x1)
# ==============================================================================
# Verify original prologue at 0x14e9c0
assert struct.unpack_from("<I", buf, 0x14e9c0)[0] == 0xa9bf7bfd  # stp x29, x30, [sp, #-0x10]!
get_insns = [
    cbz_x(1, 0x14e9c0, 0x14e9dc),   # 0x14e9c0: cbz x1, err
    ldr_w_uoff(8, 0, 0xb8),         # 0x14e9c4: ldr w8, [x0, #0xb8]
    cbnz_w(8, 0x14e9c8, 0x14e9d0),  # 0x14e9c8: cbnz w8, store
    movz_w(8, 50),                  # 0x14e9cc: mov w8, #50 (default when off)
    str_w_uoff(8, 1, 0),            # 0x14e9d0: str w8, [x1]
    mov_w(0, WZR),                  # 0x14e9d4: mov w0, wzr (OK)
    RET,                            # 0x14e9d8: ret
    movn_w(0, 21),                  # 0x14e9dc: mov w0, #-22 (EINVAL)
    RET,                            # 0x14e9e0: ret
]
for i, w in enumerate(get_insns):
    struct.pack_into("<I", buf, 0x14e9c0 + i * 4, w)
print(f"[+] Patched HidlDeviceInfo3::getTorchStrengthLevel inline at 0x14e9c0 ({len(get_insns)} insns)")

# ==============================================================================
# 3. Build executable cave at 0x381f00..0x382200
#    BSS state: g_torch_active @ 0x3bcf20 (uint32_t)
# ==============================================================================
CAVE_BASE = 0x381f00
STR_ADDR  = 0x382180  # "/sys/class/torch/torch/torch_level\0"
BSS_ACTIVE = 0x3bcf20

# Write path string at STR_ADDR
path_bytes = b"/sys/class/torch/torch/torch_level\x00"
buf[STR_ADDR : STR_ADDR + len(path_bytes)] = path_bytes

# Helper builder with label resolution
class Asm:
    def __init__(self, base):
        self.base = base
        self.insns = []
        self.labels = {}
        self.fixups = []

    def pc(self):
        return self.base + len(self.insns) * 4

    def label(self, name):
        self.labels[name] = self.pc()

    def emit(self, word):
        self.insns.append(word)

    def emit_fixup(self, fn, target_label):
        idx = len(self.insns)
        pc = self.pc()
        self.insns.append(0)
        self.fixups.append((idx, pc, fn, target_label))

    def finalize(self):
        for idx, pc, fn, lbl in self.fixups:
            self.insns[idx] = fn(pc, self.labels[lbl])
        return b"".join(struct.pack("<I", w) for w in self.insns)

a = Asm(CAVE_BASE)

# ------------------------------------------------------------------
# Helper: write_torch_sysfs(int w0 = 0 or 101..120)
#   Writes ASCII decimal + '\n' to /sys/class/torch/torch/torch_level
#   using raw ARM64 Linux syscalls: openat(56), write(64), close(57).
#   Preserves callee-saved regs (uses x0..x8, sp buffer).
# ------------------------------------------------------------------
a.label("write_torch_sysfs")
a.emit(sub_x_imm(SP, SP, 0x20))          # stack buf at [sp, #0..15]
a.emit_fixup(lambda pc, tgt: cbnz_w(0, pc, tgt), "format_3digit")
# w0 == 0: store "0\n" (2 bytes)
a.emit(movz_w(9, ord('0')))
a.emit(strb_uoff(9, SP, 0))
a.emit(movz_w(9, 10))                    # '\n'
a.emit(strb_uoff(9, SP, 1))
a.emit(movz_x(2, 2))                     # len = 2
a.emit_fixup(b_imm, "do_open")

a.label("format_3digit")
# w0 in 101..120:
# d0 = '1' (hundreds), rem = w0 - 100 (1..20)
# d1 = rem / 10, d2 = rem - d1 * 10
a.emit(movz_w(9, ord('1')))
a.emit(strb_uoff(9, SP, 0))
a.emit(sub_w_imm(9, 0, 100))             # w9 = rem (1..20)
a.emit(movz_w(10, 10))
a.emit(udiv_w(11, 9, 10))                # w11 = tens (0..2)
a.emit(msub_w(12, 11, 10, 9))            # w12 = ones = w9 - w11*10
a.emit(add_w_imm(11, 11, ord('0')))
a.emit(add_w_imm(12, 12, ord('0')))
a.emit(strb_uoff(11, SP, 1))
a.emit(strb_uoff(12, SP, 2))
a.emit(movz_w(9, 10))                    # '\n'
a.emit(strb_uoff(9, SP, 3))
a.emit(movz_x(2, 4))                     # len = 4

a.label("do_open")
# Save len in x10 across openat
a.emit(mov_x(10, 2))
# openat(AT_FDCWD=-100, STR_ADDR, O_WRONLY=1, 0)
a.emit(movn_x(0, 99))                    # x0 = -100 (AT_FDCWD)
a.emit(adr_x(1, a.pc(), STR_ADDR))       # x1 = "/sys/class/torch/torch/torch_level"
a.emit(movz_x(2, 1))                     # x2 = O_WRONLY
a.emit(movz_x(3, 0))                     # x3 = 0
a.emit(movz_x(8, 56))                    # __NR_openat = 56
a.emit(SVC0)
a.emit(cmp_w_imm(0, 0))                  # fd < 0?
a.emit_fixup(lambda pc, tgt: b_cond(11, pc, tgt), "open_done")  # b.lt open_done
a.emit(mov_x(9, 0))                      # x9 = fd
# write(fd, sp, x10)
a.emit(add_x_imm(1, SP, 0))              # x1 = sp (buf)
a.emit(mov_x(2, 10))                     # x2 = len
a.emit(movz_x(8, 64))                    # __NR_write = 64
a.emit(SVC0)
# close(fd)
a.emit(mov_x(0, 9))
a.emit(movz_x(8, 57))                    # __NR_close = 57
a.emit(SVC0)

a.label("open_done")
a.emit(add_x_imm(SP, SP, 0x20))
a.emit(RET)

# ------------------------------------------------------------------
# Hook 1: hook_turnOnTorchWithStrengthLevel(this=x0, int32_t strength=w1)
#   Branched to from 0x14e990.
# ------------------------------------------------------------------
a.label("hook_turnOnTorchWithStrengthLevel")
a.emit(stp_pre(29, 30, SP, -0x20))
a.emit(stp_off(19, 20, SP, 0x10))
a.emit(mov_x(19, 0))                     # x19 = this
a.emit(mov_w(20, 1))                     # w20 = strength (1..100)

# Validate 1 <= w20 <= 100
a.emit(cmp_w_imm(20, 1))
a.emit_fixup(lambda pc, tgt: b_cond(11, pc, tgt), "strength_einval")  # b.lt
a.emit(cmp_w_imm(20, 100))
a.emit_fixup(lambda pc, tgt: b_cond(12, pc, tgt), "strength_einval")  # b.gt

# Check if Rear camera ("0": SSO len==2 at [x19,#0x20] and '0' at [x19,#0x21])
a.emit(ldrb_uoff(8, 19, 0x21))
a.emit(cmp_w_imm(8, ord('0')))
a.emit_fixup(lambda pc, tgt: b_cond(1, pc, tgt), "non_rear_torch")    # b.ne -> fallback to orig_setTorchMode

# Check g_torch_active at BSS_ACTIVE (0x3bcf20)
a.emit(adrp_x(8, a.pc(), BSS_ACTIVE))
a.emit(ldr_w_uoff(9, 8, BSS_ACTIVE & 0xfff))
a.emit_fixup(lambda pc, tgt: cbnz_w(9, pc, tgt), "already_active")

# Transitioning OFF -> ON: call orig_setTorchMode(x19, 1) so HAL fires AVAILABLE_ON
a.emit(mov_x(0, 19))
a.emit(movz_w(1, 1))
a.emit_fixup(bl_imm, "orig_setTorchMode")
a.emit_fixup(lambda pc, tgt: cbnz_w(0, pc, tgt), "strength_ret")  # abort if camera busy/error
# Mark g_torch_active = 1
a.emit(adrp_x(8, a.pc(), BSS_ACTIVE))
a.emit(movz_w(9, 1))
a.emit(str_w_uoff(9, 8, BSS_ACTIVE & 0xfff))

a.label("already_active")
# Compute torch_val = 101 + ((w20 - 1) * 19 + 49) / 99   -> 101..120
a.emit(sub_w_imm(8, 20, 1))              # w8 = strength - 1 (0..99)
a.emit(movz_w(9, 19))
a.emit(mul_w(8, 8, 9))                   # w8 = (strength - 1) * 19
a.emit(add_w_imm(8, 8, 49))              # + 49 (rounding)
a.emit(movz_w(9, 99))
a.emit(udiv_w(8, 8, 9))                  # / 99 (0..19)
a.emit(add_w_imm(0, 8, 101))             # w0 = 101..120
a.emit_fixup(bl_imm, "write_torch_sysfs")

# Store this->mTorchStrengthLevel = w20
a.emit(str_w_uoff(20, 19, 0xb8))
a.emit(mov_w(0, WZR))                    # return 0 (OK)
a.emit_fixup(b_imm, "strength_ret")

a.label("non_rear_torch")
a.emit(mov_x(0, 19))
a.emit(movz_w(1, 1))
a.emit_fixup(bl_imm, "orig_setTorchMode")
a.emit(str_w_uoff(20, 19, 0xb8))
a.emit_fixup(b_imm, "strength_ret")

a.label("strength_einval")
a.emit(movn_w(0, 21))                    # -22 (EINVAL)

a.label("strength_ret")
a.emit(ldp_off(19, 20, SP, 0x10))
a.emit(ldp_post(29, 30, SP, 0x20))
a.emit(RET)

# ------------------------------------------------------------------
# Hook 2: hook_setTorchMode(this=x0, bool enabled=w1)
#   Branched to from 0x14e820 (HidlDeviceInfo3::setTorchMode, vtable+0x00).
# ------------------------------------------------------------------
a.label("hook_setTorchMode")
a.emit_fixup(lambda pc, tgt: cbnz_w(1, pc, tgt), "set_torch_on")

# enabled == 0 (OFF): clear mTorchStrengthLevel = 0; if Rear && g_torch_active!=0 write "0\n"
a.emit(str_w_uoff(WZR, 0, 0xb8))
a.emit(ldrb_uoff(8, 0, 0x21))
a.emit(cmp_w_imm(8, ord('0')))
a.emit_fixup(lambda pc, tgt: b_cond(1, pc, tgt), "orig_setTorchMode")
a.emit(adrp_x(8, a.pc(), BSS_ACTIVE))
a.emit(ldr_w_uoff(9, 8, BSS_ACTIVE & 0xfff))
a.emit_fixup(lambda pc, tgt: cbz_w(9, pc, tgt), "orig_setTorchMode")
# Clear g_torch_active = 0 and write "0\n" to torch_level
a.emit(str_w_uoff(WZR, 8, BSS_ACTIVE & 0xfff))
a.emit(stp_pre(29, 30, SP, -0x20))
a.emit(stp_off(0, 1, SP, 0x10))
a.emit(mov_w(0, WZR))
a.emit_fixup(bl_imm, "write_torch_sysfs")
a.emit(ldp_off(0, 1, SP, 0x10))
a.emit(ldp_post(29, 30, SP, 0x20))
a.emit_fixup(b_imm, "orig_setTorchMode")

a.label("set_torch_on")
# Direct setTorchMode(true): store default strength 50 in [x0, #0xb8]
a.emit(movz_w(8, 50))
a.emit(str_w_uoff(8, 0, 0xb8))

a.label("orig_setTorchMode")
# Displaced instruction from 0x14e820: sub sp, sp, #0x70 (0xd101c3ff) + b 0x14e824
a.emit(0xd101c3ff)
a.emit(b_imm(a.pc(), 0x14e824))

# ------------------------------------------------------------------
# Hook 3: hook_torchModeStatusChange(this=x0, const std::string& devName=x1, int status=w2)
#   Branched to from 0x143420 (ProviderInfo::torchModeStatusChange).
#   If HAL drops Rear (".../0") torch to NOT_AVAILABLE(0) or AVAILABLE_OFF(1)
#   (e.g. camera opened while torch ON, or thermal shutoff) while g_torch_active!=0,
#   immediately release sysfs torch_level ("0\n") and clear g_torch_active=0.
# ------------------------------------------------------------------
a.label("hook_torchModeStatusChange")
a.emit(cmp_w_imm(2, 2))                    # status == AVAILABLE_ON (2)?
a.emit_fixup(lambda pc, tgt: b_cond(0, pc, tgt), "orig_torchModeStatusChange")  # b.eq
a.emit(adrp_x(8, a.pc(), BSS_ACTIVE))
a.emit(ldr_w_uoff(9, 8, BSS_ACTIVE & 0xfff))
a.emit_fixup(lambda pc, tgt: cbz_w(9, pc, tgt), "orig_torchModeStatusChange")   # fast path if inactive
# Verify devName ends with '0' (libc++ SSO: byte0 bit0==0, len=byte0>>1, last char at [x1, len])
a.emit(ldrb_uoff(9, 1, 0))
a.emit_fixup(lambda pc, tgt: tbnz_w(9, 0, pc, tgt), "orig_torchModeStatusChange")
a.emit(lsr_w_imm(9, 9, 1))
a.emit_fixup(lambda pc, tgt: cbz_w(9, pc, tgt), "orig_torchModeStatusChange")
a.emit(ldrb_reg(9, 1, 9))
a.emit(cmp_w_imm(9, ord('0')))
a.emit_fixup(lambda pc, tgt: b_cond(1, pc, tgt), "orig_torchModeStatusChange")  # b.ne
# Clear g_torch_active = 0 and write "0\n" to torch_level
a.emit(str_w_uoff(WZR, 8, BSS_ACTIVE & 0xfff))
a.emit(stp_pre(29, 30, SP, -0x30))
a.emit(stp_off(0, 1, SP, 0x10))
a.emit(stp_off(2, 3, SP, 0x20))
a.emit(mov_w(0, WZR))
a.emit_fixup(bl_imm, "write_torch_sysfs")
a.emit(ldp_off(2, 3, SP, 0x20))
a.emit(ldp_off(0, 1, SP, 0x10))
a.emit(ldp_post(29, 30, SP, 0x30))

a.label("orig_torchModeStatusChange")
# Displaced instruction from 0x143420: sub sp, sp, #0xa0 (0xd10283ff) + b 0x143424
a.emit(0xd10283ff)
a.emit(b_imm(a.pc(), 0x143424))

cave_bytes = a.finalize()
assert len(cave_bytes) <= (STR_ADDR - CAVE_BASE), f"Cave overflow: {len(cave_bytes)} > {STR_ADDR - CAVE_BASE}"
buf[CAVE_BASE : CAVE_BASE + len(cave_bytes)] = cave_bytes
print(f"[+] Wrote executable cave at {hex(CAVE_BASE)} ({len(cave_bytes)} bytes, end={hex(CAVE_BASE + len(cave_bytes))})")

# ==============================================================================
# 4. Patch entry branches at 0x14e990, 0x14e820, and 0x143420
# ==============================================================================
assert struct.unpack_from("<I", buf, 0x14e990)[0] == 0xa9bf7bfd  # stp x29, x30, [sp, #-0x10]!
assert struct.unpack_from("<I", buf, 0x14e820)[0] == 0xd101c3ff  # sub sp, sp, #0x70
assert struct.unpack_from("<I", buf, 0x143420)[0] == 0xd10283ff  # sub sp, sp, #0xa0
struct.pack_into("<I", buf, 0x14e990, b_imm(0x14e990, a.labels["hook_turnOnTorchWithStrengthLevel"]))
struct.pack_into("<I", buf, 0x14e820, b_imm(0x14e820, a.labels["hook_setTorchMode"]))
struct.pack_into("<I", buf, 0x143420, b_imm(0x143420, a.labels["hook_torchModeStatusChange"]))
print(f"[+] Hooked 0x14e990 -> {hex(a.labels['hook_turnOnTorchWithStrengthLevel'])}")
print(f"[+] Hooked 0x14e820 -> {hex(a.labels['hook_setTorchMode'])}")
print(f"[+] Hooked 0x143420 -> {hex(a.labels['hook_torchModeStatusChange'])}")

# ==============================================================================
# 5. Extend PT_LOAD[1] (RX) filesz/memsz by +0x300 and PT_LOAD[3] (.bss) memsz to 0xf40
# ==============================================================================
e_phoff = struct.unpack_from("<Q", buf, 0x20)[0]
e_phentsize, e_phnum = struct.unpack_from("<HH", buf, 0x36)
for i in range(e_phnum):
    off = e_phoff + i * e_phentsize
    p_type, p_flags, p_off, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from("<IIQQQQQQ", buf, off)
    if p_type == 1 and p_vaddr == 0xb4000:
        assert p_filesz == 0x2cdf00 and p_memsz == 0x2cdf00
        struct.pack_into("<QQ", buf, off + 32, 0x2ce200, 0x2ce200)
        print(f"[+] Extended PT_LOAD RX (0xb4000): filesz/memsz 0x2cdf00 -> 0x2ce200 (end 0x382200)")
    elif p_type == 1 and p_vaddr == 0x3bc000:
        assert p_memsz == 0xf18
        struct.pack_into("<Q", buf, off + 40, 0xf40)
        print(f"[+] Extended PT_LOAD RW (0x3bc000): memsz 0xf18 -> 0xf40 (g_torch_active @ 0x3bcf20)")

open(DST, "wb").write(buf)
sha = hashlib.sha256(buf).hexdigest()
print(f"[+] Wrote {DST} ({len(buf)} bytes, SHA256={sha})")

# ==============================================================================
# 6. Disassemble EVERY patched site & the entire cave with Capstone to verify!
# ==============================================================================
cs = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
print("\n=== VERIFY DISASM: 0x14e820, 0x14e990, 0x14e9c0..0x14e9e4 ===")
for ins in cs.disasm(bytes(buf[0x14e820:0x14e824]), 0x14e820):
    print(f"  0x{ins.address:06x}: {ins.mnemonic:8s} {ins.op_str}")
for ins in cs.disasm(bytes(buf[0x14e990:0x14e994]), 0x14e990):
    print(f"  0x{ins.address:06x}: {ins.mnemonic:8s} {ins.op_str}")
for ins in cs.disasm(bytes(buf[0x14e9c0:0x14e9e4]), 0x14e9c0):
    print(f"  0x{ins.address:06x}: {ins.mnemonic:8s} {ins.op_str}")

print(f"\n=== VERIFY DISASM: CAVE ({hex(CAVE_BASE)}..{hex(CAVE_BASE + len(cave_bytes))}) ===")
for ins in cs.disasm(bytes(buf[CAVE_BASE : CAVE_BASE + len(cave_bytes)]), CAVE_BASE):
    lbl = [k for k, v in a.labels.items() if v == ins.address]
    if lbl:
        print(f"<{lbl[0]}>:")
    print(f"  0x{ins.address:06x}: {ins.mnemonic:8s} {ins.op_str}")
