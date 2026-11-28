import android.content.ContentResolver;
import android.content.Context;
import android.content.DialogInterface;
import android.media.audiofx.AudioEffect;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.widget.CompoundButton;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import androidx.preference.Preference;
import androidx.preference.PreferenceFragmentCompat;
import androidx.preference.PreferenceScreen;
import androidx.preference.TwoStatePreference;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.UUID;

import miuix.androidbasewidget.widget.SeekBar;
import miuix.appcompat.app.p;
import miuix.preference.CheckBoxPreference;
import miuix.preference.DropDownPreference;
import miuix.preference.PreferenceCategory;
import miuix.preference.TextPreference;
import miuix.slidingwidget.widget.SlidingButton;

/**
 * 100% Native HyperOS MIUIX Stock Infinix X6871 DTS Sound UI + Multi-Engine Persistence +
 * Zero-Crackle De-Pop Controller embedded in MiSound.apk (classes2.dex).
 * Invoked from Lt/h;->K0() via:
 *   Class.forName("harmankardon").newInstance().equals(this)
 *
 * Round 18 Capabilities:
 *   1. Native MIUIX Stock X6871 DTS Sound controls (Sound mode Smart/Music/Video/Game, Stereo
 *      Sound Wide/In-front/Traditional, Bass/Treble/Vocal, native 5-band Equalizer, Reset;
 *      hides scene controls in Smart mode matching Stock).
 *   2. Zero-crackle de-pop switching across ALL Sound Effects (Dolby Atmos <-> Xiaomi Sound <->
 *      DTS Sound <-> Off, Dolby preset changes, Xiaomi Sound scenario changes) via libmisoundfx.so
 *      vendor param 61 (smooth 12 ms fade-out before switch, 18 ms fade-in after).
 *   3. Full Settings.Global persistence for ALL 3 sound effects (`x6871_sfx_engine`,
 *      `x6871_dolby_profile`, `x6871_misound_scenario`, `x6871_misound_3d`, `x6871_misound_geq`,
 *      `x6871_dts_*`), restored seamlessly on engine switch and across reboots by system_server.
 */
public final class harmankardon {
    private static final String TAG = "X6871DtsUi";

    private static final String KEY_DTS_ENABLE    = "settings_system_harman_kardon_enable";
    private static final String KEY_SFX_ENGINE    = "x6871_sfx_engine";
    private static final String KEY_DOLBY_PROFILE = "x6871_dolby_profile";
    private static final String KEY_MISOUND_SCEN  = "x6871_misound_scenario";
    private static final String KEY_MISOUND_3D    = "x6871_misound_3d";
    private static final String KEY_MISOUND_GEQ   = "x6871_misound_geq";

    private static final String KEY_DTS_MODE      = "x6871_dts_mode";
    private static final String KEY_DTS_STEREO    = "x6871_dts_stereo";
    private static final String KEY_DTS_BASS      = "x6871_dts_bass";
    private static final String KEY_DTS_TREBLE    = "x6871_dts_treble";
    private static final String KEY_DTS_VOCAL     = "x6871_dts_vocal";
    private static final String KEY_DTS_GEQ_EN    = "x6871_dts_geq_en";
    private static final String KEY_DTS_GEQ       = "x6871_dts_geq_bands";

    private static final String PREF_CAT          = "x6871_dts_category";
    private static final String PREF_MODE         = "x6871_dts_mode_pref";
    private static final String PREF_STEREO       = "x6871_dts_stereo_pref";
    private static final String PREF_BASS         = "x6871_dts_bass_pref";
    private static final String PREF_TREBLE       = "x6871_dts_treble_pref";
    private static final String PREF_VOCAL        = "x6871_dts_vocal_pref";
    private static final String PREF_GEQ          = "x6871_dts_geq_pref";
    private static final String PREF_RESET        = "x6871_dts_reset_pref";

    private static final UUID EFFECT_TYPE_NULL =
            UUID.fromString("ec7178ec-e5e1-4432-a3f4-4657e6795210");
    private static final UUID MISOUND_IMPL_UUID =
            UUID.fromString("5b8e36a5-144a-4c38-b1d7-0002a5d5c51b");
    private static final UUID DOLBY_IMPL_UUID =
            UUID.fromString("9d4921da-8225-4f29-aefa-39537a04bcaa");

    private static final int MISOUND_PARAM_EQ_LEVEL   = 2;
    private static final int MISOUND_PARAM_SCENARIO   = 15;
    private static final int MISOUND_PARAM_3DSURROUND = 20;
    private static final int MISOUND_PARAM_ENABLE     = 25;
    private static final int MISOUND_PARAM_DTS_ACTIVE = 60;
    private static final int MISOUND_PARAM_MUTE_GATE  = 61;

    private static final int DOLBY_EFFECT_PARAM_SET_VALUES = 5;
    private static final int DOLBY_CMD_ENABLE              = 0x00000000;

    private static final CharSequence[] MODE_ENTRIES = new CharSequence[] {
        "Smart", "Music", "Video", "Game"
    };
    private static final CharSequence[] MODE_VALUES = new CharSequence[] {
        "1", "3", "4", "5"
    };
    private static final String[] MODE_DESCS = new String[] {
        "Switch sound according to the scene.",
        "Use Music Sound",
        "Use Video Sound",
        "Use Game Sound"
    };

