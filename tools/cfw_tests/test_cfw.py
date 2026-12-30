#!/usr/bin/env python3
"""GX200 CFW regression suite (emulator only; run from m32r-cam/work):
  python3 -I ../tools/cfw_tests/test_cfw.py [claunch3]

Runs the real firmware code of the BUILT file on the M32R simulator with the real claunch8 adjust block. RAM holds only the
sections the camera loads (emu_call.camera_segments; the unloaded stub slot is 0xFF). A test passes only on exact equality
with the stated reference; any emulator fault, timeout or mismatch fails the suite. Exit status non-zero on any failure.
"""
import os, struct, sys, tempfile, multiprocessing, concurrent.futures as cf
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import emu_call as C, gx200_cfw as F, gx200_looks as L, m32asm as M

PATH = sys.argv[1] if len(sys.argv) > 1 else '../gx200/cfw/build/claunch3'
CS, SS = C.camera_segments(PATH), C.camera_segments()
P, SEG = F.patches()
LK = L.camera_looks(); N = len(LK); BASE = F.STYLE_BASE; NPOS = 8 + N
R0 = C.E.RAM_LO
SET = 0x20026000; STY = SET + F.SET_STYLE; ADJ = bytes(C.default_adj('fw/gx200_8.bin'))
DEV, ST = 0x200D261C, 0x205E0000                  # develop setup (r4 = capture struct, r5 = mode)
POKE = 0x205d0000                                 # scratch code area for helper routines
TONE, COLOUR, TLEN, CLEN = 0x200ea7dc, 0x200ea890, 0xb0, 0xc4
FLAGS = 0x200ea4f8
AL_STRUCT, AL_FN, AL_OVR = 0x204c36b8, 0x201cafa0, 0x2043a130   # Auto Levels caller struct / builder / override
DESC = {n: a for n, (a, c) in F.HOOKS.items()}
BUF = F.LOOK['buf']
IO = list(C.E.IO_PAGES)

def regs(io):
    return {pg + o: io[p * C.E.IO_SZ + o:p * C.E.IO_SZ + o + 4] for p, pg in enumerate(IO) for o in range(0, C.E.IO_SZ, 4)}

def run(cfw, style=1, mode=7, steps=None, extra=None, trace=None, code=None):
    pk = {ST: bytes(0x100), STY: bytes([style, 3, 3, 3])}
    pk.update(extra or {})
    ram, io = C.call(0, seq=steps or [(DEV, {4: ST, 5: mode})], pokes=pk, adj=bytearray(ADJ), code=code,
                     allow_print=True, os_stub=True, timeout=60, trace=trace, segs=CS if cfw else SS)
    return ram, regs(io)

def setter(style):                  # helper routine: change only the style byte
    return M.asm(f'li32 r1,#{SET}\nldi r2,#{style}\nstb r2,@({F.SET_STYLE},r1)\njmp lr', POKE)[0]

D = (DEV, {4: ST, 5: 7})
def expected_look(stock_regs, k):
    t, m = LK[k - 1][1:]; e = dict(stock_regs)
    for i in range(8): e[0xF0349044 + 4 * i] = t[4 * i:4 * i + 4]
    for i in range(7): e[0xF034C100 + 4 * i] = m[4 * i:4 * i + 4]
    return e

def job(args):
    name, kw = args
    ram, r = run(**kw); return name, ram, r

FAILS = []
def check(label, ok, detail=''):
    print(f'{"PASS" if ok else "FAIL"}  {label}{"  " + detail if detail and not ok else ""}')
    if not ok: FAILS.append(label)

def diff(a, b): return [hex(x) for x in a if a[x] != b[x]]

def trace_counts(cfw, style, steps):
    """Run with the simulator's instruction trace; return (total instructions, {address: executions})."""
    with tempfile.NamedTemporaryFile(suffix='.tr', delete=False) as t: path = t.name
    try:
        run(cfw, style, steps=steps, trace=path)
        n, hits = 0, {}
        for line in open(path, errors='replace'):
            n += 1
            a = int(line.split()[0], 16); hits[a] = hits.get(a, 0) + 1
        return n, hits
    finally:
        os.unlink(path)

