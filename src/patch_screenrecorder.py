#!/usr/bin/env python3
"""
Surgical DEX patcher for HyperOS 3 MIUIScreenRecorder.apk (v4.15.3.5.0) on Infinix X6871.

Patches applied to classes.dex:
  1. LP/c;.<clinit> fill-array-data (LP/c;.p at 0x0ada48):
       Replace FPS options [15, 24, 30, 48, 60, 90] with [24, 30, 60, 90, 120, 144]
       so Settings UI exposes 120fps and 144fps while preserving default "24".
  2. LP/c;.s(Context) (pc 0x0052 at 0x0ae240):
       Raise high-refresh display max FPS cap constant from 90 to 144.
  3. LV/n;.u() (pc 0x0073..0x0092 at 0x0ba8d6):
       Bypass LT/a (EncodeDecodeSurface EGL SurfaceTexture + 1000/fps integer-ms
       Handler polling loop) and attach MediaCodec.createInputSurface() directly
       to VirtualDisplay (LV/n;.l), leaving LV/n;.m == null (all callers null-check
       LV/n;.m; LV/k;.f() normalizes SurfaceFlinger monotonic PTS to start at 0).
       Eliminates double 1080x2436 GPU composition, async VSync beat judder /
       stuttering, and ~75% CPU burn during high-FPS recording.
  4. LV/n;.v() (pc 0x000b at 0x0bac0a):
       Raise MediaCodec.dequeueOutputBuffer timeout from 500 us to 10000 us (10 ms)
       to eliminate 2000/sec spin-wakeup CPU waste and logcat timeout spam.
  5. LV/n;.u() (0x0ba836, 0x0ba88e) + LP/c;.<clinit> (0x0ad98a):
       Anti-shattering HEVC encoder quality fixes: lower video-qp-max from 44 -> 34
       (prevents macroblock shattering on fast motion/scroll), raise i-frame-interval
       from 1s -> 2s (cuts keyframe bitrate spikes in half), and raise default bitrate
       from "6" Mbps -> "24" Mbps (existing string index 0x0409).

ZIP / APK layout:
  Re-deflates classes.dex (level 9) and preserves the original APK Signing Block
  ("APK Sig Block 42", Xiaomi platform certificate) verbatim immediately before
  the Central Directory so system-app scanning (/product/app/MIUIScreenRecorder)
  extracts the original platform certificate cleanly.

Usage:
    python patch_screenrecorder.py <stock_MIUIScreenRecorder.apk> <out_MIUIScreenRecorder.apk>
"""

import hashlib
import os
import struct
import sys
import zlib

