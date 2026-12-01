/*
 * vendor.xiaomi.hardware.fingerprintextension-service (Infinix X6851B / MT6855 / Android 15 HIDL 2.1)
 *
 * Bridges HyperOS 3 IXiaomiFingerprint::extCmd(cmd, param) to:
 *   1. X6851B stock HIDL 2.1 vendor.mediatek.hardware.biometrics.fingerprint@2.1::ITranBiometricsFingerprint/default
 *      -> sendCommand(10, 1/0) [Goodix updateUiReadyStatus + setSensorUIReady_Tran/clearSensorUIReady_Tran]
 *      -> sendCommand(11, 1/0) [Goodix updateUiReady -> GF_EVENT_UI_READY capture]
 *   2. /proc/fingerprint_status ("1" keyguard / "2" non-keyguard / "0" stop)
 *   3. /proc/gesture_function ("fp1" on startup for screen-off/AOD keycode 195 GOTO)
 *   4. AOD->ON backlight sync nudge on extCmd(20, 1)
 *
 * Freestanding ARM64 PIE binary: links ONLY libc.so + libdl.so.
 */

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

extern int open(const char *pathname, int flags, ...);
extern long read(int fd, void *buf, size_t count);
extern long write(int fd, const void *buf, size_t count);
extern int close(int fd);
extern void free(void *ptr);
extern unsigned int sleep(unsigned int seconds);
extern int usleep(unsigned int usec);
extern void *dlopen(const char *filename, int flag);
extern void *dlsym(void *handle, const char *symbol);
extern char *dlerror(void);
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

#define TAG "X6851BFodExt"

typedef struct AIBinder AIBinder;
typedef struct AIBinder_Class AIBinder_Class;
typedef struct AParcel AParcel;
typedef struct AStatus AStatus;
typedef int32_t binder_status_t;
typedef uint32_t transaction_code_t;

#define STATUS_OK 0
#define STATUS_UNKNOWN_TRANSACTION (-2147483647 - 1 + 2)
#define FIRST_CALL_TRANSACTION 1
#define TXN_GET_INTERFACE_VERSION 0x00ffffffu
#define TXN_GET_INTERFACE_HASH    0x00fffffeu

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
static void (*p_AIBinder_decStrong)(AIBinder *binder);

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

/* HIDL client symbols from vendor.mediatek.hardware.biometrics.fingerprint@2.1.so */
static void *g_hidl_try_get_service = NULL;
static void *g_hidl_send_command = NULL;
static void *g_tran_fp_svc = NULL; /* android::sp<ITranBiometricsFingerprint>.m_ptr (ref kept alive) */

#define LOGI(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_INFO,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGW(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_WARN,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGE(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_ERROR, TAG, fmt, ##__VA_ARGS__); } while (0)

static const char *const kXiaomiFpInstance   = "vendor.xiaomi.hardware.fingerprintextension.IXiaomiFingerprint/default";
static const char *const kXiaomiFpDescriptor = "vendor.xiaomi.hardware.fingerprintextension.IXiaomiFingerprint";

static int g_is_keyguard = 1;
static int g_session_active = 0;

static uint64_t g_lock[8];
static uint64_t g_bl_lock[8];

/* libc++ SSO std::string layout on ARM64 little-endian: byte[0] = (len << 1), bytes[1..] = chars */
typedef struct __attribute__((aligned(8))) {
    uint8_t size_x2;
    char data[23];
} LibcxxShortString;

/* android::hardware::Return<int32_t> layout (verified from disassembly of _hidl_sendCommand):
 *   +0:  int32_t mException (0 = OK)
 *   +4:  int32_t mErrorCode (0 = OK)
 *   +8:  LibcxxString mDescription (24 bytes; bit 0 of byte 0 == 1 means heap ptr at +24)
 *   +32: uint8_t mCheckedStatus
 *   +36: int32_t mVal
 */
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

/* Indirect-return ARM64 AAPCS64 call: x8 = &sp_out, x0 = &name_str, w1 = getStub */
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

/* Indirect-return ARM64 AAPCS64 call: x8 = &ret, x0 = this_ptr, w1 = cmd, w2 = extras */
static void call_hidl_send_command(void *fn, void *svc, uint32_t cmd, uint32_t extras, HidlReturnInt32 *ret) {
    zero_mem(ret, sizeof(*ret));
    register void *r_x8 __asm__("x8") = ret;
    register void *r_x0 __asm__("x0") = svc;
    register uint64_t r_x1 __asm__("x1") = cmd;
    register uint64_t r_x2 __asm__("x2") = extras;
    register void *r_fn __asm__("x9") = fn;
    __asm__ volatile(
        "blr %4\n"
        : "+r"(r_x0), "+r"(r_x1), "+r"(r_x2), "+r"(r_x8), "+r"(r_fn)
        :
        : "x3","x4","x5","x6","x7","x10","x11","x12","x13","x14","x15","x16","x17","x30","memory","cc"
    );
}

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

