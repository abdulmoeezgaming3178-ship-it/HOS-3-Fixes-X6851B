# Step 04: Main System Handshake & ROM Kitchen Staging

## 1. Context & Architecture
- **DSU Live Test Verification:**
  - 120Hz display refresh rate confirmed functional on Novatek NT37703A panel via SurfaceFlinger (mode 0, 8333333 ns vsync cadence).
  - `vendor.xiaomi.hardware.micharge-service` and `vendor.xiaomi.hw.touchfeature-service` verified connecting and registering on Android 16 ServiceManager.
  - Background debug loggers identified and silenced.
  - Modules removed per chef's instruction: all modifications are to be integrated directly via the ROM kitchen on the main system.
- **Main System Reboot:**
  - Device rebooted from DSU into the main stock system where the ROM kitchen / unpacked image worktree is located.
  - Awaiting ADB reconnection on main stock system.

## 2. Next Actions on Main System
1. Detect ADB reconnection on main system.
2. Locate ROM kitchen workspace on main system (e.g. `/data/DNA/`, internal storage, or RomTools project).
3. Apply verified fixes directly into the ROM project files:
   - `product/etc/device_features/Infinix-X6851B.xml`
   - Native HAL binaries and service rc configs
   - Telephony / Camera / Audio patches adjusted for X6851B
4. Repack target partition images cleanly with zero stray files and proper SELinux contexts.
