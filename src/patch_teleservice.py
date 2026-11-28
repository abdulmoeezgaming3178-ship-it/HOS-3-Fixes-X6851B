#!/usr/bin/env python3
"""
Surgical DEX + AXML patcher for HyperOS 3 MtkTeleService.apk (OS3.0.6.0.WMFMIXM).

Enables BOTH "Prefer 5G" (33) AND "5G only" / NR Only (23) in Mobile Networks ->
Preferred Network Type across all SIMs/carriers (paired with ro.vendor.radio.5g=3 in
/vendor/build.prop + vendor_xiaomi_public_prop SELinux label):

1. AXML XML preference lists (res/xml/preferred_network_type_*nr*.xml):
   Inserts:
     <miuix.preference.RadioButtonPreference
         android:title="@string/preferred_network_type_pref_entries_only_5g" (0x7f12077e = "5G only")
         android:key="23" />
   directly after the first 5G Preferred entry ("33" / "32") so users can select
   either "Prefer 5G" or "5G only" (NETWORK_MODE_NR_ONLY = 23 -> RAF_NR = 0x80000).

2. DEX patches (Stored classes.dex):
   - getNrNetworkTypeFromXml() @ 0x4352d4:
     const/4 v1, 0 -> const/4 v1, 1
     Skips index 0 (NETWORK_MODE_NR_ONLY = 23) so fallback NR lookup selects "33" ("Prefer 5G")
     instead of hijacking non-exact NR modes to "23".
   - MyHandler.handleGetPreferredNetworkTypeResponse(Message) @ 0x434772..0x4347ca:
     If mCurrentNetworkType == 23 (NETWORK_MODE_NR_ONLY), jumps to setValue("23") directly
     instead of overwriting with getNrNetworkTypeFromXml() ("33").
   - PreferredNetworkTypeListPreferenceFragment.checkRadioPreference(String, boolean)
     @ 0x4355ec..0x43561a:
     Only remaps 5G mode key via getNrNetworkTypeFromXml() when findPreference(key) == null,
     keeping exact XML keys ("23" for 5G only, "33" for Prefer 5G) checked accurately.
   - FiveGManagerBase.fetch5GSwitchCarrierStatus() @ 0x2cb738 & 0x2cb750:
     Forces sFiveGSwitchCarrierAvailable[slot] = true and sFiveGSwitchCarrierDisabled[slot] = false
     so Xiaomi carrier whitelists cannot hide 5G Preferred / 5G Only on non-whitelisted SIMs.

Preserves APK Signing Block ("APK Sig Block 42"), 4-byte Stored .dex/resources.arsc alignment,
and 4096-byte Stored .so alignment.

Usage:
    python patch_teleservice.py <stock_MtkTeleService.apk> <out_MtkTeleService.apk>
"""
import hashlib
import os
import struct
import sys
import zipfile
import zlib

RES_STR_ONLY_5G = 0x7F12077E  # @string/preferred_network_type_pref_entries_only_5g ("5G only")
ATTR_TITLE_ID = 0x010101E1
ATTR_KEY_ID = 0x010101E8

