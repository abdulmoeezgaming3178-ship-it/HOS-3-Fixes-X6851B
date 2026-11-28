#!/usr/bin/env python3
"""
Deterministic staging script for Infinix X6871 HyperOS 3 fixes into
/data/DNA/DNA_X6871-HOS-3-Port on a rooted Stock X6871 device via ADB.

Performs:
  1. Surgical patching of all 5 DNA build.prop files (Stock identity/fingerprint/
     2026-09-05 security patch, Infinix GT 20 Pro marketname, Infinix X6871 cert/model,
     flagship computility 6/6 + blur + visual release 4, Game Turbo touchfeature v5.0,
     low-latency SurfaceFlinger durations, MGLRU, Perfetto OFF, DuraSpeed OFF,
     clean user ro.debuggable=0).
  2. Exact synchronization of DNA config/*_file_contexts and config/*_fs_config
     for all added/moved/removed files and directories.
  3. Single-archive tar push of all updated/new New-Fixes artifacts + patched
     build.props + updated DNA configs into /data/DNA/DNA_X6871-HOS-3-Port.
  4. Debloat removal of all 12 present bloat packages from the user's 30-app list,
     removal of old product/data-app/MIUIScreenRecorder, stale oat/ and .fsv_meta
     files for patched APKs/JARs, and stale odm/etc/selinux/precompiled_sepolicy*.
  5. Idempotent append of X6871 Enforcing SELinux CIL & vendor_*_contexts and
     live validation via /system/bin/secilc directly against DNA's CIL tree.
  6. End-to-end SHA-256 verification of every staged file in /data/DNA.
"""

import hashlib
import os
import re
import subprocess
import sys
import tarfile

SERIAL = os.environ.get("ADB_SERIAL", "")
DNA_BASE = os.environ.get("DNA_BASE", "/data/DNA/DNA_X6871-HOS-3-Port")
NEW_FIXES = os.environ.get("NEW_FIXES", r"New-Fixes" if os.path.isdir("New-Fixes") else ".")
WORK_PROPS = r"work\dna_props"
WORK_CFG = r"work\dna_cfg"
OUT_PROPS = r"work\dna_out\props"
OUT_CFG = r"work\dna_out\cfg"
TAR_PATH = r"work\dna_payload.tar"


def adb_cmd(*args: str) -> list[str]:
    return (["adb", "-s", SERIAL] if SERIAL else ["adb"]) + list(args)

DEBLOAT_DIRS = [
    "product/app/YouTube",
    "product/app/YTMusic",
    "product/app/Videos",
    "product/app/PlayAutoInstallStubApp",
    "product/app/Updater",
    "product/app/MIUISystemAppUpdater",
    "product/app/Meet",
    "product/app/Drive",
    "product/app/Photos",
    "product/app/messaging",
    "product/priv-app/MIServiceGlobal",
    "product/priv-app/MIUIMusicGlobal",
    "product/priv-app/PersonalSafety",
    "product/data-app/MIUIScreenRecorder",
    # Round 9: Remove crashing/RAM-hogging Xiaomi ad & telemetry daemons (~467 MB live RAM saved)
    "product/app/MSA-Global",
    "product/app/AnalyticsCore",
    "product/app/MiBugReportOS3Global",
    "system_ext/app/MiSightService",
    "system_ext/app/MiuiDaemon",
    # Round 10: Remove zero-dependency Xiaomi virtual-SIM, modem test, audio monitor, GPU updater & lockscreen ad feed (~46.5 MB ROM + ~116 MB live RAM)
    "system_ext/app/VsimCore",
    "system_ext/app/ModemTestBox",
    "system_ext/app/MiuiAudioMonitor",
    "product/app/com.xiaomi.ugd",
    "product/data-app/MiGalleryLockScreenGlobalOs3",
    # Round 11: Remove zero-dependency background log collectors
    "product/app/CatchLog",
    "system_ext/app/MDMLSample",
]

STALE_REMOVALS = [
    "product/priv-app/MiuiCamera/oat",
    "product/priv-app/MIUIAod/oat",
    "product/priv-app/MIUISecurityCenterGlobal/oat",
    "product/priv-app/MiuiHome/oat",
    "product/app/Joyose/oat",
    "product/app/MIUISecurityAdd/oat",
    "product/app/MiSound/oat",
    "product/app/WallpaperOS3/oat",
    "product/priv-app/MIUIGalleryGlobal/oat",
    "product/priv-app/MIUICleanMasterGlobal-cleaner/oat",
    "product/priv-app/MiuiMmsGlobal/oat",
    "product/app/MIUIXiaomiAccountGlobal/oat",
    "product/app/MIUIGuardProviderGlobal/oat",
    "product/app/XiaomiServiceFrameworkGlobal/oat",
    "product/priv-app/MIUIAICR/oat",
    "product/app/MIUIScreenRecorder/oat",
    "system_ext/app/PowerKeeper/oat",
    "system_ext/priv-app/FindDevice/oat",
    "system_ext/priv-app/MiuiSystemUI/oat",
    "system_ext/priv-app/Settings/oat",
    "system_ext/priv-app/Provision/oat",
    "system_ext/priv-app/ImsService/oat",
    "system/system/priv-app/MtkTeleService/oat",
    "system/system/priv-app/SettingsProvider/oat",
    "system/system/priv-app/HTMLViewer/oat",
    "system/system/build.prop.bak",
    "product/etc/build.prop.bak",
    "vendor/build.prop.bak",
    "vendor/etc/selinux/vendor_file_contexts.bak",
    "vendor/etc/selinux/vendor_property_contexts.bak",
    "vendor/etc/vintf/manifest.xml.bak",
    "vendor/etc/init/vendor.x6871.optimize.rc",
    "odm/etc/selinux/precompiled_sepolicy",
    "odm/etc/selinux/precompiled_sepolicy.plat_sepolicy_and_mapping.sha256",
    "odm/etc/selinux/precompiled_sepolicy.system_ext_sepolicy_and_mapping.sha256",
]

# Also remove miui-services oat/fsv_meta and any patched/updated APK .fsv_meta sidecars
FSV_AND_OAT_GLOBS = [
    "product/priv-app/MiuiCamera/MiuiCamera.apk.fsv_meta",
    "product/priv-app/MIUIAod/MIUIAod.apk.fsv_meta",
    "product/priv-app/MIUISecurityCenterGlobal/MIUISecurityCenterGlobal.apk.fsv_meta",
    "product/priv-app/MiuiHome/MiuiHome.apk.fsv_meta",
    "product/app/Joyose/Joyose.apk.fsv_meta",
    "product/app/MIUISecurityAdd/MIUISecurityAdd.apk.fsv_meta",
    "product/app/MiSound/MiSound.apk.fsv_meta",
    "product/priv-app/MIUIGlobalMinusScreenWidget/MIUIGlobalMinusScreenWidget.apk.fsv_meta",
    "product/app/WallpaperOS3/WallpaperOS3.apk.fsv_meta",
    "product/priv-app/MIUIGalleryGlobal/MIUIGalleryGlobal.apk.fsv_meta",
    "product/priv-app/MIUICleanMasterGlobal-cleaner/MIUICleanMasterGlobal-cleaner.apk.fsv_meta",
    "product/priv-app/MiuiMmsGlobal/MiuiMmsGlobal.apk.fsv_meta",
    "product/app/MIUIXiaomiAccountGlobal/MIUIXiaomiAccountGlobal.apk.fsv_meta",
    "product/app/MIUIGuardProviderGlobal/MIUIGuardProviderGlobal.apk.fsv_meta",
    "product/app/XiaomiServiceFrameworkGlobal/XiaomiServiceFrameworkGlobal.apk.fsv_meta",
    "product/priv-app/MIUIAICR/MIUIAICR.apk.fsv_meta",
    "product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk.fsv_meta",
    "product/data-app/MIUINotes/MIUINotes.apk.fsv_meta",
    "product/data-app/MIUIWeatherGlobal/MIUIWeatherGlobal.apk.fsv_meta",
    "product/data-app/MIMediaEditorGlobal/MIMediaEditorGlobal.apk.fsv_meta",
    "product/overlay/AospFrameworkResOverlay.apk.fsv_meta",
    "product/overlay/DevicesOverlay.apk.fsv_meta",
    "product/overlay/MiuiFrameworkResOverlay.apk.fsv_meta",
    "system_ext/app/PowerKeeper/PowerKeeper.apk.fsv_meta",
    "system_ext/priv-app/FindDevice/FindDevice.apk.fsv_meta",
    "system_ext/priv-app/MiuiSystemUI/MiuiSystemUI.apk.fsv_meta",
    "system_ext/priv-app/Settings/Settings.apk.fsv_meta",
    "system_ext/priv-app/Provision/Provision.apk.fsv_meta",
    "system_ext/priv-app/ImsService/ImsService.apk.fsv_meta",
    "system/system/priv-app/MtkTeleService/MtkTeleService.apk.fsv_meta",
    "system/system/priv-app/SettingsProvider/SettingsProvider.apk.fsv_meta",
    "system/system/priv-app/HTMLViewer/HTMLViewer.apk.fsv_meta",
    "system_ext/framework/miui-services.jar.fsv_meta",
    "system_ext/framework/oat/arm64/miui-services.*",
    "system_ext/framework/oat/arm/miui-services.*",
    "system_ext/framework/miui-framework.jar.fsv_meta",
    "system_ext/framework/oat/arm64/miui-framework.*",
    "system_ext/framework/oat/arm/miui-framework.*",
    "system_ext/framework/mediatek-services.jar.fsv_meta",
    "system_ext/framework/oat/arm64/mediatek-services.*",
    "system_ext/framework/oat/arm/mediatek-services.*",
    "system_ext/framework/miui-wifi-service.jar.fsv_meta",
    "system_ext/framework/oat/arm64/miui-wifi-service.*",
    "system_ext/framework/oat/arm/miui-wifi-service.*",
    "vendor/lib64/soundfx/libswdapaidl.so.fsv_meta",
    "vendor/lib64/libpwirisservice.so.fsv_meta",
    "system_ext/lib64/libsurfaceflinger.so.fsv_meta",
]


