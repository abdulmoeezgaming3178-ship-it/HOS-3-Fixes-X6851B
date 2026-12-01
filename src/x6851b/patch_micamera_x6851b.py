#!/usr/bin/env python3
"""
X6851B (MT6855) patcher for:
1. HyperOS 3 MiuiCamera.apk (OS3.0.6.0.WMFMIXM, versionCode 640003700)
   - Normalizes Xiaomi proprietary SessionConfiguration operatingMode (0x8004 Video EIS,
     0x8005/0x900c Pro, 0x8019 Slow Motion, etc.) to SESSION_REGULAR (0) in LI9/b;->b
     (classes2.dex @ 0x24e628) so X6851B's MT6855 Camera HAL never rejects mode switches
     with Unsupported operationMode (-ENODEV).
   - Restores 720P ("5") default slow-motion quality and exposes both 720P (1280x720@240)
     and 1080P (1920x1080@120) on Rear Slow Motion + 720P (1280x720@120) on Front Slow
     Motion, matching X6851B's com.mediatek.smvrfeature.availableSmvrModes.
   - Keeps 2K (2560x1440, QUALITY_QHD = 11) video support on Rear & Front, 1088->1080
     60fps HFPS normalization, MTK SMVR high-speed range bypass, beautyVersion 2->3, and
     LK7/a non-Xiaomi fallback.
2. Stock X6851B /vendor/lib64/[mt6855/]libmtkcam_pipelinemodel_session.so
   - Patches offset 0x34764 (cbnz w21, #0x34be0 -> nop) in
     IPipelineModelSessionFactory::createPipelineModelSession so any vendor
     operationMode (!= 1) falls through to normal pipeline session creation instead of
     failing with "Unsupported operationMode:0x%x".
"""
import hashlib
import os
import shutil
import struct
import zlib

BASE_DIR = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B"
REPO_APK = os.path.join(BASE_DIR, "repo", "product", "priv-app", "MiuiCamera", "MiuiCamera.apk")
OUT_APK = os.path.join(BASE_DIR, "work", "re_fixes", "MiuiCamera_x6851b.apk")
STAGE_APK = os.path.join(BASE_DIR, "kitchen_stage_v3", "product", "priv-app", "MiuiCamera", "MiuiCamera.apk")

STOCK_SESSION_SO = os.path.join(BASE_DIR, "work", "re_fixes", "libmtkcam_pipelinemodel_session.so")
OUT_SESSION_SO = os.path.join(BASE_DIR, "work", "re_fixes", "libmtkcam_pipelinemodel_session_patched.so")
STAGE_SESSION_SO_1 = os.path.join(BASE_DIR, "kitchen_stage_v3", "vendor", "lib64", "libmtkcam_pipelinemodel_session.so")
STAGE_SESSION_SO_2 = os.path.join(BASE_DIR, "kitchen_stage_v3", "vendor", "lib64", "mt6855", "libmtkcam_pipelinemodel_session.so")

# Transforming from repo's X6871-patched MiuiCamera.apk to X6851B-patched MiuiCamera.apk:
DEX_TRANSFORMS = {
    "classes.dex": [
        # 1. 0x4C3178 (Lb0/d0;.getComponentValue): use "5" (6e 14) instead of "6" (7f 14) as default fallback
        (
            0x4C3178 + 10,
            bytes.fromhex("1a 02 7f 14"),
            bytes.fromhex("1a 02 6e 14"),
        ),
        # 2. 0x4C3280 (Lb0/d0;.getDefaultValue): restore stock "5" (6e 14) instead of "6" (7f 14)
        (
            0x4C3280,
            bytes.fromhex("1a 00 7f 14 11 00"),
            bytes.fromhex("1a 00 6e 14 11 00"),
        ),
        # 3. 0x4C33DA (Lb0/d0;.b): restore stock LA/M;.b(v2, v11) so Rear Slow Motion offers BOTH 720P (240fps) and 1080P (120fps)
        (
            0x4C33DA,
            bytes.fromhex("00 00 00 00 00 00 00 00"),
            bytes.fromhex("71 20 b3 00 b2 00 0c 0b"),
        ),
    ],
    "classes2.dex": [
        # 13. 0x24E628 (LI9/b;->b, coff=0x24e5f8, pc=0x0010..0x0014):
        # Replace const-string v0, "handler"; invoke-static {v6, v0}, Intrinsics.checkNotNullParameter
        # with const/4 v2, 0 (12 02) + 4 NOPs so SessionConfiguration always receives sessionType = 0 (SESSION_REGULAR).
        (
            0x24E628,
            bytes.fromhex("1a 00 bb a7 71 20 19 ee 06 00"),
            bytes.fromhex("12 02 00 00 00 00 00 00 00 00"),
        ),
    ],
}


