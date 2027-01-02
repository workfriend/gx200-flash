# Ricoh GX200 (firmware 1.25): findings

Static analysis and emulation; camera results are marked. Addresses are load addresses in `work/dis/gx200.*`
(base 0x2002D800); `tools/setup.sh` rebuilds `work/`.

## Sections
The camera loads file sections on request (component loader 0x2003ae54, table 0x2008169c) and never asks for sections
1, 4, 11 and 12, the empty 16-byte module stubs. Code placed there would never reach RAM. The builder instead grows
sections 3, 5, 9 and 10 over the zero padding behind them; file and RAM stay contiguous, the file length is unchanged.
`tools/cfw_tests/gx200_test_loaded_sections.py` runs the camera's own loader on the built file.

## Update files
`claunch3` (header type 2, MAIN) can only write flash blocks 18-47. `claunch8` (type 5) is a record script; only its
`UEE00` record writes the adjust block (17). Checksum at header 0x16c = sum of byte * ((offset % 6) + 2) over the body.
See [RECOVERY.md](RECOVERY.md).

## Film looks
Image Settings entries 9..18 are style codes 8..17 in settings+40. A look is the Normal style with its tone curve and
colour matrix replaced, in hooks on the develop setup 0x200D261C (curve 0x200d27e4, matrix 0x200d2844). The same setup
also decodes pictures (playback, power-off picture: mode 1), where the data is already YCbCr, so each hook has a mode
mask. An earlier build without the mask converted the power-off picture twice.

## Min. Shutter
SETUP row 31 (USB Connection moves to 32), value in settings+0x800. The hook overrides the slowest-shutter pair
adj+0x80 / 0x81 (Tv in 1/16 EV) after the stock copy routine 0x201941bc. **Camera:** works (tested on one GX200).

1/250 (fixed in 1.2): the exposure program also caps Tv per aperture (table 0x201ce7da, 112 = 1/128 s at the three
widest). 1.1 raised the gain for 1/250, then the last step 0x2019248c clamped Tv back to 112: up to 9/16 EV too bright
(emulated). The three reads of the table (0x20193e38, 0x20192bdc, 0x20192f0c) now give max(cap, setting);
`cfw_tests/gx200_test_shutter_cap.py` checks exposure equals stock over a brightness sweep. Camera: one 1/250 shot.

## Snap distances
The stock Focus code stays Snap (2) in settings+83; the distance is settings+0x803 (1..5, anything else = 2.5 m, the
camera's own adj+0x892). Five readers of adj+0x892 are hooked: 0x20094b00, 0x20094b14, 0x20096860, 0x200d2154,
0x20126e38. The lens word is 1024 / metres: 1024, 683, 512, 410, 205, and 0 for infinity.
**Camera:** all six values appear in the makernote (RicohSubdir tag 0x0008, upper 16 bits), and sharpness moves with
them; at wide angle the difference is subtle.

**Action rows are chosen by number:** Right on shooting-menu row 12 (byte 0x204c474f) runs Restore Defaults whatever the
row says (predicate 0x201fd5b0). A row added to a shooting menu must avoid it. This build adds none.

Live scroll (fixed in 1.1): the update routine at 0x201f0088 keeps the old focus code in r9 and skips telling the camera
task when the new one equals it (compare at 0x201f1034). 1.0 set r10 (a display flag) on a distance change; 1.1 sets r9,
only when r9 == 2 (SNAP). `gx200_test_snap.py` `t_live_full` runs the whole routine: 48 failures on 1.0, none on 1.1.
Camera: the picture changes while scrolling.

## Noise reduction
`tools/gx200_nr.py` edits adjust values through `claunch8`; no code.
- With menu NR = Off, stock still filters. Turning the listed filter strengths and the MCM stage off brought back most
  of the grain but left a horizontal colour blur of about 11 px at ISO 200-400.
- **FLT register 3298 is the threshold of that chroma filter.** At 0 the blur is gone at every ISO (camera test,
  ISO 100-1600). It works although the FLT enable bits for the other sub-filters are off.
- What is left, about 3 px, behaves like a 3 x 3 average of chroma samples. INP register F034A004 narrows it slightly at
  ISO 800 and 1600. The rest is probably fixed hardware plus 4:2:2 (inferred).

## Open
- A vertical line on the sensor under test: the camera's defect list can't fix a whole column.
- Whether the Backup Prog can run a card update is untested.
