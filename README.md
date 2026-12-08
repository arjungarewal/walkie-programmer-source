# Walkie Programmer

Walkie Programmer reads, edits, copies and backs up the channels of handheld two-way radios, from an Android phone or a Windows PC.

![The Windows app: your radios on the left, one radio's channels on the right](docs/windows.png)

## Download

Get both from the [latest release](https://github.com/arjungarewal/walkie-programmer-source/releases/latest).

| | File | Needs |
| --- | --- | --- |
| Android | `WalkieProgrammer-android-<version>.apk` | Android 7 or newer, and a USB programming cable with an OTG adapter, or a radio with Bluetooth |
| Windows | `WalkieProgrammer-windows-<version>.zip` | Windows 10 or 11, 64-bit, and a USB programming cable, or a radio with Bluetooth |

### Android

1. Download the `.apk` on the phone and open it. Android asks once to allow installing from your browser or file app.
2. Turn the radio on, plug the programming cable into the radio and the phone, and open the app.
3. Tap **Read from radio**.

The app is not on the Play Store yet. How the Android app is built is in [docs/ANDROID.md](docs/ANDROID.md).

### Windows

1. Download the `.zip`. Right-click it, choose Properties, tick **Unblock** if it is there, and press OK.
2. Unzip it anywhere and double-click `WalkieProgrammer.cmd`. Nothing is installed and no Python is needed.
3. Turn the radio on, plug in the programming cable and press **Read from radio**.

`Create desktop shortcut.bat` adds a Desktop shortcut. Your backups and logs stay inside the unzipped folder.
If Windows does not see the cable, install the driver for its chip (most cables use the CH340).

Why a folder and not a single `.exe`: Windows 11's Smart App Control blocks unsigned programs, and this project
has no code-signing certificate. The folder runs on python.org's own signed Python.

## Using it

Both apps work the same way and use the same words.

1. **Read from radio** finds the radio, backs it up, then asks which of your radios it is (or asks for a name the
   first time). Nothing has to be picked beforehand. "Can't find your radio? Choose the model" is the fallback.
2. Each radio you read is kept by name with its own backups. Reading it again adds a backup only if something changed.
3. On the radio's page, tap or click a channel to edit it. **Select** picks several channels for **Bulk edit**,
   **Move** or **Clear**. Dragging a channel moves it.
4. **Copy channels to** copies to another of your radios and shows what lands where first. Digital GMSK channels
   become plain analog FM on radios without digital.
5. **Load a plan** puts a channel plan on the radio. A plan is a named set of channels that fits any model. Three
   are built in: Group plan, PMR446 channels 1-16 and Vertel Team Talky.
6. **Write to <name>** backs the radio up, writes, then reads it back to check. If the read-back differs,
   **Restore previous backup** undoes it.
7. A radio can be shared as a `.walkie` file and a plan as a `.walkieplan` file. The other app opens them.

Bluetooth: a radio with Wireless CPS (the Baofeng UV-5R Mini) needs no cable. On the radio set
Menu > Wireless CPS > ON, choose **Use Bluetooth instead** in the app and pick the radio under Radios nearby.

Programming a radio changes how it transmits. You are responsible for using frequencies, power and tones that
are legal where you are.

## Radios

Two drivers are this project's own. Both radios below are verified on real hardware.

| Radio | CHIRP name | Notes |
| --- | --- | --- |
| Baofeng BF-888SD (GMSK "digital" 16-channel UHF) | none (unsupported by CHIRP) | password-locked, and the app knows the factory dealer passwords. The same driver covers its relatives BF-V12D, BF-T20D and W31D |
| Baofeng M-13 Pro | "5RM" / "UV-5RM Plus" | 1000 channels, names |

Every clone-mode radio that [CHIRP](https://github.com/kk7ds/chirp) supports works through the embedded CHIRP
driver library, about 530 models from 60 vendors. CHIRP's own experimental warnings are shown before a write.
For a radio nothing supports yet, the Lab can probe it and build a driver from a recorded session.

## Run from source

The Windows app and the command line need Python 3.13:

```powershell
python -m pip install pyserial bleak "chirp @ git+https://github.com/kk7ds/chirp.git"
python -m walkie_programmer
```

`bleak` is only for Bluetooth. Without it the Bluetooth link is not shown and everything else works.
`python packaging/build_portable.py` builds the Windows download: a self-contained folder on python.org's signed
embeddable Python, zipped to `dist/WalkieProgrammer-win64.zip`. It also installs that folder to
`%LOCALAPPDATA%\Programs\WalkieProgrammer` on the PC that builds it. CHIRP sits in `lib/chirp` inside the folder,
and the in-app updater replaces it from CHIRP's source archive on GitHub. The previous copy is kept for rollback.

The command line does the same work without a window:

```powershell
python -m walkie_programmer.cli detect --port COM6
python -m walkie_programmer.cli read --port COM6 --model BF-888SD
python -m walkie_programmer.cli export-csv --image backups\<file>.bin --model BF-888SD --out exports\888.csv
python -m walkie_programmer.cli copy --from-image <888.bin> --from-model BF-888SD --to-image <m13.bin> --to-model M-13 --start 23 --prefix 888SD- --out merged.bin
python -m walkie_programmer.cli write --port COM6 --model M-13 --image merged.bin
python -m walkie_programmer.cli edit --image m13.bin --model M-13 --channels 1-16 --scan on --out m13b.bin
python -m walkie_programmer.cli edit --image m13.bin --model M-13 --channels 23-38 --move-to 1 --out m13c.bin
python -m walkie_programmer.cli plan list
```

`edit` also takes `--power`, `--bandwidth`, `--rx-tone`, `--tx-tone`, `--rename PREFIX` and `--clear`.

## The CHIRP library and updates

CHIRP (GPL v3, https://github.com/kk7ds/chirp) is installed into this Python
as a package, pinned to a git commit. It is separate from the CHIRP program
you run. The list of radios is read from it at startup, so a newer package
means new models with no change here.

Update policy: manual check, self-check, rollback.

- **CHIRP library** in the app (or `python -m walkie_programmer.cli chirp-update check`)
  asks CHIRP's own "latest build" endpoint (the one the CHIRP program uses)
  and GitHub for the matching commit.
- **Install update** installs that commit, then runs a self-check in a fresh
  interpreter: every driver must load and the fixture images must decode and
  re-encode byte for byte. If anything fails, the previous commit is
  reinstalled automatically. `chirp_state.json` records what was verified.
- **Roll back** reinstalls the previous commit at any time.
- Native drivers in this project always take priority over CHIRP's for the
  same radio, so an update cannot change how the BF-888SD or M-13 Pro is programmed.

Because CHIRP is GPL, this project is GPL v3 as well: see [Licence](#licence).

## Radio Lab: radios nothing supports yet

**Lab** in the Windows app (or `python -m walkie_programmer.cli lab`) has six stations:

1. **Probe** sends every known handshake family (CHIRP's families, Baofeng GMSK with its
   dealer-password table, UV-5R and BTECH binary magics, UV-17 Pro strings, Retevis,
   Quansheng UV-K5, Kenwood "ID") at each baud rate and reports what answered, with
   the CHIRP models that use that handshake. Read-only.
2. **Listen** records what the radio sends by itself while it powers on.
3. **Capture** records the factory software's conversation through a virtual COM port
   pair made with com0com 3.0.0.0 (signed), for example COM10 <-> COM11: point the factory
   software at COM10, the proxy listens on COM11 and bridges to the real cable.
   Verified: reading the BF-888SD through the pair with the proxy in between gives the
   factory image, and the captured trace assembles to the same image.
   CHIRP's own trace files (`chirp-trace-*.txt` in %TEMP%) are accepted too.
   To make the pair, run as administrator in `C:\Program Files (x86)\com0com`:
   `setupc.exe preinstall` then
   `setupc.exe install PortName=COM10,EmuBR=yes PortName=COM11,EmuBR=yes`.
4. **Replay** replays a recorded read session on the radio and assembles the replies into
   an image: a backup of any radio whose factory software works. A recorded write session
   can be replayed as an exact restore, or with payloads from an edited image.
5. **Find fields** takes two known channel frequencies and locates the channel table
   (base, stride, encoding), finds tones, and diffs two images so a toggled setting shows
   its byte and bit.
6. **Build driver** writes a JSON spec to `lab_drivers/`; the radio then appears as
   "Lab: <name>" with read (replay), editing, and write (replay with substitution).

Verified: assembling the BF-888SD's recorded read session reproduces its factory image
byte for byte, and assembling CHIRP's recorded trace of the M-13 Pro reproduces CHIRP's
image byte for byte. The field finder locates the 888SD channel table (base 0x10,
stride 16, BCD little-endian, 10 Hz) and its 67.0 Hz tones from two known channels.

CLI: `lab probe --port COM6`, `lab assemble --trace t.log --out img.bin`,
`lab replay --port COM6 --trace t.log --baud 9600 --out backup.bin`,
`lab find --image img.bin --ch 1=430.125 --ch 2=431.125 --tone 67.0`, `lab diff a.bin b.bin`,
`lab proxy --app-port COM11 --radio-port COM6 --baud 9600 --out logs/capture.log`.

## Tests

```powershell
python -m pytest -q
```

Protocol tests replay recorded frames through a fake serial port, so no radio is
needed. Fixtures: the BF-888SD factory image and a CHIRP image of the M-13 Pro.

## The BF-888SD finding

The BF-888SD is not a BF-888S. It is a newer GMSK "digital" radio. On 9600 baud
it answers `02 prOGRAM` with 4 bytes (`region, serial id, firmware`), then
needs a password before the classic clone handshake: `02 ucbfpwd` → `06`,
`10 C5 EA 35` → `06`, then 16 bytes = Base64 of the dealer code padded with
zeros. This unit accepts Baofeng's default dealer code `CN59500`
(`Q041OTUwMA==`). A `04` means rejected. After that: re-probe, `02 80 82 OGRAM`
→ `06`, and 8-byte block reads in a fixed address order. The address map is in
`walkie_programmer/drivers/baofeng_888sd.py`.
Reference: https://github.com/byf3332/Baofeng-GMSK-Walkie-Research and CHIRP
issue 11769.

## Adding a radio

Create `walkie_programmer/drivers/<vendor>_<model>.py` with a `RadioDriver`
subclass implementing `identify`, `read`, `write`, `decode`, `encode`
(see the two existing drivers), then append the class to `DRIVERS` in
`walkie_programmer/core/registry.py`. Record a serial trace of the factory
software or CHIRP and turn it into a `FakeLink` test first.

## Layout

```
walkie_programmer/core      channel model, codecs, serial link, driver base, registry, transfer
walkie_programmer/drivers   one file per radio
walkie_programmer/formats   CHIRP CSV, CHIRP .img, JSON project
walkie_programmer/ui        Tkinter app: a thin window over radio_api.py, as the Android app is
walkie_programmer/cli.py    command line
backups/  logs/  exports/   data written by the tool
```

## Licence

Walkie Programmer is free software: you can redistribute it and/or modify it under the terms of the
GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or
(at your option) any later version. It is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. The full
text is in [LICENSE](LICENSE).

Copyright (C) 2026 Arjun Garewal (MudddMafia).

It includes and builds on [CHIRP](https://github.com/kk7ds/chirp), copyright its authors and licensed under the
GNU GPL v3: a copy of CHIRP is in `lib/chirp-android`, and the native drivers and the handshake table in
`walkie_programmer/` were written from CHIRP's drivers. The other libraries it uses are listed, with their
licences, in [THIRD-PARTY.md](THIRD-PARTY.md).

### Name and logo

The licence covers the code. The names "Walkie Programmer" and "MudddMafia" and the MudddMafia logo are not
part of it: if you publish your own version, give it your own name and artwork.
