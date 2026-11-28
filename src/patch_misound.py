#!/usr/bin/env python3
"""
Surgical patcher for HyperOS 3 MiSound.apk (/product/app/MiSound/MiSound.apk)
on Infinix X6871 (Round 14 - Full Native Stock DTS Sound inside MiSound.apk):

  1. resources.arsc @ 0x2cb88 (in-place, exact length preserved):
       Renames the built-in 3rd Sound Effects engine slot from "Harman Kardon"
       to "DTS Sound" (UTF-8 string @ 0x2cb88: 0x0d 0x0d "Harman Kardon\\0" ->
       0x09 0x09 "DTS Sound\\0\\0\\0\\0\\0"). Enabled via ro.vendor.audio.sfx.harmankardon=true.
  2. classes.dex (Stored, 4-byte aligned):
       - Lt/h;->V0() @ 0x408842 (pc 0x1f): NOP isHeadsetConnected hide branch
         so "DTS Sound" stays selectable on Speakers, Wired, Bluetooth, and USB.
       - Lt/h;->D0() @ 0x406f50 (pc 0x38): NOP isHeadsetConnected hide branch
         so getEnabledEffect() reports "DTS Sound" active on all audio routes.
       - Lt/h;->D0() @ 0x406f6a (pc 0x45): pass v1 (0) instead of v5 (1) as default
         for settings_system_harman_kardon_enable so Dolby remains default on fresh boot.
       - Lt/h;->I0() @ 0x406322 (pc 0x47..0x49): when "harmankardon" (DTS Sound) is selected,
         pass false to LL/d;->J(Z) so libmisoundfx.so is turned OFF (zero MiSound DSP overlap!).
       - Lt/h;->P0() @ 0x408642 (pc 0x1b): return-void right after writing
         settings_system_harman_kardon_enable so P0() never pokes libmisoundfx.so.
       - Lt/h;->K0() @ 0x407d34 & 0x407d60: exclude "harmankardon" from isMisoundSettingsVisible
         and isGeqVisible so MiSound's category and MiSound's 10-band EQ stay hidden during DTS.
       - Lt/h;->K0() @ 0x407dc4 (pc 0x6c..0x99): replace dead debug log with
         Class.forName("harmankardon").newInstance().equals(this) -> renders native Stock
         X6871 DTS Sound UI (Sound Mode Smart/Music/Video/Game, Stereo Sound Wide/In-front/
         Traditional, Bass/Treble/Vocal toggles, native DTS 5-band Equalizer 100Hz/300Hz/1K/
         3K/10K, and Reset) directly inside MiSound.apk using miuix.preference widgets.
  3. classes2.dex (compiled from New-Fixes/src/harmankardon.java via JDK 17 + D8, Stored 4B-aligned)
     injected cleanly while preserving APK Sig Block 42 verbatim immediately before Central Directory
     and preserving 4K alignment for .so entries and 4B alignment for Stored entries.

Usage:
    python patch_misound.py <stock_MiSound.apk> <out_MiSound.apk>
"""

import hashlib
import os
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

ARSC_PATCHES = [
    (
        0x2CB88,
        b"\x0d\x0dHarman Kardon\x00",
        b"\x09\x09DTS Sound\x00\x00\x00\x00\x00",
    ),
]

