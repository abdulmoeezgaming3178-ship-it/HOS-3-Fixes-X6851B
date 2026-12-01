import base64
import hashlib
import os
import re
import subprocess

RE = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\work\re_fixes"
REPO = r"c:\Users\amv31\Downloads\HOS-Fixes-X6851B\repo"

def decode_mtk_xml(raw: bytes) -> str:
    b64 = bytes((b - 0x21) & 0xFF for b in raw)
    return base64.b64decode(b64).decode("utf-8")

def encode_mtk_xml(text: str) -> bytes:
    b64 = base64.b64encode(text.encode("utf-8"))
    return bytes((b + 0x21) & 0xFF for b in b64)

# 1. Patch X6851B powercontable.xml (EAS floor defaults TA=15/1, FG=5/1, BG=15, SYSBG=20)
xml_pc = decode_mtk_xml(open(RE + r"\powercontable.xml.stock", "rb").read())
for cmd, old_v, new_v in [
    ("PERF_RES_SCHED_PREFER_IDLE_TA", "0", "1"),
    ("PERF_RES_SCHED_PREFER_IDLE_FG", "0", "1"),
    ("PERF_RES_SCHED_UCLAMP_MIN_TA", "0", "15"),
    ("PERF_RES_SCHED_UCLAMP_MIN_FG", "0", "5"),
    ("PERF_RES_SCHED_UCLAMP_MAX_BG", "100", "15"),
    ("PERF_RES_SCHED_UCLAMP_MAX_SYSBG", "100", "20"),
]:
    pat = re.compile(
        rf'(<CMD name="{re.escape(cmd)}"[^>]*>(?:(?!</CMD>).)*?<DefaultValue>){re.escape(old_v)}(</DefaultValue>(?:(?!</CMD>).)*?</CMD>)',
        re.S,
    )
    xml_pc, n = pat.subn(rf"\g<1>{new_v}\g<2>", xml_pc, count=1)
    assert n == 1, f"Failed {cmd}"
    print(f"  [powercontable X6851B] {cmd}: {old_v} -> {new_v}")

enc_pc = encode_mtk_xml(xml_pc)
open(RE + r"\powercontable.xml", "wb").write(enc_pc)
print(f"[+] Wrote X6851B powercontable.xml ({len(enc_pc)} B, sha256={hashlib.sha256(enc_pc).hexdigest()[:16]})")

# 2. Patch X6851B powerscntbl.xml for MT6855 + PowerVR BXM-8-256 (37 OPPs: 0=950MHz, 16=780MHz, 20=720MHz, 26=615MHz, 30=525MHz, 36=390MHz)
xml_ps = decode_mtk_xml(open(RE + r"\powerscntbl.xml.stock", "rb").read())

# 2a. Remove thermal throttle ceilings (1.6 GHz / 2.0 GHz) inside MTKPOWER_HINT_PACK_SWITCH
for bad in [
    '        <data cmd="PERF_RES_CPUFREQ_MAX_THERMAL_CLUSTER_0" param1="1600000"></data>\n',
    '        <data cmd="PERF_RES_CPUFREQ_MAX_THERMAL_CLUSTER_1" param1="2000000"></data>\n',
]:
    if bad in xml_ps:
        xml_ps = xml_ps.replace(bad, "", 1)
        print("  [powerscntbl X6851B] Removed PACK_SWITCH thermal cap:", bad.strip())

# 2b. Lower ACT_SWITCH / PACK_SWITCH / START_ACTIVITY_INNER GPU_FREQ_MIN from OPP 0 (950 MHz @ 1157mW) to OPP 16 (780 MHz @ 792mW)
for scen in ["MTKPOWER_HINT_ACT_SWITCH", "MTKPOWER_HINT_PACK_SWITCH", "MTKPOWER_HINT_START_ACTIVITY_INNER"]:
    pat = re.compile(rf'(<scenario powerhint="{scen}">.*?<data cmd="PERF_RES_GPU_FREQ_MIN" param1=")0(")', re.S)
    xml_ps, n = pat.subn(r"\g<1>16\g<2>", xml_ps, count=1)
    if n:
        print(f"  [powerscntbl X6851B] {scen}: GPU_FREQ_MIN OPP 0 (950MHz) -> OPP 16 (780MHz)")

