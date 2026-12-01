/*
 * vendor.xiaomi.hardware.displayfeature-service
 * Android 15 Vendor / HyperOS 3 ARM64 AIDL -> HIDL PQ 2.0 bridge for Infinix Note 40 Pro (X6851B, MT6855).
 *
 * Registers vendor.xiaomi.hardware.displayfeature_aidl.IDisplayFeature/default
 * (V1, hash aff8a2e5c8a611565115fd1a30bb902f64dd336f) and translates HyperOS 3
 * DisplayFeatureManagerService requests directly to X6851B's live MediaTek HIDL PQ HAL
 * (vendor.mediatek.hardware.pq@2.0::IPictureQuality/default):
 *   - mode=0  (Original / Pro Colour Scheme)   -> setPQMode(STANDARD) + RGB gain
 *   - mode=1  (Vivid Colour Scheme)            -> setPQMode(VIVID)    + RGB gain
 *   - mode=2  (Saturated Colour Scheme)        -> setPQMode(USER)     + RGB gain
 *   - mode=3  (Reading / Eye-care Mode)        -> enableBlueLight + setBlueLightStrength
 *   - mode=19 (Game Space Enhanced Visuals)    -> Off / Bright / Moderate / Strong via MTK PQ
 *   - mode=23 (Color Temperature preset/wheel) -> setRGBGain (1024-scale CCORR)
 *   - mode=26 (Advanced / Expert Mode 0..8)    -> Gamut, RGB, Sat/Val/Contrast, Gamma
 *
 * Links strictly against libc.so + libdl.so.
 */

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

extern void *dlopen(const char *filename, int flag);
extern void *dlsym(void *handle, const char *symbol);
extern char *dlerror(void);
extern void free(void *ptr);
extern int usleep(uint32_t usec);
extern int pthread_mutex_lock(void *mutex);
extern int pthread_mutex_unlock(void *mutex);
extern int pthread_mutex_init(void *mutex, const void *attr);
extern void _exit(int status);

#define RTLD_NOW 2

#define ANDROID_LOG_INFO  4
#define ANDROID_LOG_WARN  5
#define ANDROID_LOG_ERROR 6

#define TAG "X6851BDisplayFeature"

typedef struct AIBinder AIBinder;
typedef struct AIBinder_Class AIBinder_Class;
typedef struct AParcel AParcel;
typedef struct AStatus AStatus;
typedef int32_t binder_status_t;
typedef uint32_t transaction_code_t;

#define STATUS_OK 0
#define TXN_GET_INTERFACE_VERSION 0x00ffffffu
#define TXN_GET_INTERFACE_HASH    0x00fffffeu

/* Exact AIDL V1 transaction codes from DisplayFeatureManagerService */
#define DF_TXN_REGISTER_CALLBACK 2
#define DF_TXN_SET_FEATURE       7

/* HyperOS DisplayFeature mode IDs */
#define DF_MODE_ORIGINAL         0
#define DF_MODE_VIVID            1
#define DF_MODE_SATURATED        2
#define DF_MODE_READING          3
#define DF_MODE_GAME_HDR         19
#define DF_MODE_COLOR_TEMP       23
#define DF_MODE_EXPERT           26

/* MTK PQ mode IDs */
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
static binder_status_t (*p_AParcel_readInt32)(const AParcel *parcel, int32_t *value);
static binder_status_t (*p_AParcel_writeInt32)(AParcel *parcel, int32_t value);
static binder_status_t (*p_AParcel_writeString)(AParcel *parcel, const char *string, int32_t length);
static binder_status_t (*p_AParcel_writeStatusHeader)(AParcel *parcel, const AStatus *status);
static AStatus *(*p_AStatus_newOk)(void);
static void (*p_AStatus_delete)(AStatus *status);
static binder_status_t (*p_AServiceManager_addService)(AIBinder *service, const char *instance);
static void (*p_ABinderProcess_startThreadPool)(void);
static void (*p_ABinderProcess_joinThreadPool)(void);
static bool (*p_ABinderProcess_setThreadPoolMaxThreadCount)(uint32_t numThreads);

