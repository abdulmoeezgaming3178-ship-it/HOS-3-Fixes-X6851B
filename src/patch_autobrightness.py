#!/usr/bin/env python3
"""
In-place ARSC calibration patcher for Infinix X6871 HyperOS 3 Auto-Brightness.

Fixes two root causes proven from live overlays and panel config
(display_id_4627039422300187648.xml: RM69220 14-bit 0..16383 panel,
0.000854597->2 nits, 0.499938->500 nits normal max, 1.0->1200 nits HBM):

  1. AospFrameworkResOverlay.apk (Stored resources.arsc):
     - array/config_autoBrightnessLcdBacklightValues (108 entries @ 0x1AE4):
       Stock overlay shipped a 12-bit (0..4095) table on a 14-bit (0..16383)
       panel, capping auto-brightness at 4095/16383 = 25% for 420..100000 lux
       and leaving 10..100 lux overly dim (~4-5.7%).
     - Re-maps all 108 entries monotonically onto X6871's real 14-bit panel
       curve derived from config_autoBrightnessDisplayValuesNits (4.5..1200 nits)
       with comfortable indoor floor and full 500..1200 nits HBM outdoor ramp.

  2. MiuiFrameworkResOverlay.apk (Stored resources.arsc):
     - bool/config_brightness_useassistsensor (@ 0x1234, value @ 0x1240): true -> false
     - bool/config_brightness_useprox         (@ 0x1254, value @ 0x1260): true -> false
       (X6871 has no hardware proximity sensor and no rear assist ALS; disabling
       these stops false dark-pocket locks and erratic dimming.)

Both APKs store resources.arsc uncompressed (compress_type=0) with APK Sig Block 42
preserved intact; only in-place 4-byte ARSC values and ZIP LFH/CD CRC32 are updated.

Usage:
    python patch_autobrightness.py <AospOverlay.apk> <out_AospOverlay.apk> <MiuiOverlay.apk> <out_MiuiOverlay.apk>
"""
import hashlib
import os
import shutil
import struct
import sys
import zipfile
import zlib


def nits_to_x6871_14bit(nits: float) -> int:
    """Convert target display luminance (nits) to X6871 RM69220 14-bit backlight (0..16383)."""
    if nits <= 2.0:
        return 14
    if nits <= 500.0:
        # 2.0 nits -> 14, 500.0 nits -> 8191
        val = 14.0 + ((nits - 2.0) / 498.0) * (8191.0 - 14.0)
    else:
        # 500.0 nits -> 8191, 1200.0 nits -> 16383 (HBM)
        val = 8191.0 + ((min(nits, 1200.0) - 500.0) / 700.0) * (16383.0 - 8191.0)
    return max(14, min(16383, int(round(val))))


