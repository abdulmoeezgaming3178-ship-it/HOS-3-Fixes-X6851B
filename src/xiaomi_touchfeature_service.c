/*
 * vendor.xiaomi.hw.touchfeature-service
 * Minimal Android 16 ARM64 AIDL bridge for Infinix X6871 (Goodix GT9916 + MT6895 touch_boost).
 *
 * Registers vendor.xiaomi.hw.touchfeature.ITouchFeature/default and bridges
 * HyperOS 3 SecurityCenter Game Turbo + TouchWakeUpFeatureManager AIDL transactions (1..14)
 * directly to X6871's real Goodix kernel proc nodes and MTK touch_boost:
 *   - /proc/main_gesture_flag              ("0" arms main panel gesture gate [ctrl+0x31]=1)
 *   - /proc/gesture_function               ("cc1"/"cc2" enables/disables 0xCC double-tap -> EV_KEY 198)
 *   - /proc/main_gesture_function          ("cc1"/"cc2" mirrors main panel gesture table)
 *   - /proc/tp_report_rate_switch          (0/1: Goodix game high report rate)
 *   - /proc/report_rate_switch             (0/1: Transsion report rate switch)
 *   - /proc/border_suppression             (0/1/3: Goodix edge rejection switch)
 *   - /proc/touch_boost/{enable,boost_duration,boost_cluster_0,1,2,boost_ta}
 *
 * Links only libc.so + libdl.so (loads libbinder_ndk.so & liblog.so via dlopen) and uses
 * proper Android Bionic dynamic CRT entry (__libc_init) so TLS/pthread/dlopen/malloc are
 * fully initialized before main().
 */

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

extern int open(const char *pathname, int flags, ...);
extern long write(int fd, const void *buf, size_t count);
extern int close(int fd);
extern unsigned int sleep(unsigned int seconds);
extern void *dlopen(const char *filename, int flag);
extern void *dlsym(void *handle, const char *symbol);
extern char *dlerror(void);
extern int pthread_mutex_lock(void *mutex);
extern int pthread_mutex_unlock(void *mutex);
extern int pthread_mutex_init(void *mutex, const void *attr);
extern int pthread_create(uint64_t *thread, const void *attr, void *(*start_routine)(void *), void *arg);
extern int pthread_detach(uint64_t thread);

#define O_WRONLY 1
#define RTLD_NOW 2

#define ANDROID_LOG_INFO  4
#define ANDROID_LOG_WARN  5
#define ANDROID_LOG_ERROR 6

#define TAG "X6871TouchFeature"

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

/* Exact AIDL V1 transaction codes from miui-framework.jar Lmiui/util/ITouchFeature; */
#define TXN_GET_MODE_CUR_VALUE        1
#define TXN_GET_MODE_DEF_VALUE        2
#define TXN_GET_MODE_MAX_VALUE        3
#define TXN_GET_MODE_MIN_VALUE        4
#define TXN_GET_MODE_VALUES           5
#define TXN_GET_TOUCH_EVENT           6
#define TXN_MODE_RESET                7
#define TXN_SET_MODE_EDGE_VALUE       8
#define TXN_SET_MODE_VALUE            9
#define TXN_GET_MODE_CUR_VALUE_STRING 10
#define TXN_GET_MODE_WHITELIST        11
#define TXN_REGISTER                  12
#define TXN_UNREGISTER                13
#define TXN_SET_MODE_PACKAGENAME      14

/* Mode IDs from Lmiui/util/ITouchFeature; */
#define TOUCH_GAME_MODE               0
#define TOUCH_ACTIVE_MODE             1
#define TOUCH_UP_THRESHOLD            2
#define TOUCH_TOLERANCE               3
#define TOUCH_WGH_MIN                 4
#define TOUCH_WGH_MAX                 5
#define TOUCH_WGH_STEP                6
#define TOUCH_EDGE_FILTER             7
#define TOUCH_MODE_DIRECTION          8
#define TOUCH_DOUBLETAP_MODE          14
#define TOUCH_EDGE_MODE               15
#define TOUCH_PERFORMANCE_MODE        21
#define TOUCH_TP_EDGE_MODE            25
#define TOUCH_SINGLETAP_MODE          34
#define TOUCH_GLOVE_MODE              40

