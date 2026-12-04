# -*- coding: utf-8 -*-
"""
Lucide 아이콘(https://lucide.dev, ISC 라이선스) — assets/lucide/*.svg 를 PIL 로 그린다.

Lucide 아이콘은 24×24 격자의 '선(stroke)' 아이콘이라 SVG 의 일부만 쓰므로
(path·line·polyline·polygon·rect·circle·ellipse, 둥근 선 끝/이음) 외부 SVG 라이브러리 없이
직접 해석해 고배율로 그린 뒤 줄인다(부드러운 가장자리).

  icon(name, size=24, color="#333333", stroke=2.0) -> PIL.Image(RGBA)
  photo(name, size, color, stroke=2.0)              -> ImageTk.PhotoImage (캐시)
"""

import os
import re
import sys
import math
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw

SS = 8          # 고배율(가장자리 부드럽게)
_svg_cache = {}
_img_cache = {}
_photo_cache = {}


def _base_dir():
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "assets", "lucide")


def available(name):
    return os.path.isfile(os.path.join(_base_dir(), name + ".svg"))


# ------------------------------------------------------------------
# SVG path 해석
# ------------------------------------------------------------------
_TOK = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def _arc(p0, rx, ry, phi, large, sweep, p1, n=24):
    """SVG 타원 호(끝점 표기) → 점 목록."""
    x1, y1 = p0
    x2, y2 = p1
    if rx == 0 or ry == 0:
        return [p1]
    rx, ry = abs(rx), abs(ry)
    c, s = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = c * dx + s * dy, -s * dx + c * dy
    lam = (x1p ** 2) / (rx ** 2) + (y1p ** 2) / (ry ** 2)
    if lam > 1:
        k = math.sqrt(lam)
        rx, ry = rx * k, ry * k
    num = rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2
    den = rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp, cyp = coef * rx * y1p / ry, -coef * ry * x1p / rx
    cx = c * cxp - s * cyp + (x1 + x2) / 2
    cy = s * cxp + c * cyp + (y1 + y2) / 2

    def ang(ux, uy, vx, vy):
        d = math.hypot(ux, uy) * math.hypot(vx, vy)
        a = math.acos(max(-1.0, min(1.0, (ux * vx + uy * vy) / d))) if d else 0.0
        return -a if ux * vy - uy * vx < 0 else a

    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    pts = []
    for i in range(1, n + 1):
        t = t1 + dt * i / n
        px, py = rx * math.cos(t), ry * math.sin(t)
        pts.append((c * px - s * py + cx, s * px + c * py + cy))
    return pts


