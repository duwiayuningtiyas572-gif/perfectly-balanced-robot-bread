#!/usr/bin/env python3
"""Perfectly Balanced - a tiny flour-dusted robot baker counter-leaning
against its own hilariously lopsided sourdough loaf.

Pure standard library procedural rasterizer. Draws at 2x supersample,
box-downsamples to 1024x1024, writes a deterministic PNG to
$MAKEFUN_OUTPUT_DIR/entry.png (default /output/entry.png).
"""
import math
import os
import struct
import zlib

W = H = 1024
SS = 2
CW, CH = W * SS, H * SS
buf = bytearray(CW * CH * 3)
_blend_tables = {}


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def put_span(y, x0, x1, col, alpha=255):
    if y < 0 or y >= CH:
        return
    x0 = max(0, x0)
    x1 = min(CW - 1, x1)
    if x1 < x0:
        return
    base = (y * CW + x0) * 3
    n = x1 - x0 + 1
    if alpha >= 255:
        buf[base:base + n * 3] = bytes(col) * n
    else:
        key = (alpha, col)
        tables = _blend_tables.get(key)
        if tables is None:
            a = alpha / 255.0
            ia = 1.0 - a
            tables = tuple(bytes(int(v * ia + c * a) for v in range(256))
                           for c in col)
            _blend_tables[key] = tables
        end = base + n * 3
        for ch in range(3):
            buf[base + ch:end:3] = bytes(buf[base + ch:end:3]).translate(
                tables[ch])


def grad_col(spec, y):
    """spec: rgb tuple, or (top, bottom, y0, y1) in canvas units."""
    if len(spec) == 3:
        return spec
    top, bot, y0, y1 = spec
    t = (y / SS - y0) / max(1.0, (y1 - y0))
    return lerp(top, bot, min(1.0, max(0.0, t)))


def poly(points, spec, alpha=255):
    """Scanline even-odd polygon fill; points in 1024-space."""
    pts = [(x * SS, (y + DY) * SS) for x, y in points]
    ys = [p[1] for p in pts]
    y_lo = max(0, int(math.floor(min(ys))))
    y_hi = min(CH - 1, int(math.ceil(max(ys))))
    n = len(pts)
    for y in range(y_lo, y_hi + 1):
        yc = y + 0.5
        xs = []
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            if (y1 <= yc < y2) or (y2 <= yc < y1):
                xs.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
        if len(xs) < 2:
            continue
        xs.sort()
        col = grad_col(spec, y)
        for i in range(0, len(xs) - 1, 2):
            put_span(y, int(math.ceil(xs[i] - 0.5)),
                     int(math.floor(xs[i + 1] - 0.5)), col, alpha)


def ellipse(cx, cy, rx, ry, spec, alpha=255):
    cx, cy, rx, ry = cx * SS, (cy + DY) * SS, rx * SS, ry * SS
    y_lo = max(0, int(cy - ry))
    y_hi = min(CH - 1, int(cy + ry))
    for y in range(y_lo, y_hi + 1):
        t = (y + 0.5 - cy) / ry
        if abs(t) >= 1:
            continue
        dx = rx * math.sqrt(1 - t * t)
        put_span(y, int(math.ceil(cx - dx - 0.5)),
                 int(math.floor(cx + dx - 0.5)), grad_col(spec, y), alpha)


def capsule(x1, y1, x2, y2, r, spec, alpha=255):
    dx, dy = x2 - x1, y2 - y1
    ln = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / ln * r, dx / ln * r
    pts = []
    a0 = math.atan2(ny, nx)
    for i in range(13):
        a = a0 - math.pi * i / 12
        pts.append((x2 + r * math.cos(a), y2 + r * math.sin(a)))
    for i in range(13):
        a = a0 - math.pi - math.pi * i / 12
        pts.append((x1 + r * math.cos(a), y1 + r * math.sin(a)))
    poly(pts, spec, alpha)


DY = 0  # vertical offset for the loaf/tray group


def stroke(points, r, spec, alpha=255, close=False):
    seq = list(points)
    if close:
        seq.append(seq[0])
    for i in range(len(seq) - 1):
        x1, y1 = seq[i]
        x2, y2 = seq[i + 1]
        steps = max(1, int(math.hypot(x2 - x1, y2 - y1) / max(3.0, r * 1.1)))
        for s in range(steps):
            t0, t1 = s / steps, (s + 1) / steps
            capsule(x1 + (x2 - x1) * t0, y1 + (y2 - y1) * t0,
                    x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1,
                    r, spec, alpha)


