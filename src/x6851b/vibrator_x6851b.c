/*
 * android.hardware.vibrator-service.mediatek (X6851B AW8692x X-Axis LRA Edition)
 * Native ARM64 PIE AIDL V2 IVibrator + IVibratorManager + Xiaomi IVibratorExt HAL
 * for Infinix Note 40 Pro+ 5G (Infinix-X6851B, MT6855, Awinic AW8692x @ i2c-11/0x5a).
 *
 * Replaces Transsion's stock MTK vibrator HAL which reported capabilitiesFlags=0,
 * supportedPrimitives=[], returned EX_UNSUPPORTED_OPERATION on setAmplitude(), and
 * mapped CLICK/TICK/HEAVY_CLICK to 65-95ms flat ERM-style buzzes.
 *
 * Features:
 *   - Full AIDL V2 IVibrator/default & IVibratorManager/default (VINTF stability)
 *   - Attached Xiaomi vendor.hardware.vibratorfeature.IVibratorExt V1 binder extension
 *   - Exposes CAP_ON_CALLBACK | CAP_PERFORM_CALLBACK | CAP_AMPLITUDE_CONTROL |
 *             CAP_COMPOSE_EFFECTS | CAP_GET_RESONANT_FREQUENCY | CAP_GET_Q_FACTOR
 *   - Drives AW8692x preloaded 24kHz haptic_ram.bin waveforms (index 1..11, 5.9..38ms)
 *     at calibrated f0 (~172.9 Hz) in one-shot RAM mode (activate_mode=1) for crisp,
 *     zero-tail flagship X-axis LRA snaps, with real hardware gain scaling (0x16..0x80).
 *   - Smart hybrid on(ms): pulses <= 25ms map to resonant RAM snaps; > 25ms (ringtones,
 *     calls, alarms) use AW_RAM_LOOP_MODE (activate_mode=5) for full timed duration.
 *   - Cancelable async worker thread for compose() / on() / perform() + onComplete() callback.
 *
 * Links strictly against libc.so + libdl.so.
 */

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

extern void *dlopen(const char *filename, int flag);
extern void *dlsym(void *handle, const char *symbol);
extern char *dlerror(void);
extern int open(const char *pathname, int flags, ...);
extern int64_t read(int fd, void *buf, size_t count);
extern int64_t write(int fd, const void *buf, size_t count);
extern int close(int fd);
extern int usleep(uint32_t usec);
extern int pthread_create(void *thread, const void *attr, void *(*start_routine)(void *), void *arg);
extern int pthread_detach(uint64_t thread);
extern int pthread_mutex_init(void *mutex, const void *attr);
extern int pthread_mutex_lock(void *mutex);
extern int pthread_mutex_unlock(void *mutex);
extern void *malloc(size_t size);
extern void free(void *ptr);
extern void _exit(int status);

#define RTLD_NOW 2
#define O_RDONLY 0
#define O_WRONLY 1

#define ANDROID_LOG_INFO  4
#define ANDROID_LOG_WARN  5
#define ANDROID_LOG_ERROR 6
#define TAG "X6851BVibrator"

typedef struct AIBinder AIBinder;
typedef struct AIBinder_Class AIBinder_Class;
typedef struct AParcel AParcel;
typedef struct AStatus AStatus;
typedef int32_t binder_status_t;
typedef uint32_t transaction_code_t;

#define STATUS_OK 0
#define FLAG_ONEWAY 0x01u
#define EX_UNSUPPORTED_OPERATION (-7)
#define EX_ILLEGAL_ARGUMENT (-3)

#define TXN_GET_INTERFACE_VERSION 0x00ffffffu
#define TXN_GET_INTERFACE_HASH    0x00fffffeu

/* android.hardware.vibrator.IVibrator V2 TX codes */
#define VIB_TXN_GET_CAPABILITIES          1
#define VIB_TXN_OFF                       2
#define VIB_TXN_ON                        3
#define VIB_TXN_PERFORM                   4
#define VIB_TXN_GET_SUPPORTED_EFFECTS     5
#define VIB_TXN_SET_AMPLITUDE             6
#define VIB_TXN_SET_EXTERNAL_CONTROL      7
#define VIB_TXN_GET_COMP_DELAY_MAX        8
#define VIB_TXN_GET_COMP_SIZE_MAX         9
#define VIB_TXN_GET_SUPPORTED_PRIMITIVES  10
#define VIB_TXN_GET_PRIMITIVE_DURATION    11
#define VIB_TXN_COMPOSE                   12
#define VIB_TXN_GET_ALWAYS_ON_EFFECTS     13
#define VIB_TXN_ALWAYS_ON_ENABLE          14
#define VIB_TXN_ALWAYS_ON_DISABLE         15
#define VIB_TXN_GET_RESONANT_FREQUENCY    16
#define VIB_TXN_GET_Q_FACTOR              17
#define VIB_TXN_GET_FREQ_RESOLUTION       18
#define VIB_TXN_GET_FREQ_MINIMUM          19
#define VIB_TXN_GET_BW_AMPLITUDE_MAP      20
#define VIB_TXN_GET_PWLE_PRIM_DUR_MAX     21
#define VIB_TXN_GET_PWLE_COMP_SIZE_MAX    22
#define VIB_TXN_GET_SUPPORTED_BRAKING     23
#define VIB_TXN_COMPOSE_PWLE              24

/* android.hardware.vibrator.IVibratorManager V2 TX codes */
#define VMGR_TXN_GET_CAPABILITIES  1
#define VMGR_TXN_GET_VIBRATOR_IDS  2
#define VMGR_TXN_GET_VIBRATOR      3
#define VMGR_TXN_PREPARE_SYNCED    4
#define VMGR_TXN_TRIGGER_SYNCED    5
#define VMGR_TXN_CANCEL_SYNCED     6