# Lt/h;->K0() pc 0x6c..0x99 (46 code units = 92 bytes): dead debug StringBuilder + Log.d
ORIG_K0_LOG = bytes.fromhex(
    "22 03 d4 15 "              # 006c: new-instance v3, StringBuilder
    "70 10 d4 94 03 00 "        # 006e: invoke-direct {v3}, StringBuilder.<init>()
    "1a 05 95 8c "              # 0071: const-string v5, "refreshEffectSelectionEnabled(): currEffect "
    "6e 20 df 94 53 00 "        # 0073: append(String)
    "6e 20 df 94 03 00 "        # 0076: append(v0)
    "1a 00 c1 05 "              # 0079: const-string v0, ", isDolbyProfileVisible "
    "6e 20 df 94 03 00 "        # 007b: append(String)
    "6e 20 e0 94 23 00 "        # 007e: append(v2)
    "1a 00 c3 05 "              # 0081: const-string v0, ", isMisoundSettingsVisible "
    "6e 20 df 94 03 00 "        # 0083: append(String)
    "6e 20 e0 94 43 00 "        # 0086: append(v4)
    "1a 00 c2 05 "              # 0089: const-string v0, ", isGeqVisible "
    "6e 20 df 94 03 00 "        # 008b: append(String)
    "6e 20 e0 94 13 00 "        # 008e: append(v1)
    "6e 10 e8 94 03 00 "        # 0091: toString()
    "0c 00 "                    # 0094: move-result-object v0
    "1a 03 92 17 "              # 0095: const-string v3, "HeadsetSettings"
    "71 20 a0 14 03 00"         # 0097: Log.d(v3, v0)
)

# Replacement (46 code units = 92 bytes exact; uses only v3, leaves v1/v2/v4/v6/v7/v9 intact, outs=2):
#   Class.forName("harmankardon").newInstance().equals(this);
REPL_K0_HOOK = (
    bytes.fromhex(
        "1a 03 bf 6b "          # 006c: const-string v3, "harmankardon" (str 0x6bbf)
        "71 10 d5 93 03 00 "    # 006e: invoke-static {v3}, Class.forName(String) (mth 0x93d5)
        "0c 03 "                # 0071: move-result-object v3
        "6e 10 f9 93 03 00 "    # 0072: invoke-virtual {v3}, Class.newInstance() (mth 0x93f9)
        "0c 03 "                # 0075: move-result-object v3
        "6e 20 80 94 93 00"     # 0076: invoke-virtual {v3, v9}, Object.equals(Object) (mth 0x9480)
    )
    + b"\x00\x00" * 33          # 0079..0099: 33 nop units (total 13 + 33 = 46 units = 92 bytes)
)
assert len(ORIG_K0_LOG) == 92 and len(REPL_K0_HOOK) == 92