#define TOUCH_GAMETUROTOOL_ALL        10000
#define TOUCH_GAMETUROTOOL_FOLLOW_UP  10001
#define TOUCH_GAMETUROTOOL_RESPONSE   10002
#define TOUCH_GAMETUROTOOL_SHAKING    10003
#define TOUCH_GAMETUROTOOL_MISTOUCH   10004
#define TOUCH_GAMETUROTOOL_HOTAREA    10005
#define TOUCH_GAMETURBOTOOL_VIBRATOR  10006
#define TOUCH_GAMETURBOTOOL_PACKAGE   10100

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
static binder_status_t (*p_AParcel_writeInt32Array)(AParcel *parcel, const int32_t *arrayData, int32_t length);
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

static const char *const kTouchInstance   = "vendor.xiaomi.hw.touchfeature.ITouchFeature/default";
static const char *const kTouchDescriptor = "vendor.xiaomi.hw.touchfeature.ITouchFeature";

static uint64_t g_lock[8];

/* Cached state for standard modes (0..63) and GameTurboTool modes (10000..10015) */
static int32_t g_std_cur[64];
static int32_t g_gt_cur[16];
static int32_t g_dt2w_applied = -1;

static int write_proc_raw(const char *path, const char *val, size_t len) {
    int fd = open(path, O_WRONLY);
    if (fd < 0) return -1;
    long n = write(fd, val, len);
    close(fd);
    return (n < 0) ? -1 : 0;
}

static size_t cstrlen(const char *s) {
    size_t n = 0;
    while (s[n]) n++;
    return n;
}

static void write_proc_str(const char *path, const char *s) {
    write_proc_raw(path, s, cstrlen(s));
}

static void apply_dt2w_state(int32_t enabled) {
    int32_t want = enabled ? 1 : 0;
    /* Hardware-verified on live X6871 adaptive-ts.ko + gt9916_common.ko (Round 20):
     *   CRITICAL ORDER:
     *   1. Write "cc1"/"cc2" to /proc/gesture_function and /proc/main_gesture_function FIRST
     *      so gesturedouble_enabled is set BEFORE gesture_mode_write("0") evaluates SetDozeStatus().
     *      (Writing main_gesture_flag="0" first while cc=0 caused state_change_machine to stay in
     *      TRAN_SUSPEND_MODE with Goodix_gsx_gesture unregistered!)
     *   2. Write "0" to /proc/main_gesture_flag SECOND to arm [main_controller+0x31]=1
     *      -> TRAN_GESTURE_SUSPEND_MODE -> Goodix_gsx_gesture registered -> 0xCC emits EV_KEY 198
     *      (mapped to WAKEUP WAKE in mtk-tpd.kl & Generic.kl, alongside 183 WAKEUP WAKE).
     *      Never write "1" while screen is on, and never touch absent sub-panel /proc/gesture_flag. */
    const char *cmd = want ? "cc1" : "cc2";
    int rc_fn   = write_proc_raw("/proc/gesture_function", cmd, 3);
    int rc_mfn  = write_proc_raw("/proc/main_gesture_function", cmd, 3);
    int rc_flag = write_proc_raw("/proc/main_gesture_flag", "0", 1);
    if (rc_fn == 0 || rc_mfn == 0) {
        g_dt2w_applied = want;
        LOGI("DT2W applied: %s (fn rc=%d, mfn rc=%d, main_gesture_flag rc=%d, enabled=%d)",
             cmd, rc_fn, rc_mfn, rc_flag, want);
    } else {
        LOGW("DT2W write(%s) failed (fn rc=%d, mfn rc=%d, flag rc=%d)", cmd, rc_fn, rc_mfn, rc_flag);
    }
}

