# Technical Notes - Infinix X6871 HyperOS 3 Port

Root causes, verified binary/DEX offsets, kernel/HAL behavior, and hard invariants observed on Infinix X6871 (`MT6895`) running HyperOS 3 (`OS3.0.6.0.WMFMIXM`, Android 16 / VINTF 202504).

---

## 1. Display, 14-Bit Backlight, Refresh Rate, and PQ

### 1.1 DisplayFeature -> MTK PQ Bridge
- `vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service` (`src/xiaomi_displayfeature_service.c`) registers `vendor.xiaomi.hardware.displayfeature_aidl.IDisplayFeature/default` (v1) and forwards HyperOS `DisplayFeatureManagerService` requests directly to stock `vendor.mediatek.hardware.pq_aidl.IPictureQuality_AIDL/default`:
  - `mode=0/1/2`: Color Scheme (Original / Vivid / Saturated)
  - `mode=23`: Color temperature presets and custom RGB wheel (`setRGBGain`)
  - `mode=19`: Game Space Enhanced Visuals (`setPQMode`, `setPQIndex`, `setTDSHPFlag`)
  - `mode=26`: Advanced/Expert mode (cookies `0..8`)
  - `mode=3`: Reading/Paper mode (`enableBlueLight`, `setBlueLightStrength`)
- Requires `ro.vendor.pq.mtk_pq_interface_support=1`, `ro.vendor.pq.mtk_disp_game_pq_support=1`, `ro.vendor.pq.mtk_backlight_smooth_support=1`, and Enforcing CIL rules (`hal_allocator_default -> mtk_hal_pq_service / mtk_hal_pq`, `mtk_hal_pq -> hal_graphics_composer_server_tmpfs_202504`).

### 1.2 14-Bit Backlight and Auto-Brightness
- HyperOS 3 (`BrightnessSynchronizer.MIUI_BRIGHTNESS_ON = 16383`) passes raw 14-bit backlight values `0x00000000..0x00003FFF` (alpha byte `0x00`) in `HwLightState.color`. Stock `android.hardware.lights-service.mediatek` (`0x5518..0x5590`) parsed `color` as 8-bit ARGB `(77*R + 150*G + 29*B) >> 8`, causing sawtooth brightness jumps at every 256-step wrap and cutting SDR ceiling roughly in half.
- Patch (`src/patch_lights.py`, 30 ARM64 instructions at `0x5518..0x5590`):
  - `(color & 0x00ffffff) == 0` -> `0`
  - `(color & 0xff000000) == 0` (14-bit): `1..8191` -> `(color + 1) >> 1` (`1..4096` SDR); `8192..16383` -> `4096 + ((color - 8192) >> 3)` (`4096..5119` HBM)
  - `(color & 0xff000000) != 0` (AOSP 8-bit fallback): `((R + 2*G + B) >> 2) * 20`
  - Clamped to `max_brightness` at `[0xc018]` (`5119`).
- `product/overlay/{Aosp,Miui}FrameworkResOverlay.apk` (`src/patch_autobrightness.py`) remaps all 108 entries of `config_autoBrightnessLcdBacklightValues` from 12-bit (`0..4095`) to 14-bit (`0..16383`) and disables missing hardware proximity/assist sensors. `SettingsProvider.apk` (`src/patch_settings_provider.py`, `resources.arsc+0x29a8`) sets `def_screen_brightness_automatic_mode = false`.

### 1.3 Refresh Rate (60 / 120 / 144 Hz)
- RM69220 kernel driver (`rm69220_fhdp_dsi_vdo_dsc_csot_csot_144hz_x6871.ko`) exposes modes `144 Hz` (`id=0`), `120 Hz` (`id=1`), `60 Hz` (`id=2`), `40 Hz` (`id=3`).
- `Infinix-X6871.xml` sets `fpsList = [144, 120, 60]`, `smart_fps_value = 144`, removes `support_max_fps`; `vendor/build.prop` sets `ro.vendor.fps.switch.default=true` so `MISettings` writes `Settings.Secure.miui_refresh_rate` -> `DisplayModeDirector` -> `SurfaceFlinger` -> `mtk_panel_ext_param_set`.
- `AospFrameworkResOverlay.apk` raises `config_defaultPeakRefreshRate` from `60` to `144`.
- `PowerKeeper.apk` (`src/patch_camera_refresh_rate.py`) removes `ThermalManager.getDisplayCtrlCode`, `DisplayDfpsHandler.onForegroundChanged`, `mTopApps`, `power.systemui`, whitelist, and `mAudioRecordStatus` 60 Hz clamps; `Joyose.apk` (`src/patch_joyose.py`) stubs `FCController.c` (`service call SurfaceFlinger 31204` FPS caps).