    private static final CharSequence[] STEREO_ENTRIES = new CharSequence[] {
        "Wide", "In-front", "Traditional"
    };
    private static final CharSequence[] STEREO_VALUES = new CharSequence[] {
        "1", "2", "3"
    };
    private static final String[] STEREO_DESCS = new String[] {
        "Enhances the spaciousness of the original stereo recording.",
        "Brings the sound out and to the front, like two speakers in front of your head.",
        "Brings the sound close to your head for a more traditional headphone experience."
    };

    private static final String[] BAND_LABELS = new String[] {
        "100 Hz", "300 Hz", "1K Hz", "3K Hz", "10K Hz"
    };

    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static int sMuteSeq = 0;
    private static boolean sMiGeqHydrated = false;

    /** Marker wrapper so listeners are wrapped at most once per Preference instance. */
    private static final class WrappedListener implements Preference.OnPreferenceChangeListener {
        private final Preference.OnPreferenceChangeListener mDelegate;
        private final PreferenceFragmentCompat mFrag;
        private final int mKind; // 0=effect_selection, 1=dax_profile, 2=scenario, 3=3d_surround

        WrappedListener(PreferenceFragmentCompat frag,
                        Preference.OnPreferenceChangeListener delegate,
                        int kind) {
            mFrag = frag;
            mDelegate = delegate;
            mKind = kind;
        }

        @Override
        public boolean onPreferenceChange(final Preference preference, final Object newValue) {
            final Context ctx = mFrag.getContext();
            if (ctx == null) {
                return mDelegate != null && mDelegate.onPreferenceChange(preference, newValue);
            }
            if (mKind == 3) {
                // 3D surround width is smoothly slewed inside misound_dsp.c; persist immediately
                boolean on = Boolean.TRUE.equals(newValue);
                putGlobalInt(ctx, KEY_MISOUND_3D, on ? 1 : 0);
                return mDelegate == null || mDelegate.onPreferenceChange(preference, newValue);
            }

            final String valStr = String.valueOf(newValue);
            final String prevEngine = (preference instanceof DropDownPreference)
                    ? ((DropDownPreference) preference).getValue()
                    : Settings.Global.getString(ctx.getContentResolver(), KEY_SFX_ENGINE);

            if (mKind == 0) {
                // Round 23 EQ isolation: ONLY snapshot Xiaomi Sound GEQ when leaving Xiaomi Sound,
                // never when leaving Dolby Atmos (whose DolbyEqActivity GeqView is isolated in HAL).
                if ("misound".equals(prevEngine)) {
                    snapshotMiSoundGeq(ctx);
                }
                putGlobalString(ctx, KEY_SFX_ENGINE, valStr);
                if (valStr.equals(prevEngine)) {
                    return false;
                }
            } else if (mKind == 1) {
                int prof = parseIntSafe(valStr, 0);
                putGlobalInt(ctx, KEY_DOLBY_PROFILE, prof);
            } else if (mKind == 2) {
                int scen = parseIntSafe(valStr, 0);
                putGlobalInt(ctx, KEY_MISOUND_SCEN, scen);
            }

            // Smooth 12 ms fade-out before switching audio engine/preset, then 18 ms fade-in after
            final int seq = ++sMuteSeq;
            setMiSoundMuteGate(true);

            MAIN.postDelayed(new Runnable() {
                @Override
                public void run() {
                    if (sMuteSeq != seq) return;
                    if (mKind != 0) {
                        try {
                            if (mDelegate != null) {
                                mDelegate.onPreferenceChange(preference, newValue);
                            }
                            if (preference instanceof DropDownPreference) {
                                ((DropDownPreference) preference).setValue(valStr);
                            }
                        } catch (Throwable t) {
                            Log.e(TAG, "Deferred preset switch failed", t);
                        } finally {
                            long unmuteDelay = (mKind == 1) ? 45L : 25L;
                            MAIN.postDelayed(new Runnable() {
                                @Override
                                public void run() {
                                    if (sMuteSeq == seq) {
                                        setMiSoundMuteGate(false);
                                    }
                                }
                            }, unmuteDelay);
                        }
                        return;
                    }

                    // Round 23: Two-phase serialized cross-engine handoff under the mute gate.
                    // Phase 1: Tear down ONLY outgoing engine(s) and wait for hardware bypass
                    // fade completion (Dolby DlbCrossfadeProcess 87-95 ms, DTS STOP+RESET ~50 ms,
                    // MiSound wet/dry 15 ms) so two DSP engines NEVER stack simultaneously.
                    long teardownDelay = 25L;
                    try {
                        if (!"dolby".equals(valStr)) {
                            setDolbyEnabledAndWait(false);
                        }
                        if (!"harmankardon".equals(valStr)) {
                            putGlobalInt(ctx, KEY_DTS_ENABLE, 0);
                        }
                        if (!"misound".equals(valStr)) {
                            setMiSoundModeFlags(false, false);
                        }
                        if ("dolby".equals(prevEngine)) {
                            teardownDelay = 105L;
                        } else if ("harmankardon".equals(prevEngine)) {
                            teardownDelay = 75L;
                        } else if ("misound".equals(prevEngine)) {
                            teardownDelay = 25L;
                        } else if (prevEngine == null || prevEngine.isEmpty()) {
                            teardownDelay = 105L;
                        }
                    } catch (Throwable t) {
                        Log.e(TAG, "Phase 1 engine teardown failed", t);
                    }

                    // Phase 2: Enable target engine AFTER outgoing engine is cleanly bypassed,
                    // then unmute only after the target engine finishes its fade-in/preroll.
                    MAIN.postDelayed(new Runnable() {
                        @Override
                        public void run() {
                            if (sMuteSeq != seq) return;
                            try {
                                if ("dolby".equals(valStr)) {
                                    setMiSoundModeFlags(false, false);
                                    setDolbyEnabledAndWait(true);
                                } else if ("misound".equals(valStr)) {
                                    setMiSoundModeFlags(true, false);
                                } else if ("harmankardon".equals(valStr)) {
                                    setMiSoundModeFlags(false, true);
                                }
                                if (mDelegate != null) {
                                    mDelegate.onPreferenceChange(preference, newValue);
                                }
                                if (preference instanceof DropDownPreference) {
                                    ((DropDownPreference) preference).setValue(valStr);
                                }
                                restoreEngineSettingsAfterSwitch(mFrag, ctx, valStr);
                            } catch (Throwable t) {
                                Log.e(TAG, "Phase 2 engine enable failed", t);
                            } finally {
                                long unmuteDelay = 30L;
                                if ("dolby".equals(valStr)) {
                                    unmuteDelay = 125L;
                                } else if ("harmankardon".equals(valStr)) {
                                    unmuteDelay = 110L;
                                }
                                MAIN.postDelayed(new Runnable() {
                                    @Override
                                    public void run() {
                                        if (sMuteSeq == seq) {
                                            setMiSoundMuteGate(false);
                                        }
                                    }
                                }, unmuteDelay);
                            }
                        }
                    }, teardownDelay);
                }
            }, 22L);
            return false;
        }
    }