def set_prop(lines: list[str], key: str, value: str) -> list[str]:
    """Set key=value at its first occurrence (matching Android ro.* first-set-wins) and drop duplicates."""
    prefix = key + "="
    found = False
    out = []
    for line in lines:
        if line.startswith(prefix):
            if not found:
                out.append(f"{key}={value}")
                found = True
        else:
            out.append(line)
    if not found:
        out.append(f"{key}={value}")
    return out


def remove_prop_keys(lines: list[str], keys: set[str]) -> list[str]:
    return [l for l in lines if l.split("=", 1)[0].strip() not in keys]


def patch_all_build_props() -> dict[str, str]:
    os.makedirs(OUT_PROPS, exist_ok=True)
    out_map = {}

    # 1. system/system/build.prop
    p_sys = open(os.path.join(WORK_PROPS, "system_build.prop"), "r", encoding="utf-8").read().splitlines()
    # Remove appended '# ADB on boot' debuggable overrides while preserving original L120-124 user settings
    cleaned = []
    for idx, line in enumerate(p_sys):
        if line.strip() in (
            "#\xa0ADB on boot",
            "# ADB on boot",
            "ro.adb.secure=0",
            "ro.secure=0",
            "ro.debuggable=1",
            "persist.service.debuggable=1",
            "persist.service.adb.enable=1",
        ):
            continue
        cleaned.append(line)
    p_sys = remove_prop_keys(cleaned, {"ro.surface_flinger.uclamp.min"})
    for k, v in [
        # Exact Stock Infinix X6871 identity (system + top-level; preserves ro.build.version.incremental=OS3.0.6.0.WMFMIXM for HyperOS Global)
        ("ro.build.fingerprint", "Infinix/X6871-IN/Infinix-X6871:16/BP2A.250605.031.A3/301550059:user/release-keys"),
        ("ro.system.build.fingerprint", "Infinix/X6871-IN/Infinix-X6871:16/BP2A.250605.031.A3/301550059:user/release-keys"),
        ("ro.build.id", "BP2A.250605.031.A3"),
        ("ro.system.build.id", "BP2A.250605.031.A3"),
        ("ro.build.display.id", "X6871-16.3.0.155SP22(IN009PF001AZ)"),
        ("ro.build.description", "sys_mssi_64_64only_cn_armv82-user 16 BP2A.250605.031.A3 191518 release-keys"),
        ("ro.build.flavor", "sys_mssi_64_64only_cn_armv82-user"),
        ("ro.build.product", "mssi_64_64only_cn_armv82"),
        ("ro.build.host", "srv14186-1021"),
        ("ro.build.user", "buildsrv-ci"),
        ("ro.build.tags", "release-keys"),
        ("ro.build.type", "user"),
        ("ro.build.date", "Wed Oct 21 16:52:23 CST 2026"),
        ("ro.build.date.utc", "1792572743"),
        ("ro.system.build.date", "Wed Oct 21 15:11:42 CST 2026"),
        ("ro.system.build.date.utc", "1792566702"),
        ("ro.system.build.tags", "release-keys"),
        ("ro.system.build.type", "user"),
        ("ro.system.build.version.incremental", "301550100"),
        # Latest Android Security Bulletin patch level (November 2026)
        ("ro.build.version.security_patch", "2026-11-05"),
        ("ro.product.locale", "en-US"),
        ("ro.product.brand", "Infinix"),
        ("ro.product.manufacturer", "INFINIX"),
        ("ro.product.device", "Infinix-X6871"),
        ("ro.product.model", "Infinix X6871"),
        ("ro.product.name", "X6871-IN"),
        ("ro.product.marketname", "Infinix GT 20 Pro"),
        ("ro.product.system.brand", "Infinix"),
        ("ro.product.system.manufacturer", "INFINIX"),
        ("ro.product.system.device", "Infinix-X6871"),
        ("ro.product.system.model", "Infinix X6871"),
        ("ro.product.system.name", "X6871-IN"),
        ("ro.product.system.marketname", "Infinix GT 20 Pro"),
        ("net.bt.name", "Infinix GT 20 Pro"),
        ("ro.surface_flinger.game_default_frame_rate_override", "0"),
        # Disable MTK connsys firmware background debug logging (saves CPU/heat/disk writes)
        ("persist.vendor.connsysfw.enable", "false"),
        # ART compilation: raise thermal cutoff from 2 -> 4 so MiuiSystemUI/Settings/MiuiHome
        # compile via speed-profile on first-boot/OTA/bg-dexopt instead of stalling at verify.
        # Keep pm.dexopt.post-boot=verify and cap runtime dex2oat-threads=4 to eliminate post-boot
        # 8-core dex2oat CPU/thermal lag during active UI interaction right after boot.
        ("dalvik.vm.dexopt.thermal-cutoff", "4"),
        ("dalvik.vm.boot-dex2oat-threads", "8"),
        ("dalvik.vm.dex2oat-threads", "4"),
        ("dalvik.vm.background-dex2oat-threads", "4"),
        ("dalvik.vm.ps-min-first-save-ms", "2000"),
        # Enable warm USAP Zygote pool (0% idle CPU; cuts 80-150 ms off cold 3rd-party app launches
        # so multi-app & third-party parallel animations stay fluid)
        ("dalvik.vm.usap_pool_enabled", "true"),
        ("pm.dexopt.first-boot", "speed-profile"),
        ("pm.dexopt.boot-after-ota", "speed-profile"),
        ("pm.dexopt.boot-after-mainline-update", "speed-profile"),
        ("pm.dexopt.post-boot", "verify"),
        # Round 23: Stock X6871 120 Hz pipelined 2-VSync SF durations (12.3/11.6 ms) + matched
        # 144 Hz pipelined 2-VSync durations (10.5/10.5/11.5 ms SF, 9.8 ms App) paired with
        # max_frame_buffer_acquired_buffers=6 and async RenderEngine PassBlur. Eliminates
        # 99.3% 144 Hz HWC misses and BLASTBufferQueue max-3 dequeue stalls under HyperOS blur.
        ("vendor.debug.sf.hwc.min.duration", "2000000"),
        ("debug.sf.hwc.min.duration", "2000000"),
        ("debug.sf.high_fps.hwc.min.duration", "2000000"),
        ("debug.sf.144_fps.hwc.min.duration", "2000000"),
        ("debug.sf.late.sf.duration", "15600000"),
        ("debug.sf.early.sf.duration", "15600000"),
        ("debug.sf.earlyGl.sf.duration", "15600000"),
        ("debug.sf.late.app.duration", "16600000"),
        ("debug.sf.early.app.duration", "16600000"),
        ("debug.sf.earlyGl.app.duration", "16600000"),
        ("debug.sf.high_fps.late.sf.duration", "12300000"),
        ("debug.sf.high_fps.early.sf.duration", "12300000"),
        ("debug.sf.high_fps.earlyGl.sf.duration", "12300000"),
        ("debug.sf.high_fps.late.app.duration", "11600000"),
        ("debug.sf.high_fps.early.app.duration", "11600000"),
        ("debug.sf.high_fps.earlyGl.app.duration", "11600000"),
        ("debug.sf.144_fps.late.sf.duration", "10500000"),
        ("debug.sf.144_fps.early.sf.duration", "10500000"),
        ("debug.sf.144_fps.earlyGl.sf.duration", "11500000"),
        ("debug.sf.144_fps.late.app.duration", "9800000"),
        ("debug.sf.144_fps.early.app.duration", "9800000"),
        ("debug.sf.144_fps.earlyGl.app.duration", "9800000"),
        ("debug.sf.mi_asynchronous_re.enable", "true"),
        ("debug.sf.set_touch_timer_ms", "800"),
        ("debug.sf.enable_adpf_cpu_hint", "true"),
        # Round 25/26: Skia OpenGL HWUI for apps (skiagl: zero Vulkan pipeline-compile jank on cold app
        # transitions) paired with threaded Vulkan RenderEngine (skiavkthreaded + kawase2 blur in SF).
        ("debug.hwui.renderer", "skiagl"),
        ("debug.renderengine.blur_algorithm", "kawase2"),
        # Round 20: Match Stock X6871 predict_hwc_composition_strategy=0 (eliminates MTK HWC 3.4 + Iris5 presentFence:-1)
        ("debug.sf.predict_hwc_composition_strategy", "0"),
        ("debug.sf.enable_transaction_tracing", "false"),
        ("debug.sf.enable_gl_backpressure", "0"),
    ]:
        p_sys = set_prop(p_sys, k, v)
    out_sys = os.path.join(OUT_PROPS, "system_build.prop")
    open(out_sys, "w", encoding="utf-8", newline="\n").write("\n".join(p_sys) + "\n")
    out_map["system/system/build.prop"] = out_sys

    # 2. system_ext/etc/build.prop
    p_se = open(os.path.join(WORK_PROPS, "system_ext_build.prop"), "r", encoding="utf-8").read().splitlines()
    for k, v in [
        ("ro.system_ext.build.fingerprint", "Infinix/X6871-IN/Infinix-X6871:16/BP2A.250605.031.A3/301550059:user/release-keys"),
        ("ro.system_ext.build.id", "BP2A.250605.031.A3"),
        ("ro.system_ext.build.tags", "release-keys"),
        ("ro.system_ext.build.type", "user"),
        ("ro.system_ext.build.date", "Wed Oct 21 15:11:42 CST 2026"),
        ("ro.system_ext.build.date.utc", "1792566702"),
        ("ro.system_ext.build.version.incremental", "301550100"),
        ("ro.product.system_ext.brand", "Infinix"),
        ("ro.product.system_ext.manufacturer", "INFINIX"),
        ("ro.product.system_ext.device", "Infinix-X6871"),
        ("ro.product.system_ext.model", "Infinix X6871"),
        ("ro.product.system_ext.name", "X6871-IN"),
        ("ro.product.system_ext.marketname", "Infinix GT 20 Pro"),
        # Align with product/etc/build.prop so MiShadowUtils.<clinit>() reads false consistently
        ("persist.sys.mi_shadow_supported", "false"),
        ("persist.sys.support_window_mishadow", "false"),
        ("persist.sys.support_view_mishadow", "false"),
        # Round 10: Disable 24/7 HyperSentinel, Scout, MQS app-launch telemetry, FBO defrag,
        # window-monitor polling, and Perfetto tracing (cuts idle CPU/RAM/heat & MQSService errors)
        ("persist.traced.enable", "0"),
        ("persist.sys.sysrqOnAnr_D_state", "false"),
        ("persist.sys.stability.enable_sentinel_resource_monitor", "false"),
        ("persist.sys.stability.enable_rss_monitor", "false"),
        ("persist.sys.stability.enable_process_exit_monitor", "false"),
        ("persist.sys.stability.enable_thread_monitor", "false"),
        ("persist.sys.stability.enable_dmabuf_monitor", "false"),
        ("persist.sys.stability.enable_fd_monitor", "false"),
        ("persist.sys.stability.enable_slab_monitor", "false"),
        ("persist.sys.stability.monitor_third_party_app", "false"),
        ("persist.sys.stability.enable_res_leak_abort", "false"),
        ("persist.sys.stability.enable_pss_leak_abort", "false"),
        ("persist.sys.stability.enable_fd_leak_abort", "false"),
        ("persist.sys.stability.enable_thread_leak_abort", "false"),
        ("persist.sys.stability.window_monitor.enabled", "false"),
        ("persist.sys.stability.window_monitor.kill_when_leak", "false"),
        ("persist.sys.stability.nativehang.enable", "false"),
        ("persist.sys.stability.nativehangII.enable", "false"),
        ("persist.sys.stability.nativehangII.resume", "false"),
        ("persist.sys.stability.report_app_launch.enable", "false"),
        ("persist.sys.stability.scout.enable", "false"),
        ("persist.sys.stability.scout.check_frozen", "false"),
        ("persist.sys.stability.anrclue.enable", "false"),
        ("persist.sys.stability.miui_fbo_enable", "false"),
        ("persist.sys.stability.high_load_anr.enabled", "false"),
        ("persist.sys.stability.rebootreason_check", "false"),
    ]:
        p_se = set_prop(p_se, k, v)
    out_se = os.path.join(OUT_PROPS, "system_ext_build.prop")
    open(out_se, "w", encoding="utf-8", newline="\n").write("\n".join(p_se) + "\n")
    out_map["system_ext/etc/build.prop"] = out_se

    # 3. product/etc/build.prop
    p_pr = open(os.path.join(WORK_PROPS, "product_build.prop"), "r", encoding="utf-8").read().splitlines()
    # Explicitly remove persist.miui.home_sf_anim (broken mid-tier SfAnim),
    # persist.sys.background_blur_version (HyperUnlocked omits it on HyperOS 2/3),
    # persist.sys.turbosched.enable (metis kernel module is absent on X6871), and
    # persist.sys.gesture_anim_magic_speed (MiuiHome Utilities parses float, not boolean).
    p_pr = remove_prop_keys(p_pr, {
        "persist.miui.home_sf_anim",
        "persist.sys.background_blur_version",
        "persist.sys.turbosched.enable",
        "persist.sys.gesture_anim_magic_speed",
        # Round 12: Moved to vendor/build.prop (Android 16 Treble init rejects ro.vendor.* in product)
        "ro.vendor.radio.5g",
        # Round 14: vendor_mtk_debug_sf_cpupolicy_prop is vendor-owned -> set in vendor/build.prop
        "vendor.debug.sf.cpupolicy",
    })
    for k, v in [
        ("ro.product.build.fingerprint", "Infinix/X6871-IN/Infinix-X6871:16/BP2A.250605.031.A3/301550059:user/release-keys"),
        ("ro.product.build.id", "BP2A.250605.031.A3"),
        ("ro.product.build.tags", "release-keys"),
        ("ro.product.build.type", "user"),
        ("ro.product.build.date", "Wed Oct 21 15:11:42 CST 2026"),
        ("ro.product.build.date.utc", "1792566702"),
        ("ro.product.build.version.incremental", "301550100"),
        ("ro.build.characteristics", "phone"),
        ("ro.product.product.brand", "Infinix"),
        ("ro.product.product.manufacturer", "INFINIX"),
        ("ro.product.product.device", "Infinix-X6871"),
        ("ro.product.product.model", "Infinix X6871"),
        ("ro.product.product.name", "X6871-IN"),
        ("ro.product.marketname", "Infinix GT 20 Pro"),
        ("ro.product.product.marketname", "Infinix GT 20 Pro"),
        ("ro.product.cert", "Infinix X6871"),
        # Keep Stock MT6895 disable_backpressure=1 (paired with deduplicated acquired_buffers=3)
        # so single-frame spikes never trigger dequeueBuffer half-rate stalls in Settings/Recents/scroll
        ("debug.sf.disable_backpressure", "1"),
        ("debug.sf.hwc.min.duration", "2000000"),
        # Round 23: Match Dimensity 8200 / Mali-G610 MC6 native hardware tier (computility v1=4, v2=4,
        # advanced_visual_release=3): preserves full real-time HyperOS blur while preventing Tier-4
        # multi-pass blur overload and 100 C thermal throttling on Mali-G610.
        ("ro.config.low_ram.threshold_gb", "0"),
        ("ro.config.low_ram.middle.threshold_gb", "0"),
        ("persist.sys.computility.cpulevel", "4"),
        ("persist.sys.computility.gpulevel", "4"),
        ("persist.sys.computility.version", "2025"),
        ("persist.sys.computilityV2.cpulevel", "4"),
        ("persist.sys.computilityV2.gpulevel", "4"),
        ("persist.sys.computilityV2.devicelevel", "4"),
        ("persist.sys.computilityV2.version", "2026"),
        ("persist.sys.advanced_visual_release", "3"),
        ("persist.sys.background_blur_supported", "true"),
        ("persist.sys.background_blur_status_default", "true"),
        ("persist.sys.background_blur_setting", "1"),
        ("persist.sys.background_blur_mode", "0"),
        ("persist.sys.add_blurnoise_supported", "false"),
        ("persist.sys.launcher_blur_supported", "true"),
        ("persist.sys.sf.disable_blurs", "false"),
        ("persist.sys.mi_shadow_supported", "false"),
        ("persist.sys.support_window_mishadow", "false"),
        ("persist.sys.support_view_mishadow", "false"),
        ("persist.sys.support_view_smoothcorner", "true"),
        ("persist.sys.support_window_smoothcorner", "true"),
        ("persist.sys.multi_task.mask_blur_enable", "true"),
        ("ro.miui.has_blur", "1"),
        ("ro.miui.has_real_blur", "1"),
        ("ro.miui.backdrop_sampling_enabled", "true"),
        ("ro.miui.has_handy_mode_sf", "1"),
        # Round 16: Restore flagship HyperOS app-launch blur (eliminates MultiSpringDynamicAnimation
        # Not Found Bundle Radius/SurfaceExtAlpha/appLeashBlurRadius errors on every app transition)
        ("ro.launcher.blur.appLaunch", "1"),
        ("ro.sf.blurs_are_expensive", "0"),
        ("ro.sf.blurs_are_caro", "0"),
        ("sf.blurs_are_expensive", "0"),
        ("is.hyper.unlck", "1"),
        ("ro.surface_flinger.supports_background_blur", "1"),
        ("enable_blurs_on_windows", "1"),
        # Smooth & parallel HyperOS 3 animations + leash reuse (prestart disabled to cut idle heat)
        ("persist.sys.hyper_transition", "true"),
        ("persist.sys.hyper_transition_v", "3"),
        ("persist.sys.interruption_anim", "true"),
        ("persist.sys.enable_parallel_sweep", "true"),
        ("persist.sys.prestart.proc", "false"),
        ("persist.sys.prestart.feedback.enable", "false"),
        ("persist.sys.usap_pool_enabled", "true"),
        ("persist.sys.dynamic_usap_enabled", "true"),
        ("persist.sys.perfdebug.monitor.enable", "0"),
        # Round 24: Restore 8 GB flagship ART heap sizing (product/etc/build.prop previously crushed
        # vendor/build.prop down to 8m/2m/8m/0.5, causing 30-40 ms NativeAlloc GC pauses in SystemUI/Home),
        # raise miuibooster board NTC thermal break limit to 45 C, and silence 37k-line PowerHAL INFO spam.
        ("dalvik.vm.heapstartsize", "16m"),
        ("dalvik.vm.heapgrowthlimit", "384m"),
        ("dalvik.vm.heapsize", "512m"),
        ("dalvik.vm.heaptargetutilization", "0.75"),
        ("dalvik.vm.heapminfree", "8m"),
        ("dalvik.vm.heapmaxfree", "32m"),
        ("persist.sys.miuibooster.thermalbreaklimit", "45000"),
        ("persist.log.tag.libPowerHal", "E"),
        ("persist.log.tag.mtkpower_client", "E"),
        ("persist.log.tag.PowerHalMgrImpl", "E"),
        ("persist.log.tag.PowerHalMgrServiceImpl", "E"),
        ("persist.log.tag.PowerHalAddressUitls", "E"),
        ("persist.log.tag.mtkpower@impl", "E"),
        # Round 25: Silence high-frequency animation/blur/PowerHAL debug logcat storms
        # (reduces logd I/O & UI-thread format/write contention during heavy parallel animations).
        ("persist.log.tag.HWUI", "W"),
        ("persist.log.tag.RenderEngine", "W"),
        ("persist.log.tag.PassBlur", "W"),
        ("persist.log.tag.MiuiBooster", "E"),
        ("persist.log.tag.MTK_APPList", "W"),
        ("persist.log.tag.PowerHalWrapper", "W"),
        ("persist.log.tag.PerfMTKStubImpl", "W"),
        ("persist.log.tag.LocalWindowAnimImplementor", "W"),
        ("persist.log.tag.MiuiSplitInputMethodImpl", "W"),
        ("persist.log.tag.NavStubView", "W"),
        ("persist.log.tag.WindowManager", "W"),
        ("persist.log.tag.WindowTransitionCompat", "W"),
        ("persist.log.tag.AnimStateManager", "W"),
        ("persist.log.tag.BarFollowAnimation", "W"),
        ("persist.log.tag.HomeLayerElement", "W"),
        ("persist.log.tag.MI-SF", "W"),
        ("persist.log.tag.MIUIInput", "W"),
        ("persist.log.tag.MiuiDecorationBase", "W"),
        ("persist.log.tag.MiuiGallery2_BaseScanTask", "W"),
        ("persist.log.tag.MiuiRefreshRatePolicy", "W"),
        ("persist.log.tag.MultiTaskingAnimTarget", "W"),
        ("persist.log.tag.ShadeDarkIconDispatcher", "W"),
        ("persist.log.tag.SurfaceFlinger", "W"),
        ("persist.log.tag.TransitionCallback", "W"),
        ("persist.log.tag.BroadcastQueue", "W"),
        ("persist.log.tag.com.miui.home", "W"),
        ("persist.log.tag.MiuiUtils", "W"),
        ("persist.log.tag.BlurController", "W"),
        ("persist.log.tag.SafeBinderCall", "W"),
        ("persist.log.tag.ActivityManagerWrapper", "W"),
        ("persist.log.tag.RecentsModel", "W"),
        ("persist.log.tag.GestureStateMachine", "W"),
        ("persist.log.tag.RecentsImpl", "W"),
        ("persist.log.tag.TransitionUtil", "W"),
        ("persist.log.tag.RecentsTaskLoader", "W"),
        ("persist.log.tag.TransitionImpl", "W"),
        ("persist.log.tag.Launcher", "W"),
        ("persist.log.tag.Launcher.Workspace", "W"),
        ("persist.log.tag.ShortcutMenuLayerElement", "W"),
        ("persist.log.tag.GestureStubView_Left", "W"),
        ("persist.log.tag.GestureStubView_Right", "W"),
        # Match system/system/build.prop dex2oat thread caps so product does not overwrite them to 6
        ("dalvik.vm.boot-dex2oat-threads", "8"),
        ("dalvik.vm.dex2oat-threads", "4"),
        ("dalvik.vm.background-dex2oat-threads", "4"),
        # Disable /dev/metis coreApp optimizer & TurboSched v2 (stops /dev/metis open & setSchedAffinity spam)
        # while preserving persist.sys.turbosched.home_boost=true and speedui/rtmode uclamp.
        ("persist.sys.turbosched.local.coreApp.enable", "false"),
        ("persist.sys.turbosched.local.coreAppTop20.enable", "false"),
        ("persist.sys.turbosched.enable.coreApp.optimizer", "false"),
        ("persist.sys.turbosched.enabletop20app", "false"),
        ("persist.sys.turbosched.enable_v2", "false"),
        ("persist.sys.turbosched.local.enable_v2", "false"),
        ("persist.sys.turbosched.setstartvip.enable", "false"),
        ("persist.sys.turbosched.local.viptask.balance.enable", "false"),
        ("persist.sys.turbosched.local.csprotect.enable", "0"),
        ("persist.miui.home_reuse_leash", "true"),
        ("ro.miui.shell_anim_enable_fcb", "true"),
        ("persist.hyper.barfollow_anim", "true"),
        ("ro.multiwin.fulldecor_support", "true"),
        ("persist.sys.element_transition_supported", "true"),
        # Round 20: DynamicFeatureConfig.<clinit> reads SystemProperties.getBoolean("feature.island.debug", !IS_PAD)
        # to set FEATURE_DYNAMIC_ISLAND & persist.sys.feature.island. Setting "false" killed all Dynamic Island features!
        ("feature.island.debug", "true"),
        ("persist.sys.feature.island", "1"),
        ("persist.sys.feature.island.animation", "true"),
        ("persist.sys.feature.island.shader", "false"),
        ("persist.sys.support_ai_wakeup_effect", "true"),
        ("persist.sys.sf_charge_anim_supported", "true"),
        ("persist.sys.charge_wattage", "45"),
        ("persist.sys.partial.screenshot.support", "true"),
        ("persist.sys.translate.state.supportAiSubtitles", "true"),
        ("persist.sys.translate.state.supportVoiceTrans", "true"),
        ("ro.product.camera.livephoto.support", "3"),
        ("ro.camera.sound.forced", "0"),
        ("ro.theme_customize", "LCC"),
        ("ro.theme_leica", "true"),
        ("ro.support_one_handed_mode", "true"),
        ("ro.miui.ui.font.animation", "enable"),
        # Balanced thermal default + GC/launch responsiveness + Game Turbo / UPQ / VRS flags
        ("persist.sys.speedui_boost_start_enable", "true"),
        ("persist.sys.launch_response_optimization.enable", "true"),
        ("persist.sys.smart_gc.enable", "true"),
        ("persist.sys.power.default.powermode", "balance"),
        ("persist.sys.power_mode_support", "true"),
        ("persist.sys.power_meter_enhanced", "true"),
        ("ro.miui.support.gyroboost", "true"),
        ("persist.sys.smartop.support_dynamic_performance", "true"),
        ("persist.sys.smartop.support_ysre", "true"),
        ("persist.sys.auto.vrs", "true"),
        ("debug.game.video.support", "true"),
        ("persist.device_config.mglru_native.lru_gen_config", "all"),
        ("vendor.boostfwk.frameprefetcher", "0"),
        ("persist.debug.perfetto.persistent_sysui_tracing_for_bugreport", "0"),
        ("persist.graphics.game_default_frame_rate.enabled", "false"),
        # MiCharge, smartchg & Bypass Charging (labeled exported_system_prop -> owned cleanly by init)
        ("persist.vendor.accelerate.charge", "true"),
        ("persist.vendor.battery.health", "true"),
        ("persist.vendor.battery.ai.predict", "true"),
        ("persist.vendor.night.charge", "true"),
        ("persist.vendor.battery.health.optimise", "true"),
        ("persist.vendor.battery.high.temp.protect", "true"),
        ("persist.vendor.smartchg", "1024"),
        ("persist.vendor.smart.bypass.plus", "0,20"),
        # Stock X6871 multi-level charging tier 3 (Hyper 45W -> init.charger.rc writes chgspeed_ctl "1:3")
        ("persist.sys.mutilelvel.charge", "3"),
        # Round 9: Balanced 8 GB RAM + zRAM LMKD tuning (stops aggressive thrashing_limit=10 launcher/app kills during gaming)
        ("ro.lmk.thrashing_limit", "30"),
        ("ro.lmk.thrashing_limit_decay", "25"),
        ("ro.lmk.psi_complete_stall_ms", "500"),
        ("ro.lmk.swap_free_low_percentage", "10"),
        ("ro.lmk.kill_heaviest_task", "true"),
        # Round 20: Match Stock X6871 900 ms idle timer (faster static-screen drop to 60 Hz -> cooler display
        # & better battery) + 800 ms touch timer; pin HyperOS animator threads to big/prime cores (4-7)
        ("ro.surface_flinger.set_idle_timer_ms", "900"),
        ("ro.surface_flinger.set_touch_timer_ms", "800"),
        ("ro.surface_flinger.set_display_power_timer_ms", "1000"),
        ("persist.sys.miui_animator_sched.bigcores", "4-7"),
        ("persist.sys.miui_animator_sched.big_prime_cores", "4-7"),
        # Round 22: Keep SurfaceFlinger + RenderEngine pinned to big/prime A78 cores (4-7) across
        # MI-SF setAffinity mode=0/1/2 (ARM64-verified in libmisurfaceflinger.so; stops CPU 0-3 demotion).
        ("ro.miui.affinity.sfui", "4-7"),
        ("ro.miui.affinity.sfuireset", "4-7"),
        ("ro.miui.affinity.sfre", "4-7"),
        ("ro.miui.affinity.gameisforground", "4-7"),
    ]:
        p_pr = set_prop(p_pr, k, v)
    out_pr = os.path.join(OUT_PROPS, "product_build.prop")
    open(out_pr, "w", encoding="utf-8", newline="\n").write("\n".join(p_pr) + "\n")
    out_map["product/etc/build.prop"] = out_pr

    # 4. vendor/build.prop
    p_vn = open(os.path.join(WORK_PROPS, "vendor_build.prop"), "r", encoding="utf-8").read().splitlines()
    # Remove exported_system_prop / system_mtk_boostfwk_version_prop keys from vendor/build.prop
    # (moved to product/etc/build.prop so init owns them cleanly under Enforcing)
    p_vn = remove_prop_keys(p_vn, {
        "persist.vendor.accelerate.charge",
        "persist.vendor.battery.health",
        "persist.vendor.night.charge",
        "persist.vendor.battery.health.optimise",
        "persist.vendor.battery.high.temp.protect",
        "persist.vendor.smartchg",
        "vendor.boostfwk.frameprefetcher",
        "vendor.debug.sf.cpupolicy.boost_early.uclamp_min",
        # Round 21: vendor_init is SELinux neverallow-blocked from setting validate_separate;
        # handled cleanly inside patched system_ext/lib64/libsurfaceflinger.so (0x4f0c84: mov w8, #1).
        "vendor.debug.sf.validate_separate",
    })
    for k, v in [
        ("ro.vendor.build.fingerprint", "Infinix/X6871-OP/Infinix-X6871:16/BP2A.250605.031.A3/301550050:user/release-keys"),
        ("ro.vendor.build.id", "BP2A.250605.031.A3"),
        ("ro.vendor.build.tags", "release-keys"),
        ("ro.vendor.build.type", "user"),
        ("ro.vendor.build.date", "Wed Oct 21 15:06:55 CST 2026"),
        ("ro.vendor.build.date.utc", "1792566415"),
        ("ro.vendor.build.version.incremental", "301550050"),
        ("ro.vendor.build.security_patch", "2026-11-05"),
        ("ro.product.board", "Infinix-X6871"),
        ("ro.product.first_api_level", "34"),
        ("ro.product.vendor.brand", "Infinix"),
        ("ro.product.vendor.manufacturer", "INFINIX"),
        ("ro.product.vendor.device", "Infinix-X6871"),
        ("ro.product.vendor.model", "Infinix X6871"),
        ("ro.product.vendor.name", "X6871-OP"),
        ("ro.product.vendor.marketname", "Infinix GT 20 Pro"),
        ("ro.surface_flinger.game_default_frame_rate_override", "0"),
        # Round 23/24: Stock X6871 max_frame_buffer_acquired_buffers=6 + pipelined 2-VSync 120/144 Hz
        # dynamic durations + threaded Vulkan RenderEngine (skiavkthreaded on Mali-G610 MC6 r54p1,
        # verified dTotal=+0/dHWC=+0/dGPU=+0 under 5x Control Center PassBlur + 144 Hz scroll).
        ("ro.hwui.use_vulkan", "true"),
        ("vendor.debug.sf.renderengine.backend", "skiavkthreaded"),
        ("ro.vendor.mi_sf.highfps_duration_enable", "true"),
        ("ro.vendor.mi_sf.144fps_duration_enable", "true"),
        ("vendor.debug.sf.dynamic_duration.switch", "1"),
        ("debug.sf.disable_backpressure", "1"),
        ("ro.surface_flinger.max_frame_buffer_acquired_buffers", "6"),
        ("vendor.debug.sf.cpupolicy", "1"),
        ("vendor.debug.sf.cpupolicy.boost_early", "1"),
        ("vendor.debug.sf.cpupolicy.boost_sr", "1"),
        ("debug.sf.hwc.min.duration", "2000000"),
        ("debug.sf.high_fps.hwc.min.duration", "2000000"),
        ("debug.sf.144_fps.hwc.min.duration", "2000000"),
        ("debug.sf.late.sf.duration", "15600000"),
        ("debug.sf.early.sf.duration", "15600000"),
        ("debug.sf.earlyGl.sf.duration", "15600000"),
        ("debug.sf.late.app.duration", "16600000"),
        ("debug.sf.early.app.duration", "16600000"),
        ("debug.sf.earlyGl.app.duration", "16600000"),
        ("vendor.debug.sf.dynamic_duration.sf.late", "14600000"),
        ("vendor.debug.sf.dynamic_duration.app.late", "18000000"),
        ("vendor.debug.sf.dynamic_duration.sf.early", "14600000"),
        ("vendor.debug.sf.dynamic_duration.app.early", "18000000"),
        ("vendor.debug.sf.dynamic_duration.sf.earlyGl", "14600000"),
        ("vendor.debug.sf.dynamic_duration.app.earlyGl", "18000000"),
        ("vendor.debug.sf.dynamic_duration.sf.decouple", "27600000"),
        ("vendor.debug.sf.dynamic_duration.app.decouple", "20000000"),
        ("vendor.debug.sf.dynamic_duration.sf.late.60", "15600000"),
        ("vendor.debug.sf.dynamic_duration.app.late.60", "16600000"),
        ("vendor.debug.sf.dynamic_duration.sf.early.60", "15600000"),
        ("vendor.debug.sf.dynamic_duration.app.early.60", "16600000"),
        ("vendor.debug.sf.dynamic_duration.sf.earlyGl.60", "15600000"),
        ("vendor.debug.sf.dynamic_duration.app.earlyGl.60", "16600000"),
        ("vendor.debug.sf.dynamic_duration.sf.late.90", "16100000"),
        ("vendor.debug.sf.dynamic_duration.app.late.90", "16600000"),
        ("vendor.debug.sf.dynamic_duration.sf.early.90", "16100000"),
        ("vendor.debug.sf.dynamic_duration.app.early.90", "16600000"),
        ("vendor.debug.sf.dynamic_duration.sf.earlyGl.90", "16100000"),
        ("vendor.debug.sf.dynamic_duration.app.earlyGl.90", "16600000"),
        ("vendor.debug.sf.dynamic_duration.sf.late.120", "12300000"),
        ("vendor.debug.sf.dynamic_duration.app.late.120", "11600000"),
        ("vendor.debug.sf.dynamic_duration.sf.early.120", "12300000"),
        ("vendor.debug.sf.dynamic_duration.app.early.120", "11600000"),
        ("vendor.debug.sf.dynamic_duration.sf.earlyGl.120", "12300000"),
        ("vendor.debug.sf.dynamic_duration.app.earlyGl.120", "11600000"),
        ("vendor.debug.sf.dynamic_duration.sf.late.144", "10500000"),
        ("vendor.debug.sf.dynamic_duration.app.late.144", "9800000"),
        ("vendor.debug.sf.dynamic_duration.sf.early.144", "10500000"),
        ("vendor.debug.sf.dynamic_duration.app.early.144", "9800000"),
        ("vendor.debug.sf.dynamic_duration.sf.earlyGl.144", "11500000"),
        ("vendor.debug.sf.dynamic_duration.app.earlyGl.144", "9800000"),
        # Enable MTK hardware Display/Game PQ/HDR/VPP interface & smooth backlight ramping
        ("ro.vendor.pq.mtk_disp_game_pq_support", "1"),
        ("ro.vendor.pq.disp_game_HDR_support", "1"),
        ("ro.vendor.pq.mtk_pq_interface_support", "1"),
        ("ro.vendor.pq.mtk_backlight_smooth_support", "1"),
        ("ro.vendor.media.video.vpp.support", "true"),
        ("ro.vendor.media.video.frc.support", "true"),
        ("persist.vendor.duraspeed.support", "0"),
        ("persist.vendor.duraspeed.app.on", "0"),
        ("persist.vendor.duraspeed.lowmemory.enable", "0"),
        # Round 13: Full Audio Suite - Dolby Atmos + native DTS Sound (via harmankardon slot in MiSound.apk
        # + system_server MiSoundEffect bridge to Stock libdtsaudioaidl.so) + Xiaomi Sound (real-time ARM64
        # DSP in libmisoundfx.so) + Independent 10-band GEQ + Surround/Vocal/BT/USB/EarAdj unlocks
        ("ro.vendor.audio.soundfx.type", "mi"),
        ("ro.vendor.audio.soundfx.usb", "true"),
        ("ro.vendor.audio.sfx.harmankardon", "true"),
        ("ro.vendor.audio.sfx.independentequalizer", "true"),
        ("ro.vendor.audio.geq.headset.only", "false"),
        ("ro.vendor.audio.misound.headset.only", "false"),
        ("ro.vendor.audio.scenario.headphone.only", "false"),
        ("ro.vendor.audio.sfx.scenario", "true"),
        ("ro.vendor.audio.scenario.support", "true"),
        ("ro.vendor.audio.vocal.support", "true"),
        ("ro.vendor.audio.surround.support", "true"),
        ("ro.vendor.audio.sfx.earadj", "true"),
        ("ro.vendor.audio.feature.customizedsound", "true"),
        ("ro.vendor.audio.bluetooth.support.misound", "true"),
        ("ro.vendor.audio.misound.bluetooth.enable", "true"),
        ("ro.vendor.audio.misound.bt.cust.enable", "true"),
        ("ro.vendor.audio.misound.bluetooth.disable", "false"),
        ("ro.vendor.audio.device.dbcom", "dolby_common"),
        ("ro.vendor.dolby.dax.version", "DAX3_3.6.0.12_r1"),
        ("ro.vendor.audio.dolby.dax.support", "true"),
        ("persist.vendor.audio.misound.disable", "false"),
        ("ro.audio.monitorRotation", "true"),
        ("ro.vendor.audio.spk.stereo", "true"),
        # Game Turbo Audio / Voice Changer v2 / Spatial Audio (bytecode-verified in SecurityCenter)
        ("ro.vendor.audio.voice.change.support", "true"),
        ("ro.vendor.audio.voice.change.version", "2"),
        ("ro.vendor.audio.voice.change.youme.support", "true"),
        ("ro.vendor.audio.game.effect", "true"),
        ("ro.vendor.audio.game.mode", "true"),
        ("ro.vendor.audio.game.spatialmode", "1"),
        ("persist.vendor.audio.fpsop.game.effect.switch", "true"),
        # Optical FOD (Goodix GW9578, loaded by vendor_init into vendor_xiaomi_public_prop / vendor_fingerprint_prop)
        ("ro.hardware.fp.fod", "true"),
        ("ro.hardware.fp.fod.touch.ctl.version", "2.0"),
        ("ro.hardware.fp.fod.location", "low"),
        ("ro.vendor.localhbm.enable", "false"),
        ("persist.vendor.sys.fp.fod.location.X_Y", "441,2082"),
        ("persist.vendor.sys.fp.fod.size.width_height", "198,198"),
        ("persist.vendor.sys.fp.vendor", "goodix_fod"),
        # Refresh Rate (60/120/144 Hz via DisplayModeDirector) & OLED panel type
        ("ro.vendor.fps.switch.default", "true"),
        ("ro.vendor.display.type", "oled"),
        # Game Turbo TouchFeature v5.0
        ("ro.vendor.touchfeature.type", "39"),
        ("persist.vendor.touchfeature.gameturbotool.version", "v5.0"),
        # Round 12: 5G NSA + SA capability (moved from product/etc/build.prop so vendor_init sets it;
        # labeled vendor_xiaomi_public_prop so radio/com.android.phone reads it under Enforcing)
        ("ro.vendor.radio.5g", "3"),
        # Round 9: Align vendor LMKD tuning with product/etc/build.prop for 8 GB gaming/multitasking stability
        ("ro.lmk.thrashing_limit", "30"),
        ("ro.lmk.thrashing_limit_decay", "25"),
        ("ro.lmk.psi_complete_stall_ms", "500"),
        ("ro.lmk.swap_free_low_percentage", "10"),
        ("ro.lmk.kill_heaviest_task", "true"),
    ]:
        p_vn = set_prop(p_vn, k, v)
    out_vn = os.path.join(OUT_PROPS, "vendor_build.prop")
    open(out_vn, "w", encoding="utf-8", newline="\n").write("\n".join(p_vn) + "\n")
    out_map["vendor/build.prop"] = out_vn

    # 5. odm/etc/build.prop
    p_odm = open(os.path.join(WORK_PROPS, "odm_build.prop"), "r", encoding="utf-8").read().splitlines()
    for k, v in [
        ("ro.odm.build.fingerprint", "Infinix/X6871-OP/Infinix-X6871:16/BP2A.250605.031.A3/301550050:user/release-keys"),
        ("ro.odm.build.id", "BP2A.250605.031.A3"),
        ("ro.odm.build.tags", "release-keys"),
        ("ro.odm.build.type", "user"),
        ("ro.odm.build.date", "Wed Oct 21 16:34:13 CST 2026"),
        ("ro.odm.build.date.utc", "1792571653"),
        ("ro.odm.build.version.incremental", "301550050"),
        ("ro.build.date", "Wed Oct 21 16:52:23 CST 2026"),
        ("ro.build.date.utc", "1792572743"),
        ("ro.product.board", "Infinix-X6871"),
        ("ro.product.odm.brand", "Infinix"),
        ("ro.product.odm.manufacturer", "INFINIX"),
        ("ro.product.odm.device", "Infinix-X6871"),
        ("ro.product.odm.model", "Infinix X6871"),
        ("ro.product.odm.name", "X6871-OP"),
        ("ro.product.odm.marketname", "Infinix GT 20 Pro"),
    ]:
        p_odm = set_prop(p_odm, k, v)
    out_odm = os.path.join(OUT_PROPS, "odm_build.prop")
    open(out_odm, "w", encoding="utf-8", newline="\n").write("\n".join(p_odm) + "\n")
    out_map["odm/etc/build.prop"] = out_odm

    print("Patched all 5 build.prop files cleanly.")
    return out_map


