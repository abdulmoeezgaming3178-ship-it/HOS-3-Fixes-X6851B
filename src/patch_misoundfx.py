#!/usr/bin/env python3
"""
Patch stock Infinix X6871 libextensioneffect.so into a stateful Android 16 AIDL
MiSound audio effect shim (libmisoundfx.so, UUID 5b8e36a5-144a-4c38-b1d7-0002a5d5c51b).

HyperOS 3 MiSound.apk (HeadsetSettingsFragment, GeqView) and miui-framework.jar
(BaseEffectPresenter) require ro.vendor.audio.soundfx.type=mi so MiSoundUtils
instantiates android.media.audiofx.MiSound (UUID 5b8e36a5-144a-4c38-b1d7-0002a5d5c51b).
MiSound.setEnabled()/getEnabled() store and read state via vendor parameter 25;
other controls read/write single-int parameters (0..63) and 10-byte ASCII float
strings (param 0, band 0..15 for EQ levels).

This patcher transforms stock vendor/lib64/soundfx/libextensioneffect.so in place:
  1. DT_SONAME (0x4ca0): libextensioneffect.so -> libmisoundfx.so
  2. Implementation UUID (0x119a0): fa81dd00-... -> 5b8e36a5-144a-4c38-b1d7-0002a5d5c51b
  3. Extend RW .bss PT_LOAD p_memsz and .bss sh_size from 0x1a0 to 0x400:
       - 0x64200..0x642ff: uint32_t g_params[64] (zero-initialized -> MiSound off at boot)
       - 0x64300..0x643ff: char g_eq[16][16] (ASCII float strings for EQ bands)
  4. Hook ExtensionEffect::setParameterSpecific (0x1e968 -> cave 0x1e9c0):
       stores single-int params (psize=4, vsize=4, id<64) into g_params[id] and
       EQ float strings (psize=8, param0=0, band<16) into g_eq[band].
  5. Hook ExtensionEffect::getParameterSpecific (0x1f06c -> cave 0x1f1a4):
       parses the incoming request effect_param_t (psize, vsize, param bytes),
       allocates an exact 12 + align4(psize) + vsize zero-initialized reply,
       copies the requested param bytes, and fills g_params[id] (psize=4, vsize=4)
       or saved/default "0.0" float string (psize=8, vsize=10).
"""

import struct
import subprocess
import sys
from pathlib import Path

ORIG_SONAME = b"libextensioneffect.so\x00"
NEW_SONAME = b"libmisoundfx.so\x00"
ORIG_UUID = b"fa81dd00-588b-11ed-9b6a-0242ac120002\x00"
NEW_UUID = b"5b8e36a5-144a-4c38-b1d7-0002a5d5c51b\x00"

SONAME_OFF = 0x4ca0
UUID_OFF = 0x119a0
DSP_VADDR = 0x5CE00
DSP_MAX_SIZE = 0x60000 - DSP_VADDR
RX_LOAD_VADDR = 0x1C000
BSS_NEW_MEMSZ = 0x1000  # 0x64000..0x65000 (orig 0x1a0 + g_params@0x64200 + g_eq@0x64300 + g_dsp@0x64400)


# Minimal AArch64 instruction encoders
def enc_nop():
    return 0xD503201F

def enc_b(pc, target):
    diff = (target - pc) >> 2
    assert -(1 << 25) <= diff < (1 << 25)
    return 0x14000000 | (diff & 0x03FFFFFF)

def enc_bl(pc, target):
    diff = (target - pc) >> 2
    assert -(1 << 25) <= diff < (1 << 25)
    return 0x94000000 | (diff & 0x03FFFFFF)

def enc_bcond(pc, target, cond):
    # eq=0, ne=1, hs=2, lo=3, hi=8, ls=9
    diff = (target - pc) >> 2
    assert -(1 << 18) <= diff < (1 << 18)
    return 0x54000000 | ((diff & 0x7FFFF) << 5) | cond

def enc_cbz(pc, target, rt, is64=True):
    diff = (target - pc) >> 2
    assert -(1 << 18) <= diff < (1 << 18)
    sf = 1 if is64 else 0
    return (sf << 31) | 0x34000000 | ((diff & 0x7FFFF) << 5) | rt

