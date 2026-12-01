# Step 00: Device Hardware Reconnaissance & Workspace Setup

## 1. Environment & Device Specifications

| Attribute | Infinix X6871 (Repo Source) | Infinix X6851B (Active Target) | Architectural Impact |
|---|---|---|---|
| **Marketing Name** | Infinix GT 20 Pro | Infinix NOTE 40 Pro / Pro 5G | Different chassis, features, and specs |
| **Model / Device** | `Infinix-X6871` / `X6871` | `Infinix-X6851B` / `X6851B-OP` | XML device feature target must be `Infinix-X6851B.xml` |
| **SoC / Platform** | MT6895 (Dimensity 8200 Ultimate) | MT6855 (Dimensity 7020) | Distinct clock tables, EAS scheduler, thermal zones |
| **GPU** | Mali-G610 MC6 | IMG PowerVR B-Series BXM-8-256 | **Do NOT apply Mali powercontable/powerscntbl XMLs**; RenderEngine is GLES Ganesh |
| **Display Modes** | 1080x2436 @ 40/60/120/144 Hz | 1080x2436 @ 60/120 Hz | **Peak refresh rate 120 Hz**, remove 144 Hz from all configs/scripts |
| **Touch Controller** | Goodix GT9916 (`adaptive-ts`) | FocalTech FT3683G (`tran-tpd`) | Gesture node `/proc/gesture_function` present; check gesture flags |
| **Stock OS Base** | Android 16 / 14 | Android 15 (`AP3A.240905.015.A2`, inc `155001`) | Reverse-engineer stock vendor/system directly from physical partitions |
| **DSU Image** | HyperOS 3 (Android 16) | HyperOS 3 (Android 16, `BP2A.250605.031.A3`) | DSU environment active, KernelSU Next 3.4.2 root active |

---

## 2. Live Partition Map in DSU

- **Active DSU System:**
  - `/` (System): `/dev/block/dm-14` (`system_gsi`)
  - `/system_ext`: `/dev/block/dm-15` (`system_ext_gsi`)
  - `/vendor`: `/dev/block/dm-16` (`vendor_gsi`)
  - `/product`: `/dev/block/dm-17` (`product_gsi`)
  - Userdata: `/dev/block/dm-56` (`userdata_gsi`)
- **Stock Android 15 Hardware Partitions (Internal Storage):**
  - Stock System: `/dev/block/mapper/system_a`
  - Stock System Ext: `/dev/block/mapper/system_ext_a`
  - Stock Vendor: `/dev/block/mapper/vendor_a` (mounted at `/mnt/stock_vendor`)
  - Stock Product: `/dev/block/mapper/product_a` (mounted at `/mnt/stock_product`)

---

## 3. Workspace Layout

- Workspace Base: `C:\Users\amv31\Downloads\HOS-Fixes-X6851B\`
- Guides: `C:\Users\amv31\Downloads\HOS-Fixes-X6851B\guides\`
- Backups: `C:\Users\amv31\Downloads\HOS-Fixes-X6851B\backups\`
- Original Repo: `C:\Users\amv31\Downloads\HOS-Fixes-X6851B\repo\`

---

## 4. Live Testing Strategy

1. **KernelSU Next Module (`hos_fixes_x6851b`):**
   - Staged under `/data/adb/modules/hos_fixes_x6851b/`
   - Overlay filesystem maps modified files over `/system`, `/vendor`, `/product`, `/system_ext`, `/odm` without modifying base read-only images.
2. **Direct Runtime Testing:**
   - Individual HAL binaries, services, and configs can be pushed to `/data/local/tmp/`, tested, bind-mounted, or launched interactively to inspect logcat and hardware behavior in real time before freezing.
3. **Reversal & Backup Invariant:**
   - Every file modified or replaced is backed up under `C:\Users\amv31\Downloads\HOS-Fixes-X6851B\backups\` before any edit.
