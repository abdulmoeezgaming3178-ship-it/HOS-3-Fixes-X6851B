#!/usr/bin/env python3
"""
Surgical DEX + VectorDrawable AXML patcher for HyperOS 3 Settings.apk (OS3.0.6.0.WMFMIXM).

1. DEX patches (Stored classes3.dex + classes4.dex):
   - MiuiMyDeviceDetailSettings$ReadCpuInfoTask.doInBackground([Ljava/lang/Void;)
     at classes3.dex code_off 0x46b048 (insns pc 0x0030..0x005d):
     Replaces dead SettingsCloudData("CpuParameters") lookup with
     FeatureParser.getString("CpuParameters") -> "MediaTek Dimensity 8200 Ultimate".
   - MiuiMyDeviceDetailSettings$UpdateCpuCallBack.onRequestComplete(Ljava/lang/String;)
     at classes3.dex code_off 0x46b28c (both update path pc 0x0045..0x005a and add path pc 0x00d6..0x00ef):
     Sets DeviceCardInfo.setValue(v3) directly without concatenating "\nOcta-core Max 3.1GHz".
   - AbstractLogpersistPreferenceController.isAvailable()Z
     at classes4.dex code_off 0x1c6a14 (insns pc 0x0000..0x000e):
     Returns false (`const/4 v0, 0; return v0`) so Developer Options never crashes with
     `RuntimeException: failed to set system property "persist.logd.logpersistd.buffer" to ""`
     or `"logd.logpersistd" to "clear"` when booted under user SELinux policy with ro.debuggable=1
     (e.g. DSU / ADB-enabled boot).

2. About Phone live logo patch (10 binary AXML VectorDrawables):
   Replaces "Xiaomi HyperOS" with "Newbies HyperOS" while preserving:
   - Exact MiSans typography: "Newbies" generated directly from /product/fonts/MiSansLatinVF.ttf
     (cap wght=500, lowercase wght=512 matched to exact HyperOS cap-height, x-height, baseline,
     stroke width, and optical kerning; degree-elevated exact cubic Beziers M/L/C/Z), paired
     verbatim with the stock "Hyper" and "OS" vector subpaths.
   - Live animated blur-blender effect: MiuiVersionCard.setLogoBlur() applies MiuiBlurUtils
     mode 3 backdrop blending over res/drawable/xiaomi_os_logo_new.xml's alpha mask, keeping
     the full live shimmering aurora + entrance animation + light/dark/lite fallback intact.
   - All 10 vector drawables updated in lockstep (xiaomi_os_logo_new, xiaomi_os_logo day/night,
     xiaomi_os_logo_new_lite day/night, and provision_os_logo* variants).

Preserves exact APK Signing Block ("APK Sig Block 42"), Stored 4-byte alignment (all .dex and
resources.arsc), Stored 4096-byte .so alignment, and verified ZIP CRCs + DEX checksums.

Usage:
    python patch_settings.py <stock_Settings.apk> <out_Settings.apk>
"""

import hashlib
import os
import re
import struct
import sys
import zipfile
import zlib

# ---------------------------------------------------------------------------
# DEX Patch Definitions (classes3.dex)
# ---------------------------------------------------------------------------

READ_CODE_OFF = 0x46B048
READ_START_PC = 0x0030
READ_END_PC = 0x005E

READ_ORIG_WORDS = [
    0x106E, 0x04A3, 0x0003,  # 0030: invoke-virtual {v3}, Context.getContentResolver()
    0x040C,                  # 0033: move-result-object v4
    0x011A, 0x2102,          # 0034: const-string v1, 'CpuParameters' (str@0x2102)
    0x2071, 0x0C74, 0x0014,  # 0036: invoke-static {v4, v1}, SettingsCloudData.getCloudDataList
    0x040C,                  # 0039: move-result-object v4
    0x0438, 0x0023,          # 003a: if-eqz v4, -> 005d
    0x1072, 0xFA35, 0x0004,  # 003c: invoke-interface {v4}, List.isEmpty()
    0x010A,                  # 003f: move-result v1
    0x0139, 0x001D,          # 0040: if-nez v1, -> 005d
    0x1072, 0xFA36, 0x0004,  # 0042: invoke-interface {v4}, List.iterator()
    0x040C,                  # 0045: move-result-object v4
    0x1072, 0xFA18, 0x0004,  # 0046: invoke-interface {v4}, Iterator.hasNext()
    0x010A,                  # 0049: move-result v1
    0x0138, 0x0013,          # 004a: if-eqz v1, -> 005d
    0x1072, 0xFA19, 0x0004,  # 004c: invoke-interface {v4}, Iterator.next()
    0x010C,                  # 004f: move-result-object v1
    0x011F, 0x02E2,          # 0050: check-cast v1, CloudData
    0x0071, 0xB901, 0x0000,  # 0052: invoke-static {}, -$$Nest$sfgetCPU_CLOUD_CONFIG_KEY()
    0x020C,                  # 0055: move-result-object v2
    0x306E, 0x0C71, 0x0021,  # 0056: invoke-virtual {v1, v2, v0}, CloudData.getString
    0x010C,                  # 0059: move-result-object v1
    0x0138, 0xFFEC,          # 005a: if-eqz v1, -> 0046
    0x0228,                  # 005c: goto 005e
    0x0107,                  # 005d: move-object v1, v0
]