# 2c. Inject PowerVR GPU floor OPP 20 (720 MHz) + GED margin 50 + PREFER_IDLE_TA=1 into launch/switch/anima scenarios lacking GPU floor
gpu_launch = (
    '        <data cmd="PERF_RES_GPU_FREQ_MIN" param1="20"></data>\n'
    '        <data cmd="PERF_RES_GPU_GED_TIMER_BASE_DVFS_MARGIN" param1="50"></data>\n'
    '        <data cmd="PERF_RES_SCHED_PREFER_IDLE_TA" param1="1"></data>\n'
)
for scen in [
    "LAUNCH",
    "MTKPOWER_HINT_EXT_LAUNCH",
    "MTKPOWER_HINT_WHITELIST_LAUNCH",
    "MTKPOWER_HINT_WHITELIST_ACT_SWITCH",
    "MTKPOWER_HINT_LAUNCHER_ANIMA",
    "MTKPOWER_HINT_REMOTE_ANIMA",
]:
    pat = re.compile(rf'(<scenario powerhint="{re.escape(scen)}">.*?)(    *</scenario>)', re.S)
    m = pat.search(xml_ps)
    if m and "PERF_RES_GPU_FREQ_MIN" not in m.group(1):
        xml_ps = xml_ps[:m.start(2)] + gpu_launch + xml_ps[m.start(2):]
        print(f"  [powerscntbl X6851B] {scen}: added PowerVR OPP 20 (720MHz) + GED margin 50")

# 2d. Inject moderate PowerVR GPU floor OPP 26 (615 MHz @ 509mW) + GED margin 50 into UX scroll & INTERACTION
gpu_scroll = (
    '        <data cmd="PERF_RES_GPU_FREQ_MIN" param1="26"></data>\n'
    '        <data cmd="PERF_RES_GPU_GED_TIMER_BASE_DVFS_MARGIN" param1="50"></data>\n'
)
for scen in ["MTKPOWER_HINT_UX_SCROLLING", "MTKPOWER_HINT_UX_MOVE_SCROLLING", "INTERACTION"]:
    pat = re.compile(rf'(<scenario powerhint="{re.escape(scen)}">.*?)(    *</scenario>)', re.S)
    m = pat.search(xml_ps)
    if m and "PERF_RES_GPU_FREQ_MIN" not in m.group(1):
        xml_ps = xml_ps[:m.start(2)] + gpu_scroll + xml_ps[m.start(2):]
        print(f"  [powerscntbl X6851B] {scen}: added PowerVR OPP 26 (615MHz) + GED margin 50")

enc_ps = encode_mtk_xml(xml_ps)
open(RE + r"\powerscntbl.xml", "wb").write(enc_ps)
print(f"[+] Wrote X6851B powerscntbl.xml ({len(enc_ps)} B, sha256={hashlib.sha256(enc_ps).hexdigest()[:16]})")

# 3. Pull & patch X6851B PlaybackVolAna_AudioParam.xml (speaker_pga 10 -> 8 = +2 dB 0dB unity gain)
subprocess.check_call(["adb", "pull", "/vendor/etc/audio_param/PlaybackVolAna_AudioParam.xml", RE + r"\PlaybackVolAna_AudioParam.xml.stock"])
ana = open(RE + r"\PlaybackVolAna_AudioParam.xml.stock", "r", encoding="utf-8").read()
ana_patched = ana.replace('<Param name="speaker_pga" value="10"/>', '<Param name="speaker_pga" value="8"/>')
assert ana_patched != ana, "speaker_pga=10 not found"
open(RE + r"\PlaybackVolAna_AudioParam.xml", "wb").write(ana_patched.replace("\r\n", "\n").encode("utf-8"))
print(f"[+] Patched X6851B PlaybackVolAna_AudioParam.xml (speaker_pga 10 -> 8, +2 dB hardware analog gain)")
