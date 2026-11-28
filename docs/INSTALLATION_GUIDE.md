# Installation and DNA Staging Guide

This guide covers staging the fix tree into an unpacked HyperOS 3 DNA project (`/data/DNA/DNA_X6871-HOS-3-Port`) on a rooted Infinix X6871, repacking the five modified partitions, and verifying the flashed system.

## Prerequisites

- Rooted Infinix X6871 running Stock XOS (`X6871-16.3.0.155SP22`) with ADB enabled and DNA project unpacked at `/data/DNA/DNA_X6871-HOS-3-Port`.
- Python 3.10+ and `adb` on the host machine.
- Git LFS installed when cloning this repository (the 3 patched APKs larger than 100 MB are stored via Git LFS):
  ```sh
  git lfs install
  git clone <repo-url>
  ```
- Unpatched stock APKs are excluded from this repository. For NFC, copy unmodified `/product/pangu/system/app/NQNfcNci/` from the base HyperOS 3 ROM into `<DNA_PROJECT>/system/system/app/NQNfcNci/` (all NFC frameworks, permissions, `libnfc-nci.conf`, and `vendor.x6871.nfc-compat.rc` are included in this repository).

## Automated Staging (`src/stage_to_dna.py`)

`src/stage_to_dna.py` performs the entire merge deterministically:
1. Patches all 5 partition `build.prop` files from clean base inputs.
2. Synchronizes all 10 DNA `config/*_{file_contexts,fs_config}` files (pruning removed bloat/oat/fsv_meta entries and appending new files/directories with exact UID/GID/mode/SELinux contexts).
3. Computes a remote SHA-256 delta scan and pushes a single tar archive of changed/new files into `/data/DNA/DNA_X6871-HOS-3-Port`.
4. Normalizes executable ownership (`0:2000`, `0755`) on `system/system/bin/init`, `system_ext/xbin/miuibooster`, and all 6 HAL binaries under `vendor/bin/hw/`.
5. Removes bloat packages, stale `oat/` directories, `.fsv_meta` sidecars, `.bak` files, and `odm/etc/selinux/precompiled_sepolicy*`.
6. Idempotently replaces the X6871 Enforcing SELinux CIL and `vendor_*_contexts` blocks, checks all 5 merged `*_property_contexts` and `*_service_contexts` for duplicates, and compiles the full CIL tree with `/system/bin/secilc`.
7. Verifies SHA-256 checksums for all 209 staged partition files and confirms zero leftover removed paths.

### Step 1: Pull Clean Base Props and Configs (One-Time Setup)

Run from the workspace directory containing `New-Fixes/` (or set `NEW_FIXES` env var):

```sh
mkdir -p work/dna_props work/dna_cfg

adb shell "su -c 'cat /data/DNA/DNA_X6871-HOS-3-Port/system/system/build.prop'" > work/dna_props/system_build.prop
adb shell "su -c 'cat /data/DNA/DNA_X6871-HOS-3-Port/system_ext/etc/build.prop'" > work/dna_props/system_ext_build.prop
adb shell "su -c 'cat /data/DNA/DNA_X6871-HOS-3-Port/product/etc/build.prop'" > work/dna_props/product_build.prop
adb shell "su -c 'cat /data/DNA/DNA_X6871-HOS-3-Port/vendor/build.prop'" > work/dna_props/vendor_build.prop
adb shell "su -c 'cat /data/DNA/DNA_X6871-HOS-3-Port/odm/etc/build.prop'" > work/dna_props/odm_build.prop

for p in odm product system system_ext vendor; do
  adb shell "su -c 'cat /data/DNA/DNA_X6871-HOS-3-Port/config/${p}_file_contexts'" > work/dna_cfg/${p}_file_contexts
  adb shell "su -c 'cat /data/DNA/DNA_X6871-HOS-3-Port/config/${p}_fs_config'" > work/dna_cfg/${p}_fs_config
done
```

### Step 2: Run Staging

```sh
# Optional environment overrides:
#   ADB_SERIAL=<device-serial>
#   DNA_BASE=/data/DNA/DNA_X6871-HOS-3-Port
#   NEW_FIXES=.
python src/stage_to_dna.py
```

Expected final verification lines:
- `5-file merged property_contexts duplicate check: PASS (0 duplicates)`
- `Merged X6871 service_contexts check: PASS (all unique, count=1)`
- `/system/bin/secilc` writes `/data/local/tmp/dna_final_sepolicy.bin` with exit code 0
- `SHA-256 Verified: 209/209 EXACT MATCH, 0 leftover removals.`

### Step 3: Repack Partitions in DNA

