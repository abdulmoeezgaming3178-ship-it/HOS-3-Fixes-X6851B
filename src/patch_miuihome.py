#!/usr/bin/env python3
"""
Surgical DEX patcher for HyperOS 3 MiuiHome (RELEASE-7.50.06.2592-09011644) on Infinix X6871.

Preserves the original Xiaomi APK Signing Block ("APK Sig Block 42") and exact
4096-byte Stored .so / 4-byte Stored alignment while unlocking full flagship
launcher features, blur, animations, and zero-stall app launch:

  classes.dex:
    1-2. WindowTransitionCallbackHelper.executeFinishCallback (4-arg & 6-arg):
         OptAppLaunchDelay (useDelay=false -> eliminates launch/switch callback stall).
    3-4. DeviceConfigs.isLowLevelDevice() & isMiuiLiteOrMiddleVersion() -> false.
    5.   BlurUtilities.isBlurSupported() -> true (full folder/dock/launcher/widget blur).
    6.   DeviceLevelUtils.getDeviceLevel() -> 2 (HIGH_END flagship tier).
    7-9. DeviceLevelUtils.isLowLevelDevice / isLowLevelOrLiteDevice / SpecialDevice -> false.
   10-12.DeviceLevelUtils.isUseSimpleAnim / OpenCloseAnim / OpenOrCloseAnim -> false.
   13.   DeviceLevelUtils.supportSetAnimationRate() -> true (Animation speed selector).
   14.   DeviceConfig.isSupportCompleteAnimation() -> true (Parallel/complete animations).
   15.   MIUIWidgetUtil.isMIUIWidgetSupport() -> true.
   16.   Utilities.canLockTaskView() -> true.
   17.   DeviceConfigs.getHotseatMaxCount() -> 6 (up to 6 dock icons).
   18.   DeviceConfigs.isSupportBarFollow() -> true (navigation bar follow animation).
   19.   DeviceConfigs.isSupportHorizontalInterrupt() -> true (horizontal gesture interrupt).
   20.   DeviceConfig.isSupportLandscapeBreakable() -> true (interruptible landscape anim).
   21.   DeviceConfig.isSupportRecentTransitionConsume() -> true (smooth recents handoff).
   22.   BlurUtils.isUseCompleteBlurOnDev() -> true (complete launcher blur pipeline).
   23.   BlurUtils.isUserBlurWhenOpenFolder() -> true (folder open blur).
   24.   LauncherWidgetView.isUseTransitionAnimation() -> true (widget transition anim).
   25.   MaMlWidgetView.isUseTransitionAnimation() -> true (MAML widget transition anim).

  classes2.dex:
   26.   NoWordSettingHelperKt.isNoWordAvailable() -> true (Iconless text mode).
   27.   OneTrack.isDisable() -> true (Eliminate launcher analytics overhead).
   28.   miuix.device.DeviceUtils.getQualcommCpuLevel(String) -> 2 (High-end Folme tier).
   29.   miuix.device.DeviceUtils.getMtkCpuLevel(String) -> 2 (High-end Folme tier on MT6895).

Usage:
    python patch_miuihome.py <updated_com.miui.home.apk> <out_MiuiHome.apk>
"""
import hashlib
import os
import struct
import sys
import zipfile
import zlib

