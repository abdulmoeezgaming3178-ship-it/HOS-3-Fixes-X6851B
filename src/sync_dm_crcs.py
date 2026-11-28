#!/usr/bin/env python3
"""
Synchronize ART 015 DexFiles CRCs inside MiuiSystemUI.dm (primary.prof) with the
patched MiuiSystemUI.apk so Android 16 ART keeps [status=speed-profile] on first-boot.

Safe whenever MiuiSystemUI.apk DEX patches modify only method bytecode in place
without changing class_def, type_id, or method_id indices.

Usage:
    python sync_dm_crcs.py <patched_apk> <dm_file>
"""
import hashlib
import os
import struct
import sys
import zipfile
import zlib


def sync_dm(apk_path: str, dm_path: str) -> None:
    apk_base = os.path.basename(apk_path)
    dex_crcs = {}
    with zipfile.ZipFile(apk_path, "r") as zf:
        for zi in zf.infolist():
            if zi.filename.endswith(".dex"):
                key = apk_base if zi.filename == "classes.dex" else f"{apk_base}!{zi.filename}"
                dex_crcs[key] = zi.CRC

    with zipfile.ZipFile(dm_path, "r") as zf:
        entries = [(zi, zf.read(zi.filename)) for zi in zf.infolist()]

    updated = []
    for zi, data in entries:
        if zi.filename == "primary.prof":
            prof = bytearray(data)
            if prof[:8] != b"pro\x00015\x00":
                raise ValueError(f"Unsupported profile header: {prof[:8]!r}")
            nsec = struct.unpack_from("<I", prof, 8)[0]
            patched_any = False
            for s in range(nsec):
                stype, soff, ssz, sinfl = struct.unpack_from("<IIII", prof, 12 + s * 16)
                if stype == 0:  # DexFiles section
                    if sinfl != 0:
                        raise ValueError("Compressed DexFiles section not expected")
                    # Format: uint16 num_dex_files, followed by records:
                    #   uint32 dex_checksum, uint32 num_type_ids, uint32 num_method_ids, uint16 name_len, bytes[name_len]
                    num_dex = struct.unpack_from("<H", prof, soff)[0]
                    p = soff + 2
                    for _ in range(num_dex):
                        old_crc, ntypes, nmethods, nlen = struct.unpack_from("<IIIH", prof, p)
                        dname = bytes(prof[p + 14 : p + 14 + nlen]).decode("utf-8")
                        if dname not in dex_crcs:
                            raise ValueError(f"DEX key {dname!r} not found in {apk_path}: {dex_crcs}")
                        new_crc = dex_crcs[dname]
                        struct.pack_into("<I", prof, p, new_crc)
                        print(f"Synced {dname}: 0x{old_crc:08x} -> 0x{new_crc:08x}")
                        p += 14 + nlen
                    if p != soff + ssz:
                        raise ValueError(f"DexFiles parse mismatch: ended at {p}, expected {soff + ssz}")
                    patched_any = True
            if not patched_any:
                raise ValueError("DexFiles section not found in primary.prof")
            updated.append((zi, bytes(prof)))
        else:
            updated.append((zi, data))

    tmp = dm_path + ".tmp"
    with zipfile.ZipFile(tmp, "w") as zout:
        for zi, data in updated:
            nzi = zipfile.ZipInfo(zi.filename)
            nzi.compress_type = zi.compress_type
            zout.writestr(nzi, data, compress_type=zi.compress_type)
    os.replace(tmp, dm_path)

    with zipfile.ZipFile(dm_path, "r") as zf:
        if zf.testzip() is not None:
            raise ValueError("DM ZIP verification failed")
    raw = open(dm_path, "rb").read()
    print(f"Wrote {dm_path} ({len(raw)} bytes), SHA256={hashlib.sha256(raw).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <patched_apk> <dm_file>")
        return 1
    sync_dm(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
