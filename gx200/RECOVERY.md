# GX200 (fw 1.25): flash map, backup and recovery

Most people only need the README. Claims are marked **[proven]** (static analysis + emulator on the 1.25 image),
**[Ricoh]** (official procedure) or **[unproven]**. On one real camera: the adjust backup, the noise-reduction mod, the
custom firmware and a flash of a modified stock `claunch3`.

## 0. What can and cannot be overwritten

The flash is split into blocks (ROM map printer 0x20055280; per-type ranges from 0x20055f10). **[proven]**

| Blocks | Contents | Written by |
|---|---|---|
| 0 | Boot & Monitor | MONI update only |
| 1–12 | Replace table / blocks | — |
| 13–16 | **Backup Prog** | BKUP update only |
| 17 | **Adjust data** (per-unit calibration) | adjust commit (`UEE00`) only |
| 18–47 | Main program | MAIN / claunch3 update |
| 48–63 | Extend | EXTD update |

- A `claunch3` (CFW or stock) has header type 02 = MAIN. The writer 0x200570d8 takes its block range from that type, so
  the update can only write **blocks 18–47**. The monitor, Backup Prog and adjust data are out of its reach. **[proven]**
- The CFW `claunch3` header differs from stock only in four section sizes (3, 5, 9, 10, grown over empty padding) and the
  checksum. The firmware's own checksum routine 0x2005289c (CFW 0x5866469e; stock 0x585330e7) and header check 0x200528c0
  accept it, and reject damaged headers. The updater's size check, file scanner and writer were not run for the GX200. **[proven]**
- A `claunch8` has header type 05 (`UPDATE_ADJC_TYPE`): it is a record script. Only its `UEE00` record commits adjust
  RAM to flash block 17 (0x2004be68 → 0x2004bb30 → 0x2005626c → ADJM op +28 = 0x20055aa0 erase+program). The record
  loop has no commit of its own. **[proven]**

## 1. Back up the adjust data (do this first, on stock 1.25)

The adjust block holds this camera's factory calibration. It is the one thing that cannot be re-downloaded.

File: `out/backup/claunch8` (540 bytes, written by `patch.py`, built by `tools/gx200_adjbackup.py` from the stock header).
Body, in plain ASCII: `X12C0 X12C0 UEE52 UEE50`.

| Record | Effect | Evidence |
|---|---|---|
| `X12C0` ×2 | Points the V/W target at the adjust RAM block, exactly as stock does. Writes nothing | 0x2004665c / 0x20046580 |
| `UEE52` ('R') | Reads flash block 17 and saves it to **/ATA1/ADJROM.DAT** (16 KB) | emulated: 32 × 512 B flash *reads*, 32 file writes, **0 erase/program** |
| `UEE50` ('P') | Saves the 16 KB adjust RAM to **/ATA1/ADJRAM.DAT** | emulated: 1 file write, **0 flash calls** |

- There are no V/W records, no `UEE00` (commit), no `UEEF1`, and no `UEE51`/`UEE53` (those *load* files back).
  The builder asserts all of this. **[proven]**
- If the card write fails, the firmware falls back to `/IROM/` (the camera's internal picture memory, not firmware
  flash). **[proven]**
- The checksum matches the firmware routine (0x17c4). **[proven]**

Steps **[done on one camera: the dump matched every value the stock script writes]**:
1. Camera on official 1.25 (check: SCENE, hold UP, press Playback; read MAIN on the version screen). Battery full.
2. Format a card in the camera. Copy only `out/backup/claunch8` to the card root.
3. Power off. SCENE + hold UP + press Playback for 2–3 s → [Yes] → MENU/OK. Expect "OK!". If you see
   "EXEC ERROR!", stop.
4. Power off. On a computer, copy `ADJROM.DAT` and `ADJRAM.DAT` off the card (each should be 16384 bytes). If they
   aren't there, look in internal memory. Keep three copies.
5. Optionally check them: `tools/gx200_check_adjdump.py ADJROM.DAT ADJRAM.DAT` (from `work/`).
6. Delete `claunch8` from the card.

If ADJROM.DAT ever has to be restored, it takes `UEE53` + `UEE00`, a flash write. That is emergency-only. It is not
prepared and would need its own review.

## 2. Back to stock

- **Main boots** (the normal case): flash Ricoh's 1.25 `claunch3` alone, which keeps the noise-reduction mod; add Ricoh's
  `claunch8` only to remove that too.
- **A look misbehaves but the camera runs:** set Image Settings to Normal (or any stock style). An invalid style acts as
  Normal, an invalid Min. Shutter as Auto. **[proven]**
- **Backup program:** the version screen shows a `BKUP: Vx.xx` line. Note it down.
- **Main fails to load** (for example power lost mid-flash): the firmware has a Backup Prog in blocks 13-16. The custom
  firmware update cannot touch it. Whether it can run a card update is **[unproven]**.
- **CPU exception:** the firmware reboots rather than hanging. **[proven]**

## 3. Why a boot loop is unlikely (and what remains)

- The CFW hooks run only:
  - in the Setup menu (init/apply);
  - in AE for the slowest-shutter limit (LoTv);
  - in the develop setup 0x200D261C. It is not only used for capture. Picture decoding (playback, power-off
    picture) uses it too, in mode 1. The hooks apply looks in develop modes only.
  - in the Image Settings and Focus lists and popups;
  - where the snap distance is read for the lens.
  None is in the boot path, and with a stock style and Min. Shutter = Auto the hooks lead to stock behaviour. **[proven]**
- The four grown sections are loaded at boot, a few KB more than stock. The camera's own section loader was run on the file in
  the emulator and puts every CFW byte in RAM. **[proven]**
- The develop hooks do bounded work: constant loops, no waits. Flush decisions equal stock's, plus one flush when a
  look is newly picked. **[proven]**
- **Remaining risk:** something emulation can't show, such as hardware timing, a DMA/ISP interaction or a menu path
  not covered. The worst credible case is a crash when shooting with a look on, followed by a reboot. Recovery from
  that is to set a stock style, or reflash stock from Playback. A crash *at boot* would be the brick case. No CFW code
  runs there, but the larger sections are read there.