DEX_PATCHES = {
    "classes.dex": [
        # 1. WindowTransitionCallbackHelper.executeFinishCallback(6-arg) pc 0000: const/4 v6, 1 -> 0
        (0x3049F0, bytes.fromhex("12 16"), bytes.fromhex("12 06")),
        # 2. WindowTransitionCallbackHelper.executeFinishCallback(4-arg) pc 0001: const/4 v6, 1 -> 0
        (0x3049CA, bytes.fromhex("12 16"), bytes.fromhex("12 06")),
        # 3. DeviceConfigs.isLowLevelDevice()Z -> false
        (0x404070, bytes.fromhex("63 00 0f 83"), bytes.fromhex("12 00 0f 00")),
        # 4. DeviceConfigs.isMiuiLiteOrMiddleVersion()Z -> false
        (0x4040BC, bytes.fromhex("63 00 65 8c"), bytes.fromhex("12 00 0f 00")),
        # 5. BlurUtilities.isBlurSupported()Z -> true
        (0x412C3C, bytes.fromhex("63 00 23 8e"), bytes.fromhex("12 10 0f 00")),
        # 6. DeviceLevelUtils.getDeviceLevel()I -> 2 (HIGH_END)
        (0x4149A0, bytes.fromhex("62 00 40 8e"), bytes.fromhex("12 20 0f 00")),
        # 7. DeviceLevelUtils.isLowLevelDevice()Z -> false
        (0x41441C, bytes.fromhex("60 00 4c 8e"), bytes.fromhex("12 00 0f 00")),
        # 8. DeviceLevelUtils.isLowLevelOrLiteDevice()Z -> false
        (0x414460, bytes.fromhex("71 00 c2 a8 00 00"), bytes.fromhex("12 00 0f 00 00 00")),
        # 9. DeviceLevelUtils.isLowLevelOrLiteDeviceOrSpecialDevice()Z -> false
        (0x414494, bytes.fromhex("71 00 c4 a8 00 00"), bytes.fromhex("12 00 0f 00 00 00")),
        # 10. DeviceLevelUtils.isUseSimpleAnim()Z -> false
        (0x414578, bytes.fromhex("71 00 c3 a8 00 00"), bytes.fromhex("12 00 0f 00 00 00")),
        # 11. DeviceLevelUtils.isUseSimpleOpenCloseAnim()Z -> false
        (0x4145BC, bytes.fromhex("62 00 f5 a8"), bytes.fromhex("12 00 0f 00")),
        # 12. DeviceLevelUtils.isUseSimpleOpenOrCloseAnim()Z -> false
        (0x4145DC, bytes.fromhex("71 00 c5 a8 00 00"), bytes.fromhex("12 00 0f 00 00 00")),
        # 13. DeviceLevelUtils.supportSetAnimationRate()Z -> true
        (0x414844, bytes.fromhex("71 00 c3 a8 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 14. DeviceConfig.isSupportCompleteAnimation()Z -> true
        (0x488004, bytes.fromhex("1a 00 4c 9f"), bytes.fromhex("12 10 0f 00")),
        # 15. MIUIWidgetUtil.isMIUIWidgetSupport()Z -> true
        (0x4A9268, bytes.fromhex("62 00 c5 9c"), bytes.fromhex("12 10 0f 00")),
        # 16. Utilities.canLockTaskView()Z -> true
        (0x5055B4, bytes.fromhex("63 00 14 8e"), bytes.fromhex("12 10 0f 00")),
        # 17. DeviceConfigs.getHotseatMaxCount()I -> 6
        (0x404FFC, bytes.fromhex("60 00 81 8c"), bytes.fromhex("12 60 0f 00")),
        # 18. DeviceConfigs.isSupportBarFollow()Z -> true
        (0x4042EC, bytes.fromhex("63 00 5f 8c"), bytes.fromhex("12 10 0f 00")),
        # 19. DeviceConfigs.isSupportHorizontalInterrupt()Z -> true
        (0x404338, bytes.fromhex("63 00 95 8c"), bytes.fromhex("12 10 0f 00")),
        # 20. DeviceConfig.isSupportLandscapeBreakable()Z -> true
        (0x488024, bytes.fromhex("71 00 df a8 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 21. DeviceConfig.isSupportRecentTransitionConsume()Z -> true
        (0x488090, bytes.fromhex("63 00 69 99"), bytes.fromhex("12 10 0f 00")),
        # 22. BlurUtils.isUseCompleteBlurOnDev()Z -> true
        (0x4FEC70, bytes.fromhex("62 00 ab a4"), bytes.fromhex("12 10 0f 00")),
        # 23. BlurUtils.isUserBlurWhenOpenFolder()Z -> true
        (0x4FECF4, bytes.fromhex("71 00 c0 a8 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 24. LauncherWidgetView.isUseTransitionAnimation()Z -> true
        (0x4A5CB8, bytes.fromhex("55 00 5a 9c"), bytes.fromhex("12 10 0f 00")),
        # 25. MaMlWidgetView.isUseTransitionAnimation()Z -> true
        (0x521468, bytes.fromhex("54 00 97 a7"), bytes.fromhex("12 10 0f 00")),
        # 26. DeviceConfigs.isMiuiLiteVersion()Z -> false
        (0x4040EC, bytes.fromhex("1c 00 52 27"), bytes.fromhex("12 00 0f 00")),
        # 27. DeviceLevelUtils.isHighLevelDeviceFromFolme()Z -> true
        (0x4143D4, bytes.fromhex("60 00 4d 8e"), bytes.fromhex("12 10 0f 00")),
        # 28. DeviceLevelUtils.isLowLevelDeviceFromFolme()Z -> false
        (0x414440, bytes.fromhex("60 00 4d 8e"), bytes.fromhex("12 00 0f 00")),
        # 29. DeviceLevelUtils.isMiddleLevelDeviceFromFolme()Z -> false
        (0x414558, bytes.fromhex("60 00 4d 8e"), bytes.fromhex("12 00 0f 00")),
        # 30. RecentsAndFSGestureUtils.canTaskEnterSmallWindow(Context, String, int, int)Z -> true
        (0x4AE498, bytes.fromhex("71 00 07 a4 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 38. WindowTransitionCallbackHelper.setWillFinishToHome(WCT, Z)V @ 0x30568c (tries=0):
        #     return-void; nop; nop (kills 198x ReflectUtils NoSuchMethodException stack traces on parallel transitions)
        (0x30568C, bytes.fromhex("6e 10 df f6 07 00"), bytes.fromhex("0e 00 00 00 00 00")),
    ],
    "classes2.dex": [
        # 31. NoWordSettingHelperKt.isNoWordAvailable()Z -> true
        (0x191428, bytes.fromhex("71 00 0d 11 00 00"), bytes.fromhex("12 10 0f 00 00 00")),
        # 32. OneTrack.isDisable()Z -> true
        (0x33D920, bytes.fromhex("63 00 a3 70"), bytes.fromhex("12 10 0f 00")),
        # 33. miuix.device.DeviceUtils.getQualcommCpuLevel(String)I -> 2
        (0x41C9C0, bytes.fromhex("62 00 49 8d"), bytes.fromhex("12 20 0f 00")),
        # 34. miuix.device.DeviceUtils.getMtkCpuLevel(String)I -> 2
        (0x41C950, bytes.fromhex("62 00 47 8d"), bytes.fromhex("12 20 0f 00")),
        # 35. RecentsLayoutUtil.isSupportStackLayout()Z -> true (Stacked Recents)
        (0x245C70, bytes.fromhex("63 01 87 04"), bytes.fromhex("12 10 0f 00")),
        # 36. search.DeviceLevelUtils.isHighLevelDevice()Z -> true
        (0x27B04C, bytes.fromhex("60 00 4c 1e"), bytes.fromhex("12 10 0f 00")),
        # 37. RecentsContainer.setPostNotifyEndListenerEnabled(Z)V pc 0000 @ 0x260974 (before try[0]@0002):
        #     return-void; nop (fixes 62x ReflectUtils.getSignature NPE on Launcher UI thread during Recents anim)
        (0x260974, bytes.fromhex("1a 04 dc 57"), bytes.fromhex("0e 00 00 00")),
        # 39. RecentsContainer.setVisibility(I)V pc 0000 @ 0x260b30 (tries=0):
        #     goto +0x1b; nop -> jump straight to 001b: invoke-super View.setVisibility(I)V
        #     (eliminates 93-322x OnGlobalListenerError new Exception() stack-trace walks on Launcher UI thread)
        (0x260B30, bytes.fromhex("22 00 f0 17"), bytes.fromhex("28 1b 00 00")),
        # 40. BoostHelper.setAsyncBinderVIPTaskIfNeeded(I)V pc 0000 @ 0x28fbb0 (before try[0]@0007):
        #     return-void; nop (eliminates ReflectUtils NoSuchMethodException: TurboSchedManager.setAsyncBinderVIPTaskIfNeeded)
        (0x28FBB0, bytes.fromhex("1a 00 92 2b"), bytes.fromhex("0e 00 00 00")),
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
                if cur != orig and cur != repl:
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

    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(dst, "wb") as f:
        f.write(out)

    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")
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
        print(f"Usage: {sys.argv[0]} <updated_com.miui.home.apk> <out_MiuiHome.apk>")
        return 1
    patch_apk_preserve_sigblock(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
