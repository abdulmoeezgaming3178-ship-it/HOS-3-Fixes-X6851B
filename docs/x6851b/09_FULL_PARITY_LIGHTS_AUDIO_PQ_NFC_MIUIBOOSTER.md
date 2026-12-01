# Step 09: Full X6851B Feature Parity — 14-Bit Backlight, Native Xiaomi/DTS Audio, HIDL PQ DisplayFeature, ST21NFC, `miuibooster` & HWC Affinity

## 1. 14-Bit Backlight Fix (`android.hardware.lights-service.mediatek`)
### Root Cause of Low Brightness Limit & Sawtooth Jumps
- X6851B's Novatek NT37703A panel exposes `/sys/class/leds/lcd-backlight/max_brightness = 511` (`0..255` -> kernel SDR `0..3197`, `256..511` -> kernel HBM `3200..4095`).
- HyperOS 3 sends raw 14-bit backlight values `0..16383` (`0x00000000..0x00003fff`, alpha=`0`) in `HwLightState.color`.
- Stock Android 15 `android.hardware.lights-service.mediatek` (`0x3e5c..0x3e84`) decoded `color` as 8-bit ARGB `(77*R + 150*G + 29*B) >> 8`. At 100% slider (`color = 0x00003fff`), `R=0, G=63, B=255` evaluated to **`65 / 511` (12.7% max brightness)** and sawtoothed downward every 256 steps.

### Fix (`work/re_fixes/patch_lights_x6851b.py`)
In-place ARM64 patch to stock 29,032 B `vendor/bin/hw/android.hardware.lights-service.mediatek` (`0x3b20..0x3b28` and `0x3b58..0x3bb4`):
- `(color & 0x00ffffff) == 0` -> `0` (OFF)
- `(color & 0xff000000) == 0` (HyperOS 14-bit `1..16383`) -> `clamp((color + 31) >> 5, 1..511)`
  - `1..8191` -> `1..256` (exact NT37703A SDR knee `mapped_level = 3200`)
  - `8192..16383` -> `256..511` (exact NT37703A HBM ceiling `mapped_level = 4095`)
- `(color & 0xff000000) != 0` (AOSP 8-bit ARGB fallback) -> `clamp(((R + 2*G + B) >> 2) << 1, 0..511)`
- **Live DSU Verification:** Monotonic sweep confirmed (`color=1 -> 1`, `4096 -> 128`, `8192 -> 256`, `12288 -> 384`, `16383 -> 511 / 511` — **8x peak brightness increase**).

---

## 2. Sound Effects Crash Fix — Native HIDL `libmisoundfx.so` + Native Stock DTS Sound
### Root Cause of `com.miui.misound` Crash
1. Missing X6851B audio properties (`ro.vendor.audio.soundfx.type=mi`, `ro.vendor.audio.sfx.harmankardon=true`, etc.) caused `t.h.K0()` to NPE on `currEffect.equals()`.
2. X6851B uses **Android 15 HIDL Audio `@7.0`** (64-bit `android.hardware.audio.service.mediatek`) with stock **`libdtsaudio.so`** (UUID `146edfc0-7ed2-11e4-80eb-0002a5d5c51b`) and no Dolby hardware/DMS. X6871's Android 16 AIDL `libmisoundfx.so` cannot load on Vendor SDK 31, leaving `L.e` (`MiSound` `AudioEffect`) null and crashing `L.d.F()`.

