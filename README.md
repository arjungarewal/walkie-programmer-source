# Walkie Programmer

A small, extensible radio programmer. Each radio is one driver file; the core,
the CHIRP CSV/IMG bridge and the desktop window are shared.

Shipped drivers, both verified on real hardware:

| Radio | CHIRP name | Notes |
| --- | --- | --- |
| Baofeng BF-888SD (GMSK "digital" 16-ch UHF) | none (unsupported by CHIRP) | password-locked; this tool knows the factory dealer password |
| Baofeng M-13 Pro | "5RM" / "UV-5RM Plus" | 1000 channels, names, 115200 baud |

Plus, through the embedded CHIRP driver library, every clone-mode radio CHIRP
supports (about 530 models from 60 vendors). They appear as
"CHIRP: <vendor> <model>" in the Radio picker and get the same grid, bulk edit,
copy and verified write. CHIRP's own experimental warnings are shown before use.

Radios are named: each physical radio you read gets a name (for example "Kitchen BF-V12D"), and its backups are kept in its own history, so an identical read adds no new backup file while a changed one does. A radio can be shared as a `.walkie` file, and the receiving app imports it as a new radio; "Find saved radios" scans a folder for such files saved elsewhere. This is in the shared core; the Android app works this way now (Radios, Files and Advanced, see docs/ANDROID.md), and the Windows app follows in the next stage of the radio-first redesign.

Channel plans are named channel lists you load onto any radio, whatever its model (three come built in: Group plan, PMR446 channels 1-16 and Vertel Team Talky). On Android (0.4.0) a radio's page offers the Group plan after the first read and has "Load a plan" with a preview before anything changes; Files > Channel plans lists the plans, shares one as a `.walkieplan` file and imports one; "Save as a plan" turns a radio's channels into a new plan or the next version of one (docs/ANDROID.md). On the PC the plans are in the command line (`walkie plan`); the Windows app does not show them yet.

## Windows app (no Python needed)

`python packaging/build_portable.py` builds a self-contained folder on python.org's
signed embeddable Python and installs it to `%LOCALAPPDATA%\Programs\WalkieProgrammer`
(a copy is zipped to `dist/WalkieProgrammer-win64.zip` for other PCs: unzip anywhere
and double-click `WalkieProgrammer.cmd`). `walkie.cmd` is the command line
(`walkie read --port COM6`). "Create desktop shortcut.bat" adds a Desktop shortcut.

Why a folder and not a single .exe: Windows 11's Smart App Control blocks unsigned
executables, and this project has no code-signing certificate. A PyInstaller build
(`packaging/walkie.spec`) is included for PCs without Smart App Control, but every
binary in the portable folder is signed by the Python Software Foundation, so it runs
everywhere. CHIRP sits in `lib/chirp` inside the folder and the in-app updater replaces
it by downloading CHIRP's source archive from GitHub (no pip needed); the previous copy is
kept as `lib/chirp.prev` for rollback.

## Run

Requirements: Python 3.13 and `pyserial`.
The Radio Lab camera watcher (`cli watch`) also needs `opencv-python`; `requirements-dev.txt` lists it with the test tools.

```powershell
python -m walkie_programmer.ui.app
```

1. Pick the COM port (CH340 cable = COM6 here) and the radio model, or press **Detect**.
2. **Read radio**. A backup is written to `backups/` every time.
3. Edit channels (double-click a row), or read the second radio and use
   **Copy channels to…** to move channels between radios. Digital GMSK
   channels become plain analog FM on radios without digital.
   The "Selected channels" row works on the rows you selected (or all when none
   are selected): **Edit…** one channel, **Bulk edit…** scan / power / bandwidth /
   tones / TX inhibit / rename on many at once, **Move…** to renumber a block of
   channels (old slots are emptied), **Clear** to empty them.
4. Select the target tab and press **Write radio**. The app reads the radio first
   (another backup), writes, then reads again and verifies.
5. **Export CSV** gives a CHIRP CSV you can import into any radio CHIRP supports.
   **Save as… → .img** gives a CHIRP image for the M-13 Pro that CHIRP opens directly.

Command line equivalents:

```powershell
python -m walkie_programmer.cli detect --port COM6
python -m walkie_programmer.cli read --port COM6 --model BF-888SD
python -m walkie_programmer.cli export-csv --image backups\<file>.bin --model BF-888SD --out exports\888.csv
python -m walkie_programmer.cli copy --from-image <888.bin> --from-model BF-888SD --to-image <m13.bin> --to-model M-13 --start 23 --prefix 888SD- --out merged.bin
python -m walkie_programmer.cli write --port COM6 --model M-13 --image merged.bin
python -m walkie_programmer.cli edit --image m13.bin --model M-13 --channels 1-16 --scan on --out m13b.bin
python -m walkie_programmer.cli edit --image m13.bin --model M-13 --channels 23-38 --move-to 1 --out m13c.bin
```

`edit` also takes `--power`, `--bandwidth`, `--rx-tone`, `--tx-tone`, `--rename PREFIX` and `--clear`.

## The CHIRP library and updates

CHIRP (GPL v3, https://github.com/kk7ds/chirp) is installed into this Python
as a package, pinned to a git commit. It is separate from the CHIRP program
you run. The list of radios is read from it at startup, so a newer package
means new models with no change here.

Update policy: manual check, self-check, rollback.

- **CHIRP library…** button in the app (or `python -m walkie_programmer.cli chirp-update check`)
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

**Radio Lab…** in the app (or `python -m walkie_programmer.cli lab …`) has five stations:

1. **Probe** sends every known handshake family (CHIRP's families, Baofeng GMSK with its
   dealer-password table, UV-5R and BTECH binary magics, UV-17 Pro strings, Retevis,
   Quansheng UV-K5, Kenwood "ID") at each baud rate and reports what answered, with
   the CHIRP models that use that handshake. Read-only.
2. **Capture** records the factory software's conversation through a virtual COM port
   pair. com0com 3.0.0.0 (signed) is installed on this PC with the pair COM10 <-> COM11:
   point the factory software at COM10, the proxy listens on COM11 and bridges to the
   real cable (COM6). Verified: reading the BF-888SD through COM10 with the proxy in
   between gives the factory image, and the captured trace assembles to the same image.
   CHIRP's own trace files (`chirp-trace-*.txt` in %TEMP%) are accepted too.
   To recreate the pair after a reinstall, run as administrator in
   `C:\Program Files (x86)\com0com`: `setupc.exe preinstall` then
   `setupc.exe install PortName=COM10,EmuBR=yes PortName=COM11,EmuBR=yes`.
3. **Replay** replays a recorded read session on the radio and assembles the replies into
   an image: a backup of any radio whose factory software works. A recorded write session
   can be replayed as an exact restore, or with payloads from an edited image.
4. **Find fields** takes two known channel frequencies and locates the channel table
   (base, stride, encoding), finds tones, and diffs two images so a toggled setting shows
   its byte and bit.
5. **Build driver** writes a JSON spec to `lab_drivers/`; the radio then appears as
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
walkie_programmer/ui        Tkinter app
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

Programming a radio changes how it transmits. You are responsible for using frequencies, power and tones
that are legal where you are.

### Name and logo

The licence covers the code. The names "Walkie Programmer" and "MudddMafia" and the MudddMafia logo are not
part of it: if you publish your own version, give it your own name and artwork.
