#!/usr/bin/env python3
"""
Surgical patcher for Infinix X6871 MT6895 PowerHAL XML configs
(/vendor/etc/powercontable.xml and /vendor/etc/powerscntbl.xml).

Stock X6871 libpowerhal.so (_Z14get_decode_bufPKc @ 0x62640) stores these XMLs
as base64 with +0x21 added to every byte.

Root causes fixed (verified from live6 + live uclamp probe + decoded XMLs):
  1. powercontable.xml sets <DefaultValue>0</DefaultValue> for top-app/foreground
     cpu.uclamp.min and cpu.uclamp.latency_sensitive, and 100 for background/sysbg
     cpu.uclamp.max. Every app launch / scroll boost release therefore wipes
     init.cgroup.rc + x6871.optimize.rc EAS floors (15/1, 5/1, max 15/20) back to 0!
     Setting DefaultValue to match our tuned EAS floors lets PowerHAL boost above
     them on demand and cleanly restore our floors instead of 0.
  2. powerscntbl.xml ACT_SWITCH / PACK_SWITCH / LAUNCH / EXT_LAUNCH lack any GPU
     frequency floor, so HyperOS 3 parallel animations + PassBlur start cold at
     GPU OPP 41 (219 MHz) and drop GPU frames while GED ramps up. Adding a moderate
     GPU floor (OPP 20 = ~535 MHz, matching stock MTKPOWER_HINT_IN_LAUNCHER) plus
     GED DVFS margin 50 eliminates cold-ramp stutter without pinning 950 MHz / 101C.
  3. powerscntbl.xml MTKPOWER_HINT_UX_MOVE_SCROLLING artificially caps cluster 1
     (A78 big cores) to 2.4 GHz during touch drags; removing that cap prevents
     big-core throttling during heavy 144 Hz parallel gesture drags.
"""
import base64
import hashlib
import os
import re
import sys


def decode_mtk_xml(raw: bytes) -> str:
    b64 = bytes((b - 0x21) & 0xFF for b in raw)
    return base64.b64decode(b64).decode("utf-8")


def encode_mtk_xml(text: str) -> bytes:
    b64 = base64.b64encode(text.encode("utf-8"))
    return bytes((b + 0x21) & 0xFF for b in b64)


def replace_cmd_default(xml: str, cmd_name: str, old_val: str, new_val: str) -> str:
    pat = re.compile(
        rf'(<CMD name="{re.escape(cmd_name)}"[^>]*>(?:(?!</CMD>).)*?<DefaultValue>){re.escape(old_val)}(</DefaultValue>(?:(?!</CMD>).)*?</CMD>)',
        re.S,
    )
    new_xml, n = pat.subn(rf"\g<1>{new_val}\g<2>", xml, count=1)
    if n != 1:
        already = re.search(rf'<CMD name="{re.escape(cmd_name)}"[^>]*>(?:(?!</CMD>).)*?<DefaultValue>{re.escape(new_val)}</DefaultValue>', xml, re.S)
        if already:
            print(f"  [powercontable] {cmd_name}: already {new_val}, skipping")
            return xml
        raise ValueError(f"Failed to patch {cmd_name} DefaultValue {old_val}->{new_val} (matched {n})")
    print(f"  [powercontable] {cmd_name}: DefaultValue {old_val} -> {new_val}")
    return new_xml


def patch_powercontable(src: str, dst: str) -> None:
    xml = decode_mtk_xml(open(src, "rb").read())
    for cmd, old_v, new_v in [
        ("PERF_RES_SCHED_PREFER_IDLE_TA", "0", "1"),
        ("PERF_RES_SCHED_PREFER_IDLE_FG", "0", "1"),
        ("PERF_RES_SCHED_UCLAMP_MIN_TA", "0", "15"),
        ("PERF_RES_SCHED_UCLAMP_MIN_FG", "0", "5"),
        ("PERF_RES_SCHED_UCLAMP_MAX_BG", "100", "15"),
        ("PERF_RES_SCHED_UCLAMP_MAX_SYSBG", "100", "20"),
    ]:
        xml = replace_cmd_default(xml, cmd, old_v, new_v)
    enc = encode_mtk_xml(xml)
    assert decode_mtk_xml(enc) == xml, "Round-trip decode mismatch!"
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    open(dst, "wb").write(enc)
    print(f"Wrote {dst} ({len(enc)} bytes, sha256={hashlib.sha256(enc).hexdigest()[:16]})")


def add_scenario_cmds(xml: str, scen: str, extra_lines: str) -> str:
    pat = re.compile(rf'(<scenario powerhint="{re.escape(scen)}">.*?)(    </scenario>)', re.S)
    m = pat.search(xml)
    if not m:
        raise ValueError(f"Scenario {scen} not found")
    if "PERF_RES_GPU_FREQ_MIN" in m.group(1):
        print(f"  [powerscntbl] {scen}: already has GPU_FREQ_MIN, skipping")
        return xml
    new_xml = xml[: m.start(2)] + extra_lines + xml[m.start(2) :]
    print(f"  [powerscntbl] {scen}: injected GPU floor + GED margin")
    return new_xml


