#!/usr/bin/env python3
"""
Build and verify Android 16 (pro\0 015\0) ART DexMetadata (.dm) profiles for
core HyperOS 3 system/UI APKs on Infinix X6871 to eliminate first-time lag
(notifications, Control Center, launcher, Game Turbo, Settings, Sound Effects,
widgets, screen recording, and core apps) on first boot and after updates.

For each target APK:
  1. Resolves the FINAL APK binary (New-Fixes/<rel> if patched/added, else
     /data/DNA/DNA_X6871-HOS-3-Port/<rel> on device).
  2. If an existing live-captured .dm is already present in New-Fixes/, validates
     it against the FINAL APK via on-device /apex/com.android.art/bin/profman
     --dump-only. Keeps it if all DEX checksums match; otherwise regenerates.
  3. For new or mismatched APKs, extracts high-value startup/UI/lifecycle class
     rules (Application, Activity, Fragment, Service, Receiver, Provider, View,
     Controller, Plugin, ControlCenter, Notification, Widget, Animation, miuix,
     etc.) from the APK's DEX files, compiles an authentic Android 16 primary.prof
     via on-device profman --create-profile-from, packages primary.prof (Stored)
     into <AppName>.dm, and verifies the final .dm with profman --dump-only.
"""

import os
import re
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

SERIAL = "1206931464123219"
DNA_BASE = "/data/DNA/DNA_X6871-HOS-3-Port"
ROOT = Path(__file__).resolve().parent.parent.parent
NEW_FIXES = ROOT / "New-Fixes"
WORK_DIR = ROOT / "work" / "art_profiles"

