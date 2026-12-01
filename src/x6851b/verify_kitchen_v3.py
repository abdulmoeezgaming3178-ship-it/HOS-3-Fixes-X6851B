#!/usr/bin/env python3
"""
verify_kitchen_v3.py - Final audit & polish on /data/DNA/DNA_hos3/:
  1. Update marketname / model / net.bt.name in SAR nested build.props (system/mi_ext, system/odm, system/odm_dlkm, system/vendor_dlkm)
  2. Restore clean root:root 0755 on partition roots & newly copied dirs, clean /data/local/tmp/kitchen_stage_v3
  3. Run secilc across all 4 SELinux CIL files (must exit 0)
  4. Verify all critical patched binaries, merged MIUI apps, config entries, and build.prop values
"""
import subprocess
import sys

sh = r"""
set -e
K="/data/DNA/DNA_hos3"
NEW_NAME="Infinix Note 40 Pro+ 5G"

echo "=== 1. UPDATE ALL NESTED SAR *.prop FILES FOR MARKETNAME & MODEL ==="
for bp in $(find "$K" -maxdepth 5 -name "*.prop" -type f); do
  if grep -qE '^(ro\.product(\.[a-z0-9_]+)?\.(marketname|model)|net\.bt\.name)=' "$bp"; then
    sed -i -E "s|^(ro\.product(\.[a-z0-9_]+)?\.marketname)=.*|\1=$NEW_NAME|g" "$bp"
    sed -i -E "s|^(ro\.product(\.[a-z0-9_]+)?\.model)=.*|\1=$NEW_NAME|g" "$bp"
    sed -i -E "s|^(net\.bt\.name)=.*|\1=$NEW_NAME|g" "$bp"
    tr -d '\r' < "$bp" > "${bp}.tmp" && mv -f "${bp}.tmp" "$bp"
    echo "  updated: ${bp#$K/}"
  fi
done

echo "=== 2. CHECK ALL REMAINING MARKETNAME / MODEL / BT PROPS ==="
for bp in $(find "$K" -maxdepth 5 -name "*.prop" -type f); do
  grep -H -E '^(ro\.product(\.[a-z0-9_]+)?\.(marketname|model)|net\.bt\.name)=' "$bp" 2>/dev/null || true
done | sort

echo "=== 3. CHECK NO ACCIDENTAL SOC/DEVICE PROP CORRUPTION ==="
for bp in "$K/system/system/build.prop" "$K/product/etc/build.prop" "$K/vendor/build.prop"; do
  [ -f "$bp" ] && grep -H -E '^(ro\.product(\.[a-z0-9_]+)?\.(device|name)|ro\.(vendor\.)?soc\.model)=' "$bp" || true
done

echo "=== 4. RESTORE CLEAN PERMS ON PARTITION ROOTS & CLEAN TMP ==="
for d in "$K/product" "$K/system" "$K/system/system" "$K/system_ext" "$K/vendor"; do
  [ -d "$d" ] && chown root:root "$d" && chmod 0755 "$d"
done
rm -rf /data/local/tmp/kitchen_stage_v3

echo "=== 5. VERIFY MERGED MIUI APPS & PERMISSIONS ==="
for p in \
  product/priv-app/MiuiCamera/MiuiCamera.apk \
  product/priv-app/InCallUI/InCallUI.apk \
  product/priv-app/MIUIContactsTGlobal/MIUIContactsTGlobal.apk \
  product/priv-app/MiuiMmsGlobal/MiuiMmsGlobal.apk \
  product/priv-app/MIUIYellowPageGlobal/MIUIYellowPageGlobal.apk \
  product/priv-app/MIUIGlobalMinusScreenWidget/MIUIGlobalMinusScreenWidget.apk \
  product/priv-app/MiuiCalendarGlobal/MiuiCalendarGlobal.apk \
  product/priv-app/MIUIVideoPlayer/MIUIVideoPlayer.apk \
  product/priv-app/AppFinder/AppFinder.apk \
  product/app/MIUICompassGlobal/MIUICompassGlobal.apk \
  product/app/MIUISoundRecorderTargetSdk30Global/MIUISoundRecorderTargetSdk30Global.apk \
  product/app/MiuiScanner/MiuiScanner.apk \
  product/app/MIDrop/MIDrop.apk \
  product/overlay/MiuiStkResOverlay.apk \
  product/overlay/MiuiTelephonyResCustOverlay.apk \
  product/etc/permissions/privapp-permissions-miext.xml \
  product/etc/permissions/system_launcher_private_permission.xml \
  product/etc/permissions/privapp-permissions-miui-comms.xml \
  product/etc/permissions/privapp-permissions-miui-widgets.xml \
  product/etc/device_features/Infinix-X6851B.xml \
  product/media/wallpaper/sysui_editor_wallpaper_group/enable_video_depth \
  vendor/lib64/soundfx/libmisoundfx.so \
  vendor/lib64/libmtkcam_pipelinemodel_session.so \
  vendor/lib64/mt6855/libmtkcam_pipelinemodel_session.so \
  vendor/etc/audio_effects.xml \
  vendor/etc/audio_param/PlaybackVolAna_AudioParam.xml \
  vendor/etc/powercontable.xml \
  vendor/etc/powerscntbl.xml \
  vendor/etc/init/hw/init.cgroup.rc \
  vendor/etc/media_codecs_c2.xml \
  vendor/overlay/FrameworkResOverlay/FrameworkResOverlay.apk \
  vendor/bin/hw/android.hardware.lights-service.mediatek \
  vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service \
  vendor/bin/hw/vendor.xiaomi.hardware.fingerprintextension-service \
  system_ext/framework/miui-wifi-service.jar \
  system_ext/etc/perfinit_bdsize_zram.conf
do
  if [ -f "$K/$p" ]; then
    sz=$(stat -c %s "$K/$p")
    echo "  OK  ($sz B) $p"
  else
    echo "  MISSING! $p"
    exit 1
  fi
done

echo "=== 6. CHECK NO STALE MiuiCamera OAT / DM / FSV_META & CAMERA HAL SYMLINK ==="
ls -la "$K/product/priv-app/MiuiCamera/"
ls -la "$K/vendor/lib64/libmtkcam_pipelinemodel_session.so" "$K/vendor/lib64/mt6855/libmtkcam_pipelinemodel_session.so"
sha256sum "$K/vendor/lib64/mt6855/libmtkcam_pipelinemodel_session.so"

echo "=== 7. SECILC POLICY COMPILE TEST ==="
PLAT_VER=$(cat "$K/vendor/etc/selinux/plat_sepolicy_vers.txt" 2>/dev/null || echo "31.0")
echo "PLAT_VER=$PLAT_VER"
SECILC_BIN=$(command -v secilc || echo "/system/bin/secilc")
if [ -x "$SECILC_BIN" ]; then
  "$SECILC_BIN" -m -M true -G -N -c 33 \
    "$K/system/system/etc/selinux/plat_sepolicy.cil" \
    "$K/system/system/etc/selinux/mapping/${PLAT_VER}.cil" \
    "$K/system_ext/etc/selinux/system_ext_sepolicy.cil" \
    "$K/system_ext/etc/selinux/mapping/${PLAT_VER}.cil" \
    "$K/product/etc/selinux/product_sepolicy.cil" \
    "$K/vendor/etc/selinux/plat_pub_versioned.cil" \
    "$K/vendor/etc/selinux/vendor_sepolicy.cil" \
    -o /data/local/tmp/test_sepolicy.bin -f /dev/null
  echo "SECILC_RC=$?"
  rm -f /data/local/tmp/test_sepolicy.bin /data/local/tmp/x6851b_secilc_test.bin
else
  echo "secilc binary not found"
fi

echo "=== 8. CHECK MERGED PRODUCT CONFIG ENTRIES & LINE COUNTS ==="
grep -E "MIUIContactsTGlobal|InCallUI|MiuiMmsGlobal|MiuiStkResOverlay|MIUICompassGlobal" "$K/config/product_fs_config" "$K/config/product_file_contexts" | head -n 20
for c in product_fs_config product_file_contexts vendor_fs_config vendor_file_contexts system_fs_config system_file_contexts system_ext_fs_config system_ext_file_contexts; do
  [ -f "$K/config/$c" ] && echo "  $c: $(wc -l < "$K/config/$c") lines"
done
echo "=== AUDIT COMPLETE ==="
"""

p = subprocess.run(["adb", "shell", "su"], input=sh, text=True, capture_output=True)
print(p.stdout)
if p.stderr:
    print("STDERR:", p.stderr)
sys.exit(p.returncode)