---

## 2. Optical FOD, Double Tap to Wake (DT2W), and AOD

### 2.1 Optical FOD (Goodix GW9578)
- `vendor.xiaomi.hardware.fingerprintextension-service` (`src/xiaomi_fp_ext_service.c`) translates `IXiaomiFingerprint::extCmd(cmd, param)` to Goodix AIDL extension `IExSessionV2::sendcommand(10, 1/0)`, `/proc/fingerprint_status`, and `/proc/gesture_function` (`fp1`). `extCmd(20, 1)` spawns a 25 ms delayed backlight re-write (`cur-1 -> cur`) after `panel_doze_disable()` to clear RM69220's `input_brightness=0` / `map_index=0` black-screen bug on AOD exit at low brightness (`<= 484`).
- `vendor/lib64/hw/hwcomposer.mtk_common.so` (`0x51f7f`): replaces `OnScreenFingerprintDimLayer` with `VRI[gxzw_icon]` to trigger RM69220 Local-HBM (`panel_hbm_set_cmdq`, `FULL_HBM_SET`).
- `MiuiSystemUI.apk` (`src/patch_sysui.py`):
  - `classes.dex+0x5195d8` (`KeyguardViewMediatorInjector.needWakeUpAfterUnlockStartAnim` -> `false`): eliminates 1000 ms watchdog wake delay in `DOZE`.
  - `classes2.dex+0x3d454e` (`WindowRootView.dispatchKeyEvent`): dispatches `KEYCODE_GOTO` (`354`, Goodix `EV_KEY 195`) `ACTION_DOWN` (`repeatCount==0`) -> `notifyKeycodeGoto()`, `ACTION_UP` -> `onFpsPointerUp()`.
  - `classes3.dex+0x46622a`, `0x468228`, `0x46638c`, `0x46c9ac`, `0x46cbae`, `0x46984e`, `0x469030`, `0x4666de`: fixes post-unlock pointer drop, removes 65.7% dim overlay, keeps FOD icon visible on AOD, remaps put-up sensor `33171030 -> 22` (`tilt_detector`), adds `extCmd(20, 1)` in `stopDozing$1`, triggers `onTouchDown()` from `notifyKeycodeGoto()` while dozing, and NOPs `DozeServiceHostInjector.fireFingerprintPressed(true)` so `goodix_ts_resume` (`chip_reset` + synthetic `EV_KEY 195 UP`) does not abort optical capture mid-scan.
- `system/usr/keylayout/Generic.kl` and `mtk-tpd.kl` map `key 195 GOTO`; `system/usr/idc/mtk-tpd.idc` sets `keyboard.doNotWakeByDefault = 1` so `EV_KEY 195` routes directly to `MiuiGxzwManager` without waking the AP before capture finishes.

