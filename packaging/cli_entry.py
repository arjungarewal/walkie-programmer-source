"""Frozen entry point for walkie.exe (console): `walkie read --port COM6`."""
import sys

from walkie_programmer.__main__ import main

sys.exit(main(sys.argv[1:]))