    @Override
    public boolean equals(Object obj) {
        if (obj instanceof Boolean) {
            setMiSoundLogicalEnabled(((Boolean) obj).booleanValue());
            return false;
        }
        if (!(obj instanceof PreferenceFragmentCompat)) {
            return false;
        }
        final PreferenceFragmentCompat frag = (PreferenceFragmentCompat) obj;
        try {
            syncNow(frag);
            MAIN.post(new Runnable() {
                @Override
                public void run() {
                    try {
                        syncNow(frag);
                    } catch (Throwable t) {
                        Log.e(TAG, "post syncNow error", t);
                    }
                }
            });
        } catch (Throwable t) {
            Log.e(TAG, "syncNow error", t);
        }
        return false;
    }

    private static void installPersistenceAndDepopWrappers(PreferenceFragmentCompat frag) {
        wrapIfNeeded(frag, "effect_selection", 0);
        wrapIfNeeded(frag, "dax_profile_selection", 1);
        wrapIfNeeded(frag, "scenario_selection", 2);
        wrapIfNeeded(frag, "effect_3d_surround_switch", 3);
    }

    private static void wrapIfNeeded(PreferenceFragmentCompat frag, String key, int kind) {
        Preference pref = frag.findPreference(key);
        if (pref == null) return;
        Preference.OnPreferenceChangeListener cur = pref.getOnPreferenceChangeListener();
        if (cur instanceof WrappedListener) return;
        pref.setOnPreferenceChangeListener(new WrappedListener(frag, cur, kind));
    }

    private static void restoreEngineSettingsAfterSwitch(
            PreferenceFragmentCompat frag, Context ctx, String engine) {
        ContentResolver cr = ctx.getContentResolver();
        if ("dolby".equals(engine)) {
            int savedProf = Settings.Global.getInt(cr, KEY_DOLBY_PROFILE, -1);
            if (savedProf >= 0 && savedProf <= 8) {
                Preference rp = frag.findPreference("dax_profile_selection");
                if (rp instanceof DropDownPreference) {
                    String profStr = String.valueOf(savedProf);
                    ((DropDownPreference) rp).setValue(profStr);
                    Preference.OnPreferenceChangeListener l = rp.getOnPreferenceChangeListener();
                    if (l instanceof WrappedListener && ((WrappedListener) l).mDelegate != null) {
                        ((WrappedListener) l).mDelegate.onPreferenceChange(rp, profStr);
                    }
                }
            }
        } else if ("misound".equals(engine)) {
            int savedScen = Settings.Global.getInt(cr, KEY_MISOUND_SCEN, -1);
            int saved3d = Settings.Global.getInt(cr, KEY_MISOUND_3D, -1);
            String savedGeq = Settings.Global.getString(cr, KEY_MISOUND_GEQ);
            applyMiSoundParams(savedScen, saved3d, savedGeq);

            if (savedScen >= 0) {
                Preference fp = frag.findPreference("scenario_selection");
                if (fp instanceof DropDownPreference) {
                    ((DropDownPreference) fp).setValue(String.valueOf(savedScen));
                }
            }
            if (saved3d >= 0) {
                Preference vp = frag.findPreference("effect_3d_surround_switch");
                if (vp instanceof TwoStatePreference) {
                    ((TwoStatePreference) vp).setChecked(saved3d != 0);
                }
            }
        }
    }