def bez(p0, p1, p2, p3, steps=28):
    out = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] +
                    3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] +
                    3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def rrect(x, y, w, h, r):
    pts = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                       (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for i in range(7):
            a = math.radians(a0 + 90 * i / 6)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def rot(points, cx, cy, deg):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * ca - (y - cy) * sa,
             cy + (x - cx) * sa + (y - cy) * ca) for x, y in points]


def ellipse_pts(cx, cy, rx, ry, a0=0, a1=360, steps=40):
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
            for i in range(steps + 1)]


# ---- palette -------------------------------------------------------------
INK = (74, 44, 32)
CREAM = (255, 246, 226)
FLOUR = (255, 252, 244)
TEAL = (38, 138, 140)
TEAL_D = (24, 100, 108)
MINT = (168, 220, 205)
CORAL = (226, 96, 74)
CHEEK = (244, 150, 128)
CRUST_T = (232, 164, 82)
CRUST_B = (166, 92, 36)
CRUST_D = (128, 64, 26)
SLASH = (250, 226, 176)
SLATE = (96, 116, 134)
SLATE_D = (66, 84, 102)


def backdrop():
    # warm wall
    for y in range(CH):
        t = y / CH
        col = lerp((250, 231, 199), (243, 205, 156), t)
        put_span(y, 0, CW - 1, col)
    # arched alcove stage
    arch = (ellipse_pts(512, 430, 392, 392, 180, 360, 48) +
            [(904, 856), (120, 856)])
    poly(arch, ((255, 240, 214), (248, 218, 175), 40, 856))
    stroke(arch, 5, (214, 160, 110), alpha=160, close=True)
    # soft halo behind the loaf
    for r, a in ((330, 26), (270, 30), (215, 34)):
        ellipse(500, 400, r, r * 0.92, (255, 250, 230), alpha=a)
    # floor boards
    poly([(0, 856), (1024, 856), (1024, 1024), (0, 1024)],
         ((196, 132, 84), (158, 98, 58), 856, 1024))
    for x in range(-200, 1200, 170):
        stroke([(x, 1024), (x + 90, 856)], 3, (140, 86, 50), alpha=110)
    stroke([(0, 856), (1024, 856)], 4, (146, 92, 54), alpha=180)
    # ground shadow
    for rx, ry, a in ((300, 40, 60), (240, 32, 70), (180, 24, 80)):
        ellipse(512, 902, rx, ry, (90, 50, 30), alpha=a)


def steam():
    for cx, cy, s in ((345, 128, 1.0), (485, 104, 0.8), (620, 168, 0.62)):
        pts = []
        for i in range(25):
            t = i / 24
            pts.append((cx + 22 * s * math.sin(t * 5.2),
                        cy - 62 * s * t))
        stroke(pts, 11 * s, (255, 255, 255), alpha=55)
        stroke(pts, 5.5 * s, (255, 255, 255), alpha=70)


def loaf_and_tray():
    # tray first (loaf sits on it, droop hangs over its left lip)
    tray = rot(rrect(178, 424, 668, 34, 17), 512, 441, -11)
    poly(tray, ((128, 148, 166), SLATE_D, 380, 500))
    stroke(tray, 4, SLATE_D, close=True)
    lip = rot(rrect(178, 412, 668, 20, 10), 512, 441, -11)
    poly(lip, (150, 168, 184))
    stroke(lip, 3.5, SLATE_D, close=True)

    # lopsided sourdough: high dome on the left, slumped low right shoulder,
    # one heavy fold drooping over the tray's left edge
    outline = []
    outline += bez((336, 428), (560, 458), (714, 414), (772, 394))   # base on tray
    outline += bez((772, 394), (812, 382), (810, 316), (752, 292))   # low right end
    outline += bez((752, 292), (676, 258), (606, 222), (528, 202))   # slumping slope
    outline += bez((528, 202), (444, 180), (352, 186), (302, 236))   # high dome top
    outline += bez((302, 236), (254, 282), (236, 368), (240, 442))   # left cheek
    outline += bez((240, 442), (242, 496), (282, 528), (322, 514))   # heavy sag
    outline += bez((322, 514), (348, 504), (344, 462), (336, 428))   # notch to base
    poly(outline, (CRUST_T, CRUST_B, 190, 545))
    # toasted shading: lower band + right slump shadow + droop shadow
    band = (bez((300, 430), (540, 478), (720, 428), (784, 398)) +
            bez((784, 398), (720, 452), (540, 506), (306, 470)) +
            bez((306, 470), (296, 452), (296, 440), (300, 430)))
    poly(band, CRUST_D, alpha=55)
    ellipse(700, 352, 96, 52, CRUST_D, alpha=34)
    ellipse(282, 486, 42, 36, CRUST_D, alpha=60)
    # golden highlight along the dome
    hl = (bez((300, 300), (340, 228), (430, 204), (520, 238)) +
          bez((520, 238), (430, 232), (352, 262), (322, 330)) +
          bez((322, 330), (308, 322), (302, 312), (300, 300)))
    poly(hl, (250, 198, 118), alpha=80)
    # flour dusting on top: pale, thin, hugging the dome
    for cx, cy, rx, ry, a in ((398, 238, 92, 28, 72), (548, 264, 72, 24, 55),
                              (312, 316, 38, 30, 48)):
        ellipse(cx, cy, rx, ry, FLOUR, alpha=a)
    # scoring slashes: curved leaf cuts following the lopsided slope
    for cx, cy, ln, ang in ((378, 296, 124, 26), (508, 316, 112, 22),
                            (626, 338, 94, 18)):
        leaf = (bez((cx - ln / 2, cy + 8), (cx - ln / 5, cy - 16),
                    (cx + ln / 5, cy - 16), (cx + ln / 2, cy + 6), 16) +
                bez((cx + ln / 2, cy + 6), (cx + ln / 5, cy + 14),
                    (cx - ln / 5, cy + 14), (cx - ln / 2, cy + 8), 16))
        poly(rot([(x, y + 5) for x, y in leaf], cx, cy, ang),
             CRUST_D, alpha=110)
        poly(rot(leaf, cx, cy, ang), SLASH)
    # fold wrinkles where the slump sags
    for x0, y0, x1, y1 in ((676, 326, 712, 382), (714, 316, 744, 366),
                           (268, 452, 300, 500)):
        stroke(bez((x0, y0), (x0 + 14, (y0 + y1) / 2),
                   (x1 - 10, (y0 + y1) / 2), (x1, y1), 14),
               4, CRUST_D, alpha=65)
    stroke(outline, 5, (110, 56, 24), close=True)


