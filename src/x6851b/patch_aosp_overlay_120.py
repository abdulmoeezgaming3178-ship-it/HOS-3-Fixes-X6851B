import os
import shutil
import struct
import zlib

src = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\repo\product\overlay\AospFrameworkResOverlay.apk"
dst = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\work\AospFrameworkResOverlay.apk"

shutil.copyfile(src, dst)
buf = bytearray(open(dst, "rb").read())

eocd = buf.rfind(b"PK\x05\x06")
if eocd == -1:
    raise ValueError("ZIP EOCD not found")
cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)

# Find resources.arsc in CD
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
    if name == "resources.arsc":
        target = (p, comp, crc, csz, usz, lh_off)
        break
    p += 46 + nlen + elen + clen

if not target:
    raise ValueError("resources.arsc not found in CD")

cd_pos, comp, old_crc, csz, usz, lh_off = target
if comp != 0 or csz != usz:
    raise ValueError("resources.arsc is not stored uncompressed")

lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
arsc_start = lh_off + 30 + lh_nlen + lh_elen
arsc = bytearray(buf[arsc_start : arsc_start + usz])

# Check offset 0x2f30 for 144
val = struct.unpack_from("<I", arsc, 0x2F30)[0]
assert val == 144, f"Expected 144 at 0x2f30, found {val}"

struct.pack_into("<I", arsc, 0x2F30, 120)
print(f"Patched config_defaultPeakRefreshRate at 0x2f30: 144 -> 120")

# Update CRC
new_crc = zlib.crc32(arsc) & 0xFFFFFFFF
buf[arsc_start : arsc_start + usz] = arsc
struct.pack_into("<I", buf, lh_off + 14, new_crc)
struct.pack_into("<I", buf, cd_pos + 16, new_crc)

with open(dst, "wb") as f:
    f.write(buf)

print(f"Saved patched APK to {dst} with updated CRC32 0x{new_crc:08X}")