    private static void syncNow(final PreferenceFragmentCompat frag) {
        PreferenceScreen screen = frag.getPreferenceScreen();
        if (screen == null) return;
        final Context ctx = frag.getContext();
        if (ctx == null) return;

        installPersistenceAndDepopWrappers(frag);

        Preference sel = frag.findPreference("effect_selection");
        if (!(sel instanceof DropDownPreference)) return;
        String curr = ((DropDownPreference) sel).getValue();
        boolean isDts = "harmankardon".equals(curr);

        // Keep Settings.Global synchronized with live UI state for Dolby & Xiaomi Sound
        if ("misound".equals(curr)) {
            syncMiSoundState(frag, ctx);
        } else if ("dolby".equals(curr)) {
            syncDolbyState(frag, ctx);
        }

        Preference catOptimize = frag.findPreference("audio_effect_optimize");
        Preference catEffect = frag.findPreference("effect_setting");
        Preference prefScenario = frag.findPreference("scenario_selection");
        Preference prefDaxGeq = frag.findPreference("dax_gep_entrance");
        Preference prefMiEq = frag.findPreference("equalizer");

        PreferenceCategory dtsCat = (PreferenceCategory) screen.findPreference(PREF_CAT);

        if (!isDts) {
            if (dtsCat != null) {
                dtsCat.setVisible(false);
            }
            if (catEffect != null) {
                catEffect.setVisible(true);
            }
            return;
        }

        // DTS Sound active: hide MiSound/Dolby categories & MiSound 10-band EQ cleanly
        if (catOptimize != null) catOptimize.setVisible(false);
        if (catEffect != null) catEffect.setVisible(false);
        if (prefScenario != null) prefScenario.setVisible(false);
        if (prefDaxGeq != null) prefDaxGeq.setVisible(false);
        if (prefMiEq != null) prefMiEq.setVisible(false);

        if (dtsCat == null) {
            dtsCat = buildAndAttachDtsCategory(ctx, screen);
        }
        dtsCat.setVisible(true);
        refreshUiValues(ctx, dtsCat);
    }

    private static void syncDolbyState(PreferenceFragmentCompat frag, Context ctx) {
        ContentResolver cr = ctx.getContentResolver();
        Preference rp = frag.findPreference("dax_profile_selection");
        if (rp instanceof DropDownPreference) {
            String curProf = ((DropDownPreference) rp).getValue();
            int savedProf = Settings.Global.getInt(cr, KEY_DOLBY_PROFILE, -1);
            if (savedProf >= 0 && curProf != null && !curProf.equals(String.valueOf(savedProf))) {
                ((DropDownPreference) rp).setValue(String.valueOf(savedProf));
            } else if (savedProf < 0 && curProf != null) {
                putGlobalInt(ctx, KEY_DOLBY_PROFILE, parseIntSafe(curProf, 0));
            }
        }
    }

    private static void syncMiSoundState(PreferenceFragmentCompat frag, Context ctx) {
        ContentResolver cr = ctx.getContentResolver();
        snapshotMiSoundGeq(ctx);
        int savedScen = Settings.Global.getInt(cr, KEY_MISOUND_SCEN, -1);
        if (savedScen >= 0) {
            Preference fp = frag.findPreference("scenario_selection");
            if (fp instanceof DropDownPreference) {
                ((DropDownPreference) fp).setValue(String.valueOf(savedScen));
            }
        }
        int saved3d = Settings.Global.getInt(cr, KEY_MISOUND_3D, -1);
        if (saved3d >= 0) {
            Preference vp = frag.findPreference("effect_3d_surround_switch");
            if (vp instanceof TwoStatePreference) {
                ((TwoStatePreference) vp).setChecked(saved3d != 0);
            }
        }
    }

    private static byte[] leInts(int... vals) {
        ByteBuffer bb = ByteBuffer.allocate(vals.length * 4).order(ByteOrder.LITTLE_ENDIAN);
        for (int v : vals) bb.putInt(v);
        return bb.array();
    }

    private static void setMiSoundLogicalEnabled(boolean enable) {
        AudioEffect ms = null;
        try {
            ms = new AudioEffect(EFFECT_TYPE_NULL, MISOUND_IMPL_UUID, 1, 0);
            // Keep libmisoundfx.so mounted in Session 0 even when Xiaomi Sound DSP (param 25) is
            // disabled so the de-pop mute gate (param 61) and DTS safety limiter (param 60) never
            // drop mid-transition, while unmodified stock miui-framework.jar keeps boot.art valid.
            ms.setEnabled(true);
            ms.setParameter(leInts(MISOUND_PARAM_ENABLE), leInts(enable ? 1 : 0));
        } catch (Throwable t) {
            Log.e(TAG, "setMiSoundLogicalEnabled(" + enable + ") failed", t);
        } finally {
            if (ms != null) {
                try { ms.release(); } catch (Throwable ignored) {}
            }
        }
    }

    private static void setMiSoundModeFlags(boolean miSoundOn, boolean dtsOn) {
        AudioEffect ms = null;
        try {
            ms = new AudioEffect(EFFECT_TYPE_NULL, MISOUND_IMPL_UUID, 1, 0);
            ms.setEnabled(true);
            ms.setParameter(leInts(MISOUND_PARAM_DTS_ACTIVE), leInts(dtsOn ? 1 : 0));
            ms.setParameter(leInts(MISOUND_PARAM_ENABLE), leInts(miSoundOn ? 1 : 0));
        } catch (Throwable t) {
            Log.e(TAG, "setMiSoundModeFlags(" + miSoundOn + "," + dtsOn + ") failed", t);
        } finally {
            if (ms != null) {
                try { ms.release(); } catch (Throwable ignored) {}
            }
        }
    }

