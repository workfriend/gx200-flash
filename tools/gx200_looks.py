#!/usr/bin/env python3
"""GX200 film looks: data for the Film Look develop hooks (tools/gx200_cfw.py).

A look replaces two parameter blocks that the stock develop setup 0x200D261C sends to the image processor
(mapped in emulation 2026-12-25, see gx200/NOTES.md "CFW step 3"):
  tone   object (driver id 17, struct 0x200ea7dc) +0x44: 32-point 8-bit tone curve   -> 0xF0349044..0xF0349060
  colour object (driver id 19, struct 0x200ea890) +0x98: RGB->YCbCr matrix + offsets -> 0xF034C100..0xF034C118
Matrix coefficients are 12-bit sign-magnitude, 1.0 = 1024 (stock Y row 306/601/117 sums to 1024, chroma rows sum to 0).

Looks are built FROM the camera's own stock values (level-3 tone curve, stock matrix), so neutral parameters reproduce
stock exactly (asserted below). Names: Ricoh's own effect names (GR/GXR family) and film emulsions. The emulsion looks
approximate each stock's widely published character (contrast, saturation, colour bias, panchromatic response); they
are NOT measured film profiles.
"""
import math, struct

# ---- stock values (real develop run, Image Settings 'Normal' = contrast/colour level 3; see NOTES)
STOCK_TONE = bytes.fromhex('000102060a11181e272f3a46525d6974808e9aa5afbecbd6e4eef6fafbfcfdfe')
STOCK_MATRIX = bytes.fromhex('01320259007508ad09530200020009ac000008540000008000000080')

def sm12(v):
    v = int(round(v)); m = min(abs(v), 2047)
    return (0x800 | m) if v < 0 and m else m

def un12(h): return -(h & 0x7ff) if h & 0x800 else h & 0x7ff

def stock_rows():
    h = struct.unpack('>14H', STOCK_MATRIX)
    yr, yg, yb, cbr, cbg, cbb, crr, crg, _z, crb = h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7], h[8], h[9]
    return [un12(x) for x in (yr, yg, yb)], [un12(x) for x in (cbr, cbg, cbb)], [un12(x) for x in (crr, crg, crb)]

def pack_matrix(Y, Cb, Cr, off_cb=0x80, off_cr=0x80):
    h = [sm12(Y[0]), sm12(Y[1]), sm12(Y[2]), sm12(Cb[0]), sm12(Cb[1]), sm12(Cb[2]), sm12(Cr[0]), sm12(Cr[1]), 0, sm12(Cr[2])]
    return struct.pack('>10H', *h) + struct.pack('>II', off_cb, off_cr)

def smooth(u): return u * u * (3 - 2 * u)
def unsmooth(u): return 0.5 - math.sin(math.asin(max(-1, min(1, 1 - 2 * u))) / 3)

def tone(contrast=0.0, gamma=1.0, black=0, white=255, shoulder=0.0, clip=None):
    """Transfer function applied to the stock curve's OUTPUT values (composition f(stock(x))): contrast = S-curve
    strength (-1..1, 0 = none), gamma on 0..1, black/white = output floor/ceiling (fade), shoulder = highlight roll-off."""
    out = []
    for v in STOCK_TONE:
        u = (v / 255.0) ** gamma
        if clip: u = max(0.0, min(1.0, (u - clip[0]) / (clip[1] - clip[0])))     # clip = (crush to black below, blow out above)
        if contrast > 0: u = (1 - contrast) * u + contrast * smooth(u)
        elif contrast < 0: u = (1 + contrast) * u - contrast * unsmooth(u)
        if shoulder: u = u - shoulder * max(0.0, u - 0.7) ** 2 / 0.09 * 0.3 * 0.3
        out.append(black + (white - black) * u)
    t = [max(0, min(254, int(round(x)))) for x in out]
    for i in range(1, len(t)): t[i] = max(t[i], t[i - 1])             # monotonic
    return bytes(t)

def matrix(sat=1.0, warm=0.0, tint=0.0, mono=None, tone_cb=0.0, tone_cr=0.0):
    """sat: chroma gain. warm: +R/-B gain on the chroma rows only (WB-like cast, luma unchanged). tint: +green/-magenta.
    mono: (r,g,b) luma weights -> monochrome (chroma rows = tone_cb/tone_cr * luma row = tint proportional to luma)."""
    Y, Cb, Cr = stock_rows()
    if mono:
        s = sum(mono); Y = [1024 * w / s for w in mono]
        return pack_matrix(Y, [tone_cb * y for y in Y], [tone_cr * y for y in Y])
    gR, gG, gB = 1 + warm, 1 - tint * 0.5, 1 - warm
    Cb = [sat * Cb[0] * gR, sat * Cb[1] * gG, sat * Cb[2] * gB]
    Cr = [sat * Cr[0] * gR, sat * Cr[1] * gG, sat * Cr[2] * gB]
    # residual cast on neutrals from the gains, plus an explicit tint proportional to luma
    Cb = [c + tone_cb * y for c, y in zip(Cb, Y)]; Cr = [c + tone_cr * y for c, y in zip(Cr, Y)]
    return pack_matrix(Y, Cb, Cr)

