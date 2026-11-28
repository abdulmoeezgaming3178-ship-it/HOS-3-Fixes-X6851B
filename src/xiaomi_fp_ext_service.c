/*
 * vendor.xiaomi.hardware.fingerprintextension-service
 * Minimal Android 16 ARM64 AIDL bridge for Infinix X6871 (Goodix GW9578).
 *
 * Bridges HyperOS 3 IXiaomiFingerprint::extCmd(cmd, param) to:
 *   1. X6871 stock AIDL V3 IFingerprint/default -> AIBinder_getExtension()
 *      -> vendor.hardware.biometrics.extension.fingerprint.IExSessionV2::sendcommand(10, 1/0)
 *   2. /proc/fingerprint_status ("1" keyguard / "2" non-keyguard / "0" stop)
 *   3. /proc/gesture_function ("fp1" on startup for screen-off/AOD keycode 0xc3)
 *
 * Links only libc.so + libdl.so (loads libbinder_ndk.so & liblog.so via dlopen),
 * matching vendor.xiaomi.hardware.micharge-service / displayfeature-service.
 */

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

/* Minimal Bionic / POSIX prototypes (no NDK headers required) */
extern int open(const char *pathname, int flags, ...);
extern long read(int fd, void *buf, size_t count);
extern long write(int fd, const void *buf, size_t count);
extern int close(int fd);
extern unsigned int sleep(unsigned int seconds);
extern int usleep(unsigned int usec);
extern void *dlopen(const char *filename, int flag);
extern void *dlsym(void *handle, const char *symbol);
extern char *dlerror(void);
extern int strcmp(const char *s1, const char *s2);
extern int pthread_mutex_lock(void *mutex);
extern int pthread_mutex_unlock(void *mutex);
extern int pthread_mutex_init(void *mutex, const void *attr);
extern int pthread_create(uint64_t *thread, const void *attr, void *(*start_routine)(void *), void *arg);
extern int pthread_detach(uint64_t thread);

#define O_RDONLY 0
#define O_WRONLY 1
#define RTLD_NOW 2

#define ANDROID_LOG_INFO  4
#define ANDROID_LOG_WARN  5
#define ANDROID_LOG_ERROR 6

#define TAG "X6871FodExt"

/* Opaque libbinder_ndk types */
typedef struct AIBinder AIBinder;
typedef struct AIBinder_Class AIBinder_Class;
typedef struct AParcel AParcel;
typedef struct AStatus AStatus;
typedef int32_t binder_status_t;
typedef uint32_t transaction_code_t;
typedef uint32_t binder_flags_t;

#define STATUS_OK 0
#define STATUS_UNKNOWN_TRANSACTION (-2147483647 - 1 + 2)
#define FIRST_CALL_TRANSACTION 1
#define TXN_GET_INTERFACE_VERSION 0x00ffffffu
#define TXN_GET_INTERFACE_HASH    0x00fffffeu

typedef void *(*AIBinder_Class_onCreate)(void *args);
typedef void (*AIBinder_Class_onDestroy)(void *userData);
typedef binder_status_t (*AIBinder_Class_onTransact)(
    AIBinder *binder, transaction_code_t code, const AParcel *in, AParcel *out);

/* Function pointers resolved from liblog.so & libbinder_ndk.so */
static int (*p_log_print)(int prio, const char *tag, const char *fmt, ...);

static AIBinder_Class *(*p_AIBinder_Class_define)(
    const char *interfaceDescriptor,
    AIBinder_Class_onCreate onCreate,
    AIBinder_Class_onDestroy onDestroy,
    AIBinder_Class_onTransact onTransact);
