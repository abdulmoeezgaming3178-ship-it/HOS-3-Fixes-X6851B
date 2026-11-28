#!/usr/bin/env python3
"""
In-place DEX patcher for HyperOS 3 MiuiCamera.apk (OS3.0.6.0.WMFMIXM,
versionCode 640003700) on Infinix X6871 (MT6895).

Modifies Stored classes.dex, classes2.dex, and classes4.dex in place without
disturbing the APK Signing Block (v3 certificate preserved; safe for
/product/priv-app boot with oat/ removed):

  classes.dex:
  1. 0x4c3178 (Lb0/d0;.getComponentValue(I)Ljava/lang/String;, coff=0x4c3168):
     Change default slow-motion quality from "5" (720P) to "6" (1080P) and
     validate every stored value against mItems, falling back to mItems.get(0).p
     instead of hardcoded "5". Allows Rear (1080P@120/240 only) and Front
     (720P@120 only) to switch cleanly without selecting an unsupported size.
  2. 0x4c3280 (Lb0/d0;.getDefaultValue(I)Ljava/lang/String;, coff=0x4c3270):
     Change default slow-motion quality string from "5" (720P) to "6" (1080P).
  3. 0x4c33da (Lb0/d0;.b(Ljava/lang/Object;)V, coff=0x4c32d0, pc 0x007d..0x0080):
     NOP LA/M;.b(v2, v11) + move-result-object v11 on the rear 1920x1080:120
     branch so Rear slow motion exposes only 1080P (matching X6871 HAL SMVR
     configs 1920x1080@120/240), while Front (pc 0x0109..0x0149) keeps 720P.
  4. 0x4c79c6 (Lb0/j0;.l(IZ)Lcom/android/camera/data/data/d;, coff=0x4c796c,
     pc 0x0025..0x0056):
     Map quality codes 1822 (7@30) -> "7" and 1852 (7@60) -> Lb0/j0;.G(1792, 60)
     ("7,60") in place of unused 8K slots (0xbb918 / 0xbb91e) so mItems passes
     checkValueValid() for Front 2K (2560x1440) @ 30fps and 60fps.
  5. 0x4c8366 (Lb0/j0;.j(...), coff=0x4c8250, pc 0x0083..0x00ae):
     Gate the 1822/1852 (quality 7 @ 30/60fps) branch on
     CamcorderProfile.hasProfile(camId, 11) (QUALITY_QHD) and Size(2560, 1440)
     instead of Xiaomi 2.8K (2816x1584) + K3(). Enables 2K@30 and 2K@60 on
     Front camera (cameraId=1, gc32e1 mode[6] 3264x2448@60) while keeping Rear
     camera (cameraId=0, no QUALITY_QHD profile) cleanly at 720P/1080P/4K.
  6. 0x4f3e3c (Lcom/android/camera/data/data/j;.f(II), coff=0x4f3ddc, pc 0x0028):
     Remap quality 7 from 1010 (TIME_LAPSE_4KDCI) to 11 (QUALITY_QHD, 2560x1440
     50 Mbps in /odm/etc/media_profiles_V1_0.xml for cameraId=1).

  classes2.dex:
  7. 0x2efcf8 (LZ5/d;.Z(Landroid/util/Size;)[Landroid/util/Range;, coff=0x2efce8,
     pc 0x0000..0x0007):
     Replace the unconditional StreamConfigurationMap.getHighSpeedVideoFpsRangesFor
     call with const/4 v0, 0 + NOPs. X6871 MTK HAL exposes high-speed slow motion
     exclusively via com.mediatek.smvrfeature.availableSmvrModes and leaves standard
     availableHighSpeedVideoConfigurations empty, which otherwise threw
     IllegalArgumentException("Size 1920x1080 does not support high speed video
     recording") before reaching the MTK SMVR parser at pc 0x000d.
  8. 0x31d346 (LZ5/I0;.<init>(III)V, coff=0x31d324, pc 0x0009..0x0015):
     Normalize height 1088 to 1080 when constructing MiCustomFpsRange (LZ5/I0)
     from com.mediatek.streamingfeature.availableHfpsMaxResolutions. X6871 HAL
     reports 1080p@60 as macroblock-aligned 1920x1088@60, which failed exact
     height == 1080 checks in Lb0/j0;.y() and LZ5/P$r;.a().
  9. 0x2f1352 (LZ5/d;.m()I, coff=0x2f12f0, pc 0x0029):
     Change fallback beautyVersion from 2 (const/4 v0, 2) to 3 (const/4 v0, 3)
     when Xiaomi vendor tag xiaomi.beauty.beautyVersion is absent from MTK HAL
     CameraCharacteristics. Satisfies LZ5/e;.n1() (>= 3) so ComponentRunningShine
     (Lf0/b0;.b()) emits shineType "2" (BeautySmoothLevelFragment) alongside "7"
     (FragmentFilter) instead of removed legacy shineType "1", preventing
     RuntimeException("unknown beauty type: 1") in FragmentBeauty.initView().

  classes4.dex:
 10. 0x1a599c (LA8/b;.i(), coff=0x1a5908, pc 0x0042):
     38 01 0e 00 (if-eqz v1, +0x000e -> 0x0050)
     ->
     29 00 0e 00 (goto/16 +0x000e -> 0x0050)
     Routes missing com.mi.device.Infinix-x6871 into Xiaomi's built-in non-Xiaomi
     Camera2 fallback (LK7/a, LA8/b.b = Boolean.FALSE) instead of showing the
     3-second incompatible-device exit dialog.
 11. 0x2f2364 (Common.n6()Z, coff=0x2f2354):
     Return true (const/4 v0, 1) to enable 4K@30 and 4K@60 video recording
     (HAL supports 3840x2160@30 and availableHfpsMaxResolutions [3840, 2160, 60]).
 12. 0x2f3f00 (Common.Y()S, coff=0x2f3ef0) and 0x2f3f1c (Common.H0()S, coff=0x2f3f0c):
     Return 120 (front slow-motion max FPS; HAL SMVR 1280x720@120) and 240
     (rear slow-motion max FPS; HAL SMVR 1920x1080@120 and 1920x1080@240).

Usage:
    python patch_micamera.py <stock_MiuiCamera.apk> <out_MiuiCamera.apk>
"""
import hashlib
import os
import shutil
import struct
import sys
import zlib


