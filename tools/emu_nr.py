#!/usr/bin/env python3
"""Run the GX200 capture NR setup (0x200D261C -> 0x200D2CF4 + apply routines)
in the GDB M32R simulator, for every NR menu value / gain / mode, and check
for clean exits.

Usage (from m32r-cam/work):
  SIM=/path/to/m32r-run python3 ../tools/emu_nr.py [--patch NAME] [--quick]

Each run passes only if:
  - the sim exits with code 0, nothing on stderr, no signal, no timeout
  - the stub's end marker is printed (the firmware function returned normally)
  - the 8 MB RAM dump comes back complete
Any other result is reported as a failure, with the sim's own message.

Nothing here touches a camera. Firmware bytes come from work/fw/gx200_3.bin.
"""
import os, sys, struct, random, subprocess, tempfile, concurrent.futures as cf

FW = 'fw/gx200_3.bin'
SIM = os.environ.get('SIM', os.path.join(os.path.dirname(__file__), 'bin', 'm32r-run'))
RAM_LO, RAM_SZ = 0x20000000, 0x800000
LOW_LO, LOW_SZ = 0x05000000, 0x10000
# Hardware I/O pages the code touches, mapped as plain memory (64 KB each).
# Each one was added only after the sim reported an access to it; see NOTES.
IO_PAGES = [0xFF700000, 0xF0310000, 0xF0340000, 0xF0350000]
IO_SZ = 0x10000
ADJ, SETTINGS = 0x20022000, 0x20026000          # *0x2007F388, *0x2007F390 defaults
NR_OFF = 552                                     # settings byte: NR menu value
GAIN_OFF = 7650                                  # adj halfword: gain code (16/stop)
STRUCT = 0x205E0000                              # r4 argument (capture params)
RESULT = 0x205E1000                              # stub stores r0 here
STUB = 0x205F0000
STACK = 0x205EFFF0
TARGET = 0x200D261C
MAGIC = b'EMU-END\n'

# ---------- firmware segments ----------
def fw_segments():
    d = open(FW, 'rb').read()
    segs = []
    for i in range(0x20, 0x160, 20):
        off, load, size, _, _ = struct.unpack_from('>5I', d, i)
        if size in (0, 0xffffffff) or off > len(d):
            break
        segs.append((load, d[0x200 + off:0x200 + off + size]))
    return segs

# ---------- stub (hand-encoded M32R) ----------
def seth(r, v): return struct.pack('>HH', 0xD0C0 | r << 8, v >> 16)
def or3(r, v):  return struct.pack('>HH', 0x80E0 | r << 8 | r, v & 0xFFFF)
def li32(r, v): return seth(r, v) + or3(r, v)
def ldi16(r, v): return struct.pack('>Hh', 0x90F0 | r << 8, v)
NOP = 0x7000
def pair(a, b=NOP): return struct.pack('>HH', a, b)
JL_R0 = 0x1EC0
TRAP0 = 0x10F0
def st(src, dst): return 0x2040 | src << 8 | dst        # st src,@dst
def ldi8(r, v): return 0x6000 | r << 8 | (v & 0xFF)

def build_stub(mode):
    c = b''
    c += li32(15, STACK)                     # sp
    c += li32(4, STRUCT)                     # r4 = params struct
    c += ldi16(5, mode)                      # r5 = mode
    c += li32(0, TARGET) + pair(JL_R0)       # call firmware
    c += li32(1, RESULT) + pair(st(0, 1))    # save return value
    def write(addr, n):
        return (pair(ldi8(0, 5), ldi8(1, 1)) + li32(2, addr) + li32(3, n) + pair(TRAP0))
    c += write(RAM_LO, RAM_SZ)               # full RAM dump
    for pg in IO_PAGES:
        c += write(pg, IO_SZ)                # I/O page dump
    c += write(STUB + 0x400, len(MAGIC))     # end marker
    c += pair(ldi8(0, 1), ldi8(1, 0)) + pair(TRAP0)   # exit(0)
    c += pair(ldi8(0, 1), ldi8(1, 99)) + pair(TRAP0)  # guard: exit(99) if ever reached
    c = c.ljust(0x400, b'\0') + MAGIC
    return c