static AIBinder *(*p_AIBinder_new)(const AIBinder_Class *clazz, void *args);
static bool (*p_AIBinder_associateClass)(AIBinder *binder, const AIBinder_Class *clazz);
static void (*p_AIBinder_decStrong)(AIBinder *binder);
static bool (*p_AIBinder_isAlive)(const AIBinder *binder);
static binder_status_t (*p_AIBinder_getExtension)(AIBinder *binder, AIBinder **outExt);
static binder_status_t (*p_AIBinder_prepareTransaction)(AIBinder *binder, AParcel **in);
static binder_status_t (*p_AIBinder_transact)(
    AIBinder *binder, transaction_code_t code, AParcel **in, AParcel **out, binder_flags_t flags);

static binder_status_t (*p_AParcel_readInt32)(const AParcel *parcel, int32_t *value);
static binder_status_t (*p_AParcel_writeInt32)(AParcel *parcel, int32_t value);
static binder_status_t (*p_AParcel_writeString)(AParcel *parcel, const char *string, int32_t length);
static binder_status_t (*p_AParcel_writeStatusHeader)(AParcel *parcel, const AStatus *status);
static binder_status_t (*p_AParcel_readStatusHeader)(const AParcel *parcel, AStatus **status);
static void (*p_AParcel_delete)(AParcel *parcel);

static AStatus *(*p_AStatus_newOk)(void);
static bool (*p_AStatus_isOk)(const AStatus *status);
static void (*p_AStatus_delete)(AStatus *status);

static binder_status_t (*p_AServiceManager_addService)(AIBinder *service, const char *instance);
static AIBinder *(*p_AServiceManager_checkService)(const char *instance);
static AIBinder *(*p_AServiceManager_waitForService)(const char *instance);
static void (*p_ABinderProcess_startThreadPool)(void);
static void (*p_ABinderProcess_joinThreadPool)(void);
static bool (*p_ABinderProcess_setThreadPoolMaxThreadCount)(uint32_t numThreads);

#define LOGI(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_INFO,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGW(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_WARN,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGE(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_ERROR, TAG, fmt, ##__VA_ARGS__); } while (0)

static const char *const kXiaomiFpInstance   = "vendor.xiaomi.hardware.fingerprintextension.IXiaomiFingerprint/default";
static const char *const kXiaomiFpDescriptor = "vendor.xiaomi.hardware.fingerprintextension.IXiaomiFingerprint";
static const char *const kAidlFpInstance     = "android.hardware.biometrics.fingerprint.IFingerprint/default";
static const char *const kExSessionV2Desc    = "vendor.hardware.biometrics.extension.fingerprint.IExSessionV2";

static AIBinder_Class *g_ex_session_class = NULL;
static AIBinder *g_ex_session_binder = NULL;
static int g_is_keyguard = 1;
static int g_ui_ready_sent = 0;

/* 64-byte opaque buffers large enough for Bionic pthread_mutex_t (40 bytes on arm64) */
static uint64_t g_lock[8];
static uint64_t g_bl_lock[8];

static int write_proc_str(const char *path, const char *val, size_t len) {
    int fd = open(path, O_WRONLY);
    if (fd < 0) {
        LOGW("open(%s) failed", path);
        return -1;
    }
    long n = write(fd, val, len);
    close(fd);
    if (n < 0) {
        LOGW("write(%s, %s) failed", path, val);
        return -1;
    }
    return 0;
}

static size_t format_uint(int val, char *out) {
    char tmp[16];
    size_t n = 0;
    if (val <= 0) {
        out[0] = '0';
        out[1] = '\0';
        return 1;
    }
    while (val > 0 && n < sizeof(tmp)) {
        tmp[n++] = (char)('0' + (val % 10));
        val /= 10;
    }
    for (size_t i = 0; i < n; i++) {
        out[i] = tmp[n - 1 - i];
    }
    out[n] = '\0';
    return n;
}

/*
 * Re-apply /sys/class/leds/lcd-backlight/brightness after AOD->ON exit.
 *
 * When waking from AOD at brightness <= 484, Android DisplayPowerController
 * lowers brightness before panel_doze_disable(), so mediatek_drm routes it to
 * panel_set_aod_light_mode() instead of lcm_setbacklight_cmdq(). That leaves
 * rm69220's input_brightness == 0, causing panel_hbm_set_cmdq(en=1) on FOD
 * touch to compute map_index=0 -> brightness_mapped_to_alpha[0]=(0,0) ->
 * DSI 83 01 00 00 (black non-FOD display). Nudging cur -> cur-1 -> cur
 * bypasses leds_mtk duplicate suppression and forces lcm_setbacklight_cmdq()
 * to run while g_aod_enable == 0.
 */
