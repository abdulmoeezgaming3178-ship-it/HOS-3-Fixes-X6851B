#!/usr/bin/env python3
"""
Deterministic "Newbies HyperOS" bootanimation.zip builder for HyperOS 3 (OS3.0.6.0.WMFMIXM).

Replaces the stock "Xiaomi HyperOS" center logo inside product/media/bootanimation.zip
with "Newbies HyperOS" using the exact MiSansLatinVF "Newbies" + stock "Hyper" + stock "OS"
cubic Bezier outlines from Settings.apk (patch_settings.py), rendered via non-zero winding
analytic-X / 8x-vertical supersampled rasterization:
  - Canvas: exact stock 1220x2712 8-bit RGB, pure black #000000 background.
  - Colors: exact stock #FFFFFF ("Newbies Hyper") and #2655FF ("OS"), preserving stock iCCP/pHYs.
  - Bottom loading animation: exact 3 animated dots (scanlines y=2556..2567) preserved verbatim
    across all 5 stock frames (part0/1.png .. part0/5.png).
  - Archive: exact stock desc.txt ("1220 2712 5\\r\\np 0 5 part0\\r\\n\\r\\n") and ZIP_STORED
    (comp=0) entries required by Android libbootanimation.so.

Usage:
    python patch_bootanimation.py <stock_bootanimation.zip> <stock_Settings.apk> <out_bootanimation.zip>
"""

import hashlib
import math
import os
import re
import struct
import sys
import zipfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import patch_settings as ps

# Stock measured colors from product/media/bootanimation.zip part0/1.png
COLOR_WHITE = (255, 255, 255)
COLOR_HYPER_BLUE = (38, 85, 255)  # #2655FF

# Target logo geometry on 1220x2712 canvas (stock "Xiaomi HyperOS": x=[146,1074], cap_center_y=1283.5)
TARGET_LOGO_WIDTH = 956.0     # 132 px symmetrical margins on 1220-wide canvas
TARGET_CAP_CENTER_Y = 1283.5  # matches stock 'H' cap-box vertical center (1238+1329)/2
CANONICAL_CAP_CENTER_Y = (22.6 + 365.4) / 2.0  # 194.0 in 3471x492 space
SS_Y = 8                      # 8x vertical supersampling + exact analytic horizontal coverage


# ---------------------------------------------------------------------------
# Pure-stdlib PNG Decode / Encode
# ---------------------------------------------------------------------------

def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_rgb(data: bytes):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG signature")
    pos = 8
    ihdr = None
    idat = bytearray()
    extra_chunks = []
    while pos < len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        cdata = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", cdata)
        elif ctype == b"IDAT":
            idat.extend(cdata)
        elif ctype in (b"iCCP", b"pHYs"):
            extra_chunks.append((ctype, cdata))
    w, h, bd, ct, comp, flt, interlace = ihdr
    if bd != 8 or ct != 2 or interlace != 0:
        raise ValueError(f"Expected 8-bit non-interlaced RGB PNG, got bd={bd} ct={ct} interlace={interlace}")
    bpp = 3
    stride = w * bpp
    raw = zlib.decompress(bytes(idat))
    if len(raw) != h * (stride + 1):
        raise ValueError(f"Unexpected decompressed PNG size: {len(raw)}")
    rows = []
    prev = bytearray(stride)
    idx = 0
    for _ in range(h):
        ftype = raw[idx]
        idx += 1
        row = bytearray(raw[idx : idx + stride])
        idx += stride
        if ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth(a, b, c)) & 0xFF
        elif ftype != 0:
            raise ValueError(f"Unknown PNG filter type {ftype}")
        rows.append(row)
        prev = row
    return w, h, rows, extra_chunks


def _png_chunk(ctype: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(ctype)
    crc = zlib.crc32(data, crc) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)