def _path(d):
    """path d → [(점 목록, 닫힘)]"""
    toks = _TOK.findall(d)
    i = 0
    subs = []
    cur = []
    x = y = sx = sy = 0.0
    last_c = None       # 직전 3차 곡선 제어점(S 용)
    last_q = None       # 직전 2차 곡선 제어점(T 용)
    cmd = None

    def num():
        nonlocal i
        v = float(toks[i])
        i += 1
        return v

    def bez(p0, p1, p2, p3, n=16):
        out = []
        for k in range(1, n + 1):
            t = k / n
            mt = 1 - t
            out.append((mt ** 3 * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0]
                        + t ** 3 * p3[0],
                        mt ** 3 * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1]
                        + t ** 3 * p3[1]))
        return out

    while i < len(toks):
        tk = toks[i]
        if tk.isalpha():
            cmd = tk
            i += 1
            if cmd in "Zz":
                if cur:
                    subs.append((cur, True))
                cur = []
                x, y = sx, sy
                last_c = last_q = None
                continue
        elif cmd is None:
            i += 1
            continue
        rel = cmd.islower()
        C = cmd.upper()
        if C == "M":
            nx, ny = num(), num()
            if rel:
                nx, ny = x + nx, y + ny
            if cur:
                subs.append((cur, False))
            cur = [(nx, ny)]
            x, y, sx, sy = nx, ny, nx, ny
            cmd = "l" if rel else "L"          # 이어지는 좌표는 선
            last_c = last_q = None
        elif C == "L":
            nx, ny = num(), num()
            if rel:
                nx, ny = x + nx, y + ny
            cur.append((nx, ny))
            x, y = nx, ny
            last_c = last_q = None
        elif C == "H":
            nx = num()
            x = x + nx if rel else nx
            cur.append((x, y))
            last_c = last_q = None
        elif C == "V":
            ny = num()
            y = y + ny if rel else ny
            cur.append((x, y))
            last_c = last_q = None
        elif C == "C":
            a = [num() for _ in range(6)]
            if rel:
                a = [a[k] + (x if k % 2 == 0 else y) for k in range(6)]
            cur += bez((x, y), (a[0], a[1]), (a[2], a[3]), (a[4], a[5]))
            last_c = (a[2], a[3])
            x, y = a[4], a[5]
            last_q = None
        elif C == "S":
            a = [num() for _ in range(4)]
            if rel:
                a = [a[k] + (x if k % 2 == 0 else y) for k in range(4)]
            c1 = (2 * x - last_c[0], 2 * y - last_c[1]) if last_c else (x, y)
            cur += bez((x, y), c1, (a[0], a[1]), (a[2], a[3]))
            last_c = (a[0], a[1])
            x, y = a[2], a[3]
            last_q = None
        elif C == "Q":
            a = [num() for _ in range(4)]
            if rel:
                a = [a[k] + (x if k % 2 == 0 else y) for k in range(4)]
            q = (a[0], a[1])
            c1 = (x + 2 / 3 * (q[0] - x), y + 2 / 3 * (q[1] - y))
            c2 = (a[2] + 2 / 3 * (q[0] - a[2]), a[3] + 2 / 3 * (q[1] - a[3]))
            cur += bez((x, y), c1, c2, (a[2], a[3]))
            last_q = q
            x, y = a[2], a[3]
            last_c = None
        elif C == "T":
            a = [num() for _ in range(2)]
            if rel:
                a = [a[0] + x, a[1] + y]
            q = (2 * x - last_q[0], 2 * y - last_q[1]) if last_q else (x, y)
            c1 = (x + 2 / 3 * (q[0] - x), y + 2 / 3 * (q[1] - y))
            c2 = (a[0] + 2 / 3 * (q[0] - a[0]), a[1] + 2 / 3 * (q[1] - a[1]))
            cur += bez((x, y), c1, c2, (a[0], a[1]))
            last_q = q
            x, y = a[0], a[1]
            last_c = None
        elif C == "A":
            rx, ry, phi, large, sweep, nx, ny = [num() for _ in range(7)]
            if rel:
                nx, ny = x + nx, y + ny
            cur += _arc((x, y), rx, ry, phi, int(large), int(sweep), (nx, ny))
            x, y = nx, ny
            last_c = last_q = None
        else:
            i += 1
    if cur:
        subs.append((cur, False))
    return subs


def _ellipse_pts(cx, cy, rx, ry, n=48):
    return [(cx + rx * math.cos(2 * math.pi * k / n), cy + ry * math.sin(2 * math.pi * k / n))
            for k in range(n)]


def _rect_pts(x, y, w, h, rx, ry):
    if rx <= 0 and ry <= 0:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    rx = min(rx or ry, w / 2)
    ry = min(ry or rx, h / 2)
    pts = []
    for cx, cy, a0 in ((x + w - rx, y + ry, -90), (x + w - rx, y + h - ry, 0),
                       (x + rx, y + h - ry, 90), (x + rx, y + ry, 180)):
        for k in range(9):
            a = math.radians(a0 + 90 * k / 8)
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    return pts


def _f(el, k, d=0.0):
    try:
        return float(el.get(k, d))
    except (TypeError, ValueError):
        return d


