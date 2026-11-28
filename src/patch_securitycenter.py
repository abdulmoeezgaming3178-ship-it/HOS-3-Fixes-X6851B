#!/usr/bin/env python3
"""
Surgical DEX patcher for HyperOS 3 MIUISecurityCenterGlobal (12.8.6-260915.1.1) on Infinix X6871.

Preserves the original Xiaomi APK Signing Block ("APK Sig Block 42") and exact
4096-byte Stored .so / 4-byte Stored resources.arsc alignment while applying:

  classes2.dex (7 hooks):
    1. Le4/c;.c (0x4BBD3A): storage/security warning dialog CountDownTimer 4000 ms -> 0 ms.
    2. LH3/c;.v()Z (0x19A480): unlock Wild Boost support unconditionally.
    3. GameBoosterFeatureUtils J.V()Z (0x49F3DC): unlock Game Turbo Smart/Bypass Charging.
    4. GameBoosterFeatureUtils J.d0()Z (0x49F5E2): NOP IS_INTERNATIONAL_BUILD -> Voice Changer Global.
    5. GameBoosterFeatureUtils J.e0()Z (0x49F624): remove_screen_off_hold_on -> false.
    6. GameBooster p0.f(String)Z (0x4A9A6C): unlock Crosshair / Gunsight for ALL games.
    7. GameBooster p0.e()ArrayList (0x4A9D16): return empty list -> Macro for ALL games.

  classes3.dex (20 hooks):
    8.  Lt4/v;.i()Z (0x57ED28): Video Toolbox "Play video sound with screen off" on Global.
    9.  Lt4/q;.g()Z (0x57DCE8): Video Toolbox Theatre Mode.
    10. Lt4/q;.c(String)Z (0x57DBA8): Video Toolbox Cinema Vision 3D LUT.
    11. powercenter.charge.protect.e.k()Z (0x39DC78): Smart Charge / Charge Protection UI.
    12. Lo7/B;.H()Z (0x55CF00): Smart Charge UI support.
    13. Lo7/n;.b()Z (0x5597E0): Bypass Charging support.
    14. Lo7/t;.c(I)Z (0x55ACBC): Bypass Charging mode support.
    15-18. InterceptBaseFragment / InterceptPermissionFragment countdown timers -> 0 ms.
    19-23. AdbInputApplyActivity (+ Handler) USB debugging / Security settings timers -> 0 ms.
    24-27. RootApplyActivity (+ Handler) root warning timers -> 0 ms.

Usage:
    python patch_securitycenter.py <updated_com.miui.securitycenter.apk> <out_MIUISecurityCenterGlobal.apk>
"""

import hashlib
import os
import struct
import sys
import zipfile
import zlib