static void sync_backlight_after_aod(void) {
    static const char *const kBlPath = "/sys/class/leds/lcd-backlight/brightness";
    pthread_mutex_lock(g_bl_lock);
    int fd = open(kBlPath, O_RDONLY);
    if (fd < 0) {
        LOGW("sync_backlight_after_aod: open(RO) failed");
        pthread_mutex_unlock(g_bl_lock);
        return;
    }
    char buf[32];
    long n = read(fd, buf, sizeof(buf) - 1);
    close(fd);
    if (n <= 0) {
        pthread_mutex_unlock(g_bl_lock);
        return;
    }
    buf[n] = '\0';

    int cur = 0;
    for (long i = 0; i < n; i++) {
        if (buf[i] >= '0' && buf[i] <= '9') {
            cur = cur * 10 + (buf[i] - '0');
        } else if (cur > 0) {
            break;
        }
    }
    if (cur <= 0) {
        pthread_mutex_unlock(g_bl_lock);
        return;
    }

    int nudge = (cur > 1) ? (cur - 1) : (cur + 1);
    char s_nudge[16];
    char s_cur[16];
    size_t len_nudge = format_uint(nudge, s_nudge);
    size_t len_cur = format_uint(cur, s_cur);

    write_proc_str(kBlPath, s_nudge, len_nudge);
    write_proc_str(kBlPath, s_cur, len_cur);
    LOGI("AOD->ON backlight sync: %d -> %d -> %d", cur, nudge, cur);
    pthread_mutex_unlock(g_bl_lock);
}

static void *sync_backlight_thread(void *arg) {
    (void)arg;
    /* Wait 25 ms so hwcomposer finishes panel_doze_disable() (g_aod_enable = 0)
     * before nudging /sys/class/leds/lcd-backlight/brightness. */
    usleep(25000);
    sync_backlight_after_aod();
    return NULL;
}

static void *dummy_onCreate(void *args) { return args; }
static void dummy_onDestroy(void *userData) { (void)userData; }
static binder_status_t dummy_onTransact(
    AIBinder *b, transaction_code_t c, const AParcel *in, AParcel *out) {
    (void)b; (void)c; (void)in; (void)out;
    return STATUS_UNKNOWN_TRANSACTION;
}

static AIBinder *get_ex_session_locked(void) {
    if (g_ex_session_binder != NULL) {
        if (p_AIBinder_isAlive(g_ex_session_binder)) {
            return g_ex_session_binder;
        }
        p_AIBinder_decStrong(g_ex_session_binder);
        g_ex_session_binder = NULL;
    }

    AIBinder *fp_binder = p_AServiceManager_checkService(kAidlFpInstance);
    if (!fp_binder) {
        LOGW("IFingerprint/default not yet available, waiting...");
        fp_binder = p_AServiceManager_waitForService(kAidlFpInstance);
    }
    if (!fp_binder) {
        LOGE("Failed to get %s", kAidlFpInstance);
        return NULL;
    }

    AIBinder *ext = NULL;
    binder_status_t st = p_AIBinder_getExtension(fp_binder, &ext);
    p_AIBinder_decStrong(fp_binder);
    if (st != STATUS_OK || ext == NULL) {
        LOGE("AIBinder_getExtension failed: status=%d ext=%p", st, (void *)ext);
        return NULL;
    }

    if (!p_AIBinder_associateClass(ext, g_ex_session_class)) {
        LOGE("AIBinder_associateClass(IExSessionV2) failed");
        p_AIBinder_decStrong(ext);
        return NULL;
    }

    g_ex_session_binder = ext;
    LOGI("Connected to IExSessionV2 extension on %s", kAidlFpInstance);
    return g_ex_session_binder;
}