# Target NR preference XMLs in MtkTeleService.apk (all global/MTK + carrier NR lists)
TARGET_NR_XMLS = [
    "res/xml/preferred_network_type_mtk_nr.xml",
    "res/xml/preferred_network_type_nr.xml",
    "res/xml/preferred_network_type_mtk_nr_lte_wcdma_only.xml",
    "res/xml/preferred_network_type_nr_lte_wcdma_only.xml",
    "res/xml/preferred_network_type_nr_lte_only.xml",
    "res/xml/preferred_network_type_nr_ct.xml",
    "res/xml/preferred_network_type_nr_ct_cdma.xml",
    "res/xml/preferred_network_type_for_mtk_nr_vodacom.xml",
    "res/xml/preferred_network_type_for_nr_vodacom.xml",
    "res/xml/preferred_network_type_mtk_nr_lte_wcdma_only_mx_at.xml",
    "res/xml/preferred_network_type_mtk_nr_lte_wcdma_only_uk_ee.xml",
    "res/xml/preferred_network_type_mtk_nr_lte_wcdma_only_za_mtn.xml",
    "res/xml/preferred_network_type_nr_for_vivo.xml",
    "res/xml/preferred_network_type_nr_jp_sb.xml",
    "res/xml/preferred_network_type_nr_lte_dtag.xml",
    "res/xml/preferred_network_type_nr_lte_jp_kd.xml",
    "res/xml/preferred_network_type_nr_lte_rome.xml",
    "res/xml/preferred_network_type_nr_lte_wcdma_only_lm_cr.xml",
    "res/xml/preferred_network_type_nr_lte_wcdma_only_mx_at.xml",
    "res/xml/preferred_network_type_nr_lte_wcdma_only_mx_telcel.xml",
    "res/xml/preferred_network_type_nr_lte_wcdma_only_uk_ee.xml",
    "res/xml/preferred_network_type_nr_lte_wcdma_only_za_mtn.xml",
    "res/xml/preferred_network_type_nr_lte_za_mt.xml",
    "res/xml/preferred_network_type_nr_mpn.xml",
    "res/xml/preferred_network_type_qc_nr_jp_sb.xml",
    "res/xml/preferred_network_type_qc_nr_lte_dtag.xml",
    "res/xml/preferred_network_type_qc_nr_lte_jp_kd.xml",
    "res/xml/preferred_network_type_qc_nr_lte_rome.xml",
    "res/xml/preferred_network_type_qc_nr_lte_wcdma_only_mx_telcel.xml",
]

