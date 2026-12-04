"""Android has no serial device nodes to list; the USB device list lives in Kotlin."""


def comports(include_links=False):
    return []
