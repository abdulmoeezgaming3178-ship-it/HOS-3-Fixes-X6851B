#!/usr/bin/env python3
"""
Surgical DEX patcher for HyperOS 3 MIUIAod.apk (OS3.0.6.0.WMFMIXM).

Patches classes.dex:
  1. DozeHost.lambda$showSecurityIdentityViewAt$0() @ 0x3ca52c (pc 0x22..0x26 -> 0x3ca580):
     NOP the `AODSettings.needKeepScreenOnAtFirst()` gate (12 bytes) so AODView
     always feeds touch events to `mDoubleTapHelper.onTouchEvent()` whenever
     `mSupportGestureWakeup` AND `SettingsHolder.mOpenDoubleTapGoToSleep`
     (`Settings.System.gesture_wakeup == 1`) are enabled. On X6871, MTK_DISP_BLANK_DOZE
     keeps the Goodix touch panel in active touch mode during AOD rather than
     hardware gesture suspend, so without this patch DT2W was silently ignored on AOD.
  2. DozeHost.prepareAodViewAndShow() @ 0x3cb910 (pc 0x54 -> 0x3cb9c8):
     Raise `mDoubleTapTimeOutMs` from `200 ms` (0x00c8) to `350 ms` (0x015e) for
     reliable human double-tap detection during AOD.

Patches classes2.dex:
  3. BaseTemplateView.isInternationalGalleryOpen() @ 0x1ffb8c:
     Change `const/4 v1, 1` (0x1112) at insn word +0x0c to `const/4 v1, 0` (0x0112)
     so HyperOS Global never hides the Lock Screen Depth Effect (`hierarchy`) and
     Wallpaper Effects (`filter`) buttons when Wallpaper Carousel / Glance is
     installed. (Actual slideshow/carousel templates remain guarded by
     FashionGalleryHelper.isLoopTemplate(loopType).)

ZIP / APK layout:
  Preserves 4096-byte alignment for Stored .so libraries, 4-byte alignment for
  Stored resources.arsc, re-deflates classes.dex & classes2.dex (level 9), and
  preserves the original APK Signing Block ("APK Sig Block 42") verbatim
  immediately before the Central Directory so /product/priv-app/MIUIAod scans
  with its original Xiaomi platform certificate intact.

Usage:
    python patch_miuiaod.py <stock_MIUIAod.apk> <out_MIUIAod.apk>
"""

import hashlib
import os
import struct
import sys
import zlib

CLASSES1_PATCHES = [
    # 1. DozeHost.lambda$showSecurityIdentityViewAt$0 pc 0x22..0x26:
    #    NOP invoke-static AODSettings.needKeepScreenOnAtFirst() + move-result v2 + if-eqz v2, +7
    (
        0x3CA580,
        bytes.fromhex("71 00 09 be 00 00 0a 02 38 02 07 00"),
        bytes.fromhex("00 00 00 00 00 00 00 00 00 00 00 00"),
    ),
    # 2. DozeHost.lambda$showSecurityIdentityViewAt$0 pc 0x2d..0x35 (Round 19):
    #    NOP `if (event.getAction() == 0) DozeHost.notifyKeycodeGoto()` (18 bytes) so normal
    #    single touches outside FOD during AOD never flash the full-brightness FOD HBM spotlight
    #    when touch.enableForInactiveViewport=1 feeds AODView -> DoubleTapHelper.onTouchEvent().
    #    Hardware FOD presses still trigger via Goodix EV_KEY 195 (KEYCODE_GOTO) -> dispatchKeyEvent.
    (
        0x3CA596,
        bytes.fromhex("6e 10 23 0c 03 00 0a 02 39 02 05 00 6e 10 d2 a8 01 00"),
        bytes.fromhex("00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00"),
    ),
    # 3. DozeHost.prepareAodViewAndShow pc 0x54:
    #    const-wide/16 v3, 200 (0x00c8) -> const-wide/16 v3, 350 (0x015e)
    (
        0x3CB9C8,
        bytes.fromhex("16 03 c8 00"),
        bytes.fromhex("16 03 5e 01"),
    ),
]

TARGET_CODE_OFF = 0x1FFB8C
WORD_IDX = 0x0C
OLD_WORD = 0x1112
NEW_WORD = 0x0112


def patch_classes_dex(dex: bytearray) -> bytes:
    if dex[:4] != b"dex\n":
        raise ValueError("Invalid classes.dex header")
    for off, orig, repl in CLASSES1_PATCHES:
        assert len(orig) == len(repl)
        cur = bytes(dex[off : off + len(orig)])
        if cur != orig:
            raise ValueError(
                f"classes.dex mismatch at 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}"
            )
        dex[off : off + len(repl)] = repl
    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
    return bytes(dex)


def patch_classes2_dex(dex: bytearray) -> bytes:
    if dex[:4] != b"dex\n":
        raise ValueError("Invalid classes2.dex header")
    pos = TARGET_CODE_OFF + 16 + WORD_IDX * 2
    got = struct.unpack_from("<H", dex, pos)[0]
    if got != OLD_WORD:
        raise ValueError(f"Expected 0x{OLD_WORD:04x} at 0x{pos:x}, got 0x{got:04x}")
    struct.pack_into("<H", dex, pos, NEW_WORD)
    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
    return bytes(dex)


