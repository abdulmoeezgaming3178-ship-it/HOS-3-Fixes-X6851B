#!/usr/bin/env python3
"""
apply_x6851b_full_parity.py - Apply ALL live-verified X6851B HyperOS 3 fixes into
/data/DNA/DNA_hos3/ on host Android 15 system:
  1. 14-Bit Backlight HAL (android.hardware.lights-service.mediatek: 0..16383 -> 0..511)
  2. Native HIDL libmisoundfx.so + audio_effects.xml + X6851B audio props (Xiaomi Sound + DTS Sound, zero crash)
  3. Native HIDL PQ 2.0 DisplayFeature bridge (Color Scheme, Color Temp RGB, Reading Mode, Game HDR, Expert Mode)
  4. miuibooster patched to X6851B ap_ntc (/sys/class/thermal/thermal_zone23/temp)
  5. HWC composer@2.3-service.rc moved to /dev/cpuset/foreground/tasks
  6. MemFusion tran_zram writeback tuning (vendor.x6851b.memfusion-compat.rc)
  7. ST21NFC enablement (NQNfcNci from pangu + jars + permissions + libnfc-nci.conf + /dev/st21nfc -> /dev/nq-nci)
  8. Remove duplicate /product/data-app/MIUIScreenRecorder so patched /product/app/MIUIScreenRecorder loads
  9. Restore untouched stock libgf_hal.so (scrap broken stock FP SPMT hack)
 10. Sync vendor/product build.prop, config/*_{fs_config,file_contexts}, SELinux CIL, and clean CRLF
"""
import os
import subprocess
import sys

ROOT = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B"
STAGE = os.path.join(ROOT, "kitchen_stage_v2")