def encode_png_rgb(w: int, h: int, rows: list, extra_chunks: list) -> bytes:
    out = bytearray(b"\x89PNG\r\n\x1a\n")
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    out.extend(_png_chunk(b"IHDR", ihdr))
    for ctype, cdata in extra_chunks:
        out.extend(_png_chunk(ctype, cdata))

    stride = w * 3
    zero_scanline = b"\x00" + bytes(stride)
    raw = bytearray()
    for row in rows:
        if not any(row):
            raw.extend(zero_scanline)
        else:
            # PNG Sub filter (type 1): great compression on smooth horizontal spans
            flt = bytearray(stride + 1)
            flt[0] = 1
            flt[1] = row[0]
            flt[2] = row[1]
            flt[3] = row[2]
            for i in range(3, stride):
                flt[i + 1] = (row[i] - row[i - 3]) & 0xFF
            raw.extend(flt)

    compressed = zlib.compress(bytes(raw), level=9)
    # Chunk IDAT cleanly (32 KiB chunks)
    for off in range(0, len(compressed), 32768):
        out.extend(_png_chunk(b"IDAT", compressed[off : off + 32768]))
    out.extend(_png_chunk(b"IEND", b""))
    return bytes(out)


# ---------------------------------------------------------------------------
# SVG Path Flattening & Analytic-X / 8x-Y Non-Zero Winding Rasterizer
# ---------------------------------------------------------------------------

def _flatten_cubic(p0, p1, p2, p3, edges, tol=0.04, depth=0):
    x0, y0 = p0
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    # Flatness criterion: max control-point distance from chord
    dx = x3 - x0
    dy = y3 - y0
    d2 = abs((x1 - x3) * dy - (y1 - y3) * dx)
    d3 = abs((x2 - x3) * dy - (y2 - y3) * dx)
    if depth >= 10 or (d2 + d3) * (d2 + d3) <= tol * tol * (dx * dx + dy * dy + 1e-12):
        if abs(y3 - y0) > 1e-9:
            edges.append((x0, y0, x3, y3))
        return
    # de Casteljau midpoint subdivision
    x01, y01 = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    x12, y12 = (x1 + x2) * 0.5, (y1 + y2) * 0.5
    x23, y23 = (x2 + x3) * 0.5, (y2 + y3) * 0.5
    x012, y012 = (x01 + x12) * 0.5, (y01 + y12) * 0.5
    x123, y123 = (x12 + x23) * 0.5, (y12 + y23) * 0.5
    xm, ym = (x012 + x123) * 0.5, (y012 + y123) * 0.5
    _flatten_cubic(p0, (x01, y01), (x012, y012), (xm, ym), edges, tol, depth + 1)
    _flatten_cubic((xm, ym), (x123, y123), (x23, y23), p3, edges, tol, depth + 1)


def _flatten_quad(p0, p1, p2, edges, tol=0.04):
    # Exact degree elevation to cubic
    c1 = (p0[0] + (2.0 / 3.0) * (p1[0] - p0[0]), p0[1] + (2.0 / 3.0) * (p1[1] - p0[1]))
    c2 = (p2[0] + (2.0 / 3.0) * (p1[0] - p2[0]), p2[1] + (2.0 / 3.0) * (p1[1] - p2[1]))
    _flatten_cubic(p0, c1, c2, p2, edges, tol)