/* Re-apply main_gesture_flag + current DT2W state after goodix_ts kernel probe completes */
static void *dt2w_boot_rearm_thread(void *arg) {
    (void)arg;
    static const unsigned int delays[3] = { 3, 6, 12 };
    for (int i = 0; i < 3; i++) {
        sleep(delays[i]);
        pthread_mutex_lock(g_lock);
        int32_t cur = g_std_cur[TOUCH_DOUBLETAP_MODE];
        apply_dt2w_state(cur);
        pthread_mutex_unlock(g_lock);
    }
    return NULL;
}

static void apply_touch_boost(int game_mode, int response_lvl, int follow_lvl) {
    /*
     * X6871 (Dimensity 8200 Ultimate) cpufreq tables:
     *   cluster_0 (little): max 2000000
     *   cluster_1 (big):    max 3000000 (1750000 / 2100000 / 2650000 / 3000000)
     *   cluster_2 (prime):  max 3100000 (1850000 / 2400000 / 2850000 / 3100000)
     */
    int lvl = response_lvl;
    if (follow_lvl > lvl) lvl = follow_lvl;
    if (lvl < 0) lvl = 0;
    if (lvl > 5) lvl = 5;

    write_proc_str("/proc/touch_boost/enable", "1");
    if (!game_mode) {
        write_proc_str("/proc/touch_boost/boost_cluster_0", "1600000");
        write_proc_str("/proc/touch_boost/boost_cluster_1", "2050000");
        write_proc_str("/proc/touch_boost/boost_cluster_2", "2200000");
        write_proc_str("/proc/touch_boost/boost_duration", "120");
        write_proc_str("/proc/touch_boost/boost_ta", "65");
        return;
    }

    if (lvl >= 4) {
        write_proc_str("/proc/touch_boost/boost_cluster_0", "2000000");
        write_proc_str("/proc/touch_boost/boost_cluster_1", "3000000");
        write_proc_str("/proc/touch_boost/boost_cluster_2", "3100000");
        write_proc_str("/proc/touch_boost/boost_duration", "250");
        write_proc_str("/proc/touch_boost/boost_ta", "95");
    } else if (lvl >= 2) {
        write_proc_str("/proc/touch_boost/boost_cluster_0", "2000000");
        write_proc_str("/proc/touch_boost/boost_cluster_1", "2750000");
        write_proc_str("/proc/touch_boost/boost_cluster_2", "2850000");
        write_proc_str("/proc/touch_boost/boost_duration", "200");
        write_proc_str("/proc/touch_boost/boost_ta", "90");
    } else {
        write_proc_str("/proc/touch_boost/boost_cluster_0", "1900000");
        write_proc_str("/proc/touch_boost/boost_cluster_1", "2550000");
        write_proc_str("/proc/touch_boost/boost_cluster_2", "2650000");
        write_proc_str("/proc/touch_boost/boost_duration", "160");
        write_proc_str("/proc/touch_boost/boost_ta", "85");
    }
}

