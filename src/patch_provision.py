#!/usr/bin/env python3
"""
Surgical VectorDrawable AXML patcher for HyperOS 3 Provision.apk (OS3.0.6.0.WMFMIXM).

Replaces "Xiaomi HyperOS" with "Newbies HyperOS" across all 4 Setup Wizard logo
VectorDrawables (Welcome / StartupFragment + Setup Complete / CongratulationFragment,
both blur-enabled and lite paths, phone + sw600dp tablet layouts):
  - res/drawable/logo_image.xml (248x36, 2 paths)
  - res/drawable/new_logo_image.xml (321x46, 4 layered alpha paths sharing str[7]/str[8])
  - res/drawable-sw600dp-xhdpi-v13/new_logo_image.xml (385x56, 4 layered alpha paths)
  - res/drawable/new_logo_image_lite.xml (320x46, 2 paths)

Uses the exact same MiSansLatinVF "Newbies" + stock "Hyper" + stock "OS" geometry
as About Phone (patch_settings.py) for 100% visual consistency across Setup Wizard
and Settings -> About Phone.

Preserves APK Signing Block ("APK Sig Block 42"), 4-byte Stored .dex/resources.arsc
alignment, and 4096-byte Stored .so alignment.

Usage:
    python patch_provision.py <stock_Provision.apk> <out_Provision.apk> [stock_Settings.apk]
"""
import hashlib
import os
import re
import struct
import sys
import zipfile
import zlib

# Reuse canonical MiSansLatinVF "Newbies" path + AXML helpers directly from patch_settings.py
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import patch_settings as ps

# (apk_entry, str_idx_p1, str_idx_p2, viewport_w, viewport_h, decimals)
PROVISION_LOGO_TARGETS = {
    "res/drawable/logo_image.xml": (6, 7, 248.0, 36.0, 2),
    "res/drawable/new_logo_image.xml": (7, 8, 321.0, 46.0, 2),
    "res/drawable-sw600dp-xhdpi-v13/new_logo_image.xml": (7, 8, 385.0, 56.0, 2),
    "res/drawable/new_logo_image_lite.xml": (7, 8, 320.0, 46.0, 2),
}


def _build_provision_logo_paths(stock_settings_apk: str) -> dict:
    with zipfile.ZipFile(stock_settings_apk, "r") as zf:
        raw_ref = zf.read("res/drawable/xiaomi_os_logo.xml")
    _, _, _, _, _, strs = ps._decode_axml_string_pool(raw_ref)
    orig_p1, orig_p2 = strs[6], strs[7]
    subpaths = re.findall(r"[Mm][^Mm]*", orig_p1)
    hyper_subpaths = [sp for sp in subpaths if ps._subpath_min_x(sp) >= 1500.0]
    if len(hyper_subpaths) != 7:
        raise ValueError(f"Expected 7 stock Hyper subpaths, got {len(hyper_subpaths)}")
    hyper_path = "".join(hyper_subpaths)
    os_path = orig_p2

    combined_p1_3471 = ps.NEWBIES_CANONICAL_3471 + hyper_path
    out = {}
    for name, (idx1, idx2, vw, vh, dec) in PROVISION_LOGO_TARGETS.items():
        target_w = vw * (3455.2 / 3471.0)
        s_fit = min(target_w / ps.NEWBIES_TOTAL_W, vh / 492.0)
        tx = (vw - ps.NEWBIES_TOTAL_W * s_fit) / 2.0 - ps.NEWBIES_FULL_MIN_X * s_fit
        ty = (vh - 492.0 * s_fit) / 2.0
        p1 = ps._transform_svg_path(combined_p1_3471, s_fit, tx, ty, decimals=dec)
        p2 = ps._transform_svg_path(os_path, s_fit, tx, ty, decimals=dec)
        out[name] = (idx1, idx2, vw, vh, p1, p2)
    return out


