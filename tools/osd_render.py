#!/usr/bin/env python3
"""Render GX200 OSD text with the camera's own code in the M32R simulator (run from m32r-cam/work).

DrawText 0x2027a738(r4 = framebuffer, r5 = text struct): struct {u16 x; u16 y; u8 mode @4; char *s @8;
colour bytes @13/@15/@17/@19}. The framebuffer is 8-bit indexed, 320 px per line (fb + x + 320*y).
Font tables are rebuilt by 0x2027a8bc first (font init), as the firmware does at boot."""
import os, sys, struct
sys.path.insert(0, os.path.dirname(__file__))
import emu_call as C

FB, W, H = 0x20700000, 320, 240
TXT = 0x20780000          # text structs
STR = 0x20790000          # string data we inject
FONT_INIT, DRAW = 0x2027a8bc, 0x2027a738

def render(items, fill=0, code=None, pokes=None, adj=None):
    """items: list of (x, y, s_addr_or_bytes, mode, (c13, c15, c17, c19)). Returns 320x240 bytes of palette indices."""
    pk = dict(pokes or {}); pk[FB] = bytes([fill]) * (W * H)
    seq = [(FONT_INIT, {})]; sp = STR
    for i, (x, y, s, mode, cols) in enumerate(items):
        if isinstance(s, (bytes, bytearray)):
            pk[sp] = bytes(s) + b'\0\0'; addr = sp; sp += (len(s) + 4 + 3) & ~3
        else:
            addr = s
        st = bytearray(24); struct.pack_into('>HHB', st, 0, x, y, mode); struct.pack_into('>I', st, 8, addr)
        for off, c in zip((13, 15, 17, 19), cols): st[off] = c
        pk[TXT + 32 * i] = bytes(st)
        seq.append((DRAW, {4: FB, 5: TXT + 32 * i}))
    ram, _ = C.call(0, seq=seq, pokes=pk, code=code, adj=adj, allow_print=True)
    return ram[FB - C.E.RAM_LO: FB - C.E.RAM_LO + W * H], ram

def fw_string(addr):
    d, base = C.fw_flat(); o = addr - base
    return d[o:d.index(b'\0', o)]

def lang_ptrs(table):
    d, base = C.fw_flat()
    return [struct.unpack_from('>I', d, table - base + 4 * i)[0] for i in range(10)]

# ---- OSD palette: 256 x u32 at 0x202db584 (copied to 0x20509cec by 0x202773d4); 0x0A RR GG BB, A=0 -> transparent
LAYER = lambda n: 0x2050a114 + (n - 1) * 0x12c00     # OSD layer n framebuffer (0x20277104)
MENU_STATE, MENU_PAINT = 0x202e15e0, 0x2029ef14      # menu state struct; paint dispatcher (layer, state, 0)
SET_LANG = 0x20284edc

def palette():
    d, base = C.fw_flat()
    return [struct.unpack_from('>I', d, 0x202db584 - base + 4 * i)[0] for i in range(256)]

def to_png(path, fb, scale=2, bg=(40, 52, 40)):
    """Write a 320x240 indexed OSD buffer as RGB PNG with the camera palette; transparent -> bg (live-view stand-in)."""
    import zlib
    pal = palette(); W, H = 320, 240
    rows = []
    for y in range(H * scale):
        r = bytearray(b'\0')
        for x in range(W * scale):
            v = pal[fb[(y // scale) * W + x // scale]]
            r += bytes(bg) if (v >> 24) == 0 else bytes(((v >> 16) & 255, (v >> 8) & 255, v & 255))
        rows.append(bytes(r))
    def ch(t, b): return struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t + b) & 0xffffffff)
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', W * scale, H * scale, 8, 2, 0, 0, 0))
                          + ch(b'IDAT', zlib.compress(b''.join(rows))) + ch(b'IEND', b''))

def menu(kind, lst, cursor, phase=0, redraw=0, lang=1, code=None, pokes=None, layer=2):
    """Paint a menu with the firmware's own painter. kind: 1 = shooting tabs (lst 0..12), 2 = SETUP, 3 = short setup.
    Returns (layer framebuffer, ram)."""
    st = MENU_STATE
    pk = {LAYER(1): bytes(0x12c00 * 3), st: bytes([lst, kind]), st + 89: bytes([cursor]),
          0x2054344c: bytes([phase]), st + 92: bytes([redraw])}
    pk.update(pokes or {})
    ram, _ = C.call(0, seq=[(FONT_INIT, {}), (SET_LANG, {4: lang}), (MENU_PAINT, {4: layer, 5: st, 6: 0})],
                    pokes=pk, code=code, allow_print=True, timeout=120)
    o = LAYER(layer) - C.E.RAM_LO
    return ram[o:o + 0x12c00], ram
