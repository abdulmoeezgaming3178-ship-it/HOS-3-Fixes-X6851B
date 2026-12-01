# Step 03: MiCharge, TouchFeature HALs, and Battery Optimization

## 1. Subsystems Covered

### 1.1 MiCharge HAL Bridge (`IMiCharge/default`)
- **Binary:** `vendor.xiaomi.hardware.micharge-service`
- **Interface:** `vendor.xiaomi.hardware.micharge.IMiCharge/default`
- **Hardware Integration:**
  - Fast charge negotiation: `/sys/devices/platform/charger/chgspeed_ctl` ("1:3" tier)
  - Pump Express monitoring: `/sys/devices/platform/charger/Pump_Express`
  - Dual-node hardware bypass charging:
    `/sys/devices/platform/charger/bypass_charger` & `/sys/devices/platform/charger/tran_aichg_disable_charger`
  - Live decimal battery percentage: `/sys/devices/platform/charger/charge_decimal_level`
- **Live Status:** Registered in ServiceManager (slot 347) and actively polling hardware charger sysfs nodes.

### 1.2 TouchFeature HAL Bridge (`ITouchFeature/default`)
- **Binary:** `vendor.xiaomi.hw.touchfeature-service`
- **Interface:** `vendor.xiaomi.hw.touchfeature.ITouchFeature/default`
- **Hardware Integration:**
  - Intercepts HyperOS double-tap to wake commands (`TOUCH_DOUBLETAP_MODE 14`) and writes `"cc1"` to `/proc/gesture_function`.
  - Interfaces with FocalTech FT3683G (`tran-tpd`) gesture handler.
- **Live Status:** Registered in ServiceManager (slot 348) and actively serving framework clients.

### 1.3 Background Debug Loggers Disarmed
- Stopped battery-draining MediaTek and HyperOS telemetry daemons:
  - `emdlogger`
  - `mobile_log_d`
  - `netdiag`
  - `connsyslogger`
  - `misight`
  - `traced` / `traced_probes`
- Prevents constant background disk writes and CPU wakeups.

---

## 2. KernelSU Next Live Staging Module

- **Module ID:** `hos_fixes_x6851b`
- **Path:** `/data/adb/modules/hos_fixes_x6851b/`
- **Files Staged:**
  - `module.prop`: Module definition and metadata
  - `system.prop`: Auto-enforcing `ro.vendor.fps.switch.default=true` and HWUI flags
  - `service.sh`: Post-boot initialization, 120Hz lock, gesture arming, logger termination, and daemon supervision
  - `system/product/etc/device_features/Infinix-X6851B.xml`: 120Hz native refresh rate profile
  - `system/vendor/bin/hw/*`: `vendor.xiaomi.hardware.micharge-service`, `vendor.xiaomi.hw.touchfeature-service`
  - `system/vendor/etc/init/*`: init.rc configs
  - `system/vendor/etc/vintf/manifest/*`: VINTF declarations
- **Status:** **ACTIVE AND VERIFIED WORKING LIVE**.
