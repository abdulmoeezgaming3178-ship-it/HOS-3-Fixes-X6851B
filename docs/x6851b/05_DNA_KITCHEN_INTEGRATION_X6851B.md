# Step 05: DNA Kitchen Project Analysis & Staging Architecture

## 1. Project Location & Identification
- **Kitchen Tool:** DNA Kitchen (on main Android 15 system)
- **Project Directory:** `/data/DNA/DNA_hos3/`
- **Partitions Unpacked:**
  - `product/`
  - `system/` (contains `system/system/` and `system/mi_ext/`)
  - `system_ext/`
  - `vendor/` (contains `vendor/odm/`)
  - `config/`: Contains `*_file_contexts`, `*_fs_config`, `*_fs_options`, and `*_info` descriptors.

---

## 2. Backups Completed
All original unmodified DNA configs and build properties have been pulled and archived locally under:
- `c:\Users\amv31\Downloads\HOS-Fixes-X6851B\backups\dna_configs\`
  - `product_file_contexts`, `product_fs_config`, `product_fs_options`, `product_info`
  - `system_file_contexts`, `system_fs_config`, `system_fs_options`, `system_info`
  - `system_ext_file_contexts`, `system_ext_fs_config`, `system_ext_fs_options`, `system_ext_info`
  - `vendor_file_contexts`, `vendor_fs_config`, `vendor_fs_options`, `vendor_info`
- `c:\Users\amv31\Downloads\HOS-Fixes-X6851B\backups\dna_props\`
  - `system_build.prop`
  - `system_ext_build.prop`
  - `product_build.prop`
  - `vendor_build.prop`
  - `odm_build.prop`
- `c:\Users\amv31\Downloads\HOS-Fixes-X6851B\backups\dna_before_patch\`
  - `product/etc/device_features/Infinix-X6851B.xml`

---

## 3. Adapted Artifacts for X6851B
1. **Device Features XML:**
   - Applied to `/data/DNA/DNA_hos3/product/etc/device_features/Infinix-X6851B.xml`.
   - Native 120Hz locked, `defaultFps=120`, `smart_fps_value=120`, `support_max_fps=144` purged.
2. **Framework Overlay (`AospFrameworkResOverlay.apk`):**
   - In-place ARSC patched at offset `0x2F30` (`config_defaultPeakRefreshRate = 120`).
   - 108-point monotonic 14-bit backlight curve preserved.
3. **MiuiSystemUI (`MiuiSystemUI.apk`):**
   - In-place DEX patched at `classes3.dex+0x3F60FE`: reverted `ChargeUtils.SUPPORT_WIRELESS_CHARGE` to `true` (`6a 00 c8 4f`) to preserve 20W Wireless MagCharge hardware.
   - Retains instant DOZE unlock, FOD pointer fix, 45W Dynamic Island pill, and tilt detector remap.
4. **Hardware Safety Filtering:**
   - Omitted Mali-G610 OPP tables (`powercontable.xml`, `powerscntbl.xml`) to protect the PowerVR BXM-8-256 GPU.
   - Omitted Pixelworks Iris5 driver (`libpwirisservice.so`).
5. **HAL Bridges:**
   - Staging `vendor.xiaomi.hardware.micharge-service` and `vendor.xiaomi.hw.touchfeature-service` into `/data/DNA/DNA_hos3/vendor/bin/hw/`.
   - Staging init.rc and VINTF manifests into `/data/DNA/DNA_hos3/vendor/etc/`.
