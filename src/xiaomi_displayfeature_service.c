/*
 * vendor.xiaomi.hardware.displayfeature-service
 * Android 16 ARM64 AIDL bridge for Infinix X6871 (MT6895 / RM69220).
 *
 * Registers vendor.xiaomi.hardware.displayfeature_aidl.IDisplayFeature/default
 * (V1, hash aff8a2e5c8a611565115fd1a30bb902f64dd336f) and translates HyperOS 3
 * DisplayFeatureManagerService requests directly to X6871's live MediaTek PQ HAL
 * (vendor.mediatek.hardware.pq_aidl.IPictureQuality_AIDL/default):
 *   - mode=0  (Original / Pro Colour Scheme)   -> setPQMode(STANDARD) + RGB gain
 *   - mode=1  (Vivid Colour Scheme)            -> setPQMode(VIVID)    + RGB gain
 *   - mode=2  (Saturated Colour Scheme)        -> setPQMode(USER)     + RGB gain
 *   - mode=3  (Reading / Eye-care Mode)        -> enableBlueLight + setBlueLightStrength
 *   - mode=19 (Game Space Enhanced Visuals)    -> Off / Bright / Moderate / Strong via MTK PQ
 *   - mode=23 (Color Temperature preset/wheel) -> setRGBGain (1024-scale CCORR)
 *   - mode=26 (Advanced / Expert Mode 0..8)    -> Gamut, RGB, Hue, Sat/Val/Contrast, Gamma
 *
 * Links only libc.so + libdl.so (loads libbinder_ndk.so & liblog.so via dlopen).
 */

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

extern void *dlopen(const char *filename, int flag);
extern void *dlsym(void *handle, const char *symbol);
extern char *dlerror(void);
extern int pthread_mutex_lock(void *mutex);
extern int pthread_mutex_unlock(void *mutex);
extern int pthread_mutex_init(void *mutex, const void *attr);
extern void _exit(int status);

#define RTLD_NOW 2

#define ANDROID_LOG_INFO  4
#define ANDROID_LOG_WARN  5
#define ANDROID_LOG_ERROR 6

#define TAG "X6871DisplayFeature"

typedef struct AIBinder AIBinder;
typedef struct AIBinder_Class AIBinder_Class;
typedef struct AParcel AParcel;
typedef struct AStatus AStatus;
typedef int32_t binder_status_t;
typedef uint32_t transaction_code_t;

#define STATUS_OK 0
#define STATUS_UNKNOWN_TRANSACTION (-2147483647 - 1 + 2)
#define TXN_GET_INTERFACE_VERSION 0x00ffffffu
#define TXN_GET_INTERFACE_HASH    0x00fffffeu

/* Exact AIDL V1 transaction codes from DisplayFeatureManagerService$DisplayFeatureManagerWrapper */
#define DF_TXN_REGISTER_CALLBACK 2
#define DF_TXN_SET_FEATURE       7

/* HyperOS DisplayFeature mode IDs (verified from DisplayFeatureManagerService) */
#define DF_MODE_ORIGINAL         0
#define DF_MODE_VIVID            1
#define DF_MODE_SATURATED        2
#define DF_MODE_READING          3
#define DF_MODE_GAME_HDR         19
#define DF_MODE_COLOR_TEMP       23
#define DF_MODE_EXPERT           26

/* Exact MTK IPictureQuality_AIDL V8 transaction codes (verified from pq_aidl-V8-ndk.so) */
#define PQ_TXN_SET_BLUELIGHT_STRENGTH 0x17
#define PQ_TXN_SET_GAMMA_INDEX        0x39
#define PQ_TXN_SET_HUE_OFFSET         0x3D
#define PQ_TXN_SET_RGB_GAIN           0x3E
#define PQ_TXN_ENABLE_BLUELIGHT       0x43
#define PQ_TXN_SET_TDSHP_FLAG         0x54
#define PQ_TXN_SET_PQ_INDEX           0x57
#define PQ_TXN_SET_PQ_MODE            0x58