def svg_path_to_edges(d: str, scale: float, tx: float, ty: float) -> list:
    toks = re.findall(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d)
    edges = []
    cmd = None
    i = 0
    cx = cy = 0.0
    sx = sy = 0.0

    def txp(x, y):
        return (x * scale + tx, y * scale + ty)

    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in ("Z", "z"):
                if abs(cy - sy) > 1e-9:
                    p0 = txp(cx, cy)
                    p1 = txp(sx, sy)
                    if abs(p1[1] - p0[1]) > 1e-9:
                        edges.append((p0[0], p0[1], p1[0], p1[1]))
                cx, cy = sx, sy
                continue
        if cmd == "M":
            cx, cy = float(toks[i]), float(toks[i + 1])
            sx, sy = cx, cy
            i += 2
            cmd = "L"
        elif cmd == "m":
            cx += float(toks[i])
            cy += float(toks[i + 1])
            sx, sy = cx, cy
            i += 2
            cmd = "l"
        elif cmd == "L":
            nx, ny = float(toks[i]), float(toks[i + 1])
            p0, p1 = txp(cx, cy), txp(nx, ny)
            if abs(p1[1] - p0[1]) > 1e-9:
                edges.append((p0[0], p0[1], p1[0], p1[1]))
            cx, cy = nx, ny
            i += 2
        elif cmd == "l":
            nx, ny = cx + float(toks[i]), cy + float(toks[i + 1])
            p0, p1 = txp(cx, cy), txp(nx, ny)
            if abs(p1[1] - p0[1]) > 1e-9:
                edges.append((p0[0], p0[1], p1[0], p1[1]))
            cx, cy = nx, ny
            i += 2
        elif cmd == "H":
            cx = float(toks[i])
            i += 1
        elif cmd == "h":
            cx += float(toks[i])
            i += 1
        elif cmd == "V":
            ny = float(toks[i])
            p0, p1 = txp(cx, cy), txp(cx, ny)
            if abs(p1[1] - p0[1]) > 1e-9:
                edges.append((p0[0], p0[1], p1[0], p1[1]))
            cy = ny
            i += 1
        elif cmd == "v":
            ny = cy + float(toks[i])
            p0, p1 = txp(cx, cy), txp(cx, ny)
            if abs(p1[1] - p0[1]) > 1e-9:
                edges.append((p0[0], p0[1], p1[0], p1[1]))
            cy = ny
            i += 1
        elif cmd == "C":
            p0 = txp(cx, cy)
            p1 = txp(float(toks[i]), float(toks[i + 1]))
            p2 = txp(float(toks[i + 2]), float(toks[i + 3]))
            nx, ny = float(toks[i + 4]), float(toks[i + 5])
            p3 = txp(nx, ny)
            _flatten_cubic(p0, p1, p2, p3, edges)
            cx, cy = nx, ny
            i += 6
        elif cmd == "c":
            p0 = txp(cx, cy)
            p1 = txp(cx + float(toks[i]), cy + float(toks[i + 1]))
            p2 = txp(cx + float(toks[i + 2]), cy + float(toks[i + 3]))
            nx, ny = cx + float(toks[i + 4]), cy + float(toks[i + 5])
            p3 = txp(nx, ny)
            _flatten_cubic(p0, p1, p2, p3, edges)
            cx, cy = nx, ny
            i += 6
        elif cmd == "Q":
            p0 = txp(cx, cy)
            p1 = txp(float(toks[i]), float(toks[i + 1]))
            nx, ny = float(toks[i + 2]), float(toks[i + 3])
            p2 = txp(nx, ny)
            _flatten_quad(p0, p1, p2, edges)
            cx, cy = nx, ny
            i += 4
        elif cmd == "q":
            p0 = txp(cx, cy)
            p1 = txp(cx + float(toks[i]), cy + float(toks[i + 1]))
            nx, ny = cx + float(toks[i + 2]), cy + float(toks[i + 3])
            p2 = txp(nx, ny)
            _flatten_quad(p0, p1, p2, edges)
            cx, cy = nx, ny
            i += 4
        else:
            raise ValueError(f"Unsupported SVG path command: {cmd}")
    return edges


