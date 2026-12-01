# Step 06: Final ROM Kitchen Staging & Repack Verification

## 1. Summary of Applied Fixes in `/data/DNA/DNA_hos3/`

### 1.1 Display & Refresh Rate (120Hz Native)
- **File:** `product/etc/device_features/Infinix-X6851B.xml`
  - Replaced stock invalid 144Hz profile with calibrated 120Hz native profile:
    `defaultFps = 120`, `smart_fps_value = 120`, `is_aod_normal_brightness = true`, `is_video_screen = true`.
- **File:** `product/overlay/AospFrameworkResOverlay.apk`
  - In-place ARSC patched at offset `0x2F30` (`config_defaultPeakRefreshRate = 120`).
  - 108-point calibrated 14-bit backlight table embedded with valid CRC32.
- **Build Properties:**
  - `system/system/build.prop`, `product/etc/build.prop`, `vendor/build.prop`:
    `ro.vendor.fps.switch.default = true`
    120Hz SurfaceFlinger pipelined durations applied (`debug.sf.high_fps.*`).

### 1.2 Power, Charging & Hardware Safety
- **File:** `system_ext/priv-app/MiuiSystemUI/MiuiSystemUI.apk`
  - Reverted `ChargeUtils.SUPPORT_WIRELESS_CHARGE` to `true` at `classes3.dex+0x3F60FE` so Infinix 20W Wireless MagCharge is fully functional.
  - Kept instant DOZE unlock, FOD pointer fix, 45W Dynamic Island pill, and tilt detector remap.
- **Hardware Protection Invariant:**
  - Omitted `vendor/etc/powercontable.xml` and `powerscntbl.xml` (Mali-G610 tables) to prevent GPU driver panics on the PowerVR BXM-8-256 GPU.
  - Omitted `vendor/lib64/libpwirisservice.so` (Iris5 chip not present on X6851B).
- **HAL Bridges Staged:**
  - `vendor/bin/hw/vendor.xiaomi.hardware.micharge-service` + rc + vintf
  - `vendor/bin/hw/vendor.xiaomi.hw.touchfeature-service` + rc + vintf
  - `vendor/bin/hw/android.hardware.health-service.example`

### 1.3 Telephony, Audio & Optical FOD
- **File:** `system/system/priv-app/MtkTeleService/MtkTeleService.apk`: 5G NR only (mode 23).
- **File:** `vendor/build.prop`: `ro.vendor.radio.5g = 3`.
- **Files:** `system/system/usr/keylayout/{Generic,mtk-tpd}.kl` and `system/system/usr/idc/mtk-tpd.idc`:
  - `key 195 GOTO` mapped for Goodix optical FOD.
  - `keyboard.doNotWakeByDefault = 1` and `touch.enableForInactiveViewport = 1` configured.
- **Files:** `vendor/lib64/soundfx/libmisoundfx.so` and `vendor/lib64/hw/hwcomposer.mtk_common.so` staged.

### 1.4 Cache & Staging Hygiene
- Purged all stale `oat/` directories and `.fsv_meta` files across all modified APKs.
- Synchronized all 6 partition descriptors in `config/`:
  - `vendor_fs_config` & `vendor_file_contexts`
  - `system_ext_fs_config` & `system_ext_file_contexts`
  - `system_fs_config` & `system_file_contexts`

---

## 2. Repack Action
In the DNA app (`com.dna.tools`) on the phone:
1. Select project: `DNA_hos3`.
2. Tap **Repack** (or Build Partitions) for:
   - `product`
   - `system`
   - `system_ext`
   - `vendor`
3. Flash the repacked output images via DSU or fastboot.