DEX_PATCHES = {
    "classes2.dex": [
        # 1. Le4/c;.c (0x4BBD3A): const-wide/16 v3, 4000 -> 0
        (0x4BBD3A, bytes.fromhex("16 03 a0 0f"), bytes.fromhex("16 03 00 00")),
        # 2. LH3/c;.v()Z (0x19A480): support_wild_boost -> true
        (0x19A480, bytes.fromhex("1a 00 23 d7"), bytes.fromhex("12 10 0f 00")),
        # 3. GameBoosterFeatureUtils J.V()Z (0x49F3DC): persist.vendor.smartchg -> true
        (0x49F3DC, bytes.fromhex("1a 00 c9 c2"), bytes.fromhex("12 10 0f 00")),
        # 4. GameBoosterFeatureUtils J.d0()Z (0x49F5E2, pc 0003): NOP IS_INTERNATIONAL_BUILD gate
        (0x49F5E2, bytes.fromhex("39 00 17 00"), bytes.fromhex("00 00 00 00")),
        # 5. GameBoosterFeatureUtils J.e0()Z (0x49F624): remove_screen_off_hold_on -> false
        (0x49F624, bytes.fromhex("1a 00 ee c8"), bytes.fromhex("12 00 0f 00")),
        # 6. GameBooster p0.f(String)Z (0x4A9A6C): Crosshair / Gunsight for ALL games
        (0x4A9A6C, bytes.fromhex("62 00 6b 87"), bytes.fromhex("12 10 0f 00")),
        # 7. GameBooster p0.e()ArrayList (0x4A9D16, pc 0005..000a): Macro for ALL games
        (
            0x4A9D16,
            bytes.fromhex("1a 01 29 c4 71 20 98 f8 01 00 0c 00"),
            bytes.fromhex("00 00 00 00 00 00 00 00 00 00 00 00"),
        ),
        # 8-12. DockAppEditActivity: Sidebar app limit 10 -> 50 (HyperCeiler/XApps parity)
        (0x42D8CA, bytes.fromhex("13 01 0a 00"), bytes.fromhex("13 01 32 00")),
        (0x42DBD2, bytes.fromhex("13 03 0a 00"), bytes.fromhex("13 03 32 00")),
        (0x42DD2C, bytes.fromhex("13 00 0a 00"), bytes.fromhex("13 00 32 00")),
        (0x42DEF2, bytes.fromhex("13 01 0a 00"), bytes.fromhex("13 01 32 00")),
        (0x42E02C, bytes.fromhex("13 03 0a 00"), bytes.fromhex("13 03 32 00")),
        # 13. Lw1/k;.o()Z (0x4E7314): DisableRootCheck -> false
        (0x4E7314, bytes.fromhex("63 00 de 8b"), bytes.fromhex("12 00 0f 00")),
        # 14. GameBoosterFeatureUtils J.h()Z (0x49E928): support_game_gunsight -> true
        (0x49E928, bytes.fromhex("71 00 40 c5 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 15. Lh3/a;.l(String)Z (0x4BF1A4): UnlockGunService (Crosshair/Gunsight for all games) -> true
        (0x4BF1A4, bytes.fromhex("71 00 a7 e0 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # --- Round 13: Flagship Game Turbo unlocks + ad removal (all tries=[] or strictly before try[0]) ---
        # 16. LN3/g;.s()Z (0x1ACC70, tries=0): isSupportGameModeChange -> true
        (0x1ACC70, bytes.fromhex("60 00 1a 09"), bytes.fromhex("12 10 0f 00")),
        # 17. GameBoosterFeatureUtils J.A()Z (0x49EE34, tries=0): support_video_dfps -> true
        (0x49EE34, bytes.fromhex("1a 00 20 d7"), bytes.fromhex("12 10 0f 00")),
        # 18. GameBoosterFeatureUtils J.L()Z (0x49F13C, tries=0): support_wifi_low_latency_mode -> true
        (0x49F13C, bytes.fromhex("71 00 b3 e0 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 19. GameBoosterFeatureUtils J.M()Z (0x49F180, tries=0): support_network_rps_mode -> true
        (0x49F180, bytes.fromhex("1a 00 04 ab"), bytes.fromhex("12 10 0f 00")),
        # 20. GameBoosterFeatureUtils J.N()Z (0x49F1EC, pc 0..1 before try[0]@2): isSupportNetworkOpt -> true
        (0x49F1EC, bytes.fromhex("1a 00 6e 1c"), bytes.fromhex("12 10 0f 00")),
        # 21. GameBoosterFeatureUtils J.R()Z (0x49F2E8, tries=0): support_paper_eyecare -> true
        (0x49F2E8, bytes.fromhex("1a 00 1a d7"), bytes.fromhex("12 10 0f 00")),
        # 22. GameBoosterFeatureUtils J.Y()Z (0x49F4D8, tries=0): support_touchfeature_gamemode -> true
        (0x49F4D8, bytes.fromhex("71 00 b3 e0 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 23. GameBoosterFeatureUtils J.Z()Z (0x49F510, tries=0): support_touchfeature_gamemode -> true
        (0x49F510, bytes.fromhex("71 00 b3 e0 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 24. GameBoosterFeatureUtils J.b0()Z (0x49F584, tries=0): support_game_mi_time -> true
        (0x49F584, bytes.fromhex("1a 00 13 d7"), bytes.fromhex("12 10 0f 00")),
        # 25. GameBoosterFeatureUtils J.z()Z (0x49EE10, tries=0): remove_vgpaper -> false
        (0x49EE10, bytes.fromhex("1a 00 ef c8"), bytes.fromhex("12 00 0f 00")),
        # 26. GameBooster u.c()Z (0x499904, tries=0): persist.sys.smartop.support_dynamic_performance -> true
        (0x499904, bytes.fromhex("1a 00 b9 c2"), bytes.fromhex("12 10 0f 00")),
        # 27. GameAdImageView.d(View, int, int)Z (0x44ACAC, tries=0): NOP if-nez v5, +3 so it falls through to return v0 (false)
        (0x44ACAC, bytes.fromhex("12 00 39 05 03 00"), bytes.fromhex("12 00 00 00 00 00")),
    ],
    "classes3.dex": [
        # 16. Video Toolbox Lt4/v;.i()Z (0x57ED28): Play video sound with screen off on Global
        (0x57ED28, bytes.fromhex("71 00 bf 2e 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 17. Video Toolbox Lt4/q;.g()Z (0x57DCE8): Theatre Mode support
        (0x57DCE8, bytes.fromhex("60 00 dc a6"), bytes.fromhex("12 10 0f 00")),
        # 18. Video Toolbox Lt4/q;.c(String)Z (0x57DBA8): Cinema Vision 3D LUT support
        (0x57DBA8, bytes.fromhex("60 00 de a6"), bytes.fromhex("12 10 0f 00")),
        # 19. Video Toolbox Lt4/x;.C()Z (0x57F99C): Video FRC / MEMC support -> true
        (0x57F99C, bytes.fromhex("1a 00 82 c6"), bytes.fromhex("12 10 0f 00")),
        # 20. Video Toolbox Lt4/x;.K()Z (0x57FB20): Video VPP / Enhanced Visuals support -> true
        (0x57FB20, bytes.fromhex("1a 00 85 c6"), bytes.fromhex("12 10 0f 00")),
        # 16. powercenter.charge.protect.e.k()Z (0x39DC78): Smart Charge / Charge Protection
        (0x39DC78, bytes.fromhex("1a 00 d2 bd"), bytes.fromhex("12 10 0f 00")),
        # 17. Lo7/B;.H()Z (0x55CF00): Smart Charge UI support
        (0x55CF00, bytes.fromhex("1a 00 d2 bd"), bytes.fromhex("12 10 0f 00")),
        # 18. Lo7/n;.b()Z (0x5597E0): isSupportWirelessFastCharge (smartchg bit 5) -> false (remove Wireless Charging UI)
        (0x5597E0, bytes.fromhex("1a 00 d2 bd"), bytes.fromhex("12 00 0f 00")),
        # 18b. Lm7/a;.c()Z (0x54A530): persist.vendor.tx.speed.control (Wireless TX mode) -> false
        (0x54A530, bytes.fromhex("1a 00 d4 bd"), bytes.fromhex("12 00 0f 00")),
        # 19. Lo7/t;.t()Z (0x55AFAC): isSupportWirelessSilenceCharge -> false (remove Wireless Charging UI)
        (0x55AFAC, bytes.fromhex("13 00 80 00"), bytes.fromhex("12 00 0f 00")),
        # 20. Lo7/B;.n0()Z (0x55D5E4): isWirelessChargingSupported -> false (remove Wireless Reverse & search)
        (0x55D5E4, bytes.fromhex("1a 00 7a b1"), bytes.fromhex("12 00 0f 00")),
        # 20b. Lo7/B;.F(Context)I (PowerUtils.getSurfaceTemprature) @ 0x55dff4 (pc 0000..0003, strictly
        #      outside try[0]@0005): return -32768 (eliminates FileNotFoundException stack trace on every BATTERY_CHANGED)
        (0x55DFF4, bytes.fromhex("1a 06 60 94 1a 00 af 59"), bytes.fromhex("13 00 00 80 0f 00 00 00")),
        # 15. InterceptBaseFragment.<init> pc 0003: const/4 v0, 5 -> 0
        (0x35EDEE, bytes.fromhex("12 50"), bytes.fromhex("12 00")),
        # 16. InterceptBaseFragment.m0 pc 0000: const/4 v0, 5 -> 0
        (0x35EDD4, bytes.fromhex("12 50"), bytes.fromhex("12 00")),
        # 17. InterceptBaseFragment$b.c pc 0006: const-wide/16 v1, 1000 -> 0
        (0x35ED40, bytes.fromhex("16 01 e8 03"), bytes.fromhex("16 01 00 00")),
        # 18. InterceptPermissionFragment.m0 pc 0000: const/16 v0, 10 -> 0
        (0x35F818, bytes.fromhex("13 00 0a 00"), bytes.fromhex("13 00 00 00")),
        # 19. AdbInputApplyActivity.<init> pc 0006: const/4 v0, 5 -> 1
        (0x343B44, bytes.fromhex("12 50"), bytes.fromhex("12 10")),
        # 20. AdbInputApplyActivity.onCreate pc 009f: const-wide/16 v1, 1000 -> 0
        (0x344076, bytes.fromhex("16 01 e8 03"), bytes.fromhex("16 01 00 00")),
        # 21. AdbInputApplyActivity.onClick pc 003d: const/4 v0, 5 -> 1
        (0x343DC2, bytes.fromhex("12 50"), bytes.fromhex("12 10")),
        # 22. AdbInputApplyActivity.onClick pc 0086: const-wide/16 v0, 1000 -> 0
        (0x343E54, bytes.fromhex("16 00 e8 03"), bytes.fromhex("16 00 00 00")),
        # 23. AdbInputApplyActivity$a.handleMessage pc 00a7: const-wide/16 v1, 1000 -> 0
        (0x343A32, bytes.fromhex("16 01 e8 03"), bytes.fromhex("16 01 00 00")),
        # 24. RootApplyActivity.<init> pc 0006: const/4 v0, 5 -> 1
        (0x3616E4, bytes.fromhex("12 50"), bytes.fromhex("12 10")),
        # 25. RootApplyActivity.onCreate pc 009f: const-wide/16 v1, 1000 -> 0
        (0x3619FE, bytes.fromhex("16 01 e8 03"), bytes.fromhex("16 01 00 00")),
        # 26. RootApplyActivity.onClick pc 007d: const-wide/16 v2, 1000 -> 0
        (0x3618A2, bytes.fromhex("16 02 e8 03"), bytes.fromhex("16 02 00 00")),
        # 27. RootApplyActivity$a.handleMessage pc 00a7: const-wide/16 v1, 1000 -> 0
        (0x361596, bytes.fromhex("16 01 e8 03"), bytes.fromhex("16 01 00 00")),
        # --- Round 13: Performance Mode + Video Temp + Full Ad/OneTrack Removal ---
        # 28. Le7/g;.w()Z (0x51F230, tries=0): isSupportPerformanceMode -> true
        (0x51F230, bytes.fromhex("71 00 8d 2a 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 29. Lp4/m;.p()F (0x5632A0, pc 0..1 before try[0]@6): board temp fallback -> 0.0f (stops thermal throttle false-positive in Video Toolbox)
        (0x5632A0, bytes.fromhex("1a 00 b8 0a"), bytes.fromhex("12 00 0f 00")),
        # 30. BannerAdManager.loadAd()V (0x4B8F4C, tries=0): return-void
        (0x4B8F4C, bytes.fromhex("12 00"), bytes.fromhex("0e 00")),
        # 31. BannerAdManager.loadInternal(Z)V (0x4B8F90, tries=0): return-void
        (0x4B8F90, bytes.fromhex("54 30 fe 6e"), bytes.fromhex("0e 00 00 00")),
        # 32. BannerAdManager.loadAdWithUserAction(L)V (0x4B8F68, tries=0): return-void
        (0x4B8F68, bytes.fromhex("54 10 fd 6e"), bytes.fromhex("0e 00 00 00")),
        # 33. BannerAdManager.isAdPositionOpen()Z (0x4B8C98, tries=0): return false
        (0x4B8C98, bytes.fromhex("54 10 fd 6e"), bytes.fromhex("12 00 0f 00")),
        # 34. BannerAdManager.showAd(L)Z (0x4B8D70, tries=0): return false
        (0x4B8D70, bytes.fromhex("54 20 fd 6e"), bytes.fromhex("12 00 0f 00")),
        # 35. BannerAdManager.showAd(LIII)Z (0x4B8D2C, tries=0): return false
        (0x4B8D2C, bytes.fromhex("39 01 0b 00"), bytes.fromhex("12 00 0f 00")),
        # 36. OneTrack.isDisable()Z (0x5038F8, tries=0): return true (disables SecurityCenter analytics)
        (0x5038F8, bytes.fromhex("63 00 33 9b"), bytes.fromhex("12 10 0f 00")),
        # 37. OneTrackHelper.track(LLL)V (0x3074A4, tries=0): return-void
        (0x3074A4, bytes.fromhex("1a 00 4d d4"), bytes.fromhex("0e 00 00 00")),
        # 38. OneTrackHelper.trackClick(LL)V (0x3074E8, tries=0): return-void
        (0x3074E8, bytes.fromhex("1a 00 e1 78"), bytes.fromhex("0e 00 00 00")),
        # 39. OneTrackHelper.trackExpose(LL)V (0x307504, tries=0): return-void
        (0x307504, bytes.fromhex("1a 00 a6 85"), bytes.fromhex("0e 00 00 00")),
        # --- Round 21: Flagship 45W Hyper Charging support & Top-speed default ---
        # 40. LS6/g;.s(II)Z (FastChargeReceiver.isPowerSupport @ 0x1eb344): const/16 v0, #67 -> #30
        #     so X6871 45W triggers full HyperCharge (isPowerSupport=true) instead of being rejected below 67W.
        (0x1EB344, bytes.fromhex("13 00 43 00"), bytes.fromhex("13 00 1e 00")),
        # 41. com.miui.powercenter.h.W0()Z (key_fast_charge_enabled_default @ 0x3782a8): false -> true
        #     so Top speed stays enabled across unplug/replug unless user explicitly chooses Standard.
        (0x3782A8, bytes.fromhex("12 01"), bytes.fromhex("12 11")),
        # 42. LK6/c;.a()String (wired charging mode default @ 0x1c4d40):
        #     "WIRED_STANDARD" (str 0x6813) -> "WIRED_TOP_SPEED_FAST" (str 0x6814).
        (0x1C4D40, bytes.fromhex("1a 01 13 68"), bytes.fromhex("1a 01 14 68")),
    ],
}


def patch_apk_preserve_sigblock(src: str, dst: str) -> None:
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
    patched_names = set()
    for idx, (name, comp, crc, csz, usz, lh_off, cd_rec) in enumerate(entries):
        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid LFH at 0x{lh_off:x} for {name}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        next_off = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end:next_off]

        if name in DEX_PATCHES:
            if comp == 0:
                dex = bytearray(buf[data_start : data_start + csz])
            elif comp == 8:
                dex = bytearray(zlib.decompress(buf[data_start : data_start + csz], -15))
            else:
                raise ValueError(f"Unsupported comp={comp} for {name}")
            if len(dex) != usz or dex[:4] != b"dex\n":
                raise ValueError(f"Invalid {name} payload")
            for off, orig, repl in DEX_PATCHES[name]:
                assert len(orig) == len(repl)
                cur = bytes(dex[off : off + len(orig)])
                if cur != orig:
                    raise ValueError(
                        f"Mismatch in {name} at 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}"
                    )
                dex[off : off + len(repl)] = repl
            dex[12:32] = hashlib.sha1(dex[32:]).digest()
            struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
            new_crc = zlib.crc32(dex) & 0xFFFFFFFF
            if comp == 0:
                payload = bytes(dex)
            else:
                co = zlib.compressobj(6, zlib.DEFLATED, -15)
                payload = co.compress(bytes(dex)) + co.flush()
            new_csz = len(payload)
            print(f"{name} patched ({len(DEX_PATCHES[name])} hooks): crc 0x{crc:08x}->0x{new_crc:08x}, csz {csz}->{new_csz}")
            patched_names.add(name)

            lh = bytearray(buf[lh_off:data_start])
            align = 4 if comp == 0 else 1
            cur_data_pos = len(out_local) + len(lh)
            if align > 1 and (cur_data_pos % align) != 0:
                pad = align - (cur_data_pos % align)
                lh.extend(b"\x00" * pad)
                struct.pack_into("<H", lh, 28, lh_elen + pad)
            new_lh_off = len(out_local)
            if not (flag & 0x08):
                struct.pack_into("<III", lh, 14, new_crc, new_csz, usz)
            out_local.extend(lh)
            out_local.extend(payload)
            if flag & 0x08:
                if trailer[:4] == b"PK\x07\x08":
                    dd = bytearray(trailer[:16])
                    struct.pack_into("<III", dd, 4, new_crc, new_csz, usz)
                    out_local.extend(dd)
                else:
                    dd = bytearray(trailer[:12])
                    struct.pack_into("<III", dd, 0, new_crc, new_csz, usz)
                    out_local.extend(dd)
            struct.pack_into("<III", cd_rec, 16, new_crc, new_csz, usz)
            struct.pack_into("<I", cd_rec, 42, new_lh_off)
            new_cd.extend(cd_rec)
        else:
            align = 4096 if (comp == 0 and name.endswith(".so")) else (4 if comp == 0 else 1)
            lh_hdr = bytearray(buf[lh_off:data_start])
            cur_data_pos = len(out_local) + len(lh_hdr)
            if align > 1 and (cur_data_pos % align) != 0:
                pad = align - (cur_data_pos % align)
                lh_hdr.extend(b"\x00" * pad)
                struct.pack_into("<H", lh_hdr, 28, lh_elen + pad)
            new_lh_off = len(out_local)
            out_local.extend(lh_hdr)
            out_local.extend(buf[data_start:raw_entry_end])
            if flag & 0x08:
                dd_len = 16 if trailer[:4] == b"PK\x07\x08" else 12
                out_local.extend(trailer[:dd_len])
            struct.pack_into("<I", cd_rec, 42, new_lh_off)
            new_cd.extend(cd_rec)

    if patched_names != set(DEX_PATCHES.keys()):
        raise ValueError(f"Not all DEX targets patched: {patched_names}")

    if len(out_local) % 4096 != 0:
        pad = 4096 - (len(out_local) % 4096)
        out_local.extend(b"\x00" * pad)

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

    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC verification failed on {bad}")
        for info in zf.infolist():
            if info.compress_type == 0 and info.filename.endswith(".so"):
                lh_nlen, lh_elen = struct.unpack_from("<HH", out, info.header_offset + 26)
                d_off = info.header_offset + 30 + lh_nlen + lh_elen
                if d_off % 4096 != 0:
                    raise ValueError(f"Unaligned Stored .so {info.filename} @ 0x{d_off:x}")

    print(f"Wrote {dst} ({len(out)} bytes), ZIP CRC + .so 4K alignment + SigBlock: PASS")
    print(f"SHA256={hashlib.sha256(out).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <updated_com.miui.securitycenter.apk> <out_MIUISecurityCenterGlobal.apk>")
        return 1
    patch_apk_preserve_sigblock(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
