#!/usr/bin/env python3
"""GX200: do the camera's own update checks accept the CFW claunch3? (run from m32r-cam/work)
  python3 -I ../tools/gx200_cfw_accept.py [claunch3]
Runs firmware code in the simulator on the real file bytes: checksum routine 0x2005289c over the data region == hdr+0x16c;
MAIN header check 0x200528c0(hdr, file size) == 0, with negative controls that must be rejected.
NOT covered: size check op, file scanner, writer. No camera is touched."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import emu_call as C, claunch as K
BUF, SUM, HDR = 0x20600000, 0x2005289c, 0x200528c0
C.E.RAM_SZ = 0x1000000
HDRPTR = (bytes.fromhex('60002044') + bytes.fromhex('1fcef000')).hex()     # st r0(=0),@r4 ; jmp lr : no installed header
bad = 0
def ck(ok, msg):
    global bad; bad += not ok; print(('PASS  ' if ok else 'FAIL  ') + msg)
def rd(a, n): return next(b[a - l:a - l + n] for l, b in C.file_segments() if l <= a < l + len(b))
def header(name, raw, accept):
    """0x20052818 (is the INSTALLED main header valid? reads flash) is stubbed both ways; the result must not depend on it."""
    res = []
    for ret in ('60001fce', '60ff1fce'):                         # ldi r0,#0 / #-1 -> jmp lr
        ram, _ = C.call(HDR, r4=BUF, r5=len(raw), pokes={BUF: bytes(raw[:0x200])}, os_stub=True, allow_print=True,
                        code=[(0x20052818, rd(0x20052818, 4).hex(), ret), (0x200524a4, rd(0x200524a4, 8).hex(), HDRPTR)])
        res.append(C.rd(ram, C.E.RESULT, '>i'))
    ck(all((r == 0) == accept for r in res), f'{name}: header check returns {res}, expected {"accept" if accept else "reject"}')

path = sys.argv[1] if len(sys.argv) > 1 else '../gx200/cfw/build/claunch3'
cfw, stock = K.load(path), K.load('fw/gx200_3.bin')
for name, raw in (('stock', stock), ('CFW', cfw)):
    d = bytes(raw[0x200:]); ram, _ = C.call(SUM, r4=BUF, r5=0, r6=len(d), pokes={BUF: d}, timeout=300)
    got = C.rd(ram, C.E.RESULT, '>I'); ck(got == K.stored_sum(raw), f'{name}: checksum routine {got:#x} == stored {K.stored_sum(raw):#x}')
header('stock (control)', stock, True); header('CFW', cfw, True)
for name, f in (('CFW, model-name byte changed', lambda b: b.__setitem__(5, b[5] ^ 1)), ('CFW, sub-type 1 -> 2', lambda b: b.__setitem__(0x11, 2)),
                ('CFW, stale length field', lambda b: struct.pack_into('>I', b, 0x168, len(b) - 2))):
    b = bytearray(cfw); f(b); header(name + ' (negative control)', b, False)
ck(len(cfw) == len(stock), f'file length unchanged ({len(cfw)} B)')
print('RESULT:', 'PASS' if not bad else f'FAIL ({bad})'); sys.exit(bad != 0)