def rasterize_edges_onto_rows(edges: list, color: tuple, w: int, h: int, rows: list) -> tuple:
    """Rasterizes directed edges using non-zero winding with 8x vertical SS + analytic horizontal coverage."""
    if not edges:
        return (w, h, -1, -1)

    # Pre-normalize edges to (y_min, y_max, x_at_ymin, dx_per_dy, direction)
    norm_edges = []
    min_y_all = h
    max_y_all = 0
    for x0, y0, x1, y1 in edges:
        if y1 > y0:
            ymin, ymax, x_start, dxdy, wdir = y0, y1, x0, (x1 - x0) / (y1 - y0), 1
        else:
            ymin, ymax, x_start, dxdy, wdir = y1, y0, x1, (x0 - x1) / (y0 - y1), -1
        norm_edges.append((ymin, ymax, x_start, dxdy, wdir))
        if ymin < min_y_all:
            min_y_all = ymin
        if ymax > max_y_all:
            max_y_all = ymax

    y_start = max(0, int(math.floor(min_y_all)) - 1)
    y_end = min(h - 1, int(math.ceil(max_y_all)) + 1)
    cr, cg, cb = color
    inv_ss = 1.0 / SS_Y

    bx0, by0, bx1, by1 = w, h, -1, -1

    for py in range(y_start, y_end + 1):
        # Filter candidate edges touching pixel row [py, py + 1]
        row_edges = [e for e in norm_edges if e[0] < py + 1.0 and e[1] > py]
        if not row_edges:
            continue

        cov = {}
        for sy in range(SS_Y):
            ys = py + (sy + 0.5) * inv_ss
            xs = []
            for ymin, ymax, x_start, dxdy, wdir in row_edges:
                if ymin <= ys < ymax:
                    xs.append((x_start + (ys - ymin) * dxdy, wdir))
            if not xs:
                continue
            xs.sort(key=lambda item: item[0])
            winding = 0
            span_start = None
            for x_hit, wdir in xs:
                prev_w = winding
                winding += wdir
                if prev_w == 0 and winding != 0:
                    span_start = x_hit
                elif prev_w != 0 and winding == 0 and span_start is not None:
                    xa, xb = span_start, x_hit
                    if xb > xa:
                        p_lo = max(0, int(math.floor(xa)))
                        p_hi = min(w - 1, int(math.floor(xb)))
                        for px in range(p_lo, p_hi + 1):
                            ov = min(xb, px + 1.0) - max(xa, float(px))
                            if ov > 0.0:
                                cov[px] = cov.get(px, 0.0) + ov * inv_ss
                    span_start = None

        if cov:
            row = rows[py]
            if py < by0:
                by0 = py
            if py > by1:
                by1 = py
            for px, alpha in cov.items():
                if alpha > 1.0:
                    alpha = 1.0
                r = int(cr * alpha + 0.5)
                g = int(cg * alpha + 0.5)
                b = int(cb * alpha + 0.5)
                if r or g or b:
                    if px < bx0:
                        bx0 = px
                    if px > bx1:
                        bx1 = px
                    off = px * 3
                    row[off] = min(255, row[off] + r)
                    row[off + 1] = min(255, row[off + 1] + g)
                    row[off + 2] = min(255, row[off + 2] + b)

    return (bx0, by0, bx1, by1)


def _extract_hyper_and_os_paths(stock_settings_apk: str) -> tuple:
    with zipfile.ZipFile(stock_settings_apk, "r") as zf:
        raw_ref = zf.read("res/drawable/xiaomi_os_logo.xml")
    _, _, _, _, _, strs = ps._decode_axml_string_pool(raw_ref)
    orig_p1, orig_p2 = strs[6], strs[7]
    subpaths = re.findall(r"[Mm][^Mm]*", orig_p1)
    hyper_subpaths = [sp for sp in subpaths if ps._subpath_min_x(sp) >= 1500.0]
    if len(hyper_subpaths) != 7:
        raise ValueError(f"Expected 7 stock Hyper subpaths, got {len(hyper_subpaths)}")
    return "".join(hyper_subpaths), orig_p2


