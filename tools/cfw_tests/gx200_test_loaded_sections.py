#!/usr/bin/env python3
"""GX200: does every CFW byte reach RAM through the CAMERA'S OWN section loader? (run from m32r-cam/work)
  python3 -I ../tools/cfw_tests/gx200_test_loaded_sections.py [claunch3]

The component loader 0x2003ae54 walks the table 0x2008169c (28 B: name[16], section, init, start) and loads each entry's
section with 0x20052fa4. Sections 1, 4, 11, 12 are never requested; an early build had all its code there, so it
would never have reached RAM.
  1. Only section 0 (boot code) and 15 (low RAM) are preloaded; every stub slot holds 0xFF; the file sits in emulator RAM
     as "flash". EMULATION-ONLY patches: the two flash reads 0x20052d48 (sectors) / 0x20052d8c (header) copy from there;
     the components' own init calls and the cache flush at the end of a section load are skipped.
  2. Loaded flags 0x200912e0 == emu_call.LOADED; every loaded section == the file; every generator byte is in RAM.
Exit status 0 only if everything passes. NOT covered: the boot code (not in our files) and real flash hardware."""
import os, sys, multiprocessing
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import emu_call as C, gx200_cfw as F, claunch as K, m32asm as A

CFW = sys.argv[1] if len(sys.argv) > 1 else '../gx200/cfw/build/claunch3'
FLASH, HDRCOPY, FLAGS = 0x20900000, 0x20880000, 0x200912e0
SLOTS = (0x20091c00, 0x200c8c00, 0x20276000, 0x20276400)

def patch(addr, src):
    c = A.asm(src, addr)[0]; return (addr, F.rd(addr, len(c)).hex(), c.hex())

def boot(path):
    C.E.RAM_SZ = 0x1000000; C.E.IO_PAGES = []
    raw = bytes(K.load(path)); segs = C.file_segments(path)
    copy = lambda setup: setup + '''
    loop:
        beqz r6,done
        ld r1,@r2
        st r1,@(0,r4)
        addi r2,#4
        addi r4,#4
        addi r6,#-4
        bra loop
    done:
        ldi r0,#0
        jmp lr'''
    code = [patch(0x20052d48, copy(f'slli r5,#9\nslli r6,#9\nli32 r2,#{FLASH}\nadd r2,r5')),
            patch(0x20052d8c, copy(f'mv r6,r5\nli32 r2,#{HDRCOPY}')),
            (0x2003ae88, 'a0c80014', '6000f000'), patch(0x200531d4, 'bra 0x200531e8')]
    body = raw[0x200:]; body += bytes(-len(body) % 512)
    pokes = {a: b'\xff' * 0x400 for a in SLOTS}; pokes.update({FLASH: body, HDRCOPY: raw[:0x200]})
    ram, _ = C.call(0x2003ae54, code=code, pokes=pokes, os_stub=True, allow_print=True, segs=[segs[0], segs[15]], timeout=100)
    return bytes(ram)

def main():
    bad = 0; at = lambda ram, a, n: ram[a - 0x20000000:a - 0x20000000 + n]
    def ck(ok, msg):
        nonlocal bad; bad += not ok; print(('PASS  ' if ok else 'FAIL  ') + msg, flush=True)
    with multiprocessing.get_context('fork').Pool(2) as pool: rs, rc = pool.map(boot, [C.E.FW, CFW])
    for name, path, ram in (('stock', C.E.FW, rs), ('CFW', CFW, rc)):
        got = [i for i in range(16) if at(ram, FLAGS, 16)[i]]
        ck(tuple(sorted(set(got) | {0, 15})) == C.LOADED, f'{name}: component loader loaded sections {got}')
        for i in got:
            l, b = C.file_segments(path)[i]
            ck(at(ram, l, len(b)) == b, f'{name}: section {i} {l:#x}+{len(b):#x} in RAM == file')
    P, SEG = F.patches(); want = dict(SEG); want.update({a: bytes.fromhex(n) for a, _, n in P})
    miss = [hex(a) for a, d in want.items() if at(rc, a, len(d)) != d]
    ck(not miss, f'CFW: all {len(P)} patches and {len(SEG)} code/data blocks ({sum(map(len, SEG.values()))} B) are in RAM; '
                 f'missing {miss[:6] or "none"}')
    ck(at(rc, 0x20091c00, 0x400) == b'\xff' * 0x400, 'CFW: slot 0x20091c00 (section 1) stays unloaded, nothing of ours is there')
    cs = {l: b for l, b in C.camera_segments(CFW)}
    ck(all(at(rc, l, len(b)) == b for l, b in cs.items() if l > 0x2002d800), 'sections 1..14: emu_call.camera_segments == what the loader produced')
    print('\nRESULT:', 'PASS' if not bad else f'FAIL ({bad})'); return bad != 0

if __name__ == '__main__': sys.exit(main())
