#!/usr/bin/env python3
"""Validate ADJROM.DAT / ADJRAM.DAT saved by gx200/recovery/adj_backup/claunch8 (run from m32r-cam/work).

  python3 -I ../tools/gx200_check_adjdump.py ADJROM.DAT [ADJRAM.DAT]

After an official 1.25 update, flash block 17 holds every V/W word that the stock claunch8 wrote (it commits with
UEE00). So a genuine, complete ADJROM.DAT must match the stock claunch8 at every V offset. Words that claunch8 does not
write are per-unit calibration: they're reported (blank 0xFF/0x00 runs flagged), not judged.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import claunch as K

SIZE = 0x4000

def vw(path='fw/gx200_8.bin'):
    r = K.records(K.load(path))
    return {v0: v1 for (l0, v0), (l1, v1) in zip(r, r[1:]) if l0 == 'V' and l1 == 'W'}

def check(path, words, strict):
    d = open(path, 'rb').read()
    ok = len(d) == SIZE
    print(f'{path}: {len(d)} bytes {"OK" if ok else f"!= {SIZE} (BAD)"}')
    if not ok: return False
    bad = [(a, w, int.from_bytes(d[a:a + 2], 'big')) for a, w in sorted(words.items())
           if a + 2 <= SIZE and int.from_bytes(d[a:a + 2], 'big') != w]
    print(f'  stock claunch8 words matching: {len(words) - len(bad)}/{len(words)}')
    for a, w, g in bad[:12]: print(f'    V{a:04X}: claunch8 {w:04x}, file {g:04x}')
    ff, zz = d.count(b'\xff' * 16), d.count(b'\x00' * 16)
    covered = set(x for a in words for x in (a, a + 1))
    unit = [i for i in range(SIZE) if i not in covered]
    print(f'  per-unit bytes (not written by claunch8): {len(unit)}; '
          f'16-byte runs of FF: {ff}, of 00: {zz}; whole file blank: {d in (b"\xff" * SIZE, b"\0" * SIZE)}')
    good = not bad and d not in (b'\xff' * SIZE, b'\0' * SIZE)
    if not strict and bad: print('  (RAM copy: runtime may legitimately differ; compare with ADJROM instead)')
    return good if strict else True

if __name__ == '__main__':
    words = vw()
    rom = check(sys.argv[1], words, strict=True)
    if len(sys.argv) > 2:
        check(sys.argv[2], words, strict=False)
        a, b = open(sys.argv[1], 'rb').read(), open(sys.argv[2], 'rb').read()
        if len(a) == len(b) == SIZE:
            diff = [i for i in range(SIZE) if a[i] != b[i]]
            print(f'ADJROM vs ADJRAM: {len(diff)} bytes differ' + (f' (first at {diff[0]:#x})' if diff else ''))
    print('VERDICT:', 'ADJROM backup looks genuine and complete' if rom else 'DO NOT PROCEED: backup does not check out')
    sys.exit(0 if rom else 1)