#define LOGI(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_INFO,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGW(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_WARN,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGE(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_ERROR, TAG, fmt, ##__VA_ARGS__); } while (0)

static const char *const kDfInstance   = "vendor.xiaomi.hardware.displayfeature_aidl.IDisplayFeature/default";
static const char *const kDfDescriptor = "vendor.xiaomi.hardware.displayfeature_aidl.IDisplayFeature";
static const char *const kDfHash       = "aff8a2e5c8a611565115fd1a30bb902f64dd336f";

/* HIDL PQ 2.0 resolved function pointers */
static void *g_pq_try_get_service = NULL;
static void *g_pq_set_mode        = NULL;
static void *g_pq_set_index       = NULL;
static void *g_pq_set_gamma       = NULL;
static void *g_pq_enable_bl       = NULL;
static void *g_pq_set_bl_str      = NULL;
static void *g_pq_set_rgb         = NULL;
static void *g_pq_set_tdshp       = NULL;
static void *g_pq_svc             = NULL;

static uint64_t g_lock[8];

/* Cached active display state */
static int32_t g_color_scheme = DF_MODE_VIVID;
static int32_t g_rgb_r = 1024, g_rgb_g = 1024, g_rgb_b = 1024;
static int32_t g_exp_r = 255, g_exp_g = 255, g_exp_b = 255;
static int32_t g_game_hdr = 0;

typedef struct __attribute__((aligned(8))) {
    uint8_t size_x2;
    char data[23];
} LibcxxShortString;

typedef struct __attribute__((aligned(8))) {
    int32_t mException;
    int32_t mErrorCode;
    uint8_t mDesc[24];
    uint8_t mChecked;
    uint8_t _pad[3];
    int32_t mVal;
    uint64_t _guard[2];
} HidlReturnInt32;

static void zero_mem(void *p, size_t n) {
    uint8_t *b = (uint8_t *)p;
    for (size_t i = 0; i < n; i++) b[i] = 0;
}

static void cleanup_hidl_ret(HidlReturnInt32 *ret) {
    if (ret->mDesc[0] & 1) {
        void *heap_str = NULL;
        uint8_t *src = &ret->mDesc[16];
        uint8_t *dst = (uint8_t *)&heap_str;
        for (int i = 0; i < 8; i++) dst[i] = src[i];
        if (heap_str) free(heap_str);
    }
}

static void *call_hidl_try_get_service(void *fn, const LibcxxShortString *name, uint32_t get_stub) {
    void *sp_out = NULL;
    register void *r_x8 __asm__("x8") = &sp_out;
    register const void *r_x0 __asm__("x0") = name;
    register uint64_t r_x1 __asm__("x1") = get_stub;
    register void *r_fn __asm__("x9") = fn;
    __asm__ volatile(
        "blr %3\n"
        : "+r"(r_x0), "+r"(r_x1), "+r"(r_x8), "+r"(r_fn)
        :
        : "x2","x3","x4","x5","x6","x7","x10","x11","x12","x13","x14","x15","x16","x17","x30","memory","cc"
    );
    return sp_out;
}

static int32_t call_hidl_1(void *fn, void *svc, uint64_t a1) {
    HidlReturnInt32 ret;
    zero_mem(&ret, sizeof(ret));
    register void *r_x8 __asm__("x8") = &ret;
    register void *r_x0 __asm__("x0") = svc;
    register uint64_t r_x1 __asm__("x1") = a1;
    register void *r_fn __asm__("x9") = fn;
    __asm__ volatile(
        "blr %3\n"
        : "+r"(r_x0), "+r"(r_x1), "+r"(r_x8), "+r"(r_fn)
        :
        : "x2","x3","x4","x5","x6","x7","x10","x11","x12","x13","x14","x15","x16","x17","x30","memory","cc"
    );
    cleanup_hidl_ret(&ret);
    if (ret.mException != 0 || ret.mErrorCode != 0) return -1;
    return ret.mVal;
}