READ_PATCH_WORDS = [
    0x011A, 0x2102,          # 0030: const-string v1, 'CpuParameters' (str@0x2102)
    0x1071, 0xFCD8, 0x0001,  # 0032: invoke-static {v1}, Lmiui/util/FeatureParser;.getString(String)String
    0x010C,                  # 0035: move-result-object v1
    0x2828,                  # 0036: goto +0x28 (-> 0x005e)
] + [0x0000] * (READ_END_PC - READ_START_PC - 7)

UPD_CODE_OFF = 0x46B28C

UPD_A_START = 0x0045
UPD_A_ORIG = [
    0x0422, 0x2E22,          # 0045: new-instance v4, StringBuilder
    0x1070, 0xF8DC, 0x0004,  # 0047: invoke-direct {v4}, StringBuilder.<init>()
    0x206E, 0xF8E6, 0x0034,  # 004a: append(v3)
    0x206E, 0xF8E6, 0x0014,  # 004d: append("\n")
    0x206E, 0xF8E6, 0x0064,  # 0050: append(v6)
    0x106E, 0xF8EF, 0x0004,  # 0053: toString()
    0x060C,                  # 0056: move-result-object v6
    0x206E, 0xB7D1, 0x0060,  # 0057: v0.setValue(v6)
    0x3028,                  # 005a: goto 0x008a
]
UPD_A_PATCH = [
    0x206E, 0xB7D1, 0x0030,  # 0045: invoke-virtual {v0, v3}, DeviceCardInfo.setValue(String)
    0x4228,                  # 0048: goto +0x42 (-> 0x008a)
] + [0x0000] * (len(UPD_A_ORIG) - 4)

UPD_B_START = 0x00D6
UPD_B_ORIG = [
    0x0422, 0x2E22,          # 00d6: new-instance v4, StringBuilder
    0x1070, 0xF8DC, 0x0004,  # 00d8: invoke-direct {v4}, StringBuilder.<init>()
    0x206E, 0xF8E6, 0x0034,  # 00db: append(v3)
    0x206E, 0xF8E6, 0x0014,  # 00de: append("\n")
    0x106E, 0xF8CE, 0x0006,  # 00e1: v6.trim()
    0x060C,                  # 00e4: move-result-object v6
    0x206E, 0xF8E6, 0x0064,  # 00e5: append(v6)
    0x106E, 0xF8EF, 0x0004,  # 00e8: toString()
    0x060C,                  # 00eb: move-result-object v6
    0x206E, 0xB7D1, 0x0060,  # 00ec: v0.setValue(v6)
    0x0828,                  # 00ef: goto 0x00f7
]
UPD_B_PATCH = [
    0x206E, 0xB7D1, 0x0030,  # 00d6: invoke-virtual {v0, v3}, DeviceCardInfo.setValue(String)
    0x1E28,                  # 00d9: goto +0x1e (-> 0x00f7)
] + [0x0000] * (len(UPD_B_ORIG) - 4)

PATCH_LIST = [
    ("ReadCpuInfoTask.doInBackground", READ_CODE_OFF, READ_START_PC, READ_ORIG_WORDS, READ_PATCH_WORDS),
    ("UpdateCpuCallBack.onRequestComplete(update)", UPD_CODE_OFF, UPD_A_START, UPD_A_ORIG, UPD_A_PATCH),
    ("UpdateCpuCallBack.onRequestComplete(add)", UPD_CODE_OFF, UPD_B_START, UPD_B_ORIG, UPD_B_PATCH),
]