### 2.2 Double Tap to Wake (Screen-Off and AOD)
- Kernel inspection of `adaptive-ts.ko` and `gt9916_common.ko` showed Goodix double-tap (`0xCC`) emits `EV_KEY 198` and requires writing `"cc1"` to `/proc/gesture_function` and `/proc/main_gesture_function` BEFORE writing `"0"` to `/proc/main_gesture_flag` so `SetDozeStatus()` transitions `TRAN_ACTIVE_MODE -> TRAN_GESTURE_SUSPEND_MODE` and registers `Goodix_gsx_gesture`.
- `vendor.xiaomi.hw.touchfeature-service` (`src/xiaomi_touchfeature_service.c`) and `vendor.xiaomi.hw.touchfeature.rc` enforce that write order on boot (with `+3s/+9s/+21s` re-arm against late `goodix_ts` probe) and on `mode=14` toggles; `miui-services.jar` (`0x31532c`) keeps `InputCommonConfig.setWakeUpMode` active alongside `ITouchFeature`.
- `mtk-tpd.kl` / `Generic.kl` map `key 183/190/198/251 WAKEUP WAKE`.
- On AOD (`Display.STATE_DOZE`), Goodix remains in active touch mode. `mtk-tpd.idc` sets `touch.enableForInactiveViewport = 1` and `touch.wake = 0` so touches reach `MIUIAod` `DozeHost -> DoubleTapHelper` without single-tap wake. `MIUIAod.apk` (`src/patch_miuiaod.py`) NOPs the `needKeepScreenOnAtFirst()` gate (`0x3ca580`), raises double-tap timeout `200 -> 350 ms` (`0x3cb9c8`), and NOPs non-FOD `notifyKeycodeGoto()` (`0x3ca596`) so casual AOD taps do not trigger HBM spotlight flashes.

### 2.3 Always-On Display (RM69220 Hardware Invariant)
- `rm69220_fhdp_dsi_vdo_dsc_csot_csot_144hz_x6871.ko` is a RAMless DSI Video-Mode panel (`is_vdo=1`, `doze_suspend`/`doze_area` are NULL). Entering `Display.STATE_DOZE_SUSPEND (4)` runs `mtk_drm_crtc_suspend` and cuts the DSI video clock, blanking/corrupting the panel after ~5 s.
- `Infinix-X6871.xml` must keep `is_aod_normal_brightness=true` and `is_video_screen=true` so `MIUIAod` stays in `Display.STATE_DOZE (3)`. Full AP `mem` Deep Sleep occurs when AOD blanks (10-second / scheduled AOD).

---

## 3. Audio Stack (Dolby Atmos, DTS Sound, Xiaomi Sound)

- Stock X6871 uses Android 16 AIDL Audio HAL loading effects from `/odm/etc/vconfig/audio/audio_effects_config.xml`.
- **Dolby Atmos:** Uses stock `/odm/bin/hw/vendor.dolby.dms.service` (`vendor.dolby.dms.IDms/default`) and `libswdapaidl.so`. `dax-default.xml` is mirrored identically across `/odm/etc/vconfig/audio/dolby/dax-default.xml` and `/vendor/etc/dolby/dax-default.xml` (respecting `libswdapaidl.so` bounds, `-320` 47 Hz excursion guard for dual FS1599N Smart PAs, lifted mids/highs, clean virtual bass `115-400 Hz`). `src/patch_swdap.py` patches 5 instructions (`0x290654..0x290684`) in `libswdapaidl.so` so HyperOS `AudioFlinger`'s 23.4 Hz param `0x10` returns `SUCCESS` silently instead of spamming ~70 `ALOGE`/sec.
- **Xiaomi Sound (`libmisoundfx.so`):** Derived in place from stock `libextensioneffect.so` (`src/patch_misoundfx.py` + `src/misound_dsp.c`). Replaces `DT_SONAME` (`0x4ca0`) and UUID (`0x119a0` -> `5b8e36a5-144a-4c38-b1d7-0002a5d5c51b`), extends `.bss` at `0x64000` for persistent `g_params[64]` and `g_eq[16][16]`, embeds a freestanding ARM64 stereo float DSP at `0x5ce00` (12/18 ms de-pop mute gate `g_params[61]`, 75 Hz Butterworth HPF, 10-band EQ + scenario curves, psychoacoustic virtual bass `40-145 Hz -> 120-340 Hz`, noise-gated loudness maximizer, stereo-linked `-0.72 dBFS` peak limiter), and runs bit-exact zero-copy passthrough when Dolby/DTS/Off is active (`g_params[25]==0 || g_params[60]!=0`).
- **Native Stock DTS Sound:** `ro.vendor.audio.sfx.harmankardon=true` unlocks the 3rd effect slot in `MiSound.apk`, renamed to `"DTS Sound"` in `resources.arsc` (`src/patch_misound.py`). `src/harmankardon.java` (`MiSound.apk:classes2.dex`) renders native MIUIX controls (Sound Mode, Stereo Sound, Bass/Treble/Vocal toggles hidden in Smart mode, 5-band GEQ `-5..+5 dB`, Reset) and persists all 3 engines' state in `Settings.Global`. `src/MiSoundEffect.java` (`miui-services.jar:classes3.dex`, loaded from `MiAudioService.SpatialStateInit`) drives stock `libdtsaudioaidl.so` (`146edfc0-7ed2-11e4-80eb-0002a5d5c51b`) with exact Q12 gain conversion and pulses `libmisoundfx.so` `g_params[61]` on major engine switches.
- **Speaker Hardware Params:** `PlaybackVolAna_AudioParam.xml` uses `speaker_pga="8"` (`0 dB`, +2 dB over stock `10=-2 dB` on inverted MT6368 `SPK_PATH_LO`) and stock `PlaybackDRC_AudioParam.xml` (`Lim_Th=32767`).

