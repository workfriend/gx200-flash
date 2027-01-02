#!/usr/bin/env python3
"""Min. Shutter 1/250 must not overexpose (tools/cfw_shutter_cap.py). Run from work/:
  python3 ../tools/cfw_tests/gx200_test_shutter_cap.py [built file] [--table] [--prev=build without the hooks]
The camera's own AE set-up + half-press pass, run on the BUILT file with only the sections the camera loads. Uses Ricoh's
default adjust data; set ADJROM=<your ADJROM.DAT> to test a camera's own dump. Scene brightness is poked in; the zoom
position is what the zoom getter is made to return.
  cap    stored cap == max(stock cap, setting) at every aperture, both cap tables
  step   the brightness step stops down only past max(cap, setting)
  ae     brightness sweep: exposure (Tv + Av - gain) == stock; Auto and junk settings: adjust, settings, AE state == stock
  prev   (--prev) Auto..1/125 leave adjust, settings and AE state exactly as the previous build did
  hooks  each hook put back to stock in turn: the checks above must notice"""
import os, sys, struct, concurrent.futures as cf, multiprocessing
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.dirname(HERE)]
ARGS = [a for a in sys.argv[1:] if not a.startswith('--')]
import emu_call as C, gx200_cfw as F
ADJ, SET, R0, STATE = 0x20022000, 0x20026000, C.E.RAM_LO, (0x204be000, 0x204bf000)
AE, HALF, LIMF, ZOOM, STEPS = 0x20190c70, 0x20191670, 0x20193dc8, 0x200999f0, ((0x20192ed8, 1), (0x20192b70, 0))
FLAGS, LIM, CAP0, CAP, AV, OVER, MODE = 0x204be054, 0x204be05e, 0x204be05a, 0x204be05c, 0x204be0aa, 0x204be0a8, 0x204be180
HOOKS, FILE, TVS = (F.CAP_HOOK,) + F.STEP_HOOKS, 'cfw/claunch3', F.MINSHUT_TV
FILE = ARGS[0] if ARGS else FILE
D = bytearray(C.default_adj())
if os.environ.get('ADJROM'):
    dump = open(os.environ['ADJROM'], 'rb').read(); D[:len(dump)] = dump
A0 = bytes(D) + bytes(max(0, 0x4000 - len(D)))
CS, SS = C.camera_segments(FILE), C.camera_segments()
PREV = next((a[7:] for a in sys.argv if a.startswith('--prev=')), None); PS = PREV and C.camera_segments(PREV)
TV = lambda ms: TVS[ms] if 1 <= ms <= 4 else 0
CAPS = (112, 112, 112) + (160,) * 6                   # stock cap, apertures 0..8 (read back from stock in t_cap)

def at(segs, a, n=4): return next(b[a - l:a - l + n] for l, b in segs if l <= a < l + len(b))
def run(cfw, seq, pokes=(), adj=A0, zoom=0, off=None):
    segs = PS if cfw == 'prev' else CS if cfw else SS; code = [(ZOOM, at(segs, ZOOM).hex(), bytes([0x60, zoom, 0x1f, 0xce]).hex())]
    if off and cfw: code.append((off, at(CS, off).hex(), at(SS, off).hex()))              # hook `off` put back to stock
    return C.call(0, seq=seq, pokes=dict(pokes), adj=bytearray(adj), segs=segs, code=code, allow_print=True, os_stub=True, timeout=20)[0]
def g(r, a, f='>h'): return C.rd(r, a, f)

def t_cap(job):
    ms, av, special, off = job; pk = {SET + 0x800: bytes([ms]), AV: bytes([av])}
    r, s = (g(run(c, [(LIMF, {4: 170 if special else 187})], pk, off=off), CAP0) for c in (True, False))
    return f'cap ms {ms} av {av} table {special}: {r} stock {s}', r == max(s, TV(ms)) and (special or av > 8 or s == CAPS[av])

def t_step(job):
    fn, arg, ms, tv, off = job; adj = bytearray(A0); struct.pack_into('>h', adj, 7646, tv); step = adj[1237] // 2
    f = lambda c: run(c, [(fn, {4: step} if arg else {})], {SET + 0x800: bytes([ms])}, adj, off=off); r, s = f(True), f(False)
    st = lambda x: (g(x, ADJ + 7646), x[AV - R0]); cap = max(112, TV(ms))
    want = (tv + step, 0) if tv + step < cap else st(s)
    return f'step {fn:#x} ms {ms} tv {tv}+{step}: {st(r)} want {want} stock {st(s)}', st(r) == want and st(s) != (tv, 0)

