# Build and Patch Reproduction Guide

All compiled binaries and patched artifacts are included in the partition folders (`odm/`, `product/`, `system/`, `system_ext/`, `vendor/`). Use the commands below when rebuilding from source or rebasing onto a different HyperOS 3 or stock X6871 release.

## Requirements

- Python 3.10+
- Zig 0.14+ (used as a freestanding AArch64 cross-compiler and `lld` linker for C HALs and DSP code)
- Stock X6871 `/system/lib64/libc.so` and `/system/lib64/libdl.so` in `./libs/` (for linking freestanding PIE HAL services)
- JDK 17+ (`javac`) and Android `d8` (for rebuilding `harmankardon.java` and `MiSoundEffect.java` DEX payloads)

---

## 1. Native ARM64 PIE HAL Services

All three C HAL services compile with Zig as PIE executables (`PT_INTERP=/system/bin/linker64`, `DT_NEEDED=[libc.so, libdl.so]`) and load `libbinder_ndk.so` / `liblog.so` dynamically via `dlopen`/`dlsym`.

### `vendor.xiaomi.hardware.displayfeature-service`

```sh
zig cc -target aarch64-linux-musl -fPIE -O2 -ffreestanding -fno-builtin \
  -fno-stack-protector -nostdlib -c src/xiaomi_displayfeature_service.c -o displayfeature.o
zig ld.lld -pie -e _start --dynamic-linker=/system/bin/linker64 \
  --hash-style=gnu --eh-frame-hdr --gc-sections -s \
  -L ./libs -lc -ldl displayfeature.o \
  -o vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service
```

### `vendor.xiaomi.hardware.fingerprintextension-service`

```sh
zig cc -target aarch64-linux-musl -fPIE -O2 -ffreestanding -fno-builtin \
  -fno-stack-protector -nostdlib -c src/xiaomi_fp_ext_service.c -o fp_ext.o
zig ld.lld -pie -e _start --dynamic-linker=/system/bin/linker64 \
  --hash-style=gnu --eh-frame-hdr --gc-sections -s \
  -L ./libs -lc -ldl fp_ext.o \
  -o vendor/bin/hw/vendor.xiaomi.hardware.fingerprintextension-service
```

### `vendor.xiaomi.hw.touchfeature-service`

```sh
zig cc -target aarch64-linux-musl -fPIE -O2 -ffreestanding -fno-builtin \
  -fno-stack-protector -nostdlib -c src/xiaomi_touchfeature_service.c -o touchfeature.o
zig ld.lld -pie -e _start --dynamic-linker=/system/bin/linker64 \
  --hash-style=gnu --eh-frame-hdr --gc-sections -s \
  -L ./libs -lc -ldl touchfeature.o \
  -o vendor/bin/hw/vendor.xiaomi.hw.touchfeature-service
```

---

## 2. Native ELF Binary Patchers

| Target Output | Command | Input Source |
|---|---|---|
| `system/bin/init` | `python src/patch_init_enforcing.py <stock_init> system/bin/init` | Base HyperOS 3 `/system/bin/init` |
| `system_ext/lib64/libsurfaceflinger.so` | `python src/patch_surfaceflinger.py <stock_libsurfaceflinger.so> system_ext/lib64/libsurfaceflinger.so` | Base HyperOS 3 `libsurfaceflinger.so` |
| `system_ext/xbin/miuibooster` | `python src/patch_miuibooster.py <stock_miuibooster> system_ext/xbin/miuibooster` | Base HyperOS 3 `miuibooster` |
| `vendor/bin/hw/android.hardware.lights-service.mediatek` | `python src/patch_lights.py <stock_lights> vendor/bin/hw/android.hardware.lights-service.mediatek [zig]` | Stock X6871 lights HAL |
| `vendor/bin/hw/android.hardware.health-service.example` | `python src/patch_health.py <stock_health> vendor/bin/hw/android.hardware.health-service.example` | Stock X6871 health HAL |
| `vendor/bin/hw/vendor.xiaomi.hardware.micharge-service` | `python src/patch_micharge.py <base_micharge> vendor/bin/hw/vendor.xiaomi.hardware.micharge-service` | Base `micharge-service` |
| `vendor/lib64/hw/hwcomposer.mtk_common.so` | `python src/patch_hwcomposer.py <stock_hwcomposer> vendor/lib64/hw/hwcomposer.mtk_common.so` | Stock X6871 `hwcomposer.mtk_common.so` |
| `vendor/lib64/libpwirisservice.so` | `python src/patch_pwiris.py <stock_libpwirisservice.so> vendor/lib64/libpwirisservice.so` | Stock X6871 `libpwirisservice.so` |
| `vendor/lib64/soundfx/libswdapaidl.so` | `python src/patch_swdap.py <stock_libswdapaidl.so> vendor/lib64/soundfx/libswdapaidl.so` | Stock X6871 `libswdapaidl.so` |
| `vendor/lib64/soundfx/libmisoundfx.so` | `python src/patch_misoundfx.py <stock_libextensioneffect.so> vendor/lib64/soundfx/libmisoundfx.so` | Stock X6871 `libextensioneffect.so` + `src/misound_dsp.c` + `src/misound_dsp.ld` |

