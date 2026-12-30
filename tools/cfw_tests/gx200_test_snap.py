#!/usr/bin/env python3
"""GX200 snap distances: the camera's own code, run on the BUILT file (run from m32r-cam/work).

  python3 -I ../tools/cfw_tests/gx200_test_snap.py [claunch3]

Only the sections the camera loads are in RAM (emu_call.camera_segments). Covers: the setter, every code -> position
switch (shooting menus + ADJ popup), menu save, ADJ popup commit and live scroll, the five lens-distance loads,
restore defaults, and both popups painted and key-driven at every position."""
import os, sys, struct, concurrent.futures as cf, multiprocessing
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import emu_call as C, m32asm as M, osd_render as O
import gx200_cfw as F, gx200_cfw_snap as S

FILE = sys.argv[1] if len(sys.argv) > 1 else '../gx200/cfw/build/claunch3'
P, SEG = F.patches()
CS = C.camera_segments(FILE)
R0 = C.E.RAM_LO
SET = 0x20026000
FOC, DIST = SET + 83, SET + S.SET_DIST
POKE, OUT = 0x205C0000, 0x205D0000          # scratch code / results, clear of the harness (emu_nr STRUCT..STACK)
C.E.IO_PAGES = list(C.E.IO_PAGES) + [0xF0210000]
ADJ = bytearray(C.default_adj())                 # Ricoh's defaults; set ADJROM=<your ADJROM.DAT> to test a camera's own dump
if os.environ.get('ADJROM'):
    dump = open(os.environ['ADJROM'], 'rb').read(); ADJ[:len(dump)] = dump
CAM_WORD = struct.unpack_from('>H', ADJ, 0x892)[0]
WORDS = [1024, 683, 512, CAM_WORD, 205]     # expected lens word for distance 1..5
ROWS = list(S.ROWS)
# focus row -> (byte holding its row number in the list, list base); read at each load / save site
FROW = {0x202e0da0: (0x204c4749, 0x202e0d90), 0x202e0ef0: (0x204c4762, 0x202e0ed0), 0x202e0f30: (0x204c476d, 0x202e0f20),
        0x202e1060: (0x204c4795, 0x202e1050), 0x202e1250: (0x204c47a5, 0x202e1240), 0x202e1380: (0x204c47b9, 0x202e1370),
        0x202e14c0: (0x204c47ce, 0x202e14b0)}
