# Step 10: Reverse-Engineered X6851B Dolby Atmos, PowerVR PowerHAL XMLs, +2 dB Speaker PGA, 5000 mAh Power Profile, 60/90fps C2 Encoder & ART Profiles

## 1. Dual-UUID `libmisoundfx.so` — Working Dolby Atmos + Xiaomi Sound + Native Stock DTS Sound
- Disassembly of `Lc/a;` (`DolbyAudioEffect`) inside `MiSound.apk` (`classes.dex`) showed that `MiSound.apk` never connects to `vendor.dolby.dms` (`IDms`). Instead, it instantiates `AudioEffect(EFFECT_TYPE_NULL, UUID "9d4921da-8225-4f29-aefa-39537a04bcaa")` and communicates via `EFFECT_CMD_GET_PARAM` (`paramId + 5`: `0x00000005` enable, `0x03000005 -> 4` profile count, `0x04000005 -> 0` default profile, `0x0a000005` active profile `0..3`, `0x0d000005 -> 1` supported) and `EFFECT_CMD_SET_PARAM` (`param=5`, `[0x00000000, 1, on]`, `[0x0a000000, 1, profile]`, `[0x01000000, 1, profile, 103, 10, ...geq]`).
- Extended `work/re_fixes/libmisoundfx_x6851b.c` (`vendor/lib64/soundfx/libmisoundfx.so`, 67,184 B, `DT_NEEDED=[libc.so]`) to implement **both** `5b8e36a5-144a-4c38-b1d7-0002a5d5c51b` (`MiSoundFX`) and `9d4921da-8225-4f29-aefa-39537a04bcaa` (`Dolby Atmos`), mapping Dolby profiles (`0=Dynamic, 1=Movie, 2=Music, 3=Voice`) + Dolby 10-band GEQ directly onto the real-time stereo float DSP engine while running zero-copy passthrough when Native Stock DTS Sound (`libdtsaudio.so`, `146edfc0-...`) is active.
- Registered `<effect name="dap" library="misoundfx" uuid="9d4921da-8225-4f29-aefa-39537a04bcaa"/>` in `vendor/etc/audio_effects.xml`, set `<bool name="support_dolby">true</bool>` in `Infinix-X6851B.xml`, and set `ro.vendor.audio.dolby.dax.support=true` in `vendor/build.prop`.
- **Live DSU Verification:** Both `Effect ID 27 (Dolby Atmos)` and `Effect ID 35 (MiSoundFX)` mounted alongside `DTS Audio`; `HeadsetSettingsActivity` displayed in `+670ms` with **0 crashes**.

---

## 2. X6851B PowerHAL XMLs (`powercontable.xml` & `powerscntbl.xml` for MT6855 + PowerVR BXM-8-256)
- Decoded X6851B's stock `/vendor/etc/powercontable.xml` and `/vendor/etc/powerscntbl.xml` (MTK `+0x21` base64 encoding) and inspected `/proc/gpufreqv2/gpu_working_opp_table` (37 PowerVR BXM-8-256 OPPs: `0 = 950 MHz @ 1157 mW`, `16 = 780 MHz @ 792 mW`, `20 = 720 MHz @ 674 mW`, `26 = 615 MHz @ 509 mW`, `30 = 525 MHz @ 427 mW`, `36 = 390 MHz @ 289 mW`).
- **`powercontable.xml`:** Aligned `<DefaultValue>` floors (`TA=15/1, FG=5/1, BG_max=15, SYSBG_max=20`) with `init.cgroup.rc` so boost release never wipes `top-app` uclamp back to `0`.
- **`powerscntbl.xml`:**
  - Removed the artificial `1.6 GHz / 2.0 GHz` thermal throttle caps (`PERF_RES_CPUFREQ_MAX_THERMAL_CLUSTER_0/1`) from `MTKPOWER_HINT_PACK_SWITCH`.
  - Lowered `ACT_SWITCH`, `PACK_SWITCH`, and `START_ACTIVITY_INNER` GPU min from `OPP 0 (950 MHz)` to `OPP 16 (780 MHz, -32% GPU power)`.
  - Injected PowerVR `OPP 20 (720 MHz)` + `GED margin 50` + `PREFER_IDLE_TA=1` into `LAUNCH`, `EXT_LAUNCH`, `WHITELIST_LAUNCH`, `WHITELIST_ACT_SWITCH`, `LAUNCHER_ANIMA`, and `REMOTE_ANIMA`.
  - Injected PowerVR `OPP 26 (615 MHz)` + `GED margin 50` into `UX_SCROLLING`, `UX_MOVE_SCROLLING`, and `INTERACTION`.
