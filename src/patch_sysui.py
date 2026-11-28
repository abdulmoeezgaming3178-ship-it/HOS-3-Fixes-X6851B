#!/usr/bin/env python3
"""
In-place DEX patcher for HyperOS 3 MiuiSystemUI.apk (OS3.0.6.0.WMFMIXM).

Modifies Stored classes.dex, classes2.dex, and classes3.dex in place without
disturbing the APK Signing Block (v3 certificate preserved; safe for system_ext
boot with oat/ removed):
  classes.dex:
  1. 0x5195d8 (KeyguardViewMediatorInjector.needWakeUpAfterUnlockStartAnim, pc 0x000c):
     0x1112 (const/4 v1, 1) -> 0x0112 (const/4 v1, 0)
     Returns false so BiometricUnlockController and KeyguardViewMediator wake
     PowerManager immediately upon authentication instead of deferring wake-up
     until KeyguardViewMediator's 1000 ms remote-exit watchdog timeout expires
     while the panel is still in DOZE.

  classes2.dex:
  2. 0x3d454e (WindowRootView.dispatchKeyEvent, pc 0x015b..0x0185):
     Dispatches KEYCODE_GOTO (354, mapped from Goodix FOD EV_KEY 195) by key
     action instead of unconditionally calling notifyKeycodeGoto():
     ACTION_DOWN (repeatCount == 0) -> IFingerPrintManager.notifyKeycodeGoto()
     ACTION_UP                      -> IFingerPrintManager.onFpsPointerUp()
     Ignores key repeats while a finger is held on the sensor.

  classes3.dex:
  3. 0x46622a (MiuiGxzwIconView$2.onPointerEvent):
     0x000e (return-void) -> 0x0000 (nop)
     Fixes pointer events being dropped after boot unlock.
  4. 0x468228 (MiuiGxzwManager.<init>):
     0x0d38 (if-eqz v13, +10) -> 0x0d39 (if-nez v13, +10)
     Skips MiuiGxzwOverlayView allocation (removes full-screen 65.7% dim curtain)
     while keeping MiuiGxzwHightlightContainer (VRI[gxzw_icon]).
  5. 0x46638c (MiuiGxzwIconView.dismissFingerpirntIcon):
     Replaces 8-unit Slog.i with KeyguardCommonSettingObserver.getAodEnable()
     check; if AOD is enabled, cancels timer and returns without hiding the
     FOD icon (still turns screen off after 5s when AOD is disabled).
  6. 0x46c9ac (MiuiGxzwSensor$$ExternalSyntheticLambda0.run) and
     0x46cbae (MiuiGxzwSensor$1.onSensorChanged):
     Remaps missing Xiaomi put-up sensor 33171030 (0x01fa2656) to X6871
     wakeUp TYPE_TILT_DETECTOR (22 / 0x16) and NOPs mDeviceMoving=true so
     picking up/tilting the device shows the FOD icon on screen-off and still
     sleeps after 5s if untouched.
  7. 0x46984e (MiuiGxzwManager.stopDozing$1):
     Replaces unreachable mMiuiGxzwOverlayView block with
     if (mFingerprintMgr != null) mFingerprintMgr.extCmd(20, 1) so
     vendor.xiaomi.hardware.fingerprintextension-service re-syncs
     /sys/class/leds/lcd-backlight/brightness after panel_doze_disable(),
     preventing RM69220 LHBM map_index=0 black screen on AOD->Power->FOD.
  8. 0x469030 (MiuiGxzwManager.notifyKeycodeGoto, pc 0x000c..0x0020):
     Checks mCurrentNonUIMode == 0, mShowing == true, and mDozing == true, then
     calls MiuiGxzwIconView.onTouchDown() so pressing the FOD zone directly on
     AOD or off-screen wakes the panel (turnOnAodIfScreenOff), raises
     VRI[gxzw_icon] (RM69220 HBM + FULL_HBM_SET), and triggers Goodix capture.
  9. 0x4666de (MiuiGxzwIconView.onTouchDown, pc 0x001b..0x001d):
     NOPs DozeServiceHostInjector.fireFingerprintPressed(true) (6 bytes) so
     touching FOD in DOZE/OFF keeps the panel in native RM69220 AOD-HBM mode
     (aod=1) instead of calling panel_doze_disable() -> drm notify tp resume ->
     goodix_ts_resume ("resume key finger up" + chip_reset), which previously
     synthesized a fake EV_KEY 195 UP 63 ms into the press and aborted GF_HAL.
 10. 0x3f60fe (ChargeUtils.<clinit>):
     sput-boolean v0 -> v1 (false) so ChargeUtils.SUPPORT_WIRELESS_CHARGE is
     permanently false (X6871 has no wireless charging coil).

Usage:
    python patch_sysui.py <stock_MiuiSystemUI.apk> <out_MiuiSystemUI.apk>
"""
import hashlib
import shutil
import struct
import sys
import zlib


