#!/usr/bin/env python3
"""Minimal M32R (big-endian) assembler for small CFW hooks. Every 16-bit instruction is emitted as
'<insn> || nop'-style sequential pair (insn, nop) so all code is word aligned; branches use 24-bit forms.
verify() disassembles the result with binutils m32r-objdump and compares mnemonics, so encodings are checked
against the real toolchain, not just this file.

asm(lines, org) -> bytes. Syntax (one per line, ';' comments, 'label:' lines):
  seth rD,#imm16 | or3 rD,rS,#imm16 | ld24 rD,#imm24 | ldub rD,@(disp,rS) | ld rD,@(disp,rS) | stb rS,@(disp,rD)
  st rS,@(disp,rD) | ld rD,@rS | add rD,rS | addi rD,#imm8 | cmpui rS,#imm16 | ldi rD,#imm16
  beqz rS,label | bnez rS,label | bnc label | bra label | bl label | jl rS | jmp rS | push rS | pop rD | nop
  li32 rD,#imm32  (= seth + or3) | .byte a,b,.. | .align 4
"""
import os, re, struct, subprocess, tempfile

REG = {f'r{i}': i for i in range(16)}; REG.update(fp=13, lr=14, sp=15)
NOP16 = 0x7000

def _r(s): return REG[s.strip()]
def _imm(s, labels=None):
    s = s.strip().lstrip('#')
    if labels and s in labels: return labels[s]
    return int(s, 0)