Repack all five modified partitions in DNA and flash:
1. `system` (`system.img`)
2. `system_ext` (`system_ext.img`)
3. `product` (`product.img`)
4. `vendor` (`vendor.img`)
5. `odm` (`odm.img`)

---

## Manual Merge Reference

If staging without `src/stage_to_dna.py`, apply all of the following steps in order.

### 1. Copy Partition Trees

Copy each directory into `<DNA_PROJECT>`:
- `odm/` -> `<DNA_PROJECT>/odm/`
- `product/` -> `<DNA_PROJECT>/product/`
- `system/` -> `<DNA_PROJECT>/system/system/`
- `system_ext/` -> `<DNA_PROJECT>/system_ext/`
- `vendor/` -> `<DNA_PROJECT>/vendor/` (do NOT copy `vendor/etc/selinux/x6871_*` as standalone files; append them in step 5)

Required executable permissions (`0:2000 0755`):
- `system/system/bin/init` (`u:object_r:init_exec:s0`)
- `system_ext/xbin/miuibooster` (`u:object_r:miuibooster_exec:s0`)
- `vendor/bin/hw/android.hardware.health-service.example` (`u:object_r:hal_health_default_exec:s0`)
- `vendor/bin/hw/android.hardware.lights-service.mediatek` (`u:object_r:mtk_hal_light_exec:s0`)
- `vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service` (`u:object_r:hal_allocator_default_exec:s0`)
- `vendor/bin/hw/vendor.xiaomi.hardware.fingerprintextension-service` (`u:object_r:hal_allocator_default_exec:s0`)
- `vendor/bin/hw/vendor.xiaomi.hardware.micharge-service` (`u:object_r:hal_allocator_default_exec:s0`)
- `vendor/bin/hw/vendor.xiaomi.hw.touchfeature-service` (`u:object_r:hal_allocator_default_exec:s0`)

Required stock X6871 files to preserve (do not delete):
- `/odm/bin/hw/vendor.dolby.dms.service`
- `/odm/etc/vconfig/NFC/*`, `/odm/etc/permissions/android.hardware.nfc*.xml`, `/odm/etc/vintf/manifest/nfc2-service-nxp.xml`
- `/vendor/bin/hw/android.hardware.nfc2-service.nxp_w`, `/vendor/bin/hw/vendor.transsion.nfc-service`, `/vendor/lib64/nfc_nci_nxp_snxxx_v2_w.so`
- `/vendor/lib64/soundfx/libswdapaidl.so`, `/vendor/lib64/soundfx/libdtsaudioaidl.so`
- `/vendor/lib64/libdapparamstorage.so`, `libdeccfg.so`, `libdlbdsservice.so`, `libdlbpreg.so`, `libsqlite.so`, `libstagefright_foundation.so`, `vendor.dolby.hardware.dms@2.0.so`
- `/vendor/etc/vintf/manifest.xml`

### 2. Required Removals

Delete stale precompiled caches and sidecars for every patched APK/JAR/library:
- `oat/` directories inside every patched app (`MiuiCamera`, `MIUIAod`, `MIUISecurityCenterGlobal`, `MiuiHome`, `Joyose`, `MIUISecurityAdd`, `MiSound`, `WallpaperOS3`, `MIUIGalleryGlobal`, `MIUICleanMasterGlobal-cleaner`, `MiuiMmsGlobal`, `MIUIXiaomiAccountGlobal`, `MIUIGuardProviderGlobal`, `XiaomiServiceFrameworkGlobal`, `MIUIAICR`, `MIUIScreenRecorder`, `PowerKeeper`, `FindDevice`, `MiuiSystemUI`, `Settings`, `Provision`, `ImsService`, `MtkTeleService`, `SettingsProvider`, `HTMLViewer`).
- `system_ext/framework/oat/{arm,arm64}/{miui-services,miui-framework,mediatek-services,miui-wifi-service}.*`
- Matching `.fsv_meta` sidecars for all patched APKs, JARs, overlays, `libswdapaidl.so`, `libpwirisservice.so`, and `libsurfaceflinger.so`.
- `odm/etc/selinux/precompiled_sepolicy*` (required so `init` compiles the updated CIL policy on boot).
- Old `product/data-app/MIUIScreenRecorder` (replaced by `product/app/MIUIScreenRecorder`).
- Debloated telemetry/ad/unused packages listed in `DEBLOAT_DIRS` in `src/stage_to_dna.py`.

### 3. Critical `build.prop` Settings

Full property tables are defined programmatically in `patch_all_build_props()` inside `src/stage_to_dna.py`. Key partition-owned entries:

