#!/usr/bin/env python3
"""Build a GX200 CFW claunch3 from the stock 1.25 claunch3 + tools/gx200_cfw.py patches (run from m32r-cam/work).

  python3 ../tools/gx200_build_cfw.py fw/gx200_3.bin <out_claunch3>

Container (verified on stock): header 0x200; segment table at 0x20.. 20-byte records
(file_off, load, size, bss_addr, bss_size), file offsets 1 KB-aligned and relative to 0x200; checksum at 0x16c =
sum(raw[0x200+i]*((i%6)+2)), lengths at 0x164/0x168 (same as claunch8, tools/claunch.py).
Free-space data: the camera loads sections on request and never asks for 1, 4, 11 and 12 (NOTES "Sections"), so new
bytes must sit inside a section it does load. GROW lists the four sections that are extended over the zero padding
behind them (3 also over stub section 4, 10 over stubs 11 + 12: contiguous in the file and in RAM, their 16 stock bytes
are kept). Only those four size fields change; no offset moves, file length unchanged.

Checks: every in-segment patch's old bytes must match; stub slots must be zero where written; after building, the
file is re-parsed and its RAM image must equal stock + patches exactly, byte for byte, with nothing else changed."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(__file__))
import claunch as K
import gx200_cfw as F

GROW = {3: 0x200c9000, 5: 0x200f6400, 9: 0x2024ac00, 10: 0x20276800}   # section -> new end address
STUBS = (0x20091c00, 0x200c8c00, 0x20276000, 0x20276400)   # the four 16-byte stub modules, never loaded by the camera

def segtable(raw):
    segs = []
    for i in range(0x20, 0x160, 20):
        off, load, size, ba, bs = struct.unpack_from('>5I', raw, i)
        if size in (0, 0xffffffff) or off > len(raw): break
        segs.append([i, off, load, size, ba, bs])
    return segs

def ram_image(raw):
    img = {}
    for i, off, load, size, ba, bs in segtable(raw):
        img[load] = bytes(raw[0x200 + off:0x200 + off + size])
    return img

def locate(segs, addr, n):
    for i, off, load, size, ba, bs in segs:
        if load <= addr and addr + n <= load + size: return 0x200 + off + (addr - load)
    raise SystemExit(f'{addr:#x}: not inside any segment')

def grown_ranges(segs):
    """[(section, load, old size, new size, file offset of load)]; checks that file and RAM stay in step over the growth."""
    out = []
    for k, end in GROW.items():
        i, off, load, size, *_ = segs[k]
        nxt = next(s for s in segs[k + 1:] if s[2] >= end)             # first section after the grown range
        assert nxt[2] == end and nxt[1] - off == end - load, f'section {k}: file and RAM not contiguous'
        out.append((k, load, size, end - load, 0x200 + off))
    return out

def build(stock_path, out_path):
    F.STOCK_PATH = stock_path
    raw = K.load(stock_path); stock = bytes(raw)
    assert K.checksum(raw) == K.stored_sum(raw), 'stock checksum bad'
    segs = segtable(raw)
    P, SEG = F.patches()
    for addr, old, new in P:
        o = locate(segs, addr, len(bytes.fromhex(old)))
        if raw[o:o + len(old) // 2].hex() != old: raise SystemExit(f'{addr:#x}: old bytes differ')
        raw[o:o + len(new) // 2] = bytes.fromhex(new)
    grown = grown_ranges(segs)
    for addr, data in SEG.items():
        k, load, old, new, fo = next((g for g in grown if g[1] + g[2] <= addr and addr + len(data) <= g[1] + g[3]),
                                     (None,) * 5)
        assert k is not None, f'{addr:#x}: not in a section the camera loads'
        assert not any(addr < l + 0x10 and l < addr + len(data) for l in STUBS), f'{addr:#x}: overwrites stub bytes'
        o = fo + addr - load
        assert raw[o:o + len(data)] == bytes(len(data)), f'{addr:#x}: padding not zero'
        raw[o:o + len(data)] = data
    for k, load, old, new, fo in grown: struct.pack_into('>I', raw, segs[k][0] + 8, new)
    K.set_sum(raw)
    assert len(raw) == len(stock)
    # ---- round trip: RAM image of the new file == stock RAM image + patches, nothing else
    want = {k: bytearray(v) for k, v in ram_image(bytearray(stock)).items()}
    for k, load, old, new, fo in grown: want[load] = bytearray(stock[fo:fo + new])
    for l in STUBS: assert stock[locate(segs, l, 16):][:16] == bytes(raw[locate(segs, l, 16):][:16])
    for addr, old, new in P:
        for l, b in want.items():
            if l <= addr < l + len(b): b[addr - l:addr - l + len(new) // 2] = bytes.fromhex(new)
    for addr, data in SEG.items():
        for l, b in want.items():
            if l <= addr < l + len(b): b[addr - l:addr - l + len(data)] = data
    got = ram_image(raw)
    assert set(got) == set(want) and all(got[k] == bytes(want[k]) for k in got), 'round-trip mismatch'
    assert K.checksum(raw) == K.stored_sum(raw)
    hdr_diff = [i for i in range(0x200) if raw[i] != stock[i]]
    body_diff = sum(1 for i in range(0x200, len(raw)) if raw[i] != stock[i])
    open(out_path, 'wb').write(raw)
    return dict(patches=len(P), seg_bytes=sum(len(d) for d in SEG.values()), grow={k: (hex(old), hex(new)) for k, load, old, new, fo in grown},
                header_bytes_changed=[hex(i) for i in hdr_diff], body_bytes_changed=body_diff,
                checksum=hex(K.stored_sum(raw)))

if __name__ == '__main__':
    print(build(sys.argv[1], sys.argv[2]))