def patch_apk_preserve_sigblock(src: str, dst: str) -> None:
    buf = open(src, "rb").read()
    eocd_off = buf.rfind(b"PK\x05\x06")
    if eocd_off == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd_off + 12)
    if buf[cd_off - 16 : cd_off] != b"APK Sig Block 42":
        raise ValueError("APK Signing Block not found before CD")
    sig_blk_size = struct.unpack_from("<Q", buf, cd_off - 24)[0]
    sig_blk_start = cd_off - sig_blk_size - 8
    sig_blk = buf[sig_blk_start:cd_off]

    entries = []
    p = cd_off
    while p < cd_off + cd_size:
        if buf[p : p + 4] != b"PK\x01\x02":
            raise ValueError(f"Invalid CD signature at 0x{p:x}")
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
        cd_rec = bytearray(buf[p : p + 46 + nlen + elen + clen])
        entries.append((name, comp, crc, csz, usz, lh_off, cd_rec))
        p += 46 + nlen + elen + clen

    out_local = bytearray()
    new_cd = bytearray()
    patched_set = set()

    for idx, (name, comp, crc, csz, usz, lh_off, cd_rec) in enumerate(entries):
        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid LFH at 0x{lh_off:x} for {name}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        next_off = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end:next_off]

        if name in ("classes.dex", "classes2.dex"):
            if comp != 8:
                raise ValueError(f"Expected Deflated {name}, got comp={comp}")
            dex = bytearray(zlib.decompress(buf[data_start : data_start + csz], -15))
            if len(dex) != usz:
                raise ValueError(f"Decompressed {name} length mismatch")
            new_dex = patch_classes_dex(dex) if name == "classes.dex" else patch_classes2_dex(dex)
            new_crc = zlib.crc32(new_dex) & 0xFFFFFFFF
            co = zlib.compressobj(9, zlib.DEFLATED, -15)
            comp_data = co.compress(new_dex) + co.flush()
            new_csz = len(comp_data)
            print(f"{name} patched: crc 0x{crc:08x}->0x{new_crc:08x}, csz {csz}->{new_csz}")

            new_lh_off = len(out_local)
            lh = bytearray(buf[lh_off:data_start])
            struct.pack_into("<III", lh, 14, new_crc, new_csz, usz)
            out_local.extend(lh)
            out_local.extend(comp_data)
            if flag & 0x08:
                if trailer[:4] == b"PK\x07\x08":
                    dd = bytearray(trailer[:16])
                    struct.pack_into("<III", dd, 4, new_crc, new_csz, usz)
                    out_local.extend(dd)
                else:
                    dd = bytearray(trailer[:12])
                    struct.pack_into("<III", dd, 0, new_crc, new_csz, usz)
                    out_local.extend(dd)
            struct.pack_into("<III", cd_rec, 16, new_crc, new_csz, usz)
            struct.pack_into("<I", cd_rec, 42, new_lh_off)
            new_cd.extend(cd_rec)
            patched_set.add(name)
        else:
            align = 4096 if (comp == 0 and name.endswith(".so")) else (4 if comp == 0 else 1)
            lh_hdr = bytearray(buf[lh_off:data_start])
            cur_data_pos = len(out_local) + len(lh_hdr)
            if align > 1 and (cur_data_pos % align) != 0:
                pad = align - (cur_data_pos % align)
                lh_hdr.extend(b"\x00" * pad)
                struct.pack_into("<H", lh_hdr, 28, lh_elen + pad)
            new_lh_off = len(out_local)
            out_local.extend(lh_hdr)
            out_local.extend(buf[data_start:raw_entry_end])
            if flag & 0x08:
                dd_len = 16 if trailer[:4] == b"PK\x07\x08" else 12
                out_local.extend(trailer[:dd_len])
            struct.pack_into("<I", cd_rec, 42, new_lh_off)
            new_cd.extend(cd_rec)

    if patched_set != {"classes.dex", "classes2.dex"}:
        raise ValueError(f"Expected classes.dex & classes2.dex patched, got {patched_set}")

    if len(out_local) % 4096 != 0:
        out_local.extend(b"\x00" * (4096 - (len(out_local) % 4096)))

    out = bytearray(out_local)
    out.extend(sig_blk)
    new_cd_off = len(out)
    out.extend(new_cd)
    eocd = bytearray(buf[eocd_off:])
    struct.pack_into("<II", eocd, 12, len(new_cd), new_cd_off)
    out.extend(eocd)

    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(dst, "wb") as f:
        f.write(out)
    print(f"Wrote {dst} ({len(out)} bytes)")
    print(f"SHA256={hashlib.sha256(out).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_MIUIAod.apk> <out_MIUIAod.apk>")
        return 1
    patch_apk_preserve_sigblock(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
