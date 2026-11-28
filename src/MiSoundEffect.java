import android.app.ActivityThread;
import android.content.ContentResolver;
import android.content.Context;
import android.database.ContentObserver;
import android.media.audiofx.AudioEffect;
import android.net.Uri;
import android.os.Handler;
import android.os.HandlerThread;
import android.provider.Settings;
import android.util.Log;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.UUID;

/**
 * Native system_server Audio Effects Persistence + De-Pop + Stock DTS Sound bridge
 * embedded in miui-services.jar (classes3.dex).
 * Loaded once at boot from MiAudioService.SpatialStateInit() via Class.forName("MiSoundEffect").
 *
 * Round 18 Capabilities:
 *   1. Full boot persistence & restoration for ALL 3 sound engines (Dolby Atmos, Xiaomi Sound,
 *      DTS Sound, and Off) from Settings.Global (`x6871_sfx_engine`, `x6871_dolby_profile`,
 *      `x6871_misound_scenario`, `x6871_misound_3d`, `x6871_misound_geq`, `x6871_dts_*`).
 *   2. Zero-crackle de-pop mute gate using libmisoundfx.so vendor param 61 (12 ms smooth fade-out
 *      before DTS enable/disable or content mode switch, 18 ms smooth fade-in after).
 *   3. Diff-cached Stock Infinix X6871 libdtsaudioaidl.so (UUID 146edfc0-7ed2-11e4-80eb-0002a5d5c51b)
 *      parameter application: configures mode/GEQ/boosts BEFORE setEnabled(true) and sends only
 *      changed parameters on live adjustments (eliminates slider stutter & redundant param blasts).
 *   4. Keeps libmisoundfx.so mounted in Session 0 with g_params[60]=1 during DTS (transparent
 *      unity-gain stereo-linked peak safety limiter @ -1.31 dBFS, zero EQ/HPF coloration) so
 *      DTS never clips dual FourSemi FS1599N Smart PAs.
 */
public final class MiSoundEffect {
    private static final String TAG = "X6871DtsBridge";

    private static final String KEY_DTS_ENABLE      = "settings_system_harman_kardon_enable";
    private static final String KEY_IMPLEMENTER     = "effect_implementer";
    private static final String KEY_SFX_ENGINE      = "x6871_sfx_engine";
    private static final String KEY_DOLBY_PROFILE   = "x6871_dolby_profile";
    private static final String KEY_MISOUND_SCEN    = "x6871_misound_scenario";
    private static final String KEY_MISOUND_3D      = "x6871_misound_3d";
    private static final String KEY_MISOUND_GEQ     = "x6871_misound_geq";

    private static final String KEY_DTS_MODE        = "x6871_dts_mode";
    private static final String KEY_DTS_STEREO      = "x6871_dts_stereo";
    private static final String KEY_DTS_BASS        = "x6871_dts_bass";
    private static final String KEY_DTS_TREBLE      = "x6871_dts_treble";
    private static final String KEY_DTS_VOCAL       = "x6871_dts_vocal";
    private static final String KEY_DTS_GEQ_EN      = "x6871_dts_geq_en";
    private static final String KEY_DTS_GEQ         = "x6871_dts_geq_bands";

    private static final UUID EFFECT_TYPE_NULL =
            UUID.fromString("ec7178ec-e5e1-4432-a3f4-4657e6795210");
    private static final UUID MISOUND_IMPL_UUID =
            UUID.fromString("5b8e36a5-144a-4c38-b1d7-0002a5d5c51b");
    private static final UUID DOLBY_IMPL_UUID =
            UUID.fromString("9d4921da-8225-4f29-aefa-39537a04bcaa");
    private static final UUID DTS_TYPE_UUID =
            UUID.fromString("1d4033c0-8557-11df-9f2d-0002a5d5c51b");
    private static final UUID DTS_IMPL_UUID =
            UUID.fromString("146edfc0-7ed2-11e4-80eb-0002a5d5c51b");