# ---------- ELF writer ----------
def elf(entry, loads):
    loads = [(a, bytes(b)) for a, b in loads if b]
    ph, data = [], b''
    off = 52 + 32 * len(loads)
    off = (off + 15) & ~15
    for a, b in loads:
        ph.append(struct.pack('>8I', 1, off + len(data), a, a, len(b), len(b), 7, 4))
        data += b + b'\0' * (-len(b) % 16)
    # section headers: one PROGBITS (alloc+write+exec) per load, plus .shstrtab
    names = b'\0.shstrtab\0' + b''.join(b'.s%d\0' % i for i in range(len(loads)))
    strtab_off = off + len(data)
    data += names + b'\0' * (-len(names) % 4)
    shoff = off + len(data)
    sh = [b'\0' * 40, struct.pack('>10I', 1, 3, 0, 0, strtab_off, len(names), 0, 0, 1, 0)]
    noff, doff = 11, off
    for i, (a, b) in enumerate(loads):
        sh.append(struct.pack('>10I', noff, 1, 7, a, doff, len(b), 0, 0, 4, 0))
        noff += len(b'.s%d\0' % i); doff += len(b) + (-len(b) % 16)
    hdr = b'\x7fELF\x01\x02\x01' + b'\0' * 9
    hdr += struct.pack('>HHIIIIIHHHHHH', 2, 88, 1, entry, 52, shoff, 0, 52, 32, len(loads), 40, len(sh), 1)
    out = hdr + b''.join(ph)
    return out + b'\0' * (off - len(out)) + data + b''.join(sh)

# ---------- inputs ----------
def claunch8_adj(path):
    """Build a real adjust block from a claunch8 file's V<addr>/W<data> (16-bit BE) records."""
    import re
    raw = open(path, 'rb').read()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import claunch
    toks = [(l.encode(), b'%04X' % v) for l, v in claunch.records(raw)]   # strict: rejects malformed files
    a = bytearray(0x4000)
    i = 0
    while i < len(toks) - 1:
        if toks[i][0] == b'V' and toks[i+1][0] == b'W':
            off = int(toks[i][1], 16); val = int(toks[i+1][1], 16)
            if off + 2 <= len(a):
                struct.pack_into('>H', a, off, val)
            i += 2
        else:
            i += 1
    return a

def adj_block(gain, patch):
    real = os.environ.get('REAL_ADJ')
    if real:
        a = claunch8_adj(real)                  # real factory values from claunch8
    else:
        rnd = random.Random(1234)               # fallback: fake data for every run
        a = bytearray(rnd.randrange(256) for _ in range(0x4000))
    struct.pack_into('>h', a, GAIN_OFF, gain)
    for off, val in patch.get('adj', []):
        a[off] = val(a[off]) if callable(val) else val
    return a

def settings_block(nr):
    s = bytearray(0x1800)
    s[NR_OFF] = nr
    return s

# "NR off" 14-byte source sets seen in the sweep (modes 3/4, 5, 7/57, 7 with f27=6)
OFF_SETS_14 = [7682, 7866, 7696, 7836]

# Code patches are (address, expected old bytes, new bytes); the old bytes are checked.
PATCHES = {
    'none': {},
    # clear the high nibble of byte 3 of every "NR off" 14-byte set -> FLT sub-filter bits 8/5/4
    'off_subfilters': {'adj': [(o + 3, lambda v: v & 0x0F) for o in OFF_SETS_14]},
    # 0x200D81BC 'ldi r5,#1 -> jl r0' => 'ldi r5,#0 -> jl r0': flips FLT enable bit0 (sel 0 is inverted)
    'flt_bit0_flip': {'code': [(0x200D81BC, '65011ec0', '65001ec0')]},
    'both': {'adj': [(o + 3, lambda v: v & 0x0F) for o in OFF_SETS_14],
             'code': [(0x200D81BC, '65011ec0', '65001ec0')]},
}

# Always applied: the firmware's print routine (used for its error/debug messages, e.g.
# "GET RAW ERROR") is replaced by exit(42), so any message on this path fails the run.
PRINT_TRAP = (0x2003305C, '2e7ff000', '6001612a10f07000')

def apply_code_patches(segs, patch):
    todo = list(patch.get('code', [])) + [PRINT_TRAP]
    out, done = [], 0
    for load, b in segs:
        b = bytearray(b)
        for addr, old, new in todo:
            if load <= addr < load + len(b):
                i = addr - load
                old_b, new_b = bytes.fromhex(old), bytes.fromhex(new)
                if bytes(b[i:i + len(old_b)]) != old_b:
                    raise SystemExit(f'code patch at {addr:#x}: expected {old}, found {b[i:i+len(old_b)].hex()}')
                b[i:i + len(new_b)] = new_b; done += 1
        out.append((load, b))
    if done != len(todo):
        raise SystemExit('a code patch address is outside the firmware image')
    return out

