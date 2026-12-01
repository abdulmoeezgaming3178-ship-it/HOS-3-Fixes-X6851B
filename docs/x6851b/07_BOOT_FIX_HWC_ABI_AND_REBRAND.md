# Step 07: Boot-Blocker Root Cause (HWC ABI Mismatch), Android 15 Vendor Fixes & Full Rebrand

## 1. Root Cause of Pre-BootAnimation Stall
When booting the repacked DSU, `android.hardware.graphics.composer@2.3-service` crash-looped and repeatedly restarted `surfaceflinger` before `bootanim` could launch.

Inspecting ELF `NEEDED` entries on `/data/DNA/DNA_hos3/vendor/lib64/hw/hwcomposer.mtk_common.so` revealed the exact cause:
- **Staged X6871 binary (2,149,568 B):** Compiled for MT6895 Android 16 AIDL HWC 3.4, requiring `android.hardware.graphics.composer3-V4-ndk.so`, `android.hardware.graphics.common-V6-ndk.so`, `android.hardware.graphics.allocator-V2-ndk.so`, and `libsilkybrightnesscore.so` — none of which exist on X6851B's Android 15 (Vendor SDK 31, HIDL HWC `@2.3`) vendor partition.
- **Additional Android 16 vendor mismatches caught in the same audit:**
  1. `vendor/lib64/soundfx/libmisoundfx.so` linked against nonexistent Android 16 `android.hardware.audio.effect-V3-ndk.so` and `android.media.audio.common.types-V4-ndk.so`.
  2. `vendor/bin/hw/android.hardware.health-service.example` targeted AIDL health; X6851B runs HIDL `android.hardware.health@2.1-service` and already reports `charge_full_design = 4520000` in standard 1 uAh units (no 10x scaling bug).
  3. `system_ext/lib64/libsurfaceflinger.so` carried X6871's 2-instruction MT6895 HWC 3.4 + Pixelworks Iris5 workaround.
  4. `vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk` was overwritten with X6871's 12,781 B overlay instead of X6851B's 16,877 B stock vendor overlay.
  5. `system_ext/etc/init/mediaserver_dynamicMTK.rc` replaced 64+32-bit `mediahelper` with 64-bit-only `mediaserver64` (X6851B runs `zygote64_32`).
  6. Git checkout on Windows left CRLF (`\r\n`) line endings in staged `.rc`, `.xml`, `.kl`, `.idc`, and `.json` files.

---

## 2. Fixes Applied to `/data/DNA/DNA_hos3/`
All original files were backed up to `backups/dna_before_patch/` and `backups/dna_props/` before modification (via `work/apply_x6851b_fixes_v2.py`).

### 2.1 Display & Graphics (HWC + SurfaceFlinger)
- **`vendor/lib64/hw/hwcomposer.mtk_common.so`:** Restored X6851B's stock 1,217,824 B MT6855 HIDL HWC 2.3 binary and surgically patched **only** the null-terminated FOD Local-HBM match string at offset `0x4c2b5`:
  - `OnScreenFingerprintDimLayer\0` -> `VRI[gxzw_icon]\0` (zero-padded to exact length, SHA256 `6235dc6d11d85b58...`).
  - Verified with `readelf -d`: 100% native MT6855 HIDL dependencies only.
- **`system_ext/lib64/libsurfaceflinger.so`:** Restored untouched stock backup (11,377,160 B).

### 2.2 Vendor Cleanup & Stock Restores
- Removed `vendor/lib64/soundfx/libmisoundfx.so` and `vendor/bin/hw/android.hardware.health-service.example`, and stripped their entries from `config/vendor_fs_config` and `config/vendor_file_contexts`.
- Restored X6851B stock `vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk` (16,877 B).
- Restored X6851B stock `system_ext/etc/init/mediaserver_dynamicMTK.rc` (458 B).
- Verified `vendor.xiaomi.hardware.micharge-service` and `vendor.xiaomi.hw.touchfeature-service` link only against `libc.so` and `libdl.so` (both started cleanly in DSU).

