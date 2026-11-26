#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Pembuat wallpaper FlowMint (hitam, satu titik merah). Pakai: python3 make_wallpaper.py [lebar tinggi [varian]]
Varian: default | minimal | flow | horizon | dots | eclipse | monogram. Tanpa argumen: buat semua varian dan ukuran."""
import sys
import numpy as np
from PIL import Image

RED = np.array([226, 35, 26], np.float32)

def make_classic(W, H, variant="default", seed=7):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = x / W, y / H
    s = H / 1080.0
    top, bot = np.array([15, 15, 17], np.float32), np.array([8, 8, 9], np.float32)
    img = top * (1 - v[..., None]) + bot * v[..., None]
    vig = 1 - 0.45 * np.clip(np.hypot((u - .5) * 1.1, (v - .5) * 1.2) / .75, 0, 1) ** 2
    img *= vig[..., None]
    big = variant == "default"
    cx, cy, r = 0.60 * W, 0.48 * H, (0.13 if big else 0.055) * H
    d = np.hypot(x - cx, y - cy)
    glow = np.exp(-(d / (1.6 * r)) ** 2) * (0.35 if big else 0.30) + np.exp(-(d / (3.6 * r)) ** 2) * 0.12
    img += glow[..., None] * RED * 0.55
    if big:
        for y0, A, lam, ph, al in [(.72, .030, .55, 0.0, .55), (.77, .026, .62, 1.2, .42),
                                    (.82, .022, .70, 2.1, .32), (.87, .018, .80, 3.0, .24)]:
            ang = 2 * np.pi * (u / lam) + ph
            fy = (y0 + A * np.sin(ang)) * H
            slope = A * H * 2 * np.pi / (lam * W) * np.cos(ang)
            dist = np.abs(y - fy) / np.sqrt(1 + slope ** 2)
            line = np.exp(-(dist / (0.9 * s + 0.4)) ** 2) * al
            img = img * (1 - line[..., None]) + np.array([72, 72, 78], np.float32) * line[..., None]
        for R, al in [(1.5, .30), (2.1, .14)]:
            ring = np.exp(-((d - R * r) / (1.0 * s + 0.4)) ** 2) * al
            img = img * (1 - ring[..., None]) + RED * ring[..., None]
    aa = np.clip((r - d) / 1.2 + 0.5, 0, 1)
    t = np.clip(((x - cx) + (y - cy)) / (2 * r) * 0.5 + 0.5, 0, 1)[..., None]
    c = np.array([240, 56, 44], np.float32) * (1 - t) + np.array([176, 22, 14], np.float32) * t
    img = img * (1 - aa[..., None]) + c * aa[..., None]
    img *= (1 - 0.35 * np.clip((v - .88) / .12, 0, 1))[..., None]  # area dock lebih gelap
    img += rng.normal(0, 1.3, (H, W, 1)).astype(np.float32)          # grain anti-banding
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))

VARIANTS = ("default", "minimal", "flow", "horizon", "dots", "eclipse", "monogram")
GRAY = (72, 72, 78)
HOT = (240, 56, 44)

def _base(W, H):
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = x / W, y / H
    top, bot = np.array([15, 15, 17], np.float32), np.array([8, 8, 9], np.float32)
    img = top * (1 - v[..., None]) + bot * v[..., None]
    vig = 1 - 0.45 * np.clip(np.hypot((u - .5) * 1.1, (v - .5) * 1.2) / .75, 0, 1) ** 2
    return x, y, u, v, img * vig[..., None]

def _mix(img, col, a):
    return img * (1 - a[..., None]) + np.array(col, np.float32) * a[..., None]

def _disc(d, r):
    return np.clip((r - d) / 1.2 + 0.5, 0, 1)

def _dot(img, x, y, cx, cy, r, glow=0.30, ring=True, s=1.0):
    d = np.hypot(x - cx, y - cy)
    img = img + (np.exp(-(d / (4 * r)) ** 2) * glow)[..., None] * RED * 0.55
    if ring:
        img = _mix(img, RED, np.exp(-((d - 1.9 * r) / (1.0 * s + 0.4)) ** 2) * 0.28)
    return _mix(img, HOT, _disc(d, r))

def _rr(x, y, ccx, ccy, hx, hy, rad):
    qx, qy = np.abs(x - ccx) - hx + rad, np.abs(y - ccy) - hy + rad
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - rad

def make2(W, H, variant, seed=7):
    rng = np.random.default_rng(seed)
    x, y, u, v, img = _base(W, H)
    s = H / 1080.0
    cx, cy = 0.60 * W, 0.48 * H
    if variant == "flow":
        kred = None
        for k in range(12):
            y0, A, lam, ph = 0.50 + k * 0.040, 0.020 + 0.002 * k, 0.60 + 0.02 * k, 0.35 * k
            ang = 2 * np.pi * (u / lam) + ph
            fy = (y0 + A * np.sin(ang)) * H
            slope = A * H * 2 * np.pi / (lam * W) * np.cos(ang)
            dist = np.abs(y - fy) / np.sqrt(1 + slope ** 2)
            if k == 5:
                img = _mix(img, RED, np.exp(-(dist / (10 * s)) ** 2) * 0.22)
                img = _mix(img, RED, np.exp(-(dist / (1.5 * s + 0.5)) ** 2) * 0.95)
                kred = (y0, A, lam, ph)
            else:
                img = _mix(img, GRAY, np.exp(-(dist / (0.9 * s + 0.4)) ** 2) * (0.10 + 0.035 * k))
        ang = 2 * np.pi * (0.60 / kred[2]) + kred[3]
        img = _dot(img, x, y, cx, (kred[0] + kred[1] * np.sin(ang)) * H, 0.022 * H, ring=False)
    elif variant == "horizon":
        hy, r = 0.62 * H, 0.16 * H
        d = np.hypot(x - cx, y - hy)
        img = img + (np.exp(-(d / (2.6 * r)) ** 2) * 0.30 * np.clip((hy - y) / (12 * s) + .6, 0, 1))[..., None] * RED * 0.55
        img = _mix(img, GRAY, np.exp(-((y - hy) / (0.9 * s + 0.4)) ** 2) * 0.55)
        disc = _disc(d, r)
        img = _mix(img, RED, disc * np.clip((y - hy) / 1.2 + .5, 0, 1) * np.exp(-((y - hy) / (0.22 * H)) ** 2) * 0.16)
        t = np.clip(((x - cx) + (y - (hy - r))) / (2 * r) * .5 + .5, 0, 1)[..., None]
        c = np.array(HOT, np.float32) * (1 - t) + np.array((176, 22, 14), np.float32) * t
        a = (disc * np.clip((hy - y) / 1.2 + .5, 0, 1))[..., None]
        img = img * (1 - a) + c * a
    elif variant == "dots":
        g = 0.052 * H
        cx, cy = (np.floor(cx / g) + .5) * g, (np.floor(cy / g) + .5) * g
        gx, gy = (np.floor(x / g) + .5) * g, (np.floor(y / g) + .5) * g
        p = np.exp(-(np.hypot(gx - cx, gy - cy) / (0.30 * H)) ** 2)
        a = _disc(np.hypot(x - gx, y - gy), 1.1 * s + .7 + 2.2 * s * p) * (0.22 + 0.65 * p)
        a *= 0.45 + 0.55 * np.clip((v - .25) / .35, 0, 1)
        col = np.array(GRAY, np.float32) * (1 - p[..., None]) + RED * p[..., None]
        img = img * (1 - a[..., None]) + col * a[..., None]
        img = _dot(img, x, y, cx, cy, 0.032 * H, s=s)
    elif variant == "eclipse":
        r = 0.17 * H
        d = np.hypot(x - cx, y - cy)
        out = np.clip((d - r) / 1.2 + .5, 0, 1)
        dirf = np.clip(.55 + .45 * ((cx - x) + (cy - y)) / (1.4 * r), .15, 1)
        img = _mix(img, RED, np.exp(-((d - r) / (0.10 * H)) ** 2) * 0.42 * out * dirf)
        img = _mix(img, (240, 70, 55), np.exp(-((d - r) / (1.4 * s + .6)) ** 2) * dirf * 0.95)
        img = _mix(img, RED, np.exp(-((d - 1.55 * r) / (1.0 * s + .4)) ** 2) * 0.14 * dirf)
        img = _mix(img, (4, 4, 5), _disc(d, r * 0.995))
    elif variant == "monogram":
        cx = 0.66 * W
        k = 0.62 * H / 68.0
        ox, oy = cx - 65 * k, cy - 64 * k
        def box(x0, y0, x1, y1):
            return _rr(x, y, ox + (x0 + x1) / 2 * k, oy + (y0 + y1) / 2 * k, (x1 - x0) / 2 * k, (y1 - y0) / 2 * k, 7 * k)
        sd = np.minimum(np.minimum(box(38, 30, 52, 98), box(38, 30, 92, 44)), box(38, 58, 76, 72))
        img = _mix(img, (25, 25, 28), np.clip(.5 - sd, 0, 1) * 0.95)
        img = _mix(img, (54, 54, 60), np.exp(-(sd / (1.3 * s + .6)) ** 2) * 0.55)
        img = _dot(img, x, y, ox + 90 * k, oy + 90 * k, 9 * k, glow=0.35, ring=False)
    else:
        raise SystemExit("varian tidak dikenal: " + variant)
    img *= (1 - 0.35 * np.clip((v - .88) / .12, 0, 1))[..., None]
    img += rng.normal(0, 1.3, (H, W, 1)).astype(np.float32)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))

def make(W, H, variant="default", seed=7):
    return make_classic(W, H, variant, seed) if variant in ("default", "minimal") else make2(W, H, variant, seed)

if __name__ == "__main__":
    jobs = [(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "default")] if len(sys.argv) > 2 else \
           [(w, h, vr) for vr in VARIANTS for w, h in ((1366, 768), (1920, 1080), (2560, 1440), (3840, 2160))]
    for w, h, vr in jobs:
        n = f"flowmint-{vr}-{w}x{h}.jpg"
        make(w, h, vr).save(n, quality=94, subsampling=0)
        print(n)