static int32_t send_ex_command_locked(int32_t cmd, int32_t param) {
    AIBinder *ext = get_ex_session_locked();
    if (!ext) {
        return -1;
    }

    AParcel *in = NULL;
    AParcel *out = NULL;
    binder_status_t st = p_AIBinder_prepareTransaction(ext, &in);
    if (st != STATUS_OK || !in) {
        LOGE("prepareTransaction(IExSessionV2) failed: %d", st);
        return -1;
    }

    st = p_AParcel_writeInt32(in, cmd);
    if (st == STATUS_OK) {
        st = p_AParcel_writeInt32(in, param);
    }
    if (st != STATUS_OK) {
        p_AParcel_delete(in);
        LOGE("AParcel_writeInt32 failed: %d", st);
        return -1;
    }

    /* IExSessionV2::sendcommand is transaction 1 (FIRST_CALL_TRANSACTION) */
    st = p_AIBinder_transact(ext, FIRST_CALL_TRANSACTION, &in, &out, 0);
    if (st != STATUS_OK) {
        LOGE("IExSessionV2::sendcommand(%d, %d) transact failed: %d", cmd, param, st);
        if (out) p_AParcel_delete(out);
        /* Drop cached binder so next call reconnects */
        p_AIBinder_decStrong(g_ex_session_binder);
        g_ex_session_binder = NULL;
        return -1;
    }

    int32_t ret = 0;
    if (out) {
        AStatus *rstatus = NULL;
        if (p_AParcel_readStatusHeader(out, &rstatus) == STATUS_OK && rstatus) {
            if (p_AStatus_isOk(rstatus)) {
                (void)p_AParcel_readInt32(out, &ret);
            } else {
                LOGW("IExSessionV2::sendcommand(%d, %d) returned non-OK AStatus", cmd, param);
                ret = -1;
            }
            p_AStatus_delete(rstatus);
        }
        p_AParcel_delete(out);
    }

    LOGI("IExSessionV2::sendcommand(%d, %d) -> %d", cmd, param, ret);
    return ret;
}

static int32_t handle_ext_cmd(int32_t cmd, int32_t param) {
    pthread_mutex_lock(g_lock);
    LOGI("extCmd(cmd=%d, param=%d)", cmd, param);

    int32_t res = 0;

    if (cmd == 7) {
        /* FodFingerprintServiceStubImpl: keyguard client indicator (1=keyguard, 0=other) */
        g_is_keyguard = (param != 0) ? 1 : 0;
        if (g_ui_ready_sent) {
            write_proc_str("/proc/fingerprint_status", g_is_keyguard ? "1" : "2", 1);
        }
    } else if (cmd == 4) {
        /* FodFingerprintServiceStubImpl SF lifecycle:
         *   1 = SF_ENROLL_START, 2 = SF_ENROLL_STOP
         *   3 = SF_AUTH_START,   4 = SF_AUTH_STOP
         *   7 = MONITOR_START,   8 = MONITOR_STOP
         */
        if (param == 1) {
            write_proc_str("/proc/fingerprint_status", "2", 1);
            res = send_ex_command_locked(10, 1);
            g_ui_ready_sent = 1;
        } else if (param == 3 || param == 5 || param == 7) {
            write_proc_str("/proc/fingerprint_status", g_is_keyguard ? "1" : "2", 1);
            res = send_ex_command_locked(10, 1);
            g_ui_ready_sent = 1;
        } else if (param == 2 || param == 4 || param == 6 || param == 8) {
            res = send_ex_command_locked(10, 0);
            write_proc_str("/proc/fingerprint_status", "0", 1);
            g_ui_ready_sent = 0;
        }
    } else if (cmd == 10) {
        /* Direct UI-ready / illumination command */
        int32_t en = (param != 0) ? 1 : 0;
        if (en) {
            write_proc_str("/proc/fingerprint_status", g_is_keyguard ? "1" : "2", 1);
        }
        res = send_ex_command_locked(10, en);
        if (!en && !g_ui_ready_sent) {
            write_proc_str("/proc/fingerprint_status", "0", 1);
        }
    } else if (cmd == 11) {
        /* Direct capture-ready fallback command */
        res = send_ex_command_locked(11, (param != 0) ? 1 : 0);
    } else if (cmd == 20 && param == 1) {
        /* AOD->ON exit signal from MiuiGxzwManager.stopDozing() */
        uint64_t tid = 0;
        if (pthread_create(&tid, NULL, sync_backlight_thread, NULL) == 0) {
            pthread_detach(tid);
        } else {
            usleep(25000);
            sync_backlight_after_aod();
        }
    }

    pthread_mutex_unlock(g_lock);
    return res;
}