    // Exact Stock Infinix X6871 libdtsaudioaidl.so parameter IDs (verified from stock_Settings.apk + live AHAL)
    private static final int DTS_PARAM_ENABLED                = 1;
    private static final int DTS_PARAM_GEQ_ENABLED            = 5;
    private static final int DTS_PARAM_GET_LICENSE_VALID      = 12;
    private static final int DTS_PARAM_STEREO_MODE_V2         = 201;
    private static final int DTS_PARAM_BASSBOOST_ENABLE_V2    = 210;
    private static final int DTS_PARAM_TREBLEBOOST_ENABLE_V2  = 212;
    private static final int DTS_PARAM_DIALOGBOOST_ENABLE_V2  = 214;
    private static final int DTS_PARAM_GEQ_5BAND_GAIN_ALL_V2  = 218;
    private static final int DTS_PARAM_GET_GEQ_5BAND_GAIN_V2  = 219;
    private static final int DTS_PARAM_CONTENT_MODE_V2        = 221;

    // libmisoundfx.so vendor parameters
    private static final int MISOUND_PARAM_EQ_LEVEL           = 2;
    private static final int MISOUND_PARAM_SCENARIO           = 15;
    private static final int MISOUND_PARAM_3DSURROUND         = 20;
    private static final int MISOUND_PARAM_ENABLE             = 25;
    private static final int MISOUND_PARAM_DTS_ACTIVE         = 60;
    private static final int MISOUND_PARAM_MUTE_GATE          = 61;

    // Exact Dolby DAP wire constants (decoded from MiSound.apk Lc/a;)
    private static final int DOLBY_EFFECT_PARAM_SET_VALUES    = 5;
    private static final int DOLBY_CMD_ENABLE                 = 0x00000000;
    private static final int DOLBY_CMD_PROFILE                = 0x0A000000;

    private static final int Q12_UNITY = 4096;

    private static Handler sHandler;
    private static ContentResolver sCr;
    private static AudioEffect sDtsEffect;
    private static AudioEffect sMiSoundKeeper;
    private static boolean sStarted;
    private static boolean sBootRestored;
    private static int sBootRetries;

    // Debounce multi-key Settings.Global writes (e.g. 7-key DTS Reset or engine switch)
    // into a single atomic syncState() call.
    private static final Runnable sDebouncedSync = new Runnable() {
        @Override
        public void run() {
            ContentResolver cr = sCr;
            if (cr != null) {
                syncState(cr);
            }
        }
    };

    // Diff cache for glitch-free live DTS updates
    private static AudioEffect sCachedDtsObj;
    private static int sLastDtsOn = -1;
    private static int sLastMode = -1;
    private static int sLastStereo = -1;
    private static int sLastBass = -1;
    private static int sLastTreble = -1;
    private static int sLastVocal = -1;
    private static int sLastGeqEn = -1;
    private static int[] sLastGeq;

    static {
        try {
            ActivityThread at = ActivityThread.currentActivityThread();
            if (at != null && at.getSystemContext() != null && !sStarted) {
                sStarted = true;
                HandlerThread ht = new HandlerThread(TAG);
                ht.start();
                sHandler = new Handler(ht.getLooper());
                sHandler.postDelayed(new Runnable() {
                    @Override
                    public void run() {
                        initInSystemServer();
                    }
                }, 2000L);
            }
        } catch (Throwable t) {
            Log.e(TAG, "clinit error", t);
        }
    }

