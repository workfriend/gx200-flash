#!/usr/bin/env python3
"""GX200 1.25 snap distances: FOCUS's single "Snap" becomes 1m / 1.5m / 2m / 2.5m / 5m (every address
below was read from the GX200 code; NOTES "Snap distances").

FOCUS    settings+83 keeps the stock codes (0 MULTI, 6 SPOT, 1 MF, 2 SNAP, 3 INF). The distance is settings+0x803:
  1..5 = 1m, 1.5m, 2m, 2.5m, 5m; 0 (zeroed block) or junk = 2.5m = the camera's own adj value.
- Lists: MULTI SPOT MF 1m 1.5m 2m 2.5m 5m INF (9), without MF (8). Shooting menus and the ADJ / Fn quick popup.
- Position -> value tables carry the distance in the high nibble (0x12 = SNAP at 1m ..); the one setter 0x201d64b4
  splits it. Raw stock codes have a zero nibble and pass through unchanged.
- Code -> position: the SNAP case of each switch asks for the distance's position; the INF default moves down.
- Live update while the quick popup scrolls: the distance is stored, then stock's SNAP case runs.
- Lens: all five loads of the snap word adj+0x892 (1024 / metres) use the chosen distance.
- RESTORE DEFAULTS also clears the distance.
"""
import struct
import m32asm as M

SP, AP = 0x2007f390, 0x2007f388          # *SP = settings block, *AP = adjust block
FOCUS_MODE = 0x204acdcf                  # shooting mode struct +3: 2 = SNAP, 3 = INF
FOCUS_SET = 0x201d64b4                   # setter: stb r8 -> settings+83
SET_DIST = 0x803
DISTS = [('1m', 1024), ('1.5m', 683), ('2m', 512), ('2.5m', None), ('5m', 205)]     # None = adj+0x892
DIST_DEFAULT = 4
SNAPV = [0x02 | (k + 1) << 4 for k in range(5)]
FOCUS5 = [0, 0, 6, 1] + SNAPV + [3]      # position (1-based) -> setter value, with MF
FOCUS4 = [0, 0, 6] + SNAPV + [3]         # without MF
NF5, NF4 = len(FOCUS5) - 1, len(FOCUS4) - 1

OPT_F5, OPT_F4 = 0x202e08d4, 0x202e08e8  # stock option arrays: MULTI SPOT [MF] SNAP INF
ROWS = {0x202e0da0: 5, 0x202e0ef0: 5, 0x202e1060: 5, 0x202e1250: 5, 0x202e1380: 5, 0x202e14c0: 5, 0x202e0f30: 4}
QUICK = ((0x202e16bc, OPT_F5, 5), (0x202e170c, OPT_F4, 4))
F5_TAB, F4_TAB = 0x2024a487, 0x2024a48d
F5_SITES = (0x201fee64, 0x201ff914, 0x20203ab8, 0x20206724, 0x2020678c, 0x2020755c, 0x202075c8, 0x20207990,
            0x202079f8, 0x20207e0c, 0x20207e74)                                   # or3 of each seth/or3 pair
F4_SITES = (0x201ffc40,)
# (SNAP case word, register, with MF); the INF default is the next word, the common continuation the one after
CASES = ((0x20201268, 2, 1), (0x20200844, 8, 1), (0x202008bc, 8, 0), (0x20201610, 8, 1), (0x20201fb4, 8, 1),
         (0x20203898, 8, 1), (0x20203978, 8, 0))
SNAP_LOADS = ((0x20094b00, 'snap4', 'a4b00892'), (0x20094b14, 'snap4', 'a4b00892'), (0x20096860, 'snap4', 'a4b00892'),
              (0x200d2154, 'snapdir', 'a0b00892'),      # already inside `if settings focus == SNAP`
              (0x20126e38, 'snapmode', 'a0b00892'))     # also the fallback for other modes
DEFAULTS_HOOK = 0x201d87c4               # stb r1,@(40,r2) in the restore-defaults routine (r1 = 1, r2 = settings)


# Stubs the shooting code calls live in 'shoot' (sections 3 / 5, loaded before the camera module); three pieces because
# the free space there is in small blocks.
def getdist_src():
    return f'''
        li32 r0,#{SP:#x}                    ; r0 = effective distance 1..5; clobbers r0 only
        ld r0,@r0
        ldub r0,@({SET_DIST},r0)
        addi r0,#-1
        cmpui r0,#5
        bc gd1
        ldi r0,#{DIST_DEFAULT - 1}
    gd1:
        addi r0,#1
        jmp lr
    '''