---

## 4. Mi Camera (`MiuiCamera.apk`)

Patched in place by `src/patch_micamera.py` (`classes.dex`, `classes2.dex`, `classes4.dex`, APK Sig Block v3 preserved):
- `classes4.dex+0x1a599c` (`LA8/b;.i()`): routes missing `com.mi.device.Infinix-x6871` directly to non-Xiaomi Camera2 fallback `LK7/a` (`LA8/b.b = Boolean.FALSE`), removing the 3-second incompatible-device exit dialog.
- `classes2.dex+0x2f1352` (`LZ5/d;.m()`): raises fallback beauty version `2 -> 3` when `xiaomi.beauty.beautyVersion` is absent, emitting `shineType "2"` + `"7"` instead of removed `"1"` (fixes `RuntimeException: unknown beauty type: 1`).
- `classes4.dex+0x2f2364` (`Common.n6()Z -> true`): enables Rear `4K@30` and `4K@60` over MTK `hfpsMode=1`.
- `classes2.dex+0x31d346` (`LZ5/I0;.<init>`): normalizes HAL macroblock-aligned `1920x1088@60` -> `1080`.
- `classes.dex+0x4c8366`, `0x4c79c6`, `0x4f3e3c`: gates quality slot `7` (`1822`/`1852`) on `CamcorderProfile.hasProfile(camId, 11)` + `Size(2560, 1440)` and remaps quality `7 -> 11` (`QUALITY_QHD`), enabling Front `2K@30/60` on GC32E1 `mode[6]`.
- `classes4.dex+0x2f3f00`/`0x2f3f1c`, `classes2.dex+0x2efcf8`, `classes.dex+0x4c3178`/`0x4c3280`/`0x4c33da`: enables Slow Motion Rear `1080p@120/240` and Front `720p@120` directly over MTK `availableSmvrModes`.

---

## 5. Screen Recorder (`MIUIScreenRecorder.apk`)