# (new_fixes_rel_apk, dna_rel_apk)
TARGET_APKS = [
    ("system_ext/priv-app/MiuiSystemUI/MiuiSystemUI.apk", "system_ext/priv-app/MiuiSystemUI/MiuiSystemUI.apk"),
    ("product/app/MIUISystemUIPlugin/MIUISystemUIPlugin.apk", "product/app/MIUISystemUIPlugin/MIUISystemUIPlugin.apk"),
    ("product/app/MIUINotificationCenterT/MIUINotificationCenterT.apk", "product/app/MIUINotificationCenterT/MIUINotificationCenterT.apk"),
    ("product/priv-app/MiuiHome/MiuiHome.apk", "product/priv-app/MiuiHome/MiuiHome.apk"),
    ("product/priv-app/MIUIGlobalMinusScreenWidget/MIUIGlobalMinusScreenWidget.apk", "product/priv-app/MIUIGlobalMinusScreenWidget/MIUIGlobalMinusScreenWidget.apk"),
    ("system_ext/priv-app/Settings/Settings.apk", "system_ext/priv-app/Settings/Settings.apk"),
    ("product/priv-app/MISettings/MISettings.apk", "product/priv-app/MISettings/MISettings.apk"),
    ("system_ext/app/PowerKeeper/PowerKeeper.apk", "system_ext/app/PowerKeeper/PowerKeeper.apk"),
    ("system_ext/priv-app/Provision/Provision.apk", "system_ext/priv-app/Provision/Provision.apk"),
    ("product/priv-app/MIUISecurityCenterGlobal/MIUISecurityCenterGlobal.apk", "product/priv-app/MIUISecurityCenterGlobal/MIUISecurityCenterGlobal.apk"),
    ("product/app/MIUISecurityAdd/MIUISecurityAdd.apk", "product/app/MIUISecurityAdd/MIUISecurityAdd.apk"),
    ("product/app/Joyose/Joyose.apk", "product/app/Joyose/Joyose.apk"),
    ("product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk", "product/app/MIUIScreenRecorder/MIUIScreenRecorder.apk"),
    ("product/app/MiSound/MiSound.apk", "product/app/MiSound/MiSound.apk"),
    ("product/priv-app/MIUIAod/MIUIAod.apk", "product/priv-app/MIUIAod/MIUIAod.apk"),
    ("product/app/WallpaperOS3/WallpaperOS3.apk", "product/app/WallpaperOS3/WallpaperOS3.apk"),
    ("product/priv-app/MiuiCamera/MiuiCamera.apk", "product/priv-app/MiuiCamera/MiuiCamera.apk"),
    ("product/priv-app/MIUIGalleryGlobal/MIUIGalleryGlobal.apk", "product/priv-app/MIUIGalleryGlobal/MIUIGalleryGlobal.apk"),
    ("product/priv-app/MIUIContactsTGlobal/MIUIContactsTGlobal.apk", "product/priv-app/MIUIContactsTGlobal/MIUIContactsTGlobal.apk"),
    ("product/priv-app/MiuiMmsGlobal/MiuiMmsGlobal.apk", "product/priv-app/MiuiMmsGlobal/MiuiMmsGlobal.apk"),
    ("product/priv-app/InCallUI/InCallUI.apk", "product/priv-app/InCallUI/InCallUI.apk"),
    ("product/priv-app/MIUICleanMasterGlobal-cleaner/MIUICleanMasterGlobal-cleaner.apk", "product/priv-app/MIUICleanMasterGlobal-cleaner/MIUICleanMasterGlobal-cleaner.apk"),
    ("product/app/MIUIThemeManagerGlobal/MIUIThemeManagerGlobal.apk", "product/app/MIUIThemeManagerGlobal/MIUIThemeManagerGlobal.apk"),
    ("product/app/MIUIScreenshot/MIUIScreenshot.apk", "product/app/MIUIScreenshot/MIUIScreenshot.apk"),
    ("product/app/MIUIFileExplorerGlobal/MIUIFileExplorerGlobal.apk", "product/app/MIUIFileExplorerGlobal/MIUIFileExplorerGlobal.apk"),
    ("product/app/MIUIDeskClockGlobal/MIUIDeskClockGlobal.apk", "product/app/MIUIDeskClockGlobal/MIUIDeskClockGlobal.apk"),
    ("product/data-app/MIUINotes/MIUINotes.apk", "product/data-app/MIUINotes/MIUINotes.apk"),
    ("product/data-app/MIUIWeatherGlobal/MIUIWeatherGlobal.apk", "product/data-app/MIUIWeatherGlobal/MIUIWeatherGlobal.apk"),
    ("system/priv-app/MtkTeleService/MtkTeleService.apk", "system/system/priv-app/MtkTeleService/MtkTeleService.apk"),
    ("system/priv-app/SettingsProvider/SettingsProvider.apk", "system/system/priv-app/SettingsProvider/SettingsProvider.apk"),
    # Round 15: Additional hot UI/system APKs that remained at status=verify on first boot
    ("product/data-app/MIUICalculatorGlobal/MIUICalculatorGlobal.apk", "product/data-app/MIUICalculatorGlobal/MIUICalculatorGlobal.apk"),
    ("product/app/MIUITouchAssistantGlobal/MIUITouchAssistantGlobal.apk", "product/app/MIUITouchAssistantGlobal/MIUITouchAssistantGlobal.apk"),
    ("product/app/MIUIXiaomiAccountGlobal/MIUIXiaomiAccountGlobal.apk", "product/app/MIUIXiaomiAccountGlobal/MIUIXiaomiAccountGlobal.apk"),
    ("product/app/MIUIGuardProviderGlobal/MIUIGuardProviderGlobal.apk", "product/app/MIUIGuardProviderGlobal/MIUIGuardProviderGlobal.apk"),
    ("product/priv-app/MIUIAICR/MIUIAICR.apk", "product/priv-app/MIUIAICR/MIUIAICR.apk"),
    ("product/priv-app/SettingsIntelligence/SettingsIntelligence.apk", "product/priv-app/SettingsIntelligence/SettingsIntelligence.apk"),
    ("product/app/Chrome64/Chrome64.apk", "product/app/Chrome64/Chrome64.apk"),
    ("product/app/SecurityCoreAdd/SecurityCoreAdd.apk", "product/app/SecurityCoreAdd/SecurityCoreAdd.apk"),
    ("system_ext/app/MiuixEditor_global/MiuixEditor_global.apk", "system_ext/app/MiuixEditor_global/MiuixEditor_global.apk"),
    ("system_ext/priv-app/MiIntentResolver/MiIntentResolver.apk", "system_ext/priv-app/MiIntentResolver/MiIntentResolver.apk"),
    ("system/priv-app/ContactsProvider/ContactsProvider.apk", "system/system/priv-app/ContactsProvider/ContactsProvider.apk"),
    ("system/priv-app/CalendarProvider/CalendarProvider.apk", "system/system/priv-app/CalendarProvider/CalendarProvider.apk"),
]