def esc_fc(path: str) -> str:
    # DNA *_file_contexts escapes '.', '+', '(', ')', '[', ']'
    return re.sub(r"([.+()\[\]])", r"\\\1", path)


def update_dna_configs(new_files_by_part: dict[str, list[tuple[str, bool, str, int, int, str]]]) -> dict[str, str]:
    """
    new_files_by_part[part] = list of (dna_rel_path, is_dir, selinux_label, uid, gid, mode_str)
    Returns map of dna_rel_config_path -> local_file_path
    """
    os.makedirs(OUT_CFG, exist_ok=True)
    out_map = {}

    prune_prefixes = set(DEBLOAT_DIRS + STALE_REMOVALS + [
        g[:-1] if g.endswith("*") else g for g in FSV_AND_OAT_GLOBS
    ])

    def should_prune(raw_path: str) -> bool:
        p = raw_path.lstrip("/")
        for pref in prune_prefixes:
            if pref.endswith("."):
                if p.startswith(pref):
                    return True
            elif p == pref or p.startswith(pref + "/"):
                return True
        return False

    for part in ["odm", "product", "system", "system_ext", "vendor"]:
        # 1. fs_config
        fs_in = open(os.path.join(WORK_CFG, f"{part}_fs_config"), "r", encoding="utf-8").read().splitlines()
        fs_kept = []
        seen_fs = set()
        for line in fs_in:
            if not line.strip():
                continue
            p = line.split()[0]
            if should_prune(p):
                continue
            fs_kept.append(line)
            seen_fs.add(p)
        for rel, is_dir, label, uid, gid, mode in new_files_by_part.get(part, []):
            if rel not in seen_fs:
                fs_kept.append(f"{rel} {uid} {gid} {mode}")
                seen_fs.add(rel)
        out_fs = os.path.join(OUT_CFG, f"{part}_fs_config")
        open(out_fs, "w", encoding="utf-8", newline="\n").write("\n".join(fs_kept) + "\n")
        out_map[f"config/{part}_fs_config"] = out_fs

        # 2. file_contexts
        fc_in = open(os.path.join(WORK_CFG, f"{part}_file_contexts"), "r", encoding="utf-8").read().splitlines()
        fc_kept = []
        seen_fc = set()
        for line in fc_in:
            if not line.strip():
                continue
            tok = line.split()[0]
            unesc = tok.replace("\\", "")
            if should_prune(unesc):
                continue
            fc_kept.append(line)
            seen_fc.add(tok)
        for rel, is_dir, label, uid, gid, mode in new_files_by_part.get(part, []):
            tok = "/" + esc_fc(rel)
            if tok not in seen_fc:
                fc_kept.append(f"{tok} {label}")
                seen_fc.add(tok)
        out_fc = os.path.join(OUT_CFG, f"{part}_file_contexts")
        open(out_fc, "w", encoding="utf-8", newline="\n").write("\n".join(fc_kept) + "\n")
        out_map[f"config/{part}_file_contexts"] = out_fc

    print("Updated all 10 DNA config/*_{file_contexts,fs_config} files cleanly.")
    return out_map