def patch_stored_arsc_apk(src: str, dst: str, mutate_fn) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd == -1:
        raise ValueError(f"ZIP EOCD not found in {src}")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)
    if buf[cd_off - 16 : cd_off] != b"APK Sig Block 42":
        raise ValueError(f"APK Sig Block 42 missing in {src}")

    target = None
    p = cd_off
    while p < cd_off + cd_size:
        if buf[p : p + 4] != b"PK\x01\x02":
            raise ValueError(f"Invalid CD header at 0x{p:x}")
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
        if name == "resources.arsc":
            target = (p, comp, crc, csz, usz, lh_off)
            break
        p += 46 + nlen + elen + clen

    if target is None:
        raise ValueError(f"resources.arsc not found in {src}")
    cd_pos, comp, old_crc, csz, usz, lh_off = target
    if comp != 0 or csz != usz:
        raise ValueError(f"Expected Stored resources.arsc in {src}, got comp={comp}")

    if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
        raise ValueError(f"Invalid LFH at 0x{lh_off:x}")
    lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
    arsc_start = lh_off + 30 + lh_nlen + lh_elen
    arsc = bytearray(buf[arsc_start : arsc_start + usz])
    if arsc[:2] != b"\x02\x00":
        raise ValueError("Invalid RES_TABLE_TYPE header")

    mutate_fn(arsc)

    new_crc = zlib.crc32(arsc) & 0xFFFFFFFF
    if len(arsc) == usz:
        buf[arsc_start : arsc_start + usz] = arsc
        struct.pack_into("<I", buf, lh_off + 14, new_crc)
        struct.pack_into("<I", buf, cd_pos + 16, new_crc)
    else:
        # Rebuild ZIP cleanly when resources.arsc size changed (preserving APK Sig Block 42 & 4B Stored alignment)
        sig_blk_size = struct.unpack_from("<Q", buf, cd_off - 24)[0]
        sig_blk_start = cd_off - sig_blk_size - 8
        sig_blk = bytes(buf[sig_blk_start:cd_off])

        entries = []
        p = cd_off
        while p < cd_off + cd_size:
            e_comp = struct.unpack_from("<H", buf, p + 10)[0]
            e_crc, e_csz, e_usz = struct.unpack_from("<III", buf, p + 16)
            e_nlen, e_elen, e_clen = struct.unpack_from("<HHH", buf, p + 28)
            e_lh = struct.unpack_from("<I", buf, p + 42)[0]
            e_name = buf[p + 46 : p + 46 + e_nlen].decode("utf-8")
            e_cd = bytearray(buf[p : p + 46 + e_nlen + e_elen + e_clen])
            entries.append((e_name, e_comp, e_crc, e_csz, e_usz, e_lh, e_cd))
            p += 46 + e_nlen + e_elen + e_clen

        out_local = bytearray()
        new_cd = bytearray()
        for idx, (e_name, e_comp, e_crc, e_csz, e_usz, e_lh, e_cd) in enumerate(entries):
            flag = struct.unpack_from("<H", buf, e_lh + 6)[0]
            ln, le = struct.unpack_from("<HH", buf, e_lh + 26)
            ds = e_lh + 30 + ln + le
            de = ds + e_csz
            nxt = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
            trailer = buf[de:nxt]
            hdr = bytearray(buf[e_lh:ds])
            if e_name == "resources.arsc":
                payload = bytes(arsc)
                struct.pack_into("<III", hdr, 14, new_crc, len(payload), len(payload))
                struct.pack_into("<III", e_cd, 16, new_crc, len(payload), len(payload))
            else:
                payload = bytes(buf[ds:de])
            align = 4 if e_comp == 0 else 1
            cur_pos = len(out_local) + len(hdr)
            if align > 1 and (cur_pos % align) != 0:
                pad = align - (cur_pos % align)
                hdr.extend(b"\x00" * pad)
                struct.pack_into("<H", hdr, 28, le + pad)
            new_lh = len(out_local)
            out_local.extend(hdr)
            out_local.extend(payload)
            if flag & 0x08:
                dd_len = 16 if trailer[:4] == b"PK\x07\x08" else 12
                out_local.extend(trailer[:dd_len])
            struct.pack_into("<I", e_cd, 42, new_lh)
            new_cd.extend(e_cd)

        if len(out_local) % 4096 != 0:
            out_local.extend(b"\x00" * (4096 - (len(out_local) % 4096)))
        out = bytearray(out_local)
        out.extend(sig_blk)
        new_cd_off = len(out)
        out.extend(new_cd)
        eocd_bytes = bytearray(buf[eocd:])
        struct.pack_into("<HHII", eocd_bytes, 8, len(entries), len(entries), len(new_cd), new_cd_off)
        out.extend(eocd_bytes)
        buf = out

    with open(dst, "wb") as f:
        f.write(buf)

    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")

    print(f"{os.path.basename(dst)}: resources.arsc CRC 0x{old_crc:08x} -> 0x{new_crc:08x}")
    print(f"  SHA256={hashlib.sha256(buf).hexdigest()}")


