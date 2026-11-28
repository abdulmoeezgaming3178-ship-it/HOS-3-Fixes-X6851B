#!/usr/bin/env python3
"""
Surgical DEX patcher for system_ext/framework/miui-wifi-service.jar on Infinix X6871 HyperOS 3.

Root cause (verified live on HyperOS 3 DSU):
  AmlWifiScoreReportInjector.get() (classes.dex @ 0x13bf64) logs
  'E AmlWifiScoreReportInjector: AmlWifiScoreReportInjector was cleared' on every 3.0s Wi-Fi
  RSSI poll (~1,200 system_server errors/hour) once the scorer has been cleared.

Fix:
  - AmlWifiScoreReportInjector.get() pc 0x0f (0x13bf82): NOP the single Log.e(TAG, msg)
    invoke-static (6 bytes -> 00 00 00 00 00 00), preserving synchronized lock enter/exit
    and exact null return behavior.

Usage:
    python patch_miui_wifi.py <stock_miui-wifi-service.jar> <out_miui-wifi-service.jar>
"""

import hashlib
import os
import shutil
import struct
import sys
import zlib

PATCHES = {
    "classes.dex": [
        # AmlWifiScoreReportInjector.get() pc 0x0f @ 0x13bf82: NOP Log.e("AmlWifiScoreReportInjector was cleared")
        (0x13BF82, bytes.fromhex("71 20 34 04 21 00"), bytes.fromhex("00 00 00 00 00 00")),
    ]
}


def patch_stored_zip(src: str, dst: str, dex_patches: dict) -> None:
    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd == -1:
        raise ValueError(f"ZIP EOCD not found in {src}")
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
        if name in dex_patches:
            entries[name] = (p, comp, crc, csz, usz, lh_off)
        p += 46 + nlen + elen + clen

    for dex_name, patches in dex_patches.items():
        if dex_name not in entries:
            raise ValueError(f"{dex_name} not found in {src}")
        cd_pos, comp, old_crc, csz, usz, lh_off = entries[dex_name]
        if comp != 0 or csz != usz:
            raise ValueError(f"Expected Stored {dex_name} in {src}, got comp={comp}")
        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid local header at 0x{lh_off:x}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        dex_start = lh_off + 30 + lh_nlen + lh_elen
        dex = bytearray(buf[dex_start : dex_start + usz])
        if dex[:4] != b"dex\n":
            raise ValueError(f"{dex_name} missing DEX magic")

        for off, orig, repl in patches:
            assert len(orig) == len(repl)
            cur = bytes(dex[off : off + len(orig)])
            if cur != orig:
                raise ValueError(
                    f"Mismatch in {os.path.basename(src)}:{dex_name} at 0x{off:x}:\n"
                    f"  got:      {cur.hex(' ')}\n"
                    f"  expected: {orig.hex(' ')}"
                )
            dex[off : off + len(repl)] = repl

        dex[12:32] = hashlib.sha1(dex[32:]).digest()
        struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
        new_crc = zlib.crc32(dex) & 0xFFFFFFFF
        buf[dex_start : dex_start + usz] = dex
        struct.pack_into("<I", buf, lh_off + 14, new_crc)
        struct.pack_into("<I", buf, cd_pos + 16, new_crc)
        print(f"{os.path.basename(dst)}:{dex_name} CRC: 0x{old_crc:08x} -> 0x{new_crc:08x}")

    with open(dst, "wb") as f:
        f.write(buf)
    print(f"Wrote {dst} ({len(buf)} bytes)")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_miui-wifi-service.jar> <out_miui-wifi-service.jar>")
        return 1
    patch_stored_zip(sys.argv[1], sys.argv[2], PATCHES)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
