#!/usr/bin/env python3
"""
Surgical ARM64 ELF patcher for vendor.xiaomi.hardware.micharge-service on Infinix X6871.

Performs five verified patches without changing ELF size, section layout, or dynamic symbols:
  1. End-to-End Hardware Bypass Charging via AIDL TX 43 (IMiCharge.setMiChargePath):
     - Strictly matches ONLY exact 4-char ("smart_chg", "1025"/"1024") from
       SideRoadChargeManager (rejects MiuiBatteryIntelligence 1-char "1"/"5"/"9"
       scene flags so normal charging never disconnects automatically), writing BOTH:
         (a) /sys/devices/platform/charger/bypass_charger (0x5af2c)
         (b) /sys/devices/platform/charger/tran_aichg_disable_charger (0x5a910,
             Transsion #MG-CHG(Bypass) node, stored in unused primary_dvchg/fast_chg_indicator
             string slot 0x1c1fd..0x1c25a; identical u:object_r:sysfs_aichg_file:s0 context).
       Stops real battery charge current on both AC/PD wall chargers and USB hosts.
  2. Low-Heat Worker Polling Sleep (0x47ab4..0x47adc):
     - Sets idle poll (w22==0) to 900 ms (0x35a4e900 ns < 1s; strictly POSIX
       clock_nanosleep-valid with tv_sec=0) and steady screen-on/charging poll
       (w22!=0) to 850 ms (0x32a9f880 ns, down from 350 ms -> ~60% lower CPU/heat),
       while keeping 50 ms plug-in burst (w19!=0) and 350 ms 20-iter transition
       poll (w23!=0) for instant 45W charger detection.
  3. Reliable 45W Quick Charge Detection & Lockscreen 45W MAX Animation (0x5b618..0x5bb9c):
     - Redirects the absent primary_dvchg/present (0x5b618) and fast_chg_indicator (0x5b62c)
       reads to X6871's live /sys/devices/platform/charger/Pump_Express (0x1c1d3, len 42),
       so Pump_Express > 0 immediately activates fast charge while freeing 93 bytes at 0x1c1fd.
     - Lowers fast-charge thresholds to ta_power > 9 (0x5b774), adapter_capacity > 9 (0x5b788),
       and ADC_Charger_Voltage >= 5500 mV (0x5b778, 0x5b8cc, 0x5b920) so 45W PD/PE/TFCP
       never drops to Normal during taper while PC USB (~4850 mV, Pump_Express=0) stays Normal.
     - Upgrades fast-charge quick_charge_type at 0x5bb9c from 3 -> 4 (STRONG_SUPER_QUICK_CHARGE)
       for HyperOS 3 45W MAX lockscreen animation + live decimal SOC.
  4. Real Hardware Decimal SOC (0x1bfed, 0xdb930, 0xdb940):
     - Redirects unused tran-auto-test/ui_soc + /proc/ui_soc_decimal to X6871's live
       /sys/devices/platform/charger/charge_decimal_level (50B).

Usage:
    python patch_micharge.py <orig_micharge_service> <out_micharge_service>
"""

import hashlib
import os
import struct
import sys

try:
    from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs
except ImportError:
    Cs = None


def enc_adr(pc: int, rd: int, target: int) -> int:
    imm = target - pc
    assert -(1 << 20) <= imm < (1 << 20)
    immlo = imm & 0x3
    immhi = (imm >> 2) & 0x7FFFF
    return 0x10000000 | (immlo << 29) | (immhi << 5) | (rd & 0x1F)


def enc_b(pc: int, target: int) -> int:
    delta = (target - pc) >> 2
    assert -(1 << 25) <= delta < (1 << 25)
    return 0x14000000 | (delta & 0x03FFFFFF)


def enc_bl(pc: int, target: int) -> int:
    delta = (target - pc) >> 2
    assert -(1 << 25) <= delta < (1 << 25)
    return 0x94000000 | (delta & 0x03FFFFFF)


def enc_b_cond(pc: int, target: int, cond: int) -> int:
    delta = (target - pc) >> 2
    assert -(1 << 18) <= delta < (1 << 18)
    return 0x54000000 | ((delta & 0x7FFFF) << 5) | (cond & 0xF)


def enc_cmp_x_imm(rn: int, imm12: int) -> int:
    return 0xF100001F | ((imm12 & 0xFFF) << 10) | ((rn & 0x1F) << 5)


def enc_cmp_w_imm(rn: int, imm12: int) -> int:
    return 0x7100001F | ((imm12 & 0xFFF) << 10) | ((rn & 0x1F) << 5)


def enc_ldrb_uimm(rt: int, rn: int, imm12: int) -> int:
    return 0x39400000 | ((imm12 & 0xFFF) << 10) | ((rn & 0x1F) << 5) | (rt & 0x1F)


