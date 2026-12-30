#!/usr/bin/env python3
"""Generic GX200 function runner on the GDB M32R simulator (reuses emu_nr.py's ELF/stub code).

  from emu_call import call
  ram, io = call(0x2019255c, r4=1, pokes={addr: bytes}, adj=bytearray(...))

- Firmware segments from work/fw/gx200_3.bin load unmodified, except the print routine 0x2003305C = exit(42)
  (any firmware debug/error message fails the run, unless allow_print=True, which turns it into a plain return).
- adj block (*0x2007F388 = 0x20022000) defaults to the firmware's own default adjust image (0x20084790) overlaid
  with claunch8 (REAL values); pass adj= to override.
- Raises RuntimeError on any non-clean exit (signal, fault, timeout, missing end marker).
Run from m32r-cam/work."""
import os, sys, struct, subprocess, tempfile
sys.path.insert(0, os.path.dirname(__file__))
import emu_nr as E

DEFAULT_ADJ_IMG = 0x20084790
MAGADDR = 0x205F8000
SEQ_RESULTS = 0x205E2000      # per-call r0 in seq mode          # end marker location (stub at 0x205F0000)

def fw_flat():
    d = open('dis/gx200.bin', 'rb').read(); base = int(open('dis/gx200.base').read().strip(), 0)
    return d, base

def default_adj(claunch8='fw/gx200_8.bin', size=0x4000):
    d, base = fw_flat()
    a = bytearray(d[DEFAULT_ADJ_IMG - base: DEFAULT_ADJ_IMG - base + size])
    if claunch8:
        c = E.claunch8_adj(claunch8)
        import claunch
        toks = claunch.records(open(claunch8, 'rb').read())                 # strict parse
        for (l0, v0), (l1, _) in zip(toks, toks[1:]):
            if l0 == 'V' and l1 == 'W' and v0 + 2 <= size: a[v0:v0 + 2] = c[v0:v0 + 2]
    return a

LOADED = (0, 2, 3, 5, 6, 7, 8, 9, 10, 13, 14, 15)   # sections the camera puts in RAM (0 boot code; the rest component table
                                       # 0x2008169c; 15 low RAM). Re-derived by cfw_tests/gx200_test_loaded_sections.py

def file_segments(path=None):
    """All sections of a claunch3, in file order: [(load, bytes)]."""
    d = open(path or E.FW, 'rb').read(); out = []
    for i in range(0x20, 0x160, 20):
        off, load, size, _, _ = struct.unpack_from('>5I', d, i)
        if size in (0, 0xffffffff) or off > len(d): break
        out.append((load, d[0x200 + off:0x200 + off + size]))
    return out

def camera_segments(path=None):
    """Only what the camera loads. A stub slot no loaded section covers is filled with 0xFF, so any use of it hangs or
    faults instead of passing by luck. CFW suites must use this, never E.fw_segments (which loads everything)."""
    al = file_segments(path); out = [al[i] for i in LOADED]
    for i, (l, b) in enumerate(al):
        if i not in LOADED and not any(x <= l and l + 0x400 <= x + len(y) for x, y in out): out.append((l, b'\xff' * 0x400))
    return out

def build_stub(target, regs, seq=None):
    c = E.li32(15, E.STACK)
    for i, (t, rg) in enumerate(seq or [(target, regs)]):
        for r in (4, 5, 6, 7):
            c += E.li32(r, rg.get(r, 0) & 0xffffffff)
        c += E.li32(0, t) + E.pair(E.JL_R0)
        if seq:   # seq mode: r0 of call i also saved at SEQ_RESULTS + 4*i
            c += E.li32(1, SEQ_RESULTS + 4 * i) + E.pair(E.st(0, 1))
    c += E.li32(1, E.RESULT) + E.pair(E.st(0, 1))
    def write(addr, n):
        return E.pair(E.ldi8(0, 5), E.ldi8(1, 1)) + E.li32(2, addr) + E.li32(3, n) + E.pair(E.TRAP0)
    c += write(E.RAM_LO, E.RAM_SZ)
    for pg in E.IO_PAGES: c += write(pg, E.IO_SZ)
    c += write(MAGADDR, len(E.MAGIC))
    c += E.pair(E.ldi8(0, 1), E.ldi8(1, 0)) + E.pair(E.TRAP0)
    c += E.pair(E.ldi8(0, 1), E.ldi8(1, 99)) + E.pair(E.TRAP0)
    assert len(c) < 0x8000, 'stub too long'
    return c

