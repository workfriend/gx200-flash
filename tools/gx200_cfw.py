#!/usr/bin/env python3
"""GX200 1.25 custom-firmware patch set (work in progress).

Every patch is (address, expected_old_hex, new_hex) against the stock claunch3 RAM image; emu_call.call(code=...)
and the image builder refuse to apply a patch whose old bytes do not match. Nothing here touches a camera.

Where the code lives (NOTES "Sections"): the camera loads file sections on request and
never asks for 1, 4, 11 and 12, the four empty 16-byte stub modules the first builds used. The loaded sections 3, 5, 9
and 10 are followed, in the file AND in RAM, by zero padding (and 3 / 10 by those stubs), so the image builder grows
these four sections over it and the camera's own load brings our bytes in. Section 1 is never used.
patches() returns (P, SEG): P = in-segment patches (old bytes verified), SEG = {addr: bytes} new segment data.
Regions: 'shoot' = sections 3 + 5 (loaded before the camera module starts), 'near' = section 9 (same upper address
half as the stock table it replaces), 'menu' = section 10.

Menu:
  - SETUP row 30 "Min. Shutter" (settings+0x800); USB row moves to row 31, short-setup entry moves to free space,
    count 30 -> 31.
  - Film looks are extra entries 9.. of the camera's own Image Settings list (all six shooting lists + the Fn/ADJ quick
    popup). They are style codes 8.. in settings+40, the byte the stock styles use (0..7), so My Settings, change
    detection and Restore Defaults handle them unchanged. Every stock reader treats a code >= 8 as Normal.
Develop: a look = the Normal style with its tone curve and colour matrix replaced (hooks at 0x200d27e4 / 0x200d2844).
"""
import functools, os, struct, sys
sys.path.insert(0, os.path.dirname(__file__))
import gx200_text as T
import m32asm as M
import gx200_looks as Lk
import gx200_cfw_snap as S
import cfw_shutter_cap as SC

FREE = {'shoot': [(0x200c8bc4, 0x200c8c00), (0x200c8c10, 0x200c9000), (0x200f608c, 0x200f6400)],
        'near': [(0x2024a890, 0x2024ac00)],
        'menu': [(0x20275c04, 0x20276000), (0x20276010, 0x20276400), (0x20276410, 0x20276800)]}

class Alloc:
    def __init__(self):
        self.blocks = {k: [list(b) for b in v] for k, v in FREE.items()}; self.items = []; self.region = 'menu'
    def put(self, data, align=4, region=None):
        for b in self.blocks[region or self.region]:
            a = (b[0] + align - 1) & ~(align - 1)
            if a + len(data) <= b[1]:
                b[0] = a + len(data); self.items.append((a, bytes(data))); return a
        raise SystemExit(f'out of free space ({region or self.region})')

STOCK_PATH = 'fw/gx200_3.bin'                 # Ricoh's stock claunch3; the builder sets this to its input

@functools.lru_cache(maxsize=None)
def _segments(path):
    """[(load, bytes)] of the stock file, in file order."""
    d = open(path, 'rb').read(); out = []
    for i in range(0x20, 0x160, 20):
        off, load, size, _, _ = struct.unpack_from('>5I', d, i)
        if size in (0, 0xffffffff) or off > len(d): break
        out.append((load, d[0x200 + off:0x200 + off + size]))
    return out

def segments():
    return _segments(STOCK_PATH)

def rd(a, n):
    for load, b in segments():
        if load <= a and a + n <= load + len(b): return b[a - load:a - load + n]
    raise SystemExit(f'{a:#x}: not inside any segment')

def u32(v): return struct.pack('>I', v)

def label(alloc, text, langs=None):
    """10-language label table; same text for every language unless langs given (list of 10 strings)."""
    if langs is None:                                    # one string, ten pointers to it
        sp = alloc.put(T.encode(text) + b'\0\0', align=2); ptrs = [sp] * 10
    else:
        ptrs = [alloc.put(T.encode(s) + b'\0\0', align=2) for s in langs]
    return alloc.put(b''.join(u32(p) for p in ptrs))