def load_src(words, getdist):
    return f'''
    snap4:                                  ; replaces `lduh r4,@(2194,r0)`; r0 = adj, keeps r0..r3
        push lr
        push r0
        li32 r0,#{getdist:#x}
        jl r0
        addi r0,#-1
        slli r0,#1
        li32 r4,#{words:#x}
        add r4,r0
        lduh r4,@r4
        pop r0
        bnez r4,sn1
        lduh r4,@(2194,r0)
    sn1:
        pop lr
        jmp lr
    snapmode:                               ; `lduh r0,@(2194,r0)` also reached in other focus modes: stock there
        push r4
        li32 r4,#{FOCUS_MODE:#x}
        ldub r4,@r4
        addi r4,#-2
        beqz r4,sm1
        pop r4
        lduh r0,@(2194,r0)
        jmp lr
    sm1:
        pop r4
    snapdir:                                ; `lduh r0,@(2194,r0)` where the mode is known to be SNAP
        push lr
        push r4
        bl snap4
        mv r0,r4
        pop r4
        pop lr
        jmp lr
    '''


def setfocus_src():
    return f'''
        push lr                             ; setter entry after `push r8 ; mv r8,r4`: high nibble = distance
        mv r0,r8
        srli r0,#4
        and3 r8,r8,#15
        addi r0,#-1
        cmpui r0,#5
        bnc sf1
        addi r0,#1
        li32 r1,#{SP:#x}
        ld r1,@r1
        stb r0,@({SET_DIST},r1)
    sf1:
        bra {FOCUS_SET + 8:#x}
    '''


def menu_src(getdist):
    src = f'''
    livefocus:                              ; r3 = position in the 9-entry list -> stock position 1..5; r9 = old focus code
        cmpui r3,#4
        bc lf9
        cmpui r3,#{NF5}
        bc lf1
        ldi r3,#5
        bra lf9
    lf1:
        push lr
        li32 r0,#{getdist:#x}
        jl r0
        pop lr
        addi r3,#-3
        beq r0,r3,lf2
        ldi r0,#2
        bne r9,r0,lf2                       ; not in SNAP before: stock decides
        ldi r9,#-1                          ; SNAP -> SNAP at another distance: stock's "same focus mode -> skip" must not be taken
    lf2:
        li32 r1,#{SP:#x}
        ld r1,@r1
        stb r3,@({SET_DIST},r1)
        ldi r3,#4
    lf9:
        ldi r1,#2
        ldi r0,#1
        jmp lr
    defaults:                               ; r2 = settings, r1 = 1 (stock value for Image Settings)
        stb r1,@(40,r2)
        ldi r1,#0
        stb r1,@({SET_DIST},r2)
        ldi r1,#1
        jmp lr
    '''
    for i, (site, rn, mf) in enumerate(CASES):
        src += f'''
    snapcase{i}:                             ; position of the current distance: 4..8 with MF, 3..7 without
        push r0
        li32 r0,#{getdist:#x}
        jl r0
        addi r0,#{3 if mf else 2}
        mv r{rn},r0
        pop r0
        bra {site + 8:#x}'''
    return src


