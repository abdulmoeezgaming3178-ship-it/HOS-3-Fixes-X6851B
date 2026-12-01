#!/usr/bin/env python3
"""
patch_spmt_bypass.py - Goodix Optical Fingerprint SPMT Calibration Bypass Patcher
Target: Infinix Note 40 Pro (Infinix-X6851B / X6851B-OP), vendor/lib64/libgf_hal.so

USE CASE:
If your optical fingerprint sensor works normally on stock ROM, DO NOT use this patch.
If your optical fingerprint sensor is uncalibrated / broken on stock ROM (e.g. factory
calibration wiped, sensor replaced, or logcat reports:
  "[GF_HAL][SZFingerprintCore]: [prepareEnrollRequest] spmt is not pass, please to do the process of spmt"
  "the optic fp is not calibrated yet"
  "persist.vendor.sys.fp.goodix.spmt.flag=FAIL"
  Enrollment aborts with error code 1009 / GF_ERROR_CANCELED (0x400)
), apply this patch to bypass the SPMT calibration check and force Goodix HAL to proceed.

PATCH LOCATIONS in libgf_hal.so (ARM64):
1. 0x3b798 (_ZN6goodix6SZAlgo16getSpmtPassOrNotEPj):
   Original: 08 18 40 b9 (ldr w8, [x0, #0x18])
   Patched:  28 00 80 52 (mov w8, #1)  -> *out_spmt_pass is always 1 (PASS)
2. 0x3c12c (_ZN6goodix18SZFingerprintCore18prepareAuthRequestEPNS_15AuthenticateCmdE):
   Original: 48 01 00 35 (cbnz w8, #0x3c154)
   Patched:  0a 00 00 14 (b #0x3c154)   -> Never abort auth with 0x400
3. 0x3c1b8 (_ZN6goodix18SZFingerprintCore20prepareEnrollRequestEPNS_9EnrollCmdE):
   Original: 48 01 00 35 (cbnz w8, #0x3c1e0)
   Patched:  0a 00 00 14 (b #0x3c1e0)   -> Never abort enroll with 0x400
4. 0x3cba4 (_ZN6goodix8SZSensor4initEv):
   Original: 81 01 00 54 (b.ne #0x3cbd4)
   Patched:  1f 20 03 d5 (nop)           -> Sets persist.vendor.sys.fp.goodix.spmt.flag=PASS
"""

import sys
import os

PATCHES = [
    {
        "name": "SZAlgo::getSpmtPassOrNot force pass (1)",
        "offset": 0x3b798,
        "orig": bytes.fromhex("081840b9"),
        "patch": bytes.fromhex("28008052"),
    },
    {
        "name": "SZFingerprintCore::prepareAuthRequest bypass SPMT fail branch",
        "offset": 0x3c12c,
        "orig": bytes.fromhex("48010035"),
        "patch": bytes.fromhex("0a000014"),
    },
    {
        "name": "SZFingerprintCore::prepareEnrollRequest bypass SPMT fail branch",
        "offset": 0x3c1b8,
        "orig": bytes.fromhex("48010035"),
        "patch": bytes.fromhex("0a000014"),
    },
    {
        "name": "SZSensor::init force spmt_flag==1 / prop PASS",
        "offset": 0x3cba4,
        "orig": bytes.fromhex("81010054"),
        "patch": bytes.fromhex("1f2003d5"),
    },
]

def patch_libgf_hal(in_file, out_file=None):
    if out_file is None:
        out_file = in_file

    with open(in_file, "rb") as f:
        data = bytearray(f.read())

    print(f"[*] Reading {in_file} ({len(data)} bytes)...")

    for p in PATCHES:
        off = p["offset"]
        orig = p["orig"]
        patch = p["patch"]
        cur = data[off:off+len(orig)]
        if cur == orig:
            data[off:off+len(orig)] = patch
            print(f"  [+] Patched {p['name']} at 0x{off:x}: {orig.hex()} -> {patch.hex()}")
        elif cur == patch:
            print(f"  [i] Already patched: {p['name']} at 0x{off:x}")
        else:
            print(f"  [!] MISMATCH at 0x{off:x}: expected {orig.hex()}, found {cur.hex()}")
            return False

    with open(out_file, "wb") as f:
        f.write(data)

    print(f"[+] Output written to {out_file}")
    return True

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <path_to_libgf_hal.so> [output_path]")
        sys.exit(1)

    in_f = sys.argv[1]
    out_f = sys.argv[2] if len(sys.argv) > 2 else in_f + ".spmt_patched"
    if patch_libgf_hal(in_f, out_f):
        print("[+] SPMT Calibration bypass patch successfully applied!")
    else:
        print("[-] Patching failed.")
        sys.exit(1)