def collect_deployable_files():
    """Return list of (local_path, dna_rel_path, part, label, uid, gid, mode_str, is_exec)."""
    items = []
    for part in ["odm", "product", "system", "system_ext", "vendor"]:
        pdir = os.path.join(NEW_FIXES, part)
        if not os.path.isdir(pdir):
            continue
        for dp, dns, fns in os.walk(pdir):
            dns.sort()
            for fn in sorted(fns):
                full = os.path.join(dp, fn)
                rel = os.path.relpath(full, NEW_FIXES).replace("\\", "/")
                if rel.startswith("vendor/etc/selinux/x6871_"):
                    continue
                dna_rel = ("system/" + rel) if rel.startswith("system/") else rel
                # Determine exact label, uid, gid, mode
                uid, gid, mode, label = 0, 0, "0644", "u:object_r:system_file:s0"
                if dna_rel == "system/system/bin/init":
                    uid, gid, mode, label = 0, 2000, "0755", "u:object_r:init_exec:s0"
                elif dna_rel == "system/system/etc/task_profiles.json":
                    label = "u:object_r:task_profiles_file:s0"
                elif dna_rel == "system_ext/xbin/miuibooster":
                    uid, gid, mode, label = 0, 2000, "0755", "u:object_r:miuibooster_exec:s0"
                elif dna_rel.startswith("system_ext/lib64/") and dna_rel.endswith(".so"):
                    label = "u:object_r:system_lib_file:s0"
                elif part == "vendor":
                    if dna_rel.startswith("vendor/bin/hw/"):
                        uid, gid, mode = 0, 2000, "0755"
                        if "health-service" in dna_rel:
                            label = "u:object_r:hal_health_default_exec:s0"
                        elif "lights-service" in dna_rel:
                            label = "u:object_r:mtk_hal_light_exec:s0"
                        else:
                            label = "u:object_r:hal_allocator_default_exec:s0"
                    elif dna_rel.startswith("vendor/etc/"):
                        label = "u:object_r:vendor_configs_file:s0"
                    elif dna_rel.startswith("vendor/overlay/"):
                        label = "u:object_r:vendor_overlay_file:s0"
                    else:
                        label = "u:object_r:same_process_hal_file:s0" if "hwcomposer" in dna_rel else "u:object_r:vendor_file:s0"
                elif part == "odm":
                    label = "u:object_r:vendor_configs_file:s0"
                items.append((full, dna_rel, part, label, uid, gid, mode))
    return items