Patched in place by `src/patch_screenrecorder.py` (`classes.dex`, APK Sig Block 42 preserved, MT6895 HEVC Level 5.0 max 90 fps):
- **Direct Input Surface (`LV/n;.u()`, `0x0ba7f0`):** Bypasses `LT/a` EGL double-composition polling loop and attaches `MediaCodec.createInputSurface()` directly to `VirtualDisplay`; sets `i-frame-interval=1`, injects `max-fps-to-encoder = (float)fps` via reflection, and sets CBR `bitrate-mode=2` strictly for `fps > 60` (prevents 85-107 Mbps MTK VBR runaway at 90 fps while keeping clean VBR at `<= 60 fps`). Default bitrate raised `"6" -> "16"` Mbps (`0x0ad98a`).
- **Zero-Drop IDR Start (`LV/n;.v()`, `0x0babfc`/`0x0bb0e0`):** Polls `2 ms` before `dequeueOutputBuffer()` while `mTrackId >= 0 && !mMuxerStarted`, keeping IDR keyframe #0 intact in `MediaCodec` until `NativeAudioRecorder` calls `MediaMuxer.start()` (`setStartTimestampUs = 0`, zero frozen-start drops). Raises `dequeueOutputBuffer` timeout `500 us -> 10000 us` (`0x0bac0a`), silences timeout log spam (`0x0bad00`), and NOPs the brittle 100 ms `video_pts - audio_pts` frame-drop loop (`0x0bae14`).
- **Synchronous Stop (`LM/g;.S(Z)V`, `0x0a6c34`):** Stops and joins video and audio threads synchronously before `MediaMuxer.stop()/release()`, eliminating `WriteSampleData() in invalid state 3`.
- **HWC Preservation (`LO0/d;.b()`, `0x0a8a7c`):** Disables Kawase blur on the floating timer pill so physical Display 0 stays in HWC `DEVICE` composition.
- **Native Android 16 SurfaceFlinger VDS Pacing & Display Cadence (`0x0b44b8`, `0x0c19a4`/`0x0c1a58`):**
  - Swaps `LM/g;.R()` with unreachable `LT/a$a;.handleMessage` (`648 B`, `try/catch` fallback to legacy 8-arg API) to construct the VirtualDisplay via `VirtualDisplayConfig.Builder.setRequestedRefreshRate((float)fps)`. Android 16 `libsurfaceflinger.so` (`DisplayDevice::adjustRefreshRate` @ `0x4a5380`, `Scheduler::isVsyncInPhase` @ `0x43b9a0`) natively skips off-phase VDS GPU compositions (`144 -> 48.0 FPS` at 48 fps; `120 -> 60 FPS` at 60 fps).
  - `LY/h;.B()` sets `StableScreenRecorderCore` overlay `LayoutParams.preferredRefreshRate = 120.0f` strictly while recording (`this.S == 2`) at `60` or `30 fps` (exact 2x/4x integer divisor) and resets to `0.0f` (`144 Hz`) on Stop or for `24/48/90 fps`.

---

## 6. SurfaceFlinger, RenderEngine, PowerHAL, EAS, and Memory Extension

### 6.1 SurfaceFlinger and RenderEngine
- `system_ext/lib64/libsurfaceflinger.so` (`src/patch_surfaceflinger.py`, `0x4f0c84`: `cset w8, ne` -> `mov w8, #1`): enforces `mValidateSeparate = true` from frame 0 because `vendor_init` is SELinux `neverallow`-blocked from setting `vendor.debug.sf.validate_separate`. Paired with `debug.sf.predict_hwc_composition_strategy=0` and `debug.sf.enable_hwc_vds=0`, this eliminates `presentOrValidateDisplay presentFence:-1` storms on MTK HWC 3.4 + Iris5.
- `vendor/lib64/libpwirisservice.so` (`src/patch_pwiris.py`): NOPs per-frame `IRIS_LOG_SERV` logcat writes in `CommitLayerStack` (`0x50880`) and `IrisHWC::CreateLayer` (`0x5dba4`).
- Renderer pairing: `debug.hwui.renderer=skiagl` (apps; avoids Vulkan pipeline-compile jank on cold starts) + `vendor.debug.sf.renderengine.backend=skiavkthreaded` + `debug.renderengine.blur_algorithm=kawase2`.
- **Blur-Scale Invariant:** `framework.jar` `ViewRootImpl.<clinit>` (`0x340b04`) and `libhwui.so` (`0x00aed5a8`) read `persist.sys.background_blur_scale*` once at `zygote64` boot (default `25` = `0.25f`), matching `libsurfaceflinger.so`'s hardcoded `0.25`. Setting `16` creates a scale mismatch that traps `DynamicIslandWindow` in a continuous `144 FPS` `will drawPassBlur again` GPU loop (`11,064x`). Leaving `background_blur_scale*` unset keeps `drawPassBlur_again = 0` and idle GPU misses at `0`.

