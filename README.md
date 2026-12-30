# gx200-flash

Custom firmware for the **Ricoh GX200** (firmware 1.25). It adds:

- **Ten film looks in Image Settings:** Velvia 50, Provia 100F, Ektar 100, Portra 400, Gold 200, Tri-X 400, HP5 Plus,
  Hi-Contrast, Positive, Negative. Pick them from the shooting menu, the ADJ lever or the Fn button, like Ricoh's own.
- **Five snap distances in Focus:** 1 m, 1.5 m, 2 m, 2.5 m, 5 m, in place of Snap. Multi AF, Spot AF, MF and infinity stay.
- **Min. Shutter** in Setup: slowest shutter before Auto ISO rises (Auto, 1/30, 1/60, 1/125, 1/250).
- **Optional noise-reduction mod:** with Noise Reduction set to Off, the JPEG keeps its colour grain.

New labels are in English in every menu language.

**What has run on a camera (one GX200):** this exact build. The snap distances were shot and recorded in the files, the
chosen distance survived a power cycle, and the menus worked. The film looks were shot on the previous build, whose look
code is the same. Min. Shutter's row works, but its effect on exposure has **not been measured** on a camera.
**Flashing is at your own risk.** Read [Back to stock](#back-to-stock) before you start.

![](gx200/mockups/menu_walkthrough.gif)

*English and Japanese menus side by side: pick a film look, a snap distance, then a minimum shutter speed. Painted by the
camera's own code in an emulator.*

## The looks

![](gx200/mockups/looks_test_pattern.png)

*A simulation on a generated test chart, not camera output. Left to right: stock, Velvia 50, Provia 100F, Ektar 100 /
Portra 400, Gold 200, Tri-X 400, HP5 Plus / Hi-Contrast, Positive, Negative.* The looks approximate each film's published
character; they are not measured film profiles. They are off in scene modes, as Image Settings is on stock firmware.

## 1. Get Ricoh's firmware

Ricoh's files are not included here. Download them from Ricoh:

- [GX200 firmware page](https://www.ricoh-imaging.co.jp/english/r_dc/download/firmware/gx200/)
- [gx200-125.zip](https://www.ricoh-imaging.co.jp/english/r_dc/download/firmware/exe/gx200-125.zip)

## 2. Patch it

Python 3.8 or later, nothing else to install. Either download `gx200_patch.py` from the
[latest release](https://github.com/workfriend/gx200-flash/releases/latest) and put it next to the zip:

```bash
python3 gx200_patch.py gx200-125.zip
```

or clone this repo and run:

```bash
python3 patch.py gx200-125.zip
```

The script checks its input and every file it writes against these SHA-256 values:

| File in `out/` | What it is | SHA-256 |
|---|---|---|
| `stock/claunch3` | Ricoh's firmware | `5e50798a3afd5e27ce3a311b36ddb4cd106ad7f2cc59bcbc2ff27acbbc3d5767` |
| `stock/claunch8` | Ricoh's adjust script | `683c6a6fd40c40709978b895d3fafe11bb2f6ea30bc5e55569dd5eb4a8161ed6` |
| `cfw/claunch3` | custom firmware | `dbb77c3d9f1af2625989f49f7eb94fb83effa594ed66d4450c08f7f45e06c53d` |
| `nr/claunch8` | noise-reduction mod | `31b5d5cfaadbe47fcbbf96dee0db21bbff60632de43650540122bf57110cc30a` |
| `backup/claunch8` | adjust-data backup | `f9517948adee6fff8e974af3de889b3265866f6555fe126c8b850205e3b077cd` |

## 3. Back up the adjust data

The adjust data is this camera's own factory calibration and can't be downloaded again. Copy only
`out/backup/claunch8` to a card formatted in the camera, run the update as in step 4, then copy `ADJROM.DAT` and
`ADJRAM.DAT` (16384 bytes each) off the card. It writes nothing to the camera's flash. Details:
[gx200/RECOVERY.md](gx200/RECOVERY.md).

## 4. Flash it

1. Charge the battery fully. Check the camera runs firmware 1.25 (see [version screen](#version-screen)).
2. Format an SD card **in the camera**.
3. Copy **only** `out/cfw/claunch3` to the top level of the card. Eject it properly.
4. Camera off, mode dial to **SCENE**. Hold **▲** on the four-way pad and press **Playback** for a few seconds. Choose
   **Yes**, then press MENU/OK.
5. Don't touch the camera or cut the power until it restarts.
6. Turn the dial to a still mode. Live view should appear and the buttons should work.

"[Incorrect rewriting file]" means the camera rejected the file.

## Optional: the noise-reduction mod

`out/nr/claunch8` is Ricoh's adjust script with some values changed. Flash it the same way, **alone** on the card, then
set Noise Reduction to Off. It is separate from the custom firmware: either works without the other, and flashing
`claunch3` leaves it in place. Running it writes Ricoh's factory adjust values, as Ricoh's own update does, so **back up
first**. Camera-tested at ISO 100 to 1600: the colour blur is gone apart from a very small remainder.

## Back to stock

1. Format a card in the camera (or as FAT on a computer).
2. To remove the custom firmware, copy **only** `out/stock/claunch3` to it.
3. To remove the noise-reduction mod, copy `out/stock/claunch8` (alone, or with `claunch3`).
4. Camera off, dial to **SCENE**, hold **▲** and press **Playback**, then follow the screen.

**Limits:** the update runs from the camera's main program. A camera whose main program can't start might not accept a
card update; the firmware has a backup program, but its ability to update from a card is untested.

### Version screen

Camera off, dial to **SCENE**, hold **▲** and press **Playback** with no update file on the card. `MAIN` shows the
firmware version. The custom firmware shows the same number.

## Good to know

- Snap distance and Min. Shutter are global, not stored per My Setting. Restore Defaults resets the distance.
- The distances differ by small lens steps, so at wide angle the difference in a picture is subtle.
- The shooting display still shows the stock Snap mark, without the distance.

## For developers

- `tools/gx200_cfw.py` (Min. Shutter, film-look hooks), `tools/gx200_cfw_snap.py` (snap distances), `tools/gx200_looks.py`
  (look numbers), `tools/gx200_build_cfw.py` (builder), `tools/gx200_nr.py` (noise-reduction mod).
- `tools/cfw_tests/` and `tools/gx200_cfw_accept.py`: emulator tests. They need GNU binutils and the GDB simulator for
  `m32r-elf` in `tools/bin/` (`tools/build_sim.sh`), then `tools/setup.sh` with `gx200-125.zip` in `firmware/`. Run them
  from `work/`. Patching needs none of this.
- [gx200/NOTES.md](gx200/NOTES.md): findings, with addresses.

## Credit

Inspired by [Koma](https://github.com/overscanindustries/koma), custom firmware for the GR Digital. No Koma code is used.