def main() -> int:
    deploy_items = collect_deployable_files()
    prop_map = patch_all_build_props()

    # Build directory + file entries per partition for DNA config/* updates
    cfg_entries = {}
    for full, dna_rel, part, label, uid, gid, mode in deploy_items:
        lst = cfg_entries.setdefault(part, [])
        # Walk parent dirs inside partition
        parts = dna_rel.split("/")
        for depth in range(2, len(parts)):
            drel = "/".join(parts[:depth])
            dlabel = "u:object_r:vendor_file:s0" if part in ("vendor", "odm") else "u:object_r:system_file:s0"
            if part in ("vendor", "odm") and drel.startswith(f"{part}/etc"):
                dlabel = "u:object_r:vendor_configs_file:s0"
            dgid = 2000 if part == "vendor" and drel in ("vendor/bin", "vendor/bin/hw", "vendor/etc", "vendor/etc/init", "vendor/etc/vintf", "vendor/etc/vintf/manifest") else 0
            lst.append((drel, True, dlabel, 0, dgid, "0755"))
        lst.append((dna_rel, False, label, uid, gid, mode))

    cfg_map = update_dna_configs(cfg_entries)

    # Query existing remote SHA-256 hashes so we only transfer changed/missing files (saves >1.4 GB USB push)
    # while still verifying ALL 100% of deploy_items end-to-end after extraction.
    pre_sh = "\n".join(f'sha256sum "{DNA_BASE}/{dr}" 2>/dev/null || true' for _, dr, *_ in deploy_items)
    pre_p = subprocess.run(adb_cmd("shell", "su", "-c", "sh"), input=pre_sh.encode(), capture_output=True, check=True)
    pre_hashes = {}
    for line in pre_p.stdout.decode("utf-8", "replace").splitlines():
        if DNA_BASE in line:
            parts = line.split()
            if len(parts) >= 2:
                pre_hashes[parts[1].replace(DNA_BASE + "/", "")] = parts[0]

    changed_items = []
    for item in deploy_items:
        full, dr = item[0], item[1]
        lh = hashlib.sha256(open(full, "rb").read()).hexdigest()
        if pre_hashes.get(dr) != lh:
            changed_items.append(item)
    print(f"Delta scan: {len(changed_items)}/{len(deploy_items)} fix files changed or missing; {len(deploy_items) - len(changed_items)} already identical in /data/DNA.")
    print(f"Building tar payload ({len(changed_items)} changed fix files + {len(prop_map)} build.props + {len(cfg_map)} DNA configs + 4 SELinux appends)...")
    with tarfile.open(TAR_PATH, "w") as tf:
        for full, dna_rel, part, label, uid, gid, mode in changed_items:
            ti = tf.gettarinfo(full, arcname=dna_rel)
            ti.uid = uid
            ti.gid = gid
            ti.uname = "root"
            ti.gname = "shell" if gid == 2000 else "root"
            ti.mode = int(mode, 8)
            with open(full, "rb") as f:
                tf.addfile(ti, f)
        for dna_rel, local_p in list(prop_map.items()) + list(cfg_map.items()):
            ti = tf.gettarinfo(local_p, arcname=dna_rel)
            ti.uid = 0
            ti.gid = 0
            ti.mode = 0o644
            with open(local_p, "rb") as f:
                tf.addfile(ti, f)
        for fn in [
            "x6871_vendor_sepolicy_append.cil",
            "x6871_vendor_service_contexts_append",
            "x6871_vendor_file_contexts_append",
            "x6871_vendor_property_contexts_append",
        ]:
            local_p = os.path.join(NEW_FIXES, "vendor", "etc", "selinux", fn)
            ti = tf.gettarinfo(local_p, arcname=f"_selinux_append/{fn}")
            ti.uid = 0
            ti.gid = 0
            ti.mode = 0o644
            with open(local_p, "rb") as f:
                tf.addfile(ti, f)

    tar_sz = os.path.getsize(TAR_PATH)
    print(f"Created {TAR_PATH} ({tar_sz / (1024*1024):.1f} MB). Pushing to device...")
    subprocess.run(adb_cmd("push", TAR_PATH, "/data/local/tmp/dna_payload.tar"), check=True)

    # Execute atomic staging + debloat + SELinux append + secilc verification on device!
    rm_list = " \\\n    ".join(f'"{DNA_BASE}/{p}"' for p in DEBLOAT_DIRS + STALE_REMOVALS)
    glob_rm_lines = "\n".join(f'rm -rf {DNA_BASE}/{g}' for g in FSV_AND_OAT_GLOBS)

    stage_sh = f"""
set -e
BASE="{DNA_BASE}"

echo "=== 1. Extract staged payload into $BASE ==="
tar -xpf /data/local/tmp/dna_payload.tar -C "$BASE" --no-same-owner

echo "=== 2. Normalize ownership and permissions ==="
chown 0:2000 "$BASE/system/system/bin/init"
chmod 0755 "$BASE/system/system/bin/init"
chown 0:2000 "$BASE/system_ext/xbin/miuibooster"
chmod 0755 "$BASE/system_ext/xbin/miuibooster"
for b in \
    android.hardware.health-service.example \
    android.hardware.lights-service.mediatek \
    vendor.xiaomi.hardware.displayfeature-service \
    vendor.xiaomi.hardware.fingerprintextension-service \
    vendor.xiaomi.hardware.micharge-service \
    vendor.xiaomi.hw.touchfeature-service; do
    chown 0:2000 "$BASE/vendor/bin/hw/$b"
    chmod 0755 "$BASE/vendor/bin/hw/$b"
done
chmod 0644 "$BASE/system/system/build.prop" "$BASE/system_ext/etc/build.prop" "$BASE/product/etc/build.prop" "$BASE/vendor/build.prop" "$BASE/odm/etc/build.prop"

echo "=== 3. Remove debloat apps, moved data-app, stale oat/, .fsv_meta, and precompiled_sepolicy ==="
rm -rf \\
    {rm_list}
{glob_rm_lines}

echo "=== 4. Idempotently replace X6871 Enforcing SELinux CIL and vendor_*_contexts ==="
SE="$BASE/vendor/etc/selinux"
AP="$BASE/_selinux_append"

# Strip any previous X6871 CIL block (either marked BEGIN_X6871 or earlier unmarked header) and append fresh
awk '/^; BEGIN_X6871_ENFORCING_CIL/ {{exit}} /^; ===+/ {{buf=$0; next}} buf != "" {{ if ($0 ~ /Infinix X6871/) {{exit}} else {{print buf; buf=""}} }} {{print}} END {{if (buf != "") print buf}}' "$SE/vendor_sepolicy.cil" > "$SE/vendor_sepolicy.cil.tmp"
cat "$AP/x6871_vendor_sepolicy_append.cil" >> "$SE/vendor_sepolicy.cil.tmp"
mv "$SE/vendor_sepolicy.cil.tmp" "$SE/vendor_sepolicy.cil"
echo "  Updated vendor_sepolicy.cil"

# vendor_service_contexts (idempotent replace)
awk '/^# BEGIN_X6871_ENFORCING_SERVICES/ {{exit}} /^vendor\\.xiaomi\\.hardware\\.displayfeature_aidl\\./ {{exit}} {{print}}' "$SE/vendor_service_contexts" > "$SE/vendor_service_contexts.tmp"
cat "$AP/x6871_vendor_service_contexts_append" >> "$SE/vendor_service_contexts.tmp"
mv "$SE/vendor_service_contexts.tmp" "$SE/vendor_service_contexts"
echo "  Updated vendor_service_contexts"

# vendor_file_contexts (idempotent)
if ! grep -Fq "touchfeature-service" "$SE/vendor_file_contexts"; then
    cat "$AP/x6871_vendor_file_contexts_append" >> "$SE/vendor_file_contexts"
    echo "  Appended vendor_file_contexts"
else
    echo "  vendor_file_contexts already patched"
fi

# Strip any previous X6871 property_contexts block and append fresh
awk '/^# BEGIN_X6871_ENFORCING_PROPS/ {{exit}} /^ro\\.vendor\\.touchfeature\\./ {{exit}} {{print}}' "$SE/vendor_property_contexts" > "$SE/vendor_property_contexts.tmp"
cat "$AP/x6871_vendor_property_contexts_append" >> "$SE/vendor_property_contexts.tmp"
mv "$SE/vendor_property_contexts.tmp" "$SE/vendor_property_contexts"
echo "  Updated vendor_property_contexts"

chmod 0644 "$SE/vendor_sepolicy.cil" "$SE/vendor_service_contexts" "$SE/vendor_file_contexts" "$SE/vendor_property_contexts"

echo "=== 4b. Verify zero duplicate property prefixes across ALL 5 *_property_contexts ==="
DUPS=$(awk '!/^[[:space:]]*#/ && NF >= 2 {{ mode = ($3 == "exact") ? "exact" : "prefix"; print mode ":" $1 }}' \\
    "$BASE/system/system/etc/selinux/plat_property_contexts" \\
    "$BASE/system_ext/etc/selinux/system_ext_property_contexts" \\
    "$BASE/product/etc/selinux/product_property_contexts" \\
    "$SE/vendor_property_contexts" \\
    "$BASE/odm/etc/selinux/odm_property_contexts" | sort | uniq -d)
if [ -n "$DUPS" ]; then
    echo "ERROR: Duplicate property prefixes found across merged property_contexts:"
    echo "$DUPS"
    exit 1
fi
echo "  5-file merged property_contexts duplicate check: PASS (0 duplicates)"

echo "=== 4c. Verify zero duplicate X6871 service names across merged *_service_contexts ==="
for svc in $(awk '!/^[[:space:]]*#/ && NF >= 2 {{ print $1 }}' "$AP/x6871_vendor_service_contexts_append"); do
    cnt=$(awk -v s="$svc" '!/^[[:space:]]*#/ && $1 == s {{c++}} END {{print c+0}}' \\
        "$BASE/system/system/etc/selinux/plat_service_contexts" \\
        "$BASE/system_ext/etc/selinux/system_ext_service_contexts" \\
        "$BASE/product/etc/selinux/product_service_contexts" \\
        "$SE/vendor_service_contexts" 2>/dev/null)
    if [ "$cnt" -ne 1 ]; then
        echo "ERROR: Service $svc appears $cnt times across merged service_contexts (expected 1)"
        exit 1
    fi
done
echo "  Merged X6871 service_contexts check: PASS (all unique, count=1)"
rm -rf "$AP"

echo "=== 5. Validate final DNA SELinux policy with /system/bin/secilc ==="
/system/bin/secilc -m -M true -G -N -c 33 \\
    "$BASE/system/system/etc/selinux/plat_sepolicy.cil" \\
    "$BASE/system/system/etc/selinux/plat_sepolicy_genfs_202504.cil" \\
    "$BASE/system/system/etc/selinux/mapping/202504.cil" \\
    "$BASE/system_ext/etc/selinux/system_ext_sepolicy.cil" \\
    "$BASE/system_ext/etc/selinux/mapping/202504.cil" \\
    "$BASE/product/etc/selinux/product_sepolicy.cil" \\
    "$BASE/product/etc/selinux/mapping/202504.cil" \\
    "$BASE/vendor/etc/selinux/plat_pub_versioned.cil" \\
    "$BASE/vendor/etc/selinux/vendor_sepolicy.cil" \\
    "$BASE/odm/etc/selinux/odm_sepolicy.cil" \\
    -o /data/local/tmp/dna_final_sepolicy.bin -f /dev/null
ls -la /data/local/tmp/dna_final_sepolicy.bin
rm -f /data/local/tmp/dna_final_sepolicy.bin /data/local/tmp/dna_payload.tar
echo "STAGE_COMPLETE=1"
"""
    p = subprocess.run(adb_cmd("shell", "su", "-c", "sh"), input=stage_sh.encode(), capture_output=True)
    print(p.stdout.decode("utf-8", "replace"))
    if p.stderr:
        print("STDERR:", p.stderr.decode("utf-8", "replace"))
    if p.returncode != 0 or "STAGE_COMPLETE=1" not in p.stdout.decode("utf-8", "replace"):
        print("STAGING FAILED!")
        return 1

    # 6. End-to-end SHA-256 verification of all staged files + debloat + stale oat check
    print(f"=== 6. Verifying SHA-256 of ALL {len(deploy_items)} staged files in /data/DNA ===")
    check_sh = "\n".join(f'sha256sum "{DNA_BASE}/{dr}"' for _, dr, *_ in deploy_items)
    check_sh += "\necho '--- DEBLOAT CHECK ---'\n"
    for d in DEBLOAT_DIRS + STALE_REMOVALS:
        check_sh += f'[ -e "{DNA_BASE}/{d}" ] && echo "STILL_EXISTS: {d}" || true\n'
    check_sh += "echo '--- VERIFY_DONE ---'\n"

    vp = subprocess.run(adb_cmd("shell", "su", "-c", "sh"), input=check_sh.encode(), capture_output=True, check=True)
    vout = vp.stdout.decode("utf-8", "replace")
    remote_hashes = {}
    still_exists = []
    for line in vout.splitlines():
        if line.startswith("STILL_EXISTS:"):
            still_exists.append(line)
        elif DNA_BASE in line:
            parts = line.split()
            if len(parts) >= 2:
                remote_hashes[parts[1].replace(DNA_BASE + "/", "")] = parts[0]

    mismatches = 0
    for full, dr, *_ in deploy_items:
        lh = hashlib.sha256(open(full, "rb").read()).hexdigest()
        rh = remote_hashes.get(dr)
        if lh != rh:
            print(f"  MISMATCH: {dr} local={lh} remote={rh}")
            mismatches += 1
    print(f"SHA-256 Verified: {len(deploy_items) - mismatches}/{len(deploy_items)} EXACT MATCH, {len(still_exists)} leftover removals.")
    if still_exists:
        for s in still_exists:
            print(" ", s)
    os.remove(TAR_PATH)
    return 0 if (mismatches == 0 and not still_exists) else 1


if __name__ == "__main__":
    raise SystemExit(main())
