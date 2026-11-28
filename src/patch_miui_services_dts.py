#!/usr/bin/env python3
"""
Compile New-Fixes/src/MiSoundEffect.java into classes3.dex (JDK 17 + D8 --release --min-api 34)
and replace ONLY classes3.dex (Stored, 4-byte aligned) inside New-Fixes/system_ext/framework/miui-services.jar,
preserving classes.dex, classes2.dex, META-INF/, and all other entries & alignments verbatim.

Usage:
    python patch_miui_services_dts.py <in_out_miui_services.jar>
"""

import hashlib
import os
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path


def compile_misound_effect_dex() -> bytes:
    src_dir = Path(__file__).resolve().parent
    root_dir = src_dir.parent.parent
    java_src = src_dir / "MiSoundEffect.java"
    r8_jar = root_dir / "tools" / "bin" / "r8.jar"
    jdk_bin = Path(r"C:\Program Files\Microsoft\jdk-17.0.21.102-hotspot\bin")
    javac = jdk_bin / "javac.exe"
    java = jdk_bin / "java.exe"

    build_dir = root_dir / "work" / "_dts_bridge_build"
    if build_dir.exists():
        shutil.rmtree(build_dir)
    stub_src = build_dir / "stubs"
    stub_cls = build_dir / "stub_cls"
    app_cls = build_dir / "app_cls"
    dex_out = build_dir / "dex"
    for d in (stub_src, stub_cls, app_cls, dex_out):
        d.mkdir(parents=True, exist_ok=True)

    stubs = {
        "android/app/ContextImpl.java": (
            "package android.app; import android.content.Context;\n"
            "public abstract class ContextImpl extends Context {}\n"
        ),
        "android/app/ActivityThread.java": (
            "package android.app;\n"
            "public final class ActivityThread {\n"
            "  public static ActivityThread currentActivityThread() { return null; }\n"
            "  public ContextImpl getSystemContext() { return null; }\n"
            "}\n"
        ),
        "android/content/ContentResolver.java": (
            "package android.content; import android.database.ContentObserver; import android.net.Uri;\n"
            "public abstract class ContentResolver {\n"
            "  public final void registerContentObserver(Uri uri, boolean notifyForDescendants, ContentObserver obs) {}\n"
            "}\n"
        ),
        "android/content/Context.java": (
            "package android.content;\n"
            "public abstract class Context {\n"
            "  public abstract ContentResolver getContentResolver();\n"
            "}\n"
        ),
        "android/database/ContentObserver.java": (
            "package android.database; import android.net.Uri; import android.os.Handler;\n"
            "public abstract class ContentObserver {\n"
            "  public ContentObserver(Handler handler) {}\n"
            "  public void onChange(boolean selfChange, Uri uri) {}\n"
            "}\n"
        ),
        "android/media/audiofx/AudioEffect.java": (
            "package android.media.audiofx; import java.util.UUID;\n"
            "public class AudioEffect {\n"
            "  public AudioEffect(UUID type, UUID uuid, int priority, int audioSession) {}\n"
            "  public int setEnabled(boolean enabled) { return 0; }\n"
            "  public boolean getEnabled() { return false; }\n"
            "  public int setParameter(byte[] param, byte[] value) { return 0; }\n"
            "  public int getParameter(byte[] param, byte[] value) { return 0; }\n"
            "  public void release() {}\n"
            "}\n"
        ),
        "android/net/Uri.java": "package android.net; public abstract class Uri {}\n",
        "android/os/Looper.java": "package android.os; public final class Looper {}\n",
        "android/os/Handler.java": (
            "package android.os;\n"
            "public class Handler {\n"
            "  public Handler(Looper l) {}\n"
            "  public final boolean post(Runnable r) { return true; }\n"
            "  public final boolean postDelayed(Runnable r, long delayMillis) { return true; }\n"
            "  public final void removeCallbacks(Runnable r) {}\n"
            "}\n"
        ),
        "android/os/HandlerThread.java": (
            "package android.os;\n"
            "public class HandlerThread extends Thread {\n"
            "  public HandlerThread(String name) { super(name); }\n"
            "  public Looper getLooper() { return null; }\n"
            "}\n"
        ),
        "android/provider/Settings.java": (
            "package android.provider; import android.content.ContentResolver; import android.net.Uri;\n"
            "public final class Settings {\n"
            "  public static final class Global {\n"
            "    public static Uri getUriFor(String name) { return null; }\n"
            "    public static int getInt(ContentResolver cr, String name, int def) { return def; }\n"
            "    public static boolean putInt(ContentResolver cr, String name, int val) { return true; }\n"
            "    public static String getString(ContentResolver cr, String name) { return null; }\n"
            "    public static boolean putString(ContentResolver cr, String name, String val) { return true; }\n"
            "  }\n"
            "}\n"
        ),
        "android/util/Log.java": (
            "package android.util;\n"
            "public final class Log {\n"
            "  public static int d(String t, String m) { return 0; }\n"
            "  public static int i(String t, String m) { return 0; }\n"
            "  public static int w(String t, String m) { return 0; }\n"
            "  public static int e(String t, String m) { return 0; }\n"
            "  public static int e(String t, String m, Throwable tr) { return 0; }\n"
            "}\n"
        ),
    }

    stub_files = []
    for rel, code in stubs.items():
        p = stub_src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(code, encoding="utf-8")
        stub_files.append(str(p))

    subprocess.run([str(javac), "--release", "11", "-d", str(stub_cls)] + stub_files, check=True)
    subprocess.run(
        [str(javac), "--release", "11", "-cp", str(stub_cls), "-d", str(app_cls), str(java_src)],
        check=True,
    )
    class_files = sorted(str(p) for p in app_cls.glob("*.class"))
    subprocess.run(
        [
            str(java), "-cp", str(r8_jar), "com.android.tools.r8.D8",
            "--release", "--min-api", "34",
            "--output", str(dex_out),
        ] + class_files,
        check=True,
    )
    dex_bytes = (dex_out / "classes.dex").read_bytes()
    shutil.rmtree(build_dir, ignore_errors=True)
    assert dex_bytes[:4] == b"dex\n"
    return dex_bytes