- **Live DSU Verification:** After activity launch boost release, `top-app` held `min >= 15.00, lat=1` and `foreground` held `min=5.00, lat=1`.

---

## 3. Additional Reverse-Engineered X6851B Hardware & Polish Fixes
1. **Speaker Analog Gain (`vendor/etc/audio_param/PlaybackVolAna_AudioParam.xml`):** Raised `speaker_pga` from `"10"` (`-2 dB`) to `"8"` (`0 dB`, `+2 dB` hardware analog gain on MTK `SPK_PATH_LO`).
2. **5000 mAh Vendor Power Profile (`vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk`):** Patched stock X6851B `res/xml/power_profile.xml` in place (`1000 -> 5000 mAh`, preserving APK Sig Block 42).
3. **MT6855 C2 Hardware Video Encoders (`vendor/etc/media_codecs_c2.xml`):** Raised `c2.mtk.avc.encoder` / `c2.mtk.hevc.encoder` (and decoder) macroblock rate `432,000 -> 979,200 blocks/sec` and bitrate `60 -> 100 Mbps` + `VBR,CBR,CQ` so `MIUIScreenRecorder` records native `1080x2436 @ 60 / 90 FPS` in hardware without clamping at 41.5 FPS.
4. **Remaining Repo Polish (`kitchen_stage_v3`):**
   - `system_ext/framework/miui-wifi-service.jar` (`AmlWifiScoreReportInjector` log-spam fix)
   - `system_ext/etc/perfinit_bdsize_zram.conf` (`Infinix-X6851B` 1:1 `4/6/8/12 GB` Memory Extension gears)
   - `product/media/wallpaper/sysui_editor_wallpaper_group/enable_video_depth` (Lockscreen Video Depth Effect)
   - `product/etc/miuibooster/miuibooster_auth.json` & `product/etc/permissions/privapp-permissions-miui-{comms,widgets}.xml`
   - All 41 `*.dm` Android 16 ART profiles (skipping `MiuiCamera.dm` because `MiuiCamera.apk` DEXes are patched) + NFC `.odex/.vdex`
   - Full `DEBLOAT_DIRS` removal (~450–580 MB live RAM saved)

---

## 4. `MiuiCamera` Mode-Switch & MT6855 HAL `operationMode` Fix
- **Root Cause:**
  - Switching from `Photo` (`CaptureModule`, `mid=163`, `operationMode=0`) to `Video` (`VideoModule`, `mid=162`) passed Xiaomi proprietary `operatingMode` values (`0x8004` EIS / `0x803c` 60fps; similarly `0x8005` / `0x8019` / `0x9005` / `0x900c` in other modes) into `SessionConfiguration(sessionType, ...)`.
  - X6851B's MT6855 Camera HAL (`vendor/lib64/[mt6855/]libmtkcam_pipelinemodel_session.so`) checks `operationMode` at `0x34758..0x34764` inside `IPipelineModelSessionFactory::createPipelineModelSession`:
    ```arm64
    0x34758: 15 01 40 b9  ldr  w21, [x8]       // w21 = operationMode
    0x3475c: bf 06 00 71  cmp  w21, #1         // SESSION_HIGH_SPEED (1)?
    0x34760: 60 17 00 54  b.eq #0x34a4c        // -> SMVR session
    0x34764: f5 23 00 35  cbnz w21, #0x34be0   // unsupported -> nullptr (-38 / ERROR_CAMERA_DEVICE)
    ```
    Any non-`0`/non-`1` `operationMode` returned `nullptr`, aborted `configureStreamsLocked`, and closed `MiuiCamera` after the 3-second error dialog.
  - Additionally, X6851B's `com.mediatek.smvrfeature.availableSmvrModes` on Rear (`cameraId=0`) supports `1920x1080@120fps` and `1280x720@240fps` (720P@240, unlike X6871's 1080P@240), and `/vendor/etc/media_profiles_V1_0.xml` supports `QUALITY_QHD` (`2560x1440@30fps`) on both Rear and Front.