### 6.2 CPU Affinity, PowerHAL XMLs, and `miuibooster`
- `system/etc/task_profiles.json` and `vendor/etc/init/android.hardware.graphics.composer@3.4-service.rc`: move `SFMainPolicy`, `SFRenderEnginePolicy`, and `vendor.hwcomposer` from `system-background` (`0-3` A55 little cores) to `foreground` (`0-7`), paired with `ro.miui.affinity.{sfui,sfuireset,sfre,gameisforground}=4-7` and `persist.sys.miui_animator_sched.{bigcores,big_prime_cores}=4-7`.
- `vendor/etc/powercontable.xml` & `powerscntbl.xml` (`src/patch_powerhal_xml.py`, MTK `+0x21` base64 encoding):
  - Aligns `<DefaultValue>` floors (`TA=15/1`, `FG=5/1`, `BG_max=15`, `SYSBG_max=20`) with `init.cgroup.rc` and `x6871.optimize.rc` so PowerHAL boost releases restore tuned floors instead of wiping them to `0`.
  - Adds moderate Mali-G610 floors (`OPP 20 = 538 MHz` on launch/switch; `OPP 22 = 504 MHz` + `GED margin 50` on UX scroll/shade drag), removes the `2.4 GHz` big-core UX scroll cap, and caps `MTKPOWER_HINT_LAUNCHER_ANIMA` GPU floor from `OPP 0 (950 MHz)` to `OPP 12 (721 MHz)` to avoid thermal throttling past Mali `g_ttj` (`95 C`).
- `system_ext/xbin/miuibooster` (`src/patch_miuibooster.py`, `VA 0x114fd`): replaces nonexistent `/sys/class/thermal/thermal_message/board_sensor_temp` with native MT6895 `/sys/class/thermal/thermal_zone34/temp` (`ap_ntc`), fixing 100% (`335/335`) `requestCpuHighFreq()` aborts.

### 6.3 Memory Extension (`tran_zram` Writeback)
- `system_ext/etc/perfinit_bdsize_zram.conf`: omits `"Infinix-X6871"` from the `"zram"` override table (which overwrote gear selection) and maps `auto_zram_ram_8G` (`4/6/8 GB`) and `auto_zram_ram_12G` (`4/6/8/12 GB`) 1:1 across all flash tiers (`[32]..[1024]`).
- `vendor/etc/init/vendor.x6871.memfusion-compat.rc`: tunes `tran_zram.ko` when `persist.miui.extm.enable=1` (`zram_kernel_wb_actime_limit=120`, `zram_balance_threshold=5`, `zram_balance_ratio=60`, `zram_kernel_wb_count_limit=3145728`, `zram_writeback_vmpressure=Y`, `zram_writeback_store_enabled=Y`, `zram_writeback_disable_gt4G=0`, `swap_write_enable=3`, `zram_wb_switch=1`).

---

## 7. Charging, Bypass Charging, and Power Profile

- `vendor.xiaomi.hardware.micharge-service` (`src/patch_micharge.py`):
  - Redirects absent `primary_dvchg/present` and `fast_chg_indicator` reads to `/sys/devices/platform/charger/Pump_Express`, lowers voltage threshold to `5500 mV` (`qc_type=4`), points decimal SoC (`0x1bfed`, `0xdb930`) to `/sys/devices/platform/charger/charge_decimal_level`, and fixes `clock_nanosleep` intervals (`50 ms` plug-in burst, `350 ms` transition, `850 ms` active/charging, `900 ms` idle).
  - AIDL TX 43 (`smart_chg` at `0x4c2a8`): strictly matches exact 4-byte `"1024"` (OFF) / `"1025"` (ON) and writes both `/sys/devices/platform/charger/bypass_charger` and `/sys/devices/platform/charger/tran_aichg_disable_charger`.
  - Stubs `broadcast_soc_decimal` (`0x47318`) and `broadcast_quick_charge_type` (`0x474f8`) because `system_server` `MiuiBatteryServiceImpl` (`src/patch_camera_refresh_rate.py`) handles post-plug re-polling (`+2.0/4.5/7.5 s`) and broadcasts natively under Enforcing.
