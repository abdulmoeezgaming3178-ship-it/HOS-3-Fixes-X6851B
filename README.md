# HOS-3-Fixes-X6851B (`X6851B` Branch)

Device-specific fixes, native ARM64 HAL bridges, binary/DEX/ELF patches, SELinux policy rules, ART profiles, and DNA staging tools for porting **HyperOS 3** onto **Infinix Note 40 Pro+ 5G** (`Infinix-X6851B` / `X6851B-OP`).

## Target Hardware and Base ROM

| Component | Specification |
|---|---|
| Device | Infinix Note 40 Pro+ 5G (`Infinix-X6851B`, `X6851B-OP`) |
| SoC / GPU | MediaTek Dimensity 7020 (`MT6855`), Imagination PowerVR BXM-8-256 |
| Display | 1080x2436 AMOLED @ 480 dpi, 60/120 Hz, 14-bit backlight bridge (`android.hardware.lights-service.mediatek`) |
| Touch / FOD | Goodix touchscreen (`mtk-tpd`) + Goodix optical under-display FOD (HIDL 2.1 `android.hardware.biometrics.fingerprint@2.1` + custom `vendor.xiaomi.hardware.fingerprintextension-service`) |
| Camera / Flash | MT6855 Camera HAL (`device@3.6`, `libmtkcam_pipelinemodel_session.so`) + AW36515 LED flash driver (`flashlights-aw36515_x6852.ko`, 20-step `10..200 mA` via `/sys/class/torch/torch/torch_level`) |
| Audio | Dual-UUID `libmisoundfx.so` (`Dolby Atmos` + `Xiaomi Sound` + stock `DTS Audio`), `+2 dB` speaker PGA gain (`PlaybackVolAna_AudioParam.xml`) |
| Haptics | Awinic **AW8692x** X-axis LRA (`i2c-11/0x5a`, `f0 ≈ 172 Hz`, `haptic_ram.bin` 11 RAM waveforms) driven by custom AIDL V2 `android.hardware.vibrator-service.mediatek` + attached `IVibratorExt` |
| Charging | 100W wired All-Round FastCharge 2.0 + 20W wireless MagCharge + reverse wireless charging (`persist.sys.charge_wattage=100`, `micharge-service` 100W fallback, wireless UI restored in `MiuiSystemUI.apk` & `MIUISecurityCenterGlobal.apk`), 4600 mAh vendor `FrameworkResOverlay.apk` (`battery_capacity_typ=4600`) |
| NFC | NXP NFC (`NQNfcNci`, stock X6851B `libnfc-nci.conf`, `/dev/pn553 -> /dev/nq-nci`) |
| Base ROM | HyperOS 3 (`Xiaomi/aristotle/missi:16/BP2A.250605.031.A3/OS3.0.6.0.WMFMIXM`, Android 16 / API 36) |
| Stock Vendor Base | Infinix X6851B Android 15 Stock Vendor (VNDK/PLAT_VER `31.0`) |

## Subsystem Summary