**`system/system/build.prop`:**
- Identity: Stock `Infinix/X6871-IN/Infinix-X6871:16/BP2A.250605.031.A3/301550059:user/release-keys`, `ro.build.version.security_patch=2026-11-05`, clean `user` build (no `ro.debuggable=1` override).
- Graphics / SF: `debug.hwui.renderer=skiagl`, `debug.renderengine.blur_algorithm=kawase2`, `debug.sf.predict_hwc_composition_strategy=0`, `debug.sf.mi_asynchronous_re.enable=true`, `debug.sf.enable_adpf_cpu_hint=true`, `debug.sf.enable_transaction_tracing=false`, `debug.sf.enable_gl_backpressure=0`, `vendor.debug.sf.hwc.min.duration=2000000`, matched 60/120/144 Hz SF/App durations (`10.5/11.5 ms` SF, `9.8 ms` App at 144 Hz; `12.3/11.6 ms` at 120 Hz).
- ART: `dalvik.vm.dexopt.thermal-cutoff=4`, `dalvik.vm.boot-dex2oat-threads=8`, `dalvik.vm.dex2oat-threads=4`, `dalvik.vm.background-dex2oat-threads=4`, `dalvik.vm.usap_pool_enabled=true`, `pm.dexopt.first-boot=speed-profile`, `pm.dexopt.post-boot=verify`.

**`system_ext/etc/build.prop`:**
- `persist.sys.mi_shadow_supported=false`, `persist.sys.support_window_mishadow=false`, `persist.sys.support_view_mishadow=false`.
- `persist.traced.enable=0` and all 24 `persist.sys.stability.*` background monitor/telemetry flags set to `false`.

**`product/etc/build.prop`:**
- Remove keys: `persist.miui.home_sf_anim`, `persist.sys.background_blur_version`, `persist.sys.turbosched.enable`, `persist.sys.gesture_anim_magic_speed`, `ro.vendor.radio.5g`, `vendor.debug.sf.cpupolicy`.
- Blur / Dynamic Island: `persist.sys.computility{,V2}.*level=4`, `persist.sys.advanced_visual_release=3`, `persist.sys.background_blur_supported=true`, `persist.sys.background_blur_mode=0`, `persist.sys.add_blurnoise_supported=false`, `ro.launcher.blur.appLaunch=1`, `feature.island.debug=true`, `persist.sys.feature.island=1`, `persist.sys.feature.island.animation=true`, `persist.sys.feature.island.shader=false`. Do NOT set `persist.sys.background_blur_scale*`.
- Heap / LMKD / Affinity: `dalvik.vm.heapstartsize=16m`, `heapgrowthlimit=384m`, `heapsize=512m`, `heaptargetutilization=0.75`, `heapminfree=8m`, `heapmaxfree=32m`, `persist.sys.miuibooster.thermalbreaklimit=45000`, `ro.lmk.thrashing_limit=30`, `ro.miui.affinity.{sfui,sfuireset,sfre,gameisforground}=4-7`, `persist.sys.miui_animator_sched.{bigcores,big_prime_cores}=4-7`, `ro.surface_flinger.set_idle_timer_ms=900`, `set_touch_timer_ms=800`.
- Charging: `persist.sys.charge_wattage=45`, `persist.sys.mutilelvel.charge=3`, `persist.vendor.smartchg=1024`, `persist.vendor.smart.bypass.plus=0,20`.

**`vendor/build.prop`:**
- Graphics / SF: `ro.hwui.use_vulkan=true`, `vendor.debug.sf.renderengine.backend=skiavkthreaded`, `debug.sf.enable_hwc_vds=0`, `debug.sf.disable_backpressure=1`, `ro.surface_flinger.max_frame_buffer_acquired_buffers=6`, `ro.vendor.mi_sf.{highfps,144fps}_duration_enable=true`, `vendor.debug.sf.dynamic_duration.switch=1`, `vendor.debug.sf.cpupolicy=1`, `boost_early=1`, `boost_sr=1`.
- Audio: `ro.vendor.audio.soundfx.type=mi`, `ro.vendor.audio.sfx.harmankardon=true`, `ro.vendor.audio.sfx.independentequalizer=true`, `ro.vendor.audio.dolby.dax.support=true`, `persist.vendor.audio.misound.disable=false`, `ro.vendor.audio.voice.change.version=2`.
- FOD / Display / Touch / 5G: `ro.hardware.fp.fod=true`, `ro.vendor.localhbm.enable=false`, `persist.vendor.sys.fp.fod.location.X_Y=441,2082`, `size.width_height=198,198`, `persist.vendor.sys.fp.vendor=goodix_fod`, `ro.vendor.fps.switch.default=true`, `ro.vendor.touchfeature.type=39`, `ro.vendor.radio.5g=3`, `ro.vendor.pq.mtk_pq_interface_support=1`, `persist.vendor.duraspeed.*=0`.

