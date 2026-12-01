#!/usr/bin/env python3
"""
patch_x6851b_4600mah_100w_wireless.py - Update Infinix Note 40 Pro+ 5G (Infinix-X6851B)
battery & charging configuration to exact hardware specs (4600 mAh, 100W wired, 20W wireless + reverse):
  1. vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk: power_profile.xml 1000 -> 4600 mAh
  2. product/etc/device_features/Infinix-X6851B.xml: battery_capacity_typ 4520 -> 4600
  3. vendor/bin/hw/vendor.xiaomi.hardware.micharge-service: VA 0x5bb64 fallback wattage 45W -> 100W
  4. product/priv-app/MIUISecurityCenterGlobal/MIUISecurityCenterGlobal.apk:
     revert X6871's 4 wireless-charging-disable hooks in classes3.dex so Wireless Charging &
     Reverse Wireless Charging appear in Settings -> Battery, and re-sync MIUISecurityCenterGlobal.dm.
"""
import hashlib
import os
import shutil
import struct
import subprocess
import zlib
import capstone

ROOT = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B"
REPO = os.path.join(ROOT, "repo")
WORK = os.path.join(ROOT, "work")
RE = os.path.join(WORK, "re_fixes")


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def rebuild_apk_replace_entries(src_apk, dst_apk, replacers):
    """Replace selected ZIP entries while preserving APK Signing Block 42 and 4096/4-byte alignments."""
    buf = open(src_apk, "rb").read()
    eocd_off = buf.rfind(b"PK\x05\x06")
    assert eocd_off != -1, "EOCD not found"
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd_off + 12)
    assert buf[cd_off - 16 : cd_off] == b"APK Sig Block 42", "APK Sig Block 42 missing"
    sig_blk_size = struct.unpack_from("<Q", buf, cd_off - 24)[0]
    sig_blk_start = cd_off - sig_blk_size - 8
    sig_blk = buf[sig_blk_start:cd_off]

    entries = []
    p = cd_off
    while p < cd_off + cd_size:
        assert buf[p : p + 4] == b"PK\x01\x02"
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
    hit = set()

    for idx, (name, comp, crc, csz, usz, lh_off, cd_rec) in enumerate(entries):
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        next_off = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        raw_end = data_start + csz
        trailer = buf[raw_end:next_off]

        if name in replacers:
            raw_uncomp = zlib.decompress(buf[data_start:raw_end], -15) if comp == 8 else buf[data_start:raw_end]
            new_uncomp = replacers[name](raw_uncomp)
            new_crc = zlib.crc32(new_uncomp) & 0xFFFFFFFF
            if comp == 8:
                co = zlib.compressobj(9, zlib.DEFLATED, -15)
                payload = co.compress(new_uncomp) + co.flush()
            else:
                payload = new_uncomp
            new_csz = len(payload)

            lh = bytearray(buf[lh_off:data_start])
            align = 4096 if (comp == 0 and name.endswith(".so")) else (4 if comp == 0 else 1)
            cur_pos = len(out_local) + len(lh)
            if align > 1 and (cur_pos % align) != 0:
                pad = align - (cur_pos % align)
                lh.extend(b"\x00" * pad)
                struct.pack_into("<H", lh, 28, lh_elen + pad)
            new_lh_off = len(out_local)
            struct.pack_into("<III", lh, 14, new_crc, new_csz, len(new_uncomp))
            out_local.extend(lh)
            out_local.extend(payload)
            if flag & 0x08:
                if trailer[:4] == b"PK\x07\x08":
                    dd = bytearray(trailer[:16])
                    struct.pack_into("<III", dd, 4, new_crc, new_csz, len(new_uncomp))
                    out_local.extend(dd)
                else:
                    dd = bytearray(trailer[:12])
                    struct.pack_into("<III", dd, 0, new_crc, new_csz, len(new_uncomp))
                    out_local.extend(dd)
            struct.pack_into("<III", cd_rec, 16, new_crc, new_csz, len(new_uncomp))
            struct.pack_into("<I", cd_rec, 42, new_lh_off)
            new_cd.extend(cd_rec)
            hit.add(name)
        else:
            align = 4096 if (comp == 0 and name.endswith(".so")) else (4 if comp == 0 else 1)
            lh = bytearray(buf[lh_off:data_start])
            cur_pos = len(out_local) + len(lh)
            if align > 1 and (cur_pos % align) != 0:
                pad = align - (cur_pos % align)
                lh.extend(b"\x00" * pad)
                struct.pack_into("<H", lh, 28, lh_elen + pad)
            new_lh_off = len(out_local)
            out_local.extend(lh)
            out_local.extend(buf[data_start:raw_end])
            if flag & 0x08:
                dd_len = 16 if trailer[:4] == b"PK\x07\x08" else 12
                out_local.extend(trailer[:dd_len])
            struct.pack_into("<I", cd_rec, 42, new_lh_off)
            new_cd.extend(cd_rec)

    assert hit == set(replacers.keys()), f"Missed entries: {set(replacers.keys()) - hit}"
    if len(out_local) % 4096 != 0:
        out_local.extend(b"\x00" * (4096 - (len(out_local) % 4096)))

    out = bytearray(out_local)
    out.extend(sig_blk)
    new_cd_off = len(out)
    out.extend(new_cd)
    eocd = bytearray(buf[eocd_off:])
    struct.pack_into("<II", eocd, 12, len(new_cd), new_cd_off)
    out.extend(eocd)
    open(dst_apk, "wb").write(out)