def patch_apk():
    os.makedirs(os.path.dirname(OUT_APK), exist_ok=True)
    shutil.copyfile(REPO_APK, OUT_APK)
    buf = bytearray(open(OUT_APK, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)

    entries = {}
    p = cd_off
    while p < cd_off + cd_size:
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
        if name in DEX_TRANSFORMS:
            entries[name] = (p, comp, crc, csz, usz, lh_off)
        p += 46 + nlen + elen + clen

    for dex_name, patches in DEX_TRANSFORMS.items():
        cd_pos, comp, old_crc, csz, usz, lh_off = entries[dex_name]
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        dex_start = lh_off + 30 + lh_nlen + lh_elen
        dex = bytearray(buf[dex_start : dex_start + usz])

        for off, orig, repl in patches:
            cur = bytes(dex[off : off + len(orig)])
            if cur != orig:
                raise ValueError(f"{dex_name} @ 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}")
            dex[off : off + len(repl)] = repl

        dex[12:32] = hashlib.sha1(dex[32:]).digest()
        struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
        new_crc = zlib.crc32(dex) & 0xFFFFFFFF
        buf[dex_start : dex_start + usz] = dex
        struct.pack_into("<I", buf, lh_off + 14, new_crc)
        struct.pack_into("<I", buf, cd_pos + 16, new_crc)
        print(f"{dex_name} CRC: 0x{old_crc:08x} -> 0x{new_crc:08x}")

    with open(OUT_APK, "wb") as f:
        f.write(buf)
    os.makedirs(os.path.dirname(STAGE_APK), exist_ok=True)
    shutil.copyfile(OUT_APK, STAGE_APK)
    print(f"Patched APK -> {OUT_APK} (SHA256={hashlib.sha256(buf).hexdigest()})")


def patch_session_so():
    # Save backup of stock libmtkcam_pipelinemodel_session.so
    bkp_dir = os.path.join(BASE_DIR, "backups", "x6851b_stock_vendor")
    os.makedirs(bkp_dir, exist_ok=True)
    bkp_path = os.path.join(bkp_dir, "libmtkcam_pipelinemodel_session.so.orig")
    if not os.path.exists(bkp_path):
        shutil.copyfile(STOCK_SESSION_SO, bkp_path)

    so = bytearray(open(STOCK_SESSION_SO, "rb").read())
    off = 0x34764
    orig = bytes.fromhex("f5 23 00 35")  # cbnz w21, #0x34be0
    repl = bytes.fromhex("1f 20 03 d5")  # nop
    cur = bytes(so[off : off + 4])
    if cur != orig:
        raise ValueError(f"libmtkcam_pipelinemodel_session.so @ 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}")
    so[off : off + 4] = repl
    with open(OUT_SESSION_SO, "wb") as f:
        f.write(so)
    for dst in (STAGE_SESSION_SO_1, STAGE_SESSION_SO_2):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(OUT_SESSION_SO, dst)
    print(f"Patched libmtkcam_pipelinemodel_session.so -> {OUT_SESSION_SO} (SHA256={hashlib.sha256(so).hexdigest()})")


if __name__ == "__main__":
    patch_apk()
    patch_session_so()