def ae(cfw, ms, mode, ev, half, zoom, off=None):
    adj = bytearray(A0); struct.pack_into('>hh', adj, 7640, ev, ev); adj[7658] = 2 if half is not None else 0
    r = run(cfw, [(AE, {})] + ([(HALF, {4: half})] if half is not None else []), {SET + 0x800: bytes([ms]), MODE: bytes([mode])}, adj, zoom, off)
    tv, gain, av = g(r, ADJ + 7646), g(r, ADJ + 7650), r[AV - R0]; return r, tv, gain, av, tv + A0[1040 + av] - gain
def t_ae(job):
    mode, ev, half, zoom, off = job; s, tv0, g0, av0, e0 = ae(False, 0, mode, ev, half, zoom); ok, out = True, []
    for ms in (4,) if off else (0, 1, 2, 3, 4, 255):
        r, tv, gain, av, e = ae(True, ms, mode, ev, half, zoom, off); good = True
        if ms in (0, 255): good = all(r[a - R0:b - R0] == s[a - R0:b - R0] for a, b in ((ADJ, ADJ + 0x4000), (SET, SET + 0x800), STATE))
        elif mode in (0, 3): good = e == e0 and r[OVER - R0] == s[OVER - R0] and (tv >= min(TV(ms), tv0) )
        else: good = e >= e0 - (ms == 1) and r[OVER - R0] == s[OVER - R0]                           # flash modes: never brighter than stock (1/30 is Tv 79, stock's floor 80)
        ok &= good; out.append((ms, tv, gain, av, e - e0) + (() if good else ('BAD',)))
    return f'ae mode {mode} ev {ev} pass {half} zoom {zoom}: stock (tv, gain, av) {(tv0, g0, av0)}; (ms, tv, gain, av, EV/16 vs stock) {out}', ok

def t_prev(job):
    ms, mode, ev, half, zoom = job; r, p = (ae(c, ms, mode, ev, half, zoom)[0] for c in (True, 'prev'))
    return f'prev {job}', all(r[a - R0:b - R0] == p[a - R0:b - R0] for a, b in ((ADJ, ADJ + 0x4000), (SET, SET + 0x1000), STATE))

EVS = (64, 100, 118, 130, 136, 142, 148, 151, 154, 157, 160, 166, 178, 200)
def jobs(off=None):
    if off: return [('t_cap', (4, 0, 0, off))] + [('t_step', (f, a, 4, 112, off)) for f, a in STEPS] + [('t_ae', (0, ev, 300, 0, off)) for ev in (142, 154)]
    J = [('t_cap', (ms, av, sp, None)) for ms in (0, 1, 2, 3, 4, 5, 255) for av in range(12) for sp in (0, 1)]
    J += [('t_step', (f, a, ms, tv, None)) for f, a in STEPS for ms in (0, 1, 2, 3, 4, 5, 255) for tv in (90, 103, 104, 112, 118, 119, 120, 130)]
    if PS: J += [('t_prev', (ms, m, ev, 300, z)) for ms in range(4) for m in range(4) for ev in EVS[1::2] for z in (0, 18)]
    return J + [('t_ae', (m, ev, h, z, None)) for m in range(4) for ev in EVS for h, z in ((None, 0), (300, 0), (600, 9), (300, 18))]
def go(job):
    try: return job, globals()[job[0]](job[1])
    except RuntimeError as e: return job, (f'{job}: FAULT {str(e)[:100]}', False)

if __name__ == '__main__':
    J = jobs(); H = [(h, j) for h in HOOKS for j in jobs(h)] if at(CS, HOOKS[0]) != at(SS, HOOKS[0]) else []
    with cf.ProcessPoolExecutor(max(2, (os.cpu_count() or 8) - 3), mp_context=multiprocessing.get_context('fork')) as ex:
        res = list(ex.map(go, J + [j for _, j in H], chunksize=4))
    main, mut = res[:len(J)], res[len(J):]; bad = [r[0] for _, r in main if not r[1]]
    if '--table' in sys.argv: print('\n'.join(r[0] for j, r in main if j[0] == 't_ae'))
    print(FILE, {k: sum(j[0] == k for j, _ in main) for k in ('t_cap', 't_step', 't_ae', 't_prev')}); print(f'{len(main)} checks, {len(bad)} failed')
    for b in bad[:12]: print('FAIL', b)
    miss = 0 if H else 1
    if not H: print('FAIL hooks: the file has no shutter-cap hooks')
    for h in HOOKS if H else ():
        n = sum(not r[1] for (k, _), (_, r) in zip(H, mut) if k == h); miss += not n; print(f'{"OK  " if n else "MISS"} hook {h:#x} removed: {n} checks notice')
    print('RESULT:', 'PASS' if not bad and not miss else 'FAIL'); sys.exit(bool(bad or miss))