### 2.3 MT6855 Topology & Line-Ending Hygiene
- **`system_ext/etc/init/x6851b.optimize.rc`:** Rewritten for MT6855 real cpufreq topology (`policy0` = cores 0-5 @ 2.0 GHz, `policy6` = cores 6-7 @ 2.2 GHz, `bigcores 6-7`, `big_prime_cores 6-7`; removed nonexistent `policy4`/`policy7` writes).
- Scrubbed `\r` (CRLF -> Unix LF) across all 15 staged `.rc`, `.xml`, `.kl`, `.idc`, `.json`, and `build.prop` files.

### 2.4 Rebrand & Device Identity (Backed Up First)
- **Backed up:** `product/media/bootanimation.zip`, `system_ext/priv-app/Settings/Settings.apk`, `system_ext/priv-app/Provision/Provision.apk`, `system_ext/etc/build.prop`.
- **Staged "Newbies HyperOS" Rebrand + Fixes:**
  - `product/media/bootanimation.zip` (187,716 B, ZIP_STORED)
  - `system_ext/priv-app/Settings/Settings.apk` (196,514,749 B — live About Phone logo + `CpuParameters` reader + DSU Developer Options `AbstractLogpersistPreferenceController` crash fix)
  - `system_ext/priv-app/Provision/Provision.apk` (20,338,658 B — Setup Wizard logo)
- **Device Identity:**
  - Added `<string name="CpuParameters">MediaTek Dimensity 7020</string>` to `product/etc/device_features/Infinix-X6851B.xml`.
  - Updated `system_ext/etc/build.prop` from `Xiaomi/missi` to `Infinix` / `Infinix-X6851B` / `Infinix X6851B` / `X6851B-OP` / `Infinix NOTE 40 Pro`.

---

## 3. Repack & Live Boot Verification (PASS)
All 4 partitions (`product`, `system`, `system_ext`, `vendor`) were repacked in DNA and booted cleanly in DSU (`ro.gsid.image_running = 1`, `sys.boot_completed = 1`).

Verified live via `work/verify_live_hos3.py`:
- **Boot & Identity:** `OS3.0.6.0.WMFMIXM` (Android 16 / SDK 36), `Infinix X6851B` / `Infinix-X6851B` / `Infinix NOTE 40 Pro` across `system`, `product`, and `system_ext`.
- **Display & 120Hz:** `activeMode=0 (1080x2436 @ 120.00 Hz)`, `defaultPeakRefreshRate=120`, `mWorkDuration=11.60`, `mReadyDuration=12.30`, 108-point autobrightness curve active.
- **HALs & Services:** `android.hardware.graphics.composer@2.3-service`, `surfaceflinger`, `android.hardware.health@2.1-service`, `android.hardware.audio.service.mediatek`, `audioserver`, `mediaserver`, `android.hardware.biometrics.fingerprint@2.1-service-mediatek`, `vendor.xiaomi.hardware.micharge-service` (ServiceManager slot 345), and `vendor.xiaomi.hw.touchfeature-service` (slot 346) all running cleanly.
- **Charging & Loggers:** `/sys/devices/platform/charger/chgspeed_ctl = 0:3`, `charge_full_design = 4520000`, all 7 native telemetry loggers stopped.
- **Crash Log:** Zero fatal crashes or HWC/SystemUI errors in `logcat -b crash`.

### Minor X6851B Polish Candidates to Check Live
1. `mtk-tpd.idc` (`ConfigurationFile` showed empty in `dumpsys input` while `mtk-tpd.kl` loaded) and `/proc/gesture_function` (no `/proc/main_gesture_*` on X6851B) — test DT2W + AOD + FOD.
2. Check if FOD needs `vendor.xiaomi.hardware.fingerprintextension-service` (HIDL/AIDL bridge) during live fingerprint enroll/unlock.
3. Dynamic Island / cutout geometry (`117px` X6871 spec vs `108px` X6851B stock cutout) — check visual alignment around the punch hole.

