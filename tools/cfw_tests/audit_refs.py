#!/usr/bin/env python3
"""Audit every address the built GX200 CFW uses against the stock GX200 1.25 image (run from m32r-cam/work).

  python3 -I ../tools/cfw_tests/audit_refs.py [../gx200/cfw/build/claunch3]

The source of truth is the BUILT file. The generator (tools/gx200_cfw.py) is only used to tell code from data, and it
is first proven to reproduce the built file's diff exactly.
  0. the diff of built vs stock == the generator's patches + new segment content (byte for byte).
  1. layout: every CFW object sits in a section the camera loads (emu_call.LOADED); the grown sections overlap no bss or
     other section (the never-loaded stubs inside them carry identical bytes); no stock code or pointer refers into the new space.
  2. patch sites: stock -> CFW disassembly (code sites), or old -> new words (data sites).
  3. every absolute address used by CFW code (seth/or3/add3 pairs, ld/st displacements, ld24, branch targets) and every
     pointer word in CFW data is classified:
       INTERNAL  inside the CFW's own new content (must hit an allocated item, never a gap)
       STOCK     with GX200 stock evidence: stock code builds the same address, calls/branches to it, or a stock
                 pointer table holds it (register-tracked index over the whole stock disassembly)
       FLAG      no stock evidence -> fails unless listed in JUSTIFIED with a reason
  4. pointer-relative bytes the CFW owns (F.SET_MINSHUT) are unused by stock, including block copies
     (address-taken offsets + the copy length at each site).
Exit status 0 only if all sections pass.
"""
import os, re, sys, struct, subprocess, tempfile, collections
HERE = os.path.dirname(os.path.abspath(__file__)); TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import claunch as K
import gx200_build_cfw as B
import gx200_cfw as F
import emu_call as E

OBJDUMP = os.path.join(TOOLS, 'bin', 'm32r-objdump')
STOCK = 'fw/gx200_3.bin'
CFW = sys.argv[1] if len(sys.argv) > 1 else '../gx200/cfw/build/claunch3'
JUSTIFIED = {0x201d64bc: 'focus setter 0x201d64b4 +8, straight-line code: setfocus runs `push lr` and resumes here'}
# address -> reason, for addresses with no stock evidence that were checked by hand

# Every GX200 stock address the CFW's own code uses, with its role. An unlisted address fails the audit, even when stock
# also uses it (a typo can land on a real global: 0x2007f390 -> 0x2007f398 has 11 stock uses). This is the list of
# camera-specific addresses a port to another model has to re-derive. Each was traced in the GX200 1.25 image (NOTES.md).
# stock words that decode as a branch into the new space but are data (checked by hand)
DATA_WORDS = {0x202f5c7c: 'numeric table, 12-byte records {0, small number, 0xff......}; no function return in 0x202ec000..0x20300000'}
PINNED = {
    0x2007f388: 'adjust block pointer (*= 0x20022000); LoTv hook writes adj+0x80/0x81 like the stock copy routine',
    0x2007f390: 'settings block pointer (*= 0x20026000, size *0x2007f394 = 0x1000)',
    0x2009f684: 'callee of the stock LoTv copy routine 0x201941bc; the LoTv hook calls it first (stock behaviour)',
    0x20200ae0: 'return address of the insn_hook at 0x20200adc (code -> list position, movie/scene lists)',
    0x202018e8: 'return address of the insn_hook at 0x202018e4 (code -> list position)',
    0x202025a8: 'return address of the insn_hook at 0x202025a4 (code -> list position)',
    0x20203d64: 'return address of the insn_hook at 0x20203d60 (code -> quick popup position)',
    0x201f1184: 'return address of the insn_hook at 0x201f1180 (quick popup position -> code, live)',
    0x201d9c4c: 'stock style getter: settings+40, or 1 (Normal) in the scene modes; the develop levels use it too',
    0x200d2814: 'develop 0x200D261C, tone site: stock skip target (beqz at 0x200d27e8), resume when not flushing',
    0x200d2874: 'develop 0x200D261C, colour site: stock skip target (beqz at 0x200d2848)',
    0x200d72b8: 'stock tone flush (id 17), called by the hook for Off exactly as stock',
    0x200d75d4: 'stock colour flush (id 19), called by the hook for Off exactly as stock',
    0x200ea7dc: 'tone object struct (id 17, 0xb0 bytes, curve at +0x44)',
    0x200ea890: 'colour object struct (id 19, 0xc4 bytes, matrix at +0x98)',
    # snap distances (gx200_cfw_snap.py)
    0x204acdcf: 'shooting mode struct +3, focus mode (2 = SNAP, 3 = INF): read at 0x20096840 before the snap load',
    0x201f02ac: 'focus live update, list without MF: the position 3+ case (now r3 = position + 1)',
    0x201f02c0: 'focus live update: common switch on the stock position, after the hooked ldi pair',
    0x20201270: 'focus code -> list position switch at 0x20201268: common continuation',
    0x2020084c: 'focus code -> list position switch at 0x20200844: common continuation',
    0x202008c4: 'focus code -> list position switch at 0x202008bc: common continuation',
    0x20201618: 'focus code -> list position switch at 0x20201610: common continuation',
    0x20201fbc: 'focus code -> list position switch at 0x20201fb4: common continuation',
    0x202038a0: 'focus code -> list position switch at 0x20203898: common continuation',
    0x20203980: 'focus code -> list position switch at 0x20203978: common continuation',
    0x20354c04: 'image-processor parameter flush API (r4 = id, r5 = struct)',
}