static int32_t call_hidl_2(void *fn, void *svc, uint64_t a1, uint64_t a2) {
    HidlReturnInt32 ret;
    zero_mem(&ret, sizeof(ret));
    register void *r_x8 __asm__("x8") = &ret;
    register void *r_x0 __asm__("x0") = svc;
    register uint64_t r_x1 __asm__("x1") = a1;
    register uint64_t r_x2 __asm__("x2") = a2;
    register void *r_fn __asm__("x9") = fn;
    __asm__ volatile(
        "blr %4\n"
        : "+r"(r_x0), "+r"(r_x1), "+r"(r_x2), "+r"(r_x8), "+r"(r_fn)
        :
        : "x3","x4","x5","x6","x7","x10","x11","x12","x13","x14","x15","x16","x17","x30","memory","cc"
    );
    cleanup_hidl_ret(&ret);
    if (ret.mException != 0 || ret.mErrorCode != 0) return -1;
    return ret.mVal;
}

static int32_t call_hidl_4(void *fn, void *svc, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4) {
    HidlReturnInt32 ret;
    zero_mem(&ret, sizeof(ret));
    register void *r_x8 __asm__("x8") = &ret;
    register void *r_x0 __asm__("x0") = svc;
    register uint64_t r_x1 __asm__("x1") = a1;
    register uint64_t r_x2 __asm__("x2") = a2;
    register uint64_t r_x3 __asm__("x3") = a3;
    register uint64_t r_x4 __asm__("x4") = a4;
    register void *r_fn __asm__("x9") = fn;
    __asm__ volatile(
        "blr %6\n"
        : "+r"(r_x0), "+r"(r_x1), "+r"(r_x2), "+r"(r_x3), "+r"(r_x4), "+r"(r_x8), "+r"(r_fn)
        :
        : "x5","x6","x7","x10","x11","x12","x13","x14","x15","x16","x17","x30","memory","cc"
    );
    cleanup_hidl_ret(&ret);
    if (ret.mException != 0 || ret.mErrorCode != 0) return -1;
    return ret.mVal;
}

static int32_t call_hidl_5(void *fn, void *svc, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4, uint64_t a5) {
    HidlReturnInt32 ret;
    zero_mem(&ret, sizeof(ret));
    register void *r_x8 __asm__("x8") = &ret;
    register void *r_x0 __asm__("x0") = svc;
    register uint64_t r_x1 __asm__("x1") = a1;
    register uint64_t r_x2 __asm__("x2") = a2;
    register uint64_t r_x3 __asm__("x3") = a3;
    register uint64_t r_x4 __asm__("x4") = a4;
    register uint64_t r_x5 __asm__("x5") = a5;
    register void *r_fn __asm__("x9") = fn;
    __asm__ volatile(
        "blr %7\n"
        : "+r"(r_x0), "+r"(r_x1), "+r"(r_x2), "+r"(r_x3), "+r"(r_x4), "+r"(r_x5), "+r"(r_x8), "+r"(r_fn)
        :
        : "x6","x7","x10","x11","x12","x13","x14","x15","x16","x17","x30","memory","cc"
    );
    cleanup_hidl_ret(&ret);
    if (ret.mException != 0 || ret.mErrorCode != 0) return -1;
    return ret.mVal;
}

