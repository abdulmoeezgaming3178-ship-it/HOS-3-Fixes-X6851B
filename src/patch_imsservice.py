#!/usr/bin/env python3
"""
Surgical DEX patcher for HyperOS 3 ImsService.apk (OS3.0.6.0.WMFMIXM).

Fixes the infinite 5-second active 2.4+5 GHz DFS Wi-Fi scan + modem geolocation
ping-pong loop (17,280 scans/day) triggered on carriers where Xiaomi CarrierConfig
sets mtk_carrier_wfc_get_location_always=true (e.g. Airtel India 405-55), aligning
behavior with Stock Infinix X6871 (where mtk_carrier_wfc_get_location_always=false):

  - Lcom/mediatek/wfo/impl/ImsLocationHandler;->isGetLocationAlways()Z
    (classes.dex code_off 0x313788, tries=0):
    Returns false (const/4 v0, 0; return v0).
    Emergency calls (isEccInProgress || mLocalEccInCall) remain 100% intact because
    requestLocationFromNetworkLocation() checks ECC before calling isGetLocationAlways().

Preserves APK Signing Block ("APK Sig Block 42"), 4-byte Stored .dex/resources.arsc
alignment, and 4096-byte Stored .so alignment.

Usage:
    python patch_imsservice.py <stock_ImsService.apk> <out_ImsService.apk>
"""

import hashlib
import os
import struct
import sys
import zipfile
import zlib

CODE_OFF = 0x313788
ORIG_FIRST6 = (0x6054, 0x3069, 0x011A, 0x886E, 0x206E, 0x01DA)
PATCH_WORDS = (0x0012, 0x000F)  # const/4 v0, #0 ; return v0


def patch_imsservice(src: str, dst: str) -> None:
    buf = open(src, "rb").read()
    eocd_off = buf.rfind(b"PK\x05\x06")
    if eocd_off == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd_off + 12)
    if buf[cd_off - 16 : cd_off] != b"APK Sig Block 42":
        raise ValueError("APK Signing Block not found before CD")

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
        entries.append((name, comp, crc, csz, usz, lh_off, p))
        p += 46 + nlen + elen + clen

    out = bytearray(buf)
    patched = False
    for name, comp, crc, csz, usz, lh_off, cd_pos in entries:
        if name != "classes.dex":
            continue
        if comp != 0 or csz != usz:
            raise ValueError(f"Expected Stored classes.dex, got comp={comp}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", out, lh_off + 26)
        data_off = lh_off + 30 + lh_nlen + lh_elen
        dex = bytearray(out[data_off : data_off + usz])
        if dex[:4] != b"dex\n":
            raise ValueError("Invalid classes.dex magic")
        regs, ins, outs, tries, dbg, insns_sz = struct.unpack_from("<HHHHII", dex, CODE_OFF)
        if tries != 0 or insns_sz < 6:
            raise ValueError(f"Unexpected method header at 0x{CODE_OFF:x}: tries={tries} insns={insns_sz}")
        cur = struct.unpack_from("<6H", dex, CODE_OFF + 16)
        if cur != ORIG_FIRST6:
            raise ValueError(f"Opcode mismatch at 0x{CODE_OFF:x}: got {[hex(x) for x in cur]}")

        struct.pack_into("<2H", dex, CODE_OFF + 16, *PATCH_WORDS)
        dex[12:32] = hashlib.sha1(dex[32:]).digest()
        struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
        new_crc = zlib.crc32(dex) & 0xFFFFFFFF

        # In-place replacement preserves exact offsets, alignment, and APK Signing Block 42
        out[data_off : data_off + usz] = dex
        flag = struct.unpack_from("<H", out, lh_off + 6)[0]
        if not (flag & 0x08):
            struct.pack_into("<I", out, lh_off + 14, new_crc)
        else:
            dd_off = data_off + usz
            if out[dd_off : dd_off + 4] == b"PK\x07\x08":
                struct.pack_into("<I", out, dd_off + 4, new_crc)
            else:
                struct.pack_into("<I", out, dd_off, new_crc)
        struct.pack_into("<I", out, cd_pos + 16, new_crc)
        print(f"Patched ImsLocationHandler.isGetLocationAlways @ 0x{CODE_OFF:x}: crc 0x{crc:08x}->0x{new_crc:08x}")
        patched = True
        break

    if not patched:
        raise ValueError("classes.dex not found in ImsService.apk")

    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(dst, "wb") as f:
        f.write(out)

    # Strict post-write verification
    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")
        for info in zf.infolist():
            if info.compress_type == 0:
                ln, le = struct.unpack_from("<HH", out, info.header_offset + 26)
                doff = info.header_offset + 30 + ln + le
                req = 4096 if info.filename.endswith(".so") else 4
                if doff % req != 0:
                    raise ValueError(f"Misaligned Stored {info.filename} @ 0x{doff:x}")
    assert out[cd_off - 16 : cd_off] == b"APK Sig Block 42"
    print(f"Wrote {dst} ({len(out)} bytes), SigBlock42+Align+DEX=PASS")
    print(f"SHA256={hashlib.sha256(out).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_ImsService.apk> <out_ImsService.apk>")
        return 1
    patch_imsservice(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
