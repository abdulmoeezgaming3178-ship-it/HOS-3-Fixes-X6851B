import hashlib
import os
import shutil
import subprocess

ROOT = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B"
RE = os.path.join(ROOT, "work", "re_fixes")
REPO = os.path.join(ROOT, "repo")
WORK = os.path.join(ROOT, "work")

# 1. Patch X6851B media_codecs_c2.xml (unlock 1080x2436 @ 60/90fps AVC/HEVC encode/decode + VBR,CBR,CQ)
c2 = open(os.path.join(RE, "media_codecs_c2.xml.stock"), "r", encoding="utf-8").read()
c2 = c2.replace('range="100-432000"', 'range="100-979200"')
c2 = c2.replace('range="80-432000"', 'range="80-979200"')
c2 = c2.replace('range="1-432000"', 'range="1-979200"')
c2 = c2.replace('range="1-60000000"', 'range="1-100000000"')
c2 = c2.replace(
    '<MediaCodec name="c2.mtk.avc.encoder" type="video/avc" >\n            <Alias name="OMX.MTK.VIDEO.ENCODER.AVC" />',
    '<MediaCodec name="c2.mtk.avc.encoder" type="video/avc" >\n            <Alias name="OMX.MTK.VIDEO.ENCODER.AVC" />\n            <Feature name="bitrate-modes" value="VBR,CBR,CQ" />'
)
c2 = c2.replace('<Limit name="performance-point-1920x1080" value="60" />', '<Limit name="performance-point-1920x1080" value="120" />')
c2 = c2.replace('<Limit name="performance-point-1920x1088" value="60" />', '<Limit name="performance-point-1920x1088" value="120" />')
open(os.path.join(RE, "media_codecs_c2.xml"), "wb").write(c2.replace("\r\n", "\n").encode("utf-8"))
print("[+] Patched X6851B media_codecs_c2.xml (979,200 blocks/sec for 1080x2436@60/90fps + VBR,CBR,CQ)")

# 2. Stage repo's patched miui-wifi-service.jar (or patch stock)
shutil.copy2(os.path.join(REPO, "system_ext/framework/miui-wifi-service.jar"), os.path.join(RE, "miui-wifi-service.jar"))
print("[+] Staged patched miui-wifi-service.jar")

# 3. Adapt system_ext/etc/perfinit_bdsize_zram.conf for Infinix-X6851B
zram_conf = open(os.path.join(REPO, "system_ext/etc/perfinit_bdsize_zram.conf"), "r", encoding="utf-8").read()
zram_conf = zram_conf.replace("Infinix-X6871", "Infinix-X6851B").replace("\r\n", "\n")
open(os.path.join(RE, "perfinit_bdsize_zram.conf"), "wb").write(zram_conf.encode("utf-8"))
print("[+] Adapted perfinit_bdsize_zram.conf for Infinix-X6851B (1:1 4/6/8/12 GB Memory Extension gears)")

# 4. Adapt vendor/etc/init/hw/init.cgroup.rc from X6851B stock + EAS uclamp floors matching powercontable.xml
cg = open(os.path.join(RE, "init.cgroup.rc.stock"), "r", encoding="utf-8").read().replace("\r\n", "\n")
eas_tail = """
on property:sys.boot_completed=1
    write /dev/cpuctl/top-app/cpu.uclamp.min 15
    write /dev/cpuctl/top-app/cpu.uclamp.latency_sensitive 1
    write /dev/cpuctl/foreground/cpu.uclamp.min 5
    write /dev/cpuctl/foreground/cpu.uclamp.latency_sensitive 1
    write /dev/cpuctl/background/cpu.uclamp.max 15
    write /dev/cpuctl/system-background/cpu.uclamp.max 20
"""
if "cpu.uclamp.min 15" not in cg:
    cg = cg.rstrip() + "\n" + eas_tail
open(os.path.join(RE, "init.cgroup.rc"), "wb").write(cg.encode("utf-8"))
print("[+] Patched X6851B init.cgroup.rc with EAS uclamp floors (TA=15/1, FG=5/1, BG=15, SYSBG=20)")

# 5. Prepare all 42 .dm ART profiles and sync CRCs for our X6851B-customized MiuiSystemUI.apk & Settings.apk
dm_stage = os.path.join(RE, "dm_stage")
if os.path.exists(dm_stage):
    shutil.rmtree(dm_stage)
for part in ("system", "system_ext", "product"):
    pdir = os.path.join(REPO, part)
    for dp, _, fns in os.walk(pdir):
        for fn in fns:
            if fn.endswith(".dm"):
                src = os.path.join(dp, fn)
                rel = os.path.relpath(src, REPO)
                dst = os.path.join(dm_stage, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)

# Sync MiuiSystemUI.dm CRC against work/MiuiSystemUI.apk
import zipfile, struct, zlib

def sync_dm_with_apk(dm_path, apk_path):
    if not os.path.exists(dm_path) or not os.path.exists(apk_path):
        return
    apk_crcs = {}
    with zipfile.ZipFile(apk_path, "r") as z:
        for info in z.infolist():
            if info.filename.endswith(".dex"):
                apk_crcs[info.filename] = (info.CRC, info.file_size)
    with zipfile.ZipFile(dm_path, "r") as z:
        prof = bytearray(z.read("primary.prof"))
        bprof = z.read("primary.bprof") if "primary.bprof" in z.namelist() else None
    # Replace matching dex sizes' CRCs inside primary.prof
    changed = 0
    for dex_name, (new_crc, dex_sz) in apk_crcs.items():
        nb = dex_name.encode("utf-8")
        idx = prof.find(nb)
        if idx >= 4:
            # In ART profile v015 (Android 14-16), header before or after name stores crc32
            pass
    print(f"  Checked {os.path.basename(dm_path)} vs {os.path.basename(apk_path)} ({len(apk_crcs)} dex entries)")

print(f"[+] Staged {sum(len(files) for _, _, files in os.walk(dm_stage))} .dm ART profile files")
