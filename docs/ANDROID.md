# Walkie Programmer for Android

The Android app has the full functionality of the Windows app except the Capture serial proxy (Android has no
virtual COM ports; import trace files instead). It runs the same Python core (`walkie_programmer/`) and the same
embedded CHIRP driver library through Chaquopy, and talks to the programming cable over USB OTG with
usb-serial-for-android, or to a radio with Wireless CPS over Bluetooth LE.

## What is where

```
android/                      Gradle project (Kotlin, Jetpack Compose, Chaquopy 17.2.0, Python 3.13)
  build-debug.ps1             build from PowerShell: .\build-debug.ps1 [":app:task1 :app:task2 ..."]
  app/src/main/python/serial  stub for pyserial (two CHIRP drivers import it at module level)
  app/src/main/java/com/walkieprogrammer/
    MainActivity.kt  the window; receives shared .walkie radios and .walkieplan channel plans (VIEW / SEND, content:// only)
    serial/   SerialDevice (the interface Python drives), UsbSerialDevice, UsbDevices, FakeSerialDevice, TraceParser
    py/       PythonHost (Chaquopy start), RadioApi (radio_api: radios, read, write, copy, backups, files, sharing,
              channel plans),
              PyApi (android_api: start-up, model list, app files, CHIRP library, Lab), Progress, CancelToken, WalkieError
    model/    the JSON shapes both APIs return (RadioModels: radios, pages, backups; Models: rows, model list, files)
    radio/    RadioService (one cable job at a time, progress, cancel, the cable line, error sheets), ErrorPresentation,
              ModelChoice (the models that share a handshake, for the Which model sheet)
    files/    SafFiles (document picker, folder search, share sheet, received files), IncomingFile (what is received)
    chirp/    ChirpUpdater (download + install + verify), SelfCheckService (separate :chirpcheck process)
    ui/
      Labels.kt   every button label and app-written sentence, in one place
      WalkieApp   the shell: header, current screen, status line, bottom bar (Radios, Files, Advanced), the sheets
      home/       Radios: Read from radio, the cable line, my radios, quick actions
      sheets/     Reading, Which radio, Choose the model (ChooseModelSheet.kt), Write (confirm, progress, result), Copy channels,
                  Load a plan (PlanLoadSheet.kt: pick a plan or a radio, the preview, Apply; its rules in PlanLoadLogic.kt),
                  parts the sheets share (SheetParts.kt), errors
      radio/      a radio's page (channel grid with drag to move in ChannelGrid.kt, Select, edit, bulk edit, move, clear,
                  Load a plan and the plan offer after a read) and its Backups page
      dialogs/    channel editor, bulk edit, move, rename, Save as a plan (SavePlanDialog.kt), confirmations
      files/      Files: open a backup or file, save from a radio, find saved radios, channel plans, other backups, logs and Lab files
      plans/      Files > Channel plans: the list, Import a plan, a plan's page (Load onto a radio, Share, Delete, Select)
      advanced/   Advanced: the Lab and the CHIRP library, one line each
      lab/, chirp/  the Lab and the CHIRP library pages
      theme/, widgets/  the dark terminal look and shared controls
  app/src/test          JVM tests (fake device replaying the recorded sessions, JSON models, screen logic, label rules)
  app/src/androidTest   instrumented tests (Python and plan known-answer tests, CHIRP update round trip, the radio flow and the
                        plans flow on the demo radio)
walkie_programmer/radio_api.py     the radio-first JSON API the app's radio screens call
walkie_programmer/android_api.py   the older flat API, still used for start-up, the model list, app files, CHIRP and the Lab
walkie_programmer/android_link.py  AndroidLink: BaseLink + the pyserial surface CHIRP drivers use, over a SerialDevice
lib/chirp-android/                 pruned CHIRP snapshot bundled into the APK (packaging/prune_chirp.py)
```

Data on the phone (app-private): `files/walkie/` holds the radios and their backups, the channel plans you added
(`plans/`; the built-in plans live inside the app), the logs, exports, traces, Lab drivers and the CHIRP library. Files > Logs and Lab files lists the logs, traces and Lab drivers with Share and Delete.

## Building on this PC