NOWRITE = re.compile(r'(st|sth|stb|cmp|cmpi|cmpu|cmpui|b\w*|jmp|jl|push|nop|trap|rte|mvtc|mvtachi|mvtaclo)$')

def parse_s(path):
    ins = []
    for l in open(path):
        p = l.rstrip('\n').split('\t')
        if len(p) >= 3:
            try: ins.append((int(p[0].strip().rstrip(':'), 16), ' '.join(p[2:]).strip()))
            except ValueError: pass
    return ins

def objdump(data, org):
    with tempfile.NamedTemporaryFile(suffix='.bin', delete=False) as f: f.write(data); p = f.name
    try:
        out = subprocess.run([OBJDUMP, '-D', '-b', 'binary', '-m', 'm32r', '-EB', f'--adjust-vma={org:#x}', p],
                             capture_output=True, text=True, check=True).stdout
    finally: os.unlink(p)
    return [(int(m[1], 16), m[2].strip()) for m in
            (re.match(r'\s*([0-9a-f]+):\t[0-9a-f ]+\t(.*)$', l) for l in out.splitlines()) if m]

def constants(ins):
    """{address: [(insn addr, text)]} for addresses built or used by `ins`. A register holds a tracked address only
    until something else writes it (fixes the stale-register miscount in tools/index.py)."""
    out = collections.defaultdict(list); reg = {}
    for a, t in ins:
        for part in re.split(r'->|\|\|', t):
            part = part.strip(); mn = part.split(' ')[0]; ops = part[len(mn):].strip()
            dst = re.match(r'(r\d+|fp|lr|sp)\b', ops); dst = dst[1] if dst else None
            hit = None
            x = re.match(r'seth (\w+),#(0x[0-9a-f]+|\d+)$', part)
            if x: reg[x[1]] = (int(x[2], 0) << 16, a); continue
            x = re.match(r'(or3|add3) (\w+),(\w+),#(-?(?:0x[0-9a-f]+|\d+))$', part)
            if x and x[3] in reg and a - reg[x[3]][1] < 80:
                v = reg[x[3]][0] | int(x[4], 0) if x[1] == 'or3' else (reg[x[3]][0] + int(x[4], 0)) & 0xffffffff
                out[v].append((a, part)); reg[x[2]] = (v, a); continue
            x = re.match(r'(ld|st|ldh|lduh|sth|ldb|ldub|stb) (\w+),@\((-?(?:0x[0-9a-f]+|\d+)),(\w+)\)$', part)
            if x and x[4] in reg and a - reg[x[4]][1] < 80: hit = (reg[x[4]][0] + int(x[3], 0)) & 0xffffffff
            x = re.match(r'(ld|st|ldh|lduh|sth|ldb|ldub|stb) (\w+),@(\w+)$', part)
            if x and x[3] in reg and a - reg[x[3]][1] < 80: hit = reg[x[3]][0]
            if hit is not None: out[hit].append((a, part))
            x = re.match(r'ld24 (\w+),#?(0x[0-9a-f]+|\d+)$', part)
            if x: out[int(x[2], 0)].append((a, part)); reg[x[1]] = (int(x[2], 0), a); continue
            x = re.match(r'b\w*(?:\.\w)? (?:\w+,)*(?:0x)?([0-9a-f]{8})\b', part)
            if x: out[int(x[1], 16)].append((a, part))
            if dst and not NOWRITE.match(mn): reg.pop(dst, None)
    return out