def patch_dex_headers(dex_ba):
    sig = hashlib.sha1(dex_ba[32:]).digest()
    dex_ba[12:32] = sig
    adler = zlib.adler32(dex_ba[12:]) & 0xFFFFFFFF
    struct.pack_into("<I", dex_ba, 8, adler)
    return bytes(dex_ba)


def main():
    # 1. FrameworkResOverlay.apk: 1000 -> 4600 mAh
    print("[1] Patching FrameworkResOverlay.apk (1000 -> 4600 mAh)...")
    stock_ov = os.path.join(RE, "VendorFrameworkResOverlay.apk.stock")
    dst_ov = os.path.join(RE, "FrameworkResOverlay.apk")
    def fix_pp(xml_bytes):
        old_s = b"\x04\x041000\x00"
        new_s = b"\x04\x044600\x00"
        assert xml_bytes.count(old_s) == 1, f"Expected 1 occurrence of 1000, got {xml_bytes.count(old_s)}"
        return xml_bytes.replace(old_s, new_s, 1)
    rebuild_apk_replace_entries(stock_ov, dst_ov, {"res/xml/power_profile.xml": fix_pp})
    print(f"    -> {dst_ov} ({os.path.getsize(dst_ov):,} B, SHA256={sha256_file(dst_ov)})")

    # 2. Infinix-X6851B.xml: battery_capacity_typ 4520 -> 4600
    print("[2] Updating Infinix-X6851B.xml (battery_capacity_typ 4520 -> 4600)...")
    xml_path = os.path.join(WORK, "Infinix-X6851B.xml")
    xml_txt = open(xml_path, "r", encoding="utf-8").read()
    old_tag = '<string name="battery_capacity_typ">4520</string>'
    new_tag = '<string name="battery_capacity_typ">4600</string>'
    if old_tag in xml_txt:
        xml_txt = xml_txt.replace(old_tag, new_tag, 1)
        with open(xml_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(xml_txt)
        print("    -> Updated battery_capacity_typ to 4600")
    else:
        assert new_tag in xml_txt, "battery_capacity_typ tag not found!"
        print("    -> Already 4600")

    # 3. vendor.xiaomi.hardware.micharge-service: VA 0x5bb64 (45W -> 100W)
    print("[3] Patching vendor.xiaomi.hardware.micharge-service (fallback wattage 45W -> 100W)...")
    mc_src = os.path.join(REPO, "vendor", "bin", "hw", "vendor.xiaomi.hardware.micharge-service")
    mc_bak = os.path.join(ROOT, "backups", "x6871_micharge-service.orig")
    os.makedirs(os.path.dirname(mc_bak), exist_ok=True)
    if not os.path.exists(mc_bak):
        shutil.copy2(mc_src, mc_bak)
    mc_ba = bytearray(open(mc_bak, "rb").read())
    # VA 0x5bb64 -> file offset 0x5ab64
    off = 0x5AB64
    old_insn = struct.unpack_from("<I", mc_ba, off)[0]
    assert old_insn == 0x528005A8, f"Unexpected insn at 0x5bb64: {hex(old_insn)}"
    struct.pack_into("<I", mc_ba, off, 0x52800C88)  # mov w8, #100 (0x64)
    cs = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    ins = list(cs.disasm(bytes(mc_ba[off : off + 4]), 0x5BB64))[0]
    assert ins.mnemonic == "mov" and ins.op_str == "w8, #0x64", f"Bad disasm: {ins.mnemonic} {ins.op_str}"
    mc_dst = os.path.join(RE, "vendor.xiaomi.hardware.micharge-service")
    open(mc_dst, "wb").write(mc_ba)
    print(f"    -> 0x5bb64: {ins.mnemonic} {ins.op_str} | {mc_dst} ({len(mc_ba):,} B, SHA256={sha256_file(mc_dst)})")

    # 4. MIUISecurityCenterGlobal.apk: restore 4 wireless-charging hooks in classes3.dex
    print("[4] Patching MIUISecurityCenterGlobal.apk (restore Wireless + Reverse Wireless Charging UI)...")
    sc_src = os.path.join(REPO, "product", "priv-app", "MIUISecurityCenterGlobal", "MIUISecurityCenterGlobal.apk")
    sc_dst = os.path.join(RE, "MIUISecurityCenterGlobal_x6851b.apk")
    # Original stock bytes from repo/src/patch_securitycenter.py lines 113-120
    wireless_reverts = [
        (0x5597E0, bytes.fromhex("12 00 0f 00"), bytes.fromhex("1a 00 d2 bd"), "isSupportWirelessFastCharge"),
        (0x54A530, bytes.fromhex("12 00 0f 00"), bytes.fromhex("1a 00 d4 bd"), "persist.vendor.tx.speed.control (Reverse Wireless TX)"),
        (0x55AFAC, bytes.fromhex("12 00 0f 00"), bytes.fromhex("13 00 80 00"), "isSupportWirelessSilenceCharge"),
        (0x55D5E4, bytes.fromhex("12 00 0f 00"), bytes.fromhex("1a 00 7a b1"), "isWirelessChargingSupported"),
    ]
    def fix_sc_dex3(raw):
        ba = bytearray(raw)
        for off_d, cur_b, orig_b, label in wireless_reverts:
            actual = bytes(ba[off_d : off_d + len(cur_b)])
            assert actual == cur_b, f"Mismatch at {hex(off_d)} ({label}): got {actual.hex()}, expected {cur_b.hex()}"
            ba[off_d : off_d + len(orig_b)] = orig_b
            print(f"      reverted {hex(off_d)}: {label}")
        return patch_dex_headers(ba)
    rebuild_apk_replace_entries(sc_src, sc_dst, {"classes3.dex": fix_sc_dex3})
    print(f"    -> {sc_dst} ({os.path.getsize(sc_dst):,} B, SHA256={sha256_file(sc_dst)})")

    # 5. Re-sync MIUISecurityCenterGlobal.dm CRC with patched classes3.dex
    print("[5] Syncing MIUISecurityCenterGlobal.dm CRC...")
    dm_src = os.path.join(REPO, "product", "priv-app", "MIUISecurityCenterGlobal", "MIUISecurityCenterGlobal.dm")
    dm_dst = os.path.join(RE, "MIUISecurityCenterGlobal_x6851b.dm")
    shutil.copy2(dm_src, dm_dst)
    sync_script = os.path.join(REPO, "src", "sync_dm_crcs.py")
    # Check how sync_dm_crcs.py works by calling it on a temp single pair or syncing directly in Python
    # Let's sync primary.vdex DEX CRCs directly if needed, or inspect sync_dm_crcs.py
    import zipfile
    with zipfile.ZipFile(sc_dst, "r") as za:
        dex_crcs = {zi.filename: zi.CRC for zi in za.infolist() if zi.filename.endswith(".dex")}
    with zipfile.ZipFile(sc_src, "r") as zo:
        old_crcs = {zi.filename: zi.CRC for zi in zo.infolist() if zi.filename.endswith(".dex")}
    old_c3 = old_crcs["classes3.dex"]
    new_c3 = dex_crcs["classes3.dex"]
    print(f"    classes3.dex CRC: 0x{old_c3:08x} -> 0x{new_c3:08x}")
    with zipfile.ZipFile(dm_src, "r") as zin, zipfile.ZipFile(dm_dst, "w") as zout:
        for item in zin.infolist():
            data = bytearray(zin.read(item.filename))
            old_le = struct.pack("<I", old_c3)
            new_le = struct.pack("<I", new_c3)
            cnt = data.count(old_le)
            if cnt > 0:
                data = bytearray(bytes(data).replace(old_le, new_le))
                print(f"    updated {cnt} CRC occurrence(s) in {item.filename}")
            zout.writestr(item, bytes(data))
    print(f"    -> {dm_dst} ({os.path.getsize(dm_dst):,} B, SHA256={sha256_file(dm_dst)})")


if __name__ == "__main__":
    main()