MINSHUT_OPTS = ['Auto', '1/30', '1/60', '1/125', '1/250']
MINSHUT_TV = [None, 79, 95, 111, 127]          # LoTv in 1/16 EV (16*log2(1/t)); None = stock (adj 0x455/0x456)
SET_STYLE = 40                                 # stock Image Settings byte: 0..7 stock styles, 8..15 = film looks
STYLE_BASE = 8
LOOK_MODES = {'tone': (3, 4, 5, 7, 8, 9, 57), 'colour': (3, 4, 5, 6, 7, 8, 9)}   # develop setup modes a look may touch
STYLE_TABLE = 0x2024a4ce                       # stock: list position 1..8 -> style code
STYLE_TABLE_SITES = (0x201ff414, 0x201ff5bc, 0x201ff81c, 0x201ff978, 0x20203e88, 0x202065a8, 0x20206850, 0x20207128,
                     0x20207284, 0x202073cc, 0x2020768c, 0x20207ab8, 0x20207f3c)
HINTS = 0x202eee74
HINT_SITES = ((0x20283268, 0x20283264, 0), (0x20283348, 0x20283344, 1), (0x202833f8, 0x202833f0, 1))   # or3, seth, reg
STYLE_ROWS = (0x202e0dd0, 0x202e1080, 0x202e1150, 0x202e1280, 0x202e13b0, 0x202e14f0)
STYLE_GETTER = 0x201d9c4c                      # stock: style in force (1 = Normal in the scene modes)
CAP_HOOK, STEP_HOOKS = 0x20193e38, (0x20192bdc, 0x20192f0c)   # reads of the per-aperture shutter cap (cfw_shutter_cap.py)
SET_MINSHUT = 0x800                            # settings-block byte (0..4); static use map tops out at 0x292 (NOTES)

HOOKS = {}
LABELS = {}                                    # hook name -> {label: address}
LOOK = {}                                      # film-look buffers/state bytes, filled by patches()
DATA_SITES = set()                             # patch addresses that hold data (menu tables), not code; for audits