static int32_t clamp_i32(int32_t v, int32_t lo, int32_t hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static void *get_pq_svc_locked(void) {
    if (g_pq_svc != NULL) return g_pq_svc;
    if (!g_pq_try_get_service) return NULL;

    LibcxxShortString def_name;
    zero_mem(&def_name, sizeof(def_name));
    def_name.size_x2 = (uint8_t)(7 << 1);
    def_name.data[0] = 'd'; def_name.data[1] = 'e'; def_name.data[2] = 'f';
    def_name.data[3] = 'a'; def_name.data[4] = 'u'; def_name.data[5] = 'l';
    def_name.data[6] = 't';

    for (int i = 0; i < 3; i++) {
        void *svc = call_hidl_try_get_service(g_pq_try_get_service, &def_name, 0);
        if (svc) {
            g_pq_svc = svc;
            LOGI("Connected to HIDL vendor.mediatek.hardware.pq@2.0::IPictureQuality/default (%p)", svc);
            return g_pq_svc;
        }
        usleep(100000);
    }
    LOGW("HIDL IPictureQuality/default not available yet");
    return NULL;
}

static void pq_set_mode(int32_t mode) {
    void *svc = get_pq_svc_locked();
    if (!svc || !g_pq_set_mode) return;
    int32_t rc = call_hidl_2(g_pq_set_mode, svc, (uint32_t)mode, 1);
    if (rc < 0) { g_pq_svc = NULL; }
}

static void pq_set_rgb(int32_t r, int32_t g, int32_t b) {
    void *svc = get_pq_svc_locked();
    if (!svc || !g_pq_set_rgb) return;
    int32_t rc = call_hidl_4(
        g_pq_set_rgb, svc,
        (uint32_t)clamp_i32(r, 256, 1024),
        (uint32_t)clamp_i32(g, 256, 1024),
        (uint32_t)clamp_i32(b, 256, 1024),
        1);
    if (rc < 0) { g_pq_svc = NULL; }
}

static void pq_set_index(int32_t level, int32_t idx) {
    void *svc = get_pq_svc_locked();
    if (!svc || !g_pq_set_index) return;
    int32_t rc = call_hidl_5(
        g_pq_set_index, svc,
        (uint32_t)clamp_i32(level, 0, 9), 0, 0, (uint32_t)idx, 1);
    if (rc < 0) { g_pq_svc = NULL; }
}

static void pq_set_tdshp(int32_t flag) {
    void *svc = get_pq_svc_locked();
    if (!svc || !g_pq_set_tdshp) return;
    int32_t rc = call_hidl_1(g_pq_set_tdshp, svc, (uint32_t)flag);
    if (rc < 0) { g_pq_svc = NULL; }
}

static void pq_set_gamma(int32_t idx) {
    void *svc = get_pq_svc_locked();
    if (!svc || !g_pq_set_gamma) return;
    int32_t rc = call_hidl_2(g_pq_set_gamma, svc, (uint32_t)idx, 1);
    if (rc < 0) { g_pq_svc = NULL; }
}

static void pq_enable_bluelight(bool enable, int32_t step) {
    void *svc = get_pq_svc_locked();
    if (!svc || !g_pq_enable_bl) return;
    int32_t rc = call_hidl_2(g_pq_enable_bl, svc, enable ? 1u : 0u, (uint32_t)step);
    if (rc < 0) { g_pq_svc = NULL; }
}

static void pq_set_bluelight_strength(int32_t str) {
    void *svc = get_pq_svc_locked();
    if (!svc || !g_pq_set_bl_str) return;
    int32_t rc = call_hidl_2(g_pq_set_bl_str, svc, (uint32_t)str, 1);
    if (rc < 0) { g_pq_svc = NULL; }
}

static void decode_color_temp(int32_t val, int32_t *out_r, int32_t *out_g, int32_t *out_b) {
    if (val == 1) { *out_r = 1024; *out_g = 950; *out_b = 845; return; }
    if (val == 2 || val == 0) { *out_r = 1024; *out_g = 1024; *out_b = 1024; return; }
    if (val == 3) { *out_r = 900; *out_g = 970; *out_b = 1024; return; }
    int32_t r = (val >> 16) & 0xFF;
    int32_t g = (val >> 8) & 0xFF;
    int32_t b = val & 0xFF;
    int32_t m = r;
    if (g > m) m = g;
    if (b > m) m = b;
    if (m <= 0) { *out_r = 1024; *out_g = 1024; *out_b = 1024; return; }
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
        pq_set_mode(MTK_PQ_MODE_STANDARD);
        pq_set_tdshp(0);
    } else if (scheme == DF_MODE_VIVID) {
        pq_set_mode(MTK_PQ_MODE_VIVID);
        pq_set_tdshp(1);
    } else {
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
        apply_color_scheme_locked(g_color_scheme, 0);
        return;
    }
    if (level == 1) {
        pq_set_mode(MTK_PQ_MODE_USER);
        pq_set_index(9, MTK_PQ_IDX_BRIGHTNESS);
        pq_set_index(7, MTK_PQ_IDX_SAT_GAIN);
        pq_set_index(6, MTK_PQ_IDX_CONTRAST);
        pq_set_index(5, MTK_PQ_IDX_SHP_GAIN);
        pq_set_tdshp(1);
        pq_set_rgb(1024, 1024, 1024);
    } else if (level == 2) {
        pq_set_mode(MTK_PQ_MODE_VIVID);
        pq_set_index(6, MTK_PQ_IDX_BRIGHTNESS);
        pq_set_index(7, MTK_PQ_IDX_SAT_GAIN);
        pq_set_index(7, MTK_PQ_IDX_CONTRAST);
        pq_set_index(7, MTK_PQ_IDX_SHP_GAIN);
        pq_set_tdshp(1);
        pq_set_rgb(1024, 1024, 1024);
    } else {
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
        case 0: {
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
        case 5:
            pq_set_index(4 + (value / 12), MTK_PQ_IDX_SAT_GAIN);
            break;
        case 6:
            pq_set_index(4 + (value / 12), MTK_PQ_IDX_BRIGHTNESS);
            break;
        case 7:
            pq_set_index(4 + (value / 12), MTK_PQ_IDX_CONTRAST);
            break;
        case 8:
            pq_set_gamma(clamp_i32(4 + ((value - 220) / 12), 0, 8));
            break;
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
            if (g_game_hdr == 0) apply_color_scheme_locked(mode, value);
            else g_color_scheme = mode;
            break;
        case DF_MODE_COLOR_TEMP:
            decode_color_temp(value, &g_rgb_r, &g_rgb_g, &g_rgb_b);
            if (g_game_hdr == 0) pq_set_rgb(g_rgb_r, g_rgb_g, g_rgb_b);
            break;
        case DF_MODE_GAME_HDR:
            apply_game_hdr_locked(value);
            break;
        case DF_MODE_EXPERT:
            apply_expert_cookie_locked(cookie, value);
            break;
        case DF_MODE_READING:
            if (value <= 0) {
                pq_enable_bluelight(false, 1);
                pq_set_bluelight_strength(0);
            } else {
                int32_t str = (value >= 256) ? 128 : clamp_i32(value, 1, 255);
                pq_enable_bluelight(true, 1);
                pq_set_bluelight_strength(str);
            }
            break;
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
    return write_ok_status(out);
}

static int resolve_libs(void) {
    void *hlog = dlopen("liblog.so", RTLD_NOW);
    if (hlog) p_log_print = dlsym(hlog, "__android_log_print");

    void *hb = dlopen("libbinder_ndk.so", RTLD_NOW);
    if (!hb) {
        LOGE("dlopen(libbinder_ndk.so) failed: %s", dlerror());
        return -1;
    }
    p_AIBinder_Class_define                     = dlsym(hb, "AIBinder_Class_define");
    p_AIBinder_new                              = dlsym(hb, "AIBinder_new");
    p_AParcel_readInt32                         = dlsym(hb, "AParcel_readInt32");
    p_AParcel_writeInt32                        = dlsym(hb, "AParcel_writeInt32");
    p_AParcel_writeString                       = dlsym(hb, "AParcel_writeString");
    p_AParcel_writeStatusHeader                 = dlsym(hb, "AParcel_writeStatusHeader");
    p_AStatus_newOk                             = dlsym(hb, "AStatus_newOk");
    p_AStatus_delete                            = dlsym(hb, "AStatus_delete");
    p_AServiceManager_addService                = dlsym(hb, "AServiceManager_addService");
    p_ABinderProcess_startThreadPool            = dlsym(hb, "ABinderProcess_startThreadPool");
    p_ABinderProcess_joinThreadPool             = dlsym(hb, "ABinderProcess_joinThreadPool");
    p_ABinderProcess_setThreadPoolMaxThreadCount = dlsym(hb, "ABinderProcess_setThreadPoolMaxThreadCount");

    if (!p_AIBinder_Class_define || !p_AIBinder_new || !p_AParcel_readInt32 ||
        !p_AParcel_writeInt32 || !p_AParcel_writeString || !p_AParcel_writeStatusHeader ||
        !p_AStatus_newOk || !p_AStatus_delete || !p_AServiceManager_addService ||
        !p_ABinderProcess_startThreadPool || !p_ABinderProcess_joinThreadPool) {
        LOGE("missing libbinder_ndk symbols");
        return -1;
    }

    void *hpq = dlopen("/vendor/lib64/vendor.mediatek.hardware.pq@2.0.so", RTLD_NOW);
    if (!hpq) hpq = dlopen("vendor.mediatek.hardware.pq@2.0.so", RTLD_NOW);
    if (!hpq) {
        LOGE("dlopen(vendor.mediatek.hardware.pq@2.0.so) failed: %s", dlerror());
        return -1;
    }

    g_pq_try_get_service = dlsym(hpq, "_ZN6vendor8mediatek8hardware2pq4V2_015IPictureQuality13tryGetServiceERKNSt3__112basic_stringIcNS5_11char_traitsIcEENS5_9allocatorIcEEEEb");
    g_pq_set_mode        = dlsym(hpq, "_ZN6vendor8mediatek8hardware2pq4V2_018BpHwPictureQuality9setPQModeEii");
    g_pq_set_index       = dlsym(hpq, "_ZN6vendor8mediatek8hardware2pq4V2_018BpHwPictureQuality10setPQIndexEiiiii");
    g_pq_set_gamma       = dlsym(hpq, "_ZN6vendor8mediatek8hardware2pq4V2_018BpHwPictureQuality13setGammaIndexEii");
    g_pq_enable_bl       = dlsym(hpq, "_ZN6vendor8mediatek8hardware2pq4V2_018BpHwPictureQuality15enableBlueLightEbi");
    g_pq_set_bl_str      = dlsym(hpq, "_ZN6vendor8mediatek8hardware2pq4V2_018BpHwPictureQuality20setBlueLightStrengthEii");
    g_pq_set_rgb         = dlsym(hpq, "_ZN6vendor8mediatek8hardware2pq4V2_018BpHwPictureQuality10setRGBGainEjjji");
    g_pq_set_tdshp       = dlsym(hpq, "_ZN6vendor8mediatek8hardware2pq4V2_018BpHwPictureQuality12setTDSHPFlagEi");

    if (!g_pq_try_get_service || !g_pq_set_mode || !g_pq_set_rgb) {
        LOGE("missing HIDL PQ 2.0 symbols");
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

    AIBinder_Class *df_cls = p_AIBinder_Class_define(
        kDfDescriptor, df_on_create, df_on_destroy, df_on_transact);
    if (!df_cls) _exit(2);

    AIBinder *svc = p_AIBinder_new(df_cls, NULL);
    if (!svc) _exit(3);

    binder_status_t st = p_AServiceManager_addService(svc, kDfInstance);
    if (st != STATUS_OK) {
        LOGE("AServiceManager_addService(%s) failed: %d", kDfInstance, st);
        _exit(4);
    }
    LOGI("Registered %s (MTK HIDL PQ 2.0 bridge active)", kDfInstance);
    /* Pre-connect to HIDL PQ */
    pthread_mutex_lock(g_lock);
    get_pq_svc_locked();
    pthread_mutex_unlock(g_lock);

    p_ABinderProcess_joinThreadPool();
    _exit(0);
}
