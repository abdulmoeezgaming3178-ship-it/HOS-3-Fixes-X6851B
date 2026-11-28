#!/usr/bin/env python3
"""
Surgical DEX patcher for PowerKeeper.apk and miui-services.jar on Infinix X6871 HyperOS 3:

  1. PowerKeeper.apk (/system_ext/app/PowerKeeper/PowerKeeper.apk, classes.dex Stored):
       - DisplayFrameSetting.<init> (0x175fac): MAX_SUPPORT_FPS fallback 120 -> 144.
       - DisplayFrameSetting.handleMessage (0x177c64, 0x177c84): Camera restore -> mUserFps.
       - DisplayFrameSetting.onForegroundChanged (6 sites): remove forced 60 Hz caps on
         Camera, Video, and Game apps so user's 120/144 Hz selection holds.
       - ThermalManager.getDisplayCtrlCode (0x120284): return 0 unconditionally so thermal
         spikes never force-clamp UI or gaming display refresh rate down to 60 Hz.

  2. miui-services.jar (/system_ext/framework/miui-services.jar, classes.dex Stored):
       - MiuiRefreshRatePolicy.adjustRefreshRateRange (0x47fa84): return null to suppress
         AOSP CameraServiceProxy [40, 60] Hz non-high-refresh-rate vote.
       - AutomaticBrightnessControllerImpl.setProximitySensorEnabled (0x2bd4f8): return-void
         to stop Elliptic Labs ultrasonic speaker proximity chirp after boot.
       - MiuiBatteryServiceImpl$11.onReceive (0x1d4956, 0x1d49b0..0x1d49e6) +
         BatteryHandler.updateMiuiPCBatteryChanged (0x1db8a8, case 40):
           * Removes mQuickChargeDelay gate so BATTERY_CHANGED immediately polls IMiCharge.
           * When qcType == 0 right at plug-in (before 45W PD/PE/TFCP finishes negotiating),
             schedules delayed re-polls (msg 40) at +2.0s, +4.5s, and +7.5s inside system_server.
           * msg 40 queries IMiCharge.getQuickChargeType(); as soon as qcType > 0, cancels
             remaining retries and dispatches msg 3 -> ACTION_QUICK_CHARGE_TYPE(4, 45W) +
             ACTION_SOC_DECIMAL -> triggers 45W MAX lockscreen animation & Fast Charging badge
             reliably under Enforcing without vendor /system/bin/cmd broadcasts.
       - MiuiBatteryServiceImpl.<init> (0x1dcd32): force mSupportWirelessCharge = false
         (removes Wireless Charging framework hooks on hardware without wireless coil).

Usage:
    python patch_camera_refresh_rate.py <stock_PowerKeeper.apk> <out_PowerKeeper.apk> <stock_miui-services.jar> <out_miui-services.jar>
"""

import hashlib
import os
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path