DEX_PATCHES = {
    "classes.dex": [
        # 1. KeyguardViewMediatorInjector.needWakeUpAfterUnlockStartAnim (pc 0x000c):
        #    const/4 v1, 1 -> const/4 v1, 0 (wake immediately on auth; removes 1000 ms DOZE watchdog stall)
        (0x5195D8, bytes.fromhex("12 11"), bytes.fromhex("12 01")),
        # 1b. Round 21: DeviceNotificationListenerImpl.structModelForCharge (pc 0x0026 @ 0x7213a4):
        #     const/16 v11, #50 -> const/16 v11, #30 so 45W triggers Dynamic Island "45W MAX" pill + shader.
        (0x7213A4, bytes.fromhex("13 0b 32 00"), bytes.fromhex("13 0b 1e 00")),
        # 1c. Round 21: DeviceNotificationListenerImpl.structModelForCharge catch(SettingNotFoundException)
        #     (pc 0x0043..0x0057 @ 0x7213de..0x721407): when key_fast_charge_enabled is unset, default v0 = 1
        #     ("45W MAX") & jump to pc 0x0059 (silences LogLevel.ERROR while respecting explicit 0=Standard).
        (
            0x7213DE,
            bytes.fromhex(
                "6e 10 29 f9 01 00 62 00 53 b9 22 0c 64 3e 13 0d 08 00 "
                "70 20 23 e9 dc 00 54 1d 41 b9 6e 56 33 e9 4d c0 0c 00 "
                "6e 20 31 e9 0d 00"
            ),
            bytes.fromhex("01 a0 28 15") + b"\x00\x00" * 19,
        ),
    ],
    "classes2.dex": [
        # 1. WindowRootView.dispatchKeyEvent (pc 0x015b..0x0185):
        #    ACTION_DOWN (repeatCount == 0) -> notifyKeycodeGoto()
        #    ACTION_UP                      -> onFpsPointerUp()
        (
            0x3D454E,
            bytes.fromhex(
                "71 00 ce f0 00 00 0c 01 72 10 c9 f0 01 00 54 88 ea 16 "
                "6e 10 18 f3 08 00 22 01 88 02 70 10 55 0b 01 00 1a 02 "
                "82 c2 6e 30 7d 0b 21 09 54 88 80 04 6e 10 2c f4 08 00 "
                "0a 09 35 93 0f 00 6e 20 20 f4 38 00 0c 02 b0 03 1f 02 "
                "d8 08 13 04 00 01 6e 30 26 1f 42 01 28 f2"
            ),
            bytes.fromhex(
                "6e 10 19 10 09 00 "  # invoke-virtual {v9}, KeyEvent.getAction()I
                "0a 02 "              # move-result v2
                "39 02 10 00 "        # if-nez v2, +0x10 (-> 016f)
                "6e 10 1f 10 09 00 "  # invoke-virtual {v9}, KeyEvent.getRepeatCount()I
                "0a 02 "              # move-result v2
                "39 02 21 00 "        # if-nez v2, +0x21 (-> 0186)
                "71 00 ce f0 00 00 "  # invoke-static {}, MiuiFingerPrintFactory.getFingerPrintManager()
                "0c 01 "              # move-result-object v1
                "72 10 c9 f0 01 00 "  # invoke-interface {v1}, IFingerPrintManager.notifyKeycodeGoto()V
                "28 18 "              # goto +0x18 (-> 0186)
                "33 02 17 00 "        # if-ne v2, v0, +0x17 (-> 0186)  (v0 == 1 == ACTION_UP)
                "71 00 ce f0 00 00 "  # invoke-static {}, MiuiFingerPrintFactory.getFingerPrintManager()
                "0c 01 "              # move-result-object v1
                "72 10 ca f0 01 00 "  # invoke-interface {v1}, IFingerPrintManager.onFpsPointerUp()V
                + "00 00 " * 14
            ),
        ),
        # 2. ToastInjector.updateBlurRes (0x6025a0): NOP MiuiConfigs.SHADOW_SUPPORTED check
        #    so Toasts switch from bloated 9-patch toast_frame (L/R=137, T=81, B=209 px padding)
        #    to compact toast_frame_new.xml (20dp/15.5dp padding, 16dp corners) while keeping
        #    global persist.sys.mi_shadow_supported=false for zero Settings dropdown/window shadow lag.
        (
            0x6025A0,
            bytes.fromhex("63 00 01 d5 38 00 31 00"),
            bytes.fromhex("00 00 00 00 00 00 00 00"),
        ),
        # 3. ClickableToast.<init> (0x5ed36c): NOP MiuiConfigs.SHADOW_SUPPORTED check
        #    so ClickableToast also uses compact toast_frame_new instead of oversized 9-patch frame.
        (
            0x5ED36C,
            bytes.fromhex("63 01 01 d5 38 01 6d 00"),
            bytes.fromhex("00 00 00 00 00 00 00 00"),
        ),
        # 4. KeyguardJankBinder.access$bind$processStep (0x290634, pc 0x16):
        #    NOP unused `Log.e(TAG, "No clock is available")` (6 bytes) that spammed logcat at
        #    144 Hz on every lock/unlock transition when MIUI custom clock replaces AOSP ClockController.
        (
            0x290634,
            bytes.fromhex("71 20 0e 0f 01 00"),
            bytes.fromhex("00 00 00 00 00 00"),
        ),
    ],
    "classes3.dex": [
        # 2. MiuiGxzwIconView$2.onPointerEvent: return-void -> nop
        (0x46622A, bytes.fromhex("0e 00"), bytes.fromhex("00 00")),
        # 3. MiuiGxzwManager.<init>: skip MiuiGxzwOverlayView allocation
        (0x468228, bytes.fromhex("38 0d 0a 00"), bytes.fromhex("39 0d 0a 00")),
        # 4. MiuiGxzwIconView.dismissFingerpirntIcon: keep FOD icon visible when AOD is enabled
        (
            0x46638C,
            bytes.fromhex("1a 00 00 60 1b 01 7a 00 01 00 71 20 e4 09 10 00"),
            bytes.fromhex("54 50 ff 59 6e 10 4d 96 00 00 0a 00 39 00 3a 00"),
        ),
        # 5a. MiuiGxzwSensor$$ExternalSyntheticLambda0.run: sensor 33171030 -> 22 (TYPE_TILT_DETECTOR)
        (
            0x46C9AC,
            bytes.fromhex("14 01 56 26 fa 01"),
            bytes.fromhex("14 01 16 00 00 00"),
        ),
        # 5b. MiuiGxzwSensor$1.onSensorChanged: NOP mDeviceMoving=true
        (
            0x46CBAE,
            bytes.fromhex("5c 45 f5 59"),
            bytes.fromhex("00 00 00 00"),
        ),
        # 6. MiuiGxzwManager.stopDozing$1: call mFingerprintMgr.extCmd(20, 1) after AOD->ON exit
        (
            0x46984E,
            bytes.fromhex(
                "54 62 3b 5a 38 02 18 00 1a 03 fa 5f 71 20 8d 09 13 00 5c 20 53 5a "
                "71 00 5c 97 00 00 0c 03 72 10 48 97 03 00 0a 03 39 03 07 00 "
                "52 23 5d 5a 6e 20 5d 98 32 00"
            ),
            bytes.fromhex(
                "54 62 2e 5a 38 02 18 00 13 03 14 00 12 14 6e 30 55 06 32 04 "
                + "00 00 " * 16
            ),
        ),
        # 7. MiuiGxzwManager.notifyKeycodeGoto (pc 0x000c..0x0020):
        #    If mCurrentNonUIMode == 0 && mShowing && mDozing, call onTouchDown().
        (
            0x469030,
            bytes.fromhex(
                "6e 10 9e 11 02 00 0c 00 71 10 b4 98 00 00 0a 00 38 00 0d 00 "
                "52 20 f4 59 39 00 09 00 55 20 51 59 38 00 05 00 6e 10 f5 97 02 00"
            ),
            bytes.fromhex(
                "52 20 f4 59 "        # iget v0, v2, mCurrentNonUIMode (0x59f4)
                "39 00 13 00 "        # if-nez v0, +0x13 (-> 0021)
                "55 20 51 59 "        # iget-boolean v0, v2, mShowing (0x5951)
                "38 00 0f 00 "        # if-eqz v0, +0x0f (-> 0021)
                "55 20 f9 59 "        # iget-boolean v0, v2, mDozing (0x59f9)
                "38 00 0b 00 "        # if-eqz v0, +0x0b (-> 0021)
                "6e 10 ed 97 02 00 "  # invoke-virtual {v2}, MiuiGxzwIconView.onTouchDown()V
                + "00 00 " * 6
            ),
        ),
        # 8. MiuiGxzwIconView.onTouchDown (pc 0x001b..0x001d):
        #    NOP invoke-virtual {v0, v1}, DozeServiceHostInjector.fireFingerprintPressed(Z)V
        #    Keeps RM69220 in DOZE (aod=1) during FOD capture so goodix_ts_resume does not
        #    run chip_reset and synthesize a fake EV_KEY 195 UP mid-scan.
        (
            0x4666DE,
            bytes.fromhex("6e 20 74 1b 10 00"),
            bytes.fromhex("00 00 00 00 00 00"),
        ),
        # 9. ChargeUtils.<clinit> (0x3F60FE): sput-boolean v0 -> v1 (0 / false)
        #    Sets ChargeUtils.SUPPORT_WIRELESS_CHARGE = false (X6871 has no wireless charging).
        (
            0x3F60FE,
            bytes.fromhex("6a 00 c8 4f"),
            bytes.fromhex("6a 01 c8 4f"),
        ),
        # 10. ToastLinearLayout.onMeasure (0x50db98): NOP MiuiConfigs.SHADOW_SUPPORTED check
        #     so ToastLinearLayout uses compact wrap-content width instead of forcing 350dp toast_unblur_width.
        (
            0x50DB98,
            bytes.fromhex("63 00 f0 81 38 00 0c 00"),
            bytes.fromhex("00 00 00 00 00 00 00 00"),
        ),
        # 11. Round 21: MIUIStrongToastControl.structureChargeStrongToast (pc 0x0017 @ 0x50f8fa):
        #     const/16 v6, #50 -> const/16 v6, #30 so 45W triggers flagship Strong Toast "45W MAX",
        #     strong_supper_charge=1, decimal SoC, and raw/double_charge.mp4.
        (0x50F8FA, bytes.fromhex("13 06 32 00"), bytes.fromhex("13 06 1e 00")),
        # 12. Round 21: MIUIStrongToastControl.getSupportCharge$1 catch(SettingNotFoundException)
        #     (pc 0x001f..0x0025 @ 0x50fa9a..0x50faa7): default v1 = 1 ("45W MAX") when unset
        #     (silences Log.e while respecting explicit 0=Standard).
        (
            0x50FA9A,
            bytes.fromhex("1a 03 26 5e 1a 02 40 69 71 20 8d 09 23 00"),
            bytes.fromhex("12 11") + b"\x00\x00" * 6,
        ),
        # 13. Round 21: MiuiChargeController.onContentChanged catch(NumberFormatException) (0x3f7236):
        #     move v4, v1 (0) -> move v4, v2 (1) so unset key_fast_charge_enabled defaults mIsFastCharge=true
        #     (Lockscreen "45W MAX" + golden double lightning + "Boosting charging speed") while explicit "0" -> false.
        (0x3F7236, bytes.fromhex("01 14"), bytes.fromhex("01 24")),
        # 14. Round 21: ChargeUtils.getTemplateIdFromJson catch block (0x3f6090):
        #     NOP Log.e("ChargeUtils", "getClockBean fail", e) to silence plug-in NPE traces on empty clockInfo.
        (0x3F6090, bytes.fromhex("71 30 90 09 10 02"), bytes.fromhex("00 00 00 00 00 00")),
        # 15. Round 27: MiuiDecorationSamplingHelper.lambda$unregisterSamplingListener$2 (0x29adb6):
        #     NOP `if-eqz v0 -> 0010` after sc.isValid() so SurfaceControl.release() ALWAYS closes its
        #     CloseGuard when sc != null even if parent surface was torn down mid-transition.
        (0x29ADB6, bytes.fromhex("38 00 05 00"), bytes.fromhex("00 00 00 00")),
        # 16. Round 27: MiuiDecorationSamplingHelper.updateSamplingListener() (0x29b098 & 0x29b0ea):
        #     Replace the post-register Slog.i block (0x29b098) and the broken post-unregister
        #     `if (!mSamplingRegistered) Slog.i(...)` storm (0x29b0ea, 2,714x in live8) with
        #     `return-void; nop` on exact 2-word instruction boundaries (eliminates StringBuilder/Slog churn).
        (0x29B098, bytes.fromhex("62 00 fa 28"), bytes.fromhex("0e 00 00 00")),
        (0x29B0EA, bytes.fromhex("55 60 07 29"), bytes.fromhex("0e 00 00 00")),
    ],
    "resources.arsc": [
        # 9. Flagship HyperOS 3 SystemUI booleans (HyperUnlocked parity, compact TYPE_INT_BOOLEAN):
        #    bool/config_volumeDialogUseBackgroundBlur (0x7f050068): false -> true (real-time volume bar blur)
        (0xA461C0, bytes.fromhex("00 00 00 00"), bytes.fromhex("ff ff ff ff")),
        #    bool/flag_charging_ripple (0x7f05008f): false -> true
        (0xA46238, bytes.fromhex("00 00 00 00"), bytes.fromhex("ff ff ff ff")),
        #    NOTE: bool/shade_screenshot_blur (0x7f0500bb @ 0xA46318) MUST remain false!
        #    ShadeBlurController$miBlurOpen$1 computes: _miBlurOpened && !superSaveMode && !screenshotBlur.
        #    Flipping shade_screenshot_blur=true forced miBlurOpen=false & made Control Center transparent!
        #    bool/support_hyperos_device_controls_feature (0x7f0500d4): false -> true
        (0xA463A0, bytes.fromhex("00 00 00 00"), bytes.fromhex("ff ff ff ff")),
    ],
}


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_MiuiSystemUI.apk> <out_MiuiSystemUI.apk>")
        return 1

    src, dst = sys.argv[1], sys.argv[2]
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd == -1:
        raise ValueError("ZIP EOCD not found")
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
        if name in DEX_PATCHES:
            entries[name] = (p, comp, crc, csz, usz, lh_off)
        p += 46 + nlen + elen + clen

    for dex_name, patches in DEX_PATCHES.items():
        if dex_name not in entries:
            raise ValueError(f"{dex_name} not found in APK")
        cd_pos, comp, old_crc, csz, usz, lh_off = entries[dex_name]
        if comp != 0 or csz != usz:
            raise ValueError(f"Expected Stored {dex_name}, got comp={comp}")

        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid local header at 0x{lh_off:x}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        dex_start = lh_off + 30 + lh_nlen + lh_elen
        dex = bytearray(buf[dex_start : dex_start + usz])
        is_dex = dex_name.endswith(".dex")
        if is_dex and dex[:4] != b"dex\n":
            raise ValueError(f"{dex_name} does not start with DEX magic")
        if dex_name == "resources.arsc" and dex[:2] != b"\x02\x00":
            raise ValueError("resources.arsc does not start with RES_TABLE_TYPE magic")

        for off, orig, repl in patches:
            assert len(orig) == len(repl), f"Length mismatch in {dex_name} at 0x{off:x}"
            cur = bytes(dex[off : off + len(orig)])
            if cur != orig:
                raise ValueError(
                    f"Unexpected bytes in {dex_name} at 0x{off:x}:\n"
                    f"  got:      {cur.hex(' ')}\n"
                    f"  expected: {orig.hex(' ')}"
                )
            dex[off : off + len(repl)] = repl

        if is_dex:
            dex[12:32] = hashlib.sha1(dex[32:]).digest()
            struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)

        new_crc = zlib.crc32(dex) & 0xFFFFFFFF
        buf[dex_start : dex_start + usz] = dex
        struct.pack_into("<I", buf, lh_off + 14, new_crc)
        struct.pack_into("<I", buf, cd_pos + 16, new_crc)
        print(f"{dex_name} CRC: 0x{old_crc:08x} -> 0x{new_crc:08x}")

    with open(dst, "wb") as f:
        f.write(buf)

    print(f"Wrote {dst}")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