DEX_PATCHES = [
    # 1. Lt/h;->V0() pc 0x1f @ 0x408842: NOP if-nez v2, +4 (keep DTS Sound visible on headsets/BT/USB)
    (0x408842, bytes.fromhex("39 02 04 00"), bytes.fromhex("00 00 00 00")),
    # 2. Lt/h;->D0() pc 0x38 @ 0x406f50: NOP if-nez v3, +0x14 (report DTS Sound active on headsets/BT/USB)
    (0x406F50, bytes.fromhex("39 03 14 00"), bytes.fromhex("00 00 00 00")),
    # 3. Lt/h;->D0() pc 0x45 @ 0x406f6a: Settings$Global.getInt(v3, v4, v5=1) -> (v3, v4, v1=0)
    (0x406F6A, bytes.fromhex("71 30 91 12 43 05"), bytes.fromhex("71 30 91 12 43 01")),
    # 4. Lt/h;->I0() pc 0x47..0x49 @ 0x406322: disable libmisoundfx.so when DTS Sound ("harmankardon") selected
    (0x406322, bytes.fromhex("38 04 03 00 28 03"), bytes.fromhex("28 03 00 00 00 00")),
    # 5. Lt/h;->P0() pc 0x1b @ 0x408642: return-void right after writing settings_system_harman_kardon_enable
    (0x408642, bytes.fromhex("38 03 11 00"), bytes.fromhex("0e 00 00 00")),
    # 6. Lt/h;->K0() pc 0x24..0x26 @ 0x407d34: isMisoundSettingsVisible = false for DTS Sound
    (0x407D34, bytes.fromhex("38 04 03 00 28 03"), bytes.fromhex("28 03 00 00 00 00")),
    # 7. Lt/h;->K0() pc 0x3a..0x3c @ 0x407d60: isGeqVisible = false for DTS Sound (hide MiSound EQ)
    (0x407D60, bytes.fromhex("38 01 03 00 28 03"), bytes.fromhex("28 03 00 00 00 00")),
    # 8. Lt/h;->K0() pc 0x6c..0x99 @ 0x407dc4: invoke native Stock DTS UI in classes2.dex (harmankardon)
    (0x407DC4, ORIG_K0_LOG, REPL_K0_HOOK),
    # 9. LL/e;->k(Z)V pc 0x00..0x11 @ 0x143d48 (TRY[0] starts @ pc 0x05, count=13 -> ends @ pc 0x12):
    #    Route MiSound.setEnabled(boolean) through harmankardon.equals(Boolean) so libmisoundfx.so
    #    stays mounted in Session 0 (AudioEffect.setEnabled(true)) while toggling g_params[25],
    #    keeping stock /system_ext/framework/miui-framework.jar untouched so boot.art stays valid.
    (
        0x143D48,
        bytes.fromhex(
            "54 10 50 03 39 00 03 00 0e 00 "
            "54 11 42 03 71 10 bc 93 02 00 0c 02 24 10 41 1d 02 00 0c 02 6e 30 39 95 10 02"
        ),
        bytes.fromhex(
            "71 10 bc 93 02 00 0c 02 00 00 "
            "1a 00 bf 6b 71 10 d5 93 00 00 0c 00 6e 10 f9 93 00 00 0c 00 6e 20 80 94 20 00"
        ),
    ),
    # 10. Lt/h;->V0() pc 0x125 @ 0x408a4e (Round 22): replace `if-eqz v0, +9` with `goto +9; nop`
    #     so V0() never falls back to forcing Xiaomi Sound ON (LL/d;->J(true)) on top of Dolby
    #     Atmos when D0() transiently observes "none" during an async DaxService engine transition.
    (0x408A4E, bytes.fromhex("38 00 09 00"), bytes.fromhex("28 09 00 00")),
]