DEX_PATCHES = {
    "classes.dex": [
        # Lb0/d0;.getComponentValue(I)Ljava/lang/String; (coff=0x4c3168, insns=0x4c3178)
        (
            0x4C3178,
            bytes.fromhex(
                "54 30 1e a6 1b 01 c7 02 01 00 1a 02 6e 14 6e 30 9b e9 10 02 0c 00 "
                "38 00 1f 00 6e 20 bb ef 20 00 0a 01 39 01 19 00 6e 30 1e d1 43 00 "
                "0a 04 39 04 13 00 54 33 0d a6 1a 04 2e 31 1a 01 cc 12 71 30 3b 01 "
                "04 01 0c 04 12 00 23 00 d5 30 71 30 75 dd 43 00 28 02 07 02 11 02"
            ),
            bytes.fromhex(
                "54 30 1e a6 1b 01 c7 02 01 00 1a 02 7f 14 6e 30 9b e9 10 02 0c 00 "
                "38 00 1f 00 6e 30 1e d1 43 00 0a 04 39 04 19 00 54 34 1d a6 38 04 "
                "16 00 72 10 01 f2 04 00 0a 01 39 01 10 00 12 01 72 20 fe f1 14 00 "
                "0c 02 1f 02 c6 21 54 22 3a a6 00 00 00 00 00 00 28 02 07 02 11 02"
            ),
        ),
        # Lb0/d0;.getDefaultValue(I)Ljava/lang/String; (coff=0x4c3270, insns=0x4c3280)
        (0x4C3280, bytes.fromhex("1a 00 6e 14 11 00"), bytes.fromhex("1a 00 7f 14 11 00")),
        # Lb0/d0;.b(Ljava/lang/Object;)V (coff=0x4c32d0, pc=0x007d..0x0080)
        (0x4C33DA, bytes.fromhex("71 20 b3 00 b2 00 0c 0b"), bytes.fromhex("00 00 00 00 00 00 00 00")),
        # Lb0/j0;.l(IZ)Lcom/android/camera/data/data/d; (coff=0x4c796c, pc=0x0025..0x0056)
        (
            0x4C79C6,
            bytes.fromhex(
                "14 00 18 b9 0b 00 32 06 20 00 14 00 1e b9 0b 00 32 06 07 00 "
                "12 06 07 61 01 20 29 00 d3 00 "
                "60 06 a1 39 71 00 af e6 00 00 0c 00 60 01 2a 3c 6e 20 88 12 10 00 0c 00 1a 01 47 14 "
                "07 05 01 60 07 16 07 51 29 00 bf 00 "
                "60 06 a0 39 71 00 af e6 00 00 0c 00 60 01 29 3c 6e 20 88 12 10 00 0c 00 1a 01 48 14 28 ec"
            ),
            bytes.fromhex(
                "13 00 3c 07 00 00 32 06 20 00 13 00 1e 07 00 00 32 06 07 00 "
                "12 06 07 61 01 20 29 00 d3 00 "
                "60 06 9c 39 71 00 af e6 00 00 0c 00 60 01 2e 3c 6e 20 88 12 10 00 0c 00 1a 01 a3 14 "
                "07 05 01 60 07 16 07 51 29 00 bf 00 "
                "60 06 9d 39 13 01 00 07 71 20 d4 d1 31 00 0c 01 07 10 "
                "00 00 00 00 00 00 00 00 00 00 28 ec"
            ),
        ),
        # Lb0/j0;.j(...) (coff=0x4c8250, pc=0x0083..0x00ae): Front 2K (2560x1440) @ 30/60fps
        (
            0x4C8366,
            bytes.fromhex(
                "71 10 64 10 0c 00 0a 00 38 00 46 00 52 66 1a a6 71 10 33 d6 06 00 0a 06 "
                "39 06 03 00 28 3c 22 06 ef 09 13 00 00 0b 13 01 30 06 70 30 53 1e 06 01 "
                "72 20 fb f1 68 00 0a 06 39 06 03 00 28 2c 71 00 a6 f8 00 00 0a 06 38 06 "
                "09 00 71 00 a5 f8 00 00 0a 06 39 06 03 00 28 1f"
            ),
            bytes.fromhex(
                "13 00 0b 00 71 20 cb 19 0b 00 0a 00 38 00 44 00 "
                "00 00 00 00 00 00 00 00 00 00 00 00 00 00 "
                "22 06 ef 09 13 00 00 0a 13 01 a0 05 70 30 53 1e 06 01 "
                "72 20 fb f1 68 00 0a 06 39 06 03 00 28 2c "
                "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00"
            ),
        ),
        # Lcom/android/camera/data/data/j;.f(II) (coff=0x4f3ddc, pc=0x0028): 1010 -> 11 (QUALITY_QHD)
        (0x4F3E3C, bytes.fromhex("13 03 f2 03"), bytes.fromhex("13 03 0b 00")),
    ],
    "classes2.dex": [
        # LZ5/d;.Z(Landroid/util/Size;)[Landroid/util/Range; (coff=0x2efce8, insns=0x2efcf8)
        (
            0x2EFCF8,
            bytes.fromhex("6e 10 86 37 09 00 0c 00 6e 20 42 3f a0 00 0c 00"),
            bytes.fromhex("12 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00"),
        ),
        # LZ5/I0;.<init>(III)V (coff=0x31d324, insns=0x31d334, pc=0x0009..0x0015)
        (
            0x31D346,
            bytes.fromhex(
                "3d 02 05 00 59 02 39 55 0e 00 22 00 fa 27 1a 01 3b a8 70 20 b2 e6 10 00 27 00"
            ),
            bytes.fromhex(
                "3d 02 0d 00 13 03 40 04 33 32 04 00 13 02 38 04 59 02 39 55 00 00 00 00 0e 00"
            ),
        ),
        # LZ5/d;.m()I (coff=0x2f12f0, insns=0x2f1300, pc=0x0029): fallback beautyVersion 2 -> 3
        (0x2F1352, bytes.fromhex("12 20"), bytes.fromhex("12 30")),
    ],
    "classes4.dex": [
        # LA8/b;.i() (coff=0x1a5908, pc=0x0042)
        (0x1A599C, bytes.fromhex("38 01 0e 00"), bytes.fromhex("29 00 0e 00")),
        # Common.n6()Z (coff=0x2f2354, insns=0x2f2364)
        (0x2F2364, bytes.fromhex("20 00 c1 27 0f 00"), bytes.fromhex("12 10 00 00 0f 00")),
        # Common.Y()S (coff=0x2f3ef0, insns=0x2f3f00)
        (0x2F3F00, bytes.fromhex("62 00 b9 fd 58 00 b8 fd 0f 00"), bytes.fromhex("13 00 78 00 00 00 00 00 0f 00")),
        # Common.H0()S (coff=0x2f3f0c, insns=0x2f3f1c)
        (0x2F3F1C, bytes.fromhex("62 00 b9 fd 58 00 b8 fd 0f 00"), bytes.fromhex("13 00 f0 00 00 00 00 00 0f 00")),
    ],
}


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_MiuiCamera.apk> <out_MiuiCamera.apk>")
        return 1

    src, dst = sys.argv[1], sys.argv[2]
    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    shutil.copyfile(src, dst)
    buf = bytearray(open(dst, "rb").read())

    eocd = buf.rfind(b"PK\x05\x06")
    if eocd == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)

    entries = {}
    p = cd_off
    while p < cd_off + cd_size:
        if buf[p : p + 4] != b"PK\x01\x02":
            raise ValueError(f"Invalid CD header at 0x{p:x}")
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
        if name in DEX_PATCHES:
            entries[name] = (p, comp, crc, csz, usz, lh_off)
        p += 46 + nlen + elen + clen

    for dex_name, patches in DEX_PATCHES.items():
        if dex_name not in entries:
            raise ValueError(f"{dex_name} not found in APK")
        cd_pos, comp, old_crc, csz, usz, lh_off = entries[dex_name]
        if comp != 0 or csz != usz:
            raise ValueError(f"Expected Stored {dex_name}, got comp={comp}")

        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid local header at 0x{lh_off:x}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        dex_start = lh_off + 30 + lh_nlen + lh_elen
        dex = bytearray(buf[dex_start : dex_start + usz])
        if dex[:4] != b"dex\n":
            raise ValueError(f"{dex_name} does not start with DEX magic")

        for off, orig, repl in patches:
            assert len(orig) == len(repl), f"Length mismatch in {dex_name} at 0x{off:x}"
            cur = bytes(dex[off : off + len(orig)])
            if cur != orig:
                raise ValueError(
                    f"Unexpected bytes in {dex_name} at 0x{off:x}:\n"
                    f"  got:      {cur.hex(' ')}\n"
                    f"  expected: {orig.hex(' ')}"
                )
            dex[off : off + len(repl)] = repl

        dex[12:32] = hashlib.sha1(dex[32:]).digest()
        struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)

        new_crc = zlib.crc32(dex) & 0xFFFFFFFF
        buf[dex_start : dex_start + usz] = dex
        struct.pack_into("<I", buf, lh_off + 14, new_crc)
        struct.pack_into("<I", buf, cd_pos + 16, new_crc)
        print(f"{dex_name} CRC: 0x{old_crc:08x} -> 0x{new_crc:08x}")

    with open(dst, "wb") as f:
        f.write(buf)

    print(f"Wrote {dst}")
    print(f"SHA256={hashlib.sha256(buf).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