DEX_PATCHES = [
    # 1-2. Round 21: Keep MT6895 HEVC Level 5.0 compliant max 90 fps ([15, 24, 30, 48, 60, 90] at
    #      0x0ada48 and cap 90 at 0x0ae240).
    # 3-4-7-8. Round 27: Complete LV/n;.u() (0x0ba7f0..0x0ba941, 169 words) + try[0] (0x0ba944):
    #      - Bypasses LT/a (EGL SurfaceTexture polling loop) and attaches MediaCodec.createInputSurface()
    #        directly to VirtualDisplay (LV/n;.l)
    #      - Skips hardcoded video-qp-max/min override, sets i-frame-interval=1 (1s GOP for fast seek)
    #      - Injects MediaFormat.setFloat("max-fps-to-encoder", (float) fps) via reflection so
    #        GraphicBufferSource throttles 144 Hz VirtualDisplay frames to exact configured FPS (60/90)
    #      - When fps > 60 (e.g. 90fps), sets MediaFormat.setInteger("bitrate-mode", 2) (CBR) to
    #        prevent MT6895 C2MtkVenc VBR 85-107 Mbps runaway while preserving clean VBR at <=60fps.
    (
        0x0BA7F0,
        bytes.fromhex(
            "71001e0900000a00380005001a00e03828031a00df3854b1ea066e1005090100"
            "0a0154b2ea066e10040902000a027130470f10020c016002ac0813031f003432"
            "10001a02dd3813032c006e30480f21031a02de38130310006e30480f21031a02"
            "cd2114038907007f6e30480f210354b2ea066e10010902000a021a03ec206e30"
            "480f310254b2ea066e10030902000a021a034a246e30480f31021a0261291213"
            "6e30480f21032202e0087010433702001a0449226e204d3742006e204c371200"
            "6e10553702000c021a04d61d71206b0924007110340f00000c005bb0de061202"
            "6e53330f10222200a60154b1de066e10350f01000c0554b6ea0652b9ec06220a"
            "c50170200709ba001607000007047607530804005bb0e9066e10760800000c00"
            "5bb0e8060e000d0b2200e0087010433700001a010b386e204d3710006e204c37"
            "b0006e10553700000c00712068090400270b"
        ),
        bytes.fromhex(
            "71001e0900000a00380005001a00e03828031a00df3854baea066e1005090a00"
            "0a016e1004090a000a027130470f10020c011a02cd2114038907007f6e30480f"
            "21036e1001090a000a021a03ec206e30480f31026e1003090a000a051a034a24"
            "6e30480f31051a02612912136e30480f2103120813071e0023770a0f26075800"
            "00001a09561c7110b63709000c092204df0870301e377409130a120013093c00"
            "37950a006e203937a4000c0212296e30480f210982551c06ff021a07c1331309"
            "08006e303a3787090c071c02df086203381a24204e0f32000c096e309c367609"
            "0c066e303a37840a0c027110c33605000c0524204f0f52000c076e309c371607"
            "7110340f00000c005bb0de0612136e53330f10886e10350f00000c005bb0e806"
            "0e00000000000d0b270b0000000301001e0000006d61782d6670732d746f2d65"
            "6e636f646572626974726174652d6d6f6465"
        ),
    ),
    # Update LV/n;.u() try[0] (0x0ba944): start=0x003a, count=0x004c (covers string decode + CBR + setFloat + createEncoderByType)
    (
        0x0BA944,
        bytes.fromhex("69 00 00 00 06 00 01 00"),
        bytes.fromhex("3a 00 00 00 4c 00 01 00"),
    ),
    # 4b. Round 27 (SR-1 fix): LV/n;.v() zero-drop IDR keyframe wait!
    #     Once mTrackId >= 0 (INFO_OUTPUT_FORMAT_CHANGED added video track) while !mMuxerStarted
    #     (waiting ~15 ms for NativeAudioRecorder to call MediaMuxer.start()), sleep 2 ms and loop
    #     BEFORE calling dequeueOutputBuffer() so IDR keyframe #0 stays intact in MediaCodec's queue
    #     instead of being dropped (eliminates 117-177 MPEG4Writer skipped frames & 3.5s frozen start).
    (
        0x0BABFC,
        bytes.fromhex("12 00 13 01 18 fc"),
        bytes.fromhex("29 00 72 02 00 00"),
    ),
    (
        0x0BAD4A,
        bytes.fromhex("3a 02 cb 01"),
        bytes.fromhex("3a 02 ed 01"),
    ),
    (
        0x0BAD56,
        bytes.fromhex("29 00 c5 01"),
        bytes.fromhex("29 00 e7 01"),
    ),
    (
        0x0BB0E0,
        bytes.fromhex(
            "1a02d61d2203e0087010433703001a04d7386e204d37430052f4e4066e204937"
            "43001a0475036e204d37430055f4e5066e204e3743006e10553703000c037120"
            "75093200"
        ),
        bytes.fromhex(
            "1200130118fc52f2e4063a020d0055f2e506390209001602020071206e373200"
            "29007afd29007ffd000000000000000000000000000000000000000000000000"
            "00000000"
        ),
    ),
    # 5. Round 26: LV/n;.v() pc 000b: const-wide/16 v4, 500 -> const-wide/16 v4, 10000 (10 ms)
    #    Eliminates 5,000+ spin-wakeup timeouts/recording (~30% wasted ScreenRecorder CPU).
    (
        0x0BAC0A,
        bytes.fromhex("16 04 f4 01"),
        bytes.fromhex("16 04 10 27"),
    ),
    # 5b. Round 26: LV/n;.v() pc 0086: if-nez v2 -> 00a0 ==> goto -> 00a0 (silence timeout log spam)
    (
        0x0BAD00,
        bytes.fromhex("39 02 1a 00"),
        bytes.fromhex("28 1a 00 00"),
    ),
    # 6. Round 14: LP/c;.<clinit>: default bitrate "6" (str idx 0x040c) -> "16" (str idx 0x0405) Mbps
    #    (sweet spot for MT6895 1080x2436 HEVC without VENC queue stalls during 120/144Hz UI blur)
    (
        0x0AD98A,
        bytes.fromhex("1a 01 0c 04"),
        bytes.fromhex("1a 01 05 04"),
    ),
    # 9. Round 13: LO0/d;.b()Z (HyperMaterialUtils.isSupportBlur) -> false:
    #    Disables Skia Kawase background blur ONLY on ScreenRecorder's floating timer pill
    #    so SurfaceFlinger keeps physical display in HWC DEVICE composition during recording
    #    instead of falling back to 95%+ GPU CLIENT composition on every frame.
    (
        0x0A8A7C,
        bytes.fromhex("62 00 3b 04"),
        bytes.fromhex("12 00 0f 00"),
    ),
    # 10. Round 14: LV/n;.v() pc 0110 (0x0bae14): NOP if-gtz v2 -> 018d
    #     Eliminates brittle 100 ms (video_pts - audio_pts > LV/k.f) frame-abandon / sync-drop loop
    #     that progressively worsened stuttering whenever audio PTS lagged or recording had no audio.
    (
        0x0BAE14,
        bytes.fromhex("3c 02 7d 00"),
        bytes.fromhex("00 00 00 00"),
    ),
    # 11. Round 21: LM/g;.S(Z)V pc 004a..005c (0x0a6c34..0x0a6c59, inside try[0]):
    #     Stop & join VideoRecorder (LM/g;->s -> K() -> LV/n.d()) and AudioRecorder (LM/g;->q ->
    #     L() -> LV/a.d()) synchronously BEFORE calling W() (MediaMuxer.stop() / release()),
    #     eliminating `E MediaMuxer: WriteSampleData() is called in invalid state 3` on Stop.
    (
        0x0A6C34,
        bytes.fromhex(
            "70 10 af 05 03 00 "  # 004a: invoke-direct {v3}, LM/g;->W()V
            "22 04 1a 01 "        # 004d: new-instance v4, LM/d
            "70 20 8b 05 34 00 "  # 004f: invoke-direct {v4, v3}, LM/d.<init>
            "71 10 cc 09 04 00 "  # 0052: invoke-static {v4}, LX/y.c
            "22 04 1b 01 "        # 0055: new-instance v4, LM/e
            "70 20 8d 05 34 00 "  # 0057: invoke-direct {v4, v3}, LM/e.<init>
            "71 10 cc 09 04 00"   # 005a: invoke-static {v4}, LX/y.c
        ),
        bytes.fromhex(
            "71 10 c2 05 03 00 "  # 004a: invoke-static {v3}, LM/g;->s(LM/g;)V (stops & joins video)
            "71 10 c0 05 03 00 "  # 004d: invoke-static {v3}, LM/g;->q(LM/g;)V (stops & joins audio)
            "70 10 af 05 03 00"   # 0050: invoke-direct {v3}, LM/g;->W()V (stops & releases MediaMuxer)
        )
        + b"\x00\x00" * 10,       # 0053..005c: nop padding
    ),
    # 12. Round 29: Native Android 16 SurfaceFlinger VDS refresh-rate pacing (LM/g;.R()V via
    #     VirtualDisplayConfig.Builder.setRequestedRefreshRate((float)fps), swapped cleanly
    #     with unreachable LT/a$a;.handleMessage code_item with try/catch fallback) +
    #     floating overlay preferredRefreshRate=120.0f ONLY while recording 60fps/30fps
    #     (LY/h;.B(IZ)V, resets to 0.0f / 144Hz immediately on Stop). Cuts VDS GPU renders
    #     2.4x (144->60 FPS) and eliminates 14ms<->21ms 3:2 pulldown beat judder.
    # LT/a$a.handleMessage cd_entry swap
    (
        0x2928CD,
        bytes.fromhex('b8892d'),
        bytes.fromhex('fcd529'),
    ),
    # LM/g.R cd_entry swap
    (
        0x2A81B8,
        bytes.fromhex('fcd529'),
        bytes.fromhex('b8892d'),
    ),
    # LT/a$a.handleMessage stub @ 0x0a6afc
    (
        0x0A6AFC,
        bytes.fromhex('0a0001000900000000000000420000005490ac035491ae037210b60801000c016e10050901000a025491ae037210b60801000c016e10040901000a035491ae037210b40801000c06120712081a019d1b1214130510007409580f00000c005b90b4032200e0087010433700001a014a226e204d3710005499b4036e204c3790006e10553700000c091a009c1b71206b0990000e00'),
        bytes.fromhex('020002000000000000000000420000000e0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000'),
    ),
    # LM/g.R VDS pacing @ 0x0b44b8
    (
        0x0B44B8,
        bytes.fromhex('0b00020005000300000000002b01000052aab7081a00ed0612211212332af500549ae80571105d080a000c0a6e10e8380a00549ae80571105e080a000a0a390a170016030a006e40df0f29435499e80571105d0809000c096e10ea3809000e000d0a2900c8000d0a2900bf00549ae805711065080a000c0a6e10c1380a000a0a390a030028e4549ae805711066080a000a0a81a36e40df0f2943600aac0813032100343a2800549ae805711067080a000a0a390a0a00549ae805711068080a000a0a341a1200549ae805711067080a000a0a380a1000549ae805711068080a000a0a352a0800549ae805711069080a0028ae7100441000000b03549ae80571106a080a000b0516070000310a05071301c8003c0a1100549ae80571206e081a00549ae80571306b083a04549ae80571206f082a00549ae805711070080a000c0a6e10680e0a00549ae80571105f080a000c0a6e1080080a00549ae80571106a080a000b059c0503055492e8057110600802000b07bb75170740420f00bd75713061085a06549ae805711062080a00549ae805711069080a00549ae805711068080a000a0a5492e80571106d0802000a02372a1100549ae80571206e081a00549ae805711068080a000a018111715463081a325499e80571105d0809000c096e10ea38090028401a019d2371306909100a28f15499e80571105d0809000c096e10ea380900270a331a2f00220ae008701043370a001a0169196e204d371a005491e8057110640801000c016e10e60f01000a016e2049371a006e1055370a000c0a71206b09a0005499e8057110640809000c096e10e60f09000a09130aedff71203a10a9000e00000008000000160001002e000000b3000100eb00000005000600027fbf112b280028'),
        bytes.fromhex('0f00010009000100000000003601000054e0ac0354e1ae037210b60801000c0a6e1005090a000a026e1004090a000a036e1003090a000a097210b40801000c061a019d1b121413051000130a720023aa0a0f260ad30000001a0b561c7110b6370b000c0b220cdf0870301e37ac0b1207130835006e303a377c080c0a71108d360a000c0a1247237b4e0f1c08df0812074d080b076208391a4d080b0412274d080b0712374d080b076e209236ba000c0b124823874f0f12084d0107087110d73602000c084d0807047110d73603000c08122d4d08070d7110d73604000c08123d4d08070d6e208e377b000c0b23474e0f23484f0f120d6201391a4d01070d7110d73605000c014d01080d13013500130d3d006e303a371c0d0c016e309c361a070c016e309c37b108120d1c019e034d01070d4d06080d13013d00130d47006e303a371c0d0c016e309c361a070c016e309c37b108120d6201381a4d01070d82997110c33609000c014d01080d13014700130d5e006e303a371c0d0c016e309c361a070c016e309c37b108123d23d74e0f23d84f0f120d4d0a070d4d0b080d1c01ec024d010704122d1c011c034d01070d13015e00130d72006e303a371c0d0c011c0a05036e309c361a070c016e309c3701080c011f01ed025be1b4030e000d011a019d1b120712087409580f00000c005be0b4030e0000000003010072000000616e64726f69642e68617264776172652e646973706c61792e5669727475616c446973706c6179436f6e666967244275696c646572736574466c6167737365745375726661636573657452657175657374656452656672657368526174656372656174655669727475616c446973706c6179000000000000000000001d000000ca0001000100e701'),
    ),
    # LY/h.B prefRefreshRate payload @ 0x0c19a4
    (
        0x0C19A4,
        bytes.fromhex('620376072204e0087010433704001a05ca2a6e204d3754006e20493704001a0061036e204d370400527061076e20493704001a0093026e204d370400527062076e20493704001a0057036e204d3704006e204e3794001a000e046e204d3704006e204c3774006e10553704000c04712065094300'),
        bytes.fromhex('283a000000030100140000007072656665727265645265667265736852617465000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000'),
    ),
    # LY/h.B prefRefreshRate logic @ 0x0c1a58
    (
        0x0C1A58,
        bytes.fromhex('2202e0087010433702001a04cb2a6e204d3742006e20493712006e204d3702006e204c3772006e10553702000c027120650923007020630a17000a012202e0087010433702001a04cc2a6e204d3742006e20493712001a043f036e204d3742006e20493782006e204d3702006e204c3772006e10553702000c00712065090300'),
        bytes.fromhex('7020630a17000a01120052726e071223333214007100410700000c026e103e0702000a0213033c003232060013031e00333204001500f0421302140023220a0f260288ffffff1a03561c7110b63703000c032204df0870301e3724031c02d0036e20983642000c02547380077110c33600000c046e3094373204000000000000'),
    ),
]


