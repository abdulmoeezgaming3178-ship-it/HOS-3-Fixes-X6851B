# Step 08: Optical FOD Reverse Engineering & HIDL 2.1 Bridge (`X6851B`)

## 1. Root Cause of Missing Fingerprint / FOD Option
Live inspection on booted HyperOS 3 DSU showed:
- `android.hardware.biometrics.fingerprint@2.1-service-mediatek` initialized cleanly (`HAL ID: -5476376624145568208`, Goodix optical sensor `/dev/goodix_fp` opened, `onEnumerate` succeeded).
- However, `FingerprintServiceStubImpl` logged `Fingerprint isHardwareDetected is failed.` and `FodFingerprintServiceStubImpl` logged `getIsFod: false`, while `SurfaceFlinger` logged `MI-SF: Fod FingerPrint: 0`.
- Cause: The 6 Xiaomi HyperOS optical FOD vendor properties were not present in `vendor/build.prop`:
  - `ro.hardware.fp.fod=true`
  - `ro.hardware.fp.fod.touch.ctl.version=2.0`
  - `ro.hardware.fp.fod.location=low`
  - `ro.vendor.localhbm.enable=false`
  - `persist.vendor.sys.fp.fod.location.X_Y=441,2101` (derived from X6851B's stock `vendor.fp.center.X.offset=540`, `vendor.fp.center.Y.offset=2200` minus half of `198x198`)
  - `persist.vendor.sys.fp.fod.size.width_height=198,198`
  - `persist.vendor.sys.fp.vendor=goodix_fod`

## 2. Reverse Engineering X6851B Goodix Optical FOD Capture Protocol
Unlike X6871 (Android 16 AIDL V3 `IFingerprint/default` -> `IExSessionV2::sendcommand`), X6851B's Android 15 vendor uses HIDL `@2.1`:
- `android.hardware.biometrics.fingerprint@2.1::IBiometricsFingerprint/default`
- `vendor.mediatek.hardware.biometrics.fingerprint@2.1::ITranBiometricsFingerprint/default`
- `vendor.goodix.hardware.biometrics.fingerprint@2.1::IGoodixFingerprintDaemon/default`

Disassembling `android.hardware.biometrics.fingerprint@2.1-service-mediatek`, `vendor.mediatek.hardware.biometrics.fingerprint@2.1.so`, `gf_fingerprint.default.so`, and `libgf_hal.so` revealed the exact capture path:
1. `ITranBiometricsFingerprint::sendCommand(uint32_t command, uint32_t extras)` invokes `dev->sendCommand` at `fingerprint_device_t+0xd0` (`gf_fingerprint.default.so+0xd350`).
2. `gf_fingerprint.default.so+0xd350` dispatches:
   - `command == 10 (0x0a)` -> `goodix::CustomizedFingerprintCore::updateUiReadyStatus(extras)`: sets `isSensorUiReady` (`0xb6220`) and calls `Sensor::setSensorUIReady_Tran()` / `clearSensorUIReady_Tran()`.
   - `command == 11 (0x0b)` -> `goodix::CustomizedFingerprintCore::updateUiReady(extras)`: sets `isUiReady` (`0xb6230`) and, when `isSensorUiReady == 1 && isUiReady == 1 && !isDownEventSent`, posts `GF_EVENT_UI_READY` (`event<2>`) to Goodix `EventCenter` to capture the illuminated optical image.
3. Combined with our Step 07 patch to X6851B's stock `hwcomposer.mtk_common.so` (`0x4c2b5`: `OnScreenFingerprintDimLayer` -> `VRI[gxzw_icon]`), HWC triggers Local-HBM on the Novatek NT37703A panel whenever HyperOS illuminates the FOD icon.

## 3. Custom X6851B `vendor.xiaomi.hardware.fingerprintextension-service`
Built from scratch in `work/fp_re/xiaomi_fp_ext_x6851b.c` (freestanding ARM64 PIE, `DT_NEEDED=[libc.so, libdl.so]`, `/system/bin/linker64`):
- Registers AIDL `vendor.xiaomi.hardware.fingerprintextension.IXiaomiFingerprint/default`.
- Dynamically loads `vendor.mediatek.hardware.biometrics.fingerprint@2.1.so` and invokes `ITranBiometricsFingerprint::tryGetService("default", false)` and `BpHwTranBiometricsFingerprint::sendCommand(cmd, extras)` using exact ARM64 AAPCS64 indirect-return (`x8`) calling convention.
- Bridges HyperOS `extCmd(cmd, param)`:
  - `cmd 4` (session lifecycle): updates `/proc/fingerprint_status` (`"1"`/`"2"`/`"0"`) and calls `sendCommand(10, 1)` on start / `sendCommand(11, 0)` + `sendCommand(10, 0)` on stop.
  - `cmd 10` (FOD illumination / finger down-up): calls `sendCommand(10, 1)` + `sendCommand(11, 1)` on down, `sendCommand(11, 0)` + `sendCommand(10, 0)` on up.
  - `cmd 11`: forwards directly to `sendCommand(11, param)`.
  - `cmd 20, 1`: runs AOD->ON backlight sync nudge.
- Writes `fp1` to `/proc/gesture_function` on startup.

## 3.5 `services.jar` `FingerprintServiceStub.startExtCmd` AIDL Routing Patch
Because X6851B's primary fingerprint HAL is HIDL `@2.1` (`mServiceVersion == 1`), `FingerprintServiceStub.startExtCmd()` (`services.jar` `classes.dex`, `code_off = 0x569ed4`) switched on `getSupportInterfaceVersion()`:
- `case 1 (pc 0x00d7)` -> looked up HIDL `vendor.xiaomi.hardware.fingerprintextension@1.0::IXiaomiFingerprint` (`getExtDaemon failed`).
- `case 2 (pc 0x0011)` -> looked up AIDL `vendor.xiaomi.hardware.fingerprintextension.IXiaomiFingerprint/default`.

Surgical 10-byte in-place patch in `services.jar` (`classes.dex+0x569efc`, `pc 0x000c..0x0010`):
- `2b 01 4e 01 00 00 29 00 49 01` (`packed-switch v1` + `goto/16`) -> `00 00 00 00 00 00 00 00 00 00` (5x `nop`), falling straight into the AIDL `vendor.xiaomi.hardware.fingerprintextension.IXiaomiFingerprint/default` path while leaving `getSupportInterfaceVersion() == 1` untouched for the HIDL 2.1 primary HAL.
- Stock `services.jar` backed up to `backups/dna_before_patch/system/system/framework/services.jar`.

## 3.6 Root Cause of Silent `startExtCmd(4, 1)` Drop Under SELinux Enforcing
Offline disassembly of `libgf_hal.so` (`0x40318..0x40e08`) and `services.jar` (`FingerprintServiceStub.startExtCmd` at `0x569ed4`) isolated why enrollment touches did not capture during the first live test:
1. **`libgf_hal.so` Dual-Thread Hardware Capture Machine (`0xb6000` BSS):**
   - `CustomizedFingerprintCore::onMessage(3 [ENROLL] / 8 [AUTH])` (`0x40ce0`) sets `[0xb6228]` (`#552`, mode) to `1` or `2` and spawns two threads:
     - `gfFingerTouchEventDetectingThread` (`0x40444`): scans `/dev/input` via `EVIOCGNAME` (`0x804f4506`) for `'mtk-tpd'` (`/dev/input/event6`), polls for `EV_KEY` (`1`), code `0xc3` (`195`), and sets `[0xb6224]` (`#548`, `readyToSendDown`) = `1` on finger-down (`value == 1`), or posts `EventCenter::postEvent(4)` (`GF_EVENT_FINGER_UP`) and zeroes `#548`, `#556`, `#560` on finger-up (`value == 0`).
     - `gfHbmEventDetectingThread` (`0x40318`): blocks in `tran_uevent_handle("FULL_HBM_SET", -1)` (`0x3fc64`) waiting for the kernel netlink uevent `TRAN_FULL_HBM_EVENT=FULL_HBM_SET` (emitted by `tran_fasync_for_lcm_full_HBM` 52 ms after `fts_irq_handler:fod finger down` once our patched `hwcomposer.mtk_common.so` activates hardware HBM `panel_hbm_set_cmdq FPS=120Hz en=1, mapped_level=814`).
   - When `FULL_HBM_SET` arrives, `gfHbmEventDetectingThread` (`0x403cc..0x403ec`) checks **both**:
     - `[0xb6220]` (`#544`, `isSensorUiReady`) == `1` (set ONLY by `ITranBiometricsFingerprint::sendCommand(10, 1)`), AND
     - `[0xb6224]` (`#548`, `readyToSendDown`) == `1` (set by `gfFingerTouchEventDetectingThread` on `EV_KEY 195` down).
     Only when both equal `1` does it call `EventCenter::postEvent(2)` (`GF_EVENT_UI_READY`) and invoke `Sensor->vtable[+64]` (`0x4043c`) to capture the optical fingerprint image.
2. **Why `isSensorUiReady` (`#544`) Stayed `0` During the First Live Test:**
   - `live_enable_fod_dsu.py` restarted `vendor.tran_fps_hal` (`PID 20634`, resetting `isSensorUiReady` to `0`) and launched `/data/local/tmp/vendor.xiaomi.hardware.fingerprintextension-service` (`PID 20649`) from a `su` shell (`u:r:su:s0`).
   - Under SELinux Enforcing (`permissive=0`), `u:r:su:s0` is permissive only when `su` is the source domain (`scontext=u:r:su:s0`). When `system_server` (`scontext=u:r:system_server:s0`, `permissive=0`) called `mDaemonBinder.transact(1, data, reply, 0)` to `PID 20649` (`tcontext=u:r:su:s0`), kernel `/dev/binder` rejected the transaction (`avc: denied { call } for scontext=u:r:system_server:s0 tcontext=u:r:su:s0 tclass=binder permissive=0`) and returned `BR_FAILED_REPLY` (`false`) with an empty `reply` Parcel.
   - In `FingerprintServiceStub.startExtCmd` (`pc 0x006b..0x0075`), the bytecode ignores the `boolean` return value of `IBinder.transact()`, calls `reply.readException()` (no-op on empty Parcel), calls `reply.readInt()` (returns `0` on empty Parcel), and logs `[JAVA] startExtCmd cmd: 4 param: 1 result:0` — masking the dropped binder call!
3. **Fix (`work/fp_re/fix_and_verify_fod_live.py` & Kitchen SELinux CIL):**
   - Live DSU: patch live SELinux policy via `ksud sepolicy patch` (`allow system_server { su hal_allocator_default } binder { call transfer }`), label the binary `u:object_r:hal_allocator_default_exec:s0`, and enable `log.tag.[GF_HAL][CustomizedFingerprintCore]=V`.
   - Kitchen (`/data/DNA/DNA_hos3/`): label `/vendor/bin/hw/vendor.xiaomi.hardware.fingerprintextension-service` as `u:object_r:hal_allocator_default_exec:s0` in `config/vendor_file_contexts` and append the X6851B Enforcing CIL rules (`hal_allocator_default <-> system_server / hal_fingerprint_default / hwservicemanager / proc_fingerprint_status / proc_gesture_function`) to `vendor/etc/selinux/vendor_sepolicy.cil`.

## 4. Live DSU Verification
Verified live on DSU prior to baking into DNA kitchen:
- `vendor.xiaomi.hardware.fingerprintextension.IXiaomiFingerprint/default` registered cleanly in ServiceManager.
- `extCmd(10, 1)` confirmed live in logcat:
  - `android.hardware.biometrics.fingerprint@2.1-service: sendCommand, command<10>, extras<1>`
  - `android.hardware.biometrics.fingerprint@2.1-service: sendCommand, command<11>, extras<1>`
  - `[GF_HAL][CustomizedFingerprintCore]: [updateUiReady] readyToSendDown=0, isSensorUiReady=1, isUiReady=1, isDownEventSent=0`

---

## 5. Fallback Patch: "If FP Broken on Stock Then Use This Patch" (SPMT Calibration Bypass)

### 5.1 Root Cause on Devices with Broken/Uncalibrated Stock Optical Hardware
On some physical units (e.g. factory calibration wiped, display replaced, or stock ROM optical calibration corrupted), optical fingerprint enrollment immediately fails on both stock ROM and GSI/ports with:
```log
[GF_HAL][SZFingerprintCore]: [prepareEnrollRequest] spmt is not pass, please to do the process of spmt
persist.vendor.sys.fp.goodix.spmt.flag=FAIL
the optic fp is not calibrated yet
FingerprintService: onError(1009, 0)
```

Disassembly of `vendor/lib64/libgf_hal.so` isolated the hardware calibration gate:
- `0x3c178` (`SZFingerprintCore::prepareEnrollRequest`) calls `Sensor->vtable[+0x50]` (`goodix::SZAlgo::getSpmtPassOrNotEPj` at `0x3b798`).
- `0x3b798` reads `[x0, #0x18]` and returns it in `*out_spmt_pass`. If `0`, `prepareEnrollRequest` branches to error logging and aborts with `GF_ERROR_CANCELED (0x400 / 1024)`.
- `0x3c0e8` (`SZFingerprintCore::prepareAuthRequest`) performs the identical check at `0x3c12c`.
- `0x3cb94` (`SZSensor::init`) checks `spmt_flag == 1` and sets `persist.vendor.sys.fp.goodix.spmt.flag=FAIL` when `0`.

### 5.2 The 4-Byte / 4-Location SPMT Bypass Patch
If optical fingerprint works normally on your stock ROM: **do NOT apply this patch** (keep stock `libgf_hal.so`).
If optical fingerprint is uncalibrated / broken on stock ROM: **apply this patch** to bypass the calibration check:

| Location | Function | Original Bytes | Patched Bytes | Action |
|---|---|---|---|---|
| `0x3b798` | `SZAlgo::getSpmtPassOrNot` | `08 18 40 b9` (`ldr w8, [x0, #0x18]`) | `28 00 80 52` (`mov w8, #1`) | Forces `*out_spmt_pass = 1` across entire HAL |
| `0x3c12c` | `SZFingerprintCore::prepareAuthRequest` | `48 01 00 35` (`cbnz w8, #0x3c154`) | `0a 00 00 14` (`b #0x3c154`) | Skips SPMT abort branch in authentication |
| `0x3c1b8` | `SZFingerprintCore::prepareEnrollRequest` | `48 01 00 35` (`cbnz w8, #0x3c1e0`) | `0a 00 00 14` (`b #0x3c1e0`) | Skips SPMT abort branch in enrollment |
| `0x3cba4` | `SZSensor::init` | `81 01 00 54` (`b.ne #0x3cbd4`) | `1f 20 03 d5` (`nop`) | Forces `persist.vendor.sys.fp.goodix.spmt.flag=PASS` |

Automated patcher script: `tools/patch_spmt_bypass.py`.
Pre-patched binary ready to drop into `vendor/lib64/libgf_hal.so`: `kitchen_stage/optional_spmt_bypass/libgf_hal.so`.

---

## 6. Complete Kitchen Staging & Repack Procedure
All verified fixes are staged in `kitchen_stage/`:
1. Reboot out of DSU into host Android: `adb reboot`.
2. Run deployment script:
   - Standard (working stock FP): `python tools/apply_to_dna_kitchen.py`
   - Uncalibrated / broken stock FP: `python tools/apply_to_dna_kitchen.py --spmt-bypass`
3. In DNA app on host Android: repack `system`, `vendor`, `system_ext`, `product`.