def patch_provision_apk(src: str, dst: str, stock_settings_apk: str) -> None:
    logo_map = _build_provision_logo_paths(stock_settings_apk)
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
    logos_patched = set()

    for idx, (name, comp, crc, csz, usz, lh_off, cd_rec) in enumerate(entries):
        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid LFH at 0x{lh_off:x} for {name}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        next_off = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end:next_off]

        if name in logo_map:
            idx1, idx2, vw, vh, p1, p2 = logo_map[name]
            if comp == 0:
                axml = buf[data_start : data_start + csz]
            elif comp == 8:
                axml = zlib.decompress(buf[data_start : data_start + csz], -15)
            else:
                raise ValueError(f"Unsupported comp={comp} for {name}")
            new_axml = ps._patch_axml_strings(axml, {idx1: p1, idx2: p2})
            ps._verify_vector_axml(new_axml, vw, vh, idx1, idx2, p1, p2)
            new_crc = zlib.crc32(new_axml) & 0xFFFFFFFF
            new_usz = len(new_axml)
            if comp == 0:
                payload = new_axml
            else:
                co = zlib.compressobj(9, zlib.DEFLATED, -15)
                payload = co.compress(new_axml) + co.flush()
            new_csz = len(payload)
            logos_patched.add(name)
            print(f"Patched logo {name}: AXML {usz}->{new_usz} B, comp {csz}->{new_csz} B")
            modified = True
        else:
            modified = False

        align = 4096 if (comp == 0 and name.endswith(".so")) else (4 if comp == 0 else 1)
        lh = bytearray(buf[lh_off:data_start])
        cur_data_pos = len(out_local) + len(lh)
        if align > 1 and (cur_data_pos % align) != 0:
            pad = align - (cur_data_pos % align)
            lh.extend(b"\x00" * pad)
            struct.pack_into("<H", lh, 28, lh_elen + pad)
        new_lh_off = len(out_local)

        if modified:
            if not (flag & 0x08):
                struct.pack_into("<III", lh, 14, new_crc, new_csz, new_usz)
            out_local.extend(lh)
            out_local.extend(payload)
            if flag & 0x08:
                if trailer[:4] == b"PK\x07\x08":
                    dd = bytearray(trailer[:16])
                    struct.pack_into("<III", dd, 4, new_crc, new_csz, new_usz)
                    out_local.extend(dd)
                else:
                    dd = bytearray(trailer[:12])
                    struct.pack_into("<III", dd, 0, new_crc, new_csz, new_usz)
                    out_local.extend(dd)
            struct.pack_into("<III", cd_rec, 16, new_crc, new_csz, new_usz)
        else:
            out_local.extend(lh)
            out_local.extend(buf[data_start:raw_entry_end])
            if flag & 0x08:
                dd_len = 16 if trailer[:4] == b"PK\x07\x08" else 12
                out_local.extend(trailer[:dd_len])

        struct.pack_into("<I", cd_rec, 42, new_lh_off)
        new_cd.extend(cd_rec)

    if logos_patched != set(PROVISION_LOGO_TARGETS.keys()):
        raise ValueError(f"Missing Provision logo entries: {set(PROVISION_LOGO_TARGETS.keys()) - logos_patched}")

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

    # Full post-write verification
    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")
        for info in zf.infolist():
            if info.compress_type == 0:
                lh_nlen, lh_elen = struct.unpack_from("<HH", out, info.header_offset + 26)
                d_off = info.header_offset + 30 + lh_nlen + lh_elen
                req = 4096 if info.filename.endswith(".so") else 4
                if d_off % req != 0:
                    raise ValueError(f"Unaligned Stored {info.filename} @ 0x{d_off:x} (need {req})")
        for name, (idx1, idx2, vw, vh, p1, p2) in logo_map.items():
            ps._verify_vector_axml(zf.read(name), vw, vh, idx1, idx2, p1, p2)

    print(f"Wrote {dst} ({len(out)} bytes), 4 Provision logo AXMLs + ZIP/Align/SigBlock: PASS")
    print(f"SHA256={hashlib.sha256(out).hexdigest()}")


def main() -> int:
    if len(sys.argv) not in (3, 4):
        print(f"Usage: {sys.argv[0]} <stock_Provision.apk> <out_Provision.apk> [stock_Settings.apk]")
        return 1
    settings_apk = sys.argv[3] if len(sys.argv) == 4 else r"work\Settings.apk"
    patch_provision_apk(sys.argv[1], sys.argv[2], settings_apk)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