def robot():
    lean = 11.0                     # counter-lean, top tips right
    px, py = 512, 884               # pivot at the feet
    R = lambda pts: rot(pts, px, py, lean)
    E = lambda cx, cy: rot([(cx, cy)], px, py, lean)[0]

    # legs braced wide, big boots planted
    for sx, fx in ((478, 428), (548, 606)):
        capsule(sx, 792, fx, 862, 21, TEAL_D)
        boot = rrect(fx - 48, 838, 108, 54, 22)
        poly(boot, (CORAL, (188, 70, 52), 838, 892))
        stroke(boot, 4.5, (140, 48, 38), close=True)
        ellipse(fx - 20, 852, 20, 7, FLOUR, alpha=130)   # flour on boot

    # body: rounded enamel shell leaning right
    body = R(rrect(428, 648, 172, 168, 62))
    poly(body, ((74, 178, 176), TEAL_D, 648, 816))
    stroke(body, 5, (18, 82, 92), close=True)
    # cream apron with pocket
    apron = R([(470, 676), (558, 676), (580, 800), (448, 800)])
    poly(apron, (CREAM, (240, 222, 190), 676, 800))
    stroke(apron, 4, (196, 168, 128), close=True)
    pocket = R(rrect(484, 744, 62, 44, 10))
    stroke(pocket, 3.5, (196, 168, 128), close=True)
    # flour handprint stamped on the apron
    hx, hy = E(492, 722)
    ellipse(hx, hy, 14, 17, FLOUR, alpha=200)
    for dx, dy in ((-17, -19), (-6, -26), (6, -26), (17, -17)):
        fx2, fy2 = E(492 + dx, 722 + dy)
        ellipse(fx2, fy2, 5, 9, FLOUR, alpha=200)
    # chest light: proud little heart glow
    cx, cy = E(514, 664)
    ellipse(cx, cy, 13, 13, (255, 196, 86))
    ellipse(cx, cy, 7, 7, (255, 232, 160))

    # arms reaching up to hold the tray from below
    for shx, shy, hx2, hy2 in ((452, 686, 398, 440), (580, 678, 648, 392)):
        sx2, sy2 = E(shx, shy)
        mid = ((sx2 + hx2) / 2 + (30 if hx2 > sx2 else -34),
               (sy2 + hy2) / 2)
        arm = bez((sx2, sy2), (mid[0], mid[1] + 40),
                  (mid[0], mid[1] - 50), (hx2, hy2), 24)
        stroke(arm, 19, (18, 82, 92))
        stroke(arm, 15, TEAL)
        ellipse(sx2, sy2, 24, 24, TEAL_D)                 # shoulder joint
        ellipse(hx2, hy2, 21, 17, MINT)                   # mitt hand
        stroke(ellipse_pts(hx2, hy2, 21, 17), 4, (18, 82, 92), close=True)
        ellipse(hx2 - 6, hy2 - 6, 12, 7, FLOUR, alpha=200)

    # head: big rounded dome, earnest face looking up at the loaf
    head = R(rrect(414, 500, 200, 168, 78))
    poly(head, ((255, 250, 238), (238, 226, 204), 500, 668))
    stroke(head, 5.5, (120, 96, 78), close=True)
    # ear caps
    for ex in (408, 620):
        cx, cy = E(ex, 592)
        ellipse(cx, cy, 17, 26, TEAL)
        stroke(ellipse_pts(cx, cy, 17, 26), 4, (18, 82, 92), close=True)
    # face screen
    face = R(rrect(442, 532, 144, 108, 48))
    poly(face, ((52, 66, 84), (34, 44, 62), 532, 640))
    stroke(face, 4, (24, 34, 48), close=True)
    # eyes: wide, sparkling, glancing up-left at the loaf
    for ex in (486, 546):
        cx, cy = E(ex, 578)
        ellipse(cx, cy, 17, 23, (255, 255, 255))
        ix, iy = E(ex - 5, 570)
        ellipse(ix, iy, 9.5, 13, (30, 34, 48))
        hx3, hy3 = E(ex - 9, 562)
        ellipse(hx3, hy3, 4, 5.5, (255, 255, 255))
    # raised proud brows
    for bx in (486, 546):
        pts = R(bez((bx - 20, 544), (bx - 6, 532), (bx + 8, 532),
                    (bx + 20, 542), 12))
        stroke(pts, 5, (255, 214, 150))
    # open delighted smile
    mouth = R(bez((492, 606), (504, 630), (528, 630), (540, 604), 16) +
              bez((540, 604), (526, 614), (506, 614), (492, 606), 12))
    poly(mouth, (255, 240, 230))
    tongue = R(ellipse_pts(516, 620, 13, 7, 0, 180, 14))
    poly(tongue, (244, 130, 130))
    # rosy cheeks, one smeared with flour
    for cx0 in (462, 570):
        cx, cy = E(cx0, 606)
        ellipse(cx, cy, 17, 11, CHEEK, alpha=200)
    fx4, fy4 = E(462, 600)
    ellipse(fx4, fy4, 20, 12, FLOUR, alpha=190)
    # flour dusted over the head dome
    for cx0, cy0, rx, ry, a in ((462, 522, 52, 22, 200), (560, 516, 40, 18, 150),
                                (600, 556, 24, 30, 130)):
        cx, cy = E(cx0, cy0)
        ellipse(cx, cy, rx, ry, FLOUR, alpha=a)

    # tilted chef hat, floury band
    hat = R([(458, 512), (466, 462), (562, 462), (570, 512)])
    poly(hat, (CREAM, (236, 220, 192), 462, 512))
    stroke(hat, 4.5, (176, 150, 116), close=True)
    for cx0, cy0, r in ((472, 452, 40), (518, 430, 48), (562, 452, 40)):
        cx, cy = E(cx0, cy0)
        ellipse(cx, cy, r, r * 0.86, CREAM)
        stroke(ellipse_pts(cx, cy, r, r * 0.86, 180, 360, 24),
               4.5, (176, 150, 116))
    band = R(rrect(452, 494, 124, 26, 12))
    poly(band, (255, 252, 244))
    stroke(band, 4, (176, 150, 116), close=True)


