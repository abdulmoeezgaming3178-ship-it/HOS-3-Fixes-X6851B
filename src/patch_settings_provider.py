#!/usr/bin/env python3
"""
In-place resources.arsc patcher for HyperOS 3 SettingsProvider.apk (OS3.0.6.0.WMFMIXM).

Flips bool/def_screen_brightness_automatic_mode (0x7f02002e) from true (0xffffffff)
to false (0x00000000) so Auto-Brightness defaults to OFF on clean flash while keeping
manual Auto-Brightness toggling fully functional.

Preserves APK Signing Block ("APK Sig Block 42") and 4-byte Stored alignment in place.

Usage:
    python patch_settings_provider.py <stock_SettingsProvider.apk> <out_SettingsProvider.apk>
"""
import hashlib
import os
import shutil
import struct
import sys
import zipfile
import zlib

# In resources.arsc, entry 0x7f02002e (bool/def_screen_brightness_automatic_mode) uses
# Android 16 compact ResTable_entry (FLAG_COMPACT = 0x0008):
#   header @ 0x29a4: 33 00 08 12 (key=0x0033, flags=FLAG_COMPACT|TYPE_INT_BOOLEAN(0x12)<<8)
#   data   @ 0x29a8: ff ff ff ff (true) -> 00 00 00 00 (false)
RES_VAL_HDR_OFF = 0x29A4
RES_VAL_HDR_EXPECTED = bytes.fromhex("33 00 08 12")
RES_VAL_DATA_OFF = 0x29A8
RES_VAL_ORIG = bytes.fromhex("ff ff ff ff")
RES_VAL_REPL = bytes.fromhex("00 00 00 00")


def patch_settings_provider(src: str, dst: str) -> None:
    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)
    if buf[cd_off - 16 : cd_off] != b"APK Sig Block 42":
        raise ValueError("APK Signing Block not found before CD")

    p = cd_off
    found = None
    while p < cd_off + cd_size:
        if buf[p : p + 4] != b"PK\x01\x02":
            raise ValueError(f"Invalid CD header at 0x{p:x}")
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
        if name == "resources.arsc":
            found = (p, comp, crc, csz, usz, lh_off)
            break
        p += 46 + nlen + elen + clen

    if found is None:
        raise ValueError("resources.arsc not found in SettingsProvider.apk")
    cd_pos, comp, old_crc, csz, usz, lh_off = found
    if comp != 0 or csz != usz:
        raise ValueError(f"Expected Stored resources.arsc, got comp={comp}")

    if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
        raise ValueError(f"Invalid LFH at 0x{lh_off:x}")
    lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
    arsc_start = lh_off + 30 + lh_nlen + lh_elen
    if arsc_start % 4 != 0:
        raise ValueError(f"resources.arsc not 4-byte aligned at 0x{arsc_start:x}")

    arsc = bytearray(buf[arsc_start : arsc_start + usz])
    if arsc[:2] != b"\x02\x00":
        raise ValueError("Invalid RES_TABLE_TYPE header")

    hdr_bytes = bytes(arsc[RES_VAL_HDR_OFF : RES_VAL_HDR_OFF + 4])
    val_bytes = bytes(arsc[RES_VAL_DATA_OFF : RES_VAL_DATA_OFF + 4])
    if hdr_bytes != RES_VAL_HDR_EXPECTED or val_bytes != RES_VAL_ORIG:
        raise ValueError(
            f"Unexpected Res_value at 0x{RES_VAL_HDR_OFF:x}: "
            f"hdr={hdr_bytes.hex(' ')} val={val_bytes.hex(' ')}"
        )

    arsc[RES_VAL_DATA_OFF : RES_VAL_DATA_OFF + 4] = RES_VAL_REPL
    new_crc = zlib.crc32(arsc) & 0xFFFFFFFF
    buf[arsc_start : arsc_start + usz] = arsc
    struct.pack_into("<I", buf, lh_off + 14, new_crc)
    struct.pack_into("<I", buf, cd_pos + 16, new_crc)

    with open(dst, "wb") as f:
        f.write(buf)

    # Full post-write verification
    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")
        v_arsc = zf.read("resources.arsc")
        if v_arsc[RES_VAL_DATA_OFF : RES_VAL_DATA_OFF + 4] != RES_VAL_REPL:
            raise ValueError("Verification read-back failed")

    print(
        f"Patched def_screen_brightness_automatic_mode (0x7f02002e @ 0x{RES_VAL_DATA_OFF:x}): "
        f"true -> false; resources.arsc CRC 0x{old_crc:08x} -> 0x{new_crc:08x}"
    )
    print(f"Wrote {dst} ({len(buf)} bytes), ZIP/Align/SigBlock: PASS")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_SettingsProvider.apk> <out_SettingsProvider.apk>")
        return 1
    patch_settings_provider(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