/* MTK PQ mode IDs (verified from x6871_cust_color.xml) */
#define MTK_PQ_MODE_STANDARD 0
#define MTK_PQ_MODE_VIVID    1
#define MTK_PQ_MODE_USER     2

/* MTK setPQIndex index IDs (scenario=0 PICTURE, tuning_mode=0 DISP) */
#define MTK_PQ_IDX_SHP_GAIN   0
#define MTK_PQ_IDX_SAT_GAIN   1
#define MTK_PQ_IDX_CONTRAST   3
#define MTK_PQ_IDX_BRIGHTNESS 4

typedef void *(*AIBinder_Class_onCreate)(void *args);
typedef void (*AIBinder_Class_onDestroy)(void *userData);
typedef binder_status_t (*AIBinder_Class_onTransact)(
    AIBinder *binder, transaction_code_t code, const AParcel *in, AParcel *out);

static int (*p_log_print)(int prio, const char *tag, const char *fmt, ...);
static AIBinder_Class *(*p_AIBinder_Class_define)(
    const char *interfaceDescriptor,
    AIBinder_Class_onCreate onCreate,
    AIBinder_Class_onDestroy onDestroy,
    AIBinder_Class_onTransact onTransact);
static AIBinder *(*p_AIBinder_new)(const AIBinder_Class *clazz, void *args);
static bool (*p_AIBinder_associateClass)(AIBinder *binder, const AIBinder_Class *clazz);
static bool (*p_AIBinder_isAlive)(const AIBinder *binder);
static void (*p_AIBinder_decStrong)(AIBinder *binder);
static binder_status_t (*p_AIBinder_prepareTransaction)(AIBinder *binder, AParcel **in);
static binder_status_t (*p_AIBinder_transact)(
    AIBinder *binder, transaction_code_t code, AParcel **in, AParcel **out, uint32_t flags);
static void (*p_AParcel_delete)(AParcel *parcel);
static binder_status_t (*p_AParcel_readInt32)(const AParcel *parcel, int32_t *value);
static binder_status_t (*p_AParcel_writeInt32)(AParcel *parcel, int32_t value);
static binder_status_t (*p_AParcel_writeBool)(AParcel *parcel, bool value);
static binder_status_t (*p_AParcel_writeString)(AParcel *parcel, const char *string, int32_t length);
static binder_status_t (*p_AParcel_writeStatusHeader)(AParcel *parcel, const AStatus *status);
static binder_status_t (*p_AParcel_readStatusHeader)(const AParcel *parcel, AStatus **status);
static AStatus *(*p_AStatus_newOk)(void);
static bool (*p_AStatus_isOk)(const AStatus *status);
static void (*p_AStatus_delete)(AStatus *status);
static binder_status_t (*p_AServiceManager_addService)(AIBinder *service, const char *instance);
static AIBinder *(*p_AServiceManager_checkService)(const char *instance);
static void (*p_ABinderProcess_startThreadPool)(void);
static void (*p_ABinderProcess_joinThreadPool)(void);
static bool (*p_ABinderProcess_setThreadPoolMaxThreadCount)(uint32_t numThreads);

#define LOGI(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_INFO,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGW(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_WARN,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGE(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_ERROR, TAG, fmt, ##__VA_ARGS__); } while (0)

static const char *const kDfInstance   = "vendor.xiaomi.hardware.displayfeature_aidl.IDisplayFeature/default";
static const char *const kDfDescriptor = "vendor.xiaomi.hardware.displayfeature_aidl.IDisplayFeature";
static const char *const kDfHash       = "aff8a2e5c8a611565115fd1a30bb902f64dd336f";

static const char *const kPqInstance   = "vendor.mediatek.hardware.pq_aidl.IPictureQuality_AIDL/default";
static const char *const kPqDescriptor = "vendor.mediatek.hardware.pq_aidl.IPictureQuality_AIDL";

static uint64_t g_lock[8];
static AIBinder_Class *g_pq_class = NULL;
static AIBinder *g_pq_binder = NULL;

