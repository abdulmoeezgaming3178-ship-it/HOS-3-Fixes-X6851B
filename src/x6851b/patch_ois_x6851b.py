#!/usr/bin/env python3
"""
Native Hardware OIS enabler for Infinix Note 40 Pro+ 5G (Infinix-X6851B / MT6855 S5KHM6SX):
1. vendor/lib64/mt6855/libcam.halsensor.so
   - Patches constructCustStaticMetadata_PLATFORM_LENS_SENSOR_DRVNAME_S5KHM6SX_MIPI_RAW
     (0x119aac..0x119ad4) so Camera 0 advertises standard Camera2
     android.lens.info.availableOpticalStabilization = [0, 1] (OFF, ON) instead of [0].
     This enables MiuiCamera's built-in OIS detection (isSupportOIS / Z5/e.p2) and exposes
     hardware OIS to GCam and third-party Camera2 apps.
2. vendor/lib64/mt6855/libcam.hal3a.v3.so
   - Patches NS3Av3::Hal3AAdapter3::parseCustomMeta (0x289d8..0x289e4) so non-Transsion apps
     (MiuiCamera, GCam, Instagram, etc.) that don't pass proprietary com.transsion.tranOisMode
     engage SensorHub OIS (mode 3: auto OIS capture mode 0x69/{1} for Photo/Portrait/Pro,
     OIS video mode 0x69/{0} for Video recording + EOisCmd_ResumeOis_sensorhub 0x65) instead
     of unconditionally calling EOisCmd_SuspendOis_sensorhub (0x66) on frame 1.
   - Preserves com.transsion.tranOisMode (factory calibration/fwupdate/suspend) and
     vendor.debug.force.disable.ois=1 override.
"""
import hashlib
import subprocess
from pathlib import Path

VENDOR_MT = Path("/home/abdul/RomTools/ROM_WORKDIR/hos3/erofs/vendor/lib64/mt6855")


def patch_halsensor() -> None:
    so_path = VENDOR_MT / "libcam.halsensor.so"
    buf = bytearray(so_path.read_bytes())
    off = 0x119AAC
    # Original 10 instructions (0x119aac..0x119ad4):
    #   119aac: sub x0, x29, #0x50       (d10143a0)
    #   119ab0: bl  IEntry::tag()        (9400bf00)
    #   119ab4: mov w1, w0               (2a0003e1)
    #   119ab8: sub x2, x29, #0x50       (d10143a2)
    #   119abc: mov x0, x19              (aa1303e0)
    #   119ac0: bl  IMetadata::update    (9400bec0)
    #   119ac4: cbz w0, 0x119b14         (34000280)
    #   119ac8: mov w20, w0              (2a0003f4)
    #   119acc: adrp x19, 0x14b000       (d0000193)
    #   119ad0: ldr x19, [x19, #304]     (f9409a73)
    orig = bytes.fromhex(
        "a04301d1 00bf0094 e103002a a24301d1 e00313aa "
        "c0be0094 80020034 f403002a 930100d0 739a40f9"
    )
    # Replacement 10 instructions (push_back(1), update(0x90003, entry), b 0x119b14):
    #   119aac: mov  w8, #1              (52800028)
    #   119ab0: strb w8, [sp, #16]       (390043e8)
    #   119ab4: sub  x0, x29, #0x50      (d10143a0)
    #   119ab8: add  x1, sp, #0x10       (910043e1)
    #   119abc: bl   0x1495f0            (9400becd) -> IEntry::push_back(u8)
    #   119ac0: add  w1, w22, #2         (11000ac1) -> 0x90003
    #   119ac4: sub  x2, x29, #0x50      (d10143a2)
    #   119ac8: mov  x0, x19             (aa1303e0)
    #   119acc: bl   0x1495c0            (9400bebd) -> IMetadata::update
    #   119ad0: b    0x119b14            (14000011) -> ~IEntry()
    repl = bytes.fromhex(
        "28008052 e8430039 a04301d1 e1430091 cdbe0094 "
        "c10a0011 a24301d1 e00313aa bdbe0094 11000014"
    )
    assert len(orig) == 40 and len(repl) == 40
    cur = bytes(buf[off : off + len(orig)])
    if cur == orig:
        buf[off : off + len(repl)] = repl
        so_path.write_bytes(buf)
        print("libcam.halsensor.so: patched S5KHM6SX availableOpticalStabilization -> [0, 1]")
    elif cur == repl:
        print("libcam.halsensor.so: already patched (idempotent)")
    else:
        raise ValueError(f"libcam.halsensor.so @ 0x{off:x}: unexpected bytes {cur.hex()}")

    print("  SHA256:", hashlib.sha256(so_path.read_bytes()).hexdigest())
    dis = subprocess.check_output(
        ["aarch64-linux-gnu-objdump", "-d", "--demangle", "--start-address=0x119a98", "--stop-address=0x119ad8", str(so_path)],
        text=True,
    )
    print(dis)


def patch_hal3a() -> None:
    so_path = VENDOR_MT / "libcam.hal3a.v3.so"
    buf = bytearray(so_path.read_bytes())
    off = 0x289D8
    # Original 3 instructions (0x289d8..0x289e4):
    #   289d8: tbnz w27, #0, 0x28c18     (3700121b)
    #   289dc: movi v0.2d, #0x0          (6f00e400)
    #   289e0: stp  q0, q0, [sp, #80]    (ad0283e0)
    orig = bytes.fromhex("1b120037 00e4006f e08302ad")
    # Replacement 3 instructions (route non-Transsion apps into state-cached OIS mode 3):
    #   289d8: mov w24, #-1              (12800018)
    #   289dc: mov w21, #3               (52800075)
    #   289e0: b   0x28a5c               (1400001f)
    repl = bytes.fromhex("18008012 75008052 1f000014")
    assert len(orig) == 12 and len(repl) == 12
    cur = bytes(buf[off : off + len(orig)])
    if cur == orig:
        buf[off : off + len(repl)] = repl
        so_path.write_bytes(buf)
        print("libcam.hal3a.v3.so: patched parseCustomMeta -> auto SensorHub OIS (Capture/Video + Resume)")
    elif cur == repl:
        print("libcam.hal3a.v3.so: already patched (idempotent)")
    else:
        raise ValueError(f"libcam.hal3a.v3.so @ 0x{off:x}: unexpected bytes {cur.hex()}")

    print("  SHA256:", hashlib.sha256(so_path.read_bytes()).hexdigest())
    dis = subprocess.check_output(
        ["aarch64-linux-gnu-objdump", "-d", "--demangle", "--start-address=0x289c8", "--stop-address=0x289ec", str(so_path)],
        text=True,
    )
    print(dis)


if __name__ == "__main__":
    patch_halsensor()
    patch_hal3a()
