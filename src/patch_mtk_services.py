#!/usr/bin/env python3
"""
In-place Stored DEX patcher for /system_ext/framework/mediatek-services.jar on Infinix X6871.

Root cause observed live on Infinix X6871 HyperOS 3:
  MtkSystemServerImpl unconditionally starts com.mediatek.mbrainlocalservice.MBrainLocalService
  even though X6871 vendor has no IMBrain HAL (ro.vendor.mbrain.mode is unset/"none").
  MBrainLocalService.onStart() registers 15 broadcast receivers, NetworkCallbacks,
  AudioPlaybackCallback, ActivityManager UidObserver, UidImportanceListener, and AmsResumeListener
  inside system_server, firing ~14x 'E MBrainLocalService: notifyAppSwitch failed' /
  'notifyAppLifeCycle failed' errors on every app launch/switch.

Surgical patch (Stored classes.dex, byte-length preserving, tries=0):
  1. MBrainLocalService.onStart()V @ 0x18e94 -> return-void (skips all 15 dead listeners)
  2. MBrainLocalService.onBootPhase(I)V @ 0x18e44 -> return-void (skips 5s delayed init task)

Usage:
    python patch_mtk_services.py <stock_mediatek-services.jar> <out_mediatek-services.jar>
"""

import hashlib
import os
import shutil
import struct
import sys
import zipfile
import zlib

DEX_PATCHES = {
    "classes.dex": [
        # 1. MBrainLocalService.onStart()V @ 0x18e94 (tries=0): return-void
        (0x18E94, bytes.fromhex("70 10 ad 03 02 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 2. MBrainLocalService.onBootPhase(I)V @ 0x18e44 (tries=0): return-void
        (0x18E44, bytes.fromhex("13 00 e8 03"), bytes.fromhex("0e 00 00 00")),
    ],
}


def patch_stored_jar(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)

    entries = {}
    p = cd_off
    while p < cd_off + cd_size:
        if buf[p : p + 4] != b"PK\x01\x02":
            raise ValueError(f"Invalid CD header at 0x{p:x}")
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
        if name in DEX_PATCHES:
            entries[name] = (p, comp, crc, csz, usz, lh_off)
        p += 46 + nlen + elen + clen

    for dex_name, patches in DEX_PATCHES.items():
        if dex_name not in entries:
            raise ValueError(f"{dex_name} not found")
        cd_pos, comp, old_crc, csz, usz, lh_off = entries[dex_name]
        if comp != 0 or csz != usz:
            raise ValueError(f"Expected Stored {dex_name}, got comp={comp}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        dex_start = lh_off + 30 + lh_nlen + lh_elen
        dex = bytearray(buf[dex_start : dex_start + usz])
        if dex[:4] != b"dex\n":
            raise ValueError(f"Invalid {dex_name} magic")

        for off, orig, repl in patches:
            assert len(orig) == len(repl)
            cur = bytes(dex[off : off + len(orig)])
            if cur != orig:
                raise ValueError(
                    f"Mismatch in {dex_name} at 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}"
                )
            dex[off : off + len(repl)] = repl

        dex[12:32] = hashlib.sha1(dex[32:]).digest()
        struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
        new_crc = zlib.crc32(dex) & 0xFFFFFFFF
        buf[dex_start : dex_start + usz] = dex
        struct.pack_into("<I", buf, lh_off + 14, new_crc)
        struct.pack_into("<I", buf, cd_pos + 16, new_crc)
        print(f"mediatek-services.jar:{dex_name} CRC: 0x{old_crc:08x} -> 0x{new_crc:08x}")

    with open(dst, "wb") as f:
        f.write(buf)

    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")

    print(f"Wrote {dst} ({len(buf)} bytes), ZIP CRC: PASS")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_mediatek-services.jar> <out_mediatek-services.jar>")
        return 1
    patch_stored_jar(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
