#!/usr/bin/env python3
"""
Surgical DEX patcher for HyperOS 3 miui-framework.jar (/system_ext/framework/miui-framework.jar)
on Infinix X6871 (Round 15):

  1. Lmiui/util/IMiCharge;->getAidlValue (pc 005f @ 0x34479a):
       NOP false Slog.e("IMiCharge", "MiCharge method X val = Y") logged on EVERY normal
       successful AIDL query (keeps real transact timeout & transact failed Slog.e logs intact).
  2. Lmiui/util/IMiCharge;->getAidlValueInt (pc 0071 @ 0x344012):
       NOP false Slog.e("IMiCharge", "MiCharge method X val = Y") logged on EVERY normal
       successful AIDL query (keeps real transact timeout & transact failed Slog.e logs intact).

Preserves Stored 4-byte-aligned classes.dex layout and recomputes DEX SHA-1, Adler32, and ZIP CRC32.

Usage:
    python patch_miui_framework.py <stock_miui-framework.jar> <out_miui-framework.jar>
"""

import hashlib
import os
import shutil
import struct
import sys
import zlib

# NOTE (Round 18.1): /system_ext/framework/miui-framework.jar is compiled into the primary
# Android 16 boot image (/system/framework/arm{,64}/boot-miui-framework.{art,oat,vdex},
# expected classes.dex CRC 0xfd8ff350). Modifying miui-framework.jar without rebuilding the
# entire boot.art invalidates boot.art for every process on the OS (imageless fallback +
# kOatBootImageOutOfDate on all precompiled APKs). Keep miui-framework.jar 100% stock; the
# MiSound Session 0 keep-mounted hook now lives cleanly in MiSound.apk (patch_misound.py).
DEX_PATCHES = []


def patch_stored_jar(src: str, dst: str) -> None:
    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd == -1:
        raise ValueError(f"ZIP EOCD not found in {src}")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)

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
        if name == "classes.dex":
            target = (p, comp, crc, csz, usz, lh_off)
            break
        p += 46 + nlen + elen + clen

    if target is None:
        raise ValueError("classes.dex not found")
    cd_pos, comp, old_crc, csz, usz, lh_off = target
    if comp != 0 or csz != usz:
        raise ValueError(f"Expected Stored classes.dex, got comp={comp}")
    lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
    dex_start = lh_off + 30 + lh_nlen + lh_elen
    dex = bytearray(buf[dex_start : dex_start + usz])
    assert dex[:4] == b"dex\n"

    for off, orig, repl in DEX_PATCHES:
        cur = bytes(dex[off : off + len(orig)])
        if cur != orig:
            raise ValueError(f"Mismatch @ 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}")
        dex[off : off + len(repl)] = repl

    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
    new_crc = zlib.crc32(dex) & 0xFFFFFFFF
    buf[dex_start : dex_start + usz] = dex
    struct.pack_into("<I", buf, lh_off + 14, new_crc)
    struct.pack_into("<I", buf, cd_pos + 16, new_crc)

    with open(dst, "wb") as f:
        f.write(buf)
    print(f"miui-framework.jar:classes.dex CRC: 0x{old_crc:08x} -> 0x{new_crc:08x}")
    print(f"Wrote {dst} ({len(buf)} bytes)")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_miui-framework.jar> <out_miui-framework.jar>")
        sys.exit(1)
    patch_stored_jar(sys.argv[1], sys.argv[2])