def enc_movz_w(rd: int, imm16: int, shift: int = 0) -> int:
    hw = shift // 16
    return 0x52800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | (rd & 0x1F)


def enc_movk_w(rd: int, imm16: int, shift: int = 0) -> int:
    hw = shift // 16
    return 0x72800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | (rd & 0x1F)


def enc_mov_w(rd: int, rm: int) -> int:
    # orr wd, wzr, wm
    return 0x2A0003E0 | ((rm & 0x1F) << 16) | (rd & 0x1F)


def va2off(elf: bytes, va: int) -> int:
    e_phoff = struct.unpack_from("<Q", elf, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 54)
    for i in range(e_phnum):
        p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from(
            "<IIQQQQQQ", elf, e_phoff + i * e_phentsize
        )
        if p_type == 1 and p_vaddr <= va < p_vaddr + p_filesz:
            return p_offset + (va - p_vaddr)
    raise ValueError(f"VA 0x{va:x} not mapped in PT_LOAD")


AICHG_DISABLE_VA = 0x1C1FD
AICHG_DISABLE_PATH = b"/sys/devices/platform/charger/tran_aichg_disable_charger"
assert len(AICHG_DISABLE_PATH) == 56  # 0x38


def enc_ldr_w_uimm(rt: int, rn: int, imm12_words: int = 0) -> int:
    return 0xB9400000 | ((imm12_words & 0xFFF) << 10) | ((rn & 0x1F) << 5) | (rt & 0x1F)


def enc_sub_w(rd: int, rn: int, rm: int) -> int:
    return 0x4B000000 | ((rm & 0x1F) << 16) | ((rn & 0x1F) << 5) | (rd & 0x1F)


def enc_ror_w(rd: int, rn: int, shift: int) -> int:
    # extr wd, wn, wn, #shift
    return 0x13800000 | ((rn & 0x1F) << 16) | ((shift & 0x1F) << 10) | ((rn & 0x1F) << 5) | (rd & 0x1F)