HOT_CLASS_RE = re.compile(
    r"(Application|Activity|Fragment|Service|Receiver|Provider|Controller|Manager|"
    r"Plugin|ControlCenter|Notification|StatusBar|QuickSettings|Tile|Panel|Launcher|"
    r"Recents|Workspace|Folder|Widget|AppVault|MinusScreen|GameBooster|GameTurbo|"
    r"Booster|Sound|Audio|Dolby|Equalizer|Geq|Aod|Doze|Wallpaper|Keyguard|LockScreen|"
    r"ScreenRecorder|Screenshot|Anim|Transition|Blur|Folme|Spring|ViewHolder|Adapter|"
    r"Dialog|Preference|RecyclerView|miuix/appcompat|miuix/preference|miuix/animation|"
    r"miuix/smooth|miuix/blur)",
    re.IGNORECASE,
)


def adb_sh(script: str) -> tuple[int, str, str]:
    p = subprocess.run(
        ["adb", "-s", SERIAL, "shell", "su", "-c", "sh"],
        input=script.encode("utf-8"),
        capture_output=True,
    )
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def extract_dex_rules(apk_path: Path, max_classes: int = 800, max_methods: int = 6000) -> list[str]:
    """
    Extract exact Android 16 profman startup class + hot/startup/post-startup method
    rules (Lcls; and HSPLcls;->name(params)ret) directly from all DEX files in apk_path.
    Prioritizes app package classes & hot UI/lifecycle/animation/ControlCenter/widget classes.
    """
    hot_cls = []
    hot_mths = []
    other_cls = []
    other_mths = []
    seen_cls = set()

    with zipfile.ZipFile(apk_path, "r") as z:
        dex_names = sorted(
            [n for n in z.namelist() if re.fullmatch(r"classes\d*\.dex", n)],
            key=lambda s: 0 if s == "classes.dex" else int(s[7:-4]),
        )
        for dname in dex_names:
            dex = z.read(dname)
            if len(dex) < 112 or dex[:4] != b"dex\n":
                continue
            (
                str_sz, str_off, typ_sz, typ_off, pro_sz, pro_off,
                _fld_sz, _fld_off, mth_sz, mth_off, cls_sz, cls_off,
            ) = struct.unpack_from("<12I", dex, 56)

            def uleb(pos: int) -> tuple[int, int]:
                r, s = 0, 0
                while True:
                    b = dex[pos]
                    pos += 1
                    r |= (b & 0x7F) << s
                    if not (b & 0x80):
                        return r, pos
                    s += 7

            strs = [None] * str_sz
            def get_str(idx: int) -> str:
                v = strs[idx]
                if v is not None:
                    return v
                pos = struct.unpack_from("<I", dex, str_off + idx * 4)[0]
                while dex[pos] & 0x80:
                    pos += 1
                pos += 1
                end = dex.index(0, pos)
                v = dex[pos:end].decode("utf-8", "replace")
                strs[idx] = v
                return v

            typs = [get_str(struct.unpack_from("<I", dex, typ_off + i * 4)[0]) for i in range(typ_sz)]
            proto_cache = {}
            def get_proto(pi: int) -> str:
                v = proto_cache.get(pi)
                if v is not None:
                    return v
                _, rt_idx, params_off = struct.unpack_from("<III", dex, pro_off + pi * 12)
                if params_off:
                    cnt = struct.unpack_from("<I", dex, params_off)[0]
                    ps = "".join(
                        typs[struct.unpack_from("<H", dex, params_off + 4 + k * 2)[0]]
                        for k in range(cnt)
                    )
                else:
                    ps = ""
                v = f"({ps}){typs[rt_idx]}"
                proto_cache[pi] = v
                return v

            for i in range(cls_sz):
                ci, _acc, _sup, _if, _sf, _ann, cdata, _sv = struct.unpack_from("<8I", dex, cls_off + i * 32)
                desc = typs[ci]
                if desc in seen_cls or not desc.startswith("L") or not desc.endswith(";"):
                    continue
                seen_cls.add(desc)
                if "/R$" in desc or desc.endswith("/R;") or "$$ExternalSynthetic" in desc:
                    continue

                is_hot = bool(HOT_CLASS_RE.search(desc))
                if not is_hot and (len(other_cls) >= 250 or "$" in desc):
                    continue
                if is_hot and len(hot_cls) >= max_classes:
                    continue

                target_cls = hot_cls if is_hot else other_cls
                target_mths = hot_mths if is_hot else other_mths
                target_cls.append(desc)

                if cdata == 0 or len(target_mths) >= max_methods:
                    continue
                p = cdata
                sf_c, p = uleb(p)
                if_c, p = uleb(p)
                dm_c, p = uleb(p)
                vm_c, p = uleb(p)
                for _ in range(sf_c + if_c):
                    _, p = uleb(p)
                    _, p = uleb(p)
                per_class_cap = 20 if is_hot else 8
                added = 0
                for cnt in (dm_c, vm_c):
                    mid = 0
                    for _ in range(cnt):
                        d_mid, p = uleb(p)
                        _m_acc, p = uleb(p)
                        code_off, p = uleb(p)
                        mid += d_mid
                        if code_off == 0 or added >= per_class_cap or len(target_mths) >= max_methods:
                            continue
                        m_ci, m_pi, m_ni = struct.unpack_from("<HHI", dex, mth_off + mid * 8)
                        m_name = get_str(m_ni)
                        target_mths.append(f"HSP{desc}->{m_name}{get_proto(m_pi)}")
                        added += 1

    cls_out = hot_cls[:max_classes]
    mth_out = hot_mths[:max_methods]
    if len(cls_out) < 250:
        cls_out.extend(other_cls[: max(0, 300 - len(cls_out))])
    if len(mth_out) < 1500:
        mth_out.extend(other_mths[: max(0, 2000 - len(mth_out))])
    return cls_out + mth_out


