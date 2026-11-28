# Infinix X6871 Goodix GT9916 touchscreen (mtk-tpd) input device configuration.
# 1. Omit `device.wake = 1` (Round 22 ARM64-verified in libinputreader.so 0xb0068/0xb0110):
#    setting `device.wake = 1` sets InputDevice::mIsWaking=true, which unconditionally ORs
#    POLICY_FLAG_WAKE onto EVERY key and motion event and overrides keyboard.doNotWakeByDefault=1,
#    causing Goodix FOD EV_KEY 195 (GOTO) during AOD/Screen-Off to wake the display immediately
#    -> panel_doze_disable() -> goodix_ts_resume chip_reset synthetic KEY_UP (aborting FOD).
# 2. DT2W (EV_KEY 198 -> KEY_F26 -> WAKEUP WAKE in mtk-tpd.kl) retains POLICY_FLAG_WAKE via
#    its explicit per-key WAKE flag in mtk-tpd.kl.
# 3. Sets touch.enableForInactiveViewport=1 (with touch.wake=0 so single tap never wakes)
#    so TouchInputMapper delivers touch MotionEvents to MIUIAod's AODView/DoubleTapHelper
#    during STATE_DOZE (AOD Always On, where Goodix stays in active touch mode).
# 4. Sets keyboard.doNotWakeByDefault=1 so ONLY keys explicitly marked WAKE in mtk-tpd.kl
#    wake PowerGroup, while Goodix FOD EV_KEY 195 (GOTO) stays non-waking during DOZE/OFF
#    and reaches MiuiGxzwManager cleanly.
device.internal = 1
touch.deviceType = touchScreen
touch.enableForInactiveViewport = 1
touch.wake = 0
keyboard.doNotWakeByDefault = 1