### Fix (`work/re_fixes/libmisoundfx_x6851b.c`)
- Built a freestanding ARM64 HIDL/Legacy AudioEffect library (`vendor/lib64/soundfx/libmisoundfx.so`, `DT_NEEDED=[libc.so]`, exporting `AELI` `audio_effect_library_t` v3.0, UUID `5b8e36a5-144a-4c38-b1d7-0002a5d5c51b`).
- Embeds the full real-time stereo float DSP engine (`misound_dsp.c`: 10-band GEQ, Smart/Music/Video/Voice scenario curves, psychoacoustic Virtual Bass `40-145 Hz -> 120-340 Hz`, 75 Hz Butterworth HPF, M/S width, noise-gated RMS loudness maximizer, stereo peak limiter, and 12/18 ms de-pop mute gate `g_params[61]`) with automatic `PCM_FLOAT` and `PCM_16_BIT` support.
- Registered `misoundfx` alongside stock `dtsaudio` in `vendor/etc/audio_effects.xml`.
- Added X6851B audio props in `vendor/build.prop` (`ro.vendor.audio.soundfx.type=mi`, `ro.vendor.audio.sfx.harmankardon=true`, `ro.vendor.audio.sfx.independentequalizer=true`, `ro.vendor.audio.dolby.dax.support=false`, `persist.vendor.audio.misound.disable=false`, `ro.vendor.audio.voice.change.version=2`).
- **Live DSU Verification:** `com.miui.misound/.HeadsetSettingsActivity` launches with **zero crashes**; both `MiSoundFX` (`5b8e36a5-...`) and `DTS Audio` (`146edfc0-...`, `DTS Enabled: Y`, `X6871DtsBridge: rc=0`) run natively in `AudioFlinger` Session 0.

---

## 3. DisplayFeature -> MTK HIDL PQ 2.0 Bridge (`vendor.xiaomi.hardware.displayfeature-service`)
- X6851B runs HIDL `vendor.mediatek.hardware.pq@2.0..2.15::IPictureQuality/default` (not AIDL `IPictureQuality_AIDL`).
- Built freestanding ARM64 PIE `vendor.xiaomi.hardware.displayfeature-service` (`work/re_fixes/xiaomi_displayfeature_x6851b.c`, `DT_NEEDED=[libc.so, libdl.so]`) bridging HyperOS `IDisplayFeature/default` (V1) directly to `vendor.mediatek.hardware.pq@2.0.so` (`setPQMode`, `setPQIndex`, `setGammaIndex`, `enableBlueLight`, `setBlueLightStrength`, `setRGBGain`, `setTDSHPFlag`).
- **Live DSU Verification:** `setFeature(mode=23, val=1/2)` executed live hardware `[PQ_SERVICE] PQService : setRGBGain(R:1024,G=950,B=845)` -> `configFlag: 5`.
- Enabled `ro.vendor.pq.mtk_pq_interface_support=1` in `vendor/build.prop`.

---

## 4. Platform-Specific X6851B Parity Fixes
1. **`miuibooster` Thermal Sensor (`system_ext/xbin/miuibooster`):** Patched hardcoded `/sys/class/thermal/thermal_message/board_sensor_temp` (`0x114fd`) to X6851B's real `ap_ntc` sensor `/sys/class/thermal/thermal_zone23/temp` (X6871 used `thermal_zone34`, which is PMIC VCN33 on X6851B).
2. **HWC Foreground Affinity (`vendor/etc/init/android.hardware.graphics.composer@2.3-service.rc`):** Moved `vendor.hwcomposer-2-3` from `/dev/cpuset/system-background/tasks` to `/dev/cpuset/foreground/tasks`; set `ro.miui.affinity.{sfui,sfuireset,sfre,gameisforground}=6-7` in `product/etc/build.prop` for MT6855 big cores `6-7`.
3. **Memory Extension (`vendor/etc/init/vendor.x6851b.memfusion-compat.rc`):** Added `tran_zram` writeback tuning (`zram_wb_actime_limit=120`, `swap_write_enable=3`, `zram_wb_switch=1`).
4. **ST21NFC Enablement:** Restored `NQNfcNci.apk`, `com.nxp.nfc.nq.jar`, and `com.xiaomi.nfc.jar` from `product/pangu/system/`, staged X6851B's stock `libnfc-nci.conf` + NFC permissions, and added `vendor.x6851b.nfc-compat.rc` (`symlink /dev/st21nfc /dev/nq-nci`) for X6851B's running `android.hardware.nfc@1.2-service-st` HAL.
5. **Screen Recorder Cleanup:** Removed stale `/product/data-app/MIUIScreenRecorder` so the patched `/product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk` is loaded.
6. **Fingerprint Clean State:** Restored untouched stock `vendor/lib64/libgf_hal.so` (scrapped broken-stock-FP SPMT bypass hack per user direction).
