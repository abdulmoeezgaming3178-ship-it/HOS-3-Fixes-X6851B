# SPMT Calibration Bypass Patch for Infinix Note 40 Pro (X6851B)

## When to use this patch:
- If your optical fingerprint works normally on your stock ROM: DO NOT USE THIS.
- If your optical fingerprint sensor is broken / uncalibrated on stock ROM:
  - Symptoms: Logcat shows:
    `[GF_HAL][SZFingerprintCore]: [prepareEnrollRequest] spmt is not pass, please to do the process of spmt`
    `the optic fp is not calibrated yet`
    `persist.vendor.sys.fp.goodix.spmt.flag=FAIL`
    Fingerprint enrollment immediately aborts with error 1009 / GF_ERROR_CANCELED (0x400).
  - Solution: Replace `/data/DNA/DNA_hos3/vendor/lib64/libgf_hal.so` with `optional_spmt_bypass/libgf_hal.so`.
