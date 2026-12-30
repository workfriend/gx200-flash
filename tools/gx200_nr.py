#!/usr/bin/env python3
"""Build the GX200 noise-reduction mod: a copy of Ricoh's 1.25 claunch8 with some adjust values changed (no code).

  python3 tools/gx200_nr.py <stock claunch8> <out claunch8>

With the menu set to Noise Reduction = Off, stock firmware still filters the JPEG. This mod turns that off for still
capture: filter strengths 0, the MCM colour stage off in these sets, pass-through 3x3 / 5x5 kernels, the chroma
filter's threshold (FLT register 3298) 0, and the input-stage register A004 at Ricoh's table entry 2.

Every edit names the adjust byte and its expected STOCK value; the build stops if one differs. Offsets are claunch8
V addresses. Evidence and camera tests: gx200/NOTES.md, "Noise reduction"."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import claunch as K

OFF14 = [7696, 7710, 7724, 7738, 7752, 7766, 7780, 7808, 7836, 7682, 7866]     # 14-byte sets used with NR Off
STRENGTH = [1, 2, 9, 10, 11, 12, 13]
STILL = [7696, 7710, 7724, 7738, 7752, 7766, 7780]     # still capture, NR Off only (7808 / 7836 are shared with NR On)
HEADS = [8194 + 7 * j for j in range(35)]              # per-band kernel heads
A004 = [7696, 7710, 7724, 7738, 7752]                  # one set per ISO band, byte 0: high nibble = A004 index, low = MCM

def words(raw):
    t = K.records(raw)                                 # strict parse
    return {v0: v1 for (l0, v0), (l1, v1) in zip(t, t[1:]) if l0 == 'V' and l1 == 'W'}

def byte(w, off):
    return (w[off & ~1] >> 8) if off % 2 == 0 else w[off & ~1] & 0xff

def edits(stock):
    """[(offset, expected stock byte, new byte)]"""
    b = lambda o: byte(stock, o)
    e = {}
    def put(o, new):
        if new != b(o) or o in e: e[o] = new
    for s in OFF14:
        for k in STRENGTH: put(s + k, 0)
        put(s + 3, b(s + 3) & 0x0f)                    # FLT sub-filter enable off
    for s in STILL:
        assert b(s) == 0x01; put(s, 0)                 # MCM off
        put(s + 7, 0x06)                               # FLT 3298 = 0
    for o in HEADS: put(o + 6, 0x55)                   # smoothing kernels = pass-through
    for o in A004: put(o, 0x20)
    return [(o, b(o), n) for o, n in sorted(e.items())]

def build(stock_path, out_path):
    raw = K.load(stock_path); raw0 = bytes(raw)
    assert K.checksum(raw) == K.stored_sum(raw), 'stock claunch8 checksum'
    stock = words(raw)
    new = {}
    for o, old, n in edits(stock):
        assert byte(stock, o) == old
        w = o & ~1; v = new.get(w, stock[w])
        new[w] = (v & 0x00ff) | (n << 8) if o % 2 == 0 else (v & 0xff00) | n
    for w, v in new.items():
        if v != stock[w]: K.setw(raw, w, v)
    K.set_sum(raw)
    # only the W digits of the edited words and the checksum may differ from stock
    ok = set(range(0x16c, 0x170))
    for w in new:
        p = K._w_hexpos(raw0, w); ok |= set(range(p, p + 4))
    assert len(raw) == len(raw0) and all(i in ok for i in range(len(raw)) if raw[i] != raw0[i])
    assert K.checksum(raw) == K.stored_sum(raw)
    open(out_path, 'wb').write(raw)

if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