def apply(A, rd, patch, label, seth_of, HOOKS, LABELS):
    """Add the snap-distance patches to a gx200_cfw patch set. seth_of(or3_addr) = address of its seth."""
    def word(a, new, old):
        assert rd(a, 4).hex() == old, (hex(a), rd(a, 4).hex(), old)
        patch(a, bytes.fromhex(new) if isinstance(new, str) else struct.pack('>I', new))

    def jump(a, op, tgt, old):
        code = M.asm(f'{op} {tgt:#x}', a)[0]
        assert len(code) == 4, (hex(a), op, hex(tgt))
        word(a, code.hex(), old)

    def put_code(name, src, region):
        n = len(M.asm(src, 0x20276000)[0]); at = A.put(bytes(n), region=region)
        code, labels = M.asm(src, at); assert len(code) == n
        for k, (a, _) in enumerate(A.items):
            if a == at: A.items[k] = (at, code)
        HOOKS[name] = (at, code); LABELS[name] = labels
        return labels

    # ---- data
    A.region = 'menu'                        # labels / option arrays; shooting code goes to 'shoot' explicitly
    words = A.put(struct.pack('>5H', *[w or 0 for _, w in DISTS]), align=2, region='shoot')
    names = [struct.pack('>I', label(A, n)) for n, _ in DISTS]
    f5, f4 = rd(OPT_F5, 20), rd(OPT_F4, 16)
    o_f5 = A.put(f5[:12] + b''.join(names) + f5[16:])
    o_f4 = A.put(f4[:8] + b''.join(names) + f4[12:])
    swap = {OPT_F5: (5, o_f5, NF5), OPT_F4: (4, o_f4, NF4)}
    for row, n0 in ROWS.items():
        old = {5: OPT_F5, 4: OPT_F4}[n0]
        assert rd(row + 4, 5) == struct.pack('>IB', old, n0), hex(row)
        patch(row + 4, struct.pack('>IB', swap[old][1], swap[old][2]), data=True)
    for a, old, n0 in QUICK:
        assert rd(a, 5) == struct.pack('>IB', old, n0), hex(a)
        patch(a, struct.pack('>IB', swap[old][1], swap[old][2]), data=True)
    # ---- position -> value tables (same upper half as the stock ones: only the or3 changes)
    assert rd(F5_TAB + 1, 5) == bytes([0, 6, 1, 2, 3]) and rd(F4_TAB + 1, 4) == bytes([0, 6, 2, 3])
    t5 = A.put(bytes(FOCUS5), region='near'); t4 = A.put(bytes(FOCUS4), region='near')
    for sites, old, new in ((F5_SITES, F5_TAB, t5), (F4_SITES, F4_TAB, t4)):
        assert new >> 16 == old >> 16
        for a in sites:
            ins = rd(a, 4)
            assert ins[2:] == struct.pack('>H', old & 0xffff) and ins[0] & 0xf0 == 0x80 and ins[1] & 0xf0 == 0xe0, hex(a)
            hi = rd(seth_of(a), 4); assert hi[2:] == struct.pack('>H', old >> 16), hex(a)
            patch(a, ins[:2] + struct.pack('>H', new & 0xffff))
    # ---- code
    at = lambda name: HOOKS[name][0]
    put_code('snap_getdist', getdist_src(), 'shoot'); getdist = at('snap_getdist')
    lens = dict(put_code('snap_load', load_src(words, getdist), 'shoot'), getdist=getdist)
    put_code('snap_setfocus', setfocus_src(), 'shoot'); lens['setfocus'] = at('snap_setfocus')
    menu = put_code('snap_menu', menu_src(getdist), 'menu')
    for a, stub, old in SNAP_LOADS: jump(a, 'bl', lens[stub], old)
    jump(FOCUS_SET + 4, 'bra', lens['setfocus'], '2e7ff000')                   # push lr
    for i, (site, rn, mf) in enumerate(CASES):
        stock_snap, stock_inf = (4, 5) if mf else (3, 4)
        assert rd(site, 4) == bytes([0x60 | rn, stock_snap, 0x7f, 0x02]), (hex(site), rd(site, 4).hex())
        jump(site, 'bra', menu[f'snapcase{i}'], rd(site, 4).hex())
        word(site + 4, '%08x' % (0x6000f000 | rn << 24 | (NF5 if mf else NF4) << 16), '%08x' % (0x6000f000 | rn << 24 | stock_inf << 16))
    word(0x20203a78, 0x80500000 | NF5 + 1, '80500006')                          # quick popup commit: position < 6 -> 10
    jump(0x201f02c0, 'bl', menu['livefocus'], '61026001')     # ldi r1,#2 -> ldi r0,#1
    # list without MF: r3 = position + 1 for every position past SPOT (stock: 3 -> 4, else 5)
    assert rd(0x201f02ac, 4)[:2] == bytes([0x63, 0x04]) and rd(0x201f02b0, 4)[:2] == bytes([0x63, 0x05])
    jump(0x201f02a0, 'bra', 0x201f02ac, rd(0x201f02a0, 4).hex())
    patch(0x201f02ac, M.asm('add3 r3,r4,#1', 0x201f02ac)[0])
    jump(0x201f02b0, 'bra', 0x201f02c0, rd(0x201f02b0, 4).hex())
    jump(DEFAULTS_HOOK, 'bl', menu['defaults'], 'a1020028')
    return dict(words=words, tab5=t5, tab4=t4, o_f5=o_f5, o_f4=o_f4, lens=lens, menu=menu)