def patch_powerscntbl(src: str, dst: str) -> None:
    xml = decode_mtk_xml(open(src, "rb").read())
    gpu_boost = (
        '        <data cmd="PERF_RES_GPU_FREQ_MIN" param1="20"></data>\n'
        '        <data cmd="PERF_RES_GPU_GED_TIMER_BASE_DVFS_MARGIN" param1="50"></data>\n'
        '        <data cmd="PERF_RES_SCHED_PREFER_IDLE_TA" param1="1"></data>\n'
    )
    for scen in [
        "MTKPOWER_HINT_ACT_SWITCH",
        "MTKPOWER_HINT_PACK_SWITCH",
        "LAUNCH",
        "MTKPOWER_HINT_EXT_LAUNCH",
        "MTKPOWER_HINT_WHITELIST_LAUNCH",
        "MTKPOWER_HINT_WHITELIST_ACT_SWITCH",
        "MTKPOWER_HINT_APP_ROTATE",
    ]:
        xml = add_scenario_cmds(xml, scen, gpu_boost)

    # Round 28: Add moderate GPU floor (OPP 22 = 504 MHz @ 0.59375V, +106mV over idle) + GED margin 50
    # to UX scroll / shade-drag hints so Mali doesn't stay cold at 219 MHz (OPP 41) during 144 Hz
    # Control Center / Notification Shade PassBlur and list flings.
    ux_gpu_boost = (
        '        <data cmd="PERF_RES_GPU_FREQ_MIN" param1="22"></data>\n'
        '        <data cmd="PERF_RES_GPU_GED_TIMER_BASE_DVFS_MARGIN" param1="50"></data>\n'
    )
    for scen in [
        "MTKPOWER_HINT_UX_MOVE_SCROLLING",
        "MTKPOWER_HINT_UX_SCROLLING",
    ]:
        xml = add_scenario_cmds(xml, scen, ux_gpu_boost)

    # Remove artificial 2.4 GHz big-core cap during UX touch move scrolling
    cap_line = '        <data cmd="PERF_RES_CPUFREQ_MAX_CLUSTER_1" param1="2400000"></data>\n'
    if cap_line in xml:
        xml = xml.replace(cap_line, "", 1)
        print("  [powerscntbl] MTKPOWER_HINT_UX_MOVE_SCROLLING: removed 2.4 GHz cluster-1 ceiling")
    else:
        print("  [powerscntbl] MTKPOWER_HINT_UX_MOVE_SCROLLING: cluster-1 cap already removed")

    # Round 27: Lower MTKPOWER_HINT_LAUNCHER_ANIMA GPU min OPP from 0 (950 MHz @ 0.7375V) to
    # OPP 12 (721 MHz @ 0.6500V per /proc/gpufreqv2/stack_working_opp_table) to prevent thermal
    # runaway past Mali g_ttj (95C) during rapid launcher animations while keeping strong headroom.
    anima_pat = re.compile(
        r'(<scenario powerhint="MTKPOWER_HINT_LAUNCHER_ANIMA">.*?<data cmd="PERF_RES_GPU_FREQ_MIN" param1=")0(")',
        re.S,
    )
    xml, n_anima = anima_pat.subn(r"\g<1>12\g<2>", xml, count=1)
    if n_anima == 1:
        print("  [powerscntbl] MTKPOWER_HINT_LAUNCHER_ANIMA: PERF_RES_GPU_FREQ_MIN OPP 0 (950MHz) -> 12 (721MHz)")
    elif re.search(r'<scenario powerhint="MTKPOWER_HINT_LAUNCHER_ANIMA">.*?<data cmd="PERF_RES_GPU_FREQ_MIN" param1="12"', xml, re.S):
        print("  [powerscntbl] MTKPOWER_HINT_LAUNCHER_ANIMA: PERF_RES_GPU_FREQ_MIN already 12, skipping")
    else:
        raise ValueError(f"Expected MTKPOWER_HINT_LAUNCHER_ANIMA GPU_FREQ_MIN=0/12, matched {n_anima}")

    enc = encode_mtk_xml(xml)
    assert decode_mtk_xml(enc) == xml, "Round-trip decode mismatch!"
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    open(dst, "wb").write(enc)
    print(f"Wrote {dst} ({len(enc)} bytes, sha256={hashlib.sha256(enc).hexdigest()[:16]})")


def main() -> int:
    if len(sys.argv) != 5:
        print(f"Usage: {sys.argv[0]} <stock_powercontable.xml> <out_powercontable.xml> <stock_powerscntbl.xml> <out_powerscntbl.xml>")
        return 1
    patch_powercontable(sys.argv[1], sys.argv[2])
    patch_powerscntbl(sys.argv[3], sys.argv[4])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