/* Cached active display state */
static int32_t g_color_scheme = DF_MODE_VIVID;  /* 0=Orig, 1=Vivid, 2=Sat */
static int32_t g_rgb_r = 1024, g_rgb_g = 1024, g_rgb_b = 1024;
static int32_t g_exp_r = 255, g_exp_g = 255, g_exp_b = 255;
static int32_t g_game_hdr = 0;

static int32_t clamp_i32(int32_t v, int32_t lo, int32_t hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static void *dummy_onCreate(void *args) { return args; }
static void dummy_onDestroy(void *userData) { (void)userData; }
static binder_status_t dummy_onTransact(
    AIBinder *b, transaction_code_t c, const AParcel *in, AParcel *out) {
    (void)b; (void)c; (void)in; (void)out;
    return STATUS_UNKNOWN_TRANSACTION;
}

static AIBinder *get_pq_binder_locked(void) {
    if (g_pq_binder != NULL) {
        if (p_AIBinder_isAlive(g_pq_binder)) {
            return g_pq_binder;
        }
        p_AIBinder_decStrong(g_pq_binder);
        g_pq_binder = NULL;
    }

    AIBinder *b = p_AServiceManager_checkService(kPqInstance);
    if (!b) {
        LOGW("MTK PQ HAL %s not ready yet", kPqInstance);
        return NULL;
    }
    if (!p_AIBinder_associateClass(b, g_pq_class)) {
        LOGE("AIBinder_associateClass(IPictureQuality_AIDL) failed");
        p_AIBinder_decStrong(b);
        return NULL;
    }
    g_pq_binder = b;
    LOGI("Connected to %s", kPqInstance);
    return g_pq_binder;
}

static int pq_call_ints(transaction_code_t tx, int n, const int32_t *args) {
    AIBinder *pq = get_pq_binder_locked();
    if (!pq) return -1;

    AParcel *in = NULL;
    AParcel *out = NULL;
    binder_status_t st = p_AIBinder_prepareTransaction(pq, &in);
    if (st != STATUS_OK || !in) {
        LOGW("PQ prepareTransaction(tx=0x%x) failed: %d", tx, st);
        return -1;
    }

    for (int i = 0; i < n; i++) {
        st = p_AParcel_writeInt32(in, args[i]);
        if (st != STATUS_OK) {
            p_AParcel_delete(in);
            return -1;
        }
    }

    st = p_AIBinder_transact(pq, tx, &in, &out, 0);
    if (st != STATUS_OK) {
        LOGW("PQ transact(tx=0x%x) failed: %d", tx, st);
        if (out) p_AParcel_delete(out);
        p_AIBinder_decStrong(g_pq_binder);
        g_pq_binder = NULL;
        return -1;
    }

    int ret = 0;
    if (out) {
        AStatus *rst = NULL;
        if (p_AParcel_readStatusHeader(out, &rst) == STATUS_OK && rst) {
            if (!p_AStatus_isOk(rst)) ret = -1;
            p_AStatus_delete(rst);
        }
        p_AParcel_delete(out);
    }
    return ret;
}

static int pq_enable_bluelight(bool enable, int32_t step) {
    AIBinder *pq = get_pq_binder_locked();
    if (!pq) return -1;

    AParcel *in = NULL;
    AParcel *out = NULL;
    binder_status_t st = p_AIBinder_prepareTransaction(pq, &in);
    if (st != STATUS_OK || !in) return -1;

    st = p_AParcel_writeBool(in, enable);
    if (st == STATUS_OK) st = p_AParcel_writeInt32(in, step);
    if (st != STATUS_OK) {
        p_AParcel_delete(in);
        return -1;
    }

    st = p_AIBinder_transact(pq, PQ_TXN_ENABLE_BLUELIGHT, &in, &out, 0);
    if (st != STATUS_OK) {
        if (out) p_AParcel_delete(out);
        p_AIBinder_decStrong(g_pq_binder);
        g_pq_binder = NULL;
        return -1;
    }
    if (out) p_AParcel_delete(out);
    return 0;
}

static void pq_set_mode(int32_t mode) {
    int32_t a[2] = { mode, 1 };
    pq_call_ints(PQ_TXN_SET_PQ_MODE, 2, a);
}

static void pq_set_rgb(int32_t r, int32_t g, int32_t b) {
    int32_t a[4] = {
        clamp_i32(r, 256, 1024),
        clamp_i32(g, 256, 1024),
        clamp_i32(b, 256, 1024),
        1
    };
    pq_call_ints(PQ_TXN_SET_RGB_GAIN, 4, a);
}

static void pq_set_index(int32_t level, int32_t idx) {
    int32_t a[5] = { clamp_i32(level, 0, 9), 0, 0, idx, 1 };
    pq_call_ints(PQ_TXN_SET_PQ_INDEX, 5, a);
}

static void pq_set_tdshp(int32_t flag) {
    int32_t a[1] = { flag };
    pq_call_ints(PQ_TXN_SET_TDSHP_FLAG, 1, a);
}

static void decode_color_temp(int32_t val, int32_t *out_r, int32_t *out_g, int32_t *out_b) {
    if (val == 1) {
        /* Warm preset */
        *out_r = 1024; *out_g = 950; *out_b = 845;
        return;
    }
    if (val == 2 || val == 0) {
        /* Default / Neutral preset */
        *out_r = 1024; *out_g = 1024; *out_b = 1024;
        return;
    }
    if (val == 3) {
        /* Cool preset */
        *out_r = 900; *out_g = 970; *out_b = 1024;
        return;
    }
    /* Custom color wheel pixel (ARGB 0xFFRRGGBB or packed RGB) */
    int32_t r = (val >> 16) & 0xFF;
    int32_t g = (val >> 8) & 0xFF;
    int32_t b = val & 0xFF;
    int32_t m = r;
    if (g > m) m = g;
    if (b > m) m = b;
    if (m <= 0) {
        *out_r = 1024; *out_g = 1024; *out_b = 1024;
        return;
    }
    /* Keep peak channel at 1024 and smoothly scale lower channels in [740..1024] */
    *out_r = 740 + (r * 284) / m;
    *out_g = 740 + (g * 284) / m;
    *out_b = 740 + (b * 284) / m;
}

static void apply_color_scheme_locked(int32_t scheme, int32_t ct_val) {
    g_color_scheme = scheme;
    if (ct_val != 0 && ct_val != 255) {
        decode_color_temp(ct_val, &g_rgb_r, &g_rgb_g, &g_rgb_b);
    }

    if (scheme == DF_MODE_ORIGINAL) {
        /* Original / Pro: neutral sRGB-like STANDARD profile */
        pq_set_mode(MTK_PQ_MODE_STANDARD);
        pq_set_tdshp(0);
    } else if (scheme == DF_MODE_VIVID) {
        /* Vivid: MTK VIVID profile (x6871_cust_color Index_3) */
        pq_set_mode(MTK_PQ_MODE_VIVID);
        pq_set_tdshp(1);
    } else {
        /* Saturated: MTK USER profile (x6871_cust_color Index_6: SatGain=9, SatAdj=16) */
        pq_set_mode(MTK_PQ_MODE_USER);
        pq_set_index(8, MTK_PQ_IDX_SAT_GAIN);
        pq_set_index(6, MTK_PQ_IDX_CONTRAST);
        pq_set_tdshp(1);
    }
    pq_set_rgb(g_rgb_r, g_rgb_g, g_rgb_b);
}

static void apply_game_hdr_locked(int32_t level) {
    g_game_hdr = level;
    if (level <= 0) {
        /* Restore user's Colour Scheme cleanly when exiting game or turning Off */
        apply_color_scheme_locked(g_color_scheme, 0);
        return;
    }

    if (level == 1) {
        /* Bright: lifted shadow brightness + clean vivid colors */
        pq_set_mode(MTK_PQ_MODE_USER);
        pq_set_index(9, MTK_PQ_IDX_BRIGHTNESS);
        pq_set_index(7, MTK_PQ_IDX_SAT_GAIN);
        pq_set_index(6, MTK_PQ_IDX_CONTRAST);
        pq_set_index(5, MTK_PQ_IDX_SHP_GAIN);
        pq_set_tdshp(1);
        pq_set_rgb(1024, 1024, 1024);
    } else if (level == 2) {
        /* Moderate: balanced punchy contrast + clarity */
        pq_set_mode(MTK_PQ_MODE_VIVID);
        pq_set_index(6, MTK_PQ_IDX_BRIGHTNESS);
        pq_set_index(7, MTK_PQ_IDX_SAT_GAIN);
        pq_set_index(7, MTK_PQ_IDX_CONTRAST);
        pq_set_index(7, MTK_PQ_IDX_SHP_GAIN);
        pq_set_tdshp(1);
        pq_set_rgb(1024, 1024, 1024);
    } else {
        /* Strong (level >= 3): max saturation, contrast, sharpness & detail */
        pq_set_mode(MTK_PQ_MODE_USER);
        pq_set_index(8, MTK_PQ_IDX_BRIGHTNESS);
        pq_set_index(9, MTK_PQ_IDX_SAT_GAIN);
        pq_set_index(9, MTK_PQ_IDX_CONTRAST);
        pq_set_index(9, MTK_PQ_IDX_SHP_GAIN);
        pq_set_tdshp(1);
        pq_set_rgb(1024, 1024, 1024);
    }
}

static void apply_expert_cookie_locked(int32_t cookie, int32_t value) {
    switch (cookie) {
        case 0: { /* colorGamut: 0=Orig, 1=P3, 2=sRGB, 3=Enhanced */
            int32_t m = MTK_PQ_MODE_STANDARD;
            if (value == 1) m = MTK_PQ_MODE_VIVID;
            else if (value == 3) m = MTK_PQ_MODE_USER;
            pq_set_mode(m);
            break;
        }
        case 1: g_exp_r = clamp_i32(value, 1, 255); goto update_exp_rgb;
        case 2: g_exp_g = clamp_i32(value, 1, 255); goto update_exp_rgb;
        case 3: g_exp_b = clamp_i32(value, 1, 255);
        update_exp_rgb:
            g_rgb_r = (g_exp_r * 1024) / 255;
            g_rgb_g = (g_exp_g * 1024) / 255;
            g_rgb_b = (g_exp_b * 1024) / 255;
            pq_set_rgb(g_rgb_r, g_rgb_g, g_rgb_b);
            break;
        case 4: { /* Hue */
            int32_t a[2] = { clamp_i32(value, -180, 180), 1 };
            pq_call_ints(PQ_TXN_SET_HUE_OFFSET, 2, a);
            break;
        }
        case 5: { /* Saturation (-50..+50 -> 0..9, default 0 -> 4) */
            int32_t lvl = 4 + (value / 12);
            pq_set_index(lvl, MTK_PQ_IDX_SAT_GAIN);
            break;
        }
        case 6: { /* Value / Brightness (-50..+50 -> 0..9, default 0 -> 4) */
            int32_t lvl = 4 + (value / 12);
            pq_set_index(lvl, MTK_PQ_IDX_BRIGHTNESS);
            break;
        }
        case 7: { /* Contrast (-50..+50 -> 0..9, default 0 -> 4) */
            int32_t lvl = 4 + (value / 12);
            pq_set_index(lvl, MTK_PQ_IDX_CONTRAST);
            break;
        }
        case 8: { /* Gamma (170..270, default 220 -> MTK gamma index 0..8, neutral 4) */
            int32_t idx = clamp_i32(4 + ((value - 220) / 12), 0, 8);
            int32_t a[2] = { idx, 1 };
            pq_call_ints(PQ_TXN_SET_GAMMA_INDEX, 2, a);
            break;
        }
        default:
            break;
    }
}

static void handle_set_feature(int32_t display_id, int32_t mode, int32_t value, int32_t cookie) {
    (void)display_id;
    pthread_mutex_lock(g_lock);
    LOGI("setFeature(mode=%d, val=0x%x/%d, cookie=%d)", mode, value, value, cookie);

    switch (mode) {
        case DF_MODE_ORIGINAL:
        case DF_MODE_VIVID:
        case DF_MODE_SATURATED:
            if (g_game_hdr == 0) {
                apply_color_scheme_locked(mode, value);
            } else {
                g_color_scheme = mode;
            }
            break;

        case DF_MODE_COLOR_TEMP:
            decode_color_temp(value, &g_rgb_r, &g_rgb_g, &g_rgb_b);
            if (g_game_hdr == 0) {
                pq_set_rgb(g_rgb_r, g_rgb_g, g_rgb_b);
            }
            break;

        case DF_MODE_GAME_HDR:
            apply_game_hdr_locked(value);
            break;

        case DF_MODE_EXPERT:
            apply_expert_cookie_locked(cookie, value);
            break;

        case DF_MODE_READING: {
            if (value <= 0) {
                pq_enable_bluelight(false, 1);
                int32_t a[2] = { 0, 1 };
                pq_call_ints(PQ_TXN_SET_BLUELIGHT_STRENGTH, 2, a);
            } else {
                int32_t str = (value >= 256) ? 128 : clamp_i32(value, 1, 255);
                pq_enable_bluelight(true, 1);
                int32_t a[2] = { str, 1 };
                pq_call_ints(PQ_TXN_SET_BLUELIGHT_STRENGTH, 2, a);
            }
            break;
        }

        default:
            break;
    }

    pthread_mutex_unlock(g_lock);
}

static binder_status_t write_ok_status(AParcel *out) {
    AStatus *st = p_AStatus_newOk();
    binder_status_t rc = p_AParcel_writeStatusHeader(out, st);
    p_AStatus_delete(st);
    return rc;
}

static size_t cstrlen(const char *s) {
    size_t n = 0;
    while (s[n]) n++;
    return n;
}

static void *df_on_create(void *args) { return args; }
static void df_on_destroy(void *userData) { (void)userData; }

static binder_status_t df_on_transact(
    AIBinder *binder, transaction_code_t code, const AParcel *in, AParcel *out)
{
    (void)binder;

    if (code == TXN_GET_INTERFACE_VERSION) {
        binder_status_t rc = write_ok_status(out);
        if (rc != STATUS_OK) return rc;
        return p_AParcel_writeInt32(out, 1);
    }
    if (code == TXN_GET_INTERFACE_HASH) {
        binder_status_t rc = write_ok_status(out);
        if (rc != STATUS_OK) return rc;
        return p_AParcel_writeString(out, kDfHash, (int32_t)cstrlen(kDfHash));
    }

    if (code == DF_TXN_SET_FEATURE) {
        int32_t display_id = 0, mode = 0, value = 0, cookie = 0;
        p_AParcel_readInt32(in, &display_id);
        p_AParcel_readInt32(in, &mode);
        p_AParcel_readInt32(in, &value);
        p_AParcel_readInt32(in, &cookie);
        handle_set_feature(display_id, mode, value, cookie);
        return write_ok_status(out);
    }

    if (code == DF_TXN_REGISTER_CALLBACK) {
        int32_t display_id = 0;
        p_AParcel_readInt32(in, &display_id);
        LOGI("registerCallback(display=%d)", display_id);
        return write_ok_status(out);
    }

    /* Accept any auxiliary IDisplayFeature V1 transactions cleanly with OK */
    return write_ok_status(out);
}

static int resolve_libs(void) {
    void *hlog = dlopen("liblog.so", RTLD_NOW);
    if (hlog) {
        p_log_print = dlsym(hlog, "__android_log_print");
    }
    void *hb = dlopen("libbinder_ndk.so", RTLD_NOW);
    if (!hb) {
        LOGE("dlopen(libbinder_ndk.so) failed: %s", dlerror());
        return -1;
    }

    p_AIBinder_Class_define                     = dlsym(hb, "AIBinder_Class_define");
    p_AIBinder_new                              = dlsym(hb, "AIBinder_new");
    p_AIBinder_associateClass                   = dlsym(hb, "AIBinder_associateClass");
    p_AIBinder_isAlive                          = dlsym(hb, "AIBinder_isAlive");
    p_AIBinder_decStrong                        = dlsym(hb, "AIBinder_decStrong");
    p_AIBinder_prepareTransaction               = dlsym(hb, "AIBinder_prepareTransaction");
    p_AIBinder_transact                         = dlsym(hb, "AIBinder_transact");
    p_AParcel_delete                            = dlsym(hb, "AParcel_delete");
    p_AParcel_readInt32                         = dlsym(hb, "AParcel_readInt32");
    p_AParcel_writeInt32                        = dlsym(hb, "AParcel_writeInt32");
    p_AParcel_writeBool                         = dlsym(hb, "AParcel_writeBool");
    p_AParcel_writeString                       = dlsym(hb, "AParcel_writeString");
    p_AParcel_writeStatusHeader                 = dlsym(hb, "AParcel_writeStatusHeader");
    p_AParcel_readStatusHeader                  = dlsym(hb, "AParcel_readStatusHeader");
    p_AStatus_newOk                             = dlsym(hb, "AStatus_newOk");
    p_AStatus_isOk                              = dlsym(hb, "AStatus_isOk");
    p_AStatus_delete                            = dlsym(hb, "AStatus_delete");
    p_AServiceManager_addService                = dlsym(hb, "AServiceManager_addService");
    p_AServiceManager_checkService              = dlsym(hb, "AServiceManager_checkService");
    p_ABinderProcess_startThreadPool            = dlsym(hb, "ABinderProcess_startThreadPool");
    p_ABinderProcess_joinThreadPool             = dlsym(hb, "ABinderProcess_joinThreadPool");
    p_ABinderProcess_setThreadPoolMaxThreadCount = dlsym(hb, "ABinderProcess_setThreadPoolMaxThreadCount");

    if (!p_AIBinder_Class_define || !p_AIBinder_new || !p_AIBinder_associateClass ||
        !p_AIBinder_isAlive || !p_AIBinder_decStrong || !p_AIBinder_prepareTransaction ||
        !p_AIBinder_transact || !p_AParcel_delete || !p_AParcel_readInt32 ||
        !p_AParcel_writeInt32 || !p_AParcel_writeBool || !p_AParcel_writeString ||
        !p_AParcel_writeStatusHeader || !p_AParcel_readStatusHeader ||
        !p_AStatus_newOk || !p_AStatus_isOk || !p_AStatus_delete ||
        !p_AServiceManager_addService || !p_AServiceManager_checkService ||
        !p_ABinderProcess_startThreadPool || !p_ABinderProcess_joinThreadPool) {
        LOGE("missing required libbinder_ndk symbols");
        return -1;
    }
    return 0;
}

void _start(void) {
    pthread_mutex_init(g_lock, NULL);

    if (resolve_libs() != 0) _exit(1);

    if (p_ABinderProcess_setThreadPoolMaxThreadCount) {
        p_ABinderProcess_setThreadPoolMaxThreadCount(4);
    }
    p_ABinderProcess_startThreadPool();

    g_pq_class = p_AIBinder_Class_define(
        kPqDescriptor, dummy_onCreate, dummy_onDestroy, dummy_onTransact);
    if (!g_pq_class) {
        LOGE("AIBinder_Class_define(IPictureQuality_AIDL) failed");
        _exit(2);
    }

    AIBinder_Class *df_cls = p_AIBinder_Class_define(
        kDfDescriptor, df_on_create, df_on_destroy, df_on_transact);
    if (!df_cls) {
        LOGE("AIBinder_Class_define(IDisplayFeature) failed");
        _exit(3);
    }

    AIBinder *svc = p_AIBinder_new(df_cls, NULL);
    if (!svc) {
        LOGE("AIBinder_new(IDisplayFeature) failed");
        _exit(4);
    }

    binder_status_t st = p_AServiceManager_addService(svc, kDfInstance);
    if (st != STATUS_OK) {
        LOGE("AServiceManager_addService(%s) failed: %d", kDfInstance, st);
        _exit(5);
    }
    LOGI("Registered %s (MTK IPictureQuality_AIDL bridge active)", kDfInstance);

    p_ABinderProcess_joinThreadPool();
    _exit(0);
}