- **Two-Layer Fix (`work/re_fixes/patch_micamera_x6851b.py`):**
  1. **`product/priv-app/MiuiCamera/MiuiCamera.apk` (`MiuiCamera_x6851b.apk`, SHA256 `263d763942290ec34d737ed3dad210c2078e77fee39e5057f97b633a8dafb17d`):**
     - **Hook #13 (`classes2.dex+0x24E628`, `LI9/b;->b`):** Replaced redundant Kotlin non-null check on `handler` (`1a 00 bb a7 71 20 19 ee 06 00`) with `const/4 v2, 0` + 4 NOPs (`12 02 00 00 00 00 00 00 00 00`) immediately before `new SessionConfiguration(v2, ...)`, normalizing all `MiCamera2` session types to `SESSION_REGULAR (0)`.
     - **Hooks #1–#3 (`classes.dex+0x4C3178 / 0x4C3280 / 0x4C33DA`, `Lb0/d0`):** Restored `"5"` (`720P`) default slow-motion quality and `LA/M;.b(v2, v11)` so Rear Slow Motion exposes both `720P@240fps` and `1080P@120fps` and Front exposes `720P@120fps`.
     - **Hooks #4–#12:** Preserved `2K 2560x1440` (`QUALITY_QHD=11`) on Rear & Front, `1920x1088 -> 1920x1080` 60fps normalization, MTK SMVR bypass, `beautyVersion` `2 -> 3`, and `LK7/a` non-Xiaomi fallback.
  2. **`vendor/lib64/[mt6855/]libmtkcam_pipelinemodel_session.so` (SHA256 `a9dba3bf9c369ca5923c28e83cbe6a775062243cecd65b18d8846c8f4ae47fea`, backup at `backups/x6851b_stock_vendor/libmtkcam_pipelinemodel_session.so.orig`):**
     - Patched `0x34764` (`f5 23 00 35` -> `1f 20 03 d5`, `nop`) so any non-SMVR `operationMode` falls through cleanly to standard `4Cell`/Default session creation.
- **Live DSU Verification:** Repeated transitions across `Photo (163) <-> Video 30fps (162, 0x8004) <-> Video 60fps (162, 0x803c) <-> Portrait <-> Slow motion <-> Pro` completed in ~152 ms (`configure (operationMode:0) - OK`, `1st request - OK`) with **0 errors and 0 crashes**.

---

## 5. Missing Core MIUI Apps Merge (`/mi_ext/product/` -> `/product/`)
- Because Infinix X6851B has no `mi_ext` dynamic partition in `super`/`fstab.mt6855`, `first_stage_init` never overlay-mounts `/mi_ext/product` onto `/product`, stranding MIUI's core communication and utility apps inside `/system/system/mi_ext/product/`.
- `tools/apply_x6851b_stage_v3.py` merges the core MIUI packages directly into `/data/DNA/DNA_hos3/product/` and registers every path in `config/product_fs_config` and `config/product_file_contexts`:
  - **`product/priv-app/`:** `InCallUI`, `MIUIContactsTGlobal` (MIUI Dialer & Contacts), `MiuiMmsGlobal` (MIUI Messages), `MIUIYellowPageGlobal`, `MIUIGlobalMinusScreenWidget` (App Vault), `MiuiCalendarGlobal`, `MIUIVideoPlayer`, `AppFinder`.
  - **`product/app/` (promoted from `mi_ext/product/data-app/` so they install on both clean and dirty flash):** `MIUICompassGlobal`, `MIUISoundRecorderTargetSdk30Global`, `MiuiScanner`, `MIDrop`.
  - **`product/overlay/`:** `MiuiStkResOverlay.apk`, `MiuiTelephonyResCustOverlay.apk` (`u:object_r:system_file:s0`).
  - **`product/etc/permissions/`:** `privapp-permissions-miext.xml`, `system_launcher_private_permission.xml` (+ `privapp-permissions-miui-{comms,widgets}.xml`).
  - **`product/etc/`:** `ecc_list.xml`, `vendor_miui.xml`.
  - AOSP/Google duplicates (`product/app/messaging`, 0-byte whiteout stubs) are excluded/removed.

---

