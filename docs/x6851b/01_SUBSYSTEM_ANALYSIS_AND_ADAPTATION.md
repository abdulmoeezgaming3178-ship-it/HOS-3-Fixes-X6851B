# Step 01: Subsystem Deep-Dive & X6851B Adaptation Matrix

## 1. Architectural Divergences: X6871 (GT 20 Pro) vs. X6851B (Note 40 Pro)

### 1.1 Refresh Rate & Display Driver
- **X6871 (Repo):** CSOT RM69220 144Hz panel. Modes: `144, 120, 60, 40 Hz`. Peak set to `144`.
- **X6851B (Device):** Novatek NT37703A 120Hz AMOLED panel. Modes: `120.00 Hz (id 0)` and `60.00 Hz (id 1)`.
- **Fix Required:**
  - Remove all references to 144 Hz in `Infinix-X6851B.xml`.
  - Set `fpsList = [120, 60]`, `smart_fps_value = 120`, `defaultFps = 120`.
  - Keep `ro.vendor.fps.switch.default=true`.
  - Remove `support_max_fps` (which was falsely set to 144 in stock XML).
  - Framework overlay: `config_defaultPeakRefreshRate` must be `120`, not `144`.
  - PowerKeeper / Joyose: Unclamp 60Hz limits without forcing 144Hz.

### 1.2 GPU & PowerHAL Tables
- **X6871 (Repo):** MediaTek MT6895 (Dimensity 8200) with ARM Mali-G610 MC6 GPU. Tuned Mali OPP levels (`OPP 0..22`) in `vendor/etc/powercontable.xml` and `powerscntbl.xml`.
- **X6851B (Device):** MediaTek MT6855 (Dimensity 7020) with Imagination Technologies PowerVR B-Series BXM-8-256 GPU (`rgx`).
- **Safety Invariant:** **DO NOT** replace stock `powercontable.xml` or `powerscntbl.xml` with Mali-G610 tables! Flashing Mali GPU OPP indices onto an IMG Rogue/BXM chip causes GPU driver panic and bootloops.

### 1.3 Charging & Wireless Power
- **X6871 (Repo):** 45W Wired charging only. No wireless charging coil. Repo patched `MiuiSystemUI.apk` (`ChargeUtils.SUPPORT_WIRELESS_CHARGE = false`) and removed all wireless charging UI.
- **X6851B (Device):** Wired fast charging + **20W Wireless MagCharge** (`/sys/class/power_supply/wireless` active on i2c-7).
- **Safety Invariant:** **PRESERVE** wireless charging in `MiuiSystemUI.apk` and framework! Do not stub `SUPPORT_WIRELESS_CHARGE`.

### 1.4 Optical FOD (Fingerprint on Display)
- **X6871 (Repo):** Goodix GW9578 with Android 16 AIDL V3 `IFingerprint/default` + `IExSessionV2`.
- **X6851B (Device):** Goodix Optical sensor with Android 15 HIDL `@2.1::IBiometricsFingerprint/default` and `vendor.goodix.hardware.biometrics.fingerprint@2.1::IGoodixFingerprintDaemon`.
- **Hardware Coordinates:** Sensor center at `X=540, Y=2200` on 1080x2436 panel.
- Nodes present: `/proc/fingerprint_status`, `/proc/gesture_function`.

### 1.5 Touch Controller & DT2W
- **X6871 (Repo):** Goodix GT9916 (`adaptive-ts.ko`).
- **X6851B (Device):** FocalTech FT3683G (`TM_FT3683G_000x29`, driver `tran-tpd`).
- Nodes present: `/proc/gesture_function`, `/proc/gesture_state`.

### 1.6 Audio Subsystem
- **X6871 (Repo):** Android 16 AIDL Audio HAL with Dolby DMS and AIDL DTS.
- **X6851B (Device):** Standard MTK Audio HAL with stock DTS Sound effect (`libdtsaudio.so`, UUID `146edfc0-7ed2-11e4-80eb-0002a5d5c51b`).

---

## 2. Execution Plan

1. **Phase 1: Live Refresh Rate Fix (120Hz)**
   - Patch `Infinix-X6851B.xml` with correct 120/60Hz array and smart FPS values.
   - Configure DisplayModeDirector properties (`ro.vendor.fps.switch.default=true`).
   - Live bind-mount `Infinix-X6851B.xml` and verify `MISettings` refresh rate toggle in Settings.
2. **Phase 2: Live Charging & MiCharge HAL Bridge**
   - Stage and test `vendor.xiaomi.hardware.micharge-service`.
   - Verify fast charging detection without stripping wireless charging.
3. **Phase 3: KernelSU Next Staging Module**
   - Create `/data/adb/modules/hos_fixes_x6851b/` module with proper `module.prop` and structure.
   - Add verified fixes into the module for clean, reboot-persistent testing in DSU.
