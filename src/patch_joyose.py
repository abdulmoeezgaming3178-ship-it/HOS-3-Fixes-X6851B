#!/usr/bin/env python3
"""
Surgical DEX patcher for HyperOS 3 Joyose.apk on Infinix X6871.

Applies three HyperCeiler / XApps / Mods-Center v4.0 gaming hooks while preserving
APK Sig Block 42 and ZIP alignment:
  1. Le0/b0;.c2()Z (0x1f2334): GPUTUNER_SWITCH -> true (unlocks GPU Tuner in Game Turbo).
  2. Lf/h$a;.run()V (0x1fa3a8): return-void (disables Joyose cloud FPS/thermal sync throttling).
  3. Lcom/xiaomi/joyose/smartop/gamebooster/control/c;.c(String, Integer)V (0x194c18):
     return-void (Mods-Center FPS-Limitation-Patcher v4.0: disables FCController per-game
     SurfaceFlinger 31204 FPS cap).

Usage:
    python patch_joyose.py <stock_Joyose.apk> <out_Joyose.apk>
"""

import hashlib
import os
import struct
import sys
import zipfile
import zlib

DEX_PATCHES = {
    "classes.dex": [
        # 1. Le0/b0;.c2()Z (0x1f2334): GPUTUNER_SWITCH -> return true
        (0x1F2334, bytes.fromhex("54 20 b5 19"), bytes.fromhex("12 10 0f 00")),
        # 2. Lf/h$a;.run()V (0x1fa3a8): DisableCloudControl -> return-void
        (0x1FA3A8, bytes.fromhex("55 60 c4 1a"), bytes.fromhex("0e 00 00 00")),
        # 3. FCController.c(String, Integer)V (0x194c18): return-void (blocks SurfaceFlinger 31204 per-game FPS cap)
        (0x194C18, bytes.fromhex("38 04 5b 00"), bytes.fromhex("0e 00 00 00")),
    ],
}


def patch_apk_preserve_sigblock(src: str, dst: str) -> None:
    buf = open(src, "rb").read()
    eocd_off = buf.rfind(b"PK\x05\x06")
    if eocd_off == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd_off + 12)
    has_sigblk = buf[cd_off - 16 : cd_off] == b"APK Sig Block 42"
    if has_sigblk:
        sig_blk_size = struct.unpack_from("<Q", buf, cd_off - 24)[0]
        sig_blk_start = cd_off - sig_blk_size - 8
        sig_blk = buf[sig_blk_start:cd_off]
    else:
        sig_blk_start = cd_off
        sig_blk = b""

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

    if has_sigblk and len(out_local) % 4096 != 0:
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

    print(f"Wrote {dst} ({len(out)} bytes), ZIP CRC + SigBlock({has_sigblk}): PASS")
    print(f"SHA256={hashlib.sha256(out).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_Joyose.apk> <out_Joyose.apk>")
        return 1
    patch_apk_preserve_sigblock(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