/* vendor.hardware.vibratorfeature.IVibratorExt V1 TX codes */
#define VEXT_TXN_PLAY                      1
#define VEXT_TXN_PAUSE                     2
#define VEXT_TXN_STOP                      3
#define VEXT_TXN_SEEK_TO                   4
#define VEXT_TXN_SET_AMPLITUDE_EXT         5
#define VEXT_TXN_CONFIG_STRENGTH_FOR_EFF   6
#define VEXT_TXN_SET_USAGE_EXT             7

/* IVibrator capabilities bitmask (AOSP AIDL V2) */
#define CAP_ON_CALLBACK            (1 << 0)
#define CAP_PERFORM_CALLBACK       (1 << 1)
#define CAP_AMPLITUDE_CONTROL      (1 << 2)
#define CAP_COMPOSE_EFFECTS        (1 << 5)
#define CAP_GET_RESONANT_FREQUENCY (1 << 7)
#define CAP_GET_Q_FACTOR           (1 << 8)

/* Effect IDs */
#define EFF_CLICK        0
#define EFF_DOUBLE_CLICK 1
#define EFF_TICK         2
#define EFF_THUD         3
#define EFF_POP          4
#define EFF_HEAVY_CLICK  5
#define EFF_TEXTURE_TICK 21

/* CompositePrimitive IDs */
#define PRIM_NOOP        0
#define PRIM_CLICK       1
#define PRIM_THUD        2
#define PRIM_SPIN        3
#define PRIM_QUICK_RISE  4
#define PRIM_SLOW_RISE   5
#define PRIM_QUICK_FALL  6
#define PRIM_LIGHT_TICK  7
#define PRIM_LOW_TICK    8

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
static void (*p_AIBinder_markVintfStability)(AIBinder *binder);
static binder_status_t (*p_AIBinder_setExtension)(AIBinder *binder, AIBinder *ext);
static void (*p_AIBinder_incStrong)(AIBinder *binder);
static void (*p_AIBinder_decStrong)(AIBinder *binder);
static binder_status_t (*p_AIBinder_prepareTransaction)(AIBinder *binder, AParcel **in);
static binder_status_t (*p_AIBinder_transact)(
    AIBinder *binder, transaction_code_t code, AParcel **in, AParcel **out, uint32_t flags);
static void (*p_AParcel_delete)(AParcel *parcel);
static int32_t (*p_AParcel_getDataPosition)(const AParcel *parcel);
static binder_status_t (*p_AParcel_setDataPosition)(const AParcel *parcel, int32_t position);
static binder_status_t (*p_AParcel_readInt32)(const AParcel *parcel, int32_t *value);
static binder_status_t (*p_AParcel_readInt64)(const AParcel *parcel, int64_t *value);
static binder_status_t (*p_AParcel_readByte)(const AParcel *parcel, int8_t *value);
static binder_status_t (*p_AParcel_readFloat)(const AParcel *parcel, float *value);
static binder_status_t (*p_AParcel_readBool)(const AParcel *parcel, bool *value);
static binder_status_t (*p_AParcel_readStrongBinder)(const AParcel *parcel, AIBinder **binder);
static binder_status_t (*p_AParcel_writeInt32)(AParcel *parcel, int32_t value);
static binder_status_t (*p_AParcel_writeFloat)(AParcel *parcel, float value);
static binder_status_t (*p_AParcel_writeString)(AParcel *parcel, const char *string, int32_t length);
static binder_status_t (*p_AParcel_writeInt32Array)(AParcel *parcel, const int32_t *data, int32_t len);
static binder_status_t (*p_AParcel_writeFloatArray)(AParcel *parcel, const float *data, int32_t len);
static binder_status_t (*p_AParcel_writeStrongBinder)(AParcel *parcel, AIBinder *binder);
static binder_status_t (*p_AParcel_writeStatusHeader)(AParcel *parcel, const AStatus *status);
static AStatus *(*p_AStatus_newOk)(void);
static AStatus *(*p_AStatus_fromExceptionCode)(int32_t exception);
static void (*p_AStatus_delete)(AStatus *status);
static binder_status_t (*p_AServiceManager_addService)(AIBinder *service, const char *instance);
static void (*p_ABinderProcess_startThreadPool)(void);
static void (*p_ABinderProcess_joinThreadPool)(void);
static bool (*p_ABinderProcess_setThreadPoolMaxThreadCount)(uint32_t numThreads);

#define LOGI(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_INFO,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGW(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_WARN,  TAG, fmt, ##__VA_ARGS__); } while (0)
#define LOGE(fmt, ...) do { if (p_log_print) p_log_print(ANDROID_LOG_ERROR, TAG, fmt, ##__VA_ARGS__); } while (0)

static const char *const kVibInstance   = "android.hardware.vibrator.IVibrator/default";
static const char *const kVibFeatInst   = "android.hardware.vibrator.IVibrator/vibratorfeature";
static const char *const kVibDescriptor = "android.hardware.vibrator.IVibrator";
static const char *const kVibHash       = "ea8742d6993e1a82917da38b9938e537aa7fcb54";

static const char *const kMgrInstance   = "android.hardware.vibrator.IVibratorManager/default";
static const char *const kMgrDescriptor = "android.hardware.vibrator.IVibratorManager";

static const char *const kExtDescriptor = "vendor.hardware.vibratorfeature.IVibratorExt";
static const char *const kExtHash       = "c89ccddc3b6396de786662badc42594f02ee4957";