    private static void initInSystemServer() {
        try {
            ActivityThread at = ActivityThread.currentActivityThread();
            if (at == null) return;
            final Context ctx = at.getSystemContext();
            if (ctx == null) return;
            final ContentResolver cr = ctx.getContentResolver();
            if (cr == null) return;
            sCr = cr;

            final Uri dtsEnableUri = Settings.Global.getUriFor(KEY_DTS_ENABLE);
            final Uri implUri = Settings.Global.getUriFor(KEY_IMPLEMENTER);
            ContentObserver obs = new ContentObserver(sHandler) {
                @Override
                public void onChange(boolean selfChange, Uri uri) {
                    if (sHandler != null) {
                        sHandler.removeCallbacks(sDebouncedSync);
                        // Round 23: Zero-delay dispatch on engine on/off transitions so DTS teardown
                        // completes inside harmankardon's Phase-1 window with zero overlap or double-mute.
                        if (dtsEnableUri.equals(uri) || implUri.equals(uri)) {
                            sHandler.post(sDebouncedSync);
                        } else {
                            sHandler.postDelayed(sDebouncedSync, 25L);
                        }
                    } else {
                        syncState(cr);
                    }
                }
            };
            String[] keys = new String[] {
                KEY_DTS_ENABLE, KEY_IMPLEMENTER,
                KEY_DTS_MODE, KEY_DTS_STEREO,
                KEY_DTS_BASS, KEY_DTS_TREBLE, KEY_DTS_VOCAL,
                KEY_DTS_GEQ_EN, KEY_DTS_GEQ
            };
            for (String k : keys) {
                cr.registerContentObserver(Settings.Global.getUriFor(k), false, obs);
            }

            syncStateWithBootRetry(cr);
            Log.i(TAG, "Native Audio Effects persistence + de-pop + Stock DTS bridge active in system_server");
        } catch (Throwable t) {
            Log.e(TAG, "initInSystemServer failed", t);
        }
    }

    private static void syncStateWithBootRetry(final ContentResolver cr) {
        boolean restoredOk = sBootRestored || restoreAllEffectsOnBoot(cr);
        boolean dtsOk = syncState(cr);
        if ((!restoredOk || !dtsOk) && sBootRetries < 12 && sHandler != null) {
            sBootRetries++;
            sHandler.postDelayed(new Runnable() {
                @Override
                public void run() {
                    syncStateWithBootRetry(cr);
                }
            }, 3000L);
        }
    }

    private static byte[] leInts(int... vals) {
        ByteBuffer bb = ByteBuffer.allocate(vals.length * 4).order(ByteOrder.LITTLE_ENDIAN);
        for (int v : vals) bb.putInt(v);
        return bb.array();
    }