def call(target, r4=0, r5=0, r6=0, r7=0, pokes=None, adj=None, code=None, allow_print=False, timeout=60, seq=None, trace=None, os_stub=False, segs=None):
    segs = segs if segs is not None else E.fw_segments()
    trap = ('2e7ff000', '1fce7000') if allow_print else (E.PRINT_TRAP[1], E.PRINT_TRAP[2])   # jmp lr ; nop
    patch = {'code': list(code or [])}
    todo = patch['code'] + [(E.PRINT_TRAP[0],) + trap]
    out = []
    done = set()
    for load, b in segs:
        b = bytearray(b)
        for addr, old, new in todo:
            if load <= addr < load + len(b):
                i = addr - load; ob, nb = bytes.fromhex(old), bytes.fromhex(new)
                if bytes(b[i:i+len(ob)]) != ob: raise SystemExit(f'patch {addr:#x}: expected {old} found {b[i:i+len(ob)].hex()}')
                b[i:i+len(nb)] = nb
                done.add(addr)
        out.append((load, b))
    missing = [hex(a) for a, _, _ in todo if a not in done]
    if missing: raise SystemExit(f'patch outside every loaded segment (would be silently lost): {missing[:8]}')
    a = adj if adj is not None else default_adj()
    # RAM image: zero RAM, then adj, settings, pokes, stub (pokes are applied as separate loads after)
    loads = out + [(E.ADJ, a), (E.SETTINGS, bytearray(0x1800))]
    if os_stub:   # RTOS service calls (trap #7 -> vector 0x5c): return E_OK. 'ldi r0,#0; mvfc r1,cr6(bpc); jmp r1'
        loads.append((0x5c, bytes.fromhex('600010d6')))   # ldi r0,#0 -> rte
    for addr, data in (pokes or {}).items():
        loads.append((addr, bytes(data)))
    loads.append((E.STUB, build_stub(target, {4: r4, 5: r5, 6: r6, 7: r7}, seq)))
    loads.append((MAGADDR, E.MAGIC))
    with tempfile.NamedTemporaryFile(suffix='.elf', delete=False) as t:
        t.write(E.elf(E.STUB, loads)); path = t.name
    try:
        tr = ['--trace-insn=on', f'--trace-file={trace}'] if trace else []
        p = subprocess.run([E.SIM] + tr + [f'--memory-region={E.RAM_LO:#x},{E.RAM_SZ:#x}', f'--memory-region={E.LOW_LO:#x},{E.LOW_SZ:#x}'] +
                           [f'--memory-region={pg:#x},{E.IO_SZ:#x}' for pg in E.IO_PAGES] + [path], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError('timeout')
    finally:
        os.unlink(path)
    o, err, rc = p.stdout, p.stderr.decode(errors='replace').strip(), p.returncode
    if rc != 0 or err or not o.endswith(E.MAGIC) or len(o) != E.RAM_SZ + E.IO_SZ * len(E.IO_PAGES) + len(E.MAGIC):
        raise RuntimeError(f'rc={rc} err={err[:300]!r} len={len(o)} magic={o.endswith(E.MAGIC)}')
    ram = o[:E.RAM_SZ]
    return ram, o[E.RAM_SZ:-len(E.MAGIC)]

def rd(ram, addr, fmt):
    return struct.unpack_from(fmt, ram, addr - E.RAM_LO)[0]