def flour_air():
    # deterministic dust motes + puffs at the feet
    seed = 1234567
    for _ in range(90):
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        x = 150 + seed % 724
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        y = 180 + seed % 640
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        r = 2 + seed % 4
        ellipse(x, y, r, r, FLOUR, alpha=120)
    for cx, cy, rx, ry, a in ((402, 892, 40, 10, 60), (630, 892, 38, 10, 55),
                              (516, 902, 56, 9, 42)):
        ellipse(cx, cy, rx, ry, FLOUR, alpha=a)


def downsample():
    out = bytearray(W * H * 3)
    row = CW * 3
    n = SS * SS
    for y in range(H):
        o = y * W * 3
        for x in range(W):
            j = o + 3 * x
            r = g = b = 0
            for dy in range(SS):
                i = (SS * y + dy) * row + SS * x * 3
                for dx in range(SS):
                    k = i + 3 * dx
                    r += buf[k]
                    g += buf[k + 1]
                    b += buf[k + 2]
            out[j] = r // n
            out[j + 1] = g // n
            out[j + 2] = b // n
    return out


def write_png(path, px):
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)
        raw += px[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
           chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


def main():
    backdrop()
    steam()
    robot()          # robot behind tray edge, arms reach up
    global DY
    DY = -46         # lift loaf + tray so the chef hat clears the tray
    loaf_and_tray()  # loaf + tray on top, hands tucked under the lip
    DY = 0
    flour_air()
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    write_png(os.path.join(out_dir, "entry.png"), downsample())


if __name__ == "__main__":
    main()