    private static void setDolbyEnabledAndWait(boolean enable) {
        AudioEffect dolby = null;
        try {
            dolby = new AudioEffect(EFFECT_TYPE_NULL, DOLBY_IMPL_UUID, 1, 0);
            dolby.setParameter(leInts(DOLBY_EFFECT_PARAM_SET_VALUES),
                    leInts(DOLBY_CMD_ENABLE, 1, enable ? 1 : 0));
            dolby.setEnabled(enable);
            for (int i = 0; i < 8; i++) {
                if (dolby.getEnabled() == enable) break;
                try { Thread.sleep(10L); } catch (InterruptedException ignored) { break; }
            }
        } catch (Throwable t) {
            Log.e(TAG, "setDolbyEnabledAndWait(" + enable + ") failed", t);
        } finally {
            if (dolby != null) {
                try { dolby.release(); } catch (Throwable ignored) {}
            }
        }
    }

    private static void setMiSoundMuteGate(boolean mute) {
        AudioEffect ms = null;
        try {
            ms = new AudioEffect(EFFECT_TYPE_NULL, MISOUND_IMPL_UUID, 1, 0);
            ms.setEnabled(true);
            ms.setParameter(leInts(MISOUND_PARAM_MUTE_GATE), leInts(mute ? 1 : 0));
        } catch (Throwable t) {
            Log.e(TAG, "setMiSoundMuteGate(" + mute + ") failed", t);
        } finally {
            if (ms != null) {
                try { ms.release(); } catch (Throwable ignored) {}
            }
        }
    }

    private static void applyMiSoundParams(int scen, int surr3d, String geqCsv) {
        AudioEffect ms = null;
        try {
            ms = new AudioEffect(EFFECT_TYPE_NULL, MISOUND_IMPL_UUID, 1, 0);
            if (scen >= 0) {
                ms.setParameter(leInts(MISOUND_PARAM_SCENARIO), leInts(scen));
            }
            if (surr3d >= 0) {
                ms.setParameter(leInts(MISOUND_PARAM_3DSURROUND), leInts(surr3d != 0 ? 1 : 0));
            }
            if (geqCsv != null && !geqCsv.isEmpty()) {
                String[] parts = geqCsv.split(",");
                for (int i = 0; i < 10 && i < parts.length; i++) {
                    String s = parts[i].trim();
                    if (!s.isEmpty()) {
                        ms.setParameter(
                                leInts(MISOUND_PARAM_EQ_LEVEL, i),
                                s.getBytes(StandardCharsets.US_ASCII));
                    }
                }
            }
        } catch (Throwable t) {
            Log.e(TAG, "applyMiSoundParams failed", t);
        } finally {
            if (ms != null) {
                try { ms.release(); } catch (Throwable ignored) {}
            }
        }
    }

    private static void snapshotMiSoundGeq(Context ctx) {
        AudioEffect ms = null;
        try {
            ms = new AudioEffect(EFFECT_TYPE_NULL, MISOUND_IMPL_UUID, -5, 0);
            StringBuilder sb = new StringBuilder();
            boolean anyNonZero = false;
            for (int i = 0; i < 10; i++) {
                byte[] buf = new byte[10];
                int rc = ms.getParameter(leInts(MISOUND_PARAM_EQ_LEVEL, i), buf);
                String val = "0.0";
                if (rc > 0) {
                    int end = 0;
                    while (end < buf.length && buf[end] != 0) end++;
                    String raw = new String(buf, 0, end, StandardCharsets.US_ASCII).trim();
                    if (!raw.isEmpty()) {
                        val = raw;
                        try {
                            if (Math.abs(Float.parseFloat(raw)) > 0.05f) anyNonZero = true;
                        } catch (Throwable ignored) {}
                    }
                }
                if (i > 0) sb.append(',');
                sb.append(val);
            }
            String cur = sb.toString();
            String saved = Settings.Global.getString(ctx.getContentResolver(), KEY_MISOUND_GEQ);
            if (!sMiGeqHydrated) {
                sMiGeqHydrated = true;
                if (!anyNonZero && saved != null && !saved.isEmpty() && !cur.equals(saved)) {
                    applyMiSoundParams(-1, -1, saved);
                    return;
                }
            }
            if (!cur.equals(saved)) {
                putGlobalString(ctx, KEY_MISOUND_GEQ, cur);
            }
        } catch (Throwable ignored) {
        } finally {
            if (ms != null) {
                try { ms.release(); } catch (Throwable ignored) {}
            }
        }
    }

