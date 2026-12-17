"""Package the GUI on 64-bit Windows using the local Python runtime."""
from pathlib import Path
import sys

import PyInstaller.__main__

abi = Path(sys.base_prefix) / "python3.dll"
if not abi.is_file():
    raise SystemExit("Install the 64-bit Windows build of CPython with python3.dll.")
PyInstaller.__main__.run([
    "--noconfirm", "--clean", "--noupx", "--onefile", "--windowed",
    "--name", "PalworldGuildRepair", "--exclude-module", "ooz",
    "--add-binary", f"{abi}:.", "app.py",
])