/* AW8692x sysfs paths */
#define SYS_BASE "/sys/class/leds/vibrator_single/"
#define SYS_ACTIVATE      SYS_BASE "activate"
#define SYS_ACTIVATE_MODE SYS_BASE "activate_mode"
#define SYS_GAIN          SYS_BASE "gain"
#define SYS_INDEX         SYS_BASE "index"
#define SYS_DURATION      SYS_BASE "duration"
#define SYS_SEQ           SYS_BASE "seq"
#define SYS_LOOP          SYS_BASE "loop"
#define SYS_F0            SYS_BASE "f0"

static uint64_t g_hw_lock[8];
static volatile uint32_t g_gen = 0;
static float g_amplitude = 0.92f;   /* current setAmplitude() 0..1 */
static float g_ext_scale = 1.0f;    /* IVibratorExt intensity scale */
static float g_f0_hz = 172.0f;
static AIBinder *g_vib_binder = NULL;

/* Minimal string / integer helpers (freestanding) */
static size_t c_strlen(const char *s) {
    size_t n = 0;
    while (s[n]) n++;
    return n;
}

static int fmt_uint(char *buf, uint32_t v) {
    char tmp[16];
    int n = 0;
    if (v == 0) { buf[0] = '0'; buf[1] = '\n'; buf[2] = 0; return 2; }
    while (v > 0) { tmp[n++] = (char)('0' + (v % 10)); v /= 10; }
    for (int i = 0; i < n; i++) buf[i] = tmp[n - 1 - i];
    buf[n] = '\n';
    buf[n + 1] = 0;
    return n + 1;
}

static int fmt_hex8(char *buf, uint8_t v) {
    static const char hex[] = "0123456789abcdef";
    buf[0] = '0'; buf[1] = 'x';
    buf[2] = hex[(v >> 4) & 0xf];
    buf[3] = hex[v & 0xf];
    buf[4] = '\n'; buf[5] = 0;
    return 5;
}

static int write_sysfs_str(const char *path, const char *s, size_t len) {
    int fd = open(path, O_WRONLY);
    if (fd < 0) return -1;
    int64_t r = write(fd, s, len);
    close(fd);
    return (r > 0) ? 0 : -1;
}

static void write_sysfs_uint(const char *path, uint32_t v) {
    char buf[20];
    int n = fmt_uint(buf, v);
    write_sysfs_str(path, buf, (size_t)n);
}

static void write_sysfs_gain(uint8_t gain) {
    if (gain < 0x16) gain = 0x16;
    if (gain > 0x80) gain = 0x80;
    char buf[8];
    int n = fmt_hex8(buf, gain);
    write_sysfs_str(SYS_GAIN, buf, (size_t)n);
}

static uint8_t scale_to_gain(float amp) {
    if (amp < 0.05f) amp = 0.05f;
    if (amp > 1.0f)  amp = 1.0f;
    /* Map 0.0..1.0 onto crisp AW8692x LRA range 0x38..0x80 (avoids weak mushy taps) */
    float g = 56.0f + amp * 72.0f;
    if (g < 56.0f) g = 56.0f;
    if (g > 128.0f) g = 128.0f;
    return (uint8_t)g;
}

static void aw_stop_locked(void) {
    write_sysfs_uint(SYS_ACTIVATE, 0);
}

static void aw_play_ram_locked(uint32_t wave_idx, uint8_t gain) {
    if (wave_idx < 1 || wave_idx > 11) wave_idx = 3;
    /* AW8692x haptic_hv seq & loop are 0-indexed: "0 <idx>" sets seq1, "0 0" clears
     * seq1 loop from 0x0f (infinite) to 0x00 (single one-shot snap with HW auto-brake). */
    char seq0[16];
    seq0[0] = '0';
    seq0[1] = ' ';
    int n = fmt_uint(seq0 + 2, wave_idx);
    write_sysfs_uint(SYS_ACTIVATE, 0);
    write_sysfs_uint(SYS_ACTIVATE_MODE, 1); /* AW_RAM_MODE one-shot */
    write_sysfs_str(SYS_SEQ, seq0, (size_t)(n + 2));
    write_sysfs_str(SYS_SEQ, "1 0\n", 4);
    write_sysfs_str(SYS_LOOP, "0 0\n", 4);
    write_sysfs_str(SYS_LOOP, "1 0\n", 4);
    write_sysfs_gain(gain);
    write_sysfs_uint(SYS_ACTIVATE, 1);
}

static void aw_play_timed_locked(uint32_t duration_ms, uint8_t gain) {
    if (duration_ms < 1) return;
    write_sysfs_uint(SYS_ACTIVATE, 0);
    write_sysfs_uint(SYS_ACTIVATE_MODE, 5); /* AW_RAM_LOOP_MODE timed */
    write_sysfs_gain(gain);
    write_sysfs_uint(SYS_INDEX, 1);
    write_sysfs_uint(SYS_DURATION, duration_ms);
    write_sysfs_uint(SYS_ACTIVATE, 1);
}