---

## 3. APK, JAR, Overlay, Media, and XML Patchers

All APK patchers recalculate DEX SHA-1, Adler-32, and ZIP CRC-32, preserve 4-byte/4096-byte Stored alignment, and keep the original Xiaomi `APK Sig Block 42` intact.

| Target Output | Command | Notes |
|---|---|---|
| `system_ext/priv-app/MiuiSystemUI/MiuiSystemUI.apk` | `python src/patch_sysui.py <stock_apk> system_ext/priv-app/MiuiSystemUI/MiuiSystemUI.apk` | Sync `MiuiSystemUI.dm` via `sync_dm_crcs.py` after patching. |
| `product/priv-app/MiuiHome/MiuiHome.apk` | `python src/patch_miuihome.py <stock_apk> product/priv-app/MiuiHome/MiuiHome.apk` | Sync `MiuiHome.dm` via `sync_dm_crcs.py` after patching. |
| `product/priv-app/MiuiCamera/MiuiCamera.apk` | `python src/patch_micamera.py <stock_apk> product/priv-app/MiuiCamera/MiuiCamera.apk` | Sync `MiuiCamera.dm` via `sync_dm_crcs.py`. |
| `product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk` | `python src/patch_screenrecorder.py <stock_apk> product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk` | Sync `MIUIScreenRecorder.dm` via `sync_dm_crcs.py`. |
| `product/app/MiSound/MiSound.apk` | `python src/patch_misound.py <stock_apk> product/app/MiSound/MiSound.apk` | Compiles `src/harmankardon.java` into `classes2.dex` and hooks `classes.dex` + `resources.arsc`. |
| `product/priv-app/MIUIAod/MIUIAod.apk` | `python src/patch_miuiaod.py <stock_apk> product/priv-app/MIUIAod/MIUIAod.apk` | Sync `MIUIAod.dm` via `sync_dm_crcs.py`. |
| `product/priv-app/MIUISecurityCenterGlobal/MIUISecurityCenterGlobal.apk` | `python src/patch_securitycenter.py <stock_apk> product/priv-app/MIUISecurityCenterGlobal/MIUISecurityCenterGlobal.apk` | Sync `MIUISecurityCenterGlobal.dm` via `sync_dm_crcs.py`. |
| `product/app/MIUISecurityAdd/MIUISecurityAdd.apk` | `python src/patch_securityadd.py <stock_apk> product/app/MIUISecurityAdd/MIUISecurityAdd.apk` | Sync `MIUISecurityAdd.dm` via `sync_dm_crcs.py`. |
| `product/app/Joyose/Joyose.apk` | `python src/patch_joyose.py <stock_apk> product/app/Joyose/Joyose.apk` | Sync `Joyose.dm` via `sync_dm_crcs.py`. |
| `system_ext/priv-app/Settings/Settings.apk` | `python src/patch_settings.py <stock_apk> system_ext/priv-app/Settings/Settings.apk` | Sync `Settings.dm` via `sync_dm_crcs.py`. |
| `system_ext/priv-app/Provision/Provision.apk` | `python src/patch_provision.py <stock_apk> system_ext/priv-app/Provision/Provision.apk` | VectorDrawable branding; `classes*.dex` unchanged. |
| `system_ext/priv-app/FindDevice/FindDevice.apk` | `python src/patch_finddevice.py <stock_apk> system_ext/priv-app/FindDevice/FindDevice.apk` | Removes wake-locks, spin loops, and background receivers. |
| `system_ext/priv-app/ImsService/ImsService.apk` | `python src/patch_imsservice.py <stock_apk> system_ext/priv-app/ImsService/ImsService.apk` | Disables carrier `isGetLocationAlways` Wi-Fi scan loop. |
| `system/priv-app/HTMLViewer/HTMLViewer.apk` | `python src/patch_htmlviewer.py <stock_apk> system/priv-app/HTMLViewer/HTMLViewer.apk` | Stubs `OtaService` wake-lock job and receivers. |
| `system/priv-app/MtkTeleService/MtkTeleService.apk` | `python src/patch_teleservice.py <stock_apk> system/priv-app/MtkTeleService/MtkTeleService.apk` | Adds 5G Only (`23`) across 29 `*nr*.xml` files + 5 DEX hooks. |
| `system/priv-app/SettingsProvider/SettingsProvider.apk` | `python src/patch_settings_provider.py <stock_apk> system/priv-app/SettingsProvider/SettingsProvider.apk` | Sets `def_screen_brightness_automatic_mode=false`. |
| `system_ext/app/PowerKeeper/PowerKeeper.apk` + `system_ext/framework/miui-services.jar` | `python src/patch_camera_refresh_rate.py <stock_miui_services> system_ext/framework/miui-services.jar <stock_powerkeeper> system_ext/app/PowerKeeper/PowerKeeper.apk` | Applies all `miui-services.jar` and `PowerKeeper.apk` hooks. |
| `system_ext/framework/miui-services.jar` (DTS `classes3.dex`) | `python src/patch_miui_services_dts.py system_ext/framework/miui-services.jar` | Compiles and embeds `src/MiSoundEffect.java` as `classes3.dex`. |
| `system_ext/framework/mediatek-services.jar` | `python src/patch_mtk_services.py <stock_jar> system_ext/framework/mediatek-services.jar` | Stubs `MBrainLocalService.{onStart,onBootPhase}`. |
| `system_ext/framework/miui-wifi-service.jar` | `python src/patch_miui_wifi.py <stock_jar> system_ext/framework/miui-wifi-service.jar` | Silences 3-second `AmlWifiScoreReportInjector` error spam. |
| `product/overlay/{Aosp,Miui}FrameworkResOverlay.apk` | `python src/patch_autobrightness.py ...` | 14-bit auto-brightness curve, 144 Hz peak refresh, Pinner path fix. |
| `product/overlay/DevicesOverlay.apk` | `python src/patch_devices_overlay.py <stock_apk> product/overlay/DevicesOverlay.apk` | Dynamic Island cutout center and status bar/QS dimen calibration. |
| `vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk` | `python src/patch_power_profile.py <stock_apk> vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk` | 5000 mAh battery capacity in `power_profile.xml`. |
| `product/media/bootanimation.zip` | `python src/patch_bootanimation.py <stock_zip> product/media/bootanimation.zip` | Replaces center logo across `part0/1.png..5.png` (ZIP Stored). |
| `vendor/etc/{powercontable,powerscntbl}.xml` | `python src/patch_powerhal_xml.py <stock_con> vendor/etc/powercontable.xml <stock_scn> vendor/etc/powerscntbl.xml` | Decodes MTK `+0x21` base64 XMLs, updates EAS defaults and GPU OPP floors, re-encodes. |

