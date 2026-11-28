#!/usr/bin/env python3
"""
Surgical DEX patcher for HyperOS 3 MIUISecurityAdd (9.12.10-260729.1.1) on Infinix X6871.

Preserves the original Xiaomi APK Signing Block ("APK Sig Block 42") and exact
4096-byte Stored .so / 4-byte Stored alignment while unlocking Game Space features:

  classes.dex:
    1. GameModeDisplayEnhanceFeature.isSupport()Z -> true
       (Guarantees Enhanced Visuals toggle & Bright/Moderate/Strong presets in Game Space.)
    2. AdvanceSettingsUtil.isTouchEnableV2()Z -> true
       (Guarantees Touch v5.0 / v2 response & sensitivity sliders are always shown.)
    3. GameBoosterFeatureUtils.isSupportHDR()Z -> true
    4. GameBoosterFeatureUtils.isSupportTouch()Z -> true
    5. GameBoosterFeatureUtils.isSupportXunyouVoiceChangerFeature(Context)Z:
       NOP IS_INTERNATIONAL_BUILD guard (pc 0003) so Voice Changer unlocks on Global ROM.

Usage:
    python patch_securityadd.py <updated_com.miui.securityadd.apk> <out_MIUISecurityAdd.apk>
"""
import hashlib
import os
import struct
import sys
import zipfile
import zlib