static void sync_backlight_after_aod(void) {
    static const char *const kBlPath = "/sys/class/leds/lcd-backlight/brightness";
    pthread_mutex_lock(g_bl_lock);
    int fd = open(kBlPath, O_RDONLY);
    if (fd < 0) {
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
    char s_nudge[16], s_cur[16];
    size_t ln = format_uint(nudge, s_nudge);
    size_t lc = format_uint(cur, s_cur);
    write_proc_str(kBlPath, s_nudge, ln);
    write_proc_str(kBlPath, s_cur, lc);
    LOGI("AOD->ON backlight sync: %d -> %d -> %d", cur, nudge, cur);
    pthread_mutex_unlock(g_bl_lock);
}

static void *sync_backlight_thread(void *arg) {
    (void)arg;
    usleep(25000);
    sync_backlight_after_aod();
    return NULL;
}

static void *get_tran_fp_locked(void) {
    if (g_tran_fp_svc != NULL) {
        return g_tran_fp_svc;
    }
    if (!g_hidl_try_get_service || !g_hidl_send_command) {
        return NULL;
    }
    LibcxxShortString def_name;
    zero_mem(&def_name, sizeof(def_name));
    def_name.size_x2 = (uint8_t)(7 << 1);
    def_name.data[0] = 'd';
    def_name.data[1] = 'e';
    def_name.data[2] = 'f';
    def_name.data[3] = 'a';
    def_name.data[4] = 'u';
    def_name.data[5] = 'l';
    def_name.data[6] = 't';

    for (int attempt = 0; attempt < 5; attempt++) {
        void *svc = call_hidl_try_get_service(g_hidl_try_get_service, &def_name, 0);
        if (svc != NULL) {
            g_tran_fp_svc = svc;
            LOGI("Connected to HIDL ITranBiometricsFingerprint/default (%p)", svc);
            return g_tran_fp_svc;
        }
        usleep(200000);
    }
    LOGW("ITranBiometricsFingerprint/default not available yet");
    return NULL;
}

static int32_t send_tran_cmd_locked(uint32_t cmd, uint32_t extras) {
    void *svc = get_tran_fp_locked();
    if (!svc) {
        return -1;
    }
    HidlReturnInt32 ret;
    call_hidl_send_command(g_hidl_send_command, svc, cmd, extras, &ret);
    if (ret.mDesc[0] & 1) {
        /* Long std::string heap allocation on error description; free to avoid leak */
        void *heap_str = NULL;
        uint8_t *src = &ret.mDesc[16];
        uint8_t *dst = (uint8_t *)&heap_str;
        for (int i = 0; i < 8; i++) dst[i] = src[i];
        if (heap_str) free(heap_str);
    }
    if (ret.mException != 0 || ret.mErrorCode != 0) {
        LOGE("ITranBiometricsFingerprint::sendCommand(%u, %u) transport error ex=%d err=%d (reconnecting)",
             cmd, extras, ret.mException, ret.mErrorCode);
        g_tran_fp_svc = NULL;
        return -1;
    }
    LOGI("ITranBiometricsFingerprint::sendCommand(%u, %u) -> %d", cmd, extras, ret.mVal);
    return ret.mVal;
}

static int32_t handle_ext_cmd(int32_t cmd, int32_t param) {
    pthread_mutex_lock(g_lock);
    LOGI("extCmd(cmd=%d, param=%d)", cmd, param);

    int32_t res = 0;

    if (cmd == 7) {
        g_is_keyguard = (param != 0) ? 1 : 0;
        if (g_session_active) {
            write_proc_str("/proc/fingerprint_status", g_is_keyguard ? "1" : "2", 1);
        }
    } else if (cmd == 4) {
        /* FodFingerprintServiceStubImpl lifecycle:
         *   1 = ENROLL_START, 2 = ENROLL_STOP
         *   3 = AUTH_START,   4 = AUTH_STOP
         *   7 = MONITOR_START,8 = MONITOR_STOP
         */
        if (param == 1) {
            write_proc_str("/proc/fingerprint_status", "2", 1);
            res = send_tran_cmd_locked(10, 1);
            g_session_active = 1;
        } else if (param == 3 || param == 5 || param == 7) {
            write_proc_str("/proc/fingerprint_status", g_is_keyguard ? "1" : "2", 1);
            res = send_tran_cmd_locked(10, 1);
            g_session_active = 1;
        } else if (param == 2 || param == 4 || param == 6 || param == 8) {
            (void)send_tran_cmd_locked(11, 0);
            res = send_tran_cmd_locked(10, 0);
            write_proc_str("/proc/fingerprint_status", "0", 1);
            g_session_active = 0;
        }
    } else if (cmd == 10) {
        /* FOD finger down / HBM illumination ready (param=1) or finger up (param=0) */
        uint32_t en = (param != 0) ? 1u : 0u;
        if (en) {
            write_proc_str("/proc/fingerprint_status", g_is_keyguard ? "1" : "2", 1);
            res = send_tran_cmd_locked(10, 1);
            (void)send_tran_cmd_locked(11, 1);
        } else {
            (void)send_tran_cmd_locked(11, 0);
            res = send_tran_cmd_locked(10, 0);
            if (!g_session_active) {
                write_proc_str("/proc/fingerprint_status", "0", 1);
            }
        }
    } else if (cmd == 11) {
        res = send_tran_cmd_locked(11, (param != 0) ? 1u : 0u);
    } else if (cmd == 20 && param == 1) {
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

static void *dummy_onCreate(void *args) { return args; }
static void dummy_onDestroy(void *userData) { (void)userData; }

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
    LOAD_SYM(h_binder, p_AIBinder_decStrong, "AIBinder_decStrong");

    LOAD_SYM(h_binder, p_AParcel_readInt32, "AParcel_readInt32");
    LOAD_SYM(h_binder, p_AParcel_writeInt32, "AParcel_writeInt32");
    LOAD_SYM(h_binder, p_AParcel_writeString, "AParcel_writeString");
    LOAD_SYM(h_binder, p_AParcel_writeStatusHeader, "AParcel_writeStatusHeader");

    LOAD_SYM(h_binder, p_AStatus_newOk, "AStatus_newOk");
    LOAD_SYM(h_binder, p_AStatus_delete, "AStatus_delete");

    LOAD_SYM(h_binder, p_AServiceManager_addService, "AServiceManager_addService");
    LOAD_SYM(h_binder, p_ABinderProcess_startThreadPool, "ABinderProcess_startThreadPool");
    LOAD_SYM(h_binder, p_ABinderProcess_joinThreadPool, "ABinderProcess_joinThreadPool");
    *(void **)(&p_ABinderProcess_setThreadPoolMaxThreadCount) =
        dlsym(h_binder, "ABinderProcess_setThreadPoolMaxThreadCount");

    void *h_tran = dlopen("vendor.mediatek.hardware.biometrics.fingerprint@2.1.so", RTLD_NOW);
    if (!h_tran) {
        h_tran = dlopen("/vendor/lib64/vendor.mediatek.hardware.biometrics.fingerprint@2.1.so", RTLD_NOW);
    }
    if (!h_tran) {
        LOGE("dlopen(vendor.mediatek.hardware.biometrics.fingerprint@2.1.so) failed: %s",
             dlerror() ? dlerror() : "unknown");
        return -1;
    }

    g_hidl_try_get_service = dlsym(
        h_tran,
        "_ZN6vendor8mediatek8hardware10biometrics11fingerprint4V2_126ITranBiometricsFingerprint13tryGetServiceERKNSt3__112basic_stringIcNS6_11char_traitsIcEENS6_9allocatorIcEEEEb");
    g_hidl_send_command = dlsym(
        h_tran,
        "_ZN6vendor8mediatek8hardware10biometrics11fingerprint4V2_129BpHwTranBiometricsFingerprint11sendCommandEjj");
    if (!g_hidl_try_get_service || !g_hidl_send_command) {
        LOGE("Failed to resolve HIDL symbols tryGetService=%p sendCommand=%p",
             g_hidl_try_get_service, g_hidl_send_command);
        return -1;
    }

    return 0;
}

int main(int argc, char **argv, char **envp) {
    (void)argc; (void)argv; (void)envp;

    pthread_mutex_init(g_lock, NULL);
    pthread_mutex_init(g_bl_lock, NULL);

    if (load_runtime_libs() != 0) {
        return 1;
    }

    LOGI("Starting X6851B IXiaomiFingerprint -> HIDL ITranBiometricsFingerprint bridge");

    write_proc_str("/proc/gesture_function", "fp1", 3);

    if (p_ABinderProcess_setThreadPoolMaxThreadCount) {
        p_ABinderProcess_setThreadPoolMaxThreadCount(2);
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

    pthread_mutex_lock(g_lock);
    (void)get_tran_fp_locked();
    pthread_mutex_unlock(g_lock);

    p_ABinderProcess_startThreadPool();
    p_ABinderProcess_joinThreadPool();
    return 0;
}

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

__asm__(
    ".text\n"
    ".global _start\n"
    ".type _start, %function\n"
    "_start:\n"
    "    mov x29, #0\n"
    "    mov x30, #0\n"
    "    mov x0, sp\n"
    "    b _start_main\n"
    ".size _start, . - _start\n"
);