## 6. Device Identity (`Infinix Note 40 Pro+ 5G`)
- Updated `ro.product*.marketname`, `ro.product*.model`, and `net.bt.name` to `Infinix Note 40 Pro+ 5G` across all partition `build.prop` files (`system`, `mi_ext`, `system_ext`, `product`, `vendor`, `odm`, `vendor_dlkm`, `odm_dlkm`) while preserving `ro.product*.device=Infinix-X6851B`, `ro.product*.name=X6851B-OP`, and `ro.soc.model=MT6855`.

---

## 7. Native Adjustable Flashlight Intensity (`cameraserver` -> AW36515 20-Step Driver)
- **Root Cause & Hardware Discovery:**
  - Stock MT6855 HIDL 2.6 `camerahalserver` does not implement Android 13+ Camera2 `turnOnTorchWithStrengthLevel`, so `cameraserver` (`fixupTorchStrengthTags`) clamps `ANDROID_FLASH_INFO_STRENGTH_MAXIMUM_LEVEL` to `1` and `HidlDeviceInfo3::turnOnTorchWithStrengthLevel` returns `-38` (`ENOSYS`).
  - Disassembly of `MiuiSystemUI.apk` (`MiuiFlashlightControllerImpl`) and `MIUISystemUIPlugin.apk` (`MiFlashlightManager` / `MiFlashlightOperationReceiver`) showed HyperOS 3's Control Center long-press OpenGL brightness slider and Focus Notification specifically require `FLASH_INFO_STRENGTH_MAXIMUM_LEVEL == 100` (`0x64`) and call `CameraManager.turnOnTorchWithStrengthLevel(cameraId, 1..100)` + `setTorchMode(cameraId, false)`.
  - On X6851B (`flashlight.ko` + `flashlights-aw36515_x6852.ko`), `/sys/class/torch/torch/torch_level` is already `0666 system:system u:object_r:sysfs_torch_file:s0` (via `/vendor/etc/init/hw/init.mt6855.rc:190-193`), and `vendor_sepolicy.cil` already grants `cameraserver_31_0` full `read`/`write`/`open` access to `sysfs_torch_file` (zero SELinux policy edits needed). Writing `101..120` drives the AW36515 LED controller across 20 continuous hardware current steps (`10 mA .. 200 mA` via `FLASH_IOC_SET_CURRENT`), and writing `0` cleanly shuts down and unsets the driver.
- **Native Binary Patch (`work/re_fixes/patch_cameraserver_torch_x6851b.py`):**
  - Target: `/data/DNA/DNA_hos3/system/system/bin/cameraserver` (`4,047,800 B`, SHA256 `665386554337e2dacc23ca73b12c6716e4efd27c1134fd7c3ba21da1e3f8a959`, backup at `backups/hos3_system/cameraserver.orig`). Zero APK modifications required.
  - **Metadata Fixup (`fixupTorchStrengthTags`):** Patched `0x13e940` (`strengthDefaultLevel=50`), `0x13e990` (`strengthMaximumLevel=100`), `0x13ebc0` (`torchStrengthMaxLevel=100`), `0x13ec10` (`torchStrengthDefaultLevel=50`).
  - **Inline `HidlDeviceInfo3::getTorchStrengthLevel` (`0x14e9c0`):** Returns `this->mTorchStrengthLevel` (`[x0, #0xb8]`, defaulting to `50` when `0`) and `OK (0)`.
  - **Executable Cave (`0x381f00..0x3820f0`, path string at `0x382180`, `.bss` flag `g_torch_active` at `0x3bcf20`; `PT_LOAD[1]` RX extended to `0x2ce200`, `PT_LOAD[3]` RW extended to `0xf40`):**
    1. **`0x14e990` (`HidlDeviceInfo3::turnOnTorchWithStrengthLevel`):** Validates `1 <= strength <= 100`; for Rear camera (`"0"`), on OFF→ON (`g_torch_active == 0`), invokes `orig_setTorchMode(this, 1)` (aborting on camera-busy error) so `camerahalserver` tracks state and fires `AVAILABLE_ON`; maps `1..100 -> 101..120` via `101 + ((strength - 1) * 19 + 49) / 99` and writes to `/sys/class/torch/torch/torch_level` via raw ARM64 syscalls (`openat`/`write`/`close`); updates `[x19, #0xb8]` and returns `OK`.
    2. **`0x14e820` (`HidlDeviceInfo3::setTorchMode`, vtable `+0x00`):** On `enabled == 0`, clears `[x0, #0xb8] = 0`, writes `"0\n"` to `torch_level` and clears `g_torch_active = 0` before jumping to displaced `sub sp, sp, #0x70; b 0x14e824`; on `enabled == 1`, sets `[x0, #0xb8] = 50`.
    3. **`0x143420` (`ProviderInfo::torchModeStatusChange`):** Safety cleanup hook — if `camerahalserver` drops Rear (`".../0"`) torch to `NOT_AVAILABLE (0)` or `AVAILABLE_OFF (1)` (e.g. camera opened while torch is on, or thermal shutoff) while `g_torch_active != 0`, immediately clears `g_torch_active = 0` and writes `"0\n"` to `torch_level` to prevent stuck LED or driver refcount leak.
