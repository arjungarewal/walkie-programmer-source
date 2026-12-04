# PyInstaller spec: one folder with WalkieProgrammer.exe (window) and walkie.exe (console).
# CHIRP's package is deliberately NOT bundled; build_windows.py copies it to lib/chirp
# next to the executables so the in-app updater can replace it without a rebuild.
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

block_cipher = None
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

hidden = (
    ["serial", "serial.tools", "serial.tools.list_ports", "serial.win32", "serial.serialwin32",
     "yattag", "requests", "win32api", "winreg", "tkinter", "tkinter.ttk", "tkinter.filedialog",
     "tkinter.messagebox", "walkie_programmer.ui.lab_window", "walkie_programmer.chirp_bridge",
     "walkie_programmer.chirp_update"]
    + collect_submodules("lark")
    + collect_submodules("walkie_programmer")
)
datas = collect_data_files("lark") + collect_data_files(
    "walkie_programmer", includes=["data/plans/*.walkieplan"]) + [
    (os.path.join(ROOT, "tests", "fixtures"), os.path.join("tests", "fixtures")),
    (os.path.join(ROOT, "README.md"), "."),
]
excludes = ["chirp", "wx", "IPython", "polib", "suds", "pytest", "PyInstaller", "flake8", "matplotlib", "numpy", "cv2"]

a_gui = Analysis([os.path.join(SPECPATH, "gui_entry.py")], pathex=[ROOT], hiddenimports=hidden, datas=datas,
                 excludes=excludes, noarchive=False)
a_cli = Analysis([os.path.join(SPECPATH, "cli_entry.py")], pathex=[ROOT], hiddenimports=hidden, datas=datas,
                 excludes=excludes, noarchive=False)
MERGE((a_gui, "WalkieProgrammer", "WalkieProgrammer"), (a_cli, "walkie", "walkie"))

pyz_gui = PYZ(a_gui.pure, a_gui.zipped_data, cipher=block_cipher)
exe_gui = EXE(pyz_gui, a_gui.scripts, [], exclude_binaries=True, name="WalkieProgrammer", debug=False,
              bootloader_ignore_signals=False, strip=False, upx=False, console=False)
pyz_cli = PYZ(a_cli.pure, a_cli.zipped_data, cipher=block_cipher)
exe_cli = EXE(pyz_cli, a_cli.scripts, [], exclude_binaries=True, name="walkie", debug=False,
              bootloader_ignore_signals=False, strip=False, upx=False, console=True)
coll = COLLECT(exe_gui, a_gui.binaries, a_gui.datas, exe_cli, a_cli.binaries, a_cli.datas,
               strip=False, upx=False, name="WalkieProgrammer")