NEW = []                    # [(start, end)] space the CFW may use: the padding behind the grown sections (main fills it)
def slot_any(a): return any(s <= a < e for s, e in NEW)
def ascii4(w): return all(0x20 <= c < 0x7f or c in (9, 10, 13) for c in struct.pack('>I', w))
DATAISH = re.compile(r'\*unknown\*|setpsw|clrpsw|lock |unlock |mvtc |mulwu1|machi|mulwhi')

def main():
    fails = []
    stock, cfw = K.load(STOCK), K.load(CFW)
    assert K.checksum(stock) == K.stored_sum(stock) and K.checksum(cfw) == K.stored_sum(cfw), 'checksum'
    S = {l: (bytes(stock[0x200 + o:0x200 + o + n]), ba, bs) for _, o, l, n, ba, bs in B.segtable(stock)}
    C = {l: (bytes(cfw[0x200 + o:0x200 + o + n]), ba, bs) for _, o, l, n, ba, bs in B.segtable(cfw)}
    assert list(S) == list(C), 'segment loads differ'
    lo = list(S)
    for k, end in B.GROW.items():
        a = lo[k] + len(S[lo[k]][0])
        for st in [x for x in B.STUBS if a <= x < end]: NEW.append((a, st)); a = st + 0x10
        NEW.append((a, end))
    P, SEG = F.patches()
    print(f'stock {STOCK}  cfw {CFW}')

    # ---------------- 0. generator reproduces the built diff ----------------
    expect = {}
    for addr, old, new in P:
        for i, b in enumerate(bytes.fromhex(new)): expect[addr + i] = b
    for addr, data in SEG.items():
        for i, b in enumerate(data): expect[addr + i] = b
    got = {}
    for l, (sd, *_) in S.items():
        cd = C[l][0]
        for i in range(len(cd)):
            if i < len(sd): same = cd[i] == sd[i]
            else: same = any(x <= l + i < x + len(y) and y[l + i - x] == cd[i] for x, (y, *_) in S.items())   # stub bytes
            if not same: got[l + i] = cd[i]
    pad = [a for a, b in got.items() if a not in expect and b == 0 and slot_any(a)]          # alignment gaps
    extra = [a for a in got if a not in expect and a not in pad]; missing = [a for a, b in expect.items() if not (
        a in got and got[a] == b or any(l <= a < l + len(S[l][0]) and S[l][0][a - l] == b for l in S))]
    ok0 = not extra and not missing
    print(f'\n== 0. built diff vs generator: {len(got)} changed bytes ({len(pad)} zero alignment padding in slots); '
          f'unexplained {len(extra)}, missing {len(missing)}'
          f'  {"OK" if ok0 else "FAIL"}')
    if not ok0: fails.append('0')

    # ---------------- 1. layout ----------------
    print('\n== 1. layout')
    rng = []
    for l, (cd, ba, bs) in C.items():
        host = next((h for h, (hd, *_) in C.items() if h < l < h + len(hd)), None)
        if host is not None:                                      # stub inside a grown section: both must carry the same bytes
            okh = l in B.STUBS and C[host][0][l - host:l - host + len(cd)] == cd == S[l][0]
            print(f'  stub {l:#x} inside grown {host:#x}: {"identical bytes" if okh else "BAD"}')
            if not okh: fails.append('1-stub')
        else: rng.append((l, l + len(cd), f'seg {l:#x}'))
        if bs: rng.append((ba, ba + bs, f'bss {ba:#x}'))
        if len(cd) != len(S[l][0]):
            k = lo.index(l); okg = B.GROW.get(k) == l + len(cd) and k in E.LOADED
            print(f'  grown section {k} {l:#x}: {len(S[l][0]):#x} -> {len(cd):#x} ({"as planned, loaded by the camera" if okg else "BAD"})')
            if not okg: fails.append('1-grow')
    rng.sort(); ov = [(x[2], y[2]) for x, y in zip(rng, rng[1:]) if y[0] < x[1]]
    print(f'  overlapping segment/bss ranges: {ov or "none"}')
    if ov: fails.append('1-overlap')
    live = [(l, l + len(C[l][0])) for i, l in enumerate(lo) if i in E.LOADED]
    dead = [hex(a) for a, d in SEG.items() if not any(x <= a and a + len(d) <= y for x, y in live)]
    objs = sorted((a, a + len(d)) for a, d in SEG.items())
    clash = [(hex(x[0]), hex(y[0])) for x, y in zip(objs, objs[1:]) if y[0] < x[1]]
    print(f'  {len(objs)} CFW objects; never loaded by the camera: {dead or "none"}; overlapping: {clash or "none"}')
    if dead or clash: fails.append('1-never-loaded' if dead else '1-objects')
    stock_ins = parse_s('dis/gx200.s')
    base = int(open('dis/gx200.base').read(), 16); img = open('dis/gx200.bin', 'rb').read()
    SC = constants(stock_ins)                                        # stock evidence index (tracked)
    words = collections.defaultdict(list)
    for i in range(0, len(img) - 3, 4): words[struct.unpack_from('>I', img, i)[0]].append(base + i)
    slot = slot_any
    into = {v: u for v, u in SC.items() if slot(v)}
    pw = {w: at for w, at in words.items() if slot(w) and not ascii4(w)}
    idx = {a: i for i, (a, _) in enumerate(stock_ins)}
    def dataish(a):                                                  # +-10 lines decode like data, not code
        i = idx.get(a & ~3, idx.get(a, None))
        return i is not None and sum(bool(DATAISH.search(t)) for _, t in stock_ins[max(0, i - 10):i + 10]) >= 5
    real_into = {}
    for v, u in into.items():
        for a, p in u:
            d = dataish(a) or a in DATA_WORDS
            print(f'  stock {a:#x} {p} -> {v:#x} (slot): {"inside data decoded as code (ignored)" if d else "CODE REF"}')
            if not d: real_into[v] = u
    print(f'  real stock code refs into the slot space: {len(real_into)}; '
          f'non-ASCII stock words pointing into it: {len(pw)}')
    into = real_into
    def table_like(at):                                              # a real pointer table has pointer neighbours
        nb = [struct.unpack_from('>I', img, at - base + d)[0] for d in (-4, 4) if 0 <= at - base + d < len(img) - 3]
        return any(0x20000000 <= w < 0x20800000 for w in nb)
    pw_real = {w: [a for a in at if table_like(a) and not ascii4(w)] for w, at in pw.items()}
    for w, at in pw.items():
        print(f'      stock word {w:#x} at {[hex(a) for a in at]}: '
              f'{"POINTER-TABLE-LIKE" if pw_real[w] else "isolated value (neighbours are not pointers)"}')
    if into or any(pw_real.values()): fails.append('1-refs-into-slots')

    # ---------------- 2. patch sites ----------------
    print('\n== 2. patch sites')
    cfw_code = []
    for addr, old, new in P:
        if addr in F.DATA_SITES:
            ow = [old[i:i + 8] for i in range(0, len(old), 8)]; nw = [new[i:i + 8] for i in range(0, len(new), 8)]
            print(f'  {addr:#x} data  {" ".join(ow)}  ->  {" ".join(nw)}')
        else:
            si, ci = objdump(bytes.fromhex(old), addr), objdump(bytes.fromhex(new), addr)
            for (a, x), (_, y) in zip(si, ci): print(f'  {a:#x} code  {x:<36} -> {y}')
            l = next(l for l in S if l <= addr < l + len(S[l][0]))       # context: 2 stock words before the site
            ctx = max(l, addr - 8); cfw_code.append((ctx, C[l][0][ctx - l:addr + len(new) // 2 - l], addr))
    for at, code in F.HOOKS.values(): cfw_code.append((at, code, at))

    # ---------------- 3. every address used ----------------
    print('\n== 3. addresses used by CFW code and data')
    used = collections.defaultdict(list)
    for at, code, first in cfw_code:
        for v, u in constants(objdump(code, at)).items():
            u = [x for x in u if x[0] >= first]                       # drop uses by stock context instructions
            if u: used[v] += u
    hook_rng = [(a, a + len(c)) for a, c in F.HOOKS.values()]
    numeric = [F.LOOK['tt'], F.LOOK['mt']] + [(b, 1) for b in F.LOOK['buf'].values()] + [(b, 4) for b in F.LOOK['last'].values()]
    hook_rng += [(a, a + n) for a, n in numeric]                  # tone/matrix numbers and RAM buffers: no pointers
    moved = {}
    for a, data in list(SEG.items()) + [(p[0], bytes.fromhex(p[2])) for p in P if p[0] in F.DATA_SITES]:
        if any(lo <= a < hi for lo, hi in hook_rng): continue
        o = img.find(data) if len(data) >= 16 and any(data) else -1
        if o >= 0 and img.find(data, o + 1) < 0 and base + o != a:
            moved[a] = base + o
            print(f'  {a:#x}: {len(data):#x} bytes, a byte-identical copy of stock {base + o:#x} (pointers inherited from stock)')
            continue
        for o in range((-a) % 4, len(data) - 3, 4):
            w = struct.unpack_from('>I', data, o)[0]
            if 0x20000000 <= w < 0x20800000: used[w].append((a + o, '.word'))
    items = sorted((a, a + len(d)) for a, d in SEG.items())
    def item_of(v): return next(((lo, hi) for lo, hi in items if lo <= v < hi), None)
    rows, flags, cnt = [], [], collections.Counter()
    for v in sorted(used):
        if not 0x20000000 <= v < 0x20800000: continue
        dsite = next(((a, len(n) // 2) for a, o, n in P if a in F.DATA_SITES and a <= v < a + len(n) // 2), None)
        if dsite:
            a0, n0 = dsite; ok = not (n0 == 16 and v - a0 != 9) and len(SC.get(0x202e80f8 + 9, [])) > 0
            kind = 'SITE' if ok else 'FLAG'
            ev = (f'cur byte (+9) of the CFW row at {a0:#x}; stock row 30 cur 0x202e8101 is +9 too' if n0 == 16 else
                  f'inside CFW data site {a0:#x}')
        elif slot(v) or any(l == v for l in B.STUBS):
            kind = 'INTERNAL' if item_of(v) else 'FLAG'; ev = '' if item_of(v) else 'slot address outside any item'
        else:
            nl = len(SC.get(v, [])); nw = len(words.get(v, []))
            br = sum(1 for _, p in SC.get(v, []) if p.startswith('b'))
            kind = 'STOCK' if (nl or nw) else 'FLAG'
            ev = f'stock uses {nl - br:4d}  branches {br:3d}  ptrwords {nw:3d}'
            if kind == 'STOCK' and v not in PINNED and not all(p == '.word' for _, p in used[v]):
                kind, ev = 'FLAG', 'used by CFW code but NOT PINNED (unknown role) ' + ev
            elif kind == 'STOCK' and v in PINNED: ev += '  ' + PINNED[v][:40]
            if v in JUSTIFIED and kind == 'FLAG': kind, ev = 'JUSTIFIED', JUSTIFIED[v]
        cnt[kind] += 1
        if kind == 'FLAG': flags.append(v)
        if kind != 'INTERNAL':
            a, p = used[v][0]
            what = next((t for x, t in stock_ins if x == v), '') if base <= v < base + len(img) else '(RAM)'
            rows.append(f'  {v:#010x} {kind:9} {ev:44} cfw {len(used[v]):2}x e.g. {a:#x} {p:<26} | stock @: {what[:40]}')
    print('\n'.join(rows)); print(f'  summary: {dict(cnt)}')
    stale = [hex(v) for v in PINNED if v not in used]
    if stale: print(f'  pinned but unused (stale pins): {stale}'); fails.append('3-stale-pin')
    if flags: fails.append('3'); print(f'  FLAGGED: {[hex(f) for f in flags]}')

    # ---------------- 4. pointer-relative bytes owned by the CFW ----------------
    own = [F.SET_MINSHUT, F.S.SET_DIST]; lo_own = own[0]
    print(f'\n== 4. settings bytes owned by the CFW: {[hex(o) for o in own]} (from gx200_cfw.py)')
    r = subprocess.run([sys.executable, '-I', os.path.join(TOOLS, 'ptruse.py'), '0x2007f390'], capture_output=True, text=True,
                       env=dict(os.environ, CAM='gx200'))
    m = re.search(r'(\d+) distinct offsets, max (\d+)', r.stdout); mx = int(m[2])
    taken = eval(re.search(r'addr-taken offsets: (\{.*\})', r.stdout)[1])
    worst = []
    idx = {a: i for i, (a, _) in enumerate(stock_ins)}
    for off, sites in taken.items():
        for s in sites:
            i = idx[int(s, 16)]; win = ' | '.join(t for _, t in stock_ins[i:i + 8])
            ln = [int(x, 0) for x in re.findall(r'ldi r6,#(0x[0-9a-f]+|\d+)', win) + re.findall(r'ld24 r6,(0x[0-9a-f]+)', win)]
            worst.append((off + (max(ln) if ln else 0), off, s, ln))
    reach = max(w[0] for w in worst)
    print(f'  direct stock accesses: max offset {mx} (< {lo_own:#x}: {"yes" if mx < lo_own else "NO"})')
    print(f'  address-taken offsets: {len(worst)} sites; furthest offset+len(r6) = {reach} '
          f'({"below" if reach < lo_own else "REACHES"} {lo_own:#x})')
    for w in sorted(worst, reverse=True)[:4]: print(f'      off {w[1]} at {w[2]} len {w[3] or "none seen"} -> {w[0]}')
    size = struct.unpack_from('>I', img, 0x2007f394 - base)[0]      # settings block size, read from the image
    print(f'  settings block size *0x2007f394 = {size:#x}; owned bytes inside it: {"yes" if max(own) < size else "NO"}')
    if mx >= lo_own or reach >= lo_own or max(own) >= size: fails.append('4')
    print('  note: whole-block ops (boot fill/load, save sum, any reset) only ever produce a value the hooks accept: '
          'anything outside the valid range reads as Auto/Off')

    print(f'\nRESULT: {"PASS" if not fails else "FAIL " + str(fails)}')
    return 0 if not fails else 1

if __name__ == '__main__': sys.exit(main())