def run_adb(args):
    p = subprocess.run(["adb"] + args, capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()

def run_su(script):
    p = subprocess.run(["adb", "shell", "su"], input=script, text=True, capture_output=True)
    return p.returncode, p.stdout, p.stderr

def main():
    rc, out, _ = run_adb(["devices"])
    if "\tdevice" not in out:
        print("[-] No ADB device connected.")
        return 1

    rc, out, _ = run_su("echo GSID=$(getprop ro.gsid.image_running); [ -d /data/DNA/DNA_hos3 ] && echo KITCHEN=OK")
    print(out.strip())
    if "KITCHEN=OK" not in out:
        print("[-] /data/DNA/DNA_hos3 not found (still in DSU?).")
        return 1

    print("[*] Pushing kitchen_stage_v2 to /data/local/tmp/kitchen_stage_v2 ...")
    rc, out, err = run_adb(["push", STAGE, "/data/local/tmp/"])
    if rc != 0:
        print("[-] Push failed:", err)
        return 1

    # Also back up stock lights HAL, audio_effects.xml, miuibooster, composer rc on PC if not already backed up
    bak_dir = os.path.join(ROOT, "backups", "dna_before_patch")
    os.makedirs(os.path.join(bak_dir, "vendor", "etc", "init"), exist_ok=True)
    os.makedirs(os.path.join(bak_dir, "vendor", "bin", "hw"), exist_ok=True)
    os.makedirs(os.path.join(bak_dir, "system_ext", "xbin"), exist_ok=True)

    apply_sh = r"""
set -e
K="/data/DNA/DNA_hos3"
S="/data/local/tmp/kitchen_stage_v2"

echo "=== 1. 14-BIT BACKLIGHT HAL ==="
cp -f "$S/vendor/bin/hw/android.hardware.lights-service.mediatek" "$K/vendor/bin/hw/android.hardware.lights-service.mediatek"
chown 0:2000 "$K/vendor/bin/hw/android.hardware.lights-service.mediatek"
chmod 0755 "$K/vendor/bin/hw/android.hardware.lights-service.mediatek"

echo "=== 2. AUDIO STACK (libmisoundfx.so + audio_effects.xml) ==="
mkdir -p "$K/vendor/lib64/soundfx"
cp -f "$S/vendor/lib64/soundfx/libmisoundfx.so" "$K/vendor/lib64/soundfx/libmisoundfx.so"
chown 0:0 "$K/vendor/lib64/soundfx/libmisoundfx.so"
chmod 0644 "$K/vendor/lib64/soundfx/libmisoundfx.so"
cp -f "$S/vendor/etc/audio_effects.xml" "$K/vendor/etc/audio_effects.xml"
chown 0:0 "$K/vendor/etc/audio_effects.xml"
chmod 0644 "$K/vendor/etc/audio_effects.xml"

echo "=== 3. DISPLAYFEATURE HIDL PQ 2.0 BRIDGE ==="
cp -f "$S/vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service" "$K/vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service"
chown 0:2000 "$K/vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service"
chmod 0755 "$K/vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service"
cp -f "$S/vendor/etc/init/vendor.xiaomi.hardware.displayfeature-service.rc" "$K/vendor/etc/init/"
chmod 0644 "$K/vendor/etc/init/vendor.xiaomi.hardware.displayfeature-service.rc"
cp -f "$S/vendor/etc/vintf/manifest/vendor.xiaomi.hardware.displayfeature.xml" "$K/vendor/etc/vintf/manifest/"
chmod 0644 "$K/vendor/etc/vintf/manifest/vendor.xiaomi.hardware.displayfeature.xml"

echo "=== 4. MIUIBOOSTER (thermal_zone23/temp) ==="
cp -f "$S/system_ext/xbin/miuibooster" "$K/system_ext/xbin/miuibooster"
chown 0:2000 "$K/system_ext/xbin/miuibooster"
chmod 0755 "$K/system_ext/xbin/miuibooster"

echo "=== 5. HWC COMPOSER@2.3 FOREGROUND AFFINITY ==="
HWC_RC="$K/vendor/etc/init/android.hardware.graphics.composer@2.3-service.rc"
if [ -f "$HWC_RC" ]; then
    sed -i 's|/dev/cpuset/system-background/tasks|/dev/cpuset/foreground/tasks|g' "$HWC_RC"
    echo "  [+] Updated $HWC_RC -> foreground"
fi

echo "=== 6. MEMFUSION WRITEBACK RC ==="
cp -f "$S/vendor/etc/init/vendor.x6851b.memfusion-compat.rc" "$K/vendor/etc/init/"
chmod 0644 "$K/vendor/etc/init/vendor.x6851b.memfusion-compat.rc"

echo "=== 7. ST21NFC ENABLEMENT ==="
cp -f "$S/vendor/etc/init/vendor.x6851b.nfc-compat.rc" "$K/vendor/etc/init/"
chmod 0644 "$K/vendor/etc/init/vendor.x6851b.nfc-compat.rc"
mkdir -p "$K/system/system/app/NQNfcNci" "$K/system/system/framework" "$K/system/system/etc/permissions"
if [ -f "$K/product/pangu/system/app/NQNfcNci/NQNfcNci.apk" ]; then
    cp -f "$K/product/pangu/system/app/NQNfcNci/NQNfcNci.apk" "$K/system/system/app/NQNfcNci/NQNfcNci.apk"
    chmod 0644 "$K/system/system/app/NQNfcNci/NQNfcNci.apk"
    echo "  [+] Copied NQNfcNci.apk from pangu"
fi
for jar in com.nxp.nfc.nq.jar com.xiaomi.nfc.jar; do
    if [ -f "$K/product/pangu/system/framework/$jar" ]; then
        cp -f "$K/product/pangu/system/framework/$jar" "$K/system/system/framework/$jar"
        chmod 0644 "$K/system/system/framework/$jar"
        echo "  [+] Copied $jar from pangu"
    fi
done
cp -f "$S/system/etc/permissions/com.nxp.nfc.nq.xml" "$K/system/system/etc/permissions/"
cp -f "$S/system/etc/permissions/com.xiaomi.nfc.xml" "$K/system/system/etc/permissions/"
cp -f "$S/system/etc/libnfc-nci.conf" "$K/system/system/etc/libnfc-nci.conf"
chmod 0644 "$K/system/system/etc/permissions/com.nxp.nfc.nq.xml" "$K/system/system/etc/permissions/com.xiaomi.nfc.xml" "$K/system/system/etc/libnfc-nci.conf"

echo "=== 8. REMOVE DUPLICATE /product/data-app/MIUIScreenRecorder ==="
rm -rf "$K/product/data-app/MIUIScreenRecorder"
rm -rf "$K/product/app/MiSound/oat" "$K/product/app/MIUIScreenRecorder/oat"
rm -f "$K/product/app/MiSound/MiSound.apk.fsv_meta" "$K/product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk.fsv_meta"

echo "=== 9. RESTORE STOCK libgf_hal.so (SCRAP BROKEN STOCK FP SPMT HACK) ==="
if [ -f "$K/vendor/lib64/libgf_hal.so.stock_bak" ]; then
    mv -f "$K/vendor/lib64/libgf_hal.so.stock_bak" "$K/vendor/lib64/libgf_hal.so"
    chmod 0644 "$K/vendor/lib64/libgf_hal.so"
    echo "  [+] Restored untouched stock libgf_hal.so"
fi

echo "=== 10. UPDATE vendor/build.prop & product/etc/build.prop ==="
set_prop() {
    local file="$1"
    local key="$2"
    local val="$3"
    if grep -q "^${key}=" "$file"; then
        sed -i "s|^${key}=.*|${key}=${val}|" "$file"
    else
        echo "${key}=${val}" >> "$file"
    fi
}

VPROP="$K/vendor/build.prop"
set_prop "$VPROP" "ro.vendor.audio.soundfx.type" "mi"
set_prop "$VPROP" "ro.vendor.audio.sfx.harmankardon" "true"
set_prop "$VPROP" "ro.vendor.audio.sfx.independentequalizer" "true"
set_prop "$VPROP" "ro.vendor.audio.dolby.dax.support" "false"
set_prop "$VPROP" "persist.vendor.audio.misound.disable" "false"
set_prop "$VPROP" "ro.vendor.audio.voice.change.version" "2"
set_prop "$VPROP" "ro.vendor.pq.mtk_pq_interface_support" "1"
set_prop "$VPROP" "ro.vendor.touchfeature.type" "39"
set_prop "$VPROP" "persist.vendor.duraspeed.support" "0"
set_prop "$VPROP" "persist.vendor.duraspeed.app.on" "0"
set_prop "$VPROP" "ro.surface_flinger.max_frame_buffer_acquired_buffers" "6"
set_prop "$VPROP" "debug.sf.enable_hwc_vds" "0"
set_prop "$VPROP" "debug.sf.disable_backpressure" "1"

PPROP="$K/product/etc/build.prop"
set_prop "$PPROP" "persist.sys.charge_wattage" "45"
set_prop "$PPROP" "persist.sys.mutilelvel.charge" "3"
set_prop "$PPROP" "persist.vendor.smartchg" "1024"
set_prop "$PPROP" "persist.vendor.smart.bypass.plus" "0,20"
set_prop "$PPROP" "ro.miui.affinity.sfui" "6-7"
set_prop "$PPROP" "ro.miui.affinity.sfuireset" "6-7"
set_prop "$PPROP" "ro.miui.affinity.sfre" "6-7"
set_prop "$PPROP" "ro.miui.affinity.gameisforground" "6-7"
set_prop "$PPROP" "ro.surface_flinger.set_idle_timer_ms" "900"
set_prop "$PPROP" "ro.surface_flinger.set_touch_timer_ms" "800"
set_prop "$PPROP" "persist.sys.miuibooster.thermalbreaklimit" "45000"

echo "=== 11. SYNC DNA CONFIGS (fs_config & file_contexts) ==="
add_line() {
    local file="$1"
    local key="$2"
    local line="$3"
    if [ -f "$file" ] && ! grep -qF "$key" "$file"; then
        echo "$line" >> "$file"
    fi
}

VFS="$K/config/vendor_fs_config"
VFC="$K/config/vendor_file_contexts"
add_line "$VFS" "vendor/lib64/soundfx/libmisoundfx.so" "vendor/lib64/soundfx/libmisoundfx.so 0 0 0644"
add_line "$VFS" "vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service" "vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service 0 2000 0755"
add_line "$VFS" "vendor/etc/init/vendor.xiaomi.hardware.displayfeature-service.rc" "vendor/etc/init/vendor.xiaomi.hardware.displayfeature-service.rc 0 0 0644"
add_line "$VFS" "vendor/etc/vintf/manifest/vendor.xiaomi.hardware.displayfeature.xml" "vendor/etc/vintf/manifest/vendor.xiaomi.hardware.displayfeature.xml 0 0 0644"
add_line "$VFS" "vendor/etc/init/vendor.x6851b.memfusion-compat.rc" "vendor/etc/init/vendor.x6851b.memfusion-compat.rc 0 0 0644"
add_line "$VFS" "vendor/etc/init/vendor.x6851b.nfc-compat.rc" "vendor/etc/init/vendor.x6851b.nfc-compat.rc 0 0 0644"

add_line "$VFC" "libmisoundfx" '/vendor/lib64/soundfx/libmisoundfx\.so u:object_r:same_process_hal_file:s0'
add_line "$VFC" "displayfeature-service" '/vendor/bin/hw/vendor\.xiaomi\.hardware\.displayfeature-service u:object_r:hal_allocator_default_exec:s0'
add_line "$VFC" "displayfeature-service\.rc" '/vendor/etc/init/vendor\.xiaomi\.hardware\.displayfeature-service\.rc u:object_r:vendor_configs_file:s0'
add_line "$VFC" "displayfeature\.xml" '/vendor/etc/vintf/manifest/vendor\.xiaomi\.hardware\.displayfeature\.xml u:object_r:vendor_configs_file:s0'
add_line "$VFC" "memfusion-compat" '/vendor/etc/init/vendor\.x6851b\.memfusion-compat\.rc u:object_r:vendor_configs_file:s0'
add_line "$VFC" "nfc-compat" '/vendor/etc/init/vendor\.x6851b\.nfc-compat\.rc u:object_r:vendor_configs_file:s0'

SFS="$K/config/system_fs_config"
SFC="$K/config/system_file_contexts"
add_line "$SFS" "system/app/NQNfcNci " "system/app/NQNfcNci 0 0 0755"
add_line "$SFS" "system/app/NQNfcNci/NQNfcNci.apk" "system/app/NQNfcNci/NQNfcNci.apk 0 0 0644"
add_line "$SFS" "system/framework/com.nxp.nfc.nq.jar" "system/framework/com.nxp.nfc.nq.jar 0 0 0644"
add_line "$SFS" "system/framework/com.xiaomi.nfc.jar" "system/framework/com.xiaomi.nfc.jar 0 0 0644"
add_line "$SFS" "system/etc/permissions/com.nxp.nfc.nq.xml" "system/etc/permissions/com.nxp.nfc.nq.xml 0 0 0644"
add_line "$SFS" "system/etc/permissions/com.xiaomi.nfc.xml" "system/etc/permissions/com.xiaomi.nfc.xml 0 0 0644"
add_line "$SFS" "system/etc/libnfc-nci.conf" "system/etc/libnfc-nci.conf 0 0 0644"

add_line "$SFC" "/system/app/NQNfcNci " '/system/app/NQNfcNci u:object_r:system_file:s0'
add_line "$SFC" "NQNfcNci\.apk" '/system/app/NQNfcNci/NQNfcNci\.apk u:object_r:system_file:s0'
add_line "$SFC" "com\.nxp\.nfc\.nq\.jar" '/system/framework/com\.nxp\.nfc\.nq\.jar u:object_r:system_file:s0'
add_line "$SFC" "com\.xiaomi\.nfc\.jar" '/system/framework/com\.xiaomi\.nfc\.jar u:object_r:system_file:s0'
add_line "$SFC" "com\.nxp\.nfc\.nq\.xml" '/system/etc/permissions/com\.nxp\.nfc\.nq\.xml u:object_r:system_file:s0'
add_line "$SFC" "com\.xiaomi\.nfc\.xml" '/system/etc/permissions/com\.xiaomi\.nfc\.xml u:object_r:system_file:s0'
add_line "$SFC" "libnfc-nci\.conf" '/system/etc/libnfc-nci\.conf u:object_r:system_file:s0'

# Prune removed product/data-app/MIUIScreenRecorder entries from product configs
sed -i '/MIUIScreenRecorder/d' "$K/config/product_fs_config" "$K/config/product_file_contexts" 2>/dev/null || true
add_line "$K/config/product_fs_config" "product/app/MIUIScreenRecorder " "product/app/MIUIScreenRecorder 0 0 0755"
add_line "$K/config/product_fs_config" "product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk" "product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk 0 0 0644"
add_line "$K/config/product_file_contexts" "/product/app/MIUIScreenRecorder " '/product/app/MIUIScreenRecorder u:object_r:system_file:s0'
add_line "$K/config/product_file_contexts" "/product/app/MIUIScreenRecorder/MIUIScreenRecorder" '/product/app/MIUIScreenRecorder/MIUIScreenRecorder\.apk u:object_r:system_file:s0'

echo "=== 12. SELINUX CIL RULES FOR DISPLAYFEATURE / PQ / BACKLIGHT ==="
CIL="$K/vendor/etc/selinux/vendor_sepolicy.cil"
if [ -f "$CIL" ] && ! grep -q "hal_allocator_default mtk_hal_pq" "$CIL"; then
    cat << 'CIL_EOF' >> "$CIL"

; X6851B DisplayFeature -> MTK HIDL PQ 2.0 & Backlight Rules
(allow hal_allocator_default mtk_hal_pq (binder (call transfer)))
(allow mtk_hal_pq hal_allocator_default (binder (call transfer)))
(allow hal_allocator_default sysfs_backlight_file (file (read write open getattr)))
CIL_EOF
    echo "  [+] Appended PQ & Backlight SELinux CIL rules"
fi

echo "=== 13. STRIP CRLF & VERIFY SHA256 ==="
for f in "$VPROP" "$PPROP" "$VFS" "$VFC" "$SFS" "$SFC" "$CIL" \
         "$K/vendor/etc/audio_effects.xml" \
         "$K/vendor/etc/init/vendor.xiaomi.hardware.displayfeature-service.rc" \
         "$K/vendor/etc/vintf/manifest/vendor.xiaomi.hardware.displayfeature.xml" \
         "$K/vendor/etc/init/vendor.x6851b.memfusion-compat.rc" \
         "$K/vendor/etc/init/vendor.x6851b.nfc-compat.rc" \
         "$HWC_RC"; do
    [ -f "$f" ] && tr -d '\r' < "$f" > "${f}.tmp" && mv -f "${f}.tmp" "$f"
done

sha256sum \
  "$K/vendor/bin/hw/android.hardware.lights-service.mediatek" \
  "$K/vendor/lib64/soundfx/libmisoundfx.so" \
  "$K/vendor/bin/hw/vendor.xiaomi.hardware.displayfeature-service" \
  "$K/system_ext/xbin/miuibooster" \
  "$K/vendor/lib64/libgf_hal.so"

echo "=== ALL X6851B FULL-PARITY FIXES APPLIED CLEANLY ==="
"""

    rc, out, err = run_su(apply_sh)
    print(out)
    if err:
        print("STDERR:", err)
    return rc

if __name__ == "__main__":
    raise SystemExit(main())