    private static PreferenceCategory buildAndAttachDtsCategory(
            final Context ctx, final PreferenceScreen screen) {
        final PreferenceCategory cat = new PreferenceCategory(ctx, null);
        cat.setKey(PREF_CAT);
        cat.setTitle("DTS Sound");
        cat.setOrder(1);
        screen.addPreference(cat);

        // 1. Sound mode - native HyperOS inline DropDownPreference
        final DropDownPreference modePref = new DropDownPreference(ctx);
        modePref.setKey(PREF_MODE);
        modePref.setTitle("Sound mode");
        modePref.setEntries(MODE_ENTRIES);
        modePref.setEntryValues(MODE_VALUES);
        modePref.setPersistent(false);
        modePref.setOnPreferenceChangeListener(new Preference.OnPreferenceChangeListener() {
            @Override
            public boolean onPreferenceChange(Preference preference, Object newValue) {
                int mode = sanitizeMode(parseIntSafe(String.valueOf(newValue), 1));
                putGlobalInt(ctx, KEY_DTS_MODE, mode);
                modePref.setValue(String.valueOf(mode));
                modePref.setSummary(MODE_DESCS[modeIndex(mode)]);
                updateSceneControlsVisibility(cat, mode);
                return true;
            }
        });
        cat.addPreference(modePref);

        // 2. Stereo Sound - native HyperOS inline DropDownPreference
        final DropDownPreference stereoPref = new DropDownPreference(ctx);
        stereoPref.setKey(PREF_STEREO);
        stereoPref.setTitle("Stereo Sound");
        stereoPref.setEntries(STEREO_ENTRIES);
        stereoPref.setEntryValues(STEREO_VALUES);
        stereoPref.setPersistent(false);
        stereoPref.setOnPreferenceChangeListener(new Preference.OnPreferenceChangeListener() {
            @Override
            public boolean onPreferenceChange(Preference preference, Object newValue) {
                int stereo = sanitizeStereo(parseIntSafe(String.valueOf(newValue), 1));
                putGlobalInt(ctx, KEY_DTS_STEREO, stereo);
                stereoPref.setValue(String.valueOf(stereo));
                stereoPref.setSummary(STEREO_DESCS[stereo - 1]);
                return true;
            }
        });
        cat.addPreference(stereoPref);

        // 3. Bass Boost toggle
        final CheckBoxPreference bassPref = new CheckBoxPreference(ctx);
        bassPref.setKey(PREF_BASS);
        bassPref.setTitle("Bass");
        bassPref.setSummary("Enhance low-frequency bass depth");
        bassPref.setPersistent(false);
        bassPref.setOnPreferenceChangeListener(new Preference.OnPreferenceChangeListener() {
            @Override
            public boolean onPreferenceChange(Preference preference, Object newValue) {
                boolean on = Boolean.TRUE.equals(newValue);
                putGlobalInt(ctx, KEY_DTS_BASS, on ? 1 : 0);
                bassPref.setChecked(on);
                return true;
            }
        });
        cat.addPreference(bassPref);

        // 4. Treble Boost toggle
        final CheckBoxPreference treblePref = new CheckBoxPreference(ctx);
        treblePref.setKey(PREF_TREBLE);
        treblePref.setTitle("Treble");
        treblePref.setSummary("Enhance high-frequency clarity and detail");
        treblePref.setPersistent(false);
        treblePref.setOnPreferenceChangeListener(new Preference.OnPreferenceChangeListener() {
            @Override
            public boolean onPreferenceChange(Preference preference, Object newValue) {
                boolean on = Boolean.TRUE.equals(newValue);
                putGlobalInt(ctx, KEY_DTS_TREBLE, on ? 1 : 0);
                treblePref.setChecked(on);
                return true;
            }
        });
        cat.addPreference(treblePref);

        // 5. Vocal Boost toggle
        final CheckBoxPreference vocalPref = new CheckBoxPreference(ctx);
        vocalPref.setKey(PREF_VOCAL);
        vocalPref.setTitle("Vocal");
        vocalPref.setSummary("Enhance voice and dialogue clarity");
        vocalPref.setPersistent(false);
        vocalPref.setOnPreferenceChangeListener(new Preference.OnPreferenceChangeListener() {
            @Override
            public boolean onPreferenceChange(Preference preference, Object newValue) {
                boolean on = Boolean.TRUE.equals(newValue);
                putGlobalInt(ctx, KEY_DTS_VOCAL, on ? 1 : 0);
                vocalPref.setChecked(on);
                return true;
            }
        });
        cat.addPreference(vocalPref);

        // 6. Native DTS 5-Band Equalizer via MIUIX bottom-sheet dialog
        final TextPreference geqPref = new TextPreference(ctx);
        geqPref.setKey(PREF_GEQ);
        geqPref.setTitle("Equalizer");
        geqPref.setPersistent(false);
        geqPref.setOnPreferenceClickListener(new Preference.OnPreferenceClickListener() {
            @Override
            public boolean onPreferenceClick(Preference preference) {
                showEqualizerDialog(ctx, cat);
                return true;
            }
        });
        cat.addPreference(geqPref);

        // 7. Reset DTS settings via native MIUIX dialog
        final Preference resetPref = new Preference(ctx);
        resetPref.setKey(PREF_RESET);
        resetPref.setTitle("Reset");
        resetPref.setSummary("Reset all settings to default.");
        resetPref.setPersistent(false);
        resetPref.setOnPreferenceClickListener(new Preference.OnPreferenceClickListener() {
            @Override
            public boolean onPreferenceClick(Preference preference) {
                showResetDialog(ctx, cat);
                return true;
            }
        });
        cat.addPreference(resetPref);
        Log.i(TAG, "Attached native MIUIX DTS Sound category (DropDown + CheckBox + MIUIX Dialog)");
        return cat;
    }

