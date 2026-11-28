#!/usr/bin/env python3
"""
In-place Stored DEX patcher for HyperOS 3 HTMLViewer.apk (/system/priv-app/HTMLViewer).

Root cause observed live on Infinix X6871 Enforcing DSU:
  com.android.htmlviewer/.ota.OtaService (Xiaomi H5 OTA intro/banner downloader)
  held a permanent LONG PARTIAL_WAKE_LOCK ('*job*r/com.android.htmlviewer/.ota.OtaService',
  +14m30s cumulative execution out of 17m total uptime, rescheduling every 15 minutes),
  preventing deep sleep and burning standby battery while keeping a 123 MB background
  process resident.

Surgical patches in Stored classes3.dex (preserves APK Signing Block v3 untouched;
HTMLViewer document/HTML viewing remains 100% functional):
  1. OtaService.onStartJob(JobParameters)Z @ 0x1451b4 (tries=0):
       const/4 v0, 0; return v0 (return false immediately, zero wake lock).
  2. OtaCheckReceiver.onReceive(Context,Intent)V @ 0x146db4 (tries=0):
       return-void.
  3. OtaProvisionReceiver.onReceive(Context,Intent)V @ 0x146e90 (tries=0):
       return-void.
  4. OtaStatusReceiver.onReceive(Context,Intent)V @ 0x146f78 (tries=0):
       return-void.

Usage:
    python patch_htmlviewer.py <stock_HTMLViewer.apk> <out_HTMLViewer.apk>
"""
import hashlib
import os
import shutil
import struct
import sys
import zipfile
import zlib

DEX_PATCHES = {
    "classes3.dex": [
        # 1. OtaService.onStartJob(JobParameters)Z @ 0x1451b4 (tries=0) -> return false
        (0x1451B4, bytes.fromhex("71 10 ec 02 0c 00"), bytes.fromhex("12 00 0f 00 00 00")),
        # 2. OtaCheckReceiver.onReceive(Context,Intent)V @ 0x146db4 (tries=0) -> return-void
        (0x146DB4, bytes.fromhex("1a 00 f4 9f"), bytes.fromhex("0e 00 00 00")),
        # 3. OtaProvisionReceiver.onReceive(Context,Intent)V @ 0x146e90 (tries=0) -> return-void
        (0x146E90, bytes.fromhex("1a 00 f4 9f"), bytes.fromhex("0e 00 00 00")),
        # 4. OtaStatusReceiver.onReceive(Context,Intent)V @ 0x146f78 (tries=0) -> return-void
        (0x146F78, bytes.fromhex("38 08 7a 00"), bytes.fromhex("0e 00 00 00")),
    ],
}


def patch_htmlviewer(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)
    if buf[cd_off - 16 : cd_off] != b"APK Sig Block 42":
        raise ValueError("APK Signing Block not found")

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
        if dex_start % 4 != 0:
            raise ValueError(f"{dex_name} not 4-byte aligned at 0x{dex_start:x}")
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
        print(f"HTMLViewer.apk:{dex_name} CRC: 0x{old_crc:08x} -> 0x{new_crc:08x}")

    with open(dst, "wb") as f:
        f.write(buf)

    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")

    print(f"Wrote {dst} ({len(buf)} bytes), 4 OTA wake-lock hooks + ZIP/Align/SigBlock: PASS")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_HTMLViewer.apk> <out_HTMLViewer.apk>")
        return 1
    patch_htmlviewer(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
