import os
import shutil
import struct
import hashlib
import zlib

src = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\repo\system_ext\priv-app\MiuiSystemUI\MiuiSystemUI.apk"
dst = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\work\MiuiSystemUI.apk"

shutil.copyfile(src, dst)
buf = bytearray(open(dst, "rb").read())

eocd = buf.rfind(b"PK\x05\x06")
if eocd == -1:
    raise ValueError("ZIP EOCD not found")
cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)

# Find classes3.dex
target = None
p = cd_off
while p < cd_off + cd_size:
    if buf[p:p+4] != b"PK\x01\x02":
        raise ValueError(f"Invalid CD header at 0x{p:x}")
    comp = struct.unpack_from("<H", buf, p + 10)[0]
    crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
    nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
    lh_off = struct.unpack_from("<I", buf, p + 42)[0]
    name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
    if name == "classes3.dex":
        target = (p, comp, crc, csz, usz, lh_off)
        break
    p += 46 + nlen + elen + clen

if not target:
    raise ValueError("classes3.dex not found")

cd_pos, comp, old_crc, csz, usz, lh_off = target
lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
dex_start = lh_off + 30 + lh_nlen + lh_elen
dex = bytearray(buf[dex_start : dex_start + usz])

# Revert 6a 01 c8 4f -> 6a 00 c8 4f at 0x3F60FE
cur = bytes(dex[0x3F60FE : 0x3F60FE + 4])
assert cur == bytes.fromhex("6a 01 c8 4f"), f"Unexpected bytes: {cur.hex()}"

dex[0x3F60FE : 0x3F60FE + 4] = bytes.fromhex("6a 00 c8 4f")
print("Reverted ChargeUtils.SUPPORT_WIRELESS_CHARGE to true (6a 00 c8 4f)")

# Recalculate SHA1 and Adler32 checksums
dex[12:32] = hashlib.sha1(dex[32:]).digest()
struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)

# Recalculate CRC32
new_crc = zlib.crc32(dex) & 0xFFFFFFFF
buf[dex_start : dex_start + usz] = dex
struct.pack_into("<I", buf, lh_off + 14, new_crc)
struct.pack_into("<I", buf, cd_pos + 16, new_crc)

with open(dst, "wb") as f:
    f.write(buf)

print(f"Saved patched MiuiSystemUI.apk with wireless charging intact: {dst}")
print(f"CRC32: 0x{old_crc:08X} -> 0x{new_crc:08X}")