# DEX patches in Stored classes.dex: (label, file_offset, expected_bytes, replacement_bytes)
DEX_PATCHES = [
    # 1. getNrNetworkTypeFromXml() @ 0x4352d4: const/4 v1, 0 -> const/4 v1, 1 (skip NR_ONLY=23)
    (
        "getNrNetworkTypeFromXml: skip index 0 (NR_ONLY=23)",
        0x4352D4,
        bytes.fromhex("12 01"),
        bytes.fromhex("12 11"),
    ),
    # 2. MyHandler.handleGetPreferredNetworkTypeResponse @ 0x434772..0x4347ca (44 code units):
    #    Keep exact mode "23" (NR_ONLY) instead of overwriting with getNrNetworkTypeFromXml() ("33").
    (
        "handleGetPreferredNetworkTypeResponse: preserve NR_ONLY (23)",
        0x434772,
        bytes.fromhex(
            "54 45 21 3b 71 10 23 88 05 00 0c 05 22 00 e4 1b 70 10 8a c8 00 00 "
            "1a 01 2f be 6e 20 96 c8 10 00 54 41 21 3b 71 10 18 88 01 00 0a 01 "
            "6e 20 91 c8 10 00 1a 01 47 10 6e 20 96 c8 10 00 6e 20 96 c8 50 00 "
            "6e 10 a4 c8 00 00 0c 00 71 20 6d 10 02 00 70 20 17 88 54 00 0e 00"
        ),
        bytes.fromhex(
            "13 01 17 00 "        # 006b: const/16 v1, 23 (NETWORK_MODE_NR_ONLY)
            "32 10 2a 00 "        # 006d: if-eq v0, v1, +0x2a (-> 0097: setValue(String.valueOf(23)))
            "54 45 21 3b "        # 006f: iget-object v5, v4, this$0 (field@0x3b21)
            "71 10 23 88 05 00 "  # 0071: invoke-static {v5}, -$$Nest$mgetNrNetworkTypeFromXml (0x8823)
            "0c 05 "              # 0074: move-result-object v5
            "70 20 17 88 54 00 "  # 0075: invoke-direct {v4, v5}, MyHandler.setValue(String) (0x8817)
            "0e 00 "              # 0078: return-void
            + "00 00 " * 30       # 0079..0096: nop padding (14 + 30 = 44 units = 88 bytes)
        ),
    ),
    # 3. checkRadioPreference(String, boolean) @ 0x4355ec..0x43561a (23 code units):
    #    Only remap via getNrNetworkTypeFromXml() when findPreference(key) == null.
    (
        "checkRadioPreference: preserve exact XML 5G keys (23 / 33)",
        0x4355EC,
        bytes.fromhex(
            "39 05 17 00 70 20 34 88 43 00 0a 05 38 05 07 00 "
            "52 35 2a 3b 70 20 39 88 53 00 70 20 36 88 43 00 "
            "0a 05 38 05 06 00 70 10 31 88 03 00 0c 04"
        ),
        bytes.fromhex(
            "39 05 17 00 "        # 0078: if-nez v5, +0x17 (-> 008f)
            "70 20 36 88 43 00 "  # 007a: invoke-direct {v3, v4}, is5GNetworkMode(String) (0x8836)
            "0a 05 "              # 007d: move-result v5
            "38 05 11 00 "        # 007e: if-eqz v5, +0x11 (-> 008f)
            "6e 20 01 35 43 00 "  # 0080: invoke-virtual {v3, v4}, PreferenceFragmentCompat.findPreference (0x3501)
            "0c 05 "              # 0083: move-result-object v5
            "39 05 0b 00 "        # 0084: if-nez v5, +0x0b (-> 008f, keep exact match "23" or "33")
            "70 10 31 88 03 00 "  # 0086: invoke-direct {v3}, getNrNetworkTypeFromXml() (0x8831)
            "0c 04 "              # 0089: move-result-object v4
            + "00 00 " * 5        # 008a..008e: nop padding (18 + 5 = 23 units = 46 bytes)
        ),
    ),
    # 4a. FiveGManagerBase.fetch5GSwitchCarrierStatus @ 0x2cb738:
    #     move-result v4 -> const/4 v4, 1 (sFiveGSwitchCarrierAvailable[slot] = true for all SIMs)
    (
        "fetch5GSwitchCarrierStatus: force carrier_5g_switch_available = true",
        0x2CB738,
        bytes.fromhex("0a 04"),
        bytes.fromhex("12 14"),
    ),
    # 4b. FiveGManagerBase.fetch5GSwitchCarrierStatus @ 0x2cb750:
    #     move-result v3 -> const/4 v3, 0 (sFiveGSwitchCarrierDisabled[slot] = false for all SIMs)
    (
        "fetch5GSwitchCarrierStatus: force carrier_disable_5g_switch = false",
        0x2CB750,
        bytes.fromhex("0a 03"),
        bytes.fromhex("12 03"),
    ),
]


def _decode_axml_string_pool(axml: bytes):
    ct, hdr, total = struct.unpack_from("<HHI", axml, 0)
    if ct != 0x0003 or total != len(axml):
        raise ValueError(f"Invalid AXML header: type={hex(ct)}, total={total} vs {len(axml)}")
    sp_type, sp_hdr, sp_size = struct.unpack_from("<HHI", axml, hdr)
    if sp_type != 0x0001:
        raise ValueError(f"Expected ResStringPool chunk, got {hex(sp_type)}")
    str_count, style_count, flags, strings_start, styles_start = struct.unpack_from("<IIIII", axml, hdr + 8)
    if style_count != 0 or styles_start != 0:
        raise ValueError(f"Unexpected styled string pool (style_count={style_count})")
    utf8 = bool(flags & 0x0100)
    offsets = [struct.unpack_from("<I", axml, hdr + sp_hdr + 4 * i)[0] for i in range(str_count)]
    strings = []
    base = hdr + strings_start
    for so in offsets:
        p = base + so
        if utf8:
            b0 = axml[p]; p += 1
            if b0 & 0x80:
                p += 1
            b0 = axml[p]; p += 1
            if b0 & 0x80:
                slen = ((b0 & 0x7F) << 8) | axml[p]; p += 1
            else:
                slen = b0
            strings.append(axml[p : p + slen].decode("utf-8"))
        else:
            slen = struct.unpack_from("<H", axml, p)[0]; p += 2
            if slen & 0x8000:
                slen = ((slen & 0x7FFF) << 16) | struct.unpack_from("<H", axml, p)[0]; p += 2
            strings.append(axml[p : p + slen * 2].decode("utf-16le"))
    return hdr, sp_hdr, sp_size, flags, strings_start, utf8, strings