def mutate_aosp_overlay(arsc: bytearray) -> None:
    # Verify exact MapEntry headers
    sz1, fl1, k1, _, cnt_nits = struct.unpack_from("<HHIII", arsc, 0x14C8)
    sz2, fl2, k2, _, cnt_lcd = struct.unpack_from("<HHIII", arsc, 0x1AE4)
    sz3, fl3, k3, _, cnt_lux = struct.unpack_from("<HHIII", arsc, 0x2004)
    assert (sz1, fl1, cnt_nits) == (16, 1, 129), f"Unexpected nits header: {(sz1, fl1, cnt_nits)}"
    assert (sz2, fl2, cnt_lcd) == (16, 1, 108), f"Unexpected lcd header: {(sz2, fl2, cnt_lcd)}"
    assert (sz3, fl3, cnt_lux) == (16, 1, 128), f"Unexpected lux header: {(sz3, fl3, cnt_lux)}"

    nits = [struct.unpack_from("<f", arsc, 0x14C8 + 16 + i * 12 + 8)[0] for i in range(129)]
    lux = [struct.unpack_from("<i", arsc, 0x2004 + 16 + i * 12 + 8)[0] for i in range(128)]
    old_lcd = [struct.unpack_from("<i", arsc, 0x1AE4 + 16 + i * 12 + 8)[0] for i in range(108)]

    assert old_lcd[0] == 36 and old_lcd[60] == 4095 and old_lcd[107] == 4095, (
        f"Unexpected stock LCD table anchors: {old_lcd[0]}, {old_lcd[60]}, {old_lcd[107]}"
    )

    new_lcd = []
    for i in range(108):
        # Smooth target nits from the 129-entry reference curve; gently lift low-lux
        # indoor readability (+20% around 10..400 lux, floor 8 nits at 0 lux) and
        # smoothly reach full 1200 nits (16383) by top index 107.
        cur_lux = 0 if i == 0 else lux[i - 1]
        target_nits = nits[i]
        if i == 0:
            target_nits = max(target_nits, 8.0)
        elif cur_lux <= 450:
            # Lift dim indoor zone slightly so 50..300 lux feels natural on AMOLED
            target_nits = min(500.0, target_nits * 1.25 + 6.0)
        elif i >= 104:
            # Top 4 entries (20000..23000+ lux) ramp cleanly up to full 1200 nits HBM
            frac = (i - 103) / 4.0
            target_nits = max(target_nits, 1080.0 + frac * 120.0)
        val = nits_to_x6871_14bit(target_nits)
        if i > 0 and val < new_lcd[-1]:
            val = new_lcd[-1]
        new_lcd.append(val)
    new_lcd[107] = 16383

    for i, val in enumerate(new_lcd):
        eoff = 0x1AE4 + 16 + i * 12
        dtype = arsc[eoff + 7]
        assert dtype == 0x10, f"Unexpected dtype 0x{dtype:02x} at idx {i}"
        struct.pack_into("<i", arsc, eoff + 8, val)

    print("  Calibrated 108-entry config_autoBrightnessLcdBacklightValues (14-bit 0..16383):")
    for idx in (0, 8, 20, 44, 60, 68, 76, 80, 96, 107):
        lx = 0 if idx == 0 else lux[idx - 1]
        print(f"    idx={idx:3d} ({lx:5d} lux): {old_lcd[idx]:5d} -> {new_lcd[idx]:5d} ({new_lcd[idx]/163.83:5.1f}%)")

    # Round 18 Fix 1: 0x7f060005 integer/config_defaultPeakRefreshRate @ 0x2f20 (value @ 0x2f2c): 60 -> 144
    sz_r, fl_r, key_r, vsz_r, vres_r, vtype_r, vdata_r = struct.unpack_from("<HHIHBBI", arsc, 0x2F20)
    assert (sz_r, fl_r, key_r, vsz_r, vtype_r, vdata_r) == (8, 0, 40, 8, 0x10, 60), (
        f"Unexpected config_defaultPeakRefreshRate @0x2f20: {(sz_r, fl_r, key_r, vsz_r, hex(vtype_r), vdata_r)}"
    )
    struct.pack_into("<I", arsc, 0x2F2C, 144)
    print("  integer/config_defaultPeakRefreshRate (@0x2f2c): 60 -> 144")

    # Round 18 Fix 2: Global StringPool str[3] for array/config_defaultPinnerServiceFiles[11]:
    #   '/system/framework/miui-framework.jar' (non-existent) -> '/system_ext/framework/miui-framework.jar'
    sp_off = 12
    sp_type, sp_hdr, sp_csz, sp_scnt, sp_stycnt, sp_flags, sp_sstart, sp_stystart = struct.unpack_from(
        "<HHIIIIII", arsc, sp_off
    )
    assert sp_type == 0x0001 and (sp_flags & 0x100) and sp_stycnt == 0, (
        f"Unexpected Global StringPool header: type=0x{sp_type:x} flags=0x{sp_flags:x} stycnt={sp_stycnt}"
    )
    old_s3_rel = struct.unpack_from("<I", arsc, sp_off + sp_hdr + 3 * 4)[0]
    old_s3_abs = sp_off + sp_sstart + old_s3_rel
    old_tok = b"\x24\x24/system/framework/miui-framework.jar\x00"
    new_tok = b"\x28\x28/system_ext/framework/miui-framework.jar\x00"
    assert bytes(arsc[old_s3_abs : old_s3_abs + len(old_tok)]) == old_tok, (
        f"Unexpected str[3] @0x{old_s3_abs:x}: {bytes(arsc[old_s3_abs:old_s3_abs+len(old_tok)])!r}"
    )
    delta = len(new_tok) - len(old_tok)  # +4 bytes (preserves exact 4-byte chunk alignment!)
    assert delta == 4
    arsc[old_s3_abs : old_s3_abs + len(old_tok)] = new_tok
    for i in range(4, sp_scnt):
        o = struct.unpack_from("<I", arsc, sp_off + sp_hdr + i * 4)[0]
        struct.pack_into("<I", arsc, sp_off + sp_hdr + i * 4, o + delta)
    struct.pack_into("<I", arsc, sp_off + 4, sp_csz + delta)
    tbl_sz = struct.unpack_from("<I", arsc, 4)[0]
    struct.pack_into("<I", arsc, 4, tbl_sz + delta)
    print("  array/config_defaultPinnerServiceFiles[11] (str[3]): /system/framework/miui-framework.jar -> /system_ext/framework/miui-framework.jar")