static void apply_hardware_state(void) {
    int game_on = (g_std_cur[TOUCH_GAME_MODE] != 0) ||
                  (g_std_cur[TOUCH_ACTIVE_MODE] != 0) ||
                  (g_std_cur[TOUCH_PERFORMANCE_MODE] != 0);

    int resp = g_gt_cur[TOUCH_GAMETUROTOOL_RESPONSE - 10000];
    int follow = g_gt_cur[TOUCH_GAMETUROTOOL_FOLLOW_UP - 10000];
    int up_thr = g_std_cur[TOUCH_UP_THRESHOLD];
    int tol = g_std_cur[TOUCH_TOLERANCE];
    if (up_thr > resp) resp = up_thr;
    if (tol > follow) follow = tol;

    if (game_on) {
        write_proc_raw("/proc/tp_report_rate_switch", "1", 1);
        write_proc_raw("/proc/report_rate_switch", "1", 1);
    } else {
        write_proc_raw("/proc/tp_report_rate_switch", "0", 1);
        write_proc_raw("/proc/report_rate_switch", "0", 1);
    }

    int edge = g_std_cur[TOUCH_EDGE_FILTER] |
               g_std_cur[TOUCH_EDGE_MODE] |
               g_std_cur[TOUCH_TP_EDGE_MODE] |
               g_gt_cur[TOUCH_GAMETUROTOOL_MISTOUCH - 10000];
    int dir = g_std_cur[TOUCH_MODE_DIRECTION];
    if (game_on && edge > 0) {
        const char *bval = (dir == 3) ? "3" : "1";
        write_proc_raw("/proc/border_suppression", bval, 1);
    } else {
        write_proc_raw("/proc/border_suppression", "0", 1);
    }

    apply_touch_boost(game_on, resp, follow);
}

static int32_t mode_get_def(int32_t mode) {
    switch (mode) {
        case TOUCH_GAME_MODE:              return 0;
        case TOUCH_ACTIVE_MODE:            return 0;
        case TOUCH_UP_THRESHOLD:           return 2;
        case TOUCH_TOLERANCE:              return 2;
        case TOUCH_EDGE_FILTER:            return 1;
        case TOUCH_DOUBLETAP_MODE:         return 1;
        case TOUCH_EDGE_MODE:              return 1;
        case TOUCH_TP_EDGE_MODE:           return 1;
        case TOUCH_GAMETUROTOOL_FOLLOW_UP: return 3;
        case TOUCH_GAMETUROTOOL_RESPONSE:  return 3;
        case TOUCH_GAMETUROTOOL_SHAKING:   return 2;
        case TOUCH_GAMETUROTOOL_MISTOUCH:  return 1;
        case TOUCH_GAMETUROTOOL_HOTAREA:   return 1;
        case TOUCH_GAMETURBOTOOL_VIBRATOR: return 1;
        default:                           return 0;
    }
}

static int32_t mode_get_min(int32_t mode) {
    (void)mode;
    return 0;
}

static int32_t mode_get_max(int32_t mode) {
    switch (mode) {
        case TOUCH_GAME_MODE:              return 1;
        case TOUCH_ACTIVE_MODE:            return 1;
        case TOUCH_UP_THRESHOLD:           return 4;
        case TOUCH_TOLERANCE:              return 4;
        case TOUCH_EDGE_FILTER:            return 3;
        case TOUCH_EDGE_MODE:              return 3;
        case TOUCH_TP_EDGE_MODE:           return 3;
        case TOUCH_MODE_DIRECTION:         return 3;
        case TOUCH_DOUBLETAP_MODE:         return 1;
        case TOUCH_SINGLETAP_MODE:         return 1;
        case TOUCH_PERFORMANCE_MODE:       return 1;
        case TOUCH_GAMETUROTOOL_FOLLOW_UP: return 5;
        case TOUCH_GAMETUROTOOL_RESPONSE:  return 5;
        case TOUCH_GAMETUROTOOL_SHAKING:   return 4;
        case TOUCH_GAMETUROTOOL_MISTOUCH:  return 3;
        case TOUCH_GAMETUROTOOL_HOTAREA:   return 1;
        case TOUCH_GAMETURBOTOOL_VIBRATOR: return 1;
        default:                           return 1;
    }
}

static int32_t mode_get_cur(int32_t mode) {
    if (mode >= 0 && mode < 64) return g_std_cur[mode];
    if (mode >= 10000 && mode < 10016) return g_gt_cur[mode - 10000];
    return 0;
}

static void mode_set_cur(int32_t mode, int32_t val) {
    if (mode >= 0 && mode < 64) {
        g_std_cur[mode] = val;
    } else if (mode >= 10000 && mode < 10016) {
        g_gt_cur[mode - 10000] = val;
    }
}