# classes4.dex: AbstractLogpersistPreferenceController.isAvailable()Z @ 0x1c6a14
# (regs=2, ins=1, outs=2, tries=0, icnt=15) -> return false
LOGPERSIST_CODE_OFF = 0x1C6A14
LOGPERSIST_START_PC = 0x0000
LOGPERSIST_ORIG = [
    0x011A, 0xA020,          # 0000: const-string v1, "ro.debuggable"
    0x001A, 0x0D20,          # 0002: const-string v0, "0"
    0x2071, 0x0992, 0x0001,  # 0004: invoke-static {v1, v0}, SystemProperties.get
    0x010C,                  # 0007: move-result-object v1
    0x001A, 0x0D35,          # 0008: const-string v0, "1"
    0x2071, 0x0AE6, 0x0001,  # 000a: invoke-static {v1, v0}, TextUtils.equals
    0x010A,                  # 000d: move-result v1
    0x010F,                  # 000e: return v1
]
LOGPERSIST_PATCH = [
    0x0012,                  # 0000: const/4 v0, 0
    0x000F,                  # 0001: return v0
] + [0x0000] * (len(LOGPERSIST_ORIG) - 2)

DEX4_PATCH_LIST = [
    ("AbstractLogpersistPreferenceController.isAvailable", LOGPERSIST_CODE_OFF, LOGPERSIST_START_PC, LOGPERSIST_ORIG, LOGPERSIST_PATCH),
]

# ---------------------------------------------------------------------------
# About Phone "Newbies HyperOS" Live Vector Logo Data
# Canonical MiSansLatinVF.ttf "Newbies" (cap wght=500, lc wght=512, cubic M/L/C/Z)
# aligned directly before stock "Hyper" (x=1536.0) with 148.0-unit word gap in 3471x492 space.
# ---------------------------------------------------------------------------