def build_bootanimation(stock_zip: str, stock_settings_apk: str, out_zip: str) -> None:
    hyper_path, os_path = _extract_hyper_and_os_paths(stock_settings_apk)
    white_path = ps.NEWBIES_CANONICAL_3471 + hyper_path

    with zipfile.ZipFile(stock_zip, "r") as zf:
        desc_bytes = zf.read("desc.txt")
        frame_names = sorted(n for n in zf.namelist() if n.endswith(".png"))
        if not frame_names:
            raise ValueError("No PNG frames found in stock bootanimation.zip")
        decoded_frames = []
        for name in frame_names:
            w, h, rows, extra_chunks = decode_png_rgb(zf.read(name))
            decoded_frames.append((name, w, h, rows, extra_chunks))

    w, h = decoded_frames[0][1], decoded_frames[0][2]
    scale = TARGET_LOGO_WIDTH / ps.NEWBIES_TOTAL_W
    tx = (w - TARGET_LOGO_WIDTH) * 0.5 - ps.NEWBIES_FULL_MIN_X * scale
    ty = TARGET_CAP_CENTER_Y - CANONICAL_CAP_CENTER_Y * scale

    print(f"Canvas: {w}x{h}, scale={scale:.6f}, tx={tx:.2f}, ty={ty:.2f}")

    # Rasterize the "Newbies HyperOS" logo once onto a clean black logo canvas
    logo_rows = [bytearray(w * 3) for _ in range(h)]
    white_edges = svg_path_to_edges(white_path, scale, tx, ty)
    blue_edges = svg_path_to_edges(os_path, scale, tx, ty)
    wb = rasterize_edges_onto_rows(white_edges, COLOR_WHITE, w, h, logo_rows)
    bb = rasterize_edges_onto_rows(blue_edges, COLOR_HYPER_BLUE, w, h, logo_rows)

    full_x0 = min(wb[0], bb[0])
    full_x1 = max(wb[2], bb[2])
    full_y0 = min(wb[1], bb[1])
    full_y1 = max(wb[3], bb[3])
    print(f"Rasterized 'Newbies Hyper' white bbox: x=[{wb[0]},{wb[2]}], y=[{wb[1]},{wb[3]}] ({len(white_edges)} edges)")
    print(f"Rasterized 'OS'            blue  bbox: x=[{bb[0]},{bb[2]}], y=[{bb[1]},{bb[3]}] ({len(blue_edges)} edges)")
    print(
        f"Full logo bbox: x=[{full_x0},{full_x1}] (center={(full_x0 + full_x1) / 2.0:.1f} vs {w / 2.0:.1f}), "
        f"y=[{full_y0},{full_y1}]"
    )

    # Clear stock logo band (y=1150..1450) in every frame and splice our logo band;
    # keep y=2000..2711 (animated bottom dots) 100% verbatim from stock!
    LOGO_BAND_Y0 = 1150
    LOGO_BAND_Y1 = 1450
    if full_y0 < LOGO_BAND_Y0 or full_y1 >= LOGO_BAND_Y1:
        raise ValueError(f"Logo band [{full_y0}, {full_y1}] exceeds [{LOGO_BAND_Y0}, {LOGO_BAND_Y1})")

    parent = os.path.dirname(os.path.abspath(out_zip))
    if parent:
        os.makedirs(parent, exist_ok=True)

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_STORED) as zout:
        zi = zipfile.ZipInfo("desc.txt", date_time=(2009, 1, 1, 0, 0, 0))
        zi.compress_type = zipfile.ZIP_STORED
        zout.writestr(zi, desc_bytes)

        for name, fw, fh, rows, extra_chunks in decoded_frames:
            if fw != w or fh != h:
                raise ValueError(f"Frame {name} dimension mismatch {fw}x{fh} vs {w}x{h}")
            for y in range(LOGO_BAND_Y0, LOGO_BAND_Y1):
                rows[y] = logo_rows[y]
            png_bytes = encode_png_rgb(fw, fh, rows, extra_chunks)
            zi = zipfile.ZipInfo(name, date_time=(2009, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED
            zout.writestr(zi, png_bytes)
            print(f"  Packed {name}: {len(png_bytes)} bytes (ZIP_STORED)")

    # Verify output archive strictly
    with zipfile.ZipFile(out_zip, "r") as zchk:
        bad = zchk.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC error on {bad}")
        for info in zchk.infolist():
            if info.compress_type != zipfile.ZIP_STORED:
                raise ValueError(f"Entry {info.filename} is compressed (comp={info.compress_type}); must be Stored!")
            if info.filename.endswith(".png"):
                pw, ph, _, _ = decode_png_rgb(zchk.read(info.filename))
                if (pw, ph) != (w, h):
                    raise ValueError(f"Re-decoded {info.filename} size mismatch")

    data = open(out_zip, "rb").read()
    print(f"Wrote {out_zip} ({len(data)} bytes), all entries ZIP_STORED + PNG decode PASS")
    print(f"SHA256={hashlib.sha256(data).hexdigest()}")


def main() -> int:
    if len(sys.argv) != 4:
        print(f"Usage: {sys.argv[0]} <stock_bootanimation.zip> <stock_Settings.apk> <out_bootanimation.zip>")
        return 1
    build_bootanimation(sys.argv[1], sys.argv[2], sys.argv[3])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
