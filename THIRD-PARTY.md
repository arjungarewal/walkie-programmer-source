# Third-party software

Walkie Programmer is licensed under the GNU GPL v3 or later (see [LICENSE](LICENSE)). It uses the following
software, each under its own licence.

| Software | Where it is used | Licence |
| --- | --- | --- |
| [CHIRP](https://github.com/kk7ds/chirp) | radio drivers; a copy is in `lib/chirp-android` (the commit is in `chirp_state.json`) | GPL v3 |
| [Python](https://www.python.org) | the shared core | PSF License |
| [pyserial](https://github.com/pyserial/pyserial) | serial port on Windows | BSD 3-Clause |
| [Chaquopy](https://chaquo.com/chaquopy/) | Python inside the Android app | MIT |
| [usb-serial-for-android](https://github.com/mik3y/usb-serial-for-android) | USB programming cables on Android | MIT |
| [AndroidX and Jetpack Compose](https://developer.android.com/jetpack) | the Android app's screens | Apache 2.0 |
| [Kotlin, kotlinx.coroutines, kotlinx.serialization](https://kotlinlang.org) | the Android app | Apache 2.0 |

The user guide is made with [ReportLab](https://www.reportlab.com/opensource/) (BSD) and
[Pillow](https://python-pillow.org) (MIT-CMU); neither is part of the app.