/* Map Android / Xiaomi Effect + Strength -> (ram_index, duration_ms, base_amp) */
static bool map_effect(int32_t effect, int8_t strength, uint32_t *out_idx, uint32_t *out_ms, float *out_amp) {
    float smul = 0.94f;
    if (strength == 0) smul = 0.72f;      /* LIGHT */
    else if (strength == 1) smul = 0.92f; /* MEDIUM */
    else if (strength == 2) smul = 1.00f; /* STRONG */

    uint32_t idx = 3;
    uint32_t ms  = 11;
    float base   = 0.95f;

    switch (effect) {
        case EFF_TEXTURE_TICK: idx = 5;  ms = 6;  base = 0.58f; break;
        case EFF_TICK:         idx = 4;  ms = 6;  base = 0.72f; break;
        case EFF_POP:          idx = 10; ms = 8;  base = 0.80f; break;
        case EFF_CLICK:        idx = 3;  ms = 11; base = 0.85f; break;
        case EFF_HEAVY_CLICK:  idx = 2;  ms = 16; base = 0.96f; break;
        case EFF_THUD:         idx = 9;  ms = 15; base = 0.96f; break;
        case EFF_DOUBLE_CLICK: idx = 7;  ms = 39; base = 0.90f; break;
        default:
            /* Support Xiaomi HyperOS extended effect IDs cleanly on crisp RAM waves */
            if (effect < 0) return false;
            switch (effect % 6) {
                case 0: idx = 4;  ms = 6;  base = 0.72f; break;
                case 1: idx = 10; ms = 8;  base = 0.80f; break;
                case 2: idx = 3;  ms = 11; base = 0.85f; break;
                case 3: idx = 2;  ms = 16; base = 0.94f; break;
                case 4: idx = 9;  ms = 15; base = 0.92f; break;
                default:idx = 6;  ms = 21; base = 0.88f; break;
            }
            break;
    }
    *out_idx = idx;
    *out_ms  = ms;
    *out_amp = base * smul * g_ext_scale;
    return true;
}

static bool map_primitive(int32_t prim, uint32_t *out_idx, uint32_t *out_ms) {
    switch (prim) {
        case PRIM_NOOP:       *out_idx = 0;  *out_ms = 0;  return true;
        case PRIM_LOW_TICK:   *out_idx = 5;  *out_ms = 6;  return true;
        case PRIM_LIGHT_TICK: *out_idx = 4;  *out_ms = 6;  return true;
        case PRIM_CLICK:      *out_idx = 3;  *out_ms = 11; return true;
        case PRIM_THUD:       *out_idx = 9;  *out_ms = 15; return true;
        case PRIM_QUICK_FALL: *out_idx = 2;  *out_ms = 16; return true;
        case PRIM_QUICK_RISE: *out_idx = 6;  *out_ms = 21; return true;
        case PRIM_SPIN:       *out_idx = 6;  *out_ms = 21; return true;
        case PRIM_SLOW_RISE:  *out_idx = 1;  *out_ms = 20; return true;
        default: return false;
    }
}

/* Fire IVibratorCallback::onComplete() (TX 1, FLAG_ONEWAY) and release binder */
static void notify_callback(AIBinder *cb) {
    if (!cb) return;
    if (p_AIBinder_prepareTransaction && p_AIBinder_transact) {
        AParcel *in = NULL;
        AParcel *out = NULL;
        if (p_AIBinder_prepareTransaction(cb, &in) == STATUS_OK && in) {
            p_AIBinder_transact(cb, 1 /* onComplete */, &in, &out, FLAG_ONEWAY);
            if (out && p_AParcel_delete) p_AParcel_delete(out);
        }
    }
    if (p_AIBinder_decStrong) p_AIBinder_decStrong(cb);
}

typedef struct {
    int32_t delay_ms;
    int32_t primitive;
    float   scale;
} CompItem;

typedef struct {
    uint32_t  gen;
    uint32_t  wait_ms;      /* for on() / perform() single-shot callback */
    int32_t   count;        /* > 0 for compose() */
    AIBinder *cb;
    CompItem  items[1];
} WorkerJob;

static void sleep_cancelable(uint32_t ms, uint32_t gen) {
    while (ms > 0 && __atomic_load_n(&g_gen, __ATOMIC_ACQUIRE) == gen) {
        uint32_t step = (ms > 10) ? 10 : ms;
        usleep(step * 1000u);
        ms -= step;
    }
}

static void *worker_thread(void *arg) {
    WorkerJob *job = (WorkerJob *)arg;
    if (job->count == 0) {
        sleep_cancelable(job->wait_ms, job->gen);
    } else {
        for (int32_t i = 0; i < job->count; i++) {
            if (__atomic_load_n(&g_gen, __ATOMIC_ACQUIRE) != job->gen) break;
            if (job->items[i].delay_ms > 0) {
                sleep_cancelable((uint32_t)job->items[i].delay_ms, job->gen);
            }
            if (__atomic_load_n(&g_gen, __ATOMIC_ACQUIRE) != job->gen) break;
            uint32_t idx = 0, dur = 0;
            if (map_primitive(job->items[i].primitive, &idx, &dur) && idx > 0) {
                uint8_t gain = scale_to_gain(job->items[i].scale * g_ext_scale);
                pthread_mutex_lock(g_hw_lock);
                if (__atomic_load_n(&g_gen, __ATOMIC_ACQUIRE) == job->gen) {
                    aw_play_ram_locked(idx, gain);
                }
                pthread_mutex_unlock(g_hw_lock);
                sleep_cancelable(dur, job->gen);
            }
        }
    }
    if (job->cb) {
        if (__atomic_load_n(&g_gen, __ATOMIC_ACQUIRE) == job->gen) {
            notify_callback(job->cb);
        } else if (p_AIBinder_decStrong) {
            p_AIBinder_decStrong(job->cb);
        }
    }
    free(job);
    return NULL;
}

static void spawn_wait_callback(uint32_t gen, uint32_t wait_ms, AIBinder *cb) {
    if (!cb) return;
    WorkerJob *job = (WorkerJob *)malloc(sizeof(WorkerJob));
    if (!job) {
        notify_callback(cb);
        return;
    }
    job->gen = gen;
    job->wait_ms = wait_ms;
    job->count = 0;
    job->cb = cb;
    uint64_t tid = 0;
    if (pthread_create(&tid, NULL, worker_thread, job) == 0) {
        pthread_detach(tid);
    } else {
        free(job);
        notify_callback(cb);
    }
}