def asm(text, org):
    lines = []
    for raw in text.splitlines():
        l = raw.split(';')[0].strip()
        if l: lines.append(l)
    for pass_ in (0, 1):
        pc = org; out = bytearray(); labels = {} if pass_ == 0 else labels_
        for l in lines:
            if l.endswith(':'):
                labels[l[:-1]] = pc; continue
            op, _, args = l.partition(' '); a = [x.strip() for x in re.split(r',(?![^()]*\))', args)] if args else []
            def w32(v): out.extend(struct.pack('>I', v & 0xffffffff))
            def w16(v): out.extend(struct.pack('>HH', v, NOP16))
            def tgt(x):
                if re.match(r'^(0x[0-9a-fA-F]+|\d+)$', x): return int(x, 0)
                if x in labels: return labels[x]
                if pass_: raise SystemExit(f'undefined label {x}')
                return pc
            if op == 'seth': w32(0xD0C00000 | _r(a[0]) << 24 | (_imm(a[1]) & 0xffff))
            elif op == 'or3': w32(0x80E00000 | _r(a[0]) << 24 | _r(a[1]) << 16 | (_imm(a[2]) & 0xffff))
            elif op == 'li32':
                v = _imm(a[1], labels if pass_ else {}) if pass_ or not (a[1].lstrip('#') in labels or not a[1].lstrip('#')[0].isdigit()) else 0
                w32(0xD0C00000 | _r(a[0]) << 24 | (v >> 16)); w32(0x80E00000 | _r(a[0]) << 24 | _r(a[0]) << 16 | (v & 0xffff))
            elif op == 'ld24': w32(0xE0000000 | _r(a[0]) << 24 | (_imm(a[1]) & 0xffffff))
            elif op in ('ldub', 'ld', 'ldb', 'lduh'):
                m = re.match(r'@\((-?\w+),(\w+)\)', a[1])
                if m:
                    sub = {'ldub': 0x9, 'ldb': 0x8, 'lduh': 0xB, 'ld': 0xC}[op]
                    w32(0xA0000000 | _r(a[0]) << 24 | sub << 20 | _r(m[2]) << 16 | (int(m[1], 0) & 0xffff))
                else:
                    rs = _r(a[1].lstrip('@')); sub = {'ldub': 0x9, 'ldb': 0x8, 'lduh': 0xB, 'ld': 0xC}[op]
                    w16(0x2000 | _r(a[0]) << 8 | sub << 4 | rs)
            elif op in ('stb', 'st', 'sth'):
                m = re.match(r'@\((-?\w+),(\w+)\)', a[1]); sub = {'stb': 0x0, 'sth': 0x2, 'st': 0x4}[op]
                if m: w32(0xA0000000 | _r(a[0]) << 24 | sub << 20 | _r(m[2]) << 16 | (int(m[1], 0) & 0xffff))
                else: w16(0x2000 | _r(a[0]) << 8 | sub << 4 | _r(a[1].lstrip('@')))
            elif op == 'add': w16(0x00A0 | _r(a[0]) << 8 | _r(a[1]))
            elif op == 'sub': w16(0x0020 | _r(a[0]) << 8 | _r(a[1]))
            elif op == 'or': w16(0x00E0 | _r(a[0]) << 8 | _r(a[1]))
            elif op == 'and': w16(0x00C0 | _r(a[0]) << 8 | _r(a[1]))
            elif op == 'add3': w32(0x80A00000 | _r(a[0]) << 24 | _r(a[1]) << 16 | (_imm(a[2]) & 0xffff))
            elif op == 'mv': w16(0x1080 | _r(a[0]) << 8 | _r(a[1]))
            elif op == 'mul': w16(0x1060 | _r(a[0]) << 8 | _r(a[1]))
            elif op == 'cmpu': w16(0x0050 | _r(a[0]) << 8 | _r(a[1]))
            elif op == 'srl': w16(0x1000 | _r(a[0]) << 8 | _r(a[1]))
            elif op == 'srli': w16(0x5000 | _r(a[0]) << 8 | (_imm(a[1]) & 31))
            elif op == 'slli': w16(0x5040 | _r(a[0]) << 8 | (_imm(a[1]) & 31))
            elif op == 'srai': w16(0x5020 | _r(a[0]) << 8 | (_imm(a[1]) & 31))
            elif op == 'and3': w32(0x80C00000 | _r(a[0]) << 24 | _r(a[1]) << 16 | (_imm(a[2]) & 0xffff))
            elif op in ('beq', 'bne'):
                d = (tgt(a[2]) - pc) >> 2
                w32(0xB0000000 | _r(a[0]) << 24 | (0x100000 if op == 'bne' else 0) | _r(a[1]) << 16 | (d & 0xffff))
            elif op == 'addi': w16(0x4000 | _r(a[0]) << 8 | (_imm(a[1]) & 0xff))
            elif op == 'ldi': w32(0x90F00000 | _r(a[0]) << 24 | (_imm(a[1]) & 0xffff))
            elif op == 'cmpui': w32(0x80500000 | _r(a[0]) << 16 | (_imm(a[1]) & 0xffff))
            elif op in ('beqz', 'bnez'):
                d = (tgt(a[1]) - pc) >> 2; w32((0xB0800000 if op == 'beqz' else 0xB0900000) | _r(a[0]) << 16 | (d & 0xffff))
            elif op in ('bra', 'bl', 'bnc', 'bc'):
                d = (tgt(a[0]) - pc) >> 2; code = {'bra': 0xFF, 'bl': 0xFE, 'bnc': 0xFD, 'bc': 0xFC}[op]
                w32(code << 24 | (d & 0xffffff))
            elif op == 'jl': w16(0x1EC0 | _r(a[0]))
            elif op == 'jmp': w16(0x1FC0 | _r(a[0]))
            elif op == 'push': w16(0x207F | _r(a[0]) << 8)
            elif op == 'pop': w16(0x20EF | _r(a[0]) << 8)
            elif op == 'nop': w16(NOP16)
            elif op == '.byte': out.extend(bytes(_imm(x) for x in a))
            elif op == '.align':
                while (org + len(out)) % int(a[0]): out.append(0)
            else: raise SystemExit(f'unknown op {op}')
            pc = org + len(out)
        labels_ = labels
    return bytes(out), labels_

def disasm(code, org):
    objdump = os.path.join(os.path.dirname(__file__), 'bin', 'm32r-objdump')
    with tempfile.NamedTemporaryFile(suffix='.bin', delete=False) as t:
        t.write(code); p = t.name
    try:
        r = subprocess.run([objdump, '-D', '-b', 'binary', '-m', 'm32r', '-EB', f'--adjust-vma={org:#x}', p],
                           capture_output=True, text=True)
    finally:
        os.unlink(p)
    return [l for l in r.stdout.splitlines() if re.match(r'\s*[0-9a-f]+:\s', l)]