# name (<= 11 chars: option popup width, measured with the firmware painter; Ricoh names abbreviated), tone kwargs, matrix kwargs
LOOKS = [
    # --- Ricoh's own effect names
    ('Pos. Film',     dict(contrast=0.30), dict(sat=1.30, warm=0.02)),
    ('Neg. Film',     dict(contrast=-0.20, black=8), dict(sat=0.80, warm=0.03, tone_cr=0.004)),
    ('Bleach Byp.',   dict(contrast=0.40, gamma=1.05), dict(sat=0.45, warm=-0.02)),
    ('Retro',         dict(contrast=-0.10, black=20, white=236), dict(sat=0.70, warm=0.06, tint=0.04)),
    ('Cross Proc.',   dict(contrast=0.30, black=6), dict(sat=1.25, warm=0.03, tint=0.06, tone_cb=-0.025)),
    ('Hi-Con B&W',    dict(contrast=0.65, gamma=1.12), dict(mono=(0.40, 0.50, 0.10))),
    ('Soft Mono',     dict(contrast=-0.25, black=12), dict(mono=(0.30, 0.59, 0.11))),
    ('Hard Mono',     dict(contrast=0.50), dict(mono=(0.30, 0.59, 0.11))),
    # --- film emulsions (approximate published character)
    ('Velvia 50',     dict(contrast=0.32, gamma=1.06), dict(sat=1.45, warm=-0.01)),
    ('Provia 100F',   dict(contrast=0.15), dict(sat=1.15)),
    ('Ektar 100',     dict(contrast=0.22), dict(sat=1.35, warm=0.02)),
    ('Portra 400',    dict(contrast=-0.15, black=6, shoulder=0.4), dict(sat=0.85, warm=0.03)),
    ('Gold 200',      dict(contrast=0.05, black=4), dict(sat=1.05, warm=0.06, tint=-0.01)),
    ('Tri-X 400',     dict(contrast=0.28, shoulder=0.3), dict(mono=(0.26, 0.60, 0.14))),
    ('HP5 Plus',      dict(contrast=0.10, black=4), dict(mono=(0.30, 0.59, 0.11))),
    ('Acros 100',     dict(contrast=0.22), dict(mono=(0.36, 0.54, 0.10))),
]

# GX200 only (2026-12-30, user request): Ricoh-style looks, stronger than the three in LOOKS and clearly apart from the emulsions.
# Ricoh's own curves are not extracted anywhere here; these
# follow the described character: GR Hi-Contrast B&W (crushed / blown, no grain possible), GR Positive Film (dense, warm, vivid),
# GR III Negative Film (flat, lifted blacks, muted, slightly green; the GR II does not have it).
GX200_LOOKS = [
    ('Hi-Contrast',   dict(clip=(0.13, 0.84), contrast=0.75), dict(mono=(0.45, 0.45, 0.10))),
    ('Positive',      dict(clip=(0.03, 0.98), contrast=0.60), dict(sat=1.10, warm=0.06, tone_cb=-0.022, tone_cr=0.004)),
    ('Negative',      dict(contrast=-0.30, black=16, white=242), dict(sat=0.75, tint=0.03, tone_cb=-0.008, tone_cr=-0.012)),
]

def build():
    """Returns [(name, tone32, matrix28)]."""
    al = LOOKS + GX200_LOOKS
    assert all(len(n) <= 11 for n, *_ in al) and len({n for n, *_ in al}) == len(al)
    return [(n, tone(**t), matrix(**m)) for n, t, m in al]

# Looks on the camera, in list order = style codes 8.. (settings byte: append, don't reorder). 2026-12-30, user: Acros 100 looked
# the same as Tri-X, replaced by Ricoh-style high-contrast B&W; Positive and Negative added.
CAMERA = ('Velvia 50', 'Provia 100F', 'Ektar 100', 'Portra 400', 'Gold 200', 'Tri-X 400', 'HP5 Plus', 'Hi-Contrast', 'Positive', 'Negative')

def camera_looks():
    """[(name, tone32, matrix28)] of the looks on the camera."""
    by = {n: (t, m) for n, t, m in build()}
    return [(n, *by[n]) for n in CAMERA]

if __name__ == '__main__':
    assert tone() == STOCK_TONE, 'neutral tone must equal stock'
    assert matrix() == STOCK_MATRIX, (matrix().hex(), STOCK_MATRIX.hex())
    for n, t, m in build():
        print(f'{n:12} tone {t.hex()[:24]}..  matrix {m.hex()}')
