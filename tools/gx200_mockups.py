#!/usr/bin/env python3
"""Render the GX200 CFW menu screens from the final patch set with the firmware's own menu painter (emulated).
Run from m32r-cam/work:  python3 -I ../tools/gx200_mockups.py [outdir]  -> ../gx200/mockups/screens/*.png
SETUP rows (1-based cursor): 31 Min. Shutter (cur 0x202e8101), 32 USB (cur 0x202e8111).
Image Settings: shooting list 0, row 0x202e0dd0 (cur +9); entries 1..8 stock, 9..16 film looks."""
import os, sys, concurrent.futures as cf, multiprocessing
sys.path.insert(0, os.path.dirname(__file__))
import osd_render as O, gx200_cfw as F, emu_call as C

D = (sys.argv[1] if len(sys.argv) > 1 else '../gx200/mockups/screens').rstrip('/') + '/'
P, SEG = F.patches(); st = O.MENU_STATE
MS, USB = 0x202e8101, 0x202e8111
IMG = 0x202e0dd0 + 9; IMG_ROW = 5

def shot(name, kind, cursor, cur=None, popup=None, usb=False, stock=False):
    pk = {} if stock else dict(SEG)
    pk.update({a: bytes([v]) for a, v in (cur or {}).items()})
    if usb: pk[0x20022000 + 208] = b'\x00\x01'; pk[0x202e1636] = bytes([32])
    if popup is not None: pk[st + 90] = bytes([popup])
    fb, _ = O.menu(kind, 0, cursor, redraw=3 if popup is not None else 0, code=None if stock else P, pokes=pk)
    O.to_png(D + name + '.png', fb); return name

J = [('stock_setup_p6', 2, 31, None, None, False, True), ('cfw_setup_p6_minshut', 2, 31, {MS: 1}),
     ('cfw_usb_row', 2, 32, {MS: 1, USB: 1}, None, True)]
J += [(f'cfw_minshut_popup_{c}', 2, 31, {MS: c}, c) for c in range(1, 6)]
J += [('stock_image_settings_popup', 1, IMG_ROW, {IMG: 3}, 3, False, True), ('cfw_image_settings_row', 1, IMG_ROW, {IMG: 9})]
J += [(f'cfw_image_settings_popup_{c:02d}', 1, IMG_ROW, {IMG: c}, c) for c in range(1, 19)]

def quick(name, cur):
    """Fn/ADJ quick popup (widget 33, state 0x202e1754, kind 5 = Image Settings) over live view"""
    q = 0x202e1754; pk = dict(SEG); pk.update({O.LAYER(1): bytes(0x12c00 * 3), q: bytes([5]), q + 8: bytes([cur, cur, 1])})
    ram, _ = C.call(0, seq=[(O.FONT_INIT, {}), (O.SET_LANG, {4: 1}), (0x20284150, {4: 2, 5: 33, 6: q, 7: 0})], pokes=pk, code=P,
                    allow_print=True, os_stub=True)
    o = O.LAYER(2) - C.E.RAM_LO; O.to_png(D + name + '.png', ram[o:o + 0x12c00]); return name

J += [('quick', f'cfw_quick_popup_{c:02d}', c) for c in (3, 8, 9, 16)]
def go(j): return quick(*j[1:]) if j[0] == 'quick' else shot(*j)
if __name__ == '__main__':
    os.makedirs(D, exist_ok=True)
    with cf.ProcessPoolExecutor(6, mp_context=multiprocessing.get_context('fork')) as ex:
        for n in ex.map(go, J): print(n)