def build_rules_text(apk_path: Path) -> str:
    return "\n".join(extract_dex_rules(apk_path)) + "\n"


def main() -> int:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dev = "/data/local/tmp/_art_prof_work"
    adb_sh(f"rm -rf {tmp_dev} && mkdir -p {tmp_dev} && chmod 777 {tmp_dev}")

    # Step 1: Resolve all APKs (push local New-Fixes APKs if newer/patched; pull DNA APKs for rule extraction only if needed)
    resolved = []
    for nf_rel, dna_rel in TARGET_APKS:
        nf_apk = NEW_FIXES / nf_rel
        nf_dm = NEW_FIXES / nf_rel.replace(".apk", ".dm")
        app_id = Path(nf_rel).stem
        if nf_apk.is_file():
            dev_apk = f"{tmp_dev}/{app_id}.apk"
            local_apk = nf_apk
            need_push = True
        else:
            dev_apk = f"{DNA_BASE}/{dna_rel}"
            local_apk = WORK_DIR / f"{app_id}.apk"
            need_push = False
        resolved.append((app_id, nf_rel, nf_dm, local_apk, dev_apk, need_push))

    # Step 2: Validate existing .dm files against their FINAL APKs on device
    existing_checks = []
    for app_id, nf_rel, nf_dm, local_apk, dev_apk, need_push in resolved:
        if nf_dm.is_file():
            if need_push:
                subprocess.run(["adb", "-s", SERIAL, "push", str(local_apk), dev_apk], check=True, capture_output=True)
            with zipfile.ZipFile(nf_dm, "r") as z:
                prof_bytes = z.read("primary.prof")
            local_prof = WORK_DIR / f"{app_id}_existing.prof"
            local_prof.write_bytes(prof_bytes)
            subprocess.run(["adb", "-s", SERIAL, "push", str(local_prof), f"{tmp_dev}/{app_id}_ex.prof"], check=True, capture_output=True)
            existing_checks.append((app_id, dev_apk))

    check_sh = ""
    for app_id, dev_apk in existing_checks:
        check_sh += (
            f"OUT=$(/apex/com.android.art/bin/profman --dump-classes-and-methods "
            f"--apk={dev_apk} --dex-location={app_id}.apk "
            f"--profile-file={tmp_dev}/{app_id}_ex.prof 2>&1); RC=$?\n"
            f"MCNT=$(echo \"$OUT\" | grep -c -- '->')\n"
            f"if [ $RC -eq 0 ] && [ \"$MCNT\" -gt 50 ] && ! echo \"$OUT\" | grep -qi 'mismatch\\|failed\\|error'; then\n"
            f"  echo \"KEEP:{app_id}:$MCNT\"\n"
            f"else\n"
            f"  echo \"REBUILD:{app_id}:rc=$RC:methods=$MCNT\"\n"
            f"fi\n"
        )
    keep_set = set()
    if check_sh:
        _, out, _ = adb_sh(check_sh)
        for line in out.splitlines():
            if line.startswith("KEEP:"):
                parts = line.split(":")
                keep_set.add(parts[1].strip())
                print(f"  KEPT live-captured .dm: {parts[1]} ({parts[2]} verified profile entries)")
            elif line.startswith("REBUILD:"):
                print(f"  Existing .dm stale -> will regenerate: {line}")
    print(f"Kept {len(keep_set)} valid live-captured .dm profiles: {sorted(keep_set)}")

    # Step 3: Generate fresh Android 16 primary.prof for every remaining APK
    to_build = [item for item in resolved if item[0] not in keep_set]
    print(f"Generating Android 16 .dm profiles for {len(to_build)} APKs...")

    # Push any remaining New-Fixes APKs and pull any DNA-only APKs not cached locally
    for app_id, nf_rel, nf_dm, local_apk, dev_apk, need_push in to_build:
        if need_push:
            subprocess.run(["adb", "-s", SERIAL, "push", str(local_apk), dev_apk], check=True, capture_output=True)
        elif not local_apk.is_file():
            adb_sh(f"cp '{dev_apk}' '{tmp_dev}/{app_id}_dna.apk' && chmod 644 '{tmp_dev}/{app_id}_dna.apk'")
            subprocess.run(["adb", "-s", SERIAL, "pull", f"{tmp_dev}/{app_id}_dna.apk", str(local_apk)], check=True, capture_output=True)
            adb_sh(f"rm -f '{tmp_dev}/{app_id}_dna.apk'")

        rules_txt = build_rules_text(local_apk)
        rules_local = WORK_DIR / f"{app_id}.rules.txt"
        rules_local.write_text(rules_txt, encoding="utf-8", newline="\n")
        subprocess.run(["adb", "-s", SERIAL, "push", str(rules_local), f"{tmp_dev}/{app_id}.rules.txt"], check=True, capture_output=True)

    # Batch-compile ALL new profiles on device in a single shell invocation!
    build_sh = "set -e\n"
    for app_id, nf_rel, nf_dm, local_apk, dev_apk, need_push in to_build:
        prof_dev = f"{tmp_dev}/{app_id}.prof"
        rules_dev = f"{tmp_dev}/{app_id}.rules.txt"
        build_sh += (
            f"rm -f {prof_dev} && touch {prof_dev}\n"
            f"/apex/com.android.art/bin/profman "
            f"--create-profile-from={rules_dev} "
            f"--apk={dev_apk} --dex-location={app_id}.apk "
            f"--reference-profile-file={prof_dev} >/dev/null\n"
            f"MCNT=$(/apex/com.android.art/bin/profman --dump-classes-and-methods "
            f"--apk={dev_apk} --dex-location={app_id}.apk "
            f"--profile-file={prof_dev} 2>/dev/null | grep -c -- '->')\n"
            f"[ \"$MCNT\" -gt 50 ] || {{ echo \"FAIL_VERIFY:{app_id}:methods=$MCNT\"; exit 1; }}\n"
            f"chmod 644 {prof_dev}\n"
            f"SZ=$(wc -c < {prof_dev})\n"
            f"echo \"BUILT:{app_id}:bytes=$SZ:methods=$MCNT\"\n"
        )
    rc, out, err = adb_sh(build_sh)
    print(out.strip())
    if err.strip():
        print("STDERR:", err.strip())
    if rc != 0:
        print("Profile generation failed!")
        adb_sh(f"rm -rf {tmp_dev}")
        return 1

    # Pull all compiled primary.prof files and pack into Stored .dm archives in New-Fixes/
    for app_id, nf_rel, nf_dm, local_apk, dev_apk, need_push in to_build:
        prof_local = WORK_DIR / f"{app_id}.prof"
        subprocess.run(["adb", "-s", SERIAL, "pull", f"{tmp_dev}/{app_id}.prof", str(prof_local)], check=True, capture_output=True)
        prof_bytes = prof_local.read_bytes()
        assert prof_bytes[:8] == b"pro\x00015\x00", f"{app_id}: unexpected profile magic {prof_bytes[:8]!r}"
        nf_dm.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(nf_dm, "w", compression=zipfile.ZIP_STORED) as z:
            zi = zipfile.ZipInfo("primary.prof", date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED
            z.writestr(zi, prof_bytes)

    # Final full-suite verification of EVERY .dm in TARGET_APKS
    final_sh = "PASS=0; FAIL=0\n"
    for app_id, nf_rel, nf_dm, local_apk, dev_apk, need_push in resolved:
        assert nf_dm.is_file(), f"Missing {nf_dm}"
        with zipfile.ZipFile(nf_dm, "r") as z:
            assert z.testzip() is None
            pb = z.read("primary.prof")
            assert pb[:8] == b"pro\x00015\x00"
        pf = WORK_DIR / f"{app_id}_final.prof"
        pf.write_bytes(pb)
        subprocess.run(["adb", "-s", SERIAL, "push", str(pf), f"{tmp_dev}/{app_id}_final.prof"], check=True, capture_output=True)
        final_sh += (
            f"OUT=$(/apex/com.android.art/bin/profman --dump-classes-and-methods "
            f"--apk={dev_apk} --dex-location={app_id}.apk "
            f"--profile-file={tmp_dev}/{app_id}_final.prof 2>&1); RC=$?\n"
            f"MCNT=$(echo \"$OUT\" | grep -c -- '->')\n"
            f"if [ $RC -eq 0 ] && [ \"$MCNT\" -gt 50 ] && ! echo \"$OUT\" | grep -qi 'mismatch\\|failed'; then\n"
            f"  PASS=$((PASS+1))\n"
            f"else\n"
            f"  echo \"FINAL_FAIL:{app_id}:rc=$RC:methods=$MCNT\"; echo \"$OUT\" | head -n 5; FAIL=$((FAIL+1))\n"
            f"fi\n"
        )
    final_sh += f"rm -rf {tmp_dev}\necho \"FINAL_DM_VERIFY: PASS=$PASS FAIL=$FAIL\"\n"
    _, vout, verr = adb_sh(final_sh)
    print(vout.strip())
    if verr.strip():
        print("VERIFY STDERR:", verr.strip())
    return 0 if f"PASS={len(resolved)} FAIL=0" in vout else 1


if __name__ == "__main__":
    sys.exit(main())