static void init_defaults(void) {
    for (int i = 0; i < 64; i++) g_std_cur[i] = mode_get_def(i);
    for (int i = 0; i < 16; i++) g_gt_cur[i] = mode_get_def(10000 + i);
}

static int32_t pack_mode_values(int32_t mode) {
    int show = 1;
    int sw_def = 1;
    int scales = 5;
    int def_val = 3;

    switch (mode) {
        case TOUCH_GAMETUROTOOL_FOLLOW_UP:
        case TOUCH_GAMETUROTOOL_RESPONSE:
        case TOUCH_UP_THRESHOLD:
        case TOUCH_TOLERANCE:
            show = 1; sw_def = 1; scales = 5; def_val = 3;
            break;
        case TOUCH_GAMETUROTOOL_SHAKING:
            show = 1; sw_def = 1; scales = 4; def_val = 2;
            break;
        case TOUCH_GAMETUROTOOL_MISTOUCH:
        case TOUCH_EDGE_FILTER:
            show = 1; sw_def = 1; scales = 3; def_val = 1;
            break;
        case TOUCH_GAMETUROTOOL_HOTAREA:
        case TOUCH_GAMETURBOTOOL_VIBRATOR:
            show = 1; sw_def = 1; scales = 2; def_val = 1;
            break;
        default:
            show = 1; sw_def = 0; scales = mode_get_max(mode); def_val = mode_get_def(mode);
            break;
    }
    return (int32_t)((show & 0xFF) |
                     ((sw_def & 0xFF) << 8) |
                     ((scales & 0xFF) << 16) |
                     ((def_val & 0xFF) << 24));
}

static binder_status_t write_ok_status(AParcel *out) {
    AStatus *st = p_AStatus_newOk();
    binder_status_t rc = p_AParcel_writeStatusHeader(out, st);
    p_AStatus_delete(st);
    return rc;
}

static void *touch_on_create(void *args) { return args; }
static void touch_on_destroy(void *userData) { (void)userData; }

