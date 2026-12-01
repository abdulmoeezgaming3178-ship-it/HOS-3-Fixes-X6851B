import hashlib, os, shutil, struct, subprocess, time, zipfile, zlib

adb = r"C:\Users\amv31\AppData\Local\Android\Sdk\platform-tools\adb.exe"
src = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\work\fp_re\services.jar"
bkp = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\backups\dna_before_patch\system\system\framework\services.jar"
dst = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\work\services.jar"

os.makedirs(os.path.dirname(bkp), exist_ok=True)
if not os.path.exists(bkp):
    shutil.copyfile(src, bkp)
    print(f"Backed up stock services.jar -> {bkp}")

shutil.copyfile(bkp, dst)
buf = bytearray(open(dst, "rb").read())

eocd = buf.rfind(b"PK\x05\x06")
assert eocd != -1
cd_size, cd_off = struct.unpack_from("<II", buf, eocd + 12)

target = None
p = cd_off
while p < cd_off + cd_size:
    assert buf[p:p+4] == b"PK\x01\x02"
    comp = struct.unpack_from("<H", buf, p + 10)[0]
    crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
    nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
    lh_off = struct.unpack_from("<I", buf, p + 42)[0]
    name = buf[p+46:p+46+nlen].decode("utf-8")
    if name == "classes.dex":
        target = (p, comp, crc, csz, usz, lh_off)
        break
    p += 46 + nlen + elen + clen

assert target is not None
cd_pos, comp, old_crc, csz, usz, lh_off = target
assert comp == 0 and csz == usz
assert buf[lh_off:lh_off+4] == b"PK\x03\x04"
lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
dex_start = lh_off + 30 + lh_nlen + lh_elen
dex = bytearray(buf[dex_start:dex_start+usz])
assert dex[:4] == b"dex\n"

# FingerprintServiceStub.startExtCmd code_off=0x569ed4, insns_start=0x569ee4, pc 0x0c..0x10 = +0x18..+0x22
PATCH_OFF = 0x569ED4 + 16 + 0x0C * 2
ORIG = bytes.fromhex("2b 01 4e 01 00 00 29 00 49 01")
REPL = bytes.fromhex("00 00 00 00 00 00 00 00 00 00")
cur = bytes(dex[PATCH_OFF:PATCH_OFF+len(ORIG)])
assert cur == ORIG, f"Mismatch at {hex(PATCH_OFF)}: got {cur.hex(' ')}, exp {ORIG.hex(' ')}"
dex[PATCH_OFF:PATCH_OFF+len(REPL)] = REPL

# Recalculate DEX SHA-1 & Adler-32
dex[12:32] = hashlib.sha1(dex[32:]).digest()
struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)

new_crc = zlib.crc32(dex) & 0xFFFFFFFF
buf[dex_start:dex_start+usz] = dex
struct.pack_into("<I", buf, lh_off + 14, new_crc)
struct.pack_into("<I", buf, cd_pos + 16, new_crc)

open(dst, "wb").write(buf)
with zipfile.ZipFile(dst, "r") as zf:
    assert zf.testzip() is None
print(f"Patched services.jar cleanly! classes.dex CRC {hex(old_crc)} -> {hex(new_crc)}, SHA256={hashlib.sha256(buf).hexdigest()[:16]}...")

# Push and bind-mount live on DSU
subprocess.run([adb, "push", dst, "/data/local/tmp/services.jar"], check=True)

def sh_root(script, timeout=30):
    p = subprocess.run([adb, "shell", "id"], capture_output=True, text=True, timeout=5)
    cmd = [adb, "shell", "sh"] if "uid=0(" in p.stdout else [adb, "shell", "su"]
    r = subprocess.run(cmd, input=script + "\nexit\n", capture_output=True, text=True, errors="replace", timeout=timeout)
    return r.stdout + ("\nSTDERR: " + r.stderr if r.stderr.strip() else "")

print("=== BIND-MOUNTING services.jar & SOFT-RESTARTING FRAMEWORK ===")
print(sh_root(r"""
chmod 644 /data/local/tmp/services.jar
chcon u:object_r:system_file:s0 /data/local/tmp/services.jar 2>/dev/null || true
umount /system/framework/services.jar 2>/dev/null || true
mount --bind /data/local/tmp/services.jar /system/framework/services.jar
ls -la /system/framework/services.jar
mount | grep services.jar
logcat -c
stop
sleep 2
start
"""))

for i in range(25):
    time.sleep(2)
    out = sh_root("ps -A | grep -E 'system_server|com.android.systemui' | grep -v grep")
    if "system_server" in out and "com.android.systemui" in out:
        print(f"Framework back up at {(i+1)*2}s!")
        break
time.sleep(4)

print("=== VERIFY LIVE FOD + X6851BFodExt CALLS ===")
print(sh_root(r"""
logcat -d | grep -iE 'X6851BFodExt|startExtCmd|getExtDaemon|sendCommand|FodFingerprint|MiuiGxzw|updateUiReady' | grep -v virtualhal | tail -n 50
"""))