def compile_dts_ui_dex() -> bytes:
    """Compile New-Fixes/src/harmankardon.java into a release classes2.dex via JDK 17 + D8."""
    src_dir = Path(__file__).resolve().parent
    root_dir = src_dir.parent.parent
    java_src = src_dir / "harmankardon.java"
    r8_jar = root_dir / "tools" / "bin" / "r8.jar"
    jdk_bin = Path(r"C:\Program Files\Microsoft\jdk-17.0.21.102-hotspot\bin")
    javac = jdk_bin / "javac.exe"
    java = jdk_bin / "java.exe"

    build_dir = root_dir / "work" / "_dts_ui_build"
    if build_dir.exists():
        shutil.rmtree(build_dir)
    stub_src = build_dir / "stubs"
    stub_cls = build_dir / "stub_cls"
    app_cls = build_dir / "app_cls"
    dex_out = build_dir / "dex"
    for d in (stub_src, stub_cls, app_cls, dex_out):
        d.mkdir(parents=True, exist_ok=True)

    # Minimal compile-only Android + AndroidX + MIUIX stubs matching exact MiSound.apk signatures
    stubs = {
        "android/content/ContentResolver.java": "package android.content; public abstract class ContentResolver {}\n",
        "android/content/DialogInterface.java": (
            "package android.content;\n"
            "public interface DialogInterface {\n"
            "  void dismiss();\n"
            "  interface OnClickListener { void onClick(DialogInterface d, int which); }\n"
            "}\n"
        ),
        "android/content/res/Resources.java": (
            "package android.content.res; import android.util.DisplayMetrics;\n"
            "public class Resources { public DisplayMetrics getDisplayMetrics() { return null; } }\n"
        ),
        "android/content/Context.java": (
            "package android.content; import android.content.res.Resources;\n"
            "public abstract class Context {\n"
            "  public abstract ContentResolver getContentResolver();\n"
            "  public abstract Resources getResources();\n"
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
        "android/os/Looper.java": (
            "package android.os;\n"
            "public final class Looper { public static Looper getMainLooper() { return null; } }\n"
        ),
        "android/os/Handler.java": (
            "package android.os;\n"
            "public class Handler {\n"
            "  public Handler(Looper l) {}\n"
            "  public final boolean post(Runnable r) { return true; }\n"
            "  public final boolean postDelayed(Runnable r, long delayMillis) { return true; }\n"
            "}\n"
        ),
        "android/provider/Settings.java": (
            "package android.provider; import android.content.ContentResolver;\n"
            "public final class Settings {\n"
            "  public static final class Global {\n"
            "    public static int getInt(ContentResolver cr, String name, int def) { return def; }\n"
            "    public static boolean putInt(ContentResolver cr, String name, int val) { return true; }\n"
            "    public static String getString(ContentResolver cr, String name) { return null; }\n"
            "    public static boolean putString(ContentResolver cr, String name, String val) { return true; }\n"
            "  }\n"
            "}\n"
        ),
        "android/util/AttributeSet.java": "package android.util; public interface AttributeSet {}\n",
        "android/util/DisplayMetrics.java": "package android.util; public class DisplayMetrics {}\n",
        "android/util/Log.java": (
            "package android.util;\n"
            "public final class Log {\n"
            "  public static int d(String t, String m) { return 0; }\n"
            "  public static int i(String t, String m) { return 0; }\n"
            "  public static int e(String t, String m, Throwable tr) { return 0; }\n"
            "}\n"
        ),
        "android/util/TypedValue.java": (
            "package android.util;\n"
            "public class TypedValue {\n"
            "  public static final int COMPLEX_UNIT_DIP = 1;\n"
            "  public static final int COMPLEX_UNIT_SP = 2;\n"
            "  public static float applyDimension(int u, float v, DisplayMetrics m) { return v; }\n"
            "}\n"
        ),
        "android/view/Gravity.java": "package android.view; public class Gravity { public static final int CENTER_VERTICAL = 16; }\n",
        "android/view/View.java": (
            "package android.view; import android.content.Context;\n"
            "public class View {\n"
            "  public View(Context c) {}\n"
            "  public void setPadding(int l, int t, int r, int b) {}\n"
            "  public void setEnabled(boolean e) {}\n"
            "}\n"
        ),
        "android/view/ViewGroup.java": (
            "package android.view; import android.content.Context;\n"
            "public abstract class ViewGroup extends View {\n"
            "  public static class LayoutParams {\n"
            "    public static final int MATCH_PARENT = -1;\n"
            "    public static final int WRAP_CONTENT = -2;\n"
            "    public LayoutParams(int w, int h) {}\n"
            "  }\n"
            "  public ViewGroup(Context c) { super(c); }\n"
            "  public void addView(View v) {}\n"
            "  public void addView(View v, LayoutParams lp) {}\n"
            "}\n"
        ),
        "android/widget/LinearLayout.java": (
            "package android.widget; import android.content.Context; import android.view.ViewGroup;\n"
            "public class LinearLayout extends ViewGroup {\n"
            "  public static final int HORIZONTAL = 0;\n"
            "  public static final int VERTICAL = 1;\n"
            "  public static class LayoutParams extends ViewGroup.LayoutParams {\n"
            "    public LayoutParams(int w, int h, float weight) { super(w, h); }\n"
            "  }\n"
            "  public LinearLayout(Context c) { super(c); }\n"
            "  public void setOrientation(int o) {}\n"
            "  public void setGravity(int g) {}\n"
            "}\n"
        ),
        "android/widget/ScrollView.java": (
            "package android.widget; import android.content.Context; import android.view.ViewGroup;\n"
            "public class ScrollView extends ViewGroup { public ScrollView(Context c) { super(c); } }\n"
        ),
        "android/widget/TextView.java": (
            "package android.widget; import android.content.Context; import android.view.View;\n"
            "public class TextView extends View {\n"
            "  public TextView(Context c) { super(c); }\n"
            "  public void setText(CharSequence t) {}\n"
            "  public void setTextSize(int unit, float size) {}\n"
            "}\n"
        ),
        "android/widget/CompoundButton.java": (
            "package android.widget; import android.content.Context;\n"
            "public abstract class CompoundButton extends TextView {\n"
            "  public interface OnCheckedChangeListener { void onCheckedChanged(CompoundButton b, boolean c); }\n"
            "  public CompoundButton(Context c) { super(c); }\n"
            "  public void setChecked(boolean c) {}\n"
            "  public void setOnCheckedChangeListener(OnCheckedChangeListener l) {}\n"
            "}\n"
        ),
        "android/widget/CheckBox.java": (
            "package android.widget; import android.content.Context; import android.util.AttributeSet;\n"
            "public class CheckBox extends CompoundButton {\n"
            "  public CheckBox(Context c) { super(c); }\n"
            "  public CheckBox(Context c, AttributeSet a) { super(c); }\n"
            "}\n"
        ),
        "android/widget/SeekBar.java": (
            "package android.widget; import android.content.Context; import android.util.AttributeSet; import android.view.View;\n"
            "public class SeekBar extends View {\n"
            "  public interface OnSeekBarChangeListener {\n"
            "    void onProgressChanged(SeekBar sb, int p, boolean fromUser);\n"
            "    void onStartTrackingTouch(SeekBar sb);\n"
            "    void onStopTrackingTouch(SeekBar sb);\n"
            "  }\n"
            "  public SeekBar(Context c) { super(c); }\n"
            "  public SeekBar(Context c, AttributeSet a) { super(c); }\n"
            "  public void setMax(int m) {}\n"
            "  public void setProgress(int p) {}\n"
            "  public void setOnSeekBarChangeListener(OnSeekBarChangeListener l) {}\n"
            "}\n"
        ),
        "androidx/appcompat/widget/AppCompatCheckBox.java": (
            "package androidx.appcompat.widget; import android.content.Context; import android.util.AttributeSet;\n"
            "public class AppCompatCheckBox extends android.widget.CheckBox {\n"
            "  public AppCompatCheckBox(Context c, AttributeSet a) { super(c, a); }\n"
            "}\n"
        ),
        "androidx/appcompat/widget/AppCompatSeekBar.java": (
            "package androidx.appcompat.widget; import android.content.Context; import android.util.AttributeSet;\n"
            "public class AppCompatSeekBar extends android.widget.SeekBar {\n"
            "  public AppCompatSeekBar(Context c, AttributeSet a) { super(c, a); }\n"
            "}\n"
        ),
        "androidx/appcompat/app/AppCompatDialog.java": (
            "package androidx.appcompat.app;\n"
            "public class AppCompatDialog {\n"
            "  public void show() {}\n"
            "  public void dismiss() {}\n"
            "}\n"
        ),
        "miuix/appcompat/app/p.java": (
            "package miuix.appcompat.app; import android.content.Context; import android.content.DialogInterface; import android.view.View;\n"
            "public class p extends androidx.appcompat.app.AppCompatDialog {\n"
            "  public static class a {\n"
            "    public a(Context c) {}\n"
            "    public a H(CharSequence title) { return this; }\n"
            "    public a o(CharSequence message) { return this; }\n"
            "    public a J(View view) { return this; }\n"
            "    public a B(CharSequence posText, DialogInterface.OnClickListener l) { return this; }\n"
            "    public a t(CharSequence negText, DialogInterface.OnClickListener l) { return this; }\n"
            "    public a v(CharSequence neuText, DialogInterface.OnClickListener l) { return this; }\n"
            "    public p a() { return null; }\n"
            "    public p K() { return null; }\n"
            "  }\n"
            "}\n"
        ),
        "miuix/androidbasewidget/widget/SeekBar.java": (
            "package miuix.androidbasewidget.widget; import android.content.Context; import android.util.AttributeSet;\n"
            "public class SeekBar extends androidx.appcompat.widget.AppCompatSeekBar {\n"
            "  public SeekBar(Context c, AttributeSet a) { super(c, a); }\n"
            "  public void setMiddleEnabled(boolean enabled) {}\n"
            "}\n"
        ),
        "miuix/slidingwidget/widget/SlidingButton.java": (
            "package miuix.slidingwidget.widget; import android.content.Context; import android.util.AttributeSet; import android.widget.CompoundButton;\n"
            "public class SlidingButton extends androidx.appcompat.widget.AppCompatCheckBox {\n"
            "  public SlidingButton(Context c, AttributeSet a) { super(c, a); }\n"
            "  public void setOnPerformCheckedChangeListener(CompoundButton.OnCheckedChangeListener l) {}\n"
            "}\n"
        ),
        "androidx/preference/Preference.java": (
            "package androidx.preference; import android.content.Context; import android.util.AttributeSet;\n"
            "public class Preference {\n"
            "  public interface OnPreferenceChangeListener { boolean onPreferenceChange(Preference p, Object v); }\n"
            "  public interface OnPreferenceClickListener { boolean onPreferenceClick(Preference p); }\n"
            "  public Preference(Context c) {}\n"
            "  public Preference(Context c, AttributeSet a) {}\n"
            "  public void setKey(String k) {}\n"
            "  public void setTitle(CharSequence t) {}\n"
            "  public void setSummary(CharSequence s) {}\n"
            "  public void setVisible(boolean v) {}\n"
            "  public void setOrder(int o) {}\n"
            "  public void setPersistent(boolean p) {}\n"
            "  public void setOnPreferenceChangeListener(OnPreferenceChangeListener l) {}\n"
            "  public OnPreferenceChangeListener getOnPreferenceChangeListener() { return null; }\n"
            "  public void setOnPreferenceClickListener(OnPreferenceClickListener l) {}\n"
            "}\n"
        ),
        "androidx/preference/TwoStatePreference.java": (
            "package androidx.preference; import android.content.Context;\n"
            "public abstract class TwoStatePreference extends Preference {\n"
            "  public TwoStatePreference(Context c) { super(c); }\n"
            "  public void setChecked(boolean checked) {}\n"
            "  public boolean isChecked() { return false; }\n"
            "}\n"
        ),
        "androidx/preference/CheckBoxPreference.java": (
            "package androidx.preference; import android.content.Context;\n"
            "public class CheckBoxPreference extends TwoStatePreference {\n"
            "  public CheckBoxPreference(Context c) { super(c); }\n"
            "}\n"
        ),
        "androidx/preference/PreferenceGroup.java": (
            "package androidx.preference; import android.content.Context; import android.util.AttributeSet;\n"
            "public abstract class PreferenceGroup extends Preference {\n"
            "  public PreferenceGroup(Context c, AttributeSet a) { super(c, a); }\n"
            "  public boolean addPreference(Preference p) { return true; }\n"
            "  public <T extends Preference> T findPreference(CharSequence key) { return null; }\n"
            "}\n"
        ),
        "androidx/preference/PreferenceCategory.java": (
            "package androidx.preference; import android.content.Context; import android.util.AttributeSet;\n"
            "public class PreferenceCategory extends PreferenceGroup {\n"
            "  public PreferenceCategory(Context c, AttributeSet a) { super(c, a); }\n"
            "}\n"
        ),
        "androidx/preference/PreferenceScreen.java": (
            "package androidx.preference; import android.content.Context; import android.util.AttributeSet;\n"
            "public final class PreferenceScreen extends PreferenceGroup {\n"
            "  public PreferenceScreen(Context c, AttributeSet a) { super(c, a); }\n"
            "}\n"
        ),
        "androidx/preference/PreferenceFragmentCompat.java": (
            "package androidx.preference; import android.content.Context;\n"
            "public abstract class PreferenceFragmentCompat {\n"
            "  public Context getContext() { return null; }\n"
            "  public PreferenceScreen getPreferenceScreen() { return null; }\n"
            "  public <T extends Preference> T findPreference(CharSequence key) { return null; }\n"
            "}\n"
        ),
        "miuix/preference/PreferenceCategory.java": (
            "package miuix.preference; import android.content.Context; import android.util.AttributeSet;\n"
            "public class PreferenceCategory extends androidx.preference.PreferenceCategory {\n"
            "  public PreferenceCategory(Context c, AttributeSet a) { super(c, a); }\n"
            "}\n"
        ),
        "miuix/preference/CheckBoxPreference.java": (
            "package miuix.preference; import android.content.Context;\n"
            "public class CheckBoxPreference extends androidx.preference.CheckBoxPreference {\n"
            "  public CheckBoxPreference(Context c) { super(c); }\n"
            "}\n"
        ),
        "miuix/preference/DropDownPreference.java": (
            "package miuix.preference; import android.content.Context;\n"
            "public class DropDownPreference extends androidx.preference.Preference {\n"
            "  public DropDownPreference(Context c) { super(c); }\n"
            "  public void setEntries(CharSequence[] entries) {}\n"
            "  public void setEntryValues(CharSequence[] values) {}\n"
            "  public void setValue(String value) {}\n"
            "  public String getValue() { return null; }\n"
            "}\n"
        ),
        "miuix/preference/TextPreference.java": (
            "package miuix.preference; import android.content.Context;\n"
            "public class TextPreference extends androidx.preference.Preference {\n"
            "  public TextPreference(Context c) { super(c); }\n"
            "  public void setText(String text) {}\n"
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


def patch_apk(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    buf = open(src, "rb").read()

    eocd_off = buf.rfind(b"PK\x05\x06")
    if eocd_off == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd_off + 12)
    if buf[cd_off - 16 : cd_off] != b"APK Sig Block 42":
        raise ValueError("APK Signing Block not found before CD")
    sig_blk_size = struct.unpack_from("<Q", buf, cd_off - 24)[0]
    sig_blk_start = cd_off - sig_blk_size - 8
    sig_blk = buf[sig_blk_start:cd_off]

    # Parse Central Directory entries
    entries = []
    p = cd_off
    while p < cd_off + cd_size:
        if buf[p : p + 4] != b"PK\x01\x02":
            raise ValueError(f"Bad CD header at 0x{p:x}")
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
        cd_rec = bytearray(buf[p : p + 46 + nlen + elen + clen])
        entries.append((name, comp, crc, csz, usz, lh_off, cd_rec))
        p += 46 + nlen + elen + clen

    # Compile native DTS UI classes2.dex
    dts_ui_dex = compile_dts_ui_dex()
    print(f"Compiled harmankardon.java -> classes2.dex ({len(dts_ui_dex)} bytes)")

    out_local = bytearray()
    new_cd = bytearray()
    entry_count = 0

    for idx, (name, comp, crc, csz, usz, lh_off, cd_rec) in enumerate(entries):
        if name == "classes2.dex":
            continue
        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid LFH at 0x{lh_off:x} for {name}")
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        raw_entry_end = data_start + csz
        next_off = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
        trailer = buf[raw_entry_end:next_off]

        if name in ("resources.arsc", "classes.dex"):
            if comp != 0 or csz != usz:
                raise ValueError(f"Expected Stored {name}, got comp={comp}")
            data = bytearray(buf[data_start:raw_entry_end])
            patch_list = ARSC_PATCHES if name == "resources.arsc" else DEX_PATCHES
            for off, orig, repl in patch_list:
                assert len(orig) == len(repl)
                cur = bytes(data[off : off + len(orig)])
                if cur != orig:
                    raise ValueError(
                        f"Mismatch in {name} @ 0x{off:x}:\n"
                        f"  got:      {cur.hex(' ')}\n"
                        f"  expected: {orig.hex(' ')}"
                    )
                data[off : off + len(repl)] = repl
            if name == "classes.dex":
                assert data[:4] == b"dex\n"
                data[12:32] = hashlib.sha1(data[32:]).digest()
                struct.pack_into("<I", data, 8, zlib.adler32(data[12:]) & 0xFFFFFFFF)
            new_crc = zlib.crc32(data) & 0xFFFFFFFF
            print(f"MiSound.apk:{name} CRC: 0x{crc:08x} -> 0x{new_crc:08x}")
            payload = bytes(data)
            struct.pack_into("<III", cd_rec, 16, new_crc, len(payload), len(payload))
        else:
            new_crc = crc
            payload = buf[data_start:raw_entry_end]

        align = 4096 if (comp == 0 and name.endswith(".so")) else (4 if comp == 0 else 1)
        lh_hdr = bytearray(buf[lh_off:data_start])
        if name in ("resources.arsc", "classes.dex"):
            struct.pack_into("<III", lh_hdr, 14, new_crc, len(payload), len(payload))
        cur_data_pos = len(out_local) + len(lh_hdr)
        if align > 1 and (cur_data_pos % align) != 0:
            pad = align - (cur_data_pos % align)
            lh_hdr.extend(b"\x00" * pad)
            struct.pack_into("<H", lh_hdr, 28, lh_elen + pad)
        new_lh_off = len(out_local)
        out_local.extend(lh_hdr)
        out_local.extend(payload)
        if flag & 0x08:
            dd_len = 16 if trailer[:4] == b"PK\x07\x08" else 12
            out_local.extend(trailer[:dd_len])
        struct.pack_into("<I", cd_rec, 42, new_lh_off)
        new_cd.extend(cd_rec)
        entry_count += 1

    # Append classes2.dex as Stored, 4-byte aligned
    c2_name = b"classes2.dex"
    c2_crc = zlib.crc32(dts_ui_dex) & 0xFFFFFFFF
    c2_sz = len(dts_ui_dex)
    c2_lh_off = len(out_local)
    base_data_pos = c2_lh_off + 30 + len(c2_name)
    c2_pad = (4 - (base_data_pos % 4)) % 4
    c2_extra = b"\x00" * c2_pad
    c2_lh = struct.pack(
        "<IHHHHHIIIHH",
        0x04034B50, 20, 0, 0, 0, 0, c2_crc, c2_sz, c2_sz, len(c2_name), len(c2_extra)
    ) + c2_name + c2_extra
    assert (len(out_local) + len(c2_lh)) % 4 == 0
    out_local.extend(c2_lh)
    out_local.extend(dts_ui_dex)
    c2_cd = struct.pack(
        "<IHHHHHHIIIHHHHHII",
        0x02014B50, 20, 20, 0, 0, 0, 0, c2_crc, c2_sz, c2_sz,
        len(c2_name), 0, 0, 0, 0, 0, c2_lh_off
    ) + c2_name
    new_cd.extend(c2_cd)
    entry_count += 1
    print(f"MiSound.apk:classes2.dex appended Stored 4B-aligned (crc=0x{c2_crc:08x}, sz={c2_sz})")

    # Align APK Signing Block to 4096 bytes
    if len(out_local) % 4096 != 0:
        out_local.extend(b"\x00" * (4096 - (len(out_local) % 4096)))

    out = bytearray(out_local)
    out.extend(sig_blk)
    new_cd_off = len(out)
    out.extend(new_cd)
    eocd = bytearray(buf[eocd_off:])
    struct.pack_into("<HHII", eocd, 8, entry_count, entry_count, len(new_cd), new_cd_off)
    out.extend(eocd)

    with open(dst, "wb") as f:
        f.write(out)
    print(f"Wrote {dst} ({len(out)} bytes, entries={entry_count}, sig_block42=True)")
    print(f"SHA256={hashlib.sha256(out).hexdigest()}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_MiSound.apk> <out_MiSound.apk>")
        sys.exit(1)
    patch_apk(sys.argv[1], sys.argv[2])