def _shapes(name):
    """아이콘 → [(점 목록, 닫힘, 채움?)] (24×24 좌표)."""
    if name in _svg_cache:
        return _svg_cache[name]
    path = os.path.join(_base_dir(), name + ".svg")
    root = ET.parse(path).getroot()
    out = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        fill = (el.get("fill") or "none") not in ("none", "")
        if tag == "path":
            for pts, closed in _path(el.get("d", "")):
                out.append((pts, closed, fill))
        elif tag == "line":
            out.append(([(_f(el, "x1"), _f(el, "y1")), (_f(el, "x2"), _f(el, "y2"))],
                        False, False))
        elif tag in ("polyline", "polygon"):
            nums = [float(v) for v in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)", el.get("points", ""))]
            pts = list(zip(nums[0::2], nums[1::2]))
            out.append((pts, tag == "polygon", fill))
        elif tag == "rect":
            out.append((_rect_pts(_f(el, "x"), _f(el, "y"), _f(el, "width"),
                                  _f(el, "height"), _f(el, "rx"), _f(el, "ry")), True, fill))
        elif tag == "circle":
            r = _f(el, "r")
            out.append((_ellipse_pts(_f(el, "cx"), _f(el, "cy"), r, r), True, fill))
        elif tag == "ellipse":
            out.append((_ellipse_pts(_f(el, "cx"), _f(el, "cy"), _f(el, "rx"), _f(el, "ry")),
                        True, fill))
    _svg_cache[name] = out
    return out


def _rgba(color):
    if isinstance(color, tuple):
        return color if len(color) == 4 else color + (255,)
    c = color.lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 255)


def icon(name, size=24, color="#333333", stroke=2.0):
    """Lucide 아이콘 → PIL RGBA 이미지(size×size)."""
    key = (name, size, color, stroke)
    if key in _img_cache:
        return _img_cache[key]
    S = size * SS
    k = S / 24.0
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    col = _rgba(color)
    w = max(1.0, stroke * k)
    r = w / 2
    for pts, closed, fill in _shapes(name):
        P = [(px * k, py * k) for px, py in pts]
        if len(P) < 1:
            continue
        if fill and len(P) > 2:
            d.polygon(P, fill=col)
        seq = P + [P[0]] if closed else P
        if len(seq) > 1:
            d.line(seq, fill=col, width=int(round(w)))
        for px, py in seq:                    # 둥근 끝·이음
            d.ellipse((px - r, py - r, px + r, py + r), fill=col)
    out = img.resize((size, size), Image.LANCZOS)
    _img_cache[key] = out
    return out


def with_badge(name, size, color, badge, badge_color, stroke=2.0, bg=(255, 255, 255, 255)):
    """아이콘 오른쪽 아래에 작은 아이콘(배지)을 얹는다 — 예: 스크롤 캡처 = 기본 아이콘 + ↓."""
    base = icon(name, size, color, stroke).copy()
    bs = int(size * 0.52)
    b = icon(badge, bs, badge_color, stroke * 1.15)
    ss = 4
    disc = Image.new("RGBA", (bs * ss, bs * ss), (0, 0, 0, 0))
    ImageDraw.Draw(disc).ellipse((0, 0, bs * ss - 1, bs * ss - 1), fill=bg)
    disc = disc.resize((bs, bs), Image.LANCZOS)
    x, y = size - bs, size - bs
    base.alpha_composite(disc, (x, y))
    base.alpha_composite(b, (x, y))
    return base


def photo(name, size=20, color="#333333", stroke=2.0):
    """Tk 이미지(같은 인자는 캐시)."""
    from PIL import ImageTk
    key = (name, size, color, stroke)
    ph = _photo_cache.get(key)
    if ph is None:
        ph = ImageTk.PhotoImage(icon(name, size, color, stroke))
        _photo_cache[key] = ph
    return ph
