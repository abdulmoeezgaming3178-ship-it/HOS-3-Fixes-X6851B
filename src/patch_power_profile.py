#!/usr/bin/env python3
"""
Surgical patcher for FrameworkResOverlay.apk (res/xml/power_profile.xml).

Replaces the AOSP placeholder battery.capacity "1000" (mAh) with X6871's real
5000 mAh capacity ("5000") inside the AXML UTF-8 string pool without shifting
any AXML chunk offsets, while preserving 4-byte alignment of Stored
resources.arsc and the original APK Signing Block 42 verbatim.

Usage:
    python patch_power_profile.py <stock_FrameworkResOverlay.apk> <out_FrameworkResOverlay.apk>
"""

import hashlib
import os
import struct
import sys
import zlib

OLD_STR = b"\x04\x041000\x00"
NEW_STR = b"\x04\x045000\x00"


def patch_overlay(src: str, dst: str) -> None:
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
    patched = False

    for idx, (name, comp, crc, csz, usz, lh_off, cd_rec) in enumerate(entries):
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        next_off = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end:next_off]

        if name == "res/xml/power_profile.xml":
            xml_bytes = zlib.decompress(buf[data_start:raw_entry_end], -15) if comp == 8 else buf[data_start:raw_entry_end]
            if xml_bytes.count(OLD_STR) != 1:
                raise ValueError(f"Expected 1 occurrence of {OLD_STR!r}, found {xml_bytes.count(OLD_STR)}")
            new_xml = xml_bytes.replace(OLD_STR, NEW_STR, 1)
            new_crc = zlib.crc32(new_xml) & 0xFFFFFFFF
            if comp == 8:
                co = zlib.compressobj(9, zlib.DEFLATED, -15)
                payload = co.compress(new_xml) + co.flush()
            else:
                payload = new_xml
            new_csz = len(payload)
            print(f"power_profile.xml patched: 1000->5000 mAh, crc 0x{crc:08x}->0x{new_crc:08x}, csz {csz}->{new_csz}")

            new_lh_off = len(out_local)
            lh = bytearray(buf[lh_off:data_start])
            struct.pack_into("<III", lh, 14, new_crc, new_csz, len(new_xml))
            out_local.extend(lh)
            out_local.extend(payload)
            if flag & 0x08:
                if trailer[:4] == b"PK\x07\x08":
                    dd = bytearray(trailer[:16])
                    struct.pack_into("<III", dd, 4, new_crc, new_csz, len(new_xml))
                    out_local.extend(dd)
                else:
                    dd = bytearray(trailer[:12])
                    struct.pack_into("<III", dd, 0, new_crc, new_csz, len(new_xml))
                    out_local.extend(dd)
            struct.pack_into("<III", cd_rec, 16, new_crc, new_csz, len(new_xml))
            struct.pack_into("<I", cd_rec, 42, new_lh_off)
            new_cd.extend(cd_rec)
            patched = True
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

    if not patched:
        raise ValueError("res/xml/power_profile.xml not found")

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
        print(f"Usage: {sys.argv[0]} <stock_FrameworkResOverlay.apk> <out_FrameworkResOverlay.apk>")
        return 1
    patch_overlay(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