| Subsystem | Key Artifacts | Summary of Changes |
|---|---|---|
| Adjustable Flashlight Intensity (Native Camera2 / HyperOS 3 Slider) | `system/bin/cameraserver`, `src/x6851b/patch_cameraserver_torch_x6851b.py` | Patches `fixupTorchStrengthTags` (`max=100`, `default=50`), inline `getTorchStrengthLevel`, and hooks `HidlDeviceInfo3::turnOnTorchWithStrengthLevel` (`0x14e990`), `HidlDeviceInfo3::setTorchMode` (`0x14e820`), and `ProviderInfo::torchModeStatusChange` (`0x143420`) to drive AW36515 across 20 linear hardware steps (`101..120` = `10..200 mA`) via `/sys/class/torch/torch/torch_level` with clean driver refcount teardown and camera-open safety release. Zero APK mods required. |
| Optical FOD (HIDL 2.1 + HWC LHBM) | `vendor/bin/hw/vendor.xiaomi.hardware.fingerprintextension-service`, `vendor/lib64/hw/hwcomposer.mtk_common.so`, `system/framework/services.jar`, `vendor/etc/selinux/x6851b_vendor_sepolicy_append.cil`, `src/x6851b/{xiaomi_fp_ext_x6851b.c,patch_services_fod.py}` | Native X6851B HIDL 2.1 Goodix FOD bridge (`IXiaomiFingerprint/default`), MT6855-ABI HWC LHBM layer patch, `services.jar` FOD stub fix, and Enforcing-clean SELinux rules (`secilc` verified). |
| Display Feature & 14-Bit Backlight | `vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service`, `vendor/bin/hw/android.hardware.lights-service.mediatek`, `product/overlay/{AospFrameworkResOverlay,MiuiFrameworkResOverlay}.apk`, `src/x6851b/{xiaomi_displayfeature_x6851b.c,patch_lights_x6851b.py,patch_aosp_overlay_120.py}` | Native X6851B `IDisplayFeature/default` -> MTK HIDL PQ 2.0 bridge (Color Scheme, Color Temp, Reading Mode), 14-bit monotonic backlight decoder for X6851B lights HAL, and 60/120 Hz + auto-brightness overlays. |
| Mi Camera & MT6855 HAL Mode-Switch Fix | `product/priv-app/MiuiCamera/MiuiCamera.apk`, `vendor/lib64/mt6855/libmtkcam_pipelinemodel_session.so`, `src/x6851b/patch_micamera_x6851b.py` | Two-layer fix resolving the 3-second mode-switch crash: normalizes `MiCamera2` `SessionConfiguration` `sessionType` to `SESSION_REGULAR (0)` (Hook #13), restores Rear `720P@240fps` / `1080P@120fps` SMVR + Front `2K` (`QUALITY_QHD`), and patches `libmtkcam_pipelinemodel_session.so` (`0x34764` -> `nop`) so MT6855 accepts standard session creation across all modes. |
| Audio (Dolby Atmos + Xiaomi Sound + DTS) | `vendor/lib64/soundfx/libmisoundfx.so`, `vendor/etc/audio_effects.xml`, `vendor/etc/audio_param/PlaybackVolAna_AudioParam.xml`, `product/app/MiSound/MiSound.apk`, `src/x6851b/build_misoundfx.py` | Dual-UUID `libmisoundfx.so` (`Dolby Atmos` + `MiSoundFX`) coexisting cleanly with stock `DTS Audio`, `ro.vendor.audio.dolby.dax.support=true`, and `+2 dB` speaker PGA gain (`speaker_pga 10 -> 8`). |
| X-Axis LRA Haptics (AW8692x + HyperOS 3) | `vendor/bin/hw/android.hardware.vibrator-service.mediatek`, `src/x6851b/vibrator_x6851b.c`, `product/etc/build.prop` (`sys.haptic.*`) | Native ARM64 AIDL V2 `IVibrator` + `IVibratorManager` + Xiaomi `IVibratorExt` replacement exposing `CAP_AMPLITUDE_CONTROL \| CAP_COMPOSE_EFFECTS` (`0x1a7`), all 8 Android primitives, and AW8692x one-shot `haptic_ram.bin` waveforms (`5.9–38.1 ms`, hardware `gain` scaling) instead of Transsion's 65–95 ms flat buzzes, plus HyperOS 3 continuous haptic intensity slider (`sys.haptic.motor=linear`, `sys.haptic.infinitelevel=true`). |
| PowerHAL, Media Codecs, Battery & Memory | `vendor/etc/{powercontable,powerscntbl}.xml`, `vendor/etc/init/hw/init.cgroup.rc`, `vendor/etc/media_codecs_c2.xml`, `vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk`, `system_ext/etc/{init/x6851b.optimize.rc,perfinit_bdsize_zram.conf}`, `system_ext/xbin/miuibooster`, `vendor/etc/init/vendor.x6851b.memfusion-compat.rc` | Tuned MT6855 + PowerVR BXM-8-256 PowerHAL XMLs & cgroup init, 60/90 fps C2 media codec throughput, 4600 mAh vendor `power_profile.xml`, `miuibooster` thermal zone redirect, and `Infinix-X6851B` ZRAM/MemFusion config. |
| Charging, Wireless Charging & Touch/DT2W | `vendor/bin/hw/vendor.xiaomi.hardware.micharge-service`, `vendor/bin/hw/vendor.xiaomi.hw.touchfeature-service`, `system_ext/priv-app/MiuiSystemUI/MiuiSystemUI.apk`, `product/priv-app/MIUISecurityCenterGlobal/MIUISecurityCenterGlobal.apk`, `system/usr/{keylayout,idc}/*`, `src/x6851b/{restore_sysui_wireless.py,patch_x6851b_4600mah_100w_wireless.py}` | 100W wired charging (`persist.sys.charge_wattage=100`, `micharge-service` `0x5bb64` `45W -> 100W` fallback), bypass charging bridge, wireless & reverse wireless charging UI restored in both `MiuiSystemUI.apk` and `MIUISecurityCenterGlobal.apk`, and Goodix DT2W + non-waking FOD keylayout/IDC config. |
| Missing Core MIUI Apps & Device Identity | `src/x6851b/apply_x6851b_stage_v3.py`, `src/x6851b/verify_kitchen_v3.py`, `product/etc/device_features/Infinix-X6851B.xml`, `product/etc/permissions/privapp-permissions-miui-{comms,widgets}.xml` | Merges core MIUI packages (`InCallUI`, `MIUIContactsTGlobal`, `MiuiMmsGlobal`, `MIUIYellowPageGlobal`, `MIUIGlobalMinusScreenWidget`, `MiuiCalendarGlobal`, `MIUIVideoPlayer`, `AppFinder`, `MIUICompassGlobal`, `MIUISoundRecorderTargetSdk30Global`, `MiuiScanner`, `MIDrop`) from `/mi_ext/product/` into `/product/` (for devices without an `mi_ext` dynamic partition), sets market name/model/BT name to `Infinix Note 40 Pro+ 5G`, and includes 41 verified Android 16 ART `.dm` profiles (excluding `MiuiCamera.dm`). |
| NFC, Wi-Fi, Telephony & SystemUI | `system/etc/libnfc-nci.conf`, `system/framework/com.{nxp.nfc.nq,xiaomi.nfc}.jar`, `vendor/etc/init/vendor.x6851b.nfc-compat.rc`, `system_ext/framework/miui-wifi-service.jar`, `system/priv-app/MtkTeleService/MtkTeleService.apk`, `system_ext/priv-app/{Settings,ImsService,FindDevice,Provision}/` | Stock X6851B NFC config + `/dev/pn553 -> /dev/nq-nci` compat init, patched Wi-Fi/Telephony/Settings/Launcher/AOD/ScreenRecorder stack, and `enable_video_depth`. |

## Repository Layout

```text
.
|-- README.md
|-- CHECKSUMS.sha256
|-- docs/
|   |-- x6851b/                  # Step-by-step X6851B reverse-engineering & integration guides (00..10)
|   |-- INSTALLATION_GUIDE.md
|   |-- BUILD_AND_PATCH_GUIDE.md
|   `-- TECHNICAL_NOTES.md
|-- product/                     # Files targeting /product
|-- system/                      # Files targeting /system (inside DNA: system/system/)
|-- system_ext/                  # Files targeting /system_ext
|-- vendor/                      # Files targeting /vendor
`-- src/
    |-- x6851b/                  # X6851B native C bridges, ELF/DEX/XML patchers, DNA stage & audit scripts
    `-- ...                      # Upstream X6871 reference patchers
```

## Quick Start (DNA Kitchen Staging)

1. Unpack the HyperOS 3 base ROM + Infinix X6851B stock vendor into `/data/DNA/DNA_hos3/`.
2. Copy the `system/`, `system_ext/`, `product/`, and `vendor/` trees from this branch into `/data/DNA/DNA_hos3/` (note SAR layout: `system/*` maps into `/data/DNA/DNA_hos3/system/system/`), preserving the symlink `vendor/lib64/libmtkcam_pipelinemodel_session.so -> mt6855/libmtkcam_pipelinemodel_session.so`.
3. Append `vendor/etc/selinux/x6851b_vendor_sepolicy_append.cil` to `/data/DNA/DNA_hos3/vendor/etc/selinux/vendor_sepolicy.cil` and validate with `secilc -m -M true -G -N -c 33`.
4. Run `src/x6851b/apply_x6851b_stage_v3.py` (merges `/mi_ext/product/` core MIUI apps into `/product/`, applies debloat + `Infinix Note 40 Pro+ 5G` props, and syncs DNA `config/*_{fs_config,file_contexts}`) and audit with `src/x6851b/verify_kitchen_v3.py`.
5. Repack `system`, `system_ext`, `product`, and `vendor` in DNA.

## Documentation

- [docs/x6851b/](docs/x6851b/): Complete 11-part X6851B build, reverse-engineering, live DSU testing, and DNA integration log (`00_DEVICE_RECON_AND_WORKSPACE_SETUP.md` through `10_REVERSE_ENGINEERED_DOLBY_POWERHAL_SPEAKER_C2_AND_POLISH.md`).
- [CHECKSUMS.sha256](CHECKSUMS.sha256): SHA-256 checksums for all tracked prebuilt binaries, patched APKs/JARs, configs, docs, and source scripts on the `X6851B` branch.

## Credits

- Upstream X6871 HyperOS 3 base fixes & architecture: `@sheikhmehraann` ([HOS-3-Fixes-X6871](https://github.com/sheikhmehraann/HOS-3-Fixes-X6871))
- X6851B port, reverse-engineering, HIDL 2.1 FOD / PQ / Camera HAL / native adjustable flashlight bridges: `@abdulmoeezgaming3178-ship-it`
- MiCharge / MiDolby / Refresh-rate / Unlock references: `@TheGrayInMyFeathers`, `@ErOneSoul`, `reiryuki`, `Dadobye`, `@eepyvanagrand`, `Kana Wesley Yamada`, `Mods-Center/FPS-Limitation-Patcher`, `ukriu/HyperUnlocked`, `Leekin2/XApps`