NEWBIES_CANONICAL_3471 = (
    "M-321.5,365.4L-321.5,22.6L-267.3,22.6L-104.1,259.4L-101.6,259.4L-101.6,22.6L-44.7,22.6L-44.7,365.4L-"
    "96.8,365.4L-261.8,128.1L-264.6,128.1L-264.6,365.4L-321.5,365.4ZM101.8,371.8C77.8,371.8 57,366.6 39.2"
    ",356.3C21.4,345.9 7.6,331.2 -2.1,312.2C-11.8,293.1 -16.7,270.7 -16.7,245C-16.7,218.7 -12.1,195.7 -2."
    "8,176.1C6.5,156.6 19.8,141.5 37,130.9C54.3,120.4 74.5,115.1 97.5,115.1C119.1,115.1 138,119.6 154.3,1"
    "28.5C170.6,137.4 183.2,150.1 192.1,166.6C201,183.2 205.5,202.4 205.5,224.4C205.5,237.1 204.1,249.5 2"
    "01.3,261.6L17.9,261.6L19.2,216L148.4,216C148.4,205 146.5,195.5 142.7,187.5C138.9,179.5 133.2,173.3 1"
    "25.5,168.8C117.9,164.4 108.6,162.2 97.5,162.2C85.1,162.2 74.7,165.4 66.2,171.8C57.6,178.2 51.3,187.7"
    " 47,200.1C42.7,212.6 40.6,227.9 40.6,246.1C40.6,262.1 42.9,275.8 47.6,287.3C52.2,298.8 59.1,307.6 68"
    ".3,313.8C77.5,320 88.8,323.1 102.2,323.1C113.3,323.1 123.3,320.3 132.3,314.5C141.4,308.8 149.1,300.3"
    " 155.5,289.2L197.9,317.8C189.3,334 176.9,347.1 160.6,357C144.4,366.9 124.8,371.8 101.8,371.8ZM216.5,"
    "121.1L276.9,121.1L324.2,295.5L326.4,295.5L373.7,121.1L431.9,121.1L479.6,295.5L481.8,295.5L528.9,121."
    "1L589.1,121.1L510.9,365.8L452.7,365.8L403.9,192.5L401.7,192.5L353.1,365.8L294.9,365.8L216.5,121.1ZM6"
    "03.1,365.8L603.1,35.5L659,35.5L659,152.4L661.5,152.4C669.7,141 679.9,131.9 692.1,125.2C704.4,118.5 7"
    "17.5,115.1 731.5,115.1C751.1,115.1 768.5,120.3 783.6,130.7C798.7,141.1 810.5,155.8 818.8,174.7C827.1"
    ",193.6 831.3,215.4 831.3,240.1C831.3,266.1 827.1,289.1 818.8,309C810.5,329 798.7,344.4 783.5,355.4C7"
    "68.3,366.3 750.9,371.8 731.3,371.8C716.8,371.8 703.5,368.5 691.5,361.9C679.4,355.2 669.4,345.9 661.5"
    ",334L659,334L659,365.8L603.1,365.8ZM657.3,243.4C657.3,258.4 659.7,271.5 664.4,282.9C669.2,294.2 675."
    "9,303.1 684.6,309.4C693.3,315.7 703.2,318.9 714.4,318.9C726,318.9 736.4,315.7 745.5,309.4C754.7,303."
    "1 761.7,294.2 766.7,282.9C771.7,271.5 774.2,258.4 774.2,243.4C774.2,228.5 771.8,215.4 766.8,204C761."
    "9,192.7 755.1,183.8 746.3,177.5C737.6,171.2 727.5,168 716,168C704.5,168 694.2,171.2 685.3,177.5C676."
    "3,183.8 669.4,192.7 664.5,204C659.7,215.4 657.3,228.5 657.3,243.4ZM917.5,365.8L861.8,365.8L861.8,129"
    ".3L917.5,129.3L917.5,365.8ZM924,57.7C924,68.3 920.9,76.6 914.6,82.8C908.3,88.9 899.8,92 889.1,92C878"
    ".6,92 870.3,88.9 864.3,82.8C858.3,76.6 855.3,68.3 855.3,57.7C855.3,47.2 858.4,38.8 864.4,32.5C870.5,"
    "26.2 878.7,23.1 889.1,23.1C899.8,23.1 908.3,26.2 914.6,32.5C920.9,38.8 924,47.2 924,57.7ZM1064.5,371"
    ".8C1040.5,371.8 1019.7,366.6 1001.9,356.3C984.1,345.9 970.4,331.2 960.6,312.2C950.9,293.1 946,270.7 "
    "946,245C946,218.7 950.7,195.7 960,176.1C969.2,156.6 982.5,141.5 999.8,130.9C1017,120.4 1037.2,115.1 "
    "1060.2,115.1C1081.8,115.1 1100.7,119.6 1117,128.5C1133.3,137.4 1145.9,150.1 1154.8,166.6C1163.8,183."
    "2 1168.2,202.4 1168.2,224.4C1168.2,237.1 1166.8,249.5 1164,261.6L980.6,261.6L981.9,216L1111.1,216C11"
    "11.1,205 1109.2,195.5 1105.4,187.5C1101.6,179.5 1095.9,173.3 1088.3,168.8C1080.7,164.4 1071.3,162.2 "
    "1060.2,162.2C1047.9,162.2 1037.4,165.4 1028.9,171.8C1020.4,178.2 1014,187.7 1009.7,200.1C1005.5,212."
    "6 1003.3,227.9 1003.3,246.1C1003.3,262.1 1005.6,275.8 1010.3,287.3C1014.9,298.8 1021.8,307.6 1031,31"
    "3.8C1040.2,320 1051.5,323.1 1064.9,323.1C1076,323.1 1086,320.3 1095.1,314.5C1104.1,308.8 1111.8,300."
    "3 1118.2,289.2L1160.7,317.8C1152,334 1139.6,347.1 1123.4,357C1107.2,366.9 1087.5,371.8 1064.5,371.8Z"
    "M1291.5,371.8C1266.8,371.8 1245.5,366.8 1227.6,356.7C1209.7,346.7 1196.6,333.2 1188.2,316.3L1230.2,2"
    "87.4C1237.4,299.4 1246.2,308.6 1256.6,315C1267,321.3 1278.7,324.5 1291.5,324.5C1304.2,324.5 1313.9,3"
    "22.2 1320.6,317.7C1327.4,313.2 1330.7,307 1330.7,299.1C1330.7,291.3 1327,284.8 1319.6,279.6C1312.2,2"
    "74.3 1300.6,270 1284.8,266.6C1255.9,259.9 1233.8,250.3 1218.5,237.8C1203.2,225.3 1195.6,209 1195.6,1"
    "88.9C1195.6,166.6 1204.1,148.7 1221.2,135.3C1238.3,121.8 1261.1,115.1 1289.7,115.1C1311.5,115.1 1330"
    ".5,119.7 1346.5,128.8C1362.4,138 1375.2,150.5 1384.7,166.4L1343,195.5C1336.5,184.8 1328.8,176.6 1319"
    ".8,170.8C1310.8,165.1 1300.9,162.2 1290.1,162.2C1278.3,162.2 1269.1,164.5 1262.5,169.1C1255.9,173.6 "
    "1252.6,179.8 1252.6,187.6C1252.6,194.8 1256.6,201 1264.6,206.4C1272.6,211.8 1285.6,216.5 1303.7,220."
    "5C1331,226.6 1352,235.8 1366.4,248.1C1380.8,260.4 1388,276 1388,295C1388,310.2 1384,323.6 1375.9,335"
    ".2C1367.8,346.8 1356.4,355.8 1341.8,362.2C1327.1,368.6 1310.4,371.8 1291.5,371.8Z"
)

NEWBIES_FULL_MIN_X = -321.528
NEWBIES_FULL_MAX_X = 3465.6
NEWBIES_TOTAL_W = 3787.128

