"""Stand-in for pyserial on Android.

pyserial cannot open ports on Android (no /dev access without root) and its POSIX
backend needs termios/fcntl at import time. Two CHIRP drivers import ``serial`` at
module level and read its constants, so this package provides the names they use
and raises if anything tries to open a real port. All radio traffic on Android goes
through walkie_programmer.android_link.AndroidLink instead.
"""

__version__ = "0.0-android-stub"

PARITY_NONE, PARITY_EVEN, PARITY_ODD, PARITY_MARK, PARITY_SPACE = "N", "E", "O", "M", "S"
STOPBITS_ONE, STOPBITS_ONE_POINT_FIVE, STOPBITS_TWO = 1, 1.5, 2
FIVEBITS, SIXBITS, SEVENBITS, EIGHTBITS = 5, 6, 7, 8
PARITY_NAMES = {PARITY_NONE: "None", PARITY_EVEN: "Even", PARITY_ODD: "Odd",
                PARITY_MARK: "Mark", PARITY_SPACE: "Space"}


class SerialException(IOError):
    """Base class for serial port related exceptions (same name as pyserial's)."""


class SerialTimeoutException(SerialException):
    """Write timeouts give an exception."""


class PortNotOpenError(SerialException):
    def __init__(self):
        super().__init__("Attempting to use a port that is not open")


class Serial:
    """Placeholder: constructing one is an error on Android."""

    def __init__(self, *args, **kwargs):
        raise SerialException("pyserial is not available on Android; use the USB link instead")


def serial_for_url(*args, **kwargs):
    raise SerialException("pyserial is not available on Android; use the USB link instead")