static binder_status_t xiaomi_fp_onTransact(
    AIBinder *binder, transaction_code_t code, const AParcel *in, AParcel *out) {
    (void)binder;

    if (code == FIRST_CALL_TRANSACTION) {
        int32_t cmd = 0;
        int32_t param = 0;
        binder_status_t st = p_AParcel_readInt32(in, &cmd);
        if (st != STATUS_OK) return st;
        st = p_AParcel_readInt32(in, &param);
        if (st != STATUS_OK) return st;

        int32_t result = handle_ext_cmd(cmd, param);

        AStatus *ok = p_AStatus_newOk();
        st = p_AParcel_writeStatusHeader(out, ok);
        p_AStatus_delete(ok);
        if (st != STATUS_OK) return st;
        return p_AParcel_writeInt32(out, result);
    }

    if (code == TXN_GET_INTERFACE_VERSION) {
        AStatus *ok = p_AStatus_newOk();
        binder_status_t st = p_AParcel_writeStatusHeader(out, ok);
        p_AStatus_delete(ok);
        if (st != STATUS_OK) return st;
        return p_AParcel_writeInt32(out, 1);
    }

    if (code == TXN_GET_INTERFACE_HASH) {
        AStatus *ok = p_AStatus_newOk();
        binder_status_t st = p_AParcel_writeStatusHeader(out, ok);
        p_AStatus_delete(ok);
        if (st != STATUS_OK) return st;
        return p_AParcel_writeString(out, "", 0);
    }

    return STATUS_UNKNOWN_TRANSACTION;
}

#define LOAD_SYM(handle, var, name) do { \
    *(void **)(&(var)) = dlsym((handle), (name)); \
    if (!(var)) { \
        LOGE("dlsym(%s) failed", (name)); \
        return -1; \
    } \
} while (0)

