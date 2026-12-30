#!/usr/bin/env python3
"""Build a GX200 claunch8-format script that copies the camera's adjust data to the SD card (run from m32r-cam/work).

  python3 -I ../tools/gx200_adjbackup.py fw/gx200_8.bin ../gx200/recovery/adj_backup/claunch8

The stock claunch8 is a record script (header type byte 0x05 -> update path 0x200575f4 -> record loop 0x20056e70):
  X12C0         'X' handler 0x2004665c: selects the adjust RAM block (0x20022000) as the target of V/W records
  UEEF1         'U' sel 0xEE.. -> command executor 0x20045430, cmd 0xF1: read the adjust block from flash into RAM
  V..../W....   write 16-bit values into adjust RAM
  UEE00         cmd 0x00 -> 0x2004be68 -> 0x2004bb30 -> 0x2005626c -> ADJM op +28 (0x20055aa0 erase+program):
                the ONLY record that writes the adjust flash block (block 17)
This script keeps the stock header and replaces the body with
  X12C0, X12C0  (same prologue as stock; only sets the V/W target pointer)
  UEE52         cmd 'R' 0x2004c4e8: reads adjust flash block 17 via ADJM op +44 (read) into a buffer, writes it to
                /ATA1/ADJROM.DAT (16 KB)   -- the persistent factory adjust data
  UEE50         cmd 'P' 0x2004c358: writes the 16 KB adjust RAM block to /ATA1/ADJRAM.DAT
No V/W records, no UEE00: nothing in this script erases or programs flash. The type-05 path itself has no commit.
Never use commands 'Q' (0x51) / 'S' (0x53): they LOAD those files back into the camera.
"""
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import claunch as K

RECORDS = ['X12C0', 'X12C0', 'UEE52', 'UEE50']
FORBIDDEN = {('U', 0xEE00), ('U', 0xEE51), ('U', 0xEE53)}           # commit / load-from-card commands

def build(stock_path):
    stock = K.load(stock_path)
    assert K.checksum(stock) == K.stored_sum(stock), 'stock claunch8 checksum'
    assert stock[0x10] == 0x05, 'stock claunch8 is not a type-05 record script'
    raw = bytearray(stock[:K.DATA]) + bytearray(''.join(r + '\r\n' for r in RECORDS).encode('ascii'))
    K.set_sum(raw)                                                    # lengths 0x164/0x168 + checksum 0x16c
    recs = K.records(raw)                                             # strict parse of what we wrote
    assert [f'{l}{v:04X}' for l, v in recs] == RECORDS
    assert not (set(recs) & FORBIDDEN) and not any(l in 'VW' for l, v in recs)
    assert raw[:0x164] == stock[:0x164] and raw[0x170:K.DATA] == stock[0x170:K.DATA], 'header must equal stock'
    return bytes(raw)

if __name__ == '__main__':
    out = build(sys.argv[1])
    os.makedirs(os.path.dirname(os.path.abspath(sys.argv[2])), exist_ok=True)
    open(sys.argv[2], 'wb').write(out)
    print(f'{sys.argv[2]}: {len(out)} bytes, records {RECORDS}, checksum {K.stored_sum(out):#x}')