    private static void sleepQuiet(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) {
        }
    }

    /** Exact Stock DTS Q12 fixed-point gain conversion (decoded from stock_Settings.apk LBa/b;->b). */
    public static int dbToQ12(int db) {
        if (db < -12) db = -12;
        if (db > 12) db = 12;
        return (int) Math.round(Math.pow(10.0, db / 20.0) * 4096.0);
    }

    public static int q12ToDb(int q12) {
        if (q12 <= 0) return -12;
        return (int) Math.round(20.0 * Math.log10(q12 / 4096.0));
    }

    private static int sanitizeMode(int mode) {
        if (mode == 1 || mode == 3 || mode == 4 || mode == 5) return mode;
        return 1; // Smart (Attached0)
    }

    private static int sanitizeStereo(int stereo) {
        if (stereo >= 1 && stereo <= 3) return stereo;
        return 3; // Traditional (exact Stock X6871 DTS default)
    }

    private static int[] parseGeqDb(String csv) {
        int[] out = new int[] { 0, 0, 0, 0, 0 };
        if (csv == null || csv.isEmpty()) return out;
        String[] parts = csv.split(",");
        for (int i = 0; i < 5 && i < parts.length; i++) {
            try {
                int v = Integer.parseInt(parts[i].trim());
                if (v < -12) v = -12;
                if (v > 12) v = 12;
                out[i] = v;
            } catch (Throwable ignored) {
            }
        }
        return out;
    }

    private static AudioEffect ensureDts() {
        if (sDtsEffect != null) return sDtsEffect;
        try {
            sDtsEffect = new AudioEffect(DTS_TYPE_UUID, DTS_IMPL_UUID, 0, 0);
        } catch (Throwable t) {
            Log.e(TAG, "AudioEffect(dtsaudio) create failed: " + t);
            sDtsEffect = null;
        }
        return sDtsEffect;
    }

    /**
     * Low-priority (-10) Session-0 keeper so libmisoundfx.so stays mounted in Session 0 for the
     * mute gate & DTS peak limiter WITHOUT stealing mHasControl from MiSound.apk / SystemUI /
     * Bluetooth (priority 0). All mutations use a transient priority-1 writer released in finally.
     */
    private static AudioEffect ensureMiSoundKeeper() {
        if (sMiSoundKeeper != null) return sMiSoundKeeper;
        try {
            sMiSoundKeeper = new AudioEffect(EFFECT_TYPE_NULL, MISOUND_IMPL_UUID, -10, 0);
        } catch (Throwable t) {
            Log.w(TAG, "AudioEffect(misoundfx keeper) create failed: " + t);
            sMiSoundKeeper = null;
        }
        return sMiSoundKeeper;
    }

    private static AudioEffect openMiSoundWriter() {
        try {
            return new AudioEffect(EFFECT_TYPE_NULL, MISOUND_IMPL_UUID, 1, 0);
        } catch (Throwable t) {
            Log.w(TAG, "AudioEffect(misoundfx writer) create failed: " + t);
            return null;
        }
    }

    private static void resetDtsCache() {
        sCachedDtsObj = null;
        sLastDtsOn = -1;
        sLastMode = -1;
        sLastStereo = -1;
        sLastBass = -1;
        sLastTreble = -1;
        sLastVocal = -1;
        sLastGeqEn = -1;
        sLastGeq = null;
    }

    private static void releaseEffect(boolean dts) {
        try {
            if (dts && sDtsEffect != null) {
                sDtsEffect.release();
                sDtsEffect = null;
                resetDtsCache();
            } else if (!dts && sMiSoundKeeper != null) {
                sMiSoundKeeper.release();
                sMiSoundKeeper = null;
            }
        } catch (Throwable ignored) {
            if (dts) {
                sDtsEffect = null;
                resetDtsCache();
            } else {
                sMiSoundKeeper = null;
            }
        }
    }

    private static boolean isMuteGateActive() {
        AudioEffect ms = ensureMiSoundKeeper();
        if (ms == null) return false;
        try {
            byte[] out = new byte[4];
            int rc = ms.getParameter(leInts(MISOUND_PARAM_MUTE_GATE), out);
            if (rc == 4) {
                return ByteBuffer.wrap(out).order(ByteOrder.LITTLE_ENDIAN).getInt() != 0;
            }
        } catch (Throwable ignored) {
            releaseEffect(false);
        }
        return false;
    }

    private static void setMuteGate(boolean mute) {
        ensureMiSoundKeeper();
        AudioEffect ms = openMiSoundWriter();
        if (ms == null) return;
        try {
            ms.setEnabled(true);
            ms.setParameter(leInts(MISOUND_PARAM_MUTE_GATE), leInts(mute ? 1 : 0));
        } catch (Throwable t) {
            Log.w(TAG, "setMuteGate(" + mute + ") failed: " + t);
        } finally {
            try { ms.release(); } catch (Throwable ignored) {}
        }
    }

    private static void notifyMiSoundDtsFlag(boolean dtsOn) {
        ensureMiSoundKeeper();
        for (int attempt = 0; attempt < 2; attempt++) {
            AudioEffect ms = openMiSoundWriter();
            if (ms == null) return;
            try {
                // Keep libmisoundfx.so mounted in Session 0 with g_params[60]=dtsOn so it runs
                // the transparent unity-gain safety peak limiter during DTS and de-pop mute gate
                // on all switches (g_params[25]=0 ensures MiSound.getEnabled() still returns false).
                ms.setEnabled(true);
                int rc = ms.setParameter(leInts(MISOUND_PARAM_DTS_ACTIVE), leInts(dtsOn ? 1 : 0));
                if (dtsOn) {
                    ms.setParameter(leInts(MISOUND_PARAM_ENABLE), leInts(0));
                }
                if (rc >= 0) return;
            } catch (Throwable t) {
                Log.w(TAG, "notifyMiSoundDtsFlag(" + dtsOn + ") failed: " + t);
            } finally {
                try { ms.release(); } catch (Throwable ignored) {}
            }
        }
    }

    /**
     * Restores persisted sound effect engine and all per-engine parameters (Dolby Atmos,
     * Xiaomi Sound, DTS Sound) once at boot after audioserver is online.
     */
    private static boolean restoreAllEffectsOnBoot(ContentResolver cr) {
        if (ensureMiSoundKeeper() == null) return false;

        String engine = Settings.Global.getString(cr, KEY_SFX_ENGINE);
        boolean dtsFlag = Settings.Global.getInt(cr, KEY_DTS_ENABLE, 0) == 1;
        if (engine == null || engine.isEmpty()) {
            engine = dtsFlag ? "harmankardon" : "dolby";
        }

        // 1. Pre-populate Xiaomi Sound settings (scenario, 3D surround, 10-band GEQ) in libmisoundfx.so
        //    using a transient priority-1 writer released immediately so MiSound.apk retains mHasControl.
        AudioEffect ms = openMiSoundWriter();
        if (ms == null) return false;
        try {
            ms.setEnabled(true);
            int scen = Settings.Global.getInt(cr, KEY_MISOUND_SCEN, 0);
            int surr3d = Settings.Global.getInt(cr, KEY_MISOUND_3D, 0);
            ms.setParameter(leInts(MISOUND_PARAM_SCENARIO), leInts(scen));
            ms.setParameter(leInts(MISOUND_PARAM_3DSURROUND), leInts(surr3d != 0 ? 1 : 0));

            boolean msActive = "misound".equals(engine);
            boolean dtsActive = "harmankardon".equals(engine);
            // Round 23: Enable/disable flags MUST precede EQ writes because libmisoundfx.so
            // rejects param 2 writes whenever Xiaomi Sound DSP is inactive (EQ isolation).
            ms.setParameter(leInts(MISOUND_PARAM_DTS_ACTIVE), leInts(dtsActive ? 1 : 0));
            ms.setParameter(leInts(MISOUND_PARAM_ENABLE), leInts(msActive ? 1 : 0));
            ms.setParameter(leInts(MISOUND_PARAM_MUTE_GATE), leInts(0));

            if (msActive) {
                String geqCsv = Settings.Global.getString(cr, KEY_MISOUND_GEQ);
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
            }
        } catch (Throwable t) {
            Log.w(TAG, "Boot restore MiSound failed: " + t);
            return false;
        } finally {
            try { ms.release(); } catch (Throwable ignored) {}
        }

        // 2. Restore Dolby Atmos enable state & saved profile, then release handle immediately
        //    so MiSound.apk retains full hasControl() ownership when opened by the user.
        AudioEffect dolby = null;
        try {
            dolby = new AudioEffect(EFFECT_TYPE_NULL, DOLBY_IMPL_UUID, 1, 0);
            boolean dolbyOn = "dolby".equals(engine);
            int prof = Settings.Global.getInt(cr, KEY_DOLBY_PROFILE, -1);
            if (prof >= 0 && prof <= 8) {
                dolby.setParameter(leInts(DOLBY_EFFECT_PARAM_SET_VALUES),
                        leInts(DOLBY_CMD_PROFILE, 1, prof));
            }
            dolby.setParameter(leInts(DOLBY_EFFECT_PARAM_SET_VALUES),
                    leInts(DOLBY_CMD_ENABLE, 1, dolbyOn ? 1 : 0));
            dolby.setEnabled(dolbyOn);
            Log.i(TAG, "Boot restore complete: engine=" + engine + " dolbyOn=" + dolbyOn + " dolbyProf=" + prof);
        } catch (Throwable t) {
            Log.w(TAG, "Boot restore Dolby failed (will retry): " + t);
            return false;
        } finally {
            if (dolby != null) {
                try { dolby.release(); } catch (Throwable ignored) {}
            }
        }

        // Keep settings_system_harman_kardon_enable aligned with saved engine
        boolean wantDts = "harmankardon".equals(engine);
        if (wantDts != dtsFlag) {
            try {
                Settings.Global.putInt(cr, KEY_DTS_ENABLE, wantDts ? 1 : 0);
            } catch (Throwable ignored) {
            }
        }

        sBootRestored = true;
        return true;
    }

    private static int applyDts(
            AudioEffect dts,
            boolean enable,
            int mode,
            int stereo,
            int bass,
            int treble,
            int vocal,
            int geqEn,
            int[] geqDb,
            boolean forceAll) {
        boolean fresh = forceAll || (dts != sCachedDtsObj);
        int wantOn = enable ? 1 : 0;

        if (!enable) {
            if (!fresh && sLastDtsOn == 0) {
                return 0;
            }
            int rc1 = dts.setParameter(leInts(DTS_PARAM_ENABLED), leInts(0));
            int rc2 = dts.setEnabled(false);
            sCachedDtsObj = dts;
            sLastDtsOn = 0;
            return (rc1 < 0) ? rc1 : rc2;
        }

        mode = sanitizeMode(mode);
        stereo = sanitizeStereo(stereo);
        int bEn = (bass != 0) ? 1 : 0;
        int tEn = (treble != 0) ? 1 : 0;
        int vEn = (vocal != 0) ? 1 : 0;
        int gEn = (geqEn != 0) ? 1 : 0;
        int[] bands = new int[5];
        for (int i = 0; i < 5; i++) {
            bands[i] = (geqDb != null && i < geqDb.length) ? geqDb[i] : 0;
        }

        boolean enablingNow = fresh || (sLastDtsOn != 1);
        boolean modeChanged = enablingNow || (mode != sLastMode);
        boolean stereoChanged = modeChanged || (stereo != sLastStereo);
        boolean bassChanged = modeChanged || (bEn != sLastBass);
        boolean trebleChanged = modeChanged || (tEn != sLastTreble);
        boolean vocalChanged = modeChanged || (vEn != sLastVocal);
        boolean geqEnChanged = enablingNow || (gEn != sLastGeqEn);
        boolean geqBandsChanged = geqEnChanged || (sLastGeq == null) || !Arrays.equals(bands, sLastGeq);

        // Round 23: Pre-stage GEQ and target mode's per-route stereo/bass/treble/vocal flags
        // BEFORE switching DTS_PARAM_CONTENT_MODE_V2 so libdtsaudioaidl.so performs a single
        // atomic setupShadow->startfade transition instead of multiple mid-fade resets.
        // Always write GEQ BEFORE per-route Treble Boost (param 212) so ApplyTrebleBoostToCache()
        // layers treble boost cleanly on top of the updated 5-band GEQ cache.
        int rc;
        if (geqEnChanged) {
            dts.setParameter(leInts(DTS_PARAM_GEQ_ENABLED), leInts(gEn));
        }
        if (geqBandsChanged) {
            int[] q12 = new int[5];
            for (int i = 0; i < 5; i++) {
                q12[i] = (gEn == 1) ? dbToQ12(bands[i]) : Q12_UNITY;
            }
            dts.setParameter(leInts(DTS_PARAM_GEQ_5BAND_GAIN_ALL_V2),
                    leInts(q12[0], q12[1], q12[2], q12[3], q12[4]));
            if (mode != 1 && tEn == 1) {
                trebleChanged = true; // Re-layer treble boost on top of updated GEQ cache
            }
        }

        // Exact Stock X6871 DTS behavior: in Smart mode (mode == 1), Stereo Sound and
        // Bass/Treble/Vocal scene overrides are disabled/hidden (only GEQ is user-tunable).
        if (mode != 1) {
            for (int route = 0; route <= 3; route++) {
                if (stereoChanged) {
                    dts.setParameter(leInts(DTS_PARAM_STEREO_MODE_V2), leInts(route, mode, stereo));
                }
                if (bassChanged) {
                    dts.setParameter(leInts(DTS_PARAM_BASSBOOST_ENABLE_V2), leInts(route, mode, bEn));
                }
                if (trebleChanged) {
                    dts.setParameter(leInts(DTS_PARAM_TREBLEBOOST_ENABLE_V2), leInts(route, mode, tEn));
                }
                if (vocalChanged) {
                    dts.setParameter(leInts(DTS_PARAM_DIALOGBOOST_ENABLE_V2), leInts(route, mode, vEn));
                }
            }
        }

        if (modeChanged) {
            rc = dts.setParameter(leInts(DTS_PARAM_CONTENT_MODE_V2), leInts(mode));
            if (rc < 0) return rc;
        }

        if (enablingNow) {
            rc = dts.setParameter(leInts(DTS_PARAM_ENABLED), leInts(1));
            if (rc < 0) return rc;
            rc = dts.setEnabled(true);
            if (rc < 0) return rc;
        }

        sCachedDtsObj = dts;
        sLastDtsOn = wantOn;
        sLastMode = mode;
        sLastStereo = stereo;
        sLastBass = bEn;
        sLastTreble = tEn;
        sLastVocal = vEn;
        sLastGeqEn = gEn;
        sLastGeq = bands;
        return 0;
    }

    private static boolean syncState(ContentResolver cr) {
        boolean dtsOn = Settings.Global.getInt(cr, KEY_DTS_ENABLE, 0) == 1;
        int mode   = sanitizeMode(Settings.Global.getInt(cr, KEY_DTS_MODE, 1));
        int stereo = sanitizeStereo(Settings.Global.getInt(cr, KEY_DTS_STEREO, 3));
        int bass   = Settings.Global.getInt(cr, KEY_DTS_BASS, 0);
        int treble = Settings.Global.getInt(cr, KEY_DTS_TREBLE, 0);
        int vocal  = Settings.Global.getInt(cr, KEY_DTS_VOCAL, 0);
        int geqEn  = Settings.Global.getInt(cr, KEY_DTS_GEQ_EN, 0);
        int[] geq  = parseGeqDb(Settings.Global.getString(cr, KEY_DTS_GEQ));

        // Round 19: Only engage libmisoundfx.so de-pop mute gate on cross-engine DTS on/off
        // transitions. In-DTS content mode, stereo mode, boost, and GEQ adjustments are applied
        // seamlessly in libdtsaudioaidl.so without blanking audio output.
        boolean majorTransition = (sLastDtsOn != (dtsOn ? 1 : 0));
        boolean ownedMute = false;

        if (majorTransition && !isMuteGateActive()) {
            setMuteGate(true);
            ownedMute = true;
            sleepQuiet(22L);
        }

        // Keep libmisoundfx.so mounted in Session 0 in bit-exact zero-copy passthrough during DTS
        notifyMiSoundDtsFlag(dtsOn);

        boolean ok = false;
        for (int attempt = 0; attempt < 2; attempt++) {
            AudioEffect dts = ensureDts();
            if (dts == null) break;
            try {
                int rc = applyDts(dts, dtsOn, mode, stereo, bass, treble, vocal, geqEn, geq, false);
                if (rc >= 0) {
                    Log.i(TAG, "syncState dts=" + dtsOn + " mode=" + mode + " stereo=" + stereo
                            + " bass=" + bass + " treble=" + treble + " vocal=" + vocal
                            + " geqEn=" + geqEn + " geq=[" + geq[0] + "," + geq[1] + ","
                            + geq[2] + "," + geq[3] + "," + geq[4] + "] rc=" + rc);
                    ok = true;
                    break;
                }
                Log.w(TAG, "applyDts rc=" + rc + ", recreating AudioEffect");
                releaseEffect(true);
            } catch (Throwable t) {
                Log.w(TAG, "applyDts threw " + t + ", recreating AudioEffect");
                releaseEffect(true);
            }
        }

        if (ownedMute) {
            sleepQuiet(18L);
            setMuteGate(false);
        }
        return ok;
    }

    /**
     * Standalone hardware self-test executable via app_process64 on live HyperOS 3 / Stock X6871:
     *   CLASSPATH=/data/local/tmp/miui-services.jar app_process64 /system/bin MiSoundEffect --selftest
     */
    public static void main(String[] args) {
        if (args == null || args.length == 0 || !"--selftest".equals(args[0])) {
            System.out.println("Usage: MiSoundEffect --selftest");
            return;
        }
        AudioEffect dts = null;
        boolean origEnabled = false;
        try {
            dts = new AudioEffect(DTS_TYPE_UUID, DTS_IMPL_UUID, 0, 0);
            origEnabled = dts.getEnabled();

            byte[] licOut = new byte[4];
            int licRc = dts.getParameter(leInts(DTS_PARAM_GET_LICENSE_VALID), licOut);
            int licVal = ByteBuffer.wrap(licOut).order(ByteOrder.LITTLE_ENDIAN).getInt();
            System.out.println("DTS_LICENSE: rc=" + licRc + " err=" + licVal + " ok=" + (licRc == 4 && licVal == 0));

            int[] testBands = new int[] { 5, 2, 0, -2, 4 };
            int[] modes = new int[] { 1, 3, 4, 5 };
            int[] stereos = new int[] { 1, 2, 3 };
            boolean allOk = (licRc == 4 && licVal == 0);

            for (int m : modes) {
                int s = stereos[m % 3];
                int rcOn = applyDts(dts, true, m, s, 1, 1, 1, 1, testBands, true);
                byte[] geqOut = new byte[20];
                int geqRc = dts.getParameter(leInts(DTS_PARAM_GET_GEQ_5BAND_GAIN_V2), geqOut);
                ByteBuffer gb = ByteBuffer.wrap(geqOut).order(ByteOrder.LITTLE_ENDIAN);
                int[] rb = new int[] { gb.getInt(), gb.getInt(), gb.getInt(), gb.getInt(), gb.getInt() };
                boolean eqMatch = (geqRc == 20);
                for (int i = 0; i < 5; i++) {
                    if (Math.abs(rb[i] - dbToQ12(testBands[i])) > 2) eqMatch = false;
                }
                System.out.println("DTS_MODE_" + m + "_STEREO_" + s + ": rc=" + rcOn
                        + " enabled=" + dts.getEnabled() + " geqRc=" + geqRc
                        + " geqQ12=[" + rb[0] + "," + rb[1] + "," + rb[2] + "," + rb[3] + "," + rb[4] + "]"
                        + " eqMatch=" + eqMatch);
                if (rcOn != 0 || !dts.getEnabled() || !eqMatch) allOk = false;
            }

            // Reset flat GEQ and restore original enabled state
            int[] flat = new int[] { 0, 0, 0, 0, 0 };
            applyDts(dts, true, 1, 1, 1, 1, 0, 1, flat, true);
            int rcOff = applyDts(dts, false, 1, 1, 1, 1, 0, 1, flat, true);
            System.out.println("DTS_DISABLE: rc=" + rcOff + " enabled=" + dts.getEnabled());
            if (rcOff != 0) allOk = false;

            if (origEnabled) {
                applyDts(dts, true, 1, 1, 1, 1, 0, 1, flat, true);
            }
            System.out.println(allOk ? "DTS_SELFTEST=PASS" : "DTS_SELFTEST=FAIL");
            if (!allOk) System.exit(2);
        } catch (Throwable t) {
            t.printStackTrace(System.out);
            System.out.println("DTS_SELFTEST=ERROR");
            System.exit(1);
        } finally {
            if (dts != null) {
                try { dts.release(); } catch (Throwable ignored) {}
            }
        }
    }
}