POWERKEEPER_PATCHES = {
    "classes.dex": [
        # 1. DisplayFrameSetting.<init> pc 035e: const/16 v8, 120 -> const/16 v8, 144
        (0x175FAC, bytes.fromhex("13 08 78 00"), bytes.fromhex("13 08 90 00")),
        # 2. DisplayFrameSetting.handleMessage pc 053e: iget v1, v0, mDefaultFps(0x1f16) -> mUserFps(0x1f7a)
        (0x177C64, bytes.fromhex("52 01 16 1f"), bytes.fromhex("52 01 7a 1f")),
        # 3. DisplayFrameSetting.handleMessage pc 054e..0551: mUserFps
        (
            0x177C84,
            bytes.fromhex("6e 10 36 41 02 00 0a 01"),
            bytes.fromhex("52 01 7a 1f 00 00 00 00"),
        ),
        # 4. DisplayFrameSetting.onForegroundChanged pc 058f: skip mVideoApps 60Hz cap
        (0x17B282, bytes.fromhex("38 02 0e 00"), bytes.fromhex("28 0e 00 00")),
        # 5. DisplayFrameSetting.onForegroundChanged pc 0659..065c: mPrivGames -> mUserFps
        (
            0x17B416,
            bytes.fromhex("6e 10 36 41 02 00 0a 02"),
            bytes.fromhex("52 02 7a 1f 00 00 00 00"),
        ),
        # 6. DisplayFrameSetting.onForegroundChanged pc 066b: skip mDefaultGameApp 60Hz cap
        (0x17B43A, bytes.fromhex("38 02 08 00"), bytes.fromhex("28 08 00 00")),
        # 7. DisplayFrameSetting.onForegroundChanged pc 079c..079f: com.android.camera -> mUserFps
        (
            0x17B69C,
            bytes.fromhex("6e 10 36 41 02 00 0a 02"),
            bytes.fromhex("52 02 7a 1f 00 00 00 00"),
        ),
        # 8. DisplayFrameSetting.onForegroundChanged pc 07ac..07af: mIsEnterVideoScene -> mUserFps
        (
            0x17B6BC,
            bytes.fromhex("6e 10 36 41 02 00 0a 02"),
            bytes.fromhex("52 02 7a 1f 00 00 00 00"),
        ),
        # 9. DisplayFrameSetting.onForegroundChanged pc 07d0: skip mIsEnterGameScene 60Hz cap
        (0x17B704, bytes.fromhex("38 02 0a 00"), bytes.fromhex("28 0a 00 00")),
        # 10. ThermalManager.getDisplayCtrlCode()I (0x120284): return 0 (HyperCeiler DisableGetDisplayCtrlCode)
        (0x120284, bytes.fromhex("52 11 a4 12"), bytes.fromhex("12 00 0f 00")),
        # 11. DisplayDfpsHandler.onForegroundChanged(ForegroundInfo)V (0x17262c): return-void
        #     (Mods-Center FPS-Limitation-Patcher v4.0: stops video/UI dynamic refresh drops)
        (0x17262C, bytes.fromhex("1a 00 d0 17"), bytes.fromhex("0e 00 00 00")),
        # 12. PowerSaveModeHandler.prepareCpuInfo()V pc 000c (0x1a18a8): NOP if-nez -> null mDefaultSocLimit
        #     (Mods-Center FPS-Limitation-Patcher v4.0: removes Battery Saver /sys/powersave/limit_buf CPU cap)
        (0x1A18A8, bytes.fromhex("39 00 07 00"), bytes.fromhex("00 00 00 00")),
        # 13. CloudUpdateHideMode.setTestFunc(Context, Intent)V (0x0dbb50): return-void (security hardening)
        (0x0DBB50, bytes.fromhex("6e 10 30 01 05 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 14. Round 14: DisplayFrameSetting.onForegroundChanged pc 07b8..07bb (0x17b6d4):
        #     mTopApps hardcoded 60 Hz clamp (com.android.incallui, Maps, DeskClock, Cleaner, etc.) -> mUserFps
        (
            0x17B6D4,
            bytes.fromhex("6e 10 36 41 02 00 0a 02"),
            bytes.fromhex("52 02 7a 1f 00 00 00 00"),
        ),
        # 15. Round 14: DisplayFrameSetting.onForegroundChanged pc 0788..078b (0x17b674):
        #     mTopApps system uid / power.systemui 60 Hz clamp -> mUserFps
        (
            0x17B674,
            bytes.fromhex("6e 10 36 41 02 00 0a 02"),
            bytes.fromhex("52 02 7a 1f 00 00 00 00"),
        ),
        # 16. Round 14: DisplayFrameSetting.onForegroundChanged pc 0577..057a (0x17b252) & pc 06c1..06c4 (0x17b4e6):
        #     whitelist/whiteFpsList mTopApps 60 Hz clamp -> mUserFps
        (
            0x17B252,
            bytes.fromhex("6e 10 36 41 02 00 0a 02"),
            bytes.fromhex("52 02 7a 1f 00 00 00 00"),
        ),
        (
            0x17B4E6,
            bytes.fromhex("6e 10 36 41 02 00 0a 02"),
            bytes.fromhex("52 02 7a 1f 00 00 00 00"),
        ),
        # 17. Round 14: DisplayFrameSetting.onForegroundChanged pc 01d8 (0x17ab14):
        #     skip mAudioRecordStatus && mAudioApps 30/60 Hz clamp during voice calls / audio recording
        (0x17AB14, bytes.fromhex("38 0a 5c 00"), bytes.fromhex("28 5c 00 00")),
        # 18. Round 14: DisplayFrameSetting.handleMessage pc 07db (0x17819e):
        #     stop MSG_MSG_SCREEN_ON from skipping mUserFps restore while isInCall() is true
        (0x17819E, bytes.fromhex("38 01 0c 00"), bytes.fromhex("28 0c 00 00")),
    ],
}

# Verified orig bytes for MiuiBatteryServiceImpl$11.onReceive pc 00de..00f9 (28 units = 56 bytes)
ORIG_ONRECEIVE_00DE = bytes.fromhex(
    "54 97 83 08 "              # 00de: iget-object v7, v9, this$0
    "71 20 8a 1a 47 00 "        # 00e0: invoke-static {v7, v4}, fputmQuickChargeDelay
    "22 04 8d 23 "              # 00e3: new-instance v4, StringBuilder
    "70 10 88 e9 04 00 "        # 00e5: invoke-direct {v4}, StringBuilder.<init>
    "1b 07 2b 7e 01 00 "        # 00e8: const-string/jumbo v7, "plugged,report..."
    "6e 20 93 e9 74 00 "        # 00eb: invoke-virtual {v4, v7}, append(String)
    "0c 04 "                    # 00ee: move-result-object v4
    "6e 20 8e e9 64 00 "        # 00ef: invoke-virtual {v4, v6}, append(int)
    "0c 04 "                    # 00f2: move-result-object v4
    "6e 10 a0 e9 04 00 "        # 00f3: invoke-virtual {v4}, toString()
    "0c 04 "                    # 00f6: move-result-object v4
    "71 20 5f 0d 42 00"         # 00f7: invoke-static {v2, v4}, Slog.d
)

# Replacement at pc 00de..00f9 (28 units = 56 bytes):
# At pc 00de: v7 == mHandler, v6 == qcType (0 if PD/PE not yet negotiated), v4/v5 dead.
# Schedule Handler.sendEmptyMessageDelayed(40, delay) at +2000ms, +4500ms, +7500ms.
REPL_ONRECEIVE_00DE = bytes.fromhex(
    "39 06 1c 00 "              # 00de: if-nez v6, +0x1c (-> 00fa, already fast-charging)
    "13 06 28 00 "              # 00e0: const/16 v6, 40
    "16 04 d0 07 "              # 00e2: const-wide/16 v4, 2000
    "6e 40 d0 08 67 54 "        # 00e4: invoke-virtual {v7, v6, v4, v5}, Handler.sendEmptyMessageDelayed(IJ)Z
    "16 04 94 11 "              # 00e7: const-wide/16 v4, 4500
    "6e 40 d0 08 67 54 "        # 00e9: invoke-virtual {v7, v6, v4, v5}, Handler.sendEmptyMessageDelayed(IJ)Z
    "16 04 4c 1d "              # 00ec: const-wide/16 v4, 7500
    "6e 40 d0 08 67 54 "        # 00ee: invoke-virtual {v7, v6, v4, v5}, Handler.sendEmptyMessageDelayed(IJ)Z
    + "00 00 " * 9              # 00f1..00f9: 9 nop padding units
)
assert len(ORIG_ONRECEIVE_00DE) == 56 and len(REPL_ONRECEIVE_00DE) == 56

# Verified orig bytes for BatteryHandler.updateMiuiPCBatteryChanged()V @ 0x1db8a8 (79 units = 158 bytes)
ORIG_CASE40_BODY = bytes.fromhex(
    "22 00 ee 00 1b 01 41 64 01 00 70 20 ea 02 10 00 "
    "1b 01 7b 64 01 00 52 42 4d 09 6e 30 13 03 10 02 "
    "1b 01 7d 64 01 00 52 42 4c 09 6e 30 13 03 10 02 "
    "1b 01 80 64 01 00 52 42 59 09 6e 30 13 03 10 02 "
    "1b 01 84 64 01 00 52 42 55 09 6e 30 13 03 10 02 "
    "54 41 69 09 71 10 5b 1a 01 00 0c 01 1b 02 74 64 "
    "01 00 6e 30 19 03 20 01 1b 01 7a 64 01 00 52 42 "
    "49 09 6e 30 13 03 10 02 15 01 00 31 6e 20 ed 02 "
    "10 00 54 41 69 09 71 10 58 1a 01 00 0c 01 62 02 "
    "c8 01 1a 03 e4 e3 6e 40 d3 02 01 32 0e 00"
)

# Replacement for BatteryHandler.updateMiuiPCBatteryChanged()V (regs=5, ins=1 -> this=v4, outs=4, tries=0, sz=79):
# Polls IMiCharge.getQuickChargeType() while plugged; if > 0, cancels pending msg 40 and sends msg 3
# (which broadcasts ACTION_QUICK_CHARGE_TYPE + POWER_MAX + ACTION_SOC_DECIMAL cleanly from system_server).
REPL_CASE40_BODY = bytes.fromhex(
    "54 40 69 09 "              # 0000: iget-object v0, v4, BatteryHandler.this$0 (fld 0x0969)
    "71 10 6b 1a 00 00 "        # 0002: invoke-static {v0}, -$$Nest$fgetmPlugType (mth 0x1a6b)
    "0a 01 "                    # 0005: move-result v1
    "3d 01 1a 00 "              # 0006: if-lez v1, +0x1a (-> 0020 return-void)
    "71 10 67 1a 00 00 "        # 0008: invoke-static {v0}, -$$Nest$fgetmMiCharge (mth 0x1a67)
    "0c 00 "                    # 000b: move-result-object v0
    "6e 10 3c f8 00 00 "        # 000c: invoke-virtual {v0}, IMiCharge.getQuickChargeType() (mth 0xf83c)
    "0c 00 "                    # 000f: move-result-object v0
    "6e 20 1a 1a 04 00 "        # 0010: invoke-virtual {v4, v0}, BatteryHandler.parseInt(String)I (mth 0x1a1a)
    "0a 00 "                    # 0013: move-result v0
    "3d 00 0c 00 "              # 0014: if-lez v0, +0x0c (-> 0020 return-void)
    "13 01 28 00 "              # 0016: const/16 v1, 40
    "6e 20 1f 1a 14 00 "        # 0018: invoke-virtual {v4, v1}, BatteryHandler.removeMessages(I)V (mth 0x1a1f)
    "12 31 "                    # 001b: const/4 v1, 3
    "6e 30 27 1a 14 00 "        # 001c: invoke-virtual {v4, v1, v0}, BatteryHandler.sendMessage(II)V (mth 0x1a27)
    "00 00 "                    # 001f: nop
    "0e 00 "                    # 0020: return-void
    + "00 00 " * 46             # 0021..004e: 46 nop padding units (total 79 units = 158 bytes)
)
assert len(ORIG_CASE40_BODY) == 158 and len(REPL_CASE40_BODY) == 158

MIUI_SERVICES_PATCHES = {
    "classes.dex": [
        # 1. MiuiRefreshRatePolicy.adjustRefreshRateRange: return null
        (0x47FA84, bytes.fromhex("55 30 1a 62"), bytes.fromhex("12 00 11 00")),
        # 2. AutomaticBrightnessControllerImpl.setProximitySensorEnabled: return-void (stop ultrasonic chirp)
        (0x2BD4F8, bytes.fromhex("1a 00 7a 37"), bytes.fromhex("0e 00 00 00")),
        # 3. MiuiBatteryServiceImpl$11.onReceive pc 00b1: NOP mQuickChargeDelay guard
        (0x1D4956, bytes.fromhex("38 06 49 00"), bytes.fromhex("00 00 00 00")),
        # 4a. MiuiBatteryServiceImpl$11.onReceive pc 00de..00f9: schedule post-plug msg 40 re-polls
        (0x1D49B0, ORIG_ONRECEIVE_00DE, REPL_ONRECEIVE_00DE),
        # 4b. BatteryHandler.updateMiuiPCBatteryChanged (case 40) @ 0x1db8a8: re-poll IMiCharge & dispatch msg 3
        (0x1DB8A8, ORIG_CASE40_BODY, REPL_CASE40_BODY),
        # 5. MiuiBatteryServiceImpl.<init> pc 00a5 (0x1dcd32): mSupportWirelessCharge = v1 (false)
        (0x1DCD32, bytes.fromhex("5c 90 d2 09"), bytes.fromhex("5c 91 d2 09")),
        # 6. DeviceGuardManagerService.bindLockRemoteService()V @ 0x50c634 (tries=0): return-void
        #    (stops infinite 5.0s retry loop binding absent com.miui.globalguard.LockDeviceRemoteService)
        (0x50C634, bytes.fromhex("54 20 61 71"), bytes.fromhex("0e 00 00 00")),
        # 7. DeviceGuardDataBlockHelper.readFromRPMB(IILandroid/content/Context;)[B @ 0x50a6ac
        #    (pc 0000..0003, strictly outside try[0]@000e): return null (stops PersistentDataBlock reflection spam)
        (0x50A6AC, bytes.fromhex("00 00 1b 00 1c 7d 01 00"), bytes.fromhex("12 00 11 00 00 00 00 00")),
        # 8. MiuiMiPerfStubImpl.getSystemBoostMode(String,String)String pc 0058 @ 0x46ed80 (tries=0):
        #    goto +0x2c (-> pc 0084 BOOSTMODE_NULL), skipping absent /sys/class/thermal/thermal_message/sconfig readFile
        (0x46ED80, bytes.fromhex("1a 00 c6 2d"), bytes.fromhex("28 2c 00 00")),
        # 9. TurboSchedManagerService.isTurboEnabled()Z @ 0x5ce5cc (tries=0): return false
        #    (stops enable_v2 from opening nonexistent /dev/metis on every launch/animation while preserving home_boost/speedui)
        (0x5CE5CC, bytes.fromhex("55 10 0d 8a"), bytes.fromhex("12 00 0f 00")),
        # 10. ProcessManagerService.enableBinderMonitor(II)V @ 0x2417c4 (tries=0): return-void
        #     (stops posting ProcessManagerService$7 NPE on null mBinderDelayWriter /proc/mi_log/binder_delay)
        (0x2417C4, bytes.fromhex("54 20 a6 16"), bytes.fromhex("0e 00 00 00")),
        # 11. MiuiBatteryIntelligence$BatteryInelligenceHandler.switchTimer(ZI)V @ 0x1d0744 (tries=0): return-void
        #     (stops 30-second ELAPSED_REALTIME_WAKEUP miui.intent.action.CYCLE_CHECK alarm storm:
        #      41 wakeups/26min + IMiCharge method 9 polls + non-protected broadcast warnings)
        (0x1D0744, bytes.fromhex("54 50 da 07"), bytes.fromhex("0e 00 00 00")),
        # 12. RealTimeModeControllerImpl.boostTopApp(IJ)V pc 006a @ 0x4a7748 (tries=0): return-void; nop; nop
        #     (silences 'E RTMode: Error: package name null or system_server' log spam on transient focus)
        (0x4A7748, bytes.fromhex("71 20 61 0d a0 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 13. MiuiBatteryStatsService$BatteryStatsHandler.sendOneTrackInfoOversea @ 0x1e5bbc
        #     (try[0] starts at pc 0x3c, strictly after pc 0000): return-void; nop
        #     (eliminates 'Start one-Track-oversea service failed' on charge/battery/temp events after removing com.miui.analytics)
        (0x1E5BBC, bytes.fromhex("22 00 ee 00"), bytes.fromhex("0e 00 00 00")),
        # 14. DarkModeOneTrackHelper.lambda$uploadToOneTrack$0 @ 0x1c00dc
        #     (try[0] starts at pc 0x22, strictly after pc 0000): return-void; nop
        #     (eliminates failed DarkMode OneTrack service launch after removing com.miui.analytics)
        (0x1C00DC, bytes.fromhex("1a 00 a4 46"), bytes.fromhex("0e 00 00 00")),
        # 15. ScoutSystemMonitor.registerThermalTempListener()V @ 0x1f963c (tries=0): return-void; nop; nop
        #     (stops thermal temp listener from calling MQSEventManagerDelegate.reportThermalTempChange -> failed MQSService on every temp tick)
        (0x1F963C, bytes.fromhex("71 00 10 30 00 00"), bytes.fromhex("0e 00 00 00 00 00")),
        # 16. MiuiBatteryStatsService$BatteryStatsHandler.parseInt(String)I pc 0007 @ 0x1de00a:
        #     if-nez v2, +0x07 -> if-nez v2, +0x1d (jump directly to pc 0024 'return v1 (-1)', skipping empty-string StringBuilder & 'argument = ' Slog.e)
        (0x1DE00A, bytes.fromhex("39 02 07 00"), bytes.fromhex("39 02 1d 00")),
        # 17. MiuiBatteryStatsService$ChargeSceneInfo.parseInt(String)I pc 0007 @ 0x1e6496:
        #     if-nez v2, +0x07 -> if-nez v2, +0x1d (jump directly to pc 0024 'return v1 (-1)', skipping empty-string StringBuilder & 'argument = ' Slog.e)
        (0x1E6496, bytes.fromhex("39 02 07 00"), bytes.fromhex("39 02 1d 00")),
        # 18. GnssBackgroundUsageOptImpl.request pc 007c @ 0x366afc:
        #     NOP Log.e('GnssBackgroundUsageOpt', 'no gnss feature....') (720/hr error log spam on 5s location ticks)
        (0x366AFC, bytes.fromhex("71 20 a1 0c 38 00"), bytes.fromhex("00 00 00 00 00 00")),
        # 19. MiAudioService.SpatialStateInit pc 00ac..00c2 @ 0x27c2e4 (outside try[0]@83..94):
        #     Replace 'Init EffectImplementer is ...' Log.d with Class.forName("MiSoundEffect")
        #     to start our native system_server DTS Sound bridge (classes3.dex) on every boot.
        (
            0x27C2E4,
            bytes.fromhex(
                "22 01 8d 23 70 10 88 e9 01 00 1a 03 93 5c 6e 20 "
                "93 e9 31 00 0c 01 6e 20 93 e9 01 00 0c 01 6e 10 "
                "a0 e9 01 00 0c 01 71 20 9f 0c 12 00 0e 00"
            ),
            bytes.fromhex(
                "1a 01 dd 97 "              # 00ac: const-string v1, 0x97dd ("MiSoundEffect")
                "71 10 67 e8 01 00 "        # 00ae: invoke-static {v1}, Class.forName(String)
                "0e 00 "                    # 00b1: return-void
                + "00 00 " * 17             # 00b2..00c2: nop padding (46 bytes exact)
            ),
        ),
        # 20. Round 16: TouchWakeUpFeatureManager.onGestureWakeupSettingsChanged(Z)V pc 002c @ 0x31532c:
        #     if-eqz v0, +0x2f (-> 005b return-void) -> if-eqz v0, +0x0a (-> 0036 InputCommonConfig.setWakeUpMode)
        #     Ensures both ITouchFeature.setTouchMode(0, 14, newState) AND native InputCommonConfig
        #     setWakeUpMode(5/4) + flushToNative() run when Double Tap to Wake is toggled on X6871.
        (0x31532C, bytes.fromhex("38 00 2f 00"), bytes.fromhex("38 00 0a 00")),
        # 21. Round 21: DisplayModeDirectorImpl.setSceneMaxRefreshRate (0x2fa9a2 & 0x2fa9ac):
        #     Retarget invalid-displayId branches from pc 004a (Slog.e "Invalid displayId") directly to
        #     pc 0068 (monitor-exit v0; return-void) - eliminates 2,279 Invalid displayId log errors.
        (0x2FA9A2, bytes.fromhex("3a 07 47 00"), bytes.fromhex("3a 07 65 00")),
        (0x2FA9AC, bytes.fromhex("28 42"), bytes.fromhex("28 60")),
    ],
}


def patch_stored_zip(src: str, dst: str, dex_patches: dict) -> None:
    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd == -1:
        raise ValueError(f"ZIP EOCD not found in {src}")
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
        if name in dex_patches:
            entries[name] = (p, comp, crc, csz, usz, lh_off)
        p += 46 + nlen + elen + clen

    for dex_name, patches in dex_patches.items():
        if dex_name not in entries:
            raise ValueError(f"{dex_name} not found in {src}")
        cd_pos, comp, old_crc, csz, usz, lh_off = entries[dex_name]
        if comp != 0 or csz != usz:
            raise ValueError(f"Expected Stored {dex_name} in {src}, got comp={comp}")
        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid local header at 0x{lh_off:x}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        dex_start = lh_off + 30 + lh_nlen + lh_elen
        dex = bytearray(buf[dex_start : dex_start + usz])
        if dex[:4] != b"dex\n":
            raise ValueError(f"{dex_name} missing DEX magic")

        for off, orig, repl in patches:
            assert len(orig) == len(repl)
            cur = bytes(dex[off : off + len(orig)])
            if cur != orig:
                raise ValueError(
                    f"Mismatch in {os.path.basename(src)}:{dex_name} at 0x{off:x}:\n"
                    f"  got:      {cur.hex(' ')}\n"
                    f"  expected: {orig.hex(' ')}"
                )
            dex[off : off + len(repl)] = repl

        dex[12:32] = hashlib.sha1(dex[32:]).digest()
        struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
        new_crc = zlib.crc32(dex) & 0xFFFFFFFF
        buf[dex_start : dex_start + usz] = dex
        struct.pack_into("<I", buf, lh_off + 14, new_crc)
        struct.pack_into("<I", buf, cd_pos + 16, new_crc)
        print(f"{os.path.basename(dst)}:{dex_name} CRC: 0x{old_crc:08x} -> 0x{new_crc:08x}")

    with open(dst, "wb") as f:
        f.write(buf)
    print(f"Wrote {dst} ({len(buf)} bytes)")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")


def compile_dts_bridge_dex() -> bytes:
    """Compile New-Fixes/src/MiSoundEffect.java into a release classes3.dex via JDK 17 + D8."""
    src_dir = Path(__file__).resolve().parent
    root_dir = src_dir.parent.parent
    java_src = src_dir / "MiSoundEffect.java"
    r8_jar = root_dir / "tools" / "bin" / "r8.jar"
    jdk_bin = Path(r"C:\Program Files\Microsoft\jdk-17.0.21.102-hotspot\bin")
    javac = jdk_bin / "javac.exe"
    java = jdk_bin / "java.exe"

    build_dir = root_dir / "work" / "_dts_bridge_build"
    if build_dir.exists():
        shutil.rmtree(build_dir)
    stub_src = build_dir / "stubs"
    stub_cls = build_dir / "stub_cls"
    app_cls = build_dir / "app_cls"
    dex_out = build_dir / "dex"
    for d in (stub_src, stub_cls, app_cls, dex_out):
        d.mkdir(parents=True, exist_ok=True)

    # Minimal compile-only Android SDK stubs (never packaged into classes3.dex)
    # CRITICAL: ActivityThread.getSystemContext() MUST return android.app.ContextImpl
    # to match Android 16 framework.jar descriptor ()Landroid/app/ContextImpl;
    stubs = {
        "android/app/ContextImpl.java": (
            "package android.app; import android.content.ContentResolver; import android.content.Context;\n"
            "public class ContextImpl extends Context {\n"
            "  @Override public ContentResolver getContentResolver() { return null; }\n"
            "}\n"
        ),
        "android/app/ActivityThread.java": (
            "package android.app;\n"
            "public final class ActivityThread {\n"
            "  public static ActivityThread currentActivityThread() { return null; }\n"
            "  public ContextImpl getSystemContext() { return null; }\n"
            "}\n"
        ),
        "android/content/Context.java": (
            "package android.content;\n"
            "public abstract class Context {\n"
            "  public abstract ContentResolver getContentResolver();\n"
            "}\n"
        ),
        "android/content/ContentResolver.java": (
            "package android.content; import android.database.ContentObserver; import android.net.Uri;\n"
            "public abstract class ContentResolver {\n"
            "  public final void registerContentObserver(Uri u, boolean n, ContentObserver o) {}\n"
            "}\n"
        ),
        "android/database/ContentObserver.java": (
            "package android.database; import android.net.Uri; import android.os.Handler;\n"
            "public abstract class ContentObserver {\n"
            "  public ContentObserver(Handler h) {}\n"
            "  public void onChange(boolean selfChange, Uri uri) {}\n"
            "}\n"
        ),
        "android/net/Uri.java": "package android.net; public abstract class Uri {}\n",
        "android/os/Looper.java": "package android.os; public final class Looper {}\n",
        "android/os/Handler.java": (
            "package android.os;\n"
            "public class Handler {\n"
            "  public Handler(Looper l) {}\n"
            "  public final boolean postDelayed(Runnable r, long d) { return true; }\n"
            "}\n"
        ),
        "android/os/HandlerThread.java": (
            "package android.os;\n"
            "public class HandlerThread extends Thread {\n"
            "  public HandlerThread(String name) {}\n"
            "  public Looper getLooper() { return null; }\n"
            "}\n"
        ),
        "android/provider/Settings.java": (
            "package android.provider; import android.content.ContentResolver; import android.net.Uri;\n"
            "public final class Settings {\n"
            "  public static final class Global {\n"
            "    public static Uri getUriFor(String name) { return null; }\n"
            "    public static int getInt(ContentResolver cr, String name, int def) { return def; }\n"
            "    public static boolean putInt(ContentResolver cr, String name, int val) { return true; }\n"
            "    public static String getString(ContentResolver cr, String name) { return null; }\n"
            "    public static boolean putString(ContentResolver cr, String name, String val) { return true; }\n"
            "  }\n"
            "}\n"
        ),
        "android/util/Log.java": (
            "package android.util;\n"
            "public final class Log {\n"
            "  public static int i(String t, String m) { return 0; }\n"
            "  public static int w(String t, String m) { return 0; }\n"
            "  public static int e(String t, String m) { return 0; }\n"
            "  public static int e(String t, String m, Throwable tr) { return 0; }\n"
            "}\n"
        ),
        "android/media/audiofx/AudioEffect.java": (
            "package android.media.audiofx; import java.util.UUID;\n"
            "public class AudioEffect {\n"
            "  public AudioEffect(UUID type, UUID uuid, int priority, int audioSession) {}\n"
            "  public int setEnabled(boolean enabled) { return 0; }\n"
            "  public boolean getEnabled() { return false; }\n"
            "  public int setParameter(byte[] param, byte[] value) { return 0; }\n"
            "  public int getParameter(byte[] param, byte[] value) { return 0; }\n"
            "  public void release() {}\n"
            "}\n"
        ),
    }
    stub_files = []
    for rel, code in stubs.items():
        p = stub_src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(code, encoding="utf-8")
        stub_files.append(str(p))

    subprocess.run([str(javac), "--release", "11", "-d", str(stub_cls)] + stub_files, check=True)
    subprocess.run(
        [str(javac), "--release", "11", "-cp", str(stub_cls), "-d", str(app_cls), str(java_src)],
        check=True,
    )
    class_files = sorted(str(p) for p in app_cls.glob("*.class"))
    subprocess.run(
        [
            str(java), "-cp", str(r8_jar), "com.android.tools.r8.D8",
            "--release", "--min-api", "34",
            "--output", str(dex_out),
        ] + class_files,
        check=True,
    )
    dex_bytes = (dex_out / "classes.dex").read_bytes()
    shutil.rmtree(build_dir, ignore_errors=True)
    assert dex_bytes[:4] == b"dex\n"
    return dex_bytes


def append_stored_dex_aligned(jar_path: str, entry_name: str, dex_bytes: bytes) -> None:
    """Rebuild JAR preserving all existing entries and appending a 4-byte-aligned Stored DEX."""
    tmp = jar_path + ".tmp"
    with zipfile.ZipFile(jar_path, "r") as zin, zipfile.ZipFile(tmp, "w") as zout:
        for info in zin.infolist():
            if info.filename == entry_name:
                continue
            data = zin.read(info.filename)
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            if info.compress_type == zipfile.ZIP_STORED and info.filename.endswith(".dex"):
                cur_pos = zout.fp.tell()
                data_pos = cur_pos + 30 + len(info.filename.encode("utf-8"))
                pad = (4 - (data_pos % 4)) % 4
                if pad:
                    zi.extra = b"\x00" * pad
            zout.writestr(zi, data, compress_type=info.compress_type)

        zi = zipfile.ZipInfo(entry_name, date_time=(2026, 1, 1, 0, 0, 0))
        zi.compress_type = zipfile.ZIP_STORED
        cur_pos = zout.fp.tell()
        data_pos = cur_pos + 30 + len(entry_name.encode("utf-8"))
        pad = (4 - (data_pos % 4)) % 4
        if pad:
            zi.extra = b"\x00" * pad
        zout.writestr(zi, dex_bytes, compress_type=zipfile.ZIP_STORED)

    os.replace(tmp, jar_path)
    buf = open(jar_path, "rb").read()
    # Verify 4-byte alignment of all .dex entries
    with zipfile.ZipFile(jar_path, "r") as zchk:
        assert zchk.testzip() is None
        for info in zchk.infolist():
            if info.filename.endswith(".dex"):
                lh = info.header_offset
                nlen, elen = struct.unpack_from("<HH", buf, lh + 26)
                doff = lh + 30 + nlen + elen
                assert info.compress_type == 0 and doff % 4 == 0, f"Unaligned {info.filename} @ 0x{doff:x}"
    print(f"Embedded {entry_name} ({len(dex_bytes)} bytes, Stored 4B-aligned) -> {jar_path} ({len(buf)} bytes)")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 5:
        print(
            f"Usage: {sys.argv[0]} <stock_PowerKeeper.apk> <out_PowerKeeper.apk> "
            f"<stock_miui-services.jar> <out_miui-services.jar>"
        )
        return 1
    patch_stored_zip(sys.argv[1], sys.argv[2], POWERKEEPER_PATCHES)
    patch_stored_zip(sys.argv[3], sys.argv[4], MIUI_SERVICES_PATCHES)
    dts_dex = compile_dts_bridge_dex()
    append_stored_dex_aligned(sys.argv[4], "classes3.dex", dts_dex)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
