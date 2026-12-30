#!/usr/bin/env python3
"""GX200 claunch8 (adjusted-value file) tool: verify / recompute checksum / edit V-records.

Format (big-endian M32R; bytes in the data region are 7-bit ASCII with high bit set):
  header 0..0x200:
    0x000  16-byte name (|0x80 ascii), e.g. "R_GC2_REFLECTOR"
    0x164  BE32 data length  (= filesize - 0x200)
    0x168  BE32 total length (= filesize)
    0x16c  BE32 checksum     = sum( raw[0x200+i] * ((i%6)+2) )  over the data region
    0x170  BE32 flag (=1, enables checksum check)  [0x174 another =1]
  data 0x200..end: CRLF-separated records "<Letter><4 hex>" in PLAIN 7-bit ASCII (only the header name has the
  high bit set), plus optional comment lines starting '#' or ';' (skipped by the firmware). The firmware's hex parser 0x20046580 rejects high-bit digits (emulated 2026-12-25).
    X.... start marker, U.... bank/device select,
    V<addr> then W<data> = write 16-bit <data> to adjust-block offset <addr>.

Usage:
  claunch.py verify  <file>
  claunch.py fix     <in> <out>              # recompute+write checksum
  claunch.py setw    <in> <out> <Vaddr_hex> <Wval_hex>   # set a V-record's W value, re-checksum
  claunch.py getw    <file> <Vaddr_hex>
"""
import sys, struct, re

DATA = 0x200
def load(p): return bytearray(open(p,'rb').read())
def checksum(raw):
    s=0
    for i in range(len(raw)-DATA):
        s += raw[DATA+i]*((i%6)+2)
    return s & 0xffffffff
def stored_sum(raw): return struct.unpack_from('>I',raw,0x16c)[0]
def set_sum(raw):
    struct.pack_into('>I',raw,0x16c, checksum(raw))
    # keep length fields consistent
    struct.pack_into('>I',raw,0x164, len(raw)-DATA)
    struct.pack_into('>I',raw,0x168, len(raw))
    return raw

def enc(s):
    """Record text -> body bytes (plain ASCII)."""
    b = s.encode('ascii'); assert all(c < 0x80 for c in b); return b

REC = re.compile(rb'^[A-Z][0-9A-Fa-f]{4}$')
LINE_MAX = 127      # the firmware line reader (GX200 0x20056e08) is called with a 128-byte buffer
def records(raw, comments=None):
    """Strictly parse the body: CRLF-terminated lines; each is a '<Letter><4 hex>' record or a comment line.
    Comment lines start with '#' or ';' and are skipped whole, exactly as the record handler does (GX200 0x20056e70); only they may hold high-bit bytes. Raises
    ValueError on anything else. Pass a list as `comments` to collect (line number, bytes) of each comment."""
    body = bytes(raw[DATA:])
    if not body.endswith(b'\r\n'): raise ValueError('body does not end with CRLF')
    out = []
    for n, line in enumerate(body[:-2].split(b'\r\n')):
        if len(line) > LINE_MAX: raise ValueError(f'line {n} longer than the firmware line buffer ({len(line)} bytes)')
        if line[:1] in (b'#', b';'):
            if b'\r' in line or b'\n' in line: raise ValueError(f'line {n}: stray CR/LF in comment')
            if comments is not None: comments.append((n, line))
            continue
        if any(c >= 0x80 for c in line): raise ValueError(f'record {n}: high-bit byte outside a comment: {line[:16]!r}')
        if not REC.match(line): raise ValueError(f'record {n} malformed: {line[:16]!r}')
        out.append((chr(line[0]), int(line[1:], 16)))
    return out

def dec_region(raw):
    records(raw); return bytes(raw[DATA:])

def _w_hexpos(raw, vaddr):
    """File offset of the 4 hex digits of the W record that follows the record V<vaddr>.
    Line-based (same view as the firmware): comment lines are skipped, V<vaddr> must occur exactly once as a
    record, and the next record must be a W. Returns None when V<vaddr> is not a record."""
    records(raw)                                      # strict validation first
    pos, recs = DATA, []
    body = bytes(raw[DATA:])
    for line in body[:-2].split(b'\r\n'):
        if line[:1] not in (b'#', b';'): recs.append((pos, line))
        pos += len(line) + 2
    hits = [k for k, (_, l) in enumerate(recs) if l[:1] == b'V' and int(l[1:], 16) == vaddr]
    if not hits: return None
    if len(hits) > 1: raise ValueError(f'V{vaddr:04X} occurs {len(hits)} times')
    k = hits[0]
    if k + 1 >= len(recs) or recs[k + 1][1][:1] != b'W': raise ValueError(f'V{vaddr:04X} is not followed by a W record')
    return recs[k + 1][0] + 1

def getw(raw, vaddr):
    p = _w_hexpos(raw, vaddr)
    if p is None: return None
    return int(bytes(raw[p:p+4]), 16)

def setw(raw, vaddr, wval):
    p = _w_hexpos(raw, vaddr)
    if p is None: raise SystemExit('V%04X (with following W) not found'%vaddr)
    old = bytes(raw[p:p+4])                             # keep the token's hex case (stock mixes both)
    fmt = '%04X' if any(0x41 <= c <= 0x46 for c in old) else '%04x'
    raw[p:p+4] = enc(fmt % (wval & 0xffff))
    return raw

if __name__=='__main__':
    cmd=sys.argv[1]
    if cmd=='verify':
        raw=load(sys.argv[2]); c=checksum(raw); s=stored_sum(raw)
        print('len=%d data=0x%x stored_cksum=0x%06x computed=0x%06x  %s'%(
            len(raw), struct.unpack_from('>I',raw,0x164)[0], s, c, 'OK' if s==c else 'MISMATCH'))
    elif cmd=='fix':
        inp,out=sys.argv[2],sys.argv[3]; raw=load(inp); set_sum(raw)
        open(out,'wb').write(raw); print('wrote %s cksum=0x%06x'%(out,checksum(raw)))
    elif cmd=='getw':
        raw=load(sys.argv[2]); v=getw(raw,int(sys.argv[3],16))
        print('W = 0x%04x'%v if v is not None else 'not found')
    elif cmd=='setw':
        inp,out,va,wv=sys.argv[2],sys.argv[3],int(sys.argv[4],16),int(sys.argv[5],16)
        raw=load(inp); old=getw(raw,va); setw(raw,va,wv); set_sum(raw)
        open(out,'wb').write(raw)
        print('V%04X: W%04X -> W%04X ; new cksum=0x%06x -> %s'%(va, old or 0, wv, checksum(raw), out))