/* Status parcel helpers */
static binder_status_t write_ok(AParcel *out) {
    AStatus *st = p_AStatus_newOk();
    binder_status_t r = p_AParcel_writeStatusHeader(out, st);
    p_AStatus_delete(st);
    return r;
}

static binder_status_t write_ex(AParcel *out, int32_t ex) {
    AStatus *st = p_AStatus_fromExceptionCode(ex);
    binder_status_t r = p_AParcel_writeStatusHeader(out, st);
    p_AStatus_delete(st);
    return r;
}

static void *common_on_create(void *args) { return args; }
static void common_on_destroy(void *userData) { (void)userData; }

/* ============================================================================
 * 1. IVibrator (android.hardware.vibrator.IVibrator V2)
 * ============================================================================ */
static binder_status_t vib_on_transact(
    AIBinder *binder, transaction_code_t code, const AParcel *in, AParcel *out) {
    (void)binder;

    if (code == TXN_GET_INTERFACE_VERSION) {
        write_ok(out);
        return p_AParcel_writeInt32(out, 2);
    }
    if (code == TXN_GET_INTERFACE_HASH) {
        write_ok(out);
        return p_AParcel_writeString(out, kVibHash, (int32_t)c_strlen(kVibHash));
    }

    switch (code) {
        case VIB_TXN_GET_CAPABILITIES: {
            int32_t caps = CAP_ON_CALLBACK | CAP_PERFORM_CALLBACK | CAP_AMPLITUDE_CONTROL |
                           CAP_COMPOSE_EFFECTS | CAP_GET_RESONANT_FREQUENCY | CAP_GET_Q_FACTOR;
            write_ok(out);
            return p_AParcel_writeInt32(out, caps);
        }

        case VIB_TXN_OFF: {
            __atomic_add_fetch(&g_gen, 1, __ATOMIC_SEQ_CST);
            pthread_mutex_lock(g_hw_lock);
            aw_stop_locked();
            pthread_mutex_unlock(g_hw_lock);
            return write_ok(out);
        }

        case VIB_TXN_ON: {
            int32_t timeout_ms = 0;
            AIBinder *cb = NULL;
            p_AParcel_readInt32(in, &timeout_ms);
            p_AParcel_readStrongBinder(in, &cb);
            if (timeout_ms <= 0) {
                if (cb && p_AIBinder_decStrong) p_AIBinder_decStrong(cb);
                return write_ok(out);
            }
            uint32_t gen = __atomic_add_fetch(&g_gen, 1, __ATOMIC_SEQ_CST);
            uint8_t gain = scale_to_gain(g_amplitude * g_ext_scale);
            uint32_t cb_wait = (uint32_t)timeout_ms;

            pthread_mutex_lock(g_hw_lock);
            if (timeout_ms <= 10) {
                aw_play_ram_locked(4, gain);  /* 5.9ms razor-sharp tick */
                cb_wait = 6;
            } else if (timeout_ms <= 20) {
                aw_play_ram_locked(3, gain);  /* 10.4ms crisp click */
                cb_wait = 11;
            } else if (timeout_ms <= 38) {
                aw_play_ram_locked(2, gain);  /* 15.8ms solid snap */
                cb_wait = 16;
            } else {
                aw_play_timed_locked((uint32_t)timeout_ms, gain);
            }
            pthread_mutex_unlock(g_hw_lock);

            spawn_wait_callback(gen, cb_wait, cb);
            return write_ok(out);
        }

        case VIB_TXN_PERFORM: {
            int32_t effect = 0;
            int8_t strength = 1;
            AIBinder *cb = NULL;
            p_AParcel_readInt32(in, &effect);
            p_AParcel_readByte(in, &strength);
            p_AParcel_readStrongBinder(in, &cb);

            uint32_t idx = 0, ms = 0;
            float amp = 0.9f;
            if (!map_effect(effect, strength, &idx, &ms, &amp)) {
                if (cb && p_AIBinder_decStrong) p_AIBinder_decStrong(cb);
                return write_ex(out, EX_UNSUPPORTED_OPERATION);
            }
            uint32_t gen = __atomic_add_fetch(&g_gen, 1, __ATOMIC_SEQ_CST);
            uint8_t gain = scale_to_gain(amp * g_ext_scale);

            pthread_mutex_lock(g_hw_lock);
            aw_play_ram_locked(idx, gain);
            pthread_mutex_unlock(g_hw_lock);

            spawn_wait_callback(gen, ms, cb);
            write_ok(out);
            return p_AParcel_writeInt32(out, (int32_t)ms);
        }

        case VIB_TXN_GET_SUPPORTED_EFFECTS: {
            static const int32_t effs[] = {
                EFF_CLICK, EFF_DOUBLE_CLICK, EFF_TICK, EFF_THUD,
                EFF_POP, EFF_HEAVY_CLICK, EFF_TEXTURE_TICK
            };
            write_ok(out);
            return p_AParcel_writeInt32Array(out, effs, 7);
        }

        case VIB_TXN_SET_AMPLITUDE: {
            float amp = 0.0f;
            p_AParcel_readFloat(in, &amp);
            if (amp <= 0.0f || amp > 1.0f) {
                return write_ex(out, EX_ILLEGAL_ARGUMENT);
            }
            pthread_mutex_lock(g_hw_lock);
            g_amplitude = amp;
            write_sysfs_gain(scale_to_gain(amp * g_ext_scale));
            pthread_mutex_unlock(g_hw_lock);
            return write_ok(out);
        }

        case VIB_TXN_SET_EXTERNAL_CONTROL: {
            return write_ex(out, EX_UNSUPPORTED_OPERATION);
        }

        case VIB_TXN_GET_COMP_DELAY_MAX: {
            write_ok(out);
            return p_AParcel_writeInt32(out, 1000);
        }

        case VIB_TXN_GET_COMP_SIZE_MAX: {
            write_ok(out);
            return p_AParcel_writeInt32(out, 128);
        }

        case VIB_TXN_GET_SUPPORTED_PRIMITIVES: {
            static const int32_t prims[] = {
                PRIM_CLICK, PRIM_THUD, PRIM_SPIN, PRIM_QUICK_RISE,
                PRIM_SLOW_RISE, PRIM_QUICK_FALL, PRIM_LIGHT_TICK, PRIM_LOW_TICK
            };
            write_ok(out);
            return p_AParcel_writeInt32Array(out, prims, 8);
        }

        case VIB_TXN_GET_PRIMITIVE_DURATION: {
            int32_t prim = 0;
            p_AParcel_readInt32(in, &prim);
            uint32_t idx = 0, ms = 0;
            if (!map_primitive(prim, &idx, &ms)) {
                return write_ex(out, EX_UNSUPPORTED_OPERATION);
            }
            write_ok(out);
            return p_AParcel_writeInt32(out, (int32_t)ms);
        }

        case VIB_TXN_COMPOSE: {
            int32_t count = 0;
            if (p_AParcel_readInt32(in, &count) != STATUS_OK || count < 0 || count > 128) {
                return write_ex(out, EX_ILLEGAL_ARGUMENT);
            }
            size_t sz = sizeof(WorkerJob) + (size_t)(count > 0 ? count - 1 : 0) * sizeof(CompItem);
            WorkerJob *job = (WorkerJob *)malloc(sz);
            if (!job) return write_ex(out, EX_ILLEGAL_ARGUMENT);
            job->count = count;
            job->wait_ms = 0;
            job->cb = NULL;

            for (int32_t i = 0; i < count; i++) {
                int32_t non_null = 0;
                p_AParcel_readInt32(in, &non_null);
                job->items[i].delay_ms = 0;
                job->items[i].primitive = PRIM_NOOP;
                job->items[i].scale = 0.8f;
                if (non_null != 0) {
                    int32_t start_pos = p_AParcel_getDataPosition(in);
                    int32_t psize = 0;
                    p_AParcel_readInt32(in, &psize);
                    if (psize >= 4) {
                        int32_t d = 0, pr = 0;
                        float sc = 0.8f;
                        p_AParcel_readInt32(in, &d);
                        p_AParcel_readInt32(in, &pr);
                        p_AParcel_readFloat(in, &sc);
                        job->items[i].delay_ms = (d > 0 && d <= 1000) ? d : 0;
                        job->items[i].primitive = pr;
                        job->items[i].scale = sc;
                        p_AParcel_setDataPosition(in, start_pos + psize);
                    }
                }
            }
            AIBinder *cb = NULL;
            p_AParcel_readStrongBinder(in, &cb);
            job->cb = cb;

            uint32_t gen = __atomic_add_fetch(&g_gen, 1, __ATOMIC_SEQ_CST);
            job->gen = gen;
            uint64_t tid = 0;
            if (pthread_create(&tid, NULL, worker_thread, job) == 0) {
                pthread_detach(tid);
            } else {
                if (cb) notify_callback(cb);
                free(job);
            }
            return write_ok(out);
        }

        case VIB_TXN_GET_ALWAYS_ON_EFFECTS: {
            write_ok(out);
            return p_AParcel_writeInt32Array(out, NULL, 0);
        }

        case VIB_TXN_ALWAYS_ON_ENABLE:
        case VIB_TXN_ALWAYS_ON_DISABLE:
        case VIB_TXN_GET_FREQ_RESOLUTION:
        case VIB_TXN_GET_FREQ_MINIMUM:
        case VIB_TXN_GET_BW_AMPLITUDE_MAP:
        case VIB_TXN_GET_PWLE_PRIM_DUR_MAX:
        case VIB_TXN_GET_PWLE_COMP_SIZE_MAX:
        case VIB_TXN_GET_SUPPORTED_BRAKING:
        case VIB_TXN_COMPOSE_PWLE:
            return write_ex(out, EX_UNSUPPORTED_OPERATION);

        case VIB_TXN_GET_RESONANT_FREQUENCY: {
            write_ok(out);
            return p_AParcel_writeFloat(out, g_f0_hz);
        }

        case VIB_TXN_GET_Q_FACTOR: {
            write_ok(out);
            return p_AParcel_writeFloat(out, 11.0f);
        }

        default:
            return write_ex(out, EX_UNSUPPORTED_OPERATION);
    }
}