def _encode_axml_string(s: str, utf8: bool) -> bytes:
    if utf8:
        raw = s.encode("utf-8")
        u16len = len(s.encode("utf-16le")) // 2
        u8len = len(raw)
        out = bytearray()
        if u16len >= 0x80:
            out.extend([(u16len >> 8) | 0x80, u16len & 0xFF])
        else:
            out.append(u16len)
        if u8len >= 0x80:
            out.extend([(u8len >> 8) | 0x80, u8len & 0xFF])
        else:
            out.append(u8len)
        out.extend(raw)
        out.append(0)
        return bytes(out)
    else:
        raw = s.encode("utf-16le")
        u16len = len(raw) // 2
        return struct.pack("<H", u16len) + raw + b"\x00\x00"


def _insert_nr_only_option(axml: bytes, xml_name: str) -> bytes:
    """Insert RadioButtonPreference(title=0x7f12077e '5G only', key='23') after the first RadioButtonPreference."""
    hdr, sp_hdr, sp_size, flags, strings_start, utf8, strings = _decode_axml_string_pool(axml)
    if "23" in strings:
        key23_idx = strings.index("23")
        new_strings = list(strings)
    else:
        key23_idx = len(strings)
        new_strings = list(strings) + ["23"]

    # Rebuild string pool (appending at end preserves all existing indices and XML_RESOURCE_MAP!)
    new_strings_start = sp_hdr + 4 * len(new_strings)
    offsets = []
    blob = bytearray()
    for s in new_strings:
        offsets.append(len(blob))
        blob.extend(_encode_axml_string(s, utf8))
    while (new_strings_start + len(blob)) % 4 != 0:
        blob.append(0)
    new_sp_size = new_strings_start + len(blob)

    sp_chunk = bytearray()
    sp_chunk.extend(struct.pack("<HHI", 0x0001, sp_hdr, new_sp_size))
    sp_chunk.extend(struct.pack("<IIIII", len(new_strings), 0, flags, new_strings_start, 0))
    for off in offsets:
        sp_chunk.extend(struct.pack("<I", off))
    sp_chunk.extend(blob)
    assert len(sp_chunk) == new_sp_size

    # Parse chunks after string pool to find the first RadioButtonPreference START+END pair
    tail = axml[hdr + sp_size :]
    pos = 0
    res_ids = []
    first_rbp_start = None
    first_rbp_end = None
    already_has_23 = False
    while pos < len(tail):
        ct, ch, cs = struct.unpack_from("<HHI", tail, pos)
        if ct == 0x0180:
            res_ids = list(struct.unpack_from(f"<{(cs - ch) // 4}I", tail, pos + ch))
        elif ct == 0x0102:
            _, name_idx = struct.unpack_from("<ii", tail, pos + 16)
            if strings[name_idx] == "miuix.preference.RadioButtonPreference":
                astart, asz, acnt = struct.unpack_from("<HHH", tail, pos + 24)
                ap = pos + 16 + astart
                for _ in range(acnt):
                    _, an, _, _, _, at, ad = struct.unpack_from("<iiiHBBI", tail, ap)
                    rid = res_ids[an] if an < len(res_ids) else 0
                    if rid == ATTR_KEY_ID and at == 0x03 and strings[ad] == "23":
                        already_has_23 = True
                    ap += asz
                if first_rbp_start is None:
                    first_rbp_start = pos
        elif ct == 0x0103:
            _, name_idx = struct.unpack_from("<ii", tail, pos + 16)
            if (
                first_rbp_start is not None
                and first_rbp_end is None
                and strings[name_idx] == "miuix.preference.RadioButtonPreference"
            ):
                first_rbp_end = pos + cs
        pos += cs

    if already_has_23:
        return axml
    if first_rbp_start is None or first_rbp_end is None:
        raise ValueError(f"No RadioButtonPreference found in {xml_name}")

    # Clone first RadioButtonPreference START+END chunk and patch title=0x7f12077e & key=STR[key23_idx]
    cloned = bytearray(tail[first_rbp_start:first_rbp_end])
    c_ct, c_ch, c_cs = struct.unpack_from("<HHI", cloned, 0)
    assert c_ct == 0x0102
    astart, asz, acnt = struct.unpack_from("<HHH", cloned, 24)
    ap = 16 + astart
    patched_title = patched_key = False
    for _ in range(acnt):
        ans, an, araw, vsz, v0, atype, adata = struct.unpack_from("<iiiHBBI", cloned, ap)
        rid = res_ids[an] if an < len(res_ids) else 0
        if rid == ATTR_TITLE_ID:
            # @string/preferred_network_type_pref_entries_only_5g (TYPE_REFERENCE = 0x01)
            struct.pack_into("<iiiHBBI", cloned, ap, ans, an, -1, 8, 0, 0x01, RES_STR_ONLY_5G)
            patched_title = True
        elif rid == ATTR_KEY_ID:
            # key = "23" (TYPE_STRING = 0x03)
            struct.pack_into("<iiiHBBI", cloned, ap, ans, an, key23_idx, 8, 0, 0x03, key23_idx)
            patched_key = True
        ap += asz

    if not (patched_title and patched_key):
        raise ValueError(f"Failed to patch title/key in cloned RadioButtonPreference for {xml_name}")

    new_tail = tail[:first_rbp_end] + bytes(cloned) + tail[first_rbp_end:]
    new_total = hdr + new_sp_size + len(new_tail)
    out = bytearray(struct.pack("<HHI", 0x0003, hdr, new_total))
    out.extend(sp_chunk)
    out.extend(new_tail)
    return bytes(out)