# ---------- one run ----------
def run(job):
    nr, gain, mode, f21, f27, pname = job
    patch = PATCHES[pname]
    segs = apply_code_patches(fw_segments(), patch)
    st_ = bytearray(0x100); st_[21] = f21; st_[27] = f27
    loads = segs + [(ADJ, adj_block(gain, patch)), (SETTINGS, settings_block(nr)),
                    (STRUCT, st_), (STUB, build_stub(mode))]
    with tempfile.NamedTemporaryFile(suffix='.elf', delete=False) as t:
        t.write(elf(STUB, loads)); path = t.name
    try:
        p = subprocess.run([SIM, f'--memory-region={RAM_LO:#x},{RAM_SZ:#x}',
                            f'--memory-region={LOW_LO:#x},{LOW_SZ:#x}'] +
                           [f'--memory-region={pg:#x},{IO_SZ:#x}' for pg in IO_PAGES] + [path],
                           capture_output=True, timeout=60)
        out, err, rc = p.stdout, p.stderr.decode(errors='replace').strip(), p.returncode
    except subprocess.TimeoutExpired:
        return job, 'TIMEOUT', None
    finally:
        os.unlink(path)
    problems = []
    if rc == 42: problems.append('firmware print routine called (error/debug message)')
    elif rc != 0: problems.append(f'exit code {rc}' + (f' (signal {-rc})' if rc < 0 else ''))
    if err: problems.append('stderr: ' + err[:300])
    if not out.endswith(MAGIC): problems.append('no end marker (function did not return)')
    if len(out) != RAM_SZ + IO_SZ * len(IO_PAGES) + len(MAGIC): problems.append(f'dump size {len(out)}')
    if problems:
        return job, '; '.join(problems), None
    return job, 'OK', out[:RAM_SZ + IO_SZ * len(IO_PAGES)]

def rd(ram, a, n=1): return ram[a - RAM_LO:a - RAM_LO + n]

def summarize(ram):
    return {
        'flag': rd(ram, 0x200EA4FC)[0],
        'flt_en': struct.unpack('>I', rd(ram, 0x200EA510, 4))[0],
        'blk14': rd(ram, 0x2043A940, 14).hex(),
        'blk7': rd(ram, 0x2043A94E, 7).hex(),
        'blk8': rd(ram, 0x2043A938, 8).hex(),
        'ret': struct.unpack('>i', rd(ram, RESULT, 4))[0],
    }

def source_of(blk_hex, adj):
    b = bytes.fromhex(blk_hex)
    i = adj.find(b)
    return f'adj+{i}' if i >= 0 else '?'

def main():
    pname = 'none'
    if '--patch' in sys.argv: pname = sys.argv[sys.argv.index('--patch') + 1]
    quick = '--quick' in sys.argv
    if not os.path.exists(SIM): raise SystemExit(f'simulator not found: {SIM}')
    gains = [0, 32, 33, 48, 49, 63, 64, 100] if not quick else [0, 64]
    modes = list(range(0, 10)) + [57] if not quick else [3, 7]
    jobs = [(nr, g, m, 0, 0, pname) for nr in range(5) for g in gains for m in modes]
    jobs += [(nr, 64, m, f21, f27, pname) for nr in (0, 1) for m in (3, 5, 7)
             for f21 in (0, 2) for f27 in (0, 6, 13)]
    adj0 = bytes(adj_block(0, PATCHES[pname]))
    fails, rows = [], []
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        for job, status, ram in ex.map(run, jobs):
            if status != 'OK':
                fails.append((job, status)); continue
            s = summarize(ram)
            rows.append((job, s))
    print(f'patch={pname}  runs={len(jobs)}  ok={len(rows)}  failed={len(fails)}')
    for job, status in fails[:20]:
        print('FAIL nr=%d gain=%d mode=%d f21=%d f27=%d: %s' % (job[:5] + (status,)))
    by = {job[:5]: s for job, s in rows}
    # 1. NR flag vs menu value and gain: first gain at which the flag turns on, per mode
    print('\nNR flag: lowest gain code with flag=1 (None = never), f21=f27=0')
    print(' mode | ' + '  '.join(f'nr={n}' for n in range(5)))
    for m in modes:
        cells = []
        for n in range(5):
            on = [g for g in gains if by.get((n, g, m, 0, 0), {}).get('flag') == 1]
            cells.append(f'{(min(on) if on else None)!s:>4}')
        print(f' {m:4} | ' + '  '.join(cells))
    # 2. what each mode programs, NR off vs on
    print('\n mode f21 f27 | NR  FLT-enable  14B-src     7B-src      8B          ret')
    for (n, g, m, f21, f27), s in sorted(by.items()):
        if n > 1 or g != 64: continue
        print(f' {m:4} {f21:3} {f27:3} | {"on " if s["flag"] else "off"} {s["flt_en"]:#010x}  '
              f'{source_of(s["blk14"], adj0):10}  {source_of(s["blk7"], adj0):10}  {s["blk8"]}  {s["ret"]}')
    # 3. consistency: menu 2/3/4 below threshold must equal menu 0; above must equal menu 1
    bad = 0
    for (n, g, m, f21, f27), s in by.items():
        ref = by.get((1 if s['flag'] else 0, g, m, f21, f27))
        if ref and {k: v for k, v in s.items()} != ref: bad += 1
    print(f'\nconsistency: runs whose output differs from menu Off/On with the same flag: {bad}')
    return 1 if fails else 0

if __name__ == '__main__':
    sys.exit(main())
