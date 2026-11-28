#!/usr/bin/env python3
"""
In-place ARSC patcher for HyperOS 3 Dynamic Island, Status Bar, Notification Header,
and Control Center geometry in /product/overlay/DevicesOverlay.apk on Infinix X6871
(1080x2436, 480 dpi / density=3.0, cutout Rect(507, 0 - 573, 117), statusBarHeight=117px).

Modifies Stored resources.arsc in place while preserving APK Sig Block 42 verbatim:
  - Aligns Dynamic Island punch-hole vertical center (`cut_out_center_y = 64.0px`) so the
    102px pill (top=13px, bottom=115px) sits squarely inside the 117px status bar and
    centered on X6871's physical camera lens while keeping `expandedViewY = 129px`.
  - Shifts status bar icon band (`status_bar_padding_top = 27.0px`, `bottom = 16.0px`) so
    status icons stay 74px tall and vertically centered at 64.0px (0.0px offset vs Island).
  - Normalizes 10 donor-440dpi 1.05625x overscaled Island/QS/header dp dimensions back to
    crisp integer 1.0x dp values for X6871's 480dpi display.

Usage:
    python patch_devices_overlay.py <stock_DevicesOverlay.apk> <out_DevicesOverlay.apk>
"""
import hashlib
import os
import shutil
import struct
import sys
import zipfile
import zlib

# (name, entry_off, value_off, orig_raw, new_raw, desc)
ARSC_DIMEN_PATCHES = [
    ("dimen/cut_out_center_y",                        0x19F88, 0x19F94, 0x1ACC4920, 0x00004000, "53.60px -> 64.0px"),
    ("dimen/status_bar_padding_top",                  0x24208, 0x24214, 0x00001600, 0x00001B00, "22.0px -> 27.0px"),
    ("dimen/status_bar_padding_bottom",               0x241F8, 0x24204, 0x00001500, 0x00001000, "21.0px -> 16.0px"),
    ("dimen/dynamic_island_radius",                   0x1A118, 0x1A124, 0x0FD7EF21, 0x00001E01, "31.69dp -> 30.0dp"),
    ("dimen/dynamic_island_expanded_shadow_offset_y", 0x1A0F8, 0x1A104, 0x0A900021, 0x00001401, "21.13dp -> 20.0dp"),
    ("dimen/dynamic_island_expanded_shadow_radius",   0x1A108, 0x1A114, 0x1FB00021, 0x00003C01, "63.38dp -> 60.0dp"),
    ("dimen/heads_up_status_bar_padding",             0x1A798, 0x1A7A4, 0x03D6E921, 0x00000801, "7.68dp -> 8.0dp"),
    ("dimen/combined_header_height",                  0x19DA8, 0x19DB4, 0x4203F821, 0x00007D01, "132.03dp -> 125.0dp"),
    ("dimen/notch_expanded_header_height",            0x1E9A8, 0x1E9B4, 0x3D73D721, 0x00007401, "122.91dp -> 116.0dp"),
    ("dimen/notch_expanded_header_height_with_carrier", 0x1E9B8, 0x1E9C4, 0x48F9FC21, 0x00008A01, "145.95dp -> 138.0dp"),
    ("dimen/ns_notification_header_statusbar_height", 0x1F0F8, 0x1F104, 0x0F5D0E21, 0x00001D01, "30.73dp -> 29.0dp"),
    ("dimen/qs_control_center_header_paddingTop",     0x1F458, 0x1F464, 0x1B7D7021, 0x00003001, "54.98dp -> 48.0dp"),
    ("dimen/qs_control_center_tile_margin_top",       0x1F488, 0x1F494, 0x0B85C221, 0x00001401, "23.05dp -> 20.0dp"),
]


def patch_devices_overlay(src: str, dst: str) -> None:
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
        raise ValueError(f"Expected Stored resources.arsc, got comp={comp}")

    if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
        raise ValueError(f"Invalid LFH at 0x{lh_off:x}")
    lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
    arsc_start = lh_off + 30 + lh_nlen + lh_elen
    arsc = bytearray(buf[arsc_start : arsc_start + usz])
    if arsc[:2] != b"\x02\x00":
        raise ValueError("Invalid RES_TABLE_TYPE header")

    for label, entry_off, val_off, orig_raw, new_raw, desc in ARSC_DIMEN_PATCHES:
        assert val_off == entry_off + 12, label
        sz, flags, key, vsz, vres0, vtype, vdata = struct.unpack_from("<HHIHBBI", arsc, entry_off)
        assert (sz, flags, vsz, vtype, vdata) == (8, 0, 8, 0x05, orig_raw), (
            f"Unexpected {label} entry @0x{entry_off:x}: "
            f"sz={sz} flags={flags} vsz={vsz} vtype=0x{vtype:02x} vdata=0x{vdata:08x} (exp 0x{orig_raw:08x})"
        )
        struct.pack_into("<I", arsc, val_off, new_raw)
        print(f"  {label}: 0x{orig_raw:08x} -> 0x{new_raw:08x} ({desc})")

    new_crc = zlib.crc32(arsc) & 0xFFFFFFFF
    buf[arsc_start : arsc_start + usz] = arsc
    struct.pack_into("<I", buf, lh_off + 14, new_crc)
    struct.pack_into("<I", buf, cd_pos + 16, new_crc)

    with open(dst, "wb") as f:
        f.write(buf)

    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")

    print(f"{os.path.basename(dst)}: patched {len(ARSC_DIMEN_PATCHES)} dimen entries cleanly")
    print(f"  resources.arsc CRC: 0x{old_crc:08x} -> 0x{new_crc:08x}")
    print(f"  SHA256={hashlib.sha256(buf).hexdigest()}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_DevicesOverlay.apk> <out_DevicesOverlay.apk>")
        sys.exit(1)
    patch_devices_overlay(sys.argv[1], sys.argv[2])