def _verify_nr_xml(axml: bytes, xml_name: str) -> list[tuple[str, int]]:
    hdr, _, _, _, _, _, strings = _decode_axml_string_pool(axml)
    pos = hdr
    total = len(axml)
    res_ids = []
    items = []
    while pos < total:
        ct, ch, cs = struct.unpack_from("<HHI", axml, pos)
        if cs == 0 or pos + cs > total:
            raise ValueError(f"Corrupt AXML chunk in {xml_name} at 0x{pos:x}")
        if ct == 0x0180:
            res_ids = list(struct.unpack_from(f"<{(cs - ch) // 4}I", axml, pos + ch))
        elif ct == 0x0102:
            _, name_idx = struct.unpack_from("<ii", axml, pos + 16)
            if strings[name_idx] == "miuix.preference.RadioButtonPreference":
                astart, asz, acnt = struct.unpack_from("<HHH", axml, pos + 24)
                ap = pos + 16 + astart
                kval = None
                tref = 0
                for _ in range(acnt):
                    _, an, _, _, _, at, ad = struct.unpack_from("<iiiHBBI", axml, ap)
                    rid = res_ids[an] if an < len(res_ids) else 0
                    if rid == ATTR_KEY_ID and at == 0x03:
                        kval = strings[ad]
                    elif rid == ATTR_TITLE_ID and at == 0x01:
                        tref = ad
                    ap += asz
                items.append((kval, tref))
        pos += cs
    if ("23", RES_STR_ONLY_5G) not in items:
        raise ValueError(f"Verification failed: ('23', 0x{RES_STR_ONLY_5G:x}) not in {xml_name}: {items}")
    return items