def build_tx43_handler() -> list[tuple[int, int]]:
    """Build 30 ARM64 instructions at VA 0x4c2a8..0x4c31c matching ONLY exact '1024'/'1025'."""
    base = 0x4C2A8
    ret_ok = base + 29 * 4     # 0x4c31c
    assert ret_ok == 0x4C31C

    insns = [
        # Validate path == "smart_chg" (len 9, path[0]=='s', path[5]=='_')
        enc_cmp_x_imm(2, 9),                                    # 00: cmp x2, #9
        enc_b_cond(base + 1 * 4, ret_ok, 1),                    # 01: b.ne ret_ok
        enc_ldrb_uimm(9, 1, 0),                                 # 02: ldrb w9, [x1]
        enc_cmp_w_imm(9, ord("s")),                             # 03: cmp w9, #'s'
        enc_b_cond(base + 4 * 4, ret_ok, 1),                    # 04: b.ne ret_ok
        enc_ldrb_uimm(9, 1, 5),                                 # 05: ldrb w9, [x1, #5]
        enc_cmp_w_imm(9, ord("_")),                             # 06: cmp w9, #'_'
        enc_b_cond(base + 7 * 4, ret_ok, 1),                    # 07: b.ne ret_ok
        # Strictly match exact 4-byte "1024" (0x34323031 -> 0) or "1025" (0x35323031 -> 1).
        # Rejects MiuiBatteryIntelligence values ("1","5","9","2","4","8","257","513",etc.).
        enc_cmp_x_imm(4, 4),                                    # 08: cmp x4, #4
        enc_b_cond(base + 9 * 4, ret_ok, 1),                    # 09: b.ne ret_ok
        enc_ldr_w_uimm(9, 3, 0),                                # 10: ldr w9, [x3]
        enc_movz_w(10, 0x3031, 0),                              # 11: mov w10, #0x3031 ("10")
        enc_movk_w(10, 0x3432, 16),                             # 12: movk w10, #0x3432, lsl #16 ("24")
        enc_sub_w(9, 9, 10),                                    # 13: sub w9, w9, w10 ("1024"->0, "1025"->0x01000000)
        enc_ror_w(0, 9, 24),                                    # 14: ror w0, w9, #24 ("1024"->0, "1025"->1, else>=2)
        enc_cmp_w_imm(0, 1),                                    # 15: cmp w0, #1
        enc_b_cond(base + 16 * 4, ret_ok, 8),                   # 16: b.hi ret_ok (unsigned > 1 -> ignore)
        # Write BOTH bypass_charger (0x5af2c) and tran_aichg_disable_charger (0x5a910)
        0xA9BE7BFD,                                             # 17: stp x29, x30, [sp, #-0x20]!
        0xA9014FE8,                                             # 18: stp x8, x19, [sp, #0x10]
        enc_mov_w(19, 0),                                       # 19: mov w19, w0
        enc_bl(base + 20 * 4, 0x5AF2C),                         # 20: bl write_bypass_charger(w0)
        enc_adr(base + 21 * 4, 0, AICHG_DISABLE_VA),            # 21: adr x0, tran_aichg_disable_charger
        enc_movz_w(1, len(AICHG_DISABLE_PATH), 0),              # 22: mov w1, #0x38
        enc_mov_w(2, 19),                                       # 23: mov w2, w19
        enc_bl(base + 24 * 4, 0x5A910),                         # 24: bl write_sysfs_int(x0, w1, w2)
        0xA9414FE8,                                             # 25: ldp x8, x19, [sp, #0x10]
        0xA8C27BFD,                                             # 26: ldp x29, x30, [sp], #0x20
        0xD503201F,                                             # 27: nop
        0xD503201F,                                             # 28: nop
        # ret_ok (29):
        enc_b(base + 29 * 4, 0xD0D24),                          # 29: b Status::ok()
    ]
    assert len(insns) == 30
    return [(base + i * 4, w) for i, w in enumerate(insns)]


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <orig_micharge_service> <out_micharge_service>")
        return 1
    src, dst = sys.argv[1], sys.argv[2]
    buf = bytearray(open(src, "rb").read())

    # 1. Verify expected originals before touching anything
    off_4c2a4 = va2off(buf, 0x4C2A4)
    orig_4c2a4 = struct.unpack_from("<I", buf, off_4c2a4)[0]
    if orig_4c2a4 != enc_bl(0x4C2A4, 0xD31F8):
        raise ValueError(f"Unexpected insn at 0x4c2a4: 0x{orig_4c2a4:08x}")

    r_off, r_info, r_add = struct.unpack_from("<QQQ", buf, 0x1FC0)
    if (r_off, r_info, r_add) != (0xDAC50, 0x403, 0x4C214):
        raise ValueError(f"Unexpected RELA at 0x1fc0: {(hex(r_off), hex(r_info), hex(r_add))}")

    # 2. Worker sleep, Pump_Express fast-charge wire-up, 45W thresholds & qc_type=4
    insn_patches = [
        # steady active/charging (w22!=0): 350 ms (0x14dc9380) -> 850 ms (0x32a9f880, < 1s tv_sec=0 safe)
        (0x47AB4, enc_movz_w(9, 0x9380, 0), enc_movz_w(9, 0xF880, 0)),
        (0x47ACC, enc_movk_w(9, 0x14DC, 16), enc_movk_w(9, 0x32A9, 16)),
        # idle (w22==0): 600 ms (0x23c34600) -> 900 ms (0x35a4e900) [MUST stay < 1_000_000_000 ns since tv_sec=0!]
        (0x47AC0, enc_movz_w(8, 0x4600, 0), enc_movz_w(8, 0xE900, 0)),
        (0x47AC8, enc_movk_w(8, 0x23C3, 16), enc_movk_w(8, 0x35A4, 16)),
        # transition burst (w23!=0, 20 iters): 250 ms (0x0ee6b280) -> 350 ms (0x14dc9380) for fast 45W detection
        (0x47AD4, enc_movz_w(9, 0xB280, 0), enc_movz_w(9, 0x9380, 0)),
        (0x47ADC, enc_movk_w(9, 0x0EE6, 16), enc_movk_w(9, 0x14DC, 16)),
        # Redirect absent primary_dvchg/present (0x1c1fd) & fast_chg_indicator (0x1c22a)
        # to X6871 live /sys/devices/platform/charger/Pump_Express (0x1c1d3, len 42=0x2a)
        (0x5B618, enc_adr(0x5B618, 0, 0x1C1FD), enc_adr(0x5B618, 0, 0x1C1D3)),
        (0x5B61C, enc_movz_w(1, 0x2D, 0), enc_movz_w(1, 0x2A, 0)),
        (0x5B62C, enc_adr(0x5B62C, 0, 0x1C22A), enc_adr(0x5B62C, 0, 0x1C1D3)),
        (0x5B630, enc_movz_w(1, 0x30, 0), enc_movz_w(1, 0x2A, 0)),
        # Fast-charge thresholds: ta_power > 9, adapter_capacity > 9, ADC_Charger_Voltage >= 5500 mV
        (0x5B774, enc_cmp_w_imm(22, 0xE), enc_cmp_w_imm(22, 0x9)),
        (0x5B778, enc_movz_w(8, 0x1B57, 0), enc_movz_w(8, 0x157B, 0)),
        # ccmp w23, #0xe, #0, le (0x7a4edae0) -> ccmp w23, #0x9, #0, le (0x7a49dae0)
        (0x5B788, 0x7A4EDAE0, 0x7A49DAE0),
        (0x5B8CC, enc_movz_w(8, 0x1964, 0), enc_movz_w(8, 0x157C, 0)),
        (0x5B920, enc_movz_w(8, 0x1B58, 0), enc_movz_w(8, 0x157C, 0)),
        # Fast-charge quick_charge_type: 3 -> 4 (STRONG_SUPER_QUICK_CHARGE -> 45W MAX animation)
        (0x5BB9C, enc_movz_w(10, 3, 0), enc_movz_w(10, 4, 0)),
        # Round 21: Skip SELinux-denied /system/bin/cmd broadcast_soc_decimal (VA 0x47318) &
        # broadcast_quick_charge_type (VA 0x474F8); system_server MiuiBatteryServiceImpl natively
        # polls IMiCharge and sends both broadcasts with full permissions.
        (0x47318, 0xA9BB7BFD, 0xD65F03C0),
        (0x474F8, 0xA9BB7BFD, 0xD65F03C0),
    ]
    for va, exp, repl in insn_patches:
        o = va2off(buf, va)
        cur = struct.unpack_from("<I", buf, o)[0]
        if cur != exp:
            raise ValueError(f"Insn mismatch at 0x{va:x}: got 0x{cur:08x}, exp 0x{exp:08x}")
        struct.pack_into("<I", buf, o, repl)

    # 3. Store tran_aichg_disable_charger (56B) in freed 93-byte slot 0x1c1fd..0x1c25a
    old_free_slot = (
        b"/sys/class/power_supply/primary_dvchg/present"
        b"/sys/devices/platform/charger/fast_chg_indicator"
    )
    assert len(old_free_slot) == 93
    off_aichg = va2off(buf, AICHG_DISABLE_VA)
    if bytes(buf[off_aichg : off_aichg + 93]) != old_free_slot:
        raise ValueError(f"Unexpected string slot at 0x{AICHG_DISABLE_VA:x}")
    buf[off_aichg : off_aichg + len(AICHG_DISABLE_PATH)] = AICHG_DISABLE_PATH

    # 4. Decimal SOC sysfs node: tran-auto-test/ui_soc (45B) + /proc/ui_soc_decimal (20B)
    #    -> /sys/devices/platform/charger/charge_decimal_level (50B)
    old_dec_slot = b"/sys/class/power_supply/tran-auto-test/ui_soc/proc/ui_soc_decimal"
    new_dec_path = b"/sys/devices/platform/charger/charge_decimal_level"
    assert len(old_dec_slot) == 65 and len(new_dec_path) == 50
    off_dec = va2off(buf, 0x1BFED)
    if bytes(buf[off_dec : off_dec + 65]) != old_dec_slot:
        raise ValueError(f"Unexpected decimal SOC slot at 0x1bfed: {buf[off_dec:off_dec+65]!r}")
    off_len0 = va2off(buf, 0xDB930)
    off_len1 = va2off(buf, 0xDB940)
    if struct.unpack_from("<Q", buf, off_len0)[0] != 45 or struct.unpack_from("<Q", buf, off_len1)[0] != 20:
        raise ValueError("Unexpected decimal SOC slice lengths at 0xdb930/0xdb940")
    buf[off_dec : off_dec + 50] = new_dec_path
    struct.pack_into("<Q", buf, off_len0, 50)
    struct.pack_into("<Q", buf, off_len1, 0)

    # 5. Apply TX 41 skip-logging jump & TX 43 dual-node bypass handler + RELA redirect
    struct.pack_into("<I", buf, off_4c2a4, enc_b(0x4C2A4, 0x4C320))
    for va, word in build_tx43_handler():
        struct.pack_into("<I", buf, va2off(buf, va), word)
    struct.pack_into("<Q", buf, 0x1FD0, 0x4C2A8)

    # 6. Disassemble & verify patched regions if Capstone is installed
    if Cs is not None:
        md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        print("=== Verified TX 43 dual-node bypass handler ===")
        for ins in md.disasm(buf[va2off(buf, 0x4C2A0) : va2off(buf, 0x4C324)], 0x4C2A0):
            print(f"  0x{ins.address:06x}: {ins.mnemonic:8s} {ins.op_str}")
        print("=== Verified Pump_Express & 45W thresholds & qc_type=4 ===")
        for va in (0x5B618, 0x5B62C, 0x5B774, 0x5B788, 0x5B8CC, 0x5B91C, 0x5BB98):
            o = va2off(buf, va)
            for ins in md.disasm(buf[o : o + 12], va):
                print(f"  0x{ins.address:06x}: {ins.mnemonic:8s} {ins.op_str}")

    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(dst, "wb") as f:
        f.write(buf)
    print(f"Wrote {dst} ({len(buf)} bytes), SHA256={hashlib.sha256(buf).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