def enc_cbnz(pc, target, rt, is64=True):
    diff = (target - pc) >> 2
    assert -(1 << 18) <= diff < (1 << 18)
    sf = 1 if is64 else 0
    return (sf << 31) | 0x35000000 | ((diff & 0x7FFFF) << 5) | rt

def enc_adrp(pc, target_page, rd):
    assert (target_page & 0xFFF) == 0
    immp = (target_page - (pc & ~0xFFF)) >> 12
    assert -(1 << 20) <= immp < (1 << 20)
    immlo = immp & 3
    immhi = (immp >> 2) & 0x7FFFF
    return 0x90000000 | (immlo << 29) | (immhi << 5) | rd

def enc_add_imm(rd, rn, imm12, is64=True):
    assert 0 <= imm12 < 4096
    sf = 1 if is64 else 0
    return (sf << 31) | 0x11000000 | (imm12 << 10) | (rn << 5) | rd

def enc_sub_imm(rd, rn, imm12, is64=True):
    assert 0 <= imm12 < 4096
    sf = 1 if is64 else 0
    return (sf << 31) | 0x51000000 | (imm12 << 10) | (rn << 5) | rd

def enc_cmp_imm(rn, imm12, is64=True):
    assert 0 <= imm12 < 4096
    sf = 1 if is64 else 0
    return (sf << 31) | 0x71000000 | (imm12 << 10) | (rn << 5) | 31

def enc_cmp_reg(rn, rm, is64=True):
    sf = 1 if is64 else 0
    return (sf << 31) | 0x6B000000 | (rm << 16) | (rn << 5) | 31

def enc_add_reg(rd, rn, rm, lsl=0, is64=True):
    sf = 1 if is64 else 0
    return (sf << 31) | 0x0B000000 | (rm << 16) | (lsl << 10) | (rn << 5) | rd

def enc_sub_reg(rd, rn, rm, is64=True):
    sf = 1 if is64 else 0
    return (sf << 31) | 0x4B000000 | (rm << 16) | (rn << 5) | rd

def enc_mov_reg(rd, rm, is64=True):
    sf = 1 if is64 else 0
    return (sf << 31) | 0x2A0003E0 | (rm << 16) | rd

def enc_movz(rd, imm16, shift=0, is64=False):
    sf = 1 if is64 else 0
    hw = shift // 16
    return (sf << 31) | 0x52800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rd

def enc_movk(rd, imm16, shift=0, is64=False):
    sf = 1 if is64 else 0
    hw = shift // 16
    return (sf << 31) | 0x72800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rd

def enc_csel(rd, rn, rm, cond, is64=True):
    sf = 1 if is64 else 0
    return (sf << 31) | 0x1A800000 | (rm << 16) | (cond << 12) | (rn << 5) | rd

def enc_and_w_not3(rd, rn):
    # and wd, wn, #0xfffffffc (N=0, immr=30, imms=29 -> 0x3fffffff ror 30 = 0xfffffffc)
    return 0x121E7400 | (rn << 5) | rd