STOCK_FLUSH = (0x200d72b8, 0x200d75d4)          # entry of the stock tone / colour flush functions
def flushes(hits):
    """(stock flush calls, look flushes, skips) seen in a trace."""
    lab = F.LABELS['lookflush']; entry = F.HOOKS['lookflush'][0]
    stock = sum(hits.get(a, 0) for a in STOCK_FLUSH)
    look = hits.get(entry, 0) - hits.get(lab['stock'], 0) - hits.get(lab['skip'], 0)
    return stock, look, hits.get(lab['skip'], 0)

# ---------- menu helpers: whole firmware functions, with the row positions the shooting menus use
POSB = {0x204c4758: 5, 0x204c47d7: 5, 0x204c47a0: 4, 0x204c478e: 5, 0x204c47c3: 5, 0x204c47af: 5}
def scene(m): return [(0x201db4dc, F.rd(0x201db4dc, 8).hex(), (M.asm(f'ldi r0,#{m}', 0)[0] + bytes.fromhex('1fcef000')).hex())]      # scene getter pinned to m
MENU = {  # list row -> (load function, save function, 0x204c4501, scene mode or None)
    0x202e0dd0: (0x20201310, 0x2020648c, 1, None), 0x202e1080: (0x20200140, 0x201ff0b8, 1, 9),
    0x202e1150: (0x20200140, 0x201ff0b8, 1, 10), 0x202e1280: (0x20201b98, 0x20206ff0, 0, None),
    0x202e13b0: (0x20201b98, 0x20206ff0, 1, None), 0x202e14f0: (0x20201b98, 0x20206ff0, 2, None)}
def menu(job):
    what, cfw, row, v = job
    C.E.IO_PAGES = IO + [0xF0210000]
    pk = {k: bytes([x]) for k, x in POSB.items()}; code = []; segs = CS if cfw else SS
    kw = dict(allow_print=True, os_stub=True, timeout=60, segs=segs)
    try:
        if what in ('load', 'save'):
            load, save, mt, sc = MENU[row]; pk[0x204c4501] = bytes([mt]); code = scene(sc) if sc else []
            pk.update({r + 9: bytes([30 + i]) for i, r in enumerate(MENU)})
            if what == 'load':
                ram, _ = C.call(load, pokes={**pk, STY: bytes([v])}, code=code, **kw)
                others = [ram[r + 9 - R0] for r in MENU if r != row]
                return ram[row + 9 - R0] if others == [30 + i for i, r in enumerate(MENU) if r != row] else 'other rows changed'
            pk[row + 9] = bytes([v])
            ram, _ = C.call(save, pokes={**pk, STY: b'\x63'}, code=code, **kw); return ram[STY - R0]
        if what == 'popup_open':        # stops after the cursor bytes are stored, before the drawing calls
            code = [(0x20203db4, F.rd(0x20203db4, 8).hex(), '2eef28ef1fcef000')]
            ram, _ = C.call(0x20203cc8, pokes={STY: bytes([v])}, code=code, **kw)
            return ram[0x202e175c - R0] if ram[0x202e175c - R0] == ram[0x202e175d - R0] else 'cursor bytes differ'
        if what == 'popup_close':
            ram, _ = C.call(0x20203e24, pokes={0x202e175d: bytes([v]), STY: b'\x63'}, **kw); return ram[STY - R0]
        if what == 'popup_live':        # position switch of the live update up to its store into settings+40
            code = [(0x201f119c, F.rd(0x201f119c, 4).hex(), '1fcef000')]
            wrap = M.asm('push lr\nbl 0x201f1108\npop lr\njmp lr', POKE)[0]
            ram, _ = C.call(POKE, pokes={POKE: wrap, 0x202e175d: bytes([v]), STY: b'\x63'}, code=code, **kw)
            return ram[STY - R0]
        if what == 'getter':            # style in force; v = (style, scene flag 0x204c44e0, scene mode)
            ram, _ = C.call(0x201d9c4c, pokes={STY: bytes([v[0]]), 0x204c44e0: bytes([v[1]])}, code=scene(v[2]), **kw)
            return C.rd(ram, C.E.RESULT, '>I')
    except RuntimeError as e: return 'FAULT ' + str(e)[:90]

