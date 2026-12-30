#!/usr/bin/env python3
"""Offsets used relative to a global pointer (e.g. settings *0x2007F390), with light register tracking.
CAM=gx200 python3 ../tools/ptruse.py 0x2007f390 [window]   (from work/)
Tracks the register loaded from the pointer through mv, until it is overwritten or the window ends.
Reports: accessed offsets with widths, plus 'addr-taken' offsets (add3 rX,base,#N) which may hide block accesses."""
import re, sys, os, collections
cam = os.environ.get('CAM', 'gx200'); P = int(sys.argv[1], 16); WIN = int(sys.argv[2]) if len(sys.argv) > 2 else 40
lo16 = P & 0xffff; hi = (P >> 16) + (1 if lo16 >= 0x8000 else 0); sdisp = lo16 - 0x10000 if lo16 >= 0x8000 else lo16
L = []
for l in open(f'dis/{cam}.s'):
    p = l.rstrip('\n').split('\t')
    if len(p) >= 3:
        try: L.append((int(p[0].strip().rstrip(':'), 16), ' '.join(p[2:])))
        except ValueError: pass
acc = collections.defaultdict(set); SITES = collections.defaultdict(list); taken = collections.defaultdict(list)
def parts(t): return [x.strip() for x in re.split(r'->|\|\|', t)]
for i, (a, t) in enumerate(L):
    if f'#0x{lo16:x}' not in t and f'@({sdisp},' not in t: continue
    regs = set()
    for b, u in L[i:i+4]:
        for ins in parts(u):
            m = re.match(rf'ld (r\d+|fp|lr),@\({sdisp},(r\d+|fp)\)', ins) or re.match(r'ld (r\d+|fp|lr),@(r\d+|fp)$', ins)
            if m: regs.add(m[1])
        if regs: start = L.index((b, u)); break
    if not regs: continue
    for b, u in L[start+1:start+WIN]:
        for ins in parts(u):
            for r in list(regs):
                m = re.match(rf'(ldu?b|ldu?h|ld|stb|sth|st) (r\d+|fp|lr),@\((-?\d+),{r}\)$', ins)
                if m:
                    acc[int(m[3])].add(m[1]); SITES[int(m[3])].append((b, ins))
                if re.match(rf'(ldu?b|ldu?h|ld|stb|sth|st) (r\d+|fp|lr),@{r}$', ins): acc[0].add(ins.split()[0])
                m = re.match(rf'add3 (r\d+|fp),{r},#(-?\d+)$', ins)
                if m: taken[int(m[2])].append(hex(b))
                m = re.match(rf'mv (r\d+|fp),{r}$', ins)
                if m: regs.add(m[1])
            d = re.match(r'(?:ld\w*|mv|ldi|add3|seth|or3|and3|addi|sll3|srl3|mul|add|sub|ld24) (r\d+|fp|lr)\b', ins)
            if d and d[1] in regs and not re.match(rf'mv {d[1]},{d[1]}', ins) and not ins.startswith('addi') :
                if not re.match(rf'mv (r\d+|fp),({"|".join(regs)})$', ins) or d[1] not in regs: regs.discard(d[1])
        if not regs: break
W = {'ldb':1,'ldub':1,'stb':1,'ldh':2,'lduh':2,'sth':2,'ld':4,'st':4}
used = set()
for o, ws in acc.items():
    for w in ws:
        for k in range(W.get(w, 4)): used.add(o + k)
print(f'pointer {P:#x}: {len(acc)} distinct offsets, max {max(acc) if acc else None}')
print('addr-taken offsets:', {k: v[:3] for k, v in sorted(taken.items())})
import json; json.dump(sorted(used), open(f'/tmp/ptruse_{P:x}.json' if False else os.devnull, 'w'))
if '--used' in sys.argv: print(sorted(used))
if '--free' in sys.argv:
    lo_, hi_ = [int(x, 0) for x in sys.argv[sys.argv.index('--free') + 1].split('-')]
    runs = []; s = None
    for o in range(lo_, hi_):
        if o not in used and s is None: s = o
        if o in used and s is not None: runs.append((s, o)); s = None
    if s is not None: runs.append((s, hi_))
    print('unused runs:', [(hex(a), b - a) for a, b in runs if b - a >= 16])

if '--sites' in sys.argv:
    o = int(sys.argv[sys.argv.index('--sites') + 1], 0)
    for b, ins in SITES[o]: print(f'{b:08x}  {ins}')