def enc_ldr_uimm(rt, rn, off, is64=True):
    if is64:
        assert off % 8 == 0
        return 0xF9400000 | ((off // 8) << 10) | (rn << 5) | rt
    else:
        assert off % 4 == 0
        return 0xB9400000 | ((off // 4) << 10) | (rn << 5) | rt

def enc_str_uimm(rt, rn, off, is64=True):
    if is64:
        assert off % 8 == 0
        return 0xF9000000 | ((off // 8) << 10) | (rn << 5) | rt
    else:
        assert off % 4 == 0
        return 0xB9000000 | ((off // 4) << 10) | (rn << 5) | rt

def enc_ldp_64(rt, rt2, rn, off):
    assert off % 8 == 0
    imm7 = (off // 8) & 0x7F
    return 0xA9400000 | (imm7 << 15) | (rt2 << 10) | (rn << 5) | rt

def enc_stp_64(rt, rt2, rn, off):
    assert off % 8 == 0
    imm7 = (off // 8) & 0x7F
    return 0xA9000000 | (imm7 << 15) | (rt2 << 10) | (rn << 5) | rt

def enc_ldr_w_reg_lsl2(rt, rn, rm):
    # ldr wt, [xn, xm, lsl #2] (option=011 LSL/UXTX, S=1 -> scale by 4)
    return 0xB8607800 | (rm << 16) | (rn << 5) | rt

def enc_str_w_reg_lsl2(rt, rn, rm):
    # str wt, [xn, xm, lsl #2]
    return 0xB8207800 | (rm << 16) | (rn << 5) | rt

def enc_ldrb_reg_uxtx(rt, rn, rm):
    # ldrb wt, [xn, xm]
    return 0x38606800 | (rm << 16) | (rn << 5) | rt

def enc_strb_reg_uxtx(rt, rn, rm):
    # strb wt, [xn, xm]
    return 0x38206800 | (rm << 16) | (rn << 5) | rt

def enc_ldrb_uimm(rt, rn, off=0):
    return 0x39400000 | (off << 10) | (rn << 5) | rt


class AsmBlock:
    def __init__(self, base):
        self.base = base
        self.ops = []
        self.labels = {}

    def label(self, name):
        self.labels[name] = self.base + len(self.ops) * 4

    def emit(self, fn):
        self.ops.append(fn)

    def build(self):
        out = bytearray()
        for idx, op in enumerate(self.ops):
            pc = self.base + idx * 4
            word = op(pc, self.labels) if callable(op) else op
            out += struct.pack("<I", word)
        return bytes(out)


def build_set_param_cave():
    # Cave at 0x1e9c0..0x1eadc (max 284 bytes)
    a = AsmBlock(0x1E9C0)
    a.emit(enc_ldp_64(0, 1, 31, 0x10))            # ldp x0, x1, [sp, #0x10] (begin, end)
    a.emit(enc_sub_reg(2, 1, 0, True))            # sub x2, x1, x0 (len)
    a.emit(enc_cmp_imm(2, 20, True))              # cmp x2, #20
    a.emit(lambda pc, L: enc_bcond(pc, L["done"], 3))  # b.lo done
    a.emit(enc_ldr_uimm(3, 0, 4, False))          # ldr w3, [x0, #4] (psize)
    a.emit(enc_ldr_uimm(4, 0, 8, False))          # ldr w4, [x0, #8] (vsize)
    a.emit(enc_ldr_uimm(5, 0, 12, False))         # ldr w5, [x0, #12] (param0)
    a.emit(enc_cmp_imm(3, 4, False))              # cmp w3, #4
    a.emit(lambda pc, L: enc_bcond(pc, L["chk_eq"], 1))  # b.ne chk_eq
    a.emit(enc_cmp_imm(4, 4, False))              # cmp w4, #4
    a.emit(lambda pc, L: enc_bcond(pc, L["done"], 1))    # b.ne done
    a.emit(enc_cmp_imm(5, 64, False))             # cmp w5, #64
    a.emit(lambda pc, L: enc_bcond(pc, L["done"], 2))    # b.hs done
    a.emit(enc_ldr_uimm(6, 0, 16, False))         # ldr w6, [x0, #16] (value)
    a.emit(lambda pc, L: enc_adrp(pc, 0x64000, 7))
    a.emit(enc_add_imm(7, 7, 0x200, True))        # x7 = g_params
    a.emit(enc_str_w_reg_lsl2(6, 7, 5))           # str w6, [x7, x5, lsl #2]
    a.emit(lambda pc, L: enc_b(pc, L["done"]))

    a.label("chk_eq")
    a.emit(enc_cmp_imm(3, 8, False))              # cmp w3, #8
    a.emit(lambda pc, L: enc_bcond(pc, L["done"], 1))    # b.ne done
    a.emit(enc_cmp_imm(5, 2, False))              # cmp w5, #2 (MISOUND_PARAM_EQ_LEVEL = 2)
    a.emit(lambda pc, L: enc_bcond(pc, L["done"], 1))    # b.ne done
    # Round 23 EQ isolation: DolbyEqActivity's GeqView unconditionally writes param 2 to
    # libmisoundfx.so even while Dolby Atmos or DTS Sound is active. Drop param 2 writes
    # whenever Xiaomi Sound DSP is disabled (g_params[25] == 0) or DTS is active (g_params[60] != 0).
    a.emit(lambda pc, L: enc_adrp(pc, 0x64000, 7))
    a.emit(enc_add_imm(7, 7, 0x200, True))        # x7 = g_params
    a.emit(enc_ldr_uimm(8, 7, 25 * 4, False))     # ldr w8, [x7, #100] (g_params[25])
    a.emit(lambda pc, L: enc_cbz(pc, L["done"], 8, False))   # cbz w8, done
    a.emit(enc_ldr_uimm(8, 7, 60 * 4, False))     # ldr w8, [x7, #240] (g_params[60])
    a.emit(lambda pc, L: enc_cbnz(pc, L["done"], 8, False))  # cbnz w8, done
    a.emit(enc_ldr_uimm(6, 0, 16, False))         # ldr w6, [x0, #16] (band)
    a.emit(enc_cmp_imm(6, 16, False))             # cmp w6, #16
    a.emit(lambda pc, L: enc_bcond(pc, L["done"], 2))    # b.hs done
    a.emit(enc_sub_imm(8, 2, 20, True))           # x8 = len - 20
    a.emit(enc_cmp_reg(4, 8, True))               # cmp x4, x8
    a.emit(enc_csel(4, 4, 8, 9, True))            # x4 = min(vsize, len - 20)
    a.emit(enc_movz(9, 15, 0, False))             # w9 = 15
    a.emit(enc_cmp_reg(4, 9, True))               # cmp x4, #15
    a.emit(enc_csel(4, 4, 9, 9, True))            # x4 = min(x4, 15)
    a.emit(lambda pc, L: enc_adrp(pc, 0x64000, 7))
    a.emit(enc_add_imm(7, 7, 0x300, True))        # x7 = g_eq
    a.emit(enc_add_reg(7, 7, 6, 4, True))         # x7 = &g_eq[band][0]
    a.emit(enc_stp_64(31, 31, 7, 0))              # zero full 16-byte slot
    a.emit(enc_add_imm(8, 0, 20, True))           # x8 = src (ptr + 20)
    a.emit(enc_movz(9, 0, 0, False))              # x9 = 0

    a.label("eq_loop")
    a.emit(enc_cmp_reg(9, 4, True))               # cmp x9, x4
    a.emit(lambda pc, L: enc_bcond(pc, L["done"], 2))    # b.hs done
    a.emit(enc_ldrb_reg_uxtx(10, 8, 9))           # ldrb w10, [x8, x9]
    a.emit(enc_strb_reg_uxtx(10, 7, 9))           # strb w10, [x7, x9]
    a.emit(enc_add_imm(9, 9, 1, True))            # add x9, x9, #1
    a.emit(lambda pc, L: enc_b(pc, L["eq_loop"]))

    a.label("done")
    a.emit(lambda pc, L: enc_bl(pc, 0x5C750))     # ScopedAStatus::ok()
    a.emit(lambda pc, L: enc_b(pc, 0x1E994))
    code = a.build()
    assert len(code) <= (0x1EADC - 0x1E9C0), f"set cave too large: {len(code)}"
    return code


def build_get_param_cave():
    # Cave at 0x1f1a4..0x1f350 (max 428 bytes)
    # Live on entry: x22 = req ptr (or 0), [sp, #8] = req end (or 0)
    # Must preserve: x19, x20, x21, x22, x26, x27, [sp, #8]
    # Outputs before jump to 0x1f0ac: x25 = reply begin, x28 = reply end
    a = AsmBlock(0x1F1A4)
    a.emit(lambda pc, L: enc_cbz(pc, L["fallback"], 22, True))
    a.emit(enc_ldr_uimm(8, 31, 8, True))          # ldr x8, [sp, #8]
    a.emit(enc_sub_reg(8, 8, 22, True))           # x8 = req_len
    a.emit(enc_cmp_imm(8, 16, True))              # cmp x8, #16
    a.emit(lambda pc, L: enc_bcond(pc, L["fallback"], 3))  # b.lo fallback
    a.emit(enc_ldr_uimm(23, 22, 4, False))        # w23 = psize
    a.emit(enc_ldr_uimm(24, 22, 8, False))        # w24 = vsize
    a.emit(lambda pc, L: enc_cbz(pc, L["fallback"], 23, False))
    a.emit(enc_cmp_imm(23, 64, False))            # cmp w23, #64
    a.emit(lambda pc, L: enc_bcond(pc, L["fallback"], 8))  # b.hi fallback
    a.emit(enc_cmp_imm(24, 4095, False))          # cmp w24, #4095
    a.emit(lambda pc, L: enc_bcond(pc, L["fallback"], 8))  # b.hi fallback
    a.emit(enc_add_imm(9, 23, 3, False))          # w9 = psize + 3
    a.emit(enc_and_w_not3(9, 9))                  # w9 = paligned
    a.emit(enc_add_reg(10, 9, 24, 0, False))      # w10 = paligned + vsize
    a.emit(enc_add_imm(28, 10, 12, False))        # x28 = 12 + paligned + vsize
    a.emit(lambda pc, L: enc_b(pc, L["alloc"]))

    a.label("fallback")
    a.emit(enc_movz(23, 4, 0, False))             # w23 = 4
    a.emit(enc_movz(24, 4, 0, False))             # w24 = 4
    a.emit(enc_movz(28, 20, 0, False))            # x28 = 20

    a.label("alloc")
    a.emit(enc_mov_reg(0, 28, True))              # x0 = reply_len
    a.emit(lambda pc, L: enc_bl(pc, 0x5C5E0))     # operator new(reply_len)
    a.emit(enc_mov_reg(25, 0, True))              # x25 = reply_buf
    a.emit(enc_movz(9, 0, 0, False))              # x9 = 0

    a.label("zloop")
    a.emit(enc_cmp_reg(9, 28, True))
    a.emit(lambda pc, L: enc_bcond(pc, L["zdone"], 2))     # b.hs zdone
    a.emit(enc_strb_reg_uxtx(31, 25, 9))          # strb wzr, [x25, x9]
    a.emit(enc_add_imm(9, 9, 1, True))
    a.emit(lambda pc, L: enc_b(pc, L["zloop"]))

    a.label("zdone")
    a.emit(enc_str_uimm(23, 25, 4, False))        # reply.psize = w23
    a.emit(enc_str_uimm(24, 25, 8, False))        # reply.vsize = w24
    a.emit(lambda pc, L: enc_cbz(pc, L["finish"], 22, True))
    a.emit(enc_ldr_uimm(8, 31, 8, True))
    a.emit(enc_sub_reg(8, 8, 22, True))           # x8 = req_len
    a.emit(enc_cmp_imm(8, 12, True))
    a.emit(lambda pc, L: enc_bcond(pc, L["finish"], 9))    # b.ls finish
    a.emit(enc_sub_imm(8, 8, 12, True))           # x8 = req_len - 12
    a.emit(enc_add_imm(9, 23, 3, False))
    a.emit(enc_and_w_not3(9, 9))                  # x9 = paligned
    a.emit(enc_cmp_reg(9, 8, True))
    a.emit(enc_csel(10, 9, 8, 9, True))           # x10 = min(paligned, req_len - 12)
    a.emit(enc_movz(11, 0, 0, False))

    a.label("ploop")
    a.emit(enc_cmp_reg(11, 10, True))
    a.emit(lambda pc, L: enc_bcond(pc, L["pdone"], 2))     # b.hs pdone
    a.emit(enc_add_imm(12, 11, 12, True))
    a.emit(enc_ldrb_reg_uxtx(13, 22, 12))
    a.emit(enc_strb_reg_uxtx(13, 25, 12))
    a.emit(enc_add_imm(11, 11, 1, True))
    a.emit(lambda pc, L: enc_b(pc, L["ploop"]))

    a.label("pdone")
    a.emit(enc_add_imm(10, 25, 12, True))
    a.emit(enc_add_reg(10, 10, 9, 0, True))       # x10 = val_ptr = x25 + 12 + paligned
    a.emit(enc_ldr_uimm(11, 25, 12, False))       # w11 = param0
    a.emit(enc_cmp_imm(23, 4, False))
    a.emit(lambda pc, L: enc_bcond(pc, L["chk_flt"], 1))   # b.ne chk_flt
    a.emit(enc_cmp_imm(24, 4, False))
    a.emit(lambda pc, L: enc_bcond(pc, L["finish"], 1))    # b.ne finish
    a.emit(enc_cmp_imm(11, 64, False))
    a.emit(lambda pc, L: enc_bcond(pc, L["finish"], 2))    # b.hs finish
    a.emit(lambda pc, L: enc_adrp(pc, 0x64000, 12))
    a.emit(enc_add_imm(12, 12, 0x200, True))      # x12 = g_params
    a.emit(enc_ldr_w_reg_lsl2(13, 12, 11))        # w13 = g_params[param0]
    a.emit(enc_str_uimm(13, 10, 0, False))        # *val_ptr = w13
    a.emit(lambda pc, L: enc_b(pc, L["finish"]))

    a.label("chk_flt")
    a.emit(enc_cmp_imm(23, 8, False))
    a.emit(lambda pc, L: enc_bcond(pc, L["finish"], 1))
    a.emit(enc_cmp_imm(24, 10, False))
    a.emit(lambda pc, L: enc_bcond(pc, L["finish"], 1))
    a.emit(enc_movz(14, 0x2E30, 0, False))        # "0."
    a.emit(enc_movk(14, 0x0030, 16, False))       # "0.0\0"
    a.emit(enc_str_uimm(14, 10, 0, False))
    a.emit(enc_cmp_imm(11, 2, False))             # cmp w11, #2 (MISOUND_PARAM_EQ_LEVEL = 2)
    a.emit(lambda pc, L: enc_bcond(pc, L["finish"], 1))  # b.ne finish
    a.emit(enc_ldr_uimm(12, 25, 16, False))       # w12 = band
    a.emit(enc_cmp_imm(12, 16, False))
    a.emit(lambda pc, L: enc_bcond(pc, L["finish"], 2))
    a.emit(lambda pc, L: enc_adrp(pc, 0x64000, 13))
    a.emit(enc_add_imm(13, 13, 0x300, True))      # x13 = g_eq
    a.emit(enc_add_reg(13, 13, 12, 4, True))      # x13 = &g_eq[band][0]
    a.emit(enc_ldrb_uimm(14, 13, 0))
    a.emit(lambda pc, L: enc_cbz(pc, L["finish"], 14, False))
    a.emit(enc_movz(11, 0, 0, False))

    a.label("floop")
    a.emit(enc_cmp_imm(11, 10, True))
    a.emit(lambda pc, L: enc_bcond(pc, L["finish"], 2))
    a.emit(enc_ldrb_reg_uxtx(14, 13, 11))
    a.emit(enc_strb_reg_uxtx(14, 10, 11))
    a.emit(enc_add_imm(11, 11, 1, True))
    a.emit(lambda pc, L: enc_b(pc, L["floop"]))

    a.label("finish")
    a.emit(enc_add_reg(28, 25, 28, 0, True))      # x28 = reply_buf + reply_len
    a.emit(lambda pc, L: enc_b(pc, 0x1F0AC))
    code = a.build()
    assert len(code) <= (0x1F350 - 0x1F1A4), f"get cave too large: {len(code)}"
    return code


def patch_elf_segments(buf: bytearray, dsp_end_va: int, new_bss_memsz: int = BSS_NEW_MEMSZ):
    # Parse ELF64 headers to extend:
    #   1. RX PT_LOAD @ 0x1c000 so p_filesz & p_memsz include embedded DSP @ 0x5ce00..dsp_end_va
    #   2. RW .bss PT_LOAD @ 0x64000 and .bss SHT_NOBITS from 0x1a0 to new_bss_memsz
    assert buf[:4] == b"\x7fELF" and buf[4] == 2
    e_phoff, e_shoff = struct.unpack_from("<QQ", buf, 32)
    e_phentsize, e_phnum, e_shentsize, e_shnum = struct.unpack_from("<HHHH", buf, 54)

    rx_patched = False
    ph_patched = False
    new_rx_sz = ((dsp_end_va - RX_LOAD_VADDR) + 15) & ~15
    assert RX_LOAD_VADDR + new_rx_sz <= 0x60000, f"RX segment overlaps RW PT_LOAD: 0x{RX_LOAD_VADDR + new_rx_sz:x}"

    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from("<IIQQQQQQ", buf, off)
        if p_type == 1 and p_vaddr == RX_LOAD_VADDR and p_offset == RX_LOAD_VADDR:
            assert p_filesz == 0x40DF0 and p_memsz == 0x40DF0, f"unexpected RX PT_LOAD sizes: 0x{p_filesz:x}/0x{p_memsz:x}"
            struct.pack_into("<QQ", buf, off + 32, new_rx_sz, new_rx_sz)
            rx_patched = True
        elif p_type == 1 and p_vaddr == 0x64000:
            assert p_memsz == 0x1A0, f"unexpected PT_LOAD memsz: 0x{p_memsz:x}"
            struct.pack_into("<Q", buf, off + 40, new_bss_memsz)
            ph_patched = True
    assert rx_patched, "RX PT_LOAD @ 0x1c000 not found"
    assert ph_patched, "PT_LOAD @ 0x64000 not found"

    sh_patched = False
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size = struct.unpack_from("<IIQQQQ", buf, off)
        if sh_type == 8 and sh_addr == 0x64000:  # SHT_NOBITS
            assert sh_size == 0x1A0, f"unexpected .bss sh_size: 0x{sh_size:x}"
            struct.pack_into("<Q", buf, off + 32, new_bss_memsz)
            sh_patched = True
            break
    assert sh_patched, ".bss section @ 0x64000 not found"


def compile_dsp_blob() -> bytes:
    src_dir = Path(__file__).resolve().parent
    root_dir = src_dir.parent.parent
    zig = root_dir / "tools" / "zig-x86_64-windows-0.17.1" / "zig.exe"
    dsp_c = src_dir / "misound_dsp.c"
    dsp_ld = src_dir / "misound_dsp.ld"
    tmp_dir = root_dir / "work"
    tmp_dir.mkdir(exist_ok=True)
    obj_p = tmp_dir / "_misound_dsp.o"
    bin_p = tmp_dir / "_misound_dsp.bin"

    subprocess.run([
        str(zig), "cc", "-target", "aarch64-freestanding-none", "-O2",
        "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-pic", "-fno-pie", "-mcmodel=small", "-fno-jump-tables",
        "-c", str(dsp_c), "-o", str(obj_p),
    ], check=True)
    subprocess.run([
        str(zig), "ld.lld", "-T", str(dsp_ld), "--oformat=binary",
        str(obj_p), "-o", str(bin_p),
    ], check=True)
    blob = bin_p.read_bytes()
    obj_p.unlink(missing_ok=True)
    bin_p.unlink(missing_ok=True)
    assert 0 < len(blob) <= DSP_MAX_SIZE, f"DSP blob too large: {len(blob)} > {DSP_MAX_SIZE}"
    return blob


def patch(src_path: Path, dst_path: Path):
    buf = bytearray(src_path.read_bytes())

    # 1. DT_SONAME
    assert buf[SONAME_OFF:SONAME_OFF + len(ORIG_SONAME)] == ORIG_SONAME, "SONAME mismatch"
    buf[SONAME_OFF:SONAME_OFF + len(ORIG_SONAME)] = NEW_SONAME.ljust(len(ORIG_SONAME), b"\x00")

    # 2. Implementation UUID
    assert buf[UUID_OFF:UUID_OFF + len(ORIG_UUID)] == ORIG_UUID, "UUID mismatch"
    buf[UUID_OFF:UUID_OFF + len(ORIG_UUID)] = NEW_UUID

    # 3. Compile & embed freestanding ARM64 stereo float DSP into zero-padded RX gap @ 0x5ce00
    dsp_blob = compile_dsp_blob()
    assert all(b == 0 for b in buf[DSP_VADDR:DSP_VADDR + len(dsp_blob)]), "RX gap @ 0x5ce00 is not empty"
    buf[DSP_VADDR:DSP_VADDR + len(dsp_blob)] = dsp_blob

    # 4. Extend RX PT_LOAD (to cover 0x5ce00+len) & .bss PT_LOAD/SHT_NOBITS (to 0x1000)
    patch_elf_segments(buf, DSP_VADDR + len(dsp_blob), BSS_NEW_MEMSZ)

    # 5. Verify & patch setParameterSpecific
    assert struct.unpack_from("<I", buf, 0x1E89C)[0] == 0x37000920  # tbnz w0, #0, #0x1e9c0
    assert struct.unpack_from("<I", buf, 0x1E90C)[0] == 0x37000A20  # tbnz w0, #0, #0x1ea50
    assert struct.unpack_from("<I", buf, 0x1E968)[0] == 0x9400F77A  # bl #0x5c750
    struct.pack_into("<I", buf, 0x1E89C, enc_nop())
    struct.pack_into("<I", buf, 0x1E90C, enc_nop())
    struct.pack_into("<I", buf, 0x1E968, enc_b(0x1E968, 0x1E9C0))
    set_cave = build_set_param_cave()
    buf[0x1E9C0:0x1E9C0 + len(set_cave)] = set_cave

    # 6. Verify & patch getParameterSpecific
    assert struct.unpack_from("<I", buf, 0x1EEE8)[0] == 0x370015E0  # tbnz w0, #0, #0x1f1a4
    assert struct.unpack_from("<I", buf, 0x1EF80)[0] == 0x370015A0  # tbnz w0, #0, #0x1f234
    assert struct.unpack_from("<I", buf, 0x1EFF0)[0] == 0x370016A0  # tbnz w0, #0, #0x1f2c4
    assert struct.unpack_from("<I", buf, 0x1F06C)[0] == 0xA95E2337  # ldp x23, x8, [x25, #0x1e0]
    struct.pack_into("<I", buf, 0x1EEE8, enc_nop())
    struct.pack_into("<I", buf, 0x1EF80, enc_nop())
    struct.pack_into("<I", buf, 0x1EFF0, enc_nop())
    struct.pack_into("<III", buf, 0x1F06C,
                     enc_stp_64(31, 31, 31, 0x30),   # stp xzr, xzr, [sp, #0x30]
                     enc_str_uimm(31, 31, 0x40, True),  # str xzr, [sp, #0x40]
                     enc_b(0x1F074, 0x1F1A4))
    get_cave = build_get_param_cave()
    buf[0x1F1A4:0x1F1A4 + len(get_cave)] = get_cave

    # 7. Hook ExtensionEffect::effectProcessImpl @ 0x1f5d0 -> tail-branch directly to
    #    misound_effect_process @ 0x5ce00 (real-time 48 kHz HPF + 10-band GEQ + scenarios +
    #    soft-clip limiter when g_params[25]!=0; zero-copy passthrough when g_params[25]==0).
    orig_entry = struct.unpack_from("<I", buf, 0x1F5D0)[0]
    assert orig_entry == 0xD10143FF, f"unexpected effectProcessImpl prologue: 0x{orig_entry:08x}"
    struct.pack_into("<I", buf, 0x1F5D0, enc_b(0x1F5D0, DSP_VADDR))

    dst_path.write_bytes(buf)
    print(f"Patched {src_path} -> {dst_path} ({len(buf)} bytes)")
    print(f"  setParameterSpecific cave: {len(set_cave)} bytes @ 0x1e9c0")
    print(f"  getParameterSpecific cave: {len(get_cave)} bytes @ 0x1f1a4")
    print(f"  Embedded ARM64 DSP blob:   {len(dsp_blob)} bytes @ 0x{DSP_VADDR:05x}..0x{DSP_VADDR + len(dsp_blob):05x}")
    print(f"  effectProcessImpl hook:    b 0x{DSP_VADDR:05x} @ 0x1f5d0 (BSS 0x{BSS_NEW_MEMSZ:x})")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_libextensioneffect.so> <out_libmisoundfx.so>")
        sys.exit(1)
    patch(Path(sys.argv[1]), Path(sys.argv[2]))