# ---------- popups painted and driven with key events through the camera's own window code
import osd_render as O
QP, MM = 0x202e1754, O.MENU_STATE                  # quick popup state / main menu state
UP, DOWN, LEFT, RIGHT = 19, 20, 12, 15
def ui(job):
    """('q'|'m', cfw, list index, start position, keys) -> (popup cursor, stored cursor) after the keys; repaints on every key"""
    kind, cfw, lst, row, cur, keys = job
    if kind == 'q':
        st, wid, key, init = QP, 33, 20, 0x202863e4; pk = {st: bytes([5]), st + 8: bytes([cur, cur, 1])}
    else:
        st, wid, key, init = MM, 32, 19, 0x2028a934
        base = struct.unpack('>I', F.rd(MM + 8 + 4 * lst, 4))[0]; n = (row - base) // 16 + 1
        pk = {st: bytes([lst, 1]), st + 89: bytes([n, 0]), st + 92: b'\x02', row + 9: bytes([cur])}
    pk.update({O.LAYER(1): bytes(0x12c00 * 3), 0x20543024: b'\x02'})
    seq = [(O.FONT_INIT, {}), (O.SET_LANG, {4: 1}), (0x20284768, {4: 2, 5: 0x202e1834, 6: 0}), (0x20284854, {4: 2, 5: wid, 6: st, 7: 0}),
           (0x20286f88, {4: key}), (init, {4: 0, 5: st})] + [(0x20286fbc, {4: k}) for k in keys]
    try: ram, _ = C.call(0, seq=seq, pokes=pk, segs=CS if cfw else SS, allow_print=True, os_stub=True, timeout=100)
    except RuntimeError as e: return 'FAULT ' + str(e)[:90]
    fb = ram[O.LAYER(2) - R0:O.LAYER(2) - R0 + 0x12c00]
    if sum(b != 0 for b in fb) < 5000: return 'nothing painted'
    return (ram[QP + 9 - R0],) if kind == 'q' else (ram[MM + 90 - R0], ram[row + 9 - R0])

