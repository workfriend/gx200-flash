#!/usr/bin/env python3
"""GX200 OSD glyph-code text <-> ASCII (Latin page 0x02, space 0x0102). Map read off the firmware font rendered
by the camera's own DrawText (tools/osd_render.py, mode 8). Menu label tables = 10 pointers (lang 0 JP, 1 EN,
2 DE, 3 FR, 4 IT, 5 ES, 6-8 CJK, 9 RU)."""
import struct
P2 = ("-X1.24680" "3Magnif" "yArdVeößImplNoSO" "5E+7-BWcktRhíDux" "v!êPszGbjTHZéFCL"
      "üì[]:á/KäQqà'w∞&" "É(),ùUèÍñ?Ü¿ó>°" "\x00\x00ôYJûú9×\"î;òÁªÈç" "Ñ±ÄÖº~'")
# row 6 begins with two non-Latin glyphs (0x5f,0x60) -> placeholders
P2 = P2.replace("\x00\x00", "")
MAP = {}
_seq = "-X1.246803Magnif" "yArdVeößImplNoSO" "5E+7-BWcktRhíDux" "v!êPszGbjTHZéFCL" "üì[]:á/KäQqà'w∞&" "É(),ùUèÍñ?Ü¿ó>°"
for i, ch in enumerate(_seq): MAP[0x0200 + i] = ch
MAP[0x025f] = '≡'
for i, ch in enumerate("語ôYJûú9×\"î;òÁªÈç"): MAP[0x0260 + i] = ch
for i, ch in enumerate("Ñ±ÄÖº~'"): MAP[0x0270 + i] = ch
MAP[0x0102] = ' '
del MAP[0x0200]
REV = {v: k for k, v in MAP.items() if v not in ('語', '≡')}

def decode(b):
    out = []
    for i in range(0, len(b) - 1, 2):
        c = b[i] << 8 | b[i + 1]
        out.append(MAP.get(c, '{%04x}' % c))
    return ''.join(out)

def encode(s):
    return b''.join(struct.pack('>H', REV[ch]) for ch in s)

if __name__ == '__main__':
    import sys
    print(encode(sys.argv[1]).hex(' '))