- **Live HyperOS 3 DSU Verification (`work/re_fixes/test_torch_dsu_live.py`, `work/re_fixes/test_torch_e2e_dsu.py`):**
  - `dumpsys media.camera` confirmed `[100]` / `[50]` on all four flash strength tags; `MiuiFlashlightControllerImpl` initialized with `isSupportAndroidFlashlight=true, isAvailable=true`.
  - End-to-end `ACTION_OPERATE_FLASHLIGHT` sweep (`strength=5 -> 25 -> 0`) stepped AW36515 hardware cleanly in `dmesg`: `input=102` (`20 mA`, `reg 6 = 9`) → `input=106` (`60 mA`, `reg 6 = 30`) → `input=0` (`FLASH_IOC_SET_ONOFF(1): 0`, `pin(0) state(0)`, `Unset driver: 0`, `Release: 0`, `AVAILABLE_OFF`) with **0 crashes and 0 SELinux denials**.

---

## 8. Infinix Note 40 Pro+ 5G Hardware Battery & Charging Spec Alignment (`4600 mAh` / `100W` / Wireless + Reverse Wireless)
- Replaced X6871's `5000 mAh` / `45W` / no-wireless values with exact X6851B (`Infinix Note 40 Pro+ 5G`) hardware parameters via `work/re_fixes/patch_x6851b_4600mah_100w_wireless.py`:
  1. **`vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk` (`SHA256: 18291686...`):** Patched `res/xml/power_profile.xml` `battery.capacity` from stock `1000` → **`4600`** mAh (preserving APK Sig Block 42 & 4-byte `resources.arsc` alignment).
  2. **`product/etc/device_features/Infinix-X6851B.xml` (`SHA256: 47177af5...`):** Updated `battery_capacity_typ` from `4520` → **`4600`**.
  3. **`product/etc/build.prop`:** Updated `persist.sys.charge_wattage=45` → **`persist.sys.charge_wattage=100`** so HyperOS Lockscreen, Dynamic Island, and Strong Toast display **`100W MAX`** (with `MiuiSystemUI.apk` already triggering flagship animation at `>= 30W`).
  4. **`vendor/bin/hw/vendor.xiaomi.hardware.micharge-service` (`SHA256: 8a7c9e97...`):** Patched all hardcoded `45W` (`#0x2d`) → `100W` (`#0x64`) sites (`VA 0x477b4`, `0x4792c`, `0x5bb64`) and replaced TX 14 (`getChargingPowerMax`, `VA 0x4c68c..0x4c6b0`) literal `"45"` override with an inline `/sys/class/power_supply/wireless/online` check (`VA 0x1bcf4`) returning **`20`** (`20W` wireless MagCharge) when wireless is online and **`100`** (`100W MAX`) on wired fast charge (live-verified on both wired 100W and wireless chargers).
  5. **`product/priv-app/MIUISecurityCenterGlobal/MIUISecurityCenterGlobal.apk` (`SHA256: 5291e726...`) + synced `.dm` (`SHA256: f281d3d1...`):** Reverted X6871's 4 wireless-charging-disable hooks in `classes3.dex` (`0x5597E0`, `0x54A530`, `0x55AFAC`, `0x55D5E4`) so Wireless Charging & Reverse Wireless Charging settings are visible in Settings → Battery alongside the restored `MiuiSystemUI.apk` wireless UI.

---