def main():
    ex = cf.ProcessPoolExecutor(8, mp_context=multiprocessing.get_context('fork'))
    jobs = []
    for sty in list(range(8)) + [BASE, BASE + N - 1, BASE + N, 0xff]: jobs.append((('stock', sty), dict(cfw=False, style=sty)))
    for sty in list(range(8)) + [BASE + N, 0xff]:
        jobs.append((('off', sty), dict(cfw=True, style=sty)))
    for m in (0, 1, 3):
        jobs += [(('stock_m', m), dict(cfw=False, mode=m)), (('off_m', m), dict(cfw=True, mode=m))]
    for k in range(1, N + 1):
        jobs.append((('look', k), dict(cfw=True, style=BASE + k - 1)))
        for v in (3, 0xff): jobs.append((('old', k, v), dict(cfw=True, style=BASE + k - 1, extra={SET + 0x802: bytes([v])})))
    R = {n: (ram, r) for n, ram, r in ex.map(job, jobs, chunksize=4)}

    print('== 1. stock styles = stock firmware (full image-processor register dump)')
    for sty in list(range(8)) + [BASE + N, 0xff]:
        d = diff(R[('stock', sty)][1], R[('off', sty)][1]); check(f'style {sty}', not d, str(d[:6]))
    for m in (0, 1, 3):
        d = diff(R[('stock_m', m)][1], R[('off_m', m)][1]); check(f'mode {m}', not d, str(d[:6]))
    for sty in (BASE, BASE + N - 1, BASE + N, 0xff):
        d = diff(R[('stock', sty)][1], R[('stock', 1)][1]); check(f'stock firmware develops an unknown style {sty} as Normal', not d)

    print('== 2. each look = Normal with exactly its own tone curve + matrix, nothing else')
    for k in range(1, N + 1):
        e = expected_look(R[('stock', 1)][1], k)
        d = diff(R[('look', k)][1], e); check(f'look {k} {LK[k - 1][0]}', not d, str(d[:6]))
        d = [diff(R[('old', k, v)][1], e) for v in (3, 0xff)]
        check(f'look {k}: the dropped Look Strength byte settings+0x802 has no effect', not any(d), str(d)[:90])
        if LK[k - 1][0] in ('Tri-X 400', 'HP5 Plus', 'Hi-Contrast'):
            r = R[('look', k)][1]
            check(f'look {k}: chroma rows are 0', all(r[a] == bytes(4) for a in (0xF034C108, 0xF034C10C)) and
                  r[0xF034C104][2:] == r[0xF034C110][2:] == bytes(2))

    print('== 2b. every setup mode, reached from boot and after a mode-7 develop with the look: a look changes only what stock takes from the style')
    # rule stated independently of the generator: curve only where stock loads a develop curve, matrix only where stock's is RGB -> YCbCr
    MODES = list(range(12)) + [12, 15, 22, 25, 30, 31, 57]; TA, MA = [0xF0349044 + 4 * i for i in range(8)], [0xF034C100 + 4 * i for i in range(7)]
    SEQ = {'boot': lambda m: [(DEV, {4: ST, 5: m})], 'after 7': lambda m: [D, (DEV, {4: ST, 5: m})], '7 again': lambda m: [D, (DEV, {4: ST, 5: m}), D]}
    lk = (1, 6, 8, 9, 10); J2 = [(w, m, 0) for w in SEQ for m in MODES] + [(w, m, k) for w in SEQ for m in MODES for k in lk]
    out2 = dict(zip(J2, ex.map(run, [bool(k) for _, _, k in J2], [BASE + k - 1 if k else 1 for _, _, k in J2], [7] * len(J2), [SEQ[w](m) for w, m, _ in J2], chunksize=4)))
    for m in MODES:
        s0 = out2['boot', m, 0][1]; tone_ok = b''.join(s0[a] for a in TA) == L.STOCK_TONE; mat_ok = b''.join(s0[a] for a in MA) == L.STOCK_MATRIX; bad = []
        for k in lk:
            for w in SEQ:
                e = dict(out2[w, m, 0][1]); f = expected_look(e, k); t7 = w == '7 again'
                for a in TA:
                    if tone_ok or t7: e[a] = f[a]
                for a in MA:
                    if mat_ok or t7: e[a] = f[a]
                d = diff(out2[w, m, k][1], e)
                if d: bad.append((k, w, d[:3]))
        check(f'mode {m}: look curve {"used" if tone_ok else "NOT used"}, look matrix {"used" if mat_ok else "NOT used"}', not bad, str(bad[:4]))

    print('== 3. only the style byte changes between two develops')
    clean = lambda sty: R[('look', sty - BASE + 1)][1] if BASE <= sty < BASE + N else R[('stock', sty)][1]
    sw = [(9, 1), (1, 9), (8, 13), (15, 8), (13, 3), (13, 0), (9, 7), (9, 9)]
    res = ex.map(run, [True] * len(sw), [a for a, b in sw], [7] * len(sw), [[D, (POKE, {}), D]] * len(sw), [{POKE: setter(b)} for a, b in sw])
    for (a, b), (_, r) in zip(sw, res):
        d = diff(r, clean(b)); check(f'style {a} -> {b}', not d, str(d[:6]))
    scn = [(0x201d9c4c, F.rd(0x201d9c4c, 8).hex(), '60011fce' + 'f000f000')]
    _, r = run(True, 9, code=scn); d = diff(r, R[('stock', 1)][1])
    check('scene modes (style getter answers 1): a selected look is not applied', not d, str(d[:6]))

    print('== 4. stock structs never written; stock styles leave all RAM identical to stock (2 develops)')
    skip = set()
    for a, d in list(SEG.items()) + [(a, bytes.fromhex(n)) for a, o, n in P]: skip.update(range(a - R0, a - R0 + len(d)))
    for l in (0x20091c00, 0x200c8c00, 0x20276000, 0x20276400): skip.update(range(l - R0, l - R0 + 0x400))   # never loaded in stock (0xFF here)
    def ram_stock(sty): return run(False, sty, steps=[D, D])[0]
    for sty in (1, 0, 7):
        s, c = ram_stock(sty), run(True, sty, steps=[D, D])[0]
        d = [hex(i + R0) for i in range(0x5e0000) if s[i] != c[i] and i not in skip]
        check(f'style {sty}: RAM outside CFW code/data == stock', not d, str(d[:6]))
    s = ram_stock(1)
    for k in (1, 6, 8):
        c, _ = run(True, BASE + k - 1, steps=[D, D])
        ok = all(c[a - R0:a - R0 + n] == s[a - R0:a - R0 + n] for a, n in ((TONE, TLEN), (COLOUR, CLEN), (FLAGS, 4)))
        check(f'look {k}: tone/colour structs and dirty flags == stock', ok)

    print('== 5. tone getter 0x200d7284 (used by Auto Levels and the curve readers)')
    for sty in (1, 9, BASE + N):
        ram, _ = run(True, sty, steps=[D, (0x200d7284, {4: POKE + 0x100})])
        got = C.rd(ram, C.SEQ_RESULTS + 4, '>I'); cnt = C.rd(ram, POKE + 0x100, '>H')
        want = BUF['tone'] if BASE <= sty < BASE + N else TONE
        check(f'style {sty}: returns {want:#x}, count 44', got == want and cnt == 44, f'got {got:#x} count {cnt}')

    print('== 6. Auto Levels override path (identity LUT): the look survives, stock styles == stock')
    lut = {AL_STRUCT + 1056: bytes(range(256))}
    steps = [D, (AL_FN, {4: AL_STRUCT, 5: 0x10000}), D]
    for sty in (1, 7, 9, 13):
        ram, r = run(True, sty, steps=steps, extra=lut); look = sty >= BASE
        ss, sr = run(False, sty, steps=steps, extra=lut)
        ovr = ram[AL_OVR - R0 + 0x44:AL_OVR - R0 + 0x64]
        want = LK[sty - BASE][1] if look else ss[AL_OVR - R0 + 0x44:AL_OVR - R0 + 0x64]
        ok = ovr == want and (diff(r, clean(sty)) == [] if look else diff(r, sr) == [])
        check(f'style {sty}: override curve and registers as expected', ok)

    print('== 7. no freeze / no extra flushes (simulator instruction trace)')
    n_s1, h_s1 = trace_counts(False, 1, [D]); n_s2, h_s2 = trace_counts(False, 1, [D, D])
    n_o2, h_o2 = trace_counts(True, 1, [D, D])
    n_l1, h_l1 = trace_counts(True, 9, [D]); n_l2, h_l2 = trace_counts(True, 9, [D, D])
    s1, s2 = flushes(h_s1)[0], flushes(h_s2)[0]
    o = flushes(h_o2); l1 = flushes(h_l1); l2 = flushes(h_l2)
    check(f'Off: stock flush calls {o[0]} == stock {s2}, no look flushes', o[0] == s2 and o[1] == 0, str(o))
    check(f'look, 1st develop: {l1[1]} look flushes (stock flushed {s1}; look newly selected -> both sites)', l1[1] == 2 and l1[0] == 0, str(l1))
    check(f'look, 2nd develop: {l2[1] - l1[1]} look flushes == stock 2nd-develop flushes {s2 - s1}', l2[1] - l1[1] == s2 - s1 and l2[0] == 0, str(l2))
    check(f'Off adds {n_o2 - n_s2} insns over 2 develops (stock {n_s2})', n_o2 - n_s2 <= 2 * 2 * 80)
    per_look = (n_l1 - n_s1) / 2
    check(f'look flush costs ~{per_look:.0f} insns each (struct copy + patch), 2nd develop adds {(n_l2 - n_s2) - (n_l1 - n_s1)}',
          per_look < 1300 and (n_l2 - n_s2) - (n_l1 - n_s1) <= (s2 - s1) * 1300 + 2 * 80)

    print('== 8. SETUP row Min. Shutter (init/apply), USB row at its new address')
    init_at = DESC['setup_init']; wrap = M.asm(f'push r8\nbra {init_at:#x}', POKE)[0]
    USB_NEW, USB_OLD = 0x202e8111, 0x202e8101
    for ms in (0, 4, 2, 5, 0xff, 1):
        ram, _ = C.call(POKE, pokes={POKE: wrap, SET + 0x800: bytes([ms]), USB_NEW: b'\x2a'}, segs=CS, allow_print=True, os_stub=True)
        want = (ms + 1 if ms < 5 else 1, 0x2a); got = (ram[0x202e8101 - R0], ram[USB_NEW - R0])
        check(f'init settings {ms} -> row {want[0]}, USB row untouched', got == want, str(got))
    apply = lambda cfw, pk: C.call(0x2023b290, pokes=pk, segs=CS if cfw else SS, allow_print=True, timeout=60, os_stub=True)[0]
    s = apply(False, {})
    for cur in (1, 2, 5, 0, 6, 99):
        c = apply(True, {0x202e8101: bytes([cur])}); want = cur - 1 if 1 <= cur <= 5 else 0
        d = [i for i in range(0x1000) if s[SET - R0 + i] != c[SET - R0 + i]]
        check(f'apply cur {cur} -> settings[0x800] = {want}, nothing else differs',
              c[SET - R0 + 0x800] == want and d == ([0x800] if want else []), f'{c[SET - R0 + 0x800]} {d}')
    for cur in (1, 2, 0, 3, 99):              # the moved USB row must act exactly like the stock one
        adj = {0x20022000 + 208: b'\x00\x01'}
        a, c = apply(False, {**adj, USB_OLD: bytes([cur])}), apply(True, {**adj, USB_NEW: bytes([cur]), 0x202e8101: b'\x01'})
        same = a[SET - R0:SET - R0 + 0x1000] == c[SET - R0:SET - R0 + 0x1000] and a[USB_OLD - R0] == c[USB_NEW - R0]
        check(f'apply USB cur {cur}: settings block and row == stock', same, f'{a[USB_OLD - R0]} {c[USB_NEW - R0]}')
    check('SETUP count 31, date-picker block and its pointer are stock',
          s[0x202e1636 - R0] == 30 and c[0x202e1636 - R0] == 31 and all(s[x - R0:x - R0 + n] == c[x - R0:x - R0 + n] for x, n in ((0x202e8118, 0x90), (0x202e8204, 4))))

    print('== 9. Min. Shutter (LoTv) unchanged')
    for sval, tv in ((0, None), (1, 79), (2, 95), (3, 111), (4, 127), (5, None), (0xff, None)):
        out = []
        for cfw in (False, True):
            pk = {0x204be182: bytes([8]), SET + 0x800: bytes([sval])}
            ram, _ = C.call(0, seq=[(0x201941bc, {}), (0x20193dc8, {})], adj=bytearray(ADJ), pokes=pk, segs=CS if cfw else SS)
            out.append(C.rd(ram, 0x204be058, '>h'))
        check(f'settings[0x800] = {sval}: LoTv {out[1]} (stock {out[0]})', out[1] == (out[0] if tv is None else tv))

    print('== 10. Image Settings list: the camera\'s own load / save functions, all six lists + quick popup')
    code2pos = {7: 1, 0: 2, 1: 3, 2: 4, 3: 5, 6: 6, 4: 7, 5: 8}; code2pos.update({BASE + i: 9 + i for i in range(N)})
    pos2code = {p: c for c, p in code2pos.items()}
    codes = sorted(code2pos) + [BASE + N, 0xff]; J = []
    for row in MENU:
        J += [('load', True, row, c) for c in codes] + [('load', False, row, c) for c in range(8)]
        J += [('save', True, row, p) for p in pos2code] + [('save', False, row, p) for p in range(1, 9)]
    J += [('popup_open', True, 0, c) for c in codes] + [('popup_open', False, 0, c) for c in range(8)]
    for w in ('popup_close', 'popup_live'):
        J += [(w, True, 0, p) for p in list(pos2code) + [0, NPOS + 1]] + [(w, False, 0, p) for p in list(range(9)) + [9]]
    out = dict(zip(J, ex.map(menu, J, chunksize=8)))
    def group(label, sel, want):
        bad = [(j[3], out[j]) for j in J if sel(j) and out[j] != want(j)]; n = sum(1 for j in J if sel(j))
        check(f'{label}: {n} cases', n > 0 and not bad, str(bad[:5]))
    for cfw in (False, True):
        who = 'CFW  ' if cfw else 'stock'
        for row in MENU:
            group(f'{who} list row {row:#x}: style -> position', lambda j: j[:3] == ('load', cfw, row), lambda j: code2pos.get(j[3], 1))
            group(f'{who} list row {row:#x}: position -> style', lambda j: j[:3] == ('save', cfw, row), lambda j: pos2code[j[3]])
        group(f'{who} quick popup opens on the right entry', lambda j: j[:2] == ('popup_open', cfw), lambda j: code2pos.get(j[3], 1))
        group(f'{who} quick popup close stores the style', lambda j: j[:2] == ('popup_close', cfw),
              lambda j: pos2code.get(j[3], 7) if cfw or j[3] <= 8 else 7)
        group(f'{who} quick popup live update stores the style', lambda j: j[:2] == ('popup_live', cfw),
              lambda j: pos2code.get(j[3], 5) if cfw or j[3] <= 8 else 5)
    for v, want in (((9, 0, 0), 9), ((9, 1, 0), 9), ((9, 1, 1), 1), ((9, 1, 6), 1), ((15, 2, 1), 15)):
        got = menu(('getter', True, 0, v)); check(f'style getter (style, flag, scene) {v} -> {want}', got == want, str(got))

    print('== 11. popups painted and driven with key events (widget dispatcher 0x20286fbc): every entry, no fault')
    lists = [(l, r) for l in range(13) for r in F.STYLE_ROWS
             if 0 <= r - struct.unpack('>I', F.rd(MM + 8 + 4 * l, 4))[0] < 16 * F.rd(0x202e1628 + l, 1)[0]]
    check(f'every Image Settings row is in a menu list: {[(l, hex(r)) for l, r in lists]}', {r for _, r in lists} == set(F.STYLE_ROWS))
    J = []
    for cfw, n in ((False, 8), (True, NPOS)):
        J += [(('q', cfw, 0, 0, p, ()), (p,)) for p in range(1, n + 1)]                          # opened on every entry
        J += [(('q', cfw, 0, 0, p, (DOWN,)), (p % n + 1,)) for p in range(1, n + 1)]             # down, wraps at the end
        J += [(('q', cfw, 0, 0, p, (UP,)), ((p - 2) % n + 1,)) for p in range(1, n + 1)]
        for l, r in lists:
            J += [(('m', cfw, l, r, p, (RIGHT,)), (p, p)) for p in range(1, n + 1)]              # popup opened on every entry
            J += [(('m', cfw, l, r, p, (RIGHT, DOWN, LEFT)), (0, min(p + 1, n))) for p in range(1, n + 1)]   # move + confirm
        J += [(('m', cfw, *lists[0], 1, (RIGHT,) + (DOWN,) * (n + 1) + (LEFT,)), (0, n))]         # scroll through all of them
        J += [(('m', cfw, *lists[0], p, (RIGHT, RIGHT, LEFT)), (0, p)) for p in range(9, n + 1)]  # right on a look: no sub-menu
    out = list(ex.map(ui, [j for j, _ in J], chunksize=4))
    for cfw in (False, True):
        for kind, name in (('q', 'quick popup'), ('m', 'main menu popup')):
            sel = [(j, w, o) for (j, w), o in zip(J, out) if j[0] == kind and j[1] == cfw]
            bad = [(j[2:], w, o) for j, w, o in sel if w != o]
            check(f'{"CFW  " if cfw else "stock"} {name}: {len(sel)} cases', not bad, str(bad[:4]))

    print(f'\n{len(FAILS)} FAILED' if FAILS else '\nALL PASS')
    return 1 if FAILS else 0

if __name__ == '__main__':
    sys.exit(main())