static int load_runtime_libs(void) {
    void *h_log = dlopen("liblog.so", RTLD_NOW);
    if (h_log) {
        *(void **)(&p_log_print) = dlsym(h_log, "__android_log_print");
    }

    void *h_binder = dlopen("libbinder_ndk.so", RTLD_NOW);
    if (!h_binder) {
        LOGE("dlopen(libbinder_ndk.so) failed: %s", dlerror() ? dlerror() : "unknown");
        return -1;
    }

    LOAD_SYM(h_binder, p_AIBinder_Class_define, "AIBinder_Class_define");
    LOAD_SYM(h_binder, p_AIBinder_new, "AIBinder_new");
    LOAD_SYM(h_binder, p_AIBinder_associateClass, "AIBinder_associateClass");
    LOAD_SYM(h_binder, p_AIBinder_decStrong, "AIBinder_decStrong");
    LOAD_SYM(h_binder, p_AIBinder_isAlive, "AIBinder_isAlive");
    LOAD_SYM(h_binder, p_AIBinder_getExtension, "AIBinder_getExtension");
    LOAD_SYM(h_binder, p_AIBinder_prepareTransaction, "AIBinder_prepareTransaction");
    LOAD_SYM(h_binder, p_AIBinder_transact, "AIBinder_transact");

    LOAD_SYM(h_binder, p_AParcel_readInt32, "AParcel_readInt32");
    LOAD_SYM(h_binder, p_AParcel_writeInt32, "AParcel_writeInt32");
    LOAD_SYM(h_binder, p_AParcel_writeString, "AParcel_writeString");
    LOAD_SYM(h_binder, p_AParcel_writeStatusHeader, "AParcel_writeStatusHeader");
    LOAD_SYM(h_binder, p_AParcel_readStatusHeader, "AParcel_readStatusHeader");
    LOAD_SYM(h_binder, p_AParcel_delete, "AParcel_delete");

    LOAD_SYM(h_binder, p_AStatus_newOk, "AStatus_newOk");
    LOAD_SYM(h_binder, p_AStatus_isOk, "AStatus_isOk");
    LOAD_SYM(h_binder, p_AStatus_delete, "AStatus_delete");

    LOAD_SYM(h_binder, p_AServiceManager_addService, "AServiceManager_addService");
    LOAD_SYM(h_binder, p_AServiceManager_checkService, "AServiceManager_checkService");
    LOAD_SYM(h_binder, p_AServiceManager_waitForService, "AServiceManager_waitForService");
    LOAD_SYM(h_binder, p_ABinderProcess_startThreadPool, "ABinderProcess_startThreadPool");
    LOAD_SYM(h_binder, p_ABinderProcess_joinThreadPool, "ABinderProcess_joinThreadPool");
    *(void **)(&p_ABinderProcess_setThreadPoolMaxThreadCount) =
        dlsym(h_binder, "ABinderProcess_setThreadPoolMaxThreadCount");

    return 0;
}

int main(int argc, char **argv, char **envp) {
    (void)argc;
    (void)argv;
    (void)envp;

    pthread_mutex_init(g_lock, NULL);
    pthread_mutex_init(g_bl_lock, NULL);

    if (load_runtime_libs() != 0) {
        return 1;
    }

    LOGI("Starting X6871 IXiaomiFingerprint AIDL bridge");

    /* Enable touch-panel FOD gesture reporting (sets fp : 1 in /proc/gesture_state) */
    write_proc_str("/proc/gesture_function", "fp1", 3);

    if (p_ABinderProcess_setThreadPoolMaxThreadCount) {
        p_ABinderProcess_setThreadPoolMaxThreadCount(2);
    }

    g_ex_session_class = p_AIBinder_Class_define(
        kExSessionV2Desc, dummy_onCreate, dummy_onDestroy, dummy_onTransact);
    if (!g_ex_session_class) {
        LOGE("Failed to define IExSessionV2 binder class");
        return 2;
    }

    AIBinder_Class *xiaomi_class = p_AIBinder_Class_define(
        kXiaomiFpDescriptor, dummy_onCreate, dummy_onDestroy, xiaomi_fp_onTransact);
    if (!xiaomi_class) {
        LOGE("Failed to define IXiaomiFingerprint binder class");
        return 3;
    }

    AIBinder *service = p_AIBinder_new(xiaomi_class, NULL);
    if (!service) {
        LOGE("Failed to allocate IXiaomiFingerprint AIBinder");
        return 4;
    }

    binder_status_t st = p_AServiceManager_addService(service, kXiaomiFpInstance);
    if (st != STATUS_OK) {
        LOGE("AServiceManager_addService(%s) failed: %d", kXiaomiFpInstance, st);
        p_AIBinder_decStrong(service);
        return 5;
    }

    LOGI("Registered %s successfully", kXiaomiFpInstance);

    /* Warm up connection to IExSessionV2 if fingerprint HAL is already up */
    pthread_mutex_lock(g_lock);
    (void)get_ex_session_locked();
    pthread_mutex_unlock(g_lock);

    p_ABinderProcess_startThreadPool();
    p_ABinderProcess_joinThreadPool();
    return 0;
}

/* Minimal Android Bionic dynamic CRT entry point (matches crtbegin_dynamic.o) */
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