static binder_status_t touch_on_transact(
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
        return p_AParcel_writeString(out, "", 0);
    }

    int32_t touch_id = 0, mode = 0, value = 0;
    binder_status_t rc;

    switch (code) {
        case TXN_GET_MODE_CUR_VALUE: {
            p_AParcel_readInt32(in, &touch_id);
            p_AParcel_readInt32(in, &mode);
            pthread_mutex_lock(g_lock);
            int32_t cur = mode_get_cur(mode);
            pthread_mutex_unlock(g_lock);
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeInt32(out, cur);
        }
        case TXN_GET_MODE_DEF_VALUE: {
            p_AParcel_readInt32(in, &touch_id);
            p_AParcel_readInt32(in, &mode);
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeInt32(out, mode_get_def(mode));
        }
        case TXN_GET_MODE_MAX_VALUE: {
            p_AParcel_readInt32(in, &touch_id);
            p_AParcel_readInt32(in, &mode);
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeInt32(out, mode_get_max(mode));
        }
        case TXN_GET_MODE_MIN_VALUE: {
            p_AParcel_readInt32(in, &touch_id);
            p_AParcel_readInt32(in, &mode);
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeInt32(out, mode_get_min(mode));
        }
        case TXN_GET_MODE_VALUES: {
            p_AParcel_readInt32(in, &touch_id);
            p_AParcel_readInt32(in, &mode);
            int32_t vals[4];
            vals[0] = pack_mode_values(mode);
            vals[1] = mode_get_def(mode);
            vals[2] = mode_get_min(mode);
            vals[3] = mode_get_max(mode);
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeInt32Array(out, vals, 4);
        }
        case TXN_GET_TOUCH_EVENT: {
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeString(out, "", 0);
        }
        case TXN_MODE_RESET: {
            p_AParcel_readInt32(in, &touch_id);
            p_AParcel_readInt32(in, &mode);
            pthread_mutex_lock(g_lock);
            if (mode == TOUCH_GAME_MODE) {
                g_std_cur[TOUCH_GAME_MODE] = 0;
                g_std_cur[TOUCH_ACTIVE_MODE] = 0;
                g_std_cur[TOUCH_PERFORMANCE_MODE] = 0;
                g_std_cur[TOUCH_EDGE_FILTER] = 0;
                g_std_cur[TOUCH_EDGE_MODE] = 0;
                g_std_cur[TOUCH_TP_EDGE_MODE] = 0;
            } else {
                mode_set_cur(mode, mode_get_def(mode));
                if (mode == TOUCH_DOUBLETAP_MODE) {
                    apply_dt2w_state(mode_get_def(mode));
                }
            }
            apply_hardware_state();
            pthread_mutex_unlock(g_lock);
            LOGI("resetTouchMode(touch=%d, mode=%d)", touch_id, mode);
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeInt32(out, 0);
        }
        case TXN_SET_MODE_EDGE_VALUE: {
            int32_t len = 0;
            p_AParcel_readInt32(in, &touch_id);
            p_AParcel_readInt32(in, &mode);
            p_AParcel_readInt32(in, &len);
            pthread_mutex_lock(g_lock);
            mode_set_cur(TOUCH_EDGE_FILTER, len > 0 ? 1 : 0);
            apply_hardware_state();
            pthread_mutex_unlock(g_lock);
            LOGI("setEdgeMode(touch=%d, mode=%d, len=%d)", touch_id, mode, len);
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeInt32(out, 0);
        }
        case TXN_SET_MODE_VALUE: {
            p_AParcel_readInt32(in, &touch_id);
            p_AParcel_readInt32(in, &mode);
            p_AParcel_readInt32(in, &value);
            pthread_mutex_lock(g_lock);
            mode_set_cur(mode, value);
            if (mode == TOUCH_DOUBLETAP_MODE) {
                apply_dt2w_state(value);
            } else if (mode != TOUCH_SINGLETAP_MODE) {
                apply_hardware_state();
            }
            pthread_mutex_unlock(g_lock);
            LOGI("setTouchMode(touch=%d, mode=%d, val=%d)", touch_id, mode, value);
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeInt32(out, 0);
        }
        case TXN_GET_MODE_CUR_VALUE_STRING: {
            p_AParcel_readInt32(in, &touch_id);
            p_AParcel_readInt32(in, &mode);
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeString(out, "0", 1);
        }
        case TXN_GET_MODE_WHITELIST: {
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeString(out, "", 0);
        }
        case TXN_REGISTER:
        case TXN_UNREGISTER: {
            p_AParcel_readInt32(in, &touch_id);
            rc = write_ok_status(out);
            if (rc != STATUS_OK) return rc;
            return p_AParcel_writeInt32(out, 0);
        }
        case TXN_SET_MODE_PACKAGENAME: {
            p_AParcel_readInt32(in, &touch_id);
            p_AParcel_readInt32(in, &mode);
            LOGI("setModePackageName(touch=%d, mode=%d)", touch_id, mode);
            return write_ok_status(out);
        }
        default:
            return STATUS_UNKNOWN_TRANSACTION;
    }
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
    p_AParcel_readInt32                         = dlsym(hb, "AParcel_readInt32");
    p_AParcel_writeInt32                        = dlsym(hb, "AParcel_writeInt32");
    p_AParcel_writeInt32Array                   = dlsym(hb, "AParcel_writeInt32Array");
    p_AParcel_writeString                       = dlsym(hb, "AParcel_writeString");
    p_AParcel_writeStatusHeader                 = dlsym(hb, "AParcel_writeStatusHeader");
    p_AStatus_newOk                             = dlsym(hb, "AStatus_newOk");
    p_AStatus_delete                            = dlsym(hb, "AStatus_delete");
    p_AServiceManager_addService                = dlsym(hb, "AServiceManager_addService");
    p_ABinderProcess_startThreadPool            = dlsym(hb, "ABinderProcess_startThreadPool");
    p_ABinderProcess_joinThreadPool             = dlsym(hb, "ABinderProcess_joinThreadPool");
    p_ABinderProcess_setThreadPoolMaxThreadCount = dlsym(hb, "ABinderProcess_setThreadPoolMaxThreadCount");

    if (!p_AIBinder_Class_define || !p_AIBinder_new || !p_AParcel_readInt32 ||
        !p_AParcel_writeInt32 || !p_AParcel_writeInt32Array || !p_AParcel_writeString ||
        !p_AParcel_writeStatusHeader || !p_AStatus_newOk || !p_AStatus_delete ||
        !p_AServiceManager_addService || !p_ABinderProcess_startThreadPool ||
        !p_ABinderProcess_joinThreadPool) {
        LOGE("missing required libbinder_ndk symbols");
        return -1;
    }
    return 0;
}