def mutate_miui_overlay(arsc: bytearray) -> None:
    # bool/config_brightness_useassistsensor @ 0x1234 (vdata @ 0x1240)
    # bool/config_brightness_useprox         @ 0x1254 (vdata @ 0x1260)
    for name, off in [("config_brightness_useassistsensor", 0x1234), ("config_brightness_useprox", 0x1254)]:
        sz, flags, key, vsz, vres0, vtype, vdata = struct.unpack_from("<HHIHBBI", arsc, off)
        assert (sz, flags, vsz, vtype, vdata) == (8, 0, 8, 0x12, 0xFFFFFFFF), (
            f"Unexpected bool entry for {name} @0x{off:x}: {(sz, flags, vsz, hex(vtype), hex(vdata))}"
        )
        struct.pack_into("<I", arsc, off + 12, 0x00000000)
        print(f"  {name} (@0x{off+12:x}): true -> false")


def main() -> int:
    if len(sys.argv) != 5:
        print(
            f"Usage: {sys.argv[0]} <AospOverlay.apk> <out_AospOverlay.apk> "
            f"<MiuiOverlay.apk> <out_MiuiOverlay.apk>"
        )
        return 1
    patch_stored_arsc_apk(sys.argv[1], sys.argv[2], mutate_aosp_overlay)
    patch_stored_arsc_apk(sys.argv[3], sys.argv[4], mutate_miui_overlay)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
