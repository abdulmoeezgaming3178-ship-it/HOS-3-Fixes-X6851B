# Step 02: 120Hz Native Refresh Rate Calibration & Live Verification

## 1. Problem Analysis
- Stock XML (`Infinix-X6851B.xml`) had:
  - `defaultFps = 60`
  - `support_max_fps = 144` (invalid for Novatek NT37703A panel which only supports modes `0: 120Hz` and `1: 60Hz`).
  - `smart_fps_value = 120`
  - Missing `is_aod_normal_brightness` and `is_video_screen` flags.
- Because `support_max_fps` was declared as 144, DisplayModeDirector and SurfaceFlinger were clamped to 60Hz.

## 2. Changes Applied
1. In `Infinix-X6851B.xml`:
   - Updated `defaultFps` to `120`.
   - Removed invalid `support_max_fps` entry.
   - Added `is_aod_normal_brightness = true` and `is_video_screen = true`.
2. In System Properties:
   - Enforced `ro.vendor.fps.switch.default = true`.
3. Settings:
   - Configured `Settings.Secure.miui_refresh_rate = 120`.
   - Configured `Settings.System.peak_refresh_rate = 120.0`.
   - Configured `Settings.System.min_refresh_rate = 120.0`.

## 3. Live Verification
- **SurfaceFlinger Active Mode:**
  ```text
  activeMode={id=0, hwcId=0, resolution=1080x2436, vsyncRate=120.00 Hz}
  activeModeId=0
  mDisplayModePtr={id=0, hwcId=0, resolution=1080x2436, vsyncRate=120.00 Hz}
  ```
- **Vsync Period:**
  ```text
  8333333 ns (exact 120.00 Hz cadence)
  ```
- **Status:** **VERIFIED WORKING LIVE**.