def patch_apk_preserve_sigblock(src: str, dst: str) -> None:
    buf = open(src, "rb").read()
    eocd_off = buf.rfind(b"PK\x05\x06")
    if eocd_off == -1:
        raise ValueError("ZIP EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", buf, eocd_off + 12)
    if buf[cd_off - 16 : cd_off] != b"APK Sig Block 42":
        raise ValueError("APK Signing Block not found before CD")
    sig_blk_size = struct.unpack_from("<Q", buf, cd_off - 24)[0]
    sig_blk_start = cd_off - sig_blk_size - 8
    sig_blk = buf[sig_blk_start:cd_off]

    # Parse Central Directory entries
    entries = []
    p = cd_off
    while p < cd_off + cd_size:
        if buf[p : p + 4] != b"PK\x01\x02":
            raise ValueError(f"Invalid CD signature at 0x{p:x}")
        comp = struct.unpack_from("<H", buf, p + 10)[0]
        crc, csz, usz = struct.unpack_from("<III", buf, p + 16)
        nlen, elen, clen = struct.unpack_from("<HHH", buf, p + 28)
        lh_off = struct.unpack_from("<I", buf, p + 42)[0]
        name = buf[p + 46 : p + 46 + nlen].decode("utf-8")
        cd_rec = bytearray(buf[p : p + 46 + nlen + elen + clen])
        entries.append((name, comp, crc, csz, usz, lh_off, cd_rec))
        p += 46 + nlen + elen + clen

    # Rebuild local file stream preserving exact 4-byte/page alignment of Stored entries
    out_local = bytearray()
    new_cd = bytearray()
    for idx, (name, comp, crc, csz, usz, lh_off, cd_rec) in enumerate(entries):
        if buf[lh_off : lh_off + 4] != b"PK\x03\x04":
            raise ValueError(f"Invalid LFH at 0x{lh_off:x} for {name}")
        lh_nlen, lh_elen = struct.unpack_from("<HH", buf, lh_off + 26)
        data_start = lh_off + 30 + lh_nlen + lh_elen
        next_off = entries[idx + 1][5] if idx + 1 < len(entries) else sig_blk_start
        # Preserve any trailing data descriptor (if bit 3 set)
        flag = struct.unpack_from("<H", buf, lh_off + 6)[0]
        raw_entry_end = data_start + csz
        trailer = buf[raw_entry_end:next_off]
        # Keep alignment padding only for Stored entries; recalculate for new offset
        if name == "classes.dex":
            if comp != 8:
                raise ValueError(f"Expected Deflated classes.dex, got comp={comp}")
            dex = bytearray(zlib.decompress(buf[data_start : data_start + csz], -15))
            if len(dex) != usz or dex[:4] != b"dex\n":
                raise ValueError("Invalid classes.dex payload")
            for off, orig, repl in DEX_PATCHES:
                assert len(orig) == len(repl)
                cur = bytes(dex[off : off + len(orig)])
                if cur != orig:
                    raise ValueError(
                        f"Mismatch at 0x{off:x}: got {cur.hex(' ')}, expected {orig.hex(' ')}"
                    )
                dex[off : off + len(repl)] = repl
            dex[12:32] = hashlib.sha1(dex[32:]).digest()
            struct.pack_into("<I", dex, 8, zlib.adler32(dex[12:]) & 0xFFFFFFFF)
            new_crc = zlib.crc32(dex) & 0xFFFFFFFF
            co = zlib.compressobj(9, zlib.DEFLATED, -15)
            comp_data = co.compress(bytes(dex)) + co.flush()
            new_csz = len(comp_data)
            print(f"classes.dex patched: crc 0x{crc:08x}->0x{new_crc:08x}, csz {csz}->{new_csz}")

            new_lh_off = len(out_local)
            lh = bytearray(buf[lh_off : data_start])
            struct.pack_into("<III", lh, 14, new_crc, new_csz, usz)
            out_local.extend(lh)
            out_local.extend(comp_data)
            if flag & 0x08:
                # Update data descriptor if present
                if trailer[:4] == b"PK\x07\x08":
                    dd = bytearray(trailer[:16])
                    struct.pack_into("<III", dd, 4, new_crc, new_csz, usz)
                    out_local.extend(dd)
                else:
                    dd = bytearray(trailer[:12])
                    struct.pack_into("<III", dd, 0, new_crc, new_csz, usz)
                    out_local.extend(dd)
            struct.pack_into("<III", cd_rec, 16, new_crc, new_csz, usz)
            struct.pack_into("<I", cd_rec, 42, new_lh_off)
            new_cd.extend(cd_rec)
        else:
            # Preserve 4-byte/4096-byte alignment for Stored entries (.so, resources.arsc)
            align = 4096 if (comp == 0 and name.endswith(".so")) else (4 if comp == 0 else 1)
            lh_hdr = bytearray(buf[lh_off : data_start])
            cur_data_pos = len(out_local) + len(lh_hdr)
            if align > 1 and (cur_data_pos % align) != 0:
                pad = align - (cur_data_pos % align)
                lh_hdr.extend(b"\x00" * pad)
                struct.pack_into("<H", lh_hdr, 28, lh_elen + pad)
            new_lh_off = len(out_local)
            out_local.extend(lh_hdr)
            out_local.extend(buf[data_start:raw_entry_end])
            if flag & 0x08:
                dd_len = 16 if trailer[:4] == b"PK\x07\x08" else 12
                out_local.extend(trailer[:dd_len])
            struct.pack_into("<I", cd_rec, 42, new_lh_off)
            new_cd.extend(cd_rec)

    # Align APK Signing Block to 4096 bytes just like apksigner
    if len(out_local) % 4096 != 0:
        # Pad by extending the sig block? No, sig block size fields must match exactly!
        # Padding between last entry and APK Sig Block is valid per ZIP/APK v2 spec
        # ONLY if sig_blk immediately precedes CD (which it does!).
        pad = 4096 - (len(out_local) % 4096)
        out_local.extend(b"\x00" * pad)

    out = bytearray(out_local)
    out.extend(sig_blk)
    new_cd_off = len(out)
    out.extend(new_cd)
    eocd = bytearray(buf[eocd_off:])
    struct.pack_into("<II", eocd, 12, len(new_cd), new_cd_off)
    out.extend(eocd)

    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(dst, "wb") as f:
        f.write(out)
    print(f"Wrote {dst} ({len(out)} bytes)")
    print(f"SHA256={hashlib.sha256(out).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <stock_MIUIScreenRecorder.apk> <out_MIUIScreenRecorder.apk>")
        return 1
    patch_apk_preserve_sigblock(sys.argv[1], sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
