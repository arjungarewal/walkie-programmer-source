"""Entry point: `python -m walkie_programmer` opens the window; with arguments it
behaves like the command line (`python -m walkie_programmer read --port COM6`)."""
from __future__ import annotations

import sys
from pathlib import Path

from . import paths


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    paths.ensure_dirs()
    if argv and argv[0] == "--selfcheck":
        from .chirp_update import self_check_inline
        problems = self_check_inline()
        print("\n".join(problems) if problems else "OK")
        return 1 if problems else 0
    opens_file = bool(argv) and not argv[0].startswith("-") and Path(argv[0]).is_file()   # a radio file handed to the app
    if argv and argv[0] != "--selftest" and not opens_file:
        from .cli import main as cli_main
        return cli_main(argv)
    from .ui.app import main as gui_main
    gui_main(argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