def replace_classes3(jar_path: str) -> None:
    dex3 = compile_misound_effect_dex()
    print(f"Compiled MiSoundEffect.java -> classes3.dex ({len(dex3)} bytes)")

    with zipfile.ZipFile(jar_path, "r") as zin:
        entries = []
        for zi in zin.infolist():
            if zi.filename == "classes3.dex":
                continue
            entries.append((zi.filename, zi.compress_type, zin.read(zi.filename)))

    # Write clean ZIP with every Stored .dex entry 4-byte aligned (exact Android ART mmap requirement)
    out_local = bytearray()
    new_cd = bytearray()
    count = 0

    def add_entry(name: str, comp: int, data: bytes) -> None:
        nonlocal count
        name_b = name.encode("utf-8")
        crc = zlib.crc32(data) & 0xFFFFFFFF
        if comp == zipfile.ZIP_STORED:
            payload = data
            method = 0
        else:
            co = zlib.compressobj(level=9, wbits=-15)
            payload = co.compress(data) + co.flush()
            method = 8
        lh_off = len(out_local)
        pad = 0
        if method == 0 and name.endswith(".dex"):
            base_pos = lh_off + 30 + len(name_b)
            pad = (4 - (base_pos % 4)) % 4
        extra = b"\x00" * pad
        lh = struct.pack(
            "<IHHHHHIIIHH",
            0x04034B50, 20, 0, method, 0, 0, crc, len(payload), len(data), len(name_b), len(extra)
        ) + name_b + extra
        if method == 0 and name.endswith(".dex"):
            assert (len(out_local) + len(lh)) % 4 == 0
        out_local.extend(lh)
        out_local.extend(payload)
        cd = struct.pack(
            "<IHHHHHHIIIHHHHHII",
            0x02014B50, 20, 20, 0, method, 0, 0, crc, len(payload), len(data),
            len(name_b), 0, 0, 0, 0, 0, lh_off
        ) + name_b
        new_cd.extend(cd)
        count += 1

    for name, comp, data in entries:
        add_entry(name, comp, data)
    add_entry("classes3.dex", zipfile.ZIP_STORED, dex3)

    cd_off = len(out_local)
    eocd = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, count, count, len(new_cd), cd_off, 0)
    tmp = jar_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(out_local)
        f.write(new_cd)
        f.write(eocd)
    os.replace(tmp, jar_path)

    with zipfile.ZipFile(jar_path, "r") as zf:
        assert zf.testzip() is None
        for zi in zf.infolist():
            if zi.filename.endswith(".dex"):
                print(f"  {zi.filename}: comp={zi.compress_type} size={zi.file_size} crc=0x{zi.CRC:08x}")
    raw = open(jar_path, "rb").read()
    print(f"Updated {jar_path} ({len(raw)} bytes) SHA256={hashlib.sha256(raw).hexdigest()}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <miui-services.jar>")
        sys.exit(1)
    replace_classes3(sys.argv[1])