- `vendor.xiaomi.hardware.micharge-service.rc`: writes `chgspeed_ctl "1:3"` on `sys.boot_completed=1` (Hyper 45W tier).
- `MiuiSystemUI.apk` & `MIUISecurityCenterGlobal.apk`: lower `45W MAX` wattage gates (`50W/67W -> 30W`), default unset `key_fast_charge_enabled` to top speed, and hide all wireless charging UI/search entries.
- `android.hardware.health-service.example` (`src/patch_health.py`) & `FrameworkResOverlay.apk` (`src/patch_power_profile.py`): report 5000 mAh design battery capacity.

---

## 8. NFC, Telephony (5G), System Apps, Telemetry, and SELinux

- **NFC:** Restored `NQNfcNci` + `com.nxp.nfc.nq.jar` + `com.xiaomi.nfc.jar` from `/product/pangu/system/` into `/system/`, staged stock `/odm/etc/vconfig/NFC/libnfc-nci.conf` at `/system/etc/libnfc-nci.conf`, and added `vendor.x6871.nfc-compat.rc` (`symlink /dev/pn553 /dev/nq-nci`) to satisfy `NfcApplication.onCreate()` (`0x00a2`).
- **5G NSA/SA + NR Only (`src/patch_teleservice.py`):** Sets `ro.vendor.radio.5g=3` in `vendor/build.prop` (`vendor_xiaomi_public_prop`), inserts `"5G only"` (`key="23"`) across all 29 `*nr*.xml` network-type lists in `MtkTeleService.apk`, and patches 5 DEX hooks preserving mode `23` and bypassing carrier hide flags.
- **Wake-Lock & Background Loop Elimination:**
  - `FindDevice.apk` (`src/patch_finddevice.py`, 17 hooks): stubs `BatchJobService`, `MTServiceImpl` 1 s retry loop, `SecurityDeviceCredentialService.isThisDeviceSupported -> false`, and all 6 background receivers while keeping the package installed for Settings/MiAccount dependencies.
  - `HTMLViewer.apk` (`src/patch_htmlviewer.py`, 4 hooks): stubs `OtaService.onStartJob` and `Ota*Receiver` (eliminated continuous 15-min `LONG PARTIAL_WAKE_LOCK`).
  - `ImsService.apk` (`src/patch_imsservice.py`): stubs `ImsLocationHandler.isGetLocationAlways -> false` (eliminated 5-second Wi-Fi/modem geo-location loop on Airtel while keeping ECC emergency location intact).
  - `MiuiSystemUI.apk` (hooks #15-#16): fixes `SurfaceControl.release()` CloseGuard leaks and silences `updateSamplingListener` log storm (`0x29adb6`, `0x29b098`, `0x29b0ea`).
  - `MiuiHome.apk` (40 hooks): unlocks parallel animations, stacked recents, small window, blur, and stubs UI-thread reflection/exception walks (`setPostNotifyEndListenerEnabled`, `setWillFinishToHome`, `RecentsContainer.setVisibility`, `setAsyncBinderVIPTaskIfNeeded`).
  - `Settings.apk` (`src/patch_settings.py`): stubs `AbstractLogpersistPreferenceController.isAvailable() -> false` (`classes4.dex+0x1c6a14`) so Developer Options never crashes when `ro.debuggable=1`, plus Dimensity 8200 Ultimate CPU label and vector branding.
  - `mediaserver_dynamicMTK.rc`: runs 64-bit `/system/bin/mediaserver64` directly instead of 32-bit `mediahelper` crash loop.
  - `x6871.optimize.rc`: stops `connsyslogger`, `mobile_log_d`, `emdlogger`, `netdiag`, `misight`, `traced`, and `traced_probes` on boot and boot-complete.
- **SELinux Enforcing:** `system/bin/init` (`src/patch_init_enforcing.py`) enforces SELinux; `odm/etc/selinux/precompiled_sepolicy*` is removed; all custom HALs, sysfs/proc nodes, properties, and services are declared in `vendor/etc/selinux/x6871_*` and validated with `/system/bin/secilc -m -M true -G -N -c 33`.
- **Preserved Invariant (`miui-framework.jar`):** Never modify `system_ext/framework/miui-framework.jar` (`classes.dex` CRC `0xfd8ff350` is pinned by `/system/framework/arm{,64}/boot-miui-framework.oat` / `boot.art`).