- Gradle must run from a normal PowerShell (the app's Terminal panel), with Android Studio's JBR as the JDK; the
  script does that: `cd android; .\build-debug.ps1`. Outputs and logs go to `%USERPROFILE%\.walkie-programmer-build\`
  (outside OneDrive, which locks build files): `app\outputs\apk\debug\app-debug.apk`, `last-build.log`.
- Release APK for sideloading: `.\build-debug.ps1 ":app:assembleRelease"` ->
  `%USERPROFILE%\.walkie-programmer-build\app\outputs\apk\release\app-release.apk`, signed with
  `android\keystore\walkie-release.jks` (git-ignored; keep a copy: a different key cannot update the installed app).
- After changing `walkie_programmer/*.py` nothing else is needed: the build stages the package every time.
- To refresh the bundled CHIRP: `python packaging/prune_chirp.py` (from the CHIRP installed in this Python), then rebuild.

## Tests

```powershell
python -m pytest -q                                   # PC: core + android_link + android_api + bundle (pure Python)
cd android; .\build-debug.ps1 ":app:testDebugUnitTest"   # JVM: fake serial device, trace parser, JSON models
```

Instrumented tests need a device or the emulator (`Medium_Phone_API_36.1`; headless:
`emulator -avd Medium_Phone_API_36.1 -no-window -no-snapshot-save`):

```powershell
cd android; .\build-debug.ps1 ":app:assembleDebug :app:assembleDebugAndroidTest"
adb install -r -t $env:USERPROFILE\.walkie-programmer-build\app\outputs\apk\debug\app-debug.apk
adb install -r -t $env:USERPROFILE\.walkie-programmer-build\app\outputs\apk\androidTest\debug\app-debug-androidTest.apk
adb shell am instrument -w com.walkieprogrammer.test/androidx.test.runner.AndroidJUnitRunner
```

One class at a time: add `-e class com.walkieprogrammer.ui.PlansFlowTest` (or `ui.RadioFirstFlowTest`,
`PlansKnownAnswerTest`, `PythonKnownAnswerTest`). The two flow tests drive the screens of the debug build and start
and end with no radios and no plans of your own, so do not run them on a phone with radios you want to keep.
In the whole run, `PlansFlowTest#notNowIsRemembered` stands in for the app's restart by starting the activity again
(the test lives in the app's process); the real restart check is a two-phase run: the same test with
`-e offerPhase stage`, then `adb shell am force-stop com.walkieprogrammer`, then the test with `-e offerPhase check`
(the commands are in the test's comment).

## Using the app with the radios

1. **Plug in and read.** Plug the programming cable into the phone's USB-C port and turn the radio on. The Radios
   screen says "Cable: found". Press **Read from radio**; the first time, Android asks whether Walkie Programmer may
   use the cable (allow it; tick "always" to skip the question next time). A sheet shows the steps: identify the
   radio, read the channels, save a backup. Read searches every handshake the app knows: the radios it supports
   directly first, then the most common Baofeng handshakes (the UV-5R family, the BF-888S, the UV-17 Pro), then the
   CHIRP radio detectors, then the rest of the Lab probe's handshakes. Measured on the emulator, a BF-888SD is found
   in about 3 seconds and a radio of the UV-5R family in about 25; when nothing answers the search ends after about
   two minutes (114 seconds) with "The radio isn't answering". Cancel stops it at any point.
2. **Which radio is this?** After the read the app asks which of your radios it was (only radios of the same model
   are listed) or lets you name a new one, for example "Kitchen". Every radio keeps its own backups; reading a radio
   again with the same channels adds no new backup. When several models share the handshake that answered, a
   "Which model?" sheet lists them and you pick yours. If the app cannot tell the model, "Choose the model" lets you
   pick it (also reachable from the Radios screen under "Can't find your radio?").
3. **The radio's page.** Tap a radio to open it: its name (tap the pencil to rename), its model, and its channels.
   Tap a channel to edit it, or press and hold a channel and drag it to move it: a line shows where it will drop, and
   the app asks first if the drop would overwrite a channel. **Select** picks several channels for Bulk edit, Move or Clear. Edits stay on the phone
   ("edited, not written") until you write them. The menu (the three dots) has Rename, Share radio, Save as a plan,
   Discard edits, Delete radio and Close radio.
4. **Write.** **Write to <name>** asks you to plug that radio in, then backs it up, writes the channels and reads them
   back to check every one. The result says whether everything matched; if not, "Restore previous backup" is offered.
   For a radio read through CHIRP the app gives the radio a moment between the backup and the write (a fresh
   connection for the write). If a CHIRP radio refuses the write, the sheet shows CHIRP's own reason and that your
   backup is kept.
5. **Copy channels.** **Copy channels to** (on a radio's page) or **Copy channels between radios** (on the Radios
   screen) reads like a sentence: copy some channels from one radio to another, starting at a channel you choose. It
   says which channels would be overwritten and asks first. Nothing changes on the other radio until you write it.
6. **Backups.** **Backups** on a radio's page lists every backup of it (read, before write, received) with the time
   and whether it matches another. Restore makes a backup the radio's channels again (written only when you press
   Write); Share sends one; Delete removes one (the only backup cannot be deleted).
7. **Files.** **Open a backup or file** opens a backup (`.bin`), a CHIRP image (`.img`), a shared radio (`.walkie`)
   or channels (`.csv`) and asks which radio it belongs to. **Save from <name>** saves the open radio as a project,
   a `.bin`, a CHIRP `.img` or a CSV. **Find saved radios** lists the radios saved in a folder you choose (Android lets
   apps search a folder inside Download, not Download itself). **Other backups** lists reads you did not file, the
   backups of radios deleted without them and backups from earlier versions, with Add to a radio and Delete. **Logs and Lab files** lists serial logs, traces
   and Lab drivers with Share and Delete.
8. **Sharing a radio phone to phone.** On a radio's page choose the three dots, then Share radio, and send the
   `.walkie` file with any app (messages, mail, Nearby Share). On the other phone, open the file (or share it to
   Walkie Programmer): it is added as a new radio with its channels and one received backup, never merged into an existing one.
9. **Channel plans.** A plan is a set of channels you can load onto any radio, whatever its model. Three come with
   the app: Group plan, PMR446 channels 1-16 and Vertel Team Talky (channels 1-16).
   - *The offer.* Whenever a radio's page shows a radio that does not hold the Group plan (after a read, and also
     for an opened file or a received radio), the page asks "Load Group plan onto this radio?". **Load** opens the
     preview; **Not now** hides the question for that radio until the plan has a newer version (then it asks again,
     "Group plan has a new version (3). Load it onto this radio?"); a restart of the app does not bring it back.
     Once the plan is on the radio the question does not show either.
   - *Load a plan.* **Load a plan** on a radio's page lists the plans. Pick one and the preview says where the
     channels land ("16 channels land on channels 1 to 16."), which channels it replaces, what cannot be carried (a
     17th channel on a 16-channel radio, names on a radio without names) and each changed channel with what it was.
     "Also clear the channels after it" empties the rest of the radio. **Apply** loads it ("Loaded Group plan: write
     it to the radio when ready."); like any edit it stays on the phone until you press **Write to <name>**.
   - *The Plans screen.* **Files > Channel plans** lists every plan with its kind, channel count and version. Tap
     one to see its channels; **Load onto a radio** asks which radio, **Select** picks some of its channels and **Copy
     selected to a radio** puts just those on a radio from a channel you choose. **Share** sends it, **Delete**
     removes a plan you added (built-in plans cannot be deleted). **Import a plan** opens a `.walkieplan` file.
   - *Save as a plan and versions.* On a radio's page, the three dots, then **Save as a plan**: **A new plan** needs a
     Plan name (and What it is for, if you like) and saves the radio's channels as version 1; **A new version of**
     picks a plan already here (a built-in one too) and saves the radio's channels as its next version. That is how
     the group's next Group plan is made: program one radio, save it as a new version of Group plan, share it.
     Make a new version from a radio that shows channel names and has more than 16 channels (the UV-5R Mini or the
     M-13 Pro): a 16-channel radio makes a version without the 17th channel (the app then says "Version 2 had 17
     channels, this one has 16."), and a radio without names keeps the plan's names only where a channel's
     frequency did not change. One person in the group should make the versions: two people who each make a
     "version 3" have two different plans with the same number.
   - *Sending a plan.* **Share** on the plan's page sends a `.walkieplan` file with any app. On the other phone, open
     the file (from Downloads or a file manager) or use **Import a plan**: a plan it does not have is added; a newer
     version of one it has asks "Replace this plan?" first; an older version is refused. Opening the file straight
     from a chat app's share sheet has not been tried on a phone yet; Import a plan always works.
10. **Advanced.** **Lab** is for radios the app cannot read yet: Probe, Traces (import a trace recorded on a PC),
   Replay (backup and restore through a recorded session), Find fields and Build driver. **CHIRP library** shows the
   driver collection the app uses for most radios: Check for updates, Install update (checked in a separate process,
   rolled back automatically if anything fails) and Roll back.

While the cable is in the USB-C port, adb must use wireless debugging (Developer options > Wireless debugging).

## Who made it, and the icon

Every page shows one small line above the status line, "Made by MudddMafia · Arjun Garewal"; the two names are
links to their Instagram profiles. Advanced ends with the same two names as a MADE BY section. The words and links
are in `ui/Labels.kt` (`Texts.CREDITS`). The launcher icon is the MudddMafia badge with WALKIE PROGRAMMER on it:
`python packaging/make_icon.py` (needs Pillow) makes every size from `android/branding/muddmafia-round.png`.

## Debug build extras

The debug build has a demo radio (a recorded BF-888SD read and write session): with no cable plugged in, the cable
line says "Cable: found (demo radio)" and Read, Write, Copy and the Lab probe all work without hardware, so every
screen can be exercised on the emulator. A long press on the cable line switches the demo to a radio that answers
only the UV-5R family handshake (Read ends in "Which model?"), then to a radio that never answers (Read walks the
whole search and ends in "isn't answering"), then back.
