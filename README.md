# gx200-flash

Custom firmware for the **Ricoh GX200** (firmware 1.25). It is related to the Caplio GX100 project,
[gx100-flash](https://github.com/workfriend/gx100-flash): the same features, ported to the GX200.

The custom firmware adds three features and an optional mod. New labels are in English in every menu language.

### Film looks

Ricoh's **Image Settings** has ten more choices: Velvia 50, Provia 100F, Ektar 100, Portra 400, Gold 200, Tri-X 400,
HP5 Plus, Hi-Contrast, Positive and Negative. Pick one from the shooting menu, the ADJ lever or the Fn button.

### Snap focus distances

**Focus** can snap to 1 m, 1.5 m, 2 m, 2.5 m or 5 m, in place of Snap. Infinity, Multi AF, Spot AF and MF are still there.

### Minimum shutter speed

**Min. Shutter**, in Setup, sets the slowest shutter speed used before Auto ISO goes up: Auto, 1/30, 1/60, 1/125 or 1/250.

### Optional: noise reduction really off

With Noise Reduction set to Off, the JPEG keeps its colour grain. See [the mod](#optional-the-noise-reduction-mod).

## Status

**Version 1.2** fixes overexposure with Min. Shutter set to 1/250: in some scenes the camera shot at about 1/128 s with the
gain for 1/250, up to 9/16 EV too bright. The lens now stays wide open and reaches 1/250. Version 1.1 fixed the lens not
following while scrolling between snap distances. To update from either, flash the 1.2 `claunch3` the same way
([step 5](#5-install-the-custom-firmware)).

**What has run on a camera (one GX200):** on this exact build, a Min. Shutter 1/250 shot at f/2.5 recorded 1/250 and
looked correctly exposed. Snap distances and live scrolling were checked on 1.1, the menus and the distance surviving a
power cycle on 1.0, and the film looks on an earlier build; that code is unchanged.
**Flashing is at your own risk.** Read [Back to stock](#back-to-stock) before you start.

![](gx200/mockups/menu_walkthrough.gif)

*Pick a film look, a snap distance, then a minimum shutter speed. Painted by the camera's own code in an emulator.*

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
| `cfw/claunch3` | custom firmware | `85e8d9f515fc4d78cf765cf03e78a9b0bde767432d78ddc04e5f9784d87c7003` |
| `nr/claunch8` | noise-reduction mod | `31b5d5cfaadbe47fcbbf96dee0db21bbff60632de43650540122bf57110cc30a` |
| `backup/claunch8` | adjust-data backup | `f9517948adee6fff8e974af3de889b3265866f6555fe126c8b850205e3b077cd` |

## 3. Make sure the camera is on 1.25

With the camera off, turn the mode dial to **SCENE**, hold **▲** and press **Playback** with no update file on the card.
Look for `MAIN : V 1.25`.

**If it shows an older version, update to 1.25 with Ricoh's own files first.** Format a card in the camera, copy **both**
`out/stock/claunch3` and `out/stock/claunch8` to it, and follow [How to run an update](#how-to-run-an-update). Check the
version again, then carry on below.

## 4. Back up the adjust data

The adjust data is this camera's own factory calibration and can't be downloaded again. Copy only
`out/backup/claunch8` to a card formatted in the camera, [run the update](#how-to-run-an-update), then copy `ADJROM.DAT`
and `ADJRAM.DAT` (16384 bytes each) off the card. It writes nothing to the camera's flash. Details:
[gx200/RECOVERY.md](gx200/RECOVERY.md).

## 5. Install the custom firmware

The card holds **one file**, at the top level (not in a folder):

```
claunch3      <- from out/cfw/
```

Do not add `claunch8`.

1. Format the card **in the camera**. This also removes any files left from an earlier update.
2. Copy `out/cfw/claunch3` to it and eject the card properly.
3. Follow [How to run an update](#how-to-run-an-update).
4. Turn the dial to a still mode. Live view should appear and the buttons should work.

## How to run an update

1. Charge the battery fully and put the card in.
2. With the camera off, turn the mode dial to **SCENE**.
3. Hold **▲** on the four-way pad and press **Playback** for a few seconds. Choose **Yes**, then press MENU/OK.
4. Don't touch the camera or cut the power until it restarts.

"[Incorrect rewriting file]" means the camera rejected the file.

## Optional: the noise-reduction mod

Removes nearly all of the colour blur that remains with Noise Reduction set to Off (camera-tested at ISO 100 to 1600).
You don't need the custom firmware for this. If you want both, install them one at a time, in either order.

First do steps [1 to 4](#1-get-ricohs-firmware). **Don't skip the backup:** this mod overwrites the camera's adjust data.

The card holds **one file**, at the top level:

```
claunch8      <- from out/nr/
```

Do not add `claunch3`.

1. Format the card **in the camera**.
2. Copy `out/nr/claunch8` to it and eject the card properly.
3. Follow [How to run an update](#how-to-run-an-update).
4. Set **Noise Reduction** to **Off**.

To remove it, see [Back to stock](#back-to-stock).

## Back to stock

1. Format a card in the camera (or as FAT on a computer).
2. To remove the custom firmware, copy **only** `out/stock/claunch3` to it.
3. To remove the noise-reduction mod, copy `out/stock/claunch8` (alone, or with `claunch3`).
4. [Run the update](#how-to-run-an-update).

**Limits:** the update runs from the camera's main program. A camera whose main program can't start might not accept a
card update; the firmware has a backup program, but its ability to update from a card is untested.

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

## License

[MIT](LICENSE), for the code and documentation in this repo. Ricoh's firmware is not covered: it belongs to Ricoh, and so
does the Ricoh code inside the patched files the script makes.