## 9. AW8692x X-Axis LRA Native AIDL V2 Haptics HAL (`android.hardware.vibrator-service.mediatek`)
- **Root Cause:** X6851B has an Awinic **AW8692x** X-axis LRA (`i2c-11/0x5a`, calibrated `f0 ≈ 172 Hz`, `vmax = 8500 mV`, `/sys/class/leds/vibrator_single`, 11 preloaded 24 kHz RAM waveforms in `/vendor/firmware/haptic_ram.bin` spanning `5.9–38.1 ms`), but Transsion's stock HAL reported `capabilitiesFlags = 0`, `supportedPrimitives = []`, rejected `setAmplitude()`, and played `65–95 ms` flat ERM-style buzzes.
- **Native Replacement (`work/re_fixes/haptics/vibrator_x6851b.c` -> `/vendor/bin/hw/android.hardware.vibrator-service.mediatek`, `SHA256: a5ea98cb...`):**
  - Freestanding ARM64 PIE (`67,160 B`, strictly `libc.so + libdl.so`, silent boot `g_f0_hz = 172.0f`).
  - Registers VINTF-stable `android.hardware.vibrator.IVibrator/default`, **`android.hardware.vibrator.IVibrator/vibratorfeature`** (required by HyperOS 3 `VibratorManagerServiceImpl.getHal()` whenever `sys.haptic.motor=linear` on vendor API level `< 202504`), and `IVibratorManager/default`, with Xiaomi's `vendor.hardware.vibratorfeature.IVibratorExt` V1 attached to both `IVibrator` instances via `AIBinder_setExtension`.
  - Declared `<fqname>IVibrator/vibratorfeature</fqname>` in `vendor/etc/vintf/manifest/vibrator-mtk-default.xml` and mapped `android.hardware.vibrator.IVibrator/vibratorfeature u:object_r:hal_vibrator_service:s0` in `vendor/etc/selinux/vendor_service_contexts`.
  - Drives true hardware-timed one-shot AW8692x RAM snaps using **0-indexed** `seq` (`"0 <wave>"`, `"1 0"`) and `loop` (`"0 0"`, `"1 0"`) in `AW_RAM_MODE` (`activate_mode=1`) so `seq1 loop` is guaranteed cleared from `0x0f` (infinite) to `0x00` (single hardware-braked snap) on every tap, with crisp gain scaling (`0x38..0x80`). Short `on(<= 38 ms)` pulses route to resonant RAM snaps; long `on(> 38 ms)` pulses (calls/alarms) use `AW_RAM_LOOP_MODE` (`activate_mode=5`).
  - Enabled HyperOS 3 linear-motor haptics & continuous intensity slider in `product/etc/build.prop` (`sys.haptic.motor=linear`, `ro.haptic.vibrate_ex.enabled=true`, `sys.haptic.infinitelevel=true`, `sys.haptic.version=2.0`, crisp `6–18 ms` patterns).

---

## 10. Advanced Textures Smoothness (PowerVR BXM-8-256), MT6855 6+2 Topology & Idle Battery Tuning
- **Root Causes (Live DSU Profiled):**
  1. `product/etc/build.prop` carried a 4+4 SoC animator schedule (`big_prime_cores=4-7`, `bigcores=4-6`) on MT6855's 6+2 CPU (`0-5` A55 + `6-7` A78), `vendor.debug.sf.cpupolicy=0` (disabling MTK's 19 tuned SurfaceFlinger uclamp / `power_down_120` knobs), heavy dual-pass `debug.renderengine.blur_algorithm=kawase2` on PowerVR BXM-8-256 GLES, 120 Hz SF durations (`12.3 ms` SF / `11.6 ms` app) exceeding the `8.33 ms` frame budget, and aggressive `persist.sys.speedui_uclamp_min=570` slamming minor UI tasks onto the 2.2 GHz A78 big cores.
  2. `micharge-worker` (`hal_allocator_default`) logged continuous `avc: denied` audit entries reading charger/battery sysfs nodes.
- **Fixes Baked (`product/etc/build.prop` + `vendor/etc/selinux/vendor_sepolicy.cil`):**
  - `debug.renderengine.blur_algorithm=kawase`, `vendor.debug.sf.cpupolicy=1`, `persist.sys.miui_animator_sched.big_prime_cores=6-7`, `persist.sys.miui_animator_sched.bigcores=6-7`, `persist.sys.speedui_uclamp_min=380`, and tightened 120 Hz durations (`7.5 ms` SF / `8.5 ms` GL / `8.0 ms` app).
  - Added clean `hal_allocator_default` read/search rules for charger/battery sysfs types in `vendor_sepolicy.cil` (`SECILC_RC=0`).