### 4. SELinux Policy Append and Validation

Append the four files under `vendor/etc/selinux/x6871_*` to their corresponding files in `<DNA_PROJECT>/vendor/etc/selinux/`:
- `x6871_vendor_sepolicy_append.cil` -> `vendor_sepolicy.cil`
- `x6871_vendor_service_contexts_append` -> `vendor_service_contexts`
- `x6871_vendor_file_contexts_append` -> `vendor_file_contexts`
- `x6871_vendor_property_contexts_append` -> `vendor_property_contexts`

Validate on device with `/system/bin/secilc`:

```sh
BASE=/data/DNA/DNA_X6871-HOS-3-Port
/system/bin/secilc -m -M true -G -N -c 33 \
  "$BASE/system/system/etc/selinux/plat_sepolicy.cil" \
  "$BASE/system/system/etc/selinux/plat_sepolicy_genfs_202504.cil" \
  "$BASE/system/system/etc/selinux/mapping/202504.cil" \
  "$BASE/system_ext/etc/selinux/system_ext_sepolicy.cil" \
  "$BASE/system_ext/etc/selinux/mapping/202504.cil" \
  "$BASE/product/etc/selinux/product_sepolicy.cil" \
  "$BASE/product/etc/selinux/mapping/202504.cil" \
  "$BASE/vendor/etc/selinux/plat_pub_versioned.cil" \
  "$BASE/vendor/etc/selinux/vendor_sepolicy.cil" \
  "$BASE/odm/etc/selinux/odm_sepolicy.cil" \
  -o /data/local/tmp/sepolicy_test.bin -f /dev/null
```

---

## Post-Flash Verification Commands

```sh
# 1. SELinux enforcing mode and HALs
getenforce
ps -AZ | grep -E "displayfeature-service|micharge-service|fingerprintextension-service|touchfeature-service|vendor\.dolby\.dms|audio\.service-aidl|lights-service\.mediatek|miuibooster|nfc"
service list | grep -iE "displayfeature|micharge|fingerprintextension|touchfeature|vendor\.dolby\.dms|android\.hardware\.nfc|nxpnfc|^.*nfc:"

# 2. Audio effects (Dolby Atmos + DTS + MiSound)
dumpsys media.audio_flinger | grep -iE -A 14 "Effect ID"
am start -W -n com.miui.misound/.HeadsetSettingsActivity

# 3. FOD, DT2W, and keylayouts
cat /proc/main_gesture_state
grep -nE "key (183|190|195|198)" /system/usr/keylayout/Generic.kl /system/usr/keylayout/mtk-tpd.kl

# 4. 14-bit backlight monotonicity (expect monotonic hw_bl up to 4096 SDR)
for v in 1 64 128 200 255; do
  settings put system screen_brightness $v
  sleep 0.3
  echo "setting=$v hw_bl=$(cat /sys/class/leds/lcd-backlight/brightness)"
done

# 5. Refresh rate (60 / 120 / 144 Hz) and SurfaceFlinger pipeline
dumpsys SurfaceFlinger --displays | grep -E "Display |activeMode=|renderRate="
getprop debug.hwui.renderer
getprop vendor.debug.sf.renderengine.backend

# 6. EAS UCLAMP floors and stopped telemetry daemons
for g in top-app foreground background system-background; do
  echo "$g min=$(cat /dev/cpuctl/$g/cpu.uclamp.min) max=$(cat /dev/cpuctl/$g/cpu.uclamp.max) lat=$(cat /dev/cpuctl/$g/cpu.uclamp.latency_sensitive)"
done
getprop | grep -E "init\.svc\.(connsyslogger|mobile_log_d|emdlogger|traced|misight)"

# 7. Memory Extension and tran_zram writeback
cat /proc/swaps /sys/block/zram0/disksize /sys/block/zram0/backing_dev /sys/block/zram0/bd_stat
cat /proc/memfusion/swap_write_enable /proc/memfusion/zram_wb_switch

# 8. NFC
ls -la /dev/nq-nci /dev/pn553
service check nfc
dumpsys nfc | head -n 10

# 9. ART profile compilation status
dumpsys package com.android.systemui | grep -E "status=|reason="
dumpsys package com.miui.home | grep -E "status=|reason="
dumpsys package com.miui.screenrecorder | grep -E "status=|reason="
```