DEX_PATCHES = {
    "classes.dex": [
        # 1. GameModeDisplayEnhanceFeature.isSupport()Z -> true
        (0x4B5E04, bytes.fromhex("71 00 b2 d2 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 2. AdvanceSettingsUtil.isTouchEnableV2()Z -> true
        (0x4C1538, bytes.fromhex("1a 00 c5 e8"), bytes.fromhex("12 10 0f 00")),
        # 3. GameBoosterFeatureUtils.isSupportHDR()Z -> true
        (0x4C560C, bytes.fromhex("71 00 31 d0 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 4. GameBoosterFeatureUtils.isSupportTouch()Z -> true
        (0x4C5664, bytes.fromhex("71 00 31 d0 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 5. GameBoosterFeatureUtils.isSupportXunyouVoiceChangerFeature(Context)Z pc 0003:
        #    NOP if-nez v0, -> 001a (IS_INTERNATIONAL_BUILD gate)
        (0x4C56A2, bytes.fromhex("39 00 17 00"), bytes.fromhex("00 00 00 00")),
        # --- Round 13: GPU Tuner + UPQ + Flagship Game Space Unlocks + Full Ad Removal ---
        # 6. GpuTunerFeature.isSupport()Z (0x4B5F14, tries=0) -> true
        (0x4B5F14, bytes.fromhex("71 00 e3 ce 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 7. GpuTunerAdvancedSettingsFeature.isSupport()Z (0x4B5E8C, tries=0) -> true
        (0x4B5E8C, bytes.fromhex("71 00 b2 d2 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 8. GpuUPQModeUtils.isDeviceSupportUPQMode()Z (0x4BF368, tries=0) -> true
        (0x4BF368, bytes.fromhex("1a 00 86 e1"), bytes.fromhex("12 10 0f 00")),
        # 9. GameBoosterFeatureUtils.isNewFeatureSupportDevice()Z (0x4C55AC, tries=0) -> true
        (0x4C55AC, bytes.fromhex("60 00 12 01"), bytes.fromhex("12 10 0f 00")),
        # 10. GameBoosterFeatureUtils.isSupportReadUserSetFps()Z (0x4C5644, tries=0) -> true
        (0x4C5644, bytes.fromhex("1a 00 c0 e8"), bytes.fromhex("12 10 0f 00")),
        # 11. RecommendGameFeature.isSupport()Z (0x4B6144, tries=0) -> false (removes Recommended Games ads)
        (0x4B6144, bytes.fromhex("71 00 ab cc 00 00"), bytes.fromhex("12 00 0f 00 00 00")),
        # 12. XunyouWelfareFeature.isSupport()Z (0x4B6200, tries=0) -> false (removes Xunyou VPN/Welfare ad prompts)
        (0x4B6200, bytes.fromhex("63 00 6e 94"), bytes.fromhex("12 00 0f 00")),
        # 13. DesktopRecommendManager.loadDesktopRecommendInfo (0x47FB54, pc 0..1 before try[0]@3) -> return-void
        (0x47FB54, bytes.fromhex("62 00 7e 90"), bytes.fromhex("0e 00 00 00")),
    ],
}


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
    patched_names = set()
    for idx, (name, comp, crc, csz, usz, lh_off, cd_rec) in enumerate(entries):
        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid LFH at 0x{lh_off:x} for {name}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        next_off = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end:next_off]

        if name in DEX_PATCHES:
            if comp == 0:
                dex = bytearray(buf[data_start : data_start + csz])
            elif comp == 8:
                dex = bytearray(zlib.decompress(buf[data_start : data_start + csz], -15))
            else:
                raise ValueError(f"Unsupported comp={comp} for {name}")
            if len(dex) != usz or dex[:4] != b"dex\n":
                raise ValueError(f"Invalid {name} payload")
            for off, orig, repl in DEX_PATCHES[name]:
                assert len(orig) == len(repl)
                cur = bytes(dex[off : off + len(orig)])
                if cur != orig:
                    raise ValueError(
                        f"Mismatch in {name} at 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}"
                    )
                dex[off : off + len(repl)] = repl
            dex[12:32] = hashlib.sha1(dex[32:]).digest()
            struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
            new_crc = zlib.crc32(dex) & 0xFFFFFFFF
            if comp == 0:
                payload = bytes(dex)
            else:
                co = zlib.compressobj(6, zlib.DEFLATED, -15)
                payload = co.compress(bytes(dex)) + co.flush()
            new_csz = len(payload)
            print(f"{name} patched ({len(DEX_PATCHES[name])} hooks): crc 0x{crc:08x}->0x{new_crc:08x}, csz {csz}->{new_csz}")
            patched_names.add(name)

            lh = bytearray(buf[lh_off:data_start])
            align = 4 if comp == 0 else 1
            cur_data_pos = len(out_local) + len(lh)
            if align > 1 and (cur_data_pos % align) != 0:
                pad = align - (cur_data_pos % align)
                lh.extend(b"\x00" * pad)
                struct.pack_into("<H", lh, 28, lh_elen + pad)
            new_lh_off = len(out_local)
            if not (flag & 0x08):
                struct.pack_into("<III", lh, 14, new_crc, new_csz, usz)
            out_local.extend(lh)
            out_local.extend(payload)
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

    if patched_names != set(DEX_PATCHES.keys()):
        raise ValueError(f"Not all DEX targets patched: {patched_names}")

    if len(out_local) % 4096 != 0:
        pad = 4096 - (len(out_local) % 4096)
        out_local.extend(b"\x00" * pad)

    out = bytearray(out_local)
    out.extend(sig_blk)
    new_cd_off = len(out)
    out.extend(new_cd)
    eocd = bytearray(buf[eocd_off:])
    struct.pack_into("<II", eocd, 12, len(new_cd), new_cd_off)
    out.extend(eocd)

    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(dst, "wb") as f:
        f.write(out)

    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")
        for info in zf.infolist():
            if info.compress_type == 0 and info.filename.endswith(".so"):
                lh_nlen, lh_elen = struct.unpack_from("<HH", out, info.header_offset + 26)
                d_off = info.header_offset + 30 + lh_nlen + lh_elen
                if d_off % 4096 != 0:
                    raise ValueError(f"Unaligned Stored .so {info.filename} @ 0x{d_off:x}")

    print(f"Wrote {dst} ({len(out)} bytes), ZIP CRC + .so 4K alignment + SigBlock: PASS")
    print(f"SHA256={hashlib.sha256(out).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <updated_com.miui.securityadd.apk> <out_MIUISecurityAdd.apk>")
        return 1
    patch_apk_preserve_sigblock(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