INDEX = {b: (row - base) // 16 + 1 for row, (b, base) in FROW.items()}
LOADS = (0x20200140, 0x20201150, 0x20201310, 0x20201b98)
SAVES = (0x201fedd4, 0x201ff0b8, 0x2020648c, 0x20206ff0)
CTX = [(mt, sc) for mt in (0, 1, 2) for sc in (None, 9, 10)]     # 0x204c4501, pinned scene mode

def ram_rd(a, n):                            # bytes as the built file puts them in RAM
    for load, b in CS:
        if load <= a < load + len(b): return b[a - load:a - load + n]
    raise KeyError(hex(a))
def asm_at(a, src): return (a, ram_rd(a, len(M.asm(src, a)[0])).hex(), M.asm(src, a)[0].hex())
def ret(fn, value): return asm_at(fn, f'ldi r0,#{value}\njmp lr')
def call(target, pokes, code=(), **kw):
    kw.setdefault('allow_print', True); kw.setdefault('os_stub', True); kw.setdefault('timeout', 90)
    ram, _ = C.call(target, pokes=pokes, code=list(code), segs=CS, adj=kw.pop('adj', ADJ), **kw)
    return ram

def expected_pos(code, dist, mf):
    """list position for setting `code` with distance `dist` (0/junk = 4)"""
    d = dist if 1 <= dist <= 5 else S.DIST_DEFAULT
    tab = S.FOCUS5 if mf else S.FOCUS4
    return tab.index(2 | d << 4 if code == 2 else code, 1)

def t_setter(job):
    pos, mf, start = job
    v = (S.FOCUS5 if mf else S.FOCUS4)[pos]
    ram = call(S.FOCUS_SET, {FOC: b'\x63', DIST: bytes([start])}, r4=v)
    got = (ram[FOC - R0], ram[DIST - R0]); want = (v & 15, v >> 4 if v >> 4 else start)
    return f'setter value {v:#04x} start dist {start}: {got}', got == want

def list_pokes(mt, scene):
    return ({**{b: bytes([v]) for b, v in INDEX.items()}, 0x204c4501: bytes([mt])}, [ret(0x201db4dc, scene)] if scene else [])

def t_load(job):
    """a load function must put the right position in every focus row it writes (others keep their sentinel)"""
    fn, mt, scene, code, dist = job
    pk, cd = list_pokes(mt, scene)
    pk.update({FOC: bytes([code]), DIST: bytes([dist]), **{r + 9: bytes([30 + i]) for i, r in enumerate(ROWS)}})
    try: ram = call(fn, pk, cd)
    except RuntimeError as e: return f'load {fn:#x} mt{mt} scene{scene}: {str(e)[:80]}', None
    wrote = [r for i, r in enumerate(ROWS) if ram[r + 9 - R0] != 30 + i]
    out = [(hex(r), ram[r + 9 - R0], expected_pos(code, dist, S.ROWS[r] == 5)) for r in wrote if not (code == 1 and S.ROWS[r] == 4)]
    ok = all(g == w for _, g, w in out)
    return f'menu load {fn:#x} mt{mt} scene{scene} focus {code} dist {dist}: {out}', ok, ('L', wrote)

def t_save(job):
    """set one focus row's cursor, run a save function: either it does not handle that row or it stores exactly"""
    fn, mt, scene, row, pos = job
    pk, cd = list_pokes(mt, scene)
    mf = S.ROWS[row] == 5
    pk.update({r + 9: b'\x01' for r in ROWS}); pk.update({row + 9: bytes([pos]), FOC: b'\x07', DIST: b'\x00'})
    try: ram = call(fn, pk, cd)
    except RuntimeError as e: return f'save {fn:#x} mt{mt} scene{scene}: {str(e)[:80]}', None
    v = (S.FOCUS5 if mf else S.FOCUS4)[pos]
    got = (ram[FOC - R0], ram[DIST - R0]); want = (v & 15, v >> 4)
    if got[0] in (7, 0) and got[1] == 0 and pos != 1: return f'row {row:#x} not stored by {fn:#x} mt{mt} scene{scene}', None
    if pos == 1: return None
    return f'menu save {fn:#x} mt{mt} scene{scene} row {row:#x} pos {pos}: focus,dist {got} want {want}', got == want, ('S', [row])

def t_open(job):
    code, dist, mf = job
    stop = (0x202039c4, ram_rd(0x202039c4, 8).hex(), '2eef28ef1fcef000')   # pop lr; pop r8; jmp lr, before drawing
    cd = [stop, ret(0x201db560, 1 if not mf else 0)]
    if not mf: cd.append(ret(0x201db4dc, 10))
    ram = call(0x20203844, {FOC: bytes([code]), DIST: bytes([dist])}, cd)
    got = (ram[0x202e1754 - R0], ram[0x202e175d - R0])
    if not mf:                                          # that mode's no-MF popup (kind 16) is chosen when 0x201db560 == 0
        return None
    want = (6, expected_pos(code, dist, True))
    return f'ADJ popup open focus {code} dist {dist}: (kind, cursor) {got} want {want}', got == want

def t_open_nomf(job):
    code, dist = job
    stop = (0x202039c4, ram_rd(0x202039c4, 8).hex(), '2eef28ef1fcef000')
    ram = call(0x20203844, {FOC: bytes([code]), DIST: bytes([dist])},
               [stop, ret(0x201db560, 1), ret(0x201db4dc, 0)])
    got = (ram[0x202e1754 - R0], ram[0x202e175d - R0]); want = (16, expected_pos(code, dist, False))
    return f'ADJ popup open (no MF) focus {code} dist {dist}: {got} want {want}', got == want

def t_commit(pos):
    ram = call(0x20203a34, {0x202e175d: bytes([pos]), FOC: b'\x00', DIST: b'\x00'}, [ret(0x201db560, 0)])
    v = S.FOCUS5[pos]; got = (ram[FOC - R0], ram[DIST - R0]); want = (v & 15, v >> 4)
    return f'ADJ popup confirm pos {pos}: {got} want {want}', got == want

def t_live(job):
    pos, mf, start = job
    # enter the live update at its position load, leave right after the hooked pair with r3 stored
    cd = [asm_at(0x201f02c4, f'li32 r0,#{OUT}\nst r3,@r0\npop lr\njmp lr'),
          ret(0x201db560, 0 if mf else 1), ret(0x201db4dc, 0)]
    wrap = M.asm('push lr\nbl 0x201f0244\npop lr\njmp lr', POKE)[0]
    ram = call(POKE, {POKE: wrap, 0x202e175d: bytes([pos]), DIST: bytes([start])}, cd)
    tab = S.FOCUS5 if mf else S.FOCUS4; v = tab[pos]
    stock = {0: 1, 6: 2, 1: 3, 2: 4, 3: 5}[v & 15]
    got = (C.rd(ram, OUT, '>I'), ram[DIST - R0]); want = (stock, v >> 4 if v >> 4 else start)
    return f'ADJ live scroll {"MF" if mf else "no-MF"} pos {pos} (start dist {start}): (case, dist) {got} want {want}', got == want

def t_live_full(job):
    """the whole live-update routine: is 'focus changed' sent to the camera task (0x201f1b68) or skipped (0x201f1bbc)?"""
    c0, d0, pos, mf = job
    done = lambda n: f'li32 r0,#{OUT}\nldi r1,#{n}\nst r1,@r0\npop lr\npop r12\npop r11\npop r10\npop r9\npop r8\njmp lr'
    cd = [asm_at(0x201f1b68, done(1)), asm_at(0x201f1bbc, done(2)), ret(0x201db560, 0 if mf else 1), ret(0x201db4dc, 0)]
    cd += [ret(f, 0) for f in (0x2020ad68, 0x2020e274, 0x2027c774)]
    ram = call(0x201f0088, {0x2024a27c: struct.pack('>I', 7), 0x202e175d: bytes([pos]), FOC: bytes([c0]), DIST: bytes([d0])}, cd)
    v = (S.FOCUS5 if mf else S.FOCUS4)[pos]; got = (ram[FOC - R0], ram[DIST - R0], C.rd(ram, OUT, '>I'))
    same = (v & 15) == c0 and (c0 != 2 or v >> 4 == (d0 or S.DIST_DEFAULT))
    want = (v & 15, v >> 4 if v >> 4 else d0, 2 if same else 1)
    return f'live full {"MF" if mf else "no-MF"} focus {c0} dist {d0} -> pos {pos}: (focus, dist, 1 = told / 2 = skipped) {got} want {want}', got == want

GETTER_FN = 0x20126d94
def t_lens(job):
    site, mode, dist = job
    want = WORDS[(dist if 1 <= dist <= 5 else S.DIST_DEFAULT) - 1]
    pk = {S.FOCUS_MODE: bytes([mode]), FOC: bytes([mode]), DIST: bytes([dist])}
    # 0x2009294c is the callee that receives the distance word in r4: replace it with "store r4"
    rec = asm_at(0x2009294c, f'li32 r0,#{OUT}\nst r4,@r0\njmp lr')
    if site == 'fallback' and mode != 2: want = CAM_WORD   # not SNAP: the stock word
    if site == 'apply':                                  # 0x20096834: word chosen by the mode struct
        ram = call(0x20096834, pk, [rec]); got = C.rd(ram, OUT, '>I')
        want = {2: want, 3: struct.unpack_from('>H', ADJ, 0x894)[0]}[mode]
    elif site in ('change1', 'change2'):                 # 0x20094aec: two loads
        at = 0x20094b00 if site == 'change1' else 0x20094b14
        cont = asm_at(at + 4, f'li32 r0,#{OUT}\nst r4,@r0\npop lr\npop r9\npop r8\njmp lr')
        ram = call(0x20094aec, pk, [cont]);
        got = C.rd(ram, OUT, '>I')
    elif site == 'get':                                  # 0x200d2130
        cont = asm_at(0x200d2158, f'li32 r1,#{OUT}\nst r0,@r1\npop lr\npop r8\njmp lr')
        ram = call(0x200d2130, pk, [cont]); got = C.rd(ram, OUT, '>I')
    else:                                                # 0x20126d94: value returned in r0
        struct_at = 0x205C8000
        cd = [asm_at(0x2015f214, f'li32 r0,#{struct_at}\njmp lr')]
        pk[struct_at] = bytes([0, 0, 0, mode]) + bytes(40)
        ram = call(GETTER_FN, pk, cd); got = C.rd(ram, C.E.RESULT, '>I')
        if mode == 3: want = struct.unpack_from('>H', ADJ, 0x894)[0]
    return f'lens {site} mode {mode} dist {dist}: {got} want {want}', got == want

def t_defaults(dist):
    wrap = M.asm('push lr\nbl 0x201d87b8\npop lr\njmp lr', POKE)[0]
    cont = asm_at(0x201d87c8, 'pop lr\njmp lr')
    ram = call(POKE, {POKE: wrap, DIST: bytes([dist]), SET + 40: b'\x09'}, [cont])
    got = (ram[DIST - R0], ram[SET + 40 - R0])
    return f'restore defaults from dist {dist}: (dist, image setting) {got}', got == (0, 1)

# ---------- popups painted and key-driven through the camera's own window code
QP, MM = 0x202e1754, O.MENU_STATE
UP, DOWN, LEFT, RIGHT = 19, 20, 12, 15     # main menu: Right opens the drop-down, Left confirms
def ui(job):
    kind, row, cur, keys, png = job
    mf = S.ROWS.get(row, 5) == 5
    if kind == 'q':
        st, wid, key, init = QP, 33, 20, 0x202863e4; pk = {st: bytes([6 if mf else 16]), st + 8: bytes([cur, cur, 1])}
    else:
        st, wid, key, init = MM, 32, 19, 0x2028a934
        base, lst = max((b, l) for l, b in ((l, struct.unpack('>I', F.rd(MM + 8 + 4 * l, 4))[0]) for l in range(10)) if b <= row)
        n = (row - base) // 16 + 1
        pk = {st: bytes([lst, 1]), st + 89: bytes([n, 0]), st + 92: b'\x02', row + 9: bytes([cur])}
        keys = (RIGHT,) + keys
    pk.update({O.LAYER(1): bytes(0x12c00 * 3), 0x20543024: b'\x02'})
    seq = [(O.FONT_INIT, {}), (O.SET_LANG, {4: 1}), (0x20284768, {4: 2, 5: 0x202e1834, 6: 0}),
           (0x20284854, {4: 2, 5: wid, 6: st, 7: 0}), (0x20286f88, {4: key}), (init, {4: 0, 5: st})] + [(0x20286fbc, {4: k}) for k in keys]
    ram = call(0, pk, seq=seq, timeout=120)
    fb = ram[O.LAYER(2) - R0:O.LAYER(2) - R0 + 0x12c00]
    painted = sum(b != 0 for b in fb) > 3000
    if png: O.to_png(png, fb)
    n = S.NF5 if mf else S.NF4
    if kind == 'q':
        got = ram[QP + 9 - R0]; ok = painted and 1 <= got <= n and (len(keys) > 0 or got == cur)
    else:                                                 # (drop-down cursor, stored row cursor); 0 = closed
        got = (ram[MM + 90 - R0], ram[row + 9 - R0])
        if keys == (RIGHT,): ok = painted and got == (cur, cur)
        else: ok = painted and got[0] == 0 and 1 <= got[1] <= n
    return f'{"ADJ" if kind == "q" else "menu"} popup row {row:#x} from {cur} keys {keys}: {got}, painted {painted}', ok, (kind, row, cur, tuple(keys), got)

def run(job):
    fn, arg = job
    try:
        r = globals()[fn](arg)
        return None if r is None else r
    except (RuntimeError, StopIteration) as e:
        return f'{fn} {arg}: FAULT {str(e)[:120]}', False

def jobs():
    J = []
    for mf in (True, False):
        for pos in range(1, (S.NF5 if mf else S.NF4) + 1):
            J += [('t_setter', (pos, mf, s)) for s in (0, 2)]
            J += [('t_live', (pos, mf, s)) for s in (0, 2)]
    for mf in (True, False):
        starts = [(c, 0) for c in (0, 6, 3) + ((1,) if mf else ())] + [(2, d) for d in (0, 1, 2, 3, 4, 5)]
        J += [('t_live_full', (c, d, p, mf)) for c, d in starts for p in range(1, (S.NF5 if mf else S.NF4) + 1)]
    for fn in LOADS:
        J += [('t_load', (fn, mt, sc, c, d)) for mt, sc in CTX for c, d in [(0, 0), (6, 0), (1, 0), (3, 0)] + [(2, d) for d in (0, 1, 2, 3, 4, 5, 6, 255)]]
    for fn in SAVES:
        J += [('t_save', (fn, mt, sc, r, p)) for mt, sc in CTX for r in ROWS for p in range(2, (S.NF5 if S.ROWS[r] == 5 else S.NF4) + 1)]
    states = [(0, 0), (6, 0), (3, 0)] + [(2, d) for d in (0, 1, 2, 3, 4, 5, 9)]
    J += [('t_open', (c, d, True)) for c, d in states + [(1, 0)]] + [('t_open_nomf', s) for s in states]
    J += [('t_commit', p) for p in range(1, S.NF5 + 1)]
    for site, modes in (('apply', (2, 3)), ('change1', (2,)), ('change2', (2,)), ('get', (2,)), ('fallback', (2, 0))):
        J += [('t_lens', (site, m, d)) for m in modes for d in (0, 1, 2, 3, 4, 5, 77)]
    J += [('t_defaults', d) for d in (0, 1, 5)]
    return J

if __name__ == '__main__':
    os.makedirs('../gx200/mockups/snap', exist_ok=True)
    U = []
    for mf, row in ((True, 0x202e0da0), (False, 0x202e0f30)):
        n = S.NF5 if mf else S.NF4; tag = 'mf' if mf else 'nomf'
        for kind, name in (('m', 'menu'), ('q', 'adj')):
            U += [('ui', (kind, row, c, (), f'../gx200/mockups/snap/{name}_{tag}_{c}.png')) for c in range(1, n + 1)]
            tail = () if kind == 'q' else (LEFT,)
            U += [('ui', (kind, row, c, (k,) + tail, None)) for c in range(1, n + 1) for k in (UP, DOWN)]
            U += [('ui', (kind, row, 1, (DOWN,) * (n - 1) + tail, None)), ('ui', (kind, row, n, (UP,) * (n - 1) + tail, None))]
    J = jobs() + U
    with cf.ProcessPoolExecutor(os.cpu_count() or 8, mp_context=multiprocessing.get_context('fork')) as ex:
        res = [r for r in ex.map(run, J, chunksize=4) if r is not None]
    skipped = [r[0] for r in res if r[1] is None]; res = [r for r in res if r[1] is not None]
    for tag, name in (('L', 'loaded'), ('S', 'saved')):
        seen = {row for r in res if len(r) > 2 and r[2][0] == tag for row in r[2][1]}
        res.append((f'every focus row {name} by some menu function (missing {[hex(x) for x in set(ROWS) - seen]})', seen == set(ROWS)))
    print(f'{len(skipped)} function/row combinations not applicable (not handled or not runnable in that context)')
    bad = [r[0] for r in res if not r[1]]
    moves = {(r[2][0], r[2][1], r[2][2], r[2][3]): r[2][4] for r in res if len(r) > 2 and r[2][0] in ('q', 'm')}
    print(f'{len(res)} checks, {len(bad)} failed')
    for b in bad: print('FAIL', b)
    for mf, row in ((True, 0x202e0da0), (False, 0x202e0f30)):
        n = S.NF5 if mf else S.NF4
        for kind in 'mq':
            pre, tail = ((), ()) if kind == 'q' else ((RIGHT,), (LEFT,))
            at = lambda c, keys: (lambda g: g if kind == 'q' or g is None else g[1])(moves.get((kind, row, c, pre + keys + tail)))
            dn = [at(c, (DOWN,)) for c in range(1, n + 1)]; up = [at(c, (UP,)) for c in range(1, n + 1)]
            full = (at(1, (DOWN,) * (n - 1)), at(n, (UP,) * (n - 1)))
            print(f'  {"menu" if kind == "m" else "ADJ "} {n}-entry: Down {dn} Up {up}; end to end {full}')
    print('RESULT:', 'PASS' if not bad else 'FAIL')
    sys.exit(1 if bad else 0)
