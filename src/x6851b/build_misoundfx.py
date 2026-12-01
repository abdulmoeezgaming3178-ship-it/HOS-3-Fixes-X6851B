import subprocess

build_sh = r"""
set -e
DIR=/mnt/c/Users/amv31/Downloads/HOS-Fixes-X6851B/work/re_fixes
LIBS=/mnt/c/Users/amv31/Downloads/HOS-Fixes-X6851B/work/fp_re/libs
OUT="$DIR/libmisoundfx.so"

aarch64-linux-gnu-gcc -fPIC -O2 -ffreestanding -fno-builtin -fno-stack-protector -nostdlib \
  -Wall -Wextra -c "$DIR/libmisoundfx_x6851b.c" -o "$DIR/libmisoundfx.o"

aarch64-linux-gnu-ld -shared -soname libmisoundfx.so \
  --hash-style=gnu --eh-frame-hdr --gc-sections --allow-shlib-undefined -s \
  "$DIR/libmisoundfx.o" -L "$LIBS" -lc \
  -o "$OUT"

echo "=== BUILD SUCCESS ==="
ls -la "$OUT"
aarch64-linux-gnu-readelf -d "$OUT" | grep -E 'NEEDED|SONAME'
aarch64-linux-gnu-readelf --dyn-syms "$OUT" | grep -E 'AELI|calloc|free'
"""

p = subprocess.run(["wsl", "bash"], input=build_sh.encode("utf-8"), capture_output=True, timeout=30)
print(p.stdout.decode("utf-8", "replace"))
if p.stderr:
    print("STDERR:\n" + p.stderr.decode("utf-8", "replace"))
print("EXIT:", p.returncode)