/* ============================================================================
 * 2. IVibratorManager (android.hardware.vibrator.IVibratorManager V2)
 * ============================================================================ */
static binder_status_t vmgr_on_transact(
    AIBinder *binder, transaction_code_t code, const AParcel *in, AParcel *out) {
    (void)binder;

    if (code == TXN_GET_INTERFACE_VERSION) {
        write_ok(out);
        return p_AParcel_writeInt32(out, 2);
    }
    if (code == TXN_GET_INTERFACE_HASH) {
        write_ok(out);
        return p_AParcel_writeString(out, kVibHash, (int32_t)c_strlen(kVibHash));
    }

    switch (code) {
        case VMGR_TXN_GET_CAPABILITIES: {
            write_ok(out);
            return p_AParcel_writeInt32(out, 0);
        }
        case VMGR_TXN_GET_VIBRATOR_IDS: {
            static const int32_t ids[] = { 1 };
            write_ok(out);
            return p_AParcel_writeInt32Array(out, ids, 1);
        }
        case VMGR_TXN_GET_VIBRATOR: {
            int32_t id = 0;
            p_AParcel_readInt32(in, &id);
            if (id != 1 || !g_vib_binder) {
                return write_ex(out, EX_ILLEGAL_ARGUMENT);
            }
            write_ok(out);
            return p_AParcel_writeStrongBinder(out, g_vib_binder);
        }
        case VMGR_TXN_PREPARE_SYNCED:
        case VMGR_TXN_TRIGGER_SYNCED:
        case VMGR_TXN_CANCEL_SYNCED:
            return write_ex(out, EX_UNSUPPORTED_OPERATION);
        default:
            return write_ex(out, EX_UNSUPPORTED_OPERATION);
    }
}