int main(int argc, char **argv, char **envp) {
    (void)argc;
    (void)argv;
    (void)envp;

    pthread_mutex_init(g_lock, NULL);
    init_defaults();

    if (resolve_libs() != 0) return 1;

    /* Apply responsive touch_boost baseline & arm Goodix DT2W immediately on boot */
    apply_touch_boost(0, 2, 2);
    apply_dt2w_state(g_std_cur[TOUCH_DOUBLETAP_MODE]);

    /* Spawn boot re-arm helper in case goodix_ts probes after hal class starts */
    uint64_t tid = 0;
    if (pthread_create(&tid, NULL, dt2w_boot_rearm_thread, NULL) == 0) {
        pthread_detach(tid);
    }

    if (p_ABinderProcess_setThreadPoolMaxThreadCount) {
        p_ABinderProcess_setThreadPoolMaxThreadCount(4);
    }
    p_ABinderProcess_startThreadPool();

    AIBinder_Class *cls = p_AIBinder_Class_define(
        kTouchDescriptor, touch_on_create, touch_on_destroy, touch_on_transact);
    if (!cls) {
        LOGE("AIBinder_Class_define failed");
        return 2;
    }
    AIBinder *svc = p_AIBinder_new(cls, NULL);
    if (!svc) {
        LOGE("AIBinder_new failed");
        return 3;
    }

    binder_status_t st = p_AServiceManager_addService(svc, kTouchInstance);
    if (st != STATUS_OK) {
        LOGE("AServiceManager_addService(%s) failed: %d", kTouchInstance, st);
        return 4;
    }
    LOGI("Registered %s (Goodix GT9916 DT2W + MT6895 touch_boost bridge active)", kTouchInstance);

    p_ABinderProcess_joinThreadPool();
    return 0;
}

/* Proper Android Bionic dynamic CRT entry point (matches crtbegin_dynamic.o) */
typedef struct {
    void (**preinit_array)(void);
    void (**init_array)(void);
    void (**fini_array)(void);
} structors_array_t;

extern void __libc_init(void *raw_args,
                        void (*onexit)(void),
                        int (*slingshot)(int, char **, char **),
                        const structors_array_t *structors) __attribute__((noreturn));

static void (*const kEmptyArray[2])(void) = { (void (*)(void))-1, (void (*)(void))0 };

__attribute__((used, noreturn))
void _start_main(void *raw_args) {
    structors_array_t structors = {
        (void (**)(void))kEmptyArray,
        (void (**)(void))kEmptyArray,
        (void (**)(void))kEmptyArray,
    };
    __libc_init(raw_args, NULL, main, &structors);
}

__attribute__((naked, used))
void _start(void) {
    __asm__ volatile(
        "mov x29, #0\n"
        "mov x30, #0\n"
        "mov x0, sp\n"
        "b _start_main\n"
    );
}