def patches():
    A = Alloc(); P = []
    def patch(addr, new, data=False):
        if data: DATA_SITES.add(addr)
        P.append((addr, rd(addr, len(new)).hex(), bytes(new).hex()))
    # --- new row data
    title = label(A, 'Min. Shutter')
    opts = A.put(b''.join(u32(label(A, o)) for o in MINSHUT_OPTS))
    new_row = u32(title) + u32(opts) + bytes([len(MINSHUT_OPTS), 1, 0, 1]) + u32(0)
    LK = Lk.camera_looks(); N = len(LK); NPOS = 8 + N
    # --- make room: move the short-setup entry (0x202e8108, ref'd only by ptr @0x202e1624; no code/disp-form refs)
    short = rd(0x202e8108, 16); usb = rd(0x202e80f8, 16)
    patch(0x202e1624, u32(A.put(short)), data=True)                    # list ptr table slot @68 (kind 3)
    patch(0x202e8108, usb, data=True)                                  # USB row -> row 31
    for site in (0x2023a784, 0x2023b4c4, 0x2023b4e0, 0x2023b4ec):
        ins = rd(site, 4); assert ins[2:] == b'\x81\x01' and ins[0] & 0xf0 == 0x80 and ins[1] & 0xf0 == 0xe0, hex(site)
        patch(site, ins[:2] + b'\x81\x11')                  # or3 rX,rX,#0x8101 -> #0x8111 (USB cur byte)
    patch(0x202e80f8, new_row, data=True)                              # row 30 = Min. Shutter
    patch(0x202e1636, bytes([31]), data=True)                          # SETUP item count (+1 for USB when shown)
    # --- LoTv hook: replaces the call to 0x2009f684 at 0x20194354 (inside the LoTv copy routine 0x201941bc).
    #     After the stock copy has set adj+0x80/0x81, override both with the chosen Tv if settings[0x800] is 1..4,
    #     then tail into the original 0x2009f684 so its return value and the stock +adj[1097] step are unchanged.
    A.region = 'shoot'
    tvtab = A.put(bytes([0] + MINSHUT_TV[1:]))
    hook_src = f'''
        push lr
        li32 r1,#0x2007f390
        ld r1,@r1
        ldub r2,@({SET_MINSHUT},r1)
        beqz r2,orig
        cmpui r2,#{len(MINSHUT_OPTS)}
        bnc orig
        li32 r3,#{tvtab}
        add r3,r2
        ldub r3,@(0,r3)
        li32 r1,#0x2007f388
        ld r1,@r1
        stb r3,@(128,r1)
        stb r3,@(129,r1)
    orig:
        li32 r0,#0x2009f684
        jl r0
        pop lr
        jmp lr
    '''
    n = len(M.asm(hook_src, 0x20276000)[0])
    hook_at = A.put(bytes(n))
    code, _ = M.asm(hook_src, hook_at); assert len(code) == n
    A.items[-1] = (hook_at, code)
    site = rd(0x20194354, 8)
    assert site == bytes.fromhex('d0c0200980e0f684'), site.hex()       # seth r0,#0x2009 ; or3 r0,r0,#0xf684
    patch(0x20194354, bytes.fromhex(f'd0c0{hook_at >> 16:04x}80e0{hook_at & 0xffff:04x}'))
    HOOKS['lotv'] = (hook_at, code)
    # --- 1/250 at the widest apertures: the program's shutter cap (1/128 s) follows the setting (cfw_shutter_cap.py)
    cap_src = SC.src(0x2007f390, SET_MINSHUT, len(MINSHUT_OPTS), tvtab, 0x204b)
    n = len(M.asm(cap_src, 0x20276000)[0]); cap_at = A.put(bytes(n))
    code, LABELS['cap'] = M.asm(cap_src, cap_at); assert len(code) == n
    A.items[-1] = (cap_at, code); HOOKS['cap'] = (cap_at, code)
    for site, old, lb in [(CAP_HOOK, 'd0c0204b', 'capmax')] + [(a, SC.STEP_OLD, 'capstep') for a in STEP_HOOKS]:
        assert rd(site, 4).hex() == old, (hex(site), rd(site, 4).hex())
        patch(site, M.asm(f'bl {LABELS["cap"][lb]:#x}', site)[0])
    A.region = 'menu'
    # --- Setup menu sync. Both functions end in the word 'pop r8 -> jmp lr' (28ef1fce); it becomes 'bra stub',
    #     the stub does its work with r1-r3 only (r0 is the stock return value) and ends with the same pop r8/jmp lr.
    ROWCUR = 0x202e8101                                   # cur byte of row 30 (Min. Shutter), 1-based
    def tail_hook(name, site, body):
        src = body + '\n        pop r8\n        jmp lr\n'
        n = len(M.asm(src, 0x20276000)[0]); at = A.put(bytes(n))
        code, _ = M.asm(src, at); A.items[-1] = (at, code)
        assert rd(site, 4) == bytes.fromhex('28ef1fce'), (name, rd(site, 4).hex())
        disp = ((at - site) >> 2) & 0xffffff
        patch(site, struct.pack('>I', 0xFF000000 | disp))
        HOOKS[name] = (at, code)
    # init (0x2023a4cc, entering Setup): row cur = settings[0x800] + 1, out-of-range -> 1 (Auto)
    tail_hook('setup_init', 0x2023ad10, f'''
        li32 r1,#0x2007f390
        ld r1,@r1
        ldub r2,@({SET_MINSHUT},r1)
        cmpui r2,#{len(MINSHUT_OPTS)}
        bc ok
        ldi r2,#0
    ok:
        addi r2,#1
        li32 r1,#{ROWCUR}
        stb r2,@(0,r1)''')
    # apply (0x2023b290, rows -> settings): settings[0x800] = cur - 1, cur outside 1..5 -> repaired to 1 (stock idiom)
    tail_hook('setup_apply', 0x2023cfa8, f'''
        li32 r1,#{ROWCUR}
        ldub r2,@(0,r1)
        beqz r2,fix
        cmpui r2,#{len(MINSHUT_OPTS) + 1}
        bc good
    fix:
        ldi r2,#1
        stb r2,@(0,r1)
    good:
        addi r2,#-1
        li32 r1,#0x2007f390
        ld r1,@r1
        stb r2,@({SET_MINSHUT},r1)''')
    # --- Film looks in the Image Settings list: positions 9..16 = style codes 8..15
    base_opts = rd(0x202e0a18, 32); assert rd(0x202e16b4, 8) == u32(0x202e0a18) + bytes([8, 0, 0, 0])
    opts16 = A.put(base_opts + b''.join(u32(label(A, n)) for n, *_ in LK))
    sub = rd(0x202e0d50, 64); normal = sub[16:24]                     # per-option 8-byte records; position 3 = Normal
    assert normal == bytes.fromhex('0000000000000100')
    sub16 = A.put(sub + normal * N)
    for r in STYLE_ROWS:
        assert rd(r + 4, 12) == u32(0x202e0a18) + bytes([8, 1, 0, 0]) + u32(0x202e0d50), hex(r)
        patch(r + 4, u32(opts16) + bytes([NPOS, 1, 0, 0]) + u32(sub16), data=True)
    patch(0x202e16b4, u32(opts16) + bytes([NPOS, 0, 0, 0]), data=True)             # Fn/ADJ quick popup, kind 5
    # quick popup painter 0x20283514..: button hint of the highlighted entry, 12 B {.., button label, text label} per
    # entry at 0x202eee74, 8 entries, not bounds-checked -> 16-entry copy, looks have no hint (all 0)
    hints = A.put(rd(HINTS, 96) + bytes(12 * N))
    for lo_site, hi_site, reg in HINT_SITES:
        assert rd(hi_site, 4) == bytes([0xd0 | reg, 0xc0, 0x20, 0x2e]) and rd(lo_site, 4) == bytes([0x80 | reg, 0xe0 | reg, 0xee, 0x74])
        patch(hi_site, bytes([0xd0 | reg, 0xc0]) + struct.pack('>H', hints >> 16))
        patch(lo_site, bytes([0x80 | reg, 0xe0 | reg]) + struct.pack('>H', hints & 0xffff))
    table = A.put(rd(STYLE_TABLE, 9) + bytes(STYLE_BASE + i for i in range(N)), region='near')
    assert table >> 16 == STYLE_TABLE >> 16
    for a in STYLE_TABLE_SITES:                                       # only the or3 low half changes
        ins = rd(a, 4); assert ins[2:] == b'\xa4\xce' and ins[0] & 0xf0 == 0x80 and ins[1] & 0xf0 == 0xe0, hex(a)
        patch(a, ins[:2] + struct.pack('>H', table & 0xffff))
    assert rd(0x20203e64, 4) == bytes.fromhex('80500009')             # quick popup: cmpui r0,#9 = position range check
    patch(0x20203e64, bytes.fromhex('8050') + struct.pack('>H', NPOS + 1))
    def insn_hook(name, site, old, src):
        n = len(M.asm(src, 0x20276000)[0]); at = A.put(bytes(n))
        code, _ = M.asm(src, at); A.items[-1] = (at, code)
        assert rd(site, 4) == bytes.fromhex(old), (name, rd(site, 4).hex())
        patch(site, struct.pack('>I', 0xFF000000 | (((at - site) >> 2) & 0xffffff)))
        HOOKS[name] = (at, code)
    # style code -> list position: each stock switch falls through to 'ldi r8,#1' (Auto Levels) for an unknown code
    for name, site, reg in (('pos_movie', 0x20200adc, 'r4'), ('pos_p', 0x202018e4, 'r2'), ('pos_all', 0x202025a4, 'r2'),
                            ('pos_popup', 0x20203d60, 'r3')):
        insn_hook(name, site, '6801f000', f'''
        mv r8,{reg}
        addi r8,#-{STYLE_BASE}
        cmpui r8,#{N}
        bc look
        ldi r8,#-8
    look:
        addi r8,#9
        bra {site + 4:#x}''')
    # quick popup, live update while the cursor moves: position -> code switch, default 'ldi r3,#5' (Setting2)
    insn_hook('popup_live', 0x201f1180, '6305f000', f'''
        addi r3,#-9
        cmpui r3,#{N}
        bc look
        ldi r3,#{5 - STYLE_BASE}
    look:
        addi r3,#{STYLE_BASE}
        bra 0x201f1184''')
    # --- Film Look: develop-flush hooks (details: gx200/NOTES.md "CFW step 3").
    #     Develop setup 0x200D261C sends parameter objects to the image processor through 0x20354c04(id, struct), each
    #     only when its dirty bit is set in r10 (setter results | flags 0x200ea4f8); the structs are rebuilt only when a
    #     setting changes. A look touches two of them:
    #       id 17 tone   (0x200ea7dc, 0xb0 bytes read; curve at +0x44)   site 0x200d27e4: and3 r0,r10,#8 / beqz / call 0x200d72b8
    #       id 19 colour (0x200ea890, 0xc4 bytes read; matrix at +0x98)  site 0x200d2844: and3 r0,r10,#2 / beqz / call 0x200d75d4
    #     (byte ranges measured by flipping each byte of the buffer passed to the driver).
    #     At each site the skip branch becomes a nop and the call goes to 'lookflush' with a site descriptor:
    #       not dirty and look unchanged since this site last flushed -> jump to the stock skip address (exactly stock;
    #           'last' starts at 0, so with the look Off the path is stock from boot on)
    #       look Off                                                   -> the stock flush call (exactly stock)
    #       look k                                                     -> copy the stock struct to the site's own
    #           buffer, patch the look's data into the copy, flush the copy with the same driver call.
    #     The stock structs are never written. Loops have constant bounds. Registers: r0-r7 (caller-saved; the stock
    #     flush functions take no arguments), r8 saved/restored; r10 (caller's dirty mask) is only read.
    A.region = 'shoot'
    for n, t, m in LK: assert len(t) == 32 and len(m) == 28 and m[20:] == Lk.STOCK_MATRIX[20:]
    TT = A.put(b''.join(t for n, t, m in LK))                         # tone curves, 32 B per look
    MT = A.put(b''.join(m for n, t, m in LK))                     # YCbCr matrices, 28 B per look
    D_MASK, D_ID, D_SRC, D_BUF, D_WORDS, D_STOCK, D_SKIP, D_LAST, D_APPLY, D_MODES = range(0, 40, 4)
    sites = {   # name: (site, dirty bit, id, struct, bytes, stock flush, stock skip target, apply routine)
        'tone':   (0x200d27e4, 8, 17, 0x200ea7dc, 0xb0, 0x200d72b8, 0x200d2814, 'apply_tone'),
        'colour': (0x200d2844, 2, 19, 0x200ea890, 0xc4, 0x200d75d4, 0x200d2874, 'apply_colour'),
    }
    # The same setup also serves picture decoding (playback, power-off picture: mode 1) and data that is already YCbCr. A look
    # may only replace what stock really takes from the style there: the curve where stock uses a develop curve, the matrix
    # where stock converts RGB -> YCbCr (in 1, 2, 57 it is the identity). Elsewhere the site behaves as with no look, which
    # also puts the stock object back if the hardware still holds a look's. Bit m = mode m, bit 10 = mode 57.
    modes = {'tone': LOOK_MODES['tone'], 'colour': LOOK_MODES['colour']}
    modebits = {k: sum(1 << (10 if m == 57 else m) for m in v) for k, v in modes.items()}
    bufs = {k: A.put(bytes(v[4])) for k, v in sites.items()}          # RAM buffers (zero in the file)
    last = {k: A.put(bytes(4)) for k in sites}                        # look at this site's last flush (0 = no look, as at boot)
    def put_code(name, src):
        n = len(M.asm(src(0x20276000), 0x20276000)[0]); at = A.put(bytes(n)); k = len(A.items) - 1
        def fix():
            code, labels = M.asm(src(at), at); assert len(code) == n
            A.items[k] = (at, code); HOOKS[name] = (at, code); LABELS[name] = labels
        return at, fix
    fixups = []
    def common_src(org):
        return f'''
        push r8                       ; r4 = site descriptor
        push lr
        mv r8,r4
        li32 r0,#{STYLE_GETTER}
        jl r0                         ; r0 = style in force
        addi r0,#-{STYLE_BASE}
        ldi r2,#0                     ; r2 = look (1..{N}), 0 = no look
        cmpui r0,#{N}
        bnc gotlook
        mv r1,r9                      ; r9 = setup mode (kept by 0x200D261C from its entry on)
        cmpui r1,#10
        bc modeok
        addi r1,#-57
        bnez r1,gotlook
        ldi r1,#10
    modeok:
        ld r3,@({D_MODES},r8)
        srl r3,r1
        and3 r3,r3,#1
        beqz r3,gotlook
        mv r2,r0
        addi r2,#1
    gotlook:
        ld r3,@({D_LAST},r8)          ; r1 = look at last flush; record the current one
        ldub r1,@(0,r3)
        stb r2,@(0,r3)
        ld r0,@({D_MASK},r8)
        and r0,r10
        bnez r0,flush
        beq r1,r2,skip
    flush:
        beqz r2,stock
        ld r4,@({D_SRC},r8)
        ld r5,@({D_BUF},r8)
        ld r6,@({D_WORDS},r8)
        bl copyw
        ld r0,@({D_APPLY},r8)         ; apply(r2 = look, r8 = descriptor)
        jl r0
        ld r4,@({D_ID},r8)
        ld r5,@({D_BUF},r8)
        li32 r0,#0x20354c04
        jl r0
        slli r0,#16                   ; sign-extend like the stock flush functions
        srai r0,#16
        bra out
    stock:
        ld r0,@({D_STOCK},r8)
        jl r0
    out:
        pop lr
        pop r8
        jmp lr
    skip:
        ld r0,@({D_SKIP},r8)          ; continue at the stock skip address, as if the call had never been reached
        pop lr
        pop r8
        jmp r0
    copyw:                            ; copy r6 words r4 -> r5 (r6 >= 1); clobbers r0, r4-r6
        ld r0,@(0,r4)
        st r0,@(0,r5)
        addi r4,#4
        addi r5,#4
        addi r6,#-1
        bnez r6,copyw
        jmp lr
    '''
    common_at, f = put_code('lookflush', common_src); fixups.append(f)
    # apply routines: buf[dst_off..] = the look's own data, copied unchanged (r2 = look 1..N)
    copyw_of = lambda at: M.asm(common_src(at), at)[1]['copyw']
    def apply_src(dst_off, table, size):
        return lambda org: f'''
        push lr
        addi r2,#-1
        ldi r3,#{size}
        mul r3,r2
        li32 r4,#{table}
        add r4,r3
        ld r5,@({D_BUF},r8)
        add3 r5,r5,#{dst_off}
        ldi r6,#{size // 4}
        li32 r0,#{copyw_of(common_at)}
        jl r0
        pop lr
        jmp lr
    '''
    apply_at = {}
    apply_at['apply_tone'], f = put_code('apply_tone', apply_src(0x44, TT, 32)); fixups.append(f)
    apply_at['apply_colour'], f = put_code('apply_colour', apply_src(0x98, MT, 28)); fixups.append(f)
    for name, (site, mask, did, src, nbytes, stock, skip, apply) in sites.items():
        assert nbytes % 4 == 0
        desc = A.put(b''.join(u32(v) for v in (mask, did, src, bufs[name], nbytes // 4, stock, skip, last[name], apply_at[apply], modebits[name])))
        entry_at, f = put_code(f'entry_{name}', lambda org, d=desc: f'li32 r4,#{d}\nbra {common_at:#x}'); fixups.append(f)
        old = rd(site, 20)                                            # and3 r0,r10,#m / beqz r0,skip / seth / or3 / jl r0
        assert old[:4] == bytes.fromhex(f'80ca{mask:04x}'), (name, old.hex())
        assert old[4:6] == bytes.fromhex('b080') and site + 4 + 4 * struct.unpack('>h', old[6:8])[0] == skip, (name, old.hex())
        assert old[8:] == bytes.fromhex(f'd0c0{stock >> 16:04x}80e0{stock & 0xffff:04x}1ec0f000'), (name, old.hex())
        patch(site + 4, bytes.fromhex('7000f000'))                    # beqz -> nop || nop
        patch(site + 8, bytes.fromhex(f'd0c0{entry_at >> 16:04x}80e0{entry_at & 0xffff:04x}'))
    for f in fixups: f()
    LOOK.update(buf=bufs, last=last, tt=(TT, 32 * len(LK)), mt=(MT, 28 * len(LK)))
    # --- tone getter 0x200d7284 ('*r4 = 44; return 0x200ea7dc'): consumers are Auto Levels (0x200d2a6c builds the
    #     0x2043a130 tone override from it) and the curve readers 0x200d2b4c/0x200d2c04. While the hardware holds a
    #     look's tone (look of its last flush != 0) return the tone buffer, so Auto Levels remaps the look's curve.
    S17, B17, L17 = sites['tone'][3], bufs['tone'], last['tone']
    get_src = lambda org: f'''
        li32 r1,#{L17}
        ldub r1,@(0,r1)
        li32 r0,#{S17}
        beqz r1,ret
        li32 r0,#{B17}
    ret:
        ldi r1,#44
        jmp lr
    '''
    get_at, f = put_code('getter', get_src); f()
    assert rd(0x200d7284, 16) == bytes.fromhex('612c2124d0c0200e80e0a7dc1fcef000'), rd(0x200d7284, 16).hex()
    patch(0x200d7288, struct.pack('>I', 0xFF000000 | (((get_at - 0x200d7288) >> 2) & 0xffffff)))   # seth -> bra getter
    # --- snap distances in FOCUS (gx200_cfw_snap.py)
    def seth_of(oa):
        reg = rd(oa, 4)[0] & 0x0f
        for back in range(4, 40, 4):
            if rd(oa - back, 2) == bytes([0xd0 | reg, 0xc0]): return oa - back
        raise SystemExit(f'{oa:#x}: no seth')
    LOOK['snap'] = S.apply(A, rd, patch, label, seth_of, HOOKS, LABELS)
    # --- the allocated data itself goes into the grown sections
    SEG = {}
    for a, data in A.items:
        assert not any(load <= a < load + len(b) for load, b in segments()), hex(a)
        SEG[a] = data
    LOOK['free'] = {k: sum(b[1] - b[0] for b in v) for k, v in A.blocks.items()}
    return P, SEG

if __name__ == '__main__':
    P, SEG = patches()
    used = sum(len(d) for d in SEG.values())
    print(f'{len(P)} patches, {used} bytes of free space used, left {LOOK["free"]}')
    for a, o, n in P: print(f'{a:08x} {o[:32]:32} -> {n[:32]}')
    for name, (at, code) in HOOKS.items():
        print(f'--- hook {name} @ {at:#x}')
        for l in M.disasm(code, at): print(l)