/* ============================================================================
 * 3. Xiaomi IVibratorExt (vendor.hardware.vibratorfeature.IVibratorExt V1)
 *    Attached via AIBinder_setExtension(g_vib_binder, ext_binder)
 * ============================================================================ */
static binder_status_t vext_on_transact(
    AIBinder *binder, transaction_code_t code, const AParcel *in, AParcel *out) {
    (void)binder;

    if (code == TXN_GET_INTERFACE_VERSION) {
        write_ok(out);
        return p_AParcel_writeInt32(out, 1);
    }
    if (code == TXN_GET_INTERFACE_HASH) {
        write_ok(out);
        return p_AParcel_writeString(out, kExtHash, (int32_t)c_strlen(kExtHash));
    }

    switch (code) {
        case VEXT_TXN_PLAY: {
            /* play(int[] pattern, int loop, long duration, int effectId) */
            int32_t len = 0;
            p_AParcel_readInt32(in, &len);
            if (len > 0 && len <= 4096) {
                for (int32_t i = 0; i < len; i++) {
                    int32_t dummy = 0;
                    p_AParcel_readInt32(in, &dummy);
                }
            }
            int32_t loop = 0, effect_id = 0;
            int64_t duration = 0;
            p_AParcel_readInt32(in, &loop);
            p_AParcel_readInt64(in, &duration);
            p_AParcel_readInt32(in, &effect_id);

            uint32_t idx = 3, ms = 11;
            float amp = 0.85f;
            map_effect(effect_id, 1, &idx, &ms, &amp);
            __atomic_add_fetch(&g_gen, 1, __ATOMIC_SEQ_CST);
            pthread_mutex_lock(g_hw_lock);
            aw_play_ram_locked(idx, scale_to_gain(amp));
            pthread_mutex_unlock(g_hw_lock);
            return write_ok(out);
        }
        case VEXT_TXN_PAUSE:
        case VEXT_TXN_STOP: {
            __atomic_add_fetch(&g_gen, 1, __ATOMIC_SEQ_CST);
            pthread_mutex_lock(g_hw_lock);
            aw_stop_locked();
            pthread_mutex_unlock(g_hw_lock);
            return write_ok(out);
        }
        case VEXT_TXN_SEEK_TO:
        case VEXT_TXN_SET_USAGE_EXT: {
            return write_ok(out);
        }
        case VEXT_TXN_SET_AMPLITUDE_EXT: {
            float amp = 1.0f;
            int32_t eff = 0;
            p_AParcel_readFloat(in, &amp);
            p_AParcel_readInt32(in, &eff);
            if (amp >= 0.05f && amp <= 1.0f) {
                pthread_mutex_lock(g_hw_lock);
                g_ext_scale = amp;
                pthread_mutex_unlock(g_hw_lock);
            }
            return write_ok(out);
        }
        case VEXT_TXN_CONFIG_STRENGTH_FOR_EFF: {
            int32_t eff = 0;
            float strength = 1.0f;
            p_AParcel_readInt32(in, &eff);
            p_AParcel_readFloat(in, &strength);
            if (strength >= 0.05f && strength <= 1.0f) {
                pthread_mutex_lock(g_hw_lock);
                g_ext_scale = strength;
                pthread_mutex_unlock(g_hw_lock);
            }
            return write_ok(out);
        }
        default:
            return write_ok(out);
    }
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
    p_AIBinder_markVintfStability               = dlsym(hb, "AIBinder_markVintfStability");
    p_AIBinder_setExtension                     = dlsym(hb, "AIBinder_setExtension");
    p_AIBinder_incStrong                        = dlsym(hb, "AIBinder_incStrong");
    p_AIBinder_decStrong                        = dlsym(hb, "AIBinder_decStrong");
    p_AIBinder_prepareTransaction               = dlsym(hb, "AIBinder_prepareTransaction");
    p_AIBinder_transact                         = dlsym(hb, "AIBinder_transact");
    p_AParcel_delete                            = dlsym(hb, "AParcel_delete");
    p_AParcel_getDataPosition                   = dlsym(hb, "AParcel_getDataPosition");
    p_AParcel_setDataPosition                   = dlsym(hb, "AParcel_setDataPosition");
    p_AParcel_readInt32                         = dlsym(hb, "AParcel_readInt32");
    p_AParcel_readInt64                         = dlsym(hb, "AParcel_readInt64");
    p_AParcel_readByte                          = dlsym(hb, "AParcel_readByte");
    p_AParcel_readFloat                         = dlsym(hb, "AParcel_readFloat");
    p_AParcel_readBool                          = dlsym(hb, "AParcel_readBool");
    p_AParcel_readStrongBinder                  = dlsym(hb, "AParcel_readStrongBinder");
    p_AParcel_writeInt32                        = dlsym(hb, "AParcel_writeInt32");
    p_AParcel_writeFloat                        = dlsym(hb, "AParcel_writeFloat");
    p_AParcel_writeString                       = dlsym(hb, "AParcel_writeString");
    p_AParcel_writeInt32Array                   = dlsym(hb, "AParcel_writeInt32Array");
    p_AParcel_writeFloatArray                   = dlsym(hb, "AParcel_writeFloatArray");
    p_AParcel_writeStrongBinder                 = dlsym(hb, "AParcel_writeStrongBinder");
    p_AParcel_writeStatusHeader                 = dlsym(hb, "AParcel_writeStatusHeader");
    p_AStatus_newOk                             = dlsym(hb, "AStatus_newOk");
    p_AStatus_fromExceptionCode                 = dlsym(hb, "AStatus_fromExceptionCode");
    p_AStatus_delete                            = dlsym(hb, "AStatus_delete");
    p_AServiceManager_addService                = dlsym(hb, "AServiceManager_addService");
    p_ABinderProcess_startThreadPool            = dlsym(hb, "ABinderProcess_startThreadPool");
    p_ABinderProcess_joinThreadPool             = dlsym(hb, "ABinderProcess_joinThreadPool");
    p_ABinderProcess_setThreadPoolMaxThreadCount = dlsym(hb, "ABinderProcess_setThreadPoolMaxThreadCount");

    if (!p_AIBinder_Class_define || !p_AIBinder_new || !p_AParcel_readInt32 ||
        !p_AParcel_readByte || !p_AParcel_readFloat || !p_AParcel_writeInt32 ||
        !p_AParcel_writeFloat || !p_AParcel_writeString || !p_AParcel_writeInt32Array ||
        !p_AParcel_writeStrongBinder || !p_AParcel_writeStatusHeader ||
        !p_AStatus_newOk || !p_AStatus_fromExceptionCode || !p_AStatus_delete ||
        !p_AServiceManager_addService || !p_ABinderProcess_startThreadPool ||
        !p_ABinderProcess_joinThreadPool) {
        LOGE("missing required libbinder_ndk symbols");
        return -1;
    }
    return 0;
}