    private static void refreshUiValues(Context ctx, PreferenceCategory cat) {
        ContentResolver cr = ctx.getContentResolver();
        int mode   = sanitizeMode(Settings.Global.getInt(cr, KEY_DTS_MODE, 1));
        int stereo = sanitizeStereo(Settings.Global.getInt(cr, KEY_DTS_STEREO, 3));
        boolean bass   = Settings.Global.getInt(cr, KEY_DTS_BASS, 0) != 0;
        boolean treble = Settings.Global.getInt(cr, KEY_DTS_TREBLE, 0) != 0;
        boolean vocal  = Settings.Global.getInt(cr, KEY_DTS_VOCAL, 0) != 0;
        boolean geqEn  = Settings.Global.getInt(cr, KEY_DTS_GEQ_EN, 0) != 0;
        int[] bands    = parseGeqDb(Settings.Global.getString(cr, KEY_DTS_GEQ));

        int modeIdx = modeIndex(mode);
        Preference p;
        p = cat.findPreference(PREF_MODE);
        if (p instanceof DropDownPreference) {
            ((DropDownPreference) p).setValue(String.valueOf(mode));
            p.setSummary(MODE_DESCS[modeIdx]);
        }

        p = cat.findPreference(PREF_STEREO);
        if (p instanceof DropDownPreference) {
            ((DropDownPreference) p).setValue(String.valueOf(stereo));
            p.setSummary(STEREO_DESCS[stereo - 1]);
        }

        p = cat.findPreference(PREF_BASS);
        if (p instanceof CheckBoxPreference) {
            ((CheckBoxPreference) p).setChecked(bass);
        }

        p = cat.findPreference(PREF_TREBLE);
        if (p instanceof CheckBoxPreference) {
            ((CheckBoxPreference) p).setChecked(treble);
        }

        p = cat.findPreference(PREF_VOCAL);
        if (p instanceof CheckBoxPreference) {
            ((CheckBoxPreference) p).setChecked(vocal);
        }

        p = cat.findPreference(PREF_GEQ);
        if (p instanceof TextPreference) {
            ((TextPreference) p).setText(geqEn ? "On" : "Off");
            p.setSummary(formatGeqSummary(geqEn, bands));
        }

        updateSceneControlsVisibility(cat, mode);
    }

    private static void updateSceneControlsVisibility(PreferenceCategory cat, int mode) {
        boolean showSceneControls = (mode != 1);
        Preference p;
        p = cat.findPreference(PREF_STEREO);
        if (p != null) p.setVisible(showSceneControls);
        p = cat.findPreference(PREF_BASS);
        if (p != null) p.setVisible(showSceneControls);
        p = cat.findPreference(PREF_TREBLE);
        if (p != null) p.setVisible(showSceneControls);
        p = cat.findPreference(PREF_VOCAL);
        if (p != null) p.setVisible(showSceneControls);
    }