def patch_teleservice_apk(src: str, dst: str) -> None:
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

    target_xml_set = set(TARGET_NR_XMLS)
    out_local = bytearray()
    new_cd = bytearray()
    dex_patched = False
    xmls_patched = set()

    for idx, (name, comp, crc, csz, usz, lh_off, cd_rec) in enumerate(entries):
        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid LFH at 0x{lh_off:x} for {name}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        next_off = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end:next_off]

        if name == "classes.dex":
            if comp != 0 or csz != usz:
                raise ValueError(f"Expected Stored classes.dex, got comp={comp}")
            dex = bytearray(buf[data_start : data_start + usz])
            if dex[:4] != b"dex\n":
                raise ValueError("Invalid classes.dex header")
            for label, off, orig, repl in DEX_PATCHES:
                assert len(orig) == len(repl), label
                cur = bytes(dex[off : off + len(orig)])
                if cur != orig:
                    raise ValueError(
                        f"Mismatch in {label} at classes.dex+0x{off:x}:\n"
                        f"  got:      {cur.hex(' ')}\n"
                        f"  expected: {orig.hex(' ')}"
                    )
                dex[off : off + len(repl)] = repl
                print(f"Patched DEX: {label} @ 0x{off:x} ({len(orig)} B)")
            dex[12:32] = hashlib.sha1(dex[32:]).digest()
            struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
            new_crc = zlib.crc32(dex) & 0xFFFFFFFF
            payload = bytes(dex)
            new_usz = len(payload)
            new_csz = new_usz
            print(f"classes.dex patched: crc 0x{crc:08x} -> 0x{new_crc:08x}")
            dex_patched = True
            modified = True
        elif name in target_xml_set:
            if comp == 0:
                axml = buf[data_start : data_start + csz]
            elif comp == 8:
                axml = zlib.decompress(buf[data_start : data_start + csz], -15)
            else:
                raise ValueError(f"Unsupported comp={comp} for {name}")
            new_axml = _insert_nr_only_option(axml, name)
            items = _verify_nr_xml(new_axml, name)
            new_crc = zlib.crc32(new_axml) & 0xFFFFFFFF
            new_usz = len(new_axml)
            if comp == 0:
                payload = new_axml
            else:
                co = zlib.compressobj(9, zlib.DEFLATED, -15)
                payload = co.compress(new_axml) + co.flush()
            new_csz = len(payload)
            xmls_patched.add(name)
            if name in ("res/xml/preferred_network_type_mtk_nr.xml", "res/xml/preferred_network_type_nr.xml"):
                print(f"Patched XML {name}: keys={[k for k, _ in items]}")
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

    if not dex_patched:
        raise ValueError("classes.dex not found in MtkTeleService.apk")
    if xmls_patched != target_xml_set:
        raise ValueError(f"Missing NR XMLs: {target_xml_set - xmls_patched}")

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
        for xname in TARGET_NR_XMLS:
            _verify_nr_xml(zf.read(xname), xname)
        v_dex = zf.read("classes.dex")
        exp_adler = struct.unpack_from("<I", v_dex, 8)[0]
        if (zlib.adler32(v_dex[12:]) & 0xFFFFFFFF) != exp_adler:
            raise ValueError("classes.dex Adler32 verification failed")
        if hashlib.sha1(v_dex[32:]).digest() != v_dex[12:32]:
            raise ValueError("classes.dex SHA-1 verification failed")

    print(
        f"Wrote {dst} ({len(out)} bytes), {len(DEX_PATCHES)} DEX hooks + "
        f"{len(xmls_patched)} NR XMLs + ZIP/Align/SigBlock: PASS"
    )
    print(f"SHA256={hashlib.sha256(out).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_MtkTeleService.apk> <out_MtkTeleService.apk>")
        return 1
    patch_teleservice_apk(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