void _start(void) {
    pthread_mutex_init(g_hw_lock, NULL);
    if (resolve_libs() != 0) _exit(1);

    /* Keep boot silent: reading /sys/.../f0 triggers an active 115ms LRA sweep;
     * X6851B AW8692x calibrated resonant frequency is ~172.0 Hz (f0_cali_data=0x02). */
    g_f0_hz = 172.0f;
    /* Ensure seq0/seq1 loop count = 0 for crisp one-shot RAM playback (0-indexed!) */
    write_sysfs_str(SYS_LOOP, "0 0\n", 4);
    write_sysfs_str(SYS_LOOP, "1 0\n", 4);

    if (p_ABinderProcess_setThreadPoolMaxThreadCount) {
        p_ABinderProcess_setThreadPoolMaxThreadCount(4);
    }
    p_ABinderProcess_startThreadPool();

    AIBinder_Class *vib_cls = p_AIBinder_Class_define(
        kVibDescriptor, common_on_create, common_on_destroy, vib_on_transact);
    AIBinder_Class *mgr_cls = p_AIBinder_Class_define(
        kMgrDescriptor, common_on_create, common_on_destroy, vmgr_on_transact);
    AIBinder_Class *ext_cls = p_AIBinder_Class_define(
        kExtDescriptor, common_on_create, common_on_destroy, vext_on_transact);
    if (!vib_cls || !mgr_cls || !ext_cls) _exit(2);

    g_vib_binder = p_AIBinder_new(vib_cls, NULL);
    AIBinder *feat_binder = p_AIBinder_new(vib_cls, NULL);
    AIBinder *mgr_binder = p_AIBinder_new(mgr_cls, NULL);
    AIBinder *ext_binder = p_AIBinder_new(ext_cls, NULL);
    AIBinder *ext_binder2 = p_AIBinder_new(ext_cls, NULL);
    if (!g_vib_binder || !feat_binder || !mgr_binder || !ext_binder || !ext_binder2) _exit(3);

    if (p_AIBinder_markVintfStability) {
        p_AIBinder_markVintfStability(g_vib_binder);
        p_AIBinder_markVintfStability(feat_binder);
        p_AIBinder_markVintfStability(mgr_binder);
        p_AIBinder_markVintfStability(ext_binder);
        p_AIBinder_markVintfStability(ext_binder2);
    }
    if (p_AIBinder_setExtension) {
        binder_status_t est = p_AIBinder_setExtension(g_vib_binder, ext_binder);
        binder_status_t est2 = p_AIBinder_setExtension(feat_binder, ext_binder2);
        LOGI("AIBinder_setExtension(IVibratorExt) -> default=%d feat=%d", est, est2);
    }

    if (p_AServiceManager_addService(g_vib_binder, kVibInstance) != STATUS_OK) {
        LOGE("addService(%s) failed", kVibInstance);
        _exit(4);
    }
    binder_status_t fst = p_AServiceManager_addService(feat_binder, kVibFeatInst);
    if (fst != STATUS_OK) {
        LOGW("addService(%s) failed: %d (non-fatal)", kVibFeatInst, fst);
    } else {
        LOGI("Registered %s", kVibFeatInst);
    }
    if (p_AServiceManager_addService(mgr_binder, kMgrInstance) != STATUS_OK) {
        LOGE("addService(%s) failed", kMgrInstance);
        _exit(5);
    }

    LOGI("X6851B AW8692x LRA Vibrator HAL ready (f0=%.1f Hz, RAM waves=11, IVibratorExt attached)", g_f0_hz);
    p_ABinderProcess_joinThreadPool();
    _exit(0);
}