Note: Do NOT modify `system_ext/framework/miui-framework.jar`. It is paired with `/system/framework/arm{,64}/boot-miui-framework.oat` in the boot image; modifying it invalidates `boot.art` across all processes. `src/patch_miui_framework.py` is retained for reference only; `system_ext/framework/miui-framework.jar` in this tree is the unmodified stock JAR.

---

## 4. Android 16 ART `.dm` Profiles

Whenever an APK's `classes*.dex` is modified in place (without adding/removing class/type/method IDs), synchronize its paired `.dm` profile so Android 16 ART keeps `[status=speed-profile]` on first boot:

```sh
python src/sync_dm_crcs.py product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk \
  product/app/MIUIScreenRecorder/MIUIScreenRecorder.dm
```

To regenerate profiles from scratch across all 42 system packages:

```sh
python src/build_art_profiles.py
```

Verify any patched APK and `.dm` directly on device:

```sh
/apex/com.android.art/bin/dex2oat64 \
  --dex-file=<apk> --oat-file=/data/local/tmp/test.odex \
  --instruction-set=arm64 --compiler-filter=verify \
  --abort-on-hard-verifier-error

unzip -o -q <dm> primary.prof -d /data/local/tmp/
/apex/com.android.art/bin/profman \
  --profile-file=/data/local/tmp/primary.prof --apk=<apk> \
  --dump-classes-and-methods >/dev/null
```
