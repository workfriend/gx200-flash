#!/usr/bin/env python3
"""Animated walk-through of the CFW menus, English and Japanese side by side (run from work/):
    python3 ../tools/gx200_menu_gif.py

Every panel is painted by the camera's own menu code in the simulator, from the built patch set. The key presses are
scripted here: each frame sets the row cursor, row values and drop-down cursor, then calls the firmware's painter.
Output: gx200/mockups/menu_walkthrough.gif (needs ffmpeg)."""
import os, subprocess, concurrent.futures as cf, multiprocessing
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import osd_render as O, gx200_cfw as F

OUT = '../gx200/mockups/menu_walkthrough.gif'
P, SEG = F.patches()
st = O.MENU_STATE
W, H, CAP = 320, 240, 16
IMG, FOC, MS = 0x202e0dd0 + 9, 0x202e0da0 + 9, 0x202e8101      # the three rows' current-value bytes
SHOOT, SETUP = 1, 2
IMG_ROW, FOC_ROW, MS_ROW = 5, 2, 31
SECONDS = 1.5

def script():
    """[(menu kind, row cursor, {addr: value}, drop-down cursor or None, key name)]"""
    cur = {IMG: 3, FOC: 1, MS: 1}; out = []
    def add(kind, row, popup, key): out.append((kind, row, dict(cur), popup, key))
    def pick(kind, row, addr, path):
        add(kind, row, cur[addr], 'RIGHT')
        for key, pos in path: add(kind, row, pos, key)
        cur[addr] = path[-1][1]; add(kind, row, None, 'OK')
    add(SHOOT, IMG_ROW, None, 'START')
    pick(SHOOT, IMG_ROW, IMG, [('DOWN', p) for p in range(4, 10)])             # Normal -> Velvia 50
    for r in (4, 3, FOC_ROW): add(SHOOT, r, None, 'UP')
    pick(SHOOT, FOC_ROW, FOC, [('DOWN', p) for p in range(2, 5)])              # Multi AF -> 1m
    add(SETUP, MS_ROW, None, 'SETUP')
    pick(SETUP, MS_ROW, MS, [('DOWN', 2), ('DOWN', 3)])                        # Auto -> 1/60
    return out

def panel(job):
    (kind, row, cur, popup, key), lang, label = job
    pk = dict(SEG); pk.update({a: bytes([v]) for a, v in cur.items()})
    if popup is not None: pk[st + 90] = bytes([popup])
    fb, _ = O.menu(kind, 0, row, redraw=3 if popup is not None else 0, lang=lang, code=P, pokes=pk)
    cap, _ = O.render([(8, 0, F.T.encode(f'{label}   {key}'), 1, (1, 16, 16, 16))], code=P)
    pal = O.palette(); out = bytearray()
    for y, v in enumerate(bytes(fb) + bytes(cap[:W * CAP])):
        c = pal[v]; under = (40, 52, 40) if y < W * H else (24, 24, 24)
        out += bytes(under) if c >> 24 == 0 else bytes(((c >> 16) & 255, (c >> 8) & 255, c & 255))
    return bytes(out)

def main():
    steps = script()
    jobs = [(s, lang, label) for s in steps for lang, label in ((1, 'English'), (0, 'Japanese'))]
    with cf.ProcessPoolExecutor(8, mp_context=multiprocessing.get_context('fork')) as ex:
        panels = list(ex.map(panel, jobs))
    frames = []; gap = bytes(8 * 3); n = W * 3
    for i, s in enumerate(steps):
        a, b = panels[2 * i], panels[2 * i + 1]
        frame = b''.join(a[y * n:(y + 1) * n] + gap + b[y * n:(y + 1) * n] for y in range(H + CAP))
        frames += [frame] * (2 if s[4] in ('START', 'OK') else 1)
    w = 2 * W + 8
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{H + CAP}',
                    '-framerate', f'{1 / SECONDS:.4f}', '-i', '-', '-vf',
                    f'scale={2 * w}:{2 * (H + CAP)}:flags=neighbor,split[a][b];[a]palettegen=max_colors=64:reserve_transparent=0[p];'
                    '[b][p]paletteuse=dither=none', '-loop', '0', OUT], input=b''.join(frames), check=True)
    print('wrote', OUT, len(steps), 'steps,', len(frames) * SECONDS, 's,', os.path.getsize(OUT), 'bytes')

if __name__ == '__main__':
    main()