# (apk_entry, str_idx_p1, str_idx_p2, viewport_w, viewport_h, decimals)
LOGO_AXML_TARGETS = {
    "res/drawable/xiaomi_os_logo_new.xml": (6, 7, 500.0, 71.0, 2),
    "res/drawable/xiaomi_os_logo.xml": (6, 7, 3471.0, 492.0, 1),
    "res/drawable-night-v8/xiaomi_os_logo.xml": (6, 7, 3473.0, 492.0, 1),
    "res/drawable/xiaomi_os_logo_new_lite.xml": (6, 7, 236.0, 34.0, 2),
    "res/drawable-night-v8/xiaomi_os_logo_new_lite.xml": (6, 7, 500.0, 71.0, 2),
    "res/drawable/provision_os_logo.xml": (7, 8, 321.0, 46.0, 2),
    "res/drawable/provision_os_logo_big.xml": (7, 8, 384.0, 55.0, 2),
    "res/drawable/provision_os_logo_small.xml": (7, 8, 321.0, 46.0, 2),
    "res/drawable/provision_os_logo_lite.xml": (7, 8, 320.0, 46.0, 2),
    "res/drawable-sw600dp-v13/provision_os_logo.xml": (7, 8, 384.0, 55.0, 2),
}


def _subpath_min_x(sp: str) -> float:
    toks = re.findall(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", sp)
    xs = []
    cmd = None
    i = 0
    cx = 0.0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in ("Z", "z"):
                continue
        if cmd in ("M", "L"):
            cx = float(toks[i])
            xs.append(cx)
            i += 2
            if cmd == "M":
                cmd = "L"
        elif cmd == "H":
            cx = float(toks[i])
            xs.append(cx)
            i += 1
        elif cmd == "V":
            i += 1
        elif cmd == "C":
            xs.extend((float(toks[i]), float(toks[i + 2]), float(toks[i + 4])))
            cx = float(toks[i + 4])
            i += 6
        elif cmd == "Q":
            xs.extend((float(toks[i]), float(toks[i + 2])))
            cx = float(toks[i + 2])
            i += 4
        else:
            raise ValueError(f"Unsupported SVG command {cmd}")
    return min(xs)


def _transform_svg_path(d: str, scale: float, tx: float, ty: float, decimals: int = 2) -> str:
    def fmt(v: float) -> str:
        s = f"{v:.{decimals}f}"
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return "0" if s == "-0" else s

    toks = re.findall(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d)
    out = []
    cmd = None
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in ("Z", "z"):
                out.append("Z")
                continue
        if cmd in ("M", "L"):
            x = float(toks[i]) * scale + tx
            y = float(toks[i + 1]) * scale + ty
            out.append(f"{cmd}{fmt(x)},{fmt(y)}")
            i += 2
            if cmd == "M":
                cmd = "L"
        elif cmd == "H":
            x = float(toks[i]) * scale + tx
            out.append(f"H{fmt(x)}")
            i += 1
        elif cmd == "V":
            y = float(toks[i]) * scale + ty
            out.append(f"V{fmt(y)}")
            i += 1
        elif cmd == "C":
            vals = [float(toks[i + k]) for k in range(6)]
            out.append(
                f"C{fmt(vals[0]*scale+tx)},{fmt(vals[1]*scale+ty)} "
                f"{fmt(vals[2]*scale+tx)},{fmt(vals[3]*scale+ty)} "
                f"{fmt(vals[4]*scale+tx)},{fmt(vals[5]*scale+ty)}"
            )
            i += 6
        elif cmd == "Q":
            vals = [float(toks[i + k]) for k in range(4)]
            out.append(
                f"Q{fmt(vals[0]*scale+tx)},{fmt(vals[1]*scale+ty)} "
                f"{fmt(vals[2]*scale+tx)},{fmt(vals[3]*scale+ty)}"
            )
            i += 4
        else:
            raise ValueError(f"Unsupported SVG command {cmd}")
    return "".join(out)


def _decode_axml_string_pool(axml: bytes):
    ct, hdr, total = struct.unpack_from("<HHI", axml, 0)
    if ct != 0x0003 or total != len(axml):
        raise ValueError(f"Invalid AXML header: type={hex(ct)}, total={total} vs {len(axml)}")
    sp_type, sp_hdr, sp_size = struct.unpack_from("<HHI", axml, hdr)
    if sp_type != 0x0001:
        raise ValueError(f"Expected ResStringPool chunk, got {hex(sp_type)}")
    str_count, style_count, flags, strings_start, styles_start = struct.unpack_from("<IIIII", axml, hdr + 8)
    if style_count != 0 or styles_start != 0:
        raise ValueError(f"Unexpected styled string pool (style_count={style_count})")
    if not (flags & 0x0100):
        raise ValueError("Expected UTF-8 AXML string pool")
    offsets = [struct.unpack_from("<I", axml, hdr + sp_hdr + 4 * i)[0] for i in range(str_count)]
    strings = []
    base = hdr + strings_start
    for so in offsets:
        p = base + so
        b0 = axml[p]; p += 1
        if b0 & 0x80:
            p += 1
        b0 = axml[p]; p += 1
        if b0 & 0x80:
            slen = ((b0 & 0x7F) << 8) | axml[p]; p += 1
        else:
            slen = b0
        strings.append(axml[p : p + slen].decode("utf-8"))
    return hdr, sp_hdr, sp_size, flags, strings_start, strings


def _encode_utf8_axml_string(s: str) -> bytes:
    raw = s.encode("utf-8")
    u16len = len(s.encode("utf-16le")) // 2
    u8len = len(raw)
    if u16len >= 0x8000 or u8len >= 0x8000:
        raise ValueError(f"AXML UTF-8 string too long: u16={u16len}, u8={u8len}")
    out = bytearray()
    if u16len >= 0x80:
        out.append((u16len >> 8) | 0x80)
        out.append(u16len & 0xFF)
    else:
        out.append(u16len)
    if u8len >= 0x80:
        out.append((u8len >> 8) | 0x80)
        out.append(u8len & 0xFF)
    else:
        out.append(u8len)
    out.extend(raw)
    out.append(0)
    return bytes(out)


def _patch_axml_strings(axml: bytes, replacements: dict) -> bytes:
    hdr, sp_hdr, sp_size, flags, strings_start, strings = _decode_axml_string_pool(axml)
    new_strings = list(strings)
    for idx, val in replacements.items():
        if not (0 <= idx < len(new_strings)):
            raise ValueError(f"String index {idx} out of range ({len(new_strings)})")
        new_strings[idx] = val

    offsets = []
    blob = bytearray()
    for s in new_strings:
        offsets.append(len(blob))
        blob.extend(_encode_utf8_axml_string(s))
    while (strings_start + len(blob)) % 4 != 0:
        blob.append(0)

    new_sp_size = strings_start + len(blob)
    sp_chunk = bytearray()
    sp_chunk.extend(struct.pack("<HHI", 0x0001, sp_hdr, new_sp_size))
    sp_chunk.extend(struct.pack("<IIIII", len(new_strings), 0, flags, strings_start, 0))
    for off in offsets:
        sp_chunk.extend(struct.pack("<I", off))
    assert len(sp_chunk) == strings_start
    sp_chunk.extend(blob)
    assert len(sp_chunk) == new_sp_size

    tail = axml[hdr + sp_size :]
    new_total = hdr + new_sp_size + len(tail)
    out = bytearray(struct.pack("<HHI", 0x0003, hdr, new_total))
    out.extend(sp_chunk)
    out.extend(tail)
    return bytes(out)


def _verify_vector_axml(axml: bytes, expected_vw: float, expected_vh: float, idx1: int, idx2: int, exp_p1: str, exp_p2: str) -> None:
    hdr, _, _, _, _, strings = _decode_axml_string_pool(axml)
    if strings[idx1] != exp_p1 or strings[idx2] != exp_p2:
        raise ValueError("Re-decoded AXML pathData mismatch")
    # Walk every chunk to confirm exact chunk alignment and vector viewport floats
    pos = hdr
    total = len(axml)
    found_vw = found_vh = None
    while pos < total:
        ct, ch, cs = struct.unpack_from("<HHI", axml, pos)
        if cs == 0 or pos + cs > total:
            raise ValueError(f"Corrupt AXML chunk at 0x{pos:x} (size={cs})")
        if ct == 0x0102:  # START_ELEMENT
            _, name_idx = struct.unpack_from("<ii", axml, pos + 16)
            attr_start, attr_size, attr_count = struct.unpack_from("<HHH", axml, pos + 24)
            if strings[name_idx] == "vector":
                ap = pos + 16 + attr_start
                for _ in range(attr_count):
                    _, aname, _, _, _, atype, adata = struct.unpack_from("<iiiHBBI", axml, ap)
                    k = strings[aname]
                    if k == "viewportWidth" and atype == 0x04:
                        found_vw = struct.unpack("<f", struct.pack("<I", adata))[0]
                    elif k == "viewportHeight" and atype == 0x04:
                        found_vh = struct.unpack("<f", struct.pack("<I", adata))[0]
                    ap += attr_size
        pos += cs
    if found_vw is None or abs(found_vw - expected_vw) > 0.01 or abs(found_vh - expected_vh) > 0.01:
        raise ValueError(f"Viewport mismatch: got ({found_vw}, {found_vh}), expected ({expected_vw}, {expected_vh})")


def _build_logo_paths_from_stock(stock_apk: str) -> dict:
    with zipfile.ZipFile(stock_apk, "r") as zf:
        raw_ref = zf.read("res/drawable/xiaomi_os_logo.xml")
    _, _, _, _, _, strs = _decode_axml_string_pool(raw_ref)
    orig_p1, orig_p2 = strs[6], strs[7]
    subpaths = re.findall(r"[Mm][^Mm]*", orig_p1)
    hyper_subpaths = [sp for sp in subpaths if _subpath_min_x(sp) >= 1500.0]
    if len(hyper_subpaths) != 7:
        raise ValueError(f"Expected 7 stock Hyper subpaths, got {len(hyper_subpaths)}")
    hyper_path = "".join(hyper_subpaths)
    os_path = orig_p2

    combined_p1_3471 = NEWBIES_CANONICAL_3471 + hyper_path
    out = {}
    for name, (idx1, idx2, vw, vh, dec) in LOGO_AXML_TARGETS.items():
        target_w = vw * (3455.2 / 3471.0)
        s_fit = min(target_w / NEWBIES_TOTAL_W, vh / 492.0)
        tx = (vw - NEWBIES_TOTAL_W * s_fit) / 2.0 - NEWBIES_FULL_MIN_X * s_fit
        ty = (vh - 492.0 * s_fit) / 2.0
        p1 = _transform_svg_path(combined_p1_3471, s_fit, tx, ty, decimals=dec)
        p2 = _transform_svg_path(os_path, s_fit, tx, ty, decimals=dec)
        out[name] = (idx1, idx2, vw, vh, p1, p2)
    return out


def patch_settings_apk(src: str, dst: str) -> None:
    logo_map = _build_logo_paths_from_stock(src)
    buf = open(src, "rb").read()
    eocd_off = buf.rfind(b"PK\x05\x06")
    if eocd_off == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd_off + 12)
    if buf[cd_off - 16 : cd_off] != b"APK Sig Block 42":
        raise ValueError("APK Signing Block not found before CD")
    sig_blk_size = struct.unpack_from("<Q", buf, cd_off - 24)[0]
    sig_blk_start = cd_off - sig_blk_size - 8
    sig_blk = buf[sig_blk_start:cd_off]

    entries = []
    p = cd_off
    while p < cd_off + cd_size:
        if buf[p : p + 4] != b"PK\x01\x02":
            raise ValueError(f"Invalid CD signature at 0x{p:x}")
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
        cd_rec = bytearray(buf[p : p + 46 + nlen + elen + clen])
        entries.append((name, comp, crc, csz, usz, lh_off, cd_rec))
        p += 46 + nlen + elen + clen

    out_local = bytearray()
    new_cd = bytearray()
    dex_patched = False
    dex4_patched = False
    logos_patched = set()

    for idx, (name, comp, crc, csz, usz, lh_off, cd_rec) in enumerate(entries):
        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid LFH at 0x{lh_off:x} for {name}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        next_off = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end:next_off]

        if name in ("classes3.dex", "classes4.dex"):
            if comp != 0 or csz != usz:
                raise ValueError(f"Expected Stored {name}, got comp={comp}")
            dex = bytearray(buf[data_start : data_start + usz])
            if dex[:4] != b"dex\n":
                raise ValueError(f"Invalid {name} header")
            plist = PATCH_LIST if name == "classes3.dex" else DEX4_PATCH_LIST
            for label, code_off, start_pc, orig_words, patch_words in plist:
                assert len(orig_words) == len(patch_words), label
                patch_off = code_off + 16 + start_pc * 2
                orig_bytes = struct.pack(f"<{len(orig_words)}H", *orig_words)
                repl_bytes = struct.pack(f"<{len(patch_words)}H", *patch_words)
                cur = bytes(dex[patch_off : patch_off + len(orig_bytes)])
                if cur != orig_bytes:
                    raise ValueError(f"Mismatch in {label} at {name}+0x{patch_off:x}")
                dex[patch_off : patch_off + len(repl_bytes)] = repl_bytes
                print(f"Patched {label} @ {name}+0x{patch_off:x} ({len(orig_words)} words)")
            dex[12:32] = hashlib.sha1(dex[32:]).digest()
            struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
            new_crc = zlib.crc32(dex) & 0xFFFFFFFF
            payload = bytes(dex)
            new_usz = len(payload)
            new_csz = new_usz
            print(f"{name} patched: crc 0x{crc:08x}->0x{new_crc:08x}")
            if name == "classes3.dex":
                dex_patched = True
            else:
                dex4_patched = True
            modified = True
        elif name in logo_map:
            idx1, idx2, vw, vh, p1, p2 = logo_map[name]
            if comp == 0:
                axml = buf[data_start : data_start + csz]
            elif comp == 8:
                axml = zlib.decompress(buf[data_start : data_start + csz], -15)
            else:
                raise ValueError(f"Unsupported comp={comp} for {name}")
            new_axml = _patch_axml_strings(axml, {idx1: p1, idx2: p2})
            _verify_vector_axml(new_axml, vw, vh, idx1, idx2, p1, p2)
            new_crc = zlib.crc32(new_axml) & 0xFFFFFFFF
            new_usz = len(new_axml)
            if comp == 0:
                payload = new_axml
            else:
                co = zlib.compressobj(9, zlib.DEFLATED, -15)
                payload = co.compress(new_axml) + co.flush()
            new_csz = len(payload)
            logos_patched.add(name)
            print(f"Patched logo {name}: AXML {usz}->{new_usz} B, comp {csz}->{new_csz} B")
            modified = True
        else:
            modified = False

        align = 4096 if (comp == 0 and name.endswith(".so")) else (4 if comp == 0 else 1)
        lh = bytearray(buf[lh_off:data_start])
        cur_data_pos = len(out_local) + len(lh)
        if align > 1 and (cur_data_pos % align) != 0:
            pad = align - (cur_data_pos % align)
            lh.extend(b"\x00" * pad)
            struct.pack_into("<H", lh, 28, lh_elen + pad)
        new_lh_off = len(out_local)

        if modified:
            if not (flag & 0x08):
                struct.pack_into("<III", lh, 14, new_crc, new_csz, new_usz)
            out_local.extend(lh)
            out_local.extend(payload)
            if flag & 0x08:
                if trailer[:4] == b"PK\x07\x08":
                    dd = bytearray(trailer[:16])
                    struct.pack_into("<III", dd, 4, new_crc, new_csz, new_usz)
                    out_local.extend(dd)
                else:
                    dd = bytearray(trailer[:12])
                    struct.pack_into("<III", dd, 0, new_crc, new_csz, new_usz)
                    out_local.extend(dd)
            struct.pack_into("<III", cd_rec, 16, new_crc, new_csz, new_usz)
        else:
            out_local.extend(lh)
            out_local.extend(buf[data_start:raw_entry_end])
            if flag & 0x08:
                dd_len = 16 if trailer[:4] == b"PK\x07\x08" else 12
                out_local.extend(trailer[:dd_len])

        struct.pack_into("<I", cd_rec, 42, new_lh_off)
        new_cd.extend(cd_rec)

    if not dex_patched or not dex4_patched:
        raise ValueError(f"Missing required DEX entries (classes3={dex_patched}, classes4={dex4_patched})")
    if logos_patched != set(LOGO_AXML_TARGETS.keys()):
        raise ValueError(f"Missing logo entries: {set(LOGO_AXML_TARGETS.keys()) - logos_patched}")

    if len(out_local) % 4096 != 0:
        out_local.extend(b"\x00" * (4096 - (len(out_local) % 4096)))

    out = bytearray(out_local)
    out.extend(sig_blk)
    new_cd_off = len(out)
    out.extend(new_cd)
    eocd = bytearray(buf[eocd_off:])
    struct.pack_into("<II", eocd, 12, len(new_cd), new_cd_off)
    out.extend(eocd)

    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(dst, "wb") as f:
        f.write(out)

    # Full post-write verification
    with zipfile.ZipFile(dst, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed on {bad}")
        for info in zf.infolist():
            if info.compress_type == 0:
                lh_nlen, lh_elen = struct.unpack_from("<HH", out, info.header_offset + 26)
                d_off = info.header_offset + 30 + lh_nlen + lh_elen
                req = 4096 if info.filename.endswith(".so") else 4
                if d_off % req != 0:
                    raise ValueError(f"Unaligned Stored {info.filename} @ 0x{d_off:x} (need {req})")
        for name, (idx1, idx2, vw, vh, p1, p2) in logo_map.items():
            _verify_vector_axml(zf.read(name), vw, vh, idx1, idx2, p1, p2)

    print(f"Wrote {dst} ({len(out)} bytes), 4 DEX hooks (classes3+classes4) + 10 logo AXMLs + ZIP/Align/SigBlock: PASS")
    print(f"SHA256={hashlib.sha256(out).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_Settings.apk> <out_Settings.apk>")
        return 1
    patch_settings_apk(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