    private static void showEqualizerDialog(final Context ctx, final PreferenceCategory cat) {
        final ContentResolver cr = ctx.getContentResolver();
        final boolean[] geqEn = new boolean[] {
            Settings.Global.getInt(cr, KEY_DTS_GEQ_EN, 0) != 0
        };
        final int[] bands = parseGeqDb(Settings.Global.getString(cr, KEY_DTS_GEQ));

        int pad = dp(ctx, 22);
        int gap = dp(ctx, 10);

        ScrollView scroll = new ScrollView(ctx);
        LinearLayout root = new LinearLayout(ctx);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(pad, dp(ctx, 8), pad, dp(ctx, 8));
        scroll.addView(root);

        LinearLayout topRow = new LinearLayout(ctx);
        topRow.setOrientation(LinearLayout.HORIZONTAL);
        topRow.setGravity(Gravity.CENTER_VERTICAL);
        topRow.setPadding(0, 0, 0, dp(ctx, 14));

        TextView enableLabel = new TextView(ctx);
        enableLabel.setText("Enable Equalizer");
        enableLabel.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f);
        topRow.addView(enableLabel, new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        final SlidingButton enableSwitch = new SlidingButton(ctx, null);
        enableSwitch.setChecked(geqEn[0]);
        topRow.addView(enableSwitch);
        root.addView(topRow);

        final SeekBar[] bars = new SeekBar[5];
        for (int i = 0; i < 5; i++) {
            final int idx = i;
            LinearLayout row = new LinearLayout(ctx);
            row.setOrientation(LinearLayout.VERTICAL);
            row.setPadding(0, gap / 2, 0, gap / 2);

            LinearLayout header = new LinearLayout(ctx);
            header.setOrientation(LinearLayout.HORIZONTAL);

            TextView freqTv = new TextView(ctx);
            freqTv.setText(BAND_LABELS[i]);
            freqTv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f);
            header.addView(freqTv, new LinearLayout.LayoutParams(
                    0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

            final TextView dbTv = new TextView(ctx);
            dbTv.setText(formatDb(bands[i]));
            dbTv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f);
            header.addView(dbTv);

            row.addView(header);

            final SeekBar sb = new SeekBar(ctx, null);
            sb.setMax(10);
            sb.setMiddleEnabled(true);
            sb.setProgress(clamp5(bands[i]) + 5);
            sb.setEnabled(geqEn[0]);
            sb.setOnSeekBarChangeListener(new android.widget.SeekBar.OnSeekBarChangeListener() {
                @Override
                public void onProgressChanged(android.widget.SeekBar seekBar, int progress, boolean fromUser) {
                    int db = progress - 5;
                    bands[idx] = db;
                    dbTv.setText(formatDb(db));
                    if (fromUser) {
                        saveBands(ctx, bands);
                    }
                }
                @Override
                public void onStartTrackingTouch(android.widget.SeekBar seekBar) {}
                @Override
                public void onStopTrackingTouch(android.widget.SeekBar seekBar) {
                    saveBands(ctx, bands);
                    refreshUiValues(ctx, cat);
                }
            });
            bars[i] = sb;
            row.addView(sb);
            root.addView(row);
        }

        enableSwitch.setOnPerformCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton buttonView, boolean isChecked) {
                geqEn[0] = isChecked;
                for (int i = 0; i < 5; i++) {
                    bars[i].setEnabled(isChecked);
                }
                putGlobalInt(ctx, KEY_DTS_GEQ_EN, isChecked ? 1 : 0);
                refreshUiValues(ctx, cat);
            }
        });

        new p.a(ctx)
            .H("Equalizer")
            .J(scroll)
            .v("Reset", new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface dialog, int which) {
                    for (int i = 0; i < 5; i++) bands[i] = 0;
                    putGlobalInt(ctx, KEY_DTS_GEQ_EN, 0);
                    saveBands(ctx, bands);
                    refreshUiValues(ctx, cat);
                }
            })
            .B("OK", new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface dialog, int which) {
                    saveBands(ctx, bands);
                    refreshUiValues(ctx, cat);
                }
            })
            .K();
    }

    private static void showResetDialog(final Context ctx, final PreferenceCategory cat) {
        new p.a(ctx)
            .H("Reset")
            .o("Reset all settings to default.")
            .t("Cancel", null)
            .B("OK", new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface dialog, int which) {
                    putGlobalInt(ctx, KEY_DTS_MODE, 1);
                    putGlobalInt(ctx, KEY_DTS_STEREO, 3);
                    putGlobalInt(ctx, KEY_DTS_BASS, 0);
                    putGlobalInt(ctx, KEY_DTS_TREBLE, 0);
                    putGlobalInt(ctx, KEY_DTS_VOCAL, 0);
                    putGlobalInt(ctx, KEY_DTS_GEQ_EN, 0);
                    putGlobalString(ctx, KEY_DTS_GEQ, "0,0,0,0,0");
                    refreshUiValues(ctx, cat);
                }
            })
            .K();
    }

    private static int dp(Context ctx, int val) {
        return (int) TypedValue.applyDimension(
                TypedValue.COMPLEX_UNIT_DIP, val, ctx.getResources().getDisplayMetrics());
    }

    private static int parseIntSafe(String s, int def) {
        try {
            return Integer.parseInt(s);
        } catch (Throwable t) {
            return def;
        }
    }

    private static int modeIndex(int mode) {
        switch (mode) {
            case 3:  return 1;
            case 4:  return 2;
            case 5:  return 3;
            default: return 0;
        }
    }

    private static int clamp5(int db) {
        if (db < -5) return -5;
        if (db > 5) return 5;
        return db;
    }

    private static String formatDb(int db) {
        if (db > 0) return "+" + db + " dB";
        return db + " dB";
    }

    private static String formatGeqSummary(boolean enabled, int[] b) {
        if (!enabled) return "Off (Stock DTS tuning)";
        return "100Hz " + formatShort(b[0])
                + " | 300Hz " + formatShort(b[1])
                + " | 1K " + formatShort(b[2])
                + " | 3K " + formatShort(b[3])
                + " | 10K " + formatShort(b[4]) + " dB";
    }

    private static String formatShort(int db) {
        return (db > 0) ? ("+" + db) : String.valueOf(db);
    }

    private static int sanitizeMode(int mode) {
        if (mode == 1 || mode == 3 || mode == 4 || mode == 5) return mode;
        return 1;
    }

    private static int sanitizeStereo(int stereo) {
        if (stereo >= 1 && stereo <= 3) return stereo;
        return 3;
    }

    private static int[] parseGeqDb(String csv) {
        int[] out = new int[] { 0, 0, 0, 0, 0 };
        if (csv == null || csv.isEmpty()) return out;
        String[] parts = csv.split(",");
        for (int i = 0; i < 5 && i < parts.length; i++) {
            try {
                out[i] = clamp5(Integer.parseInt(parts[i].trim()));
            } catch (Throwable ignored) {
            }
        }
        return out;
    }

    private static void saveBands(Context ctx, int[] b) {
        putGlobalString(ctx, KEY_DTS_GEQ,
                b[0] + "," + b[1] + "," + b[2] + "," + b[3] + "," + b[4]);
    }

    private static void putGlobalInt(Context ctx, String key, int val) {
        try {
            Settings.Global.putInt(ctx.getContentResolver(), key, val);
        } catch (Throwable t) {
            Log.e(TAG, "putInt " + key + " failed", t);
        }
    }

    private static void putGlobalString(Context ctx, String key, String val) {
        try {
            Settings.Global.putString(ctx.getContentResolver(), key, val);
        } catch (Throwable t) {
            Log.e(TAG, "putString " + key + " failed", t);
        }
    }
}
